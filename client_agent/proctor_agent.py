"""
===============================================================================
UAI LAB EXAMINATIONS — WINDOWS OS SECURITY WATCHDOG AGENT (v1.0)
(macOS and Linux are handled by proctor_agent_posix.py, started from this same entry point)
===============================================================================
Runs on the student workstation next to the kiosk browser (started by
Headless Windows watchdog entrypoint launched cleanly by `app_main.py` (formerly launched via legacy scripts). Standard library + ctypes only.

Enforcement
  * Low-level keyboard hook: blocks Alt+Tab, Win key combos, Alt+Esc,
    Ctrl+Esc, Ctrl+ Shift+Esc, Alt+F4, Alt+Space, PrintScreen, Win+Shift+S,
    F1 (Help), F3 (Find), F6/Alt+D (Omnibox), F11 (Fullscreen),
    F12 / Ctrl+Shift+I/J/C / Ctrl+U (DevTools), Shift+F10 / Apps (Context menu),
    Ctrl+O (Open File picker), Ctrl+P (Print), Ctrl+S (Save As), Ctrl+H (History),
    Ctrl+J (Downloads), Ctrl+L (Address bar), Ctrl+T/N/W / Ctrl+Shift+T/N,
    Shift+Insert / external Ctrl+V / Ctrl+X, hardware volume keys
  * AltGr aware: distinguishes international character chords from paste
  * Kills prohibited applications (AI tools, IDEs, remote desktop, screen
    recorders, chat apps, other browsers, VMs, debuggers, Task Manager)
  * Clears the clipboard every second
  * Guaranteed foreground browser enforcement via thread input queue attachment
    and DWM Z-order elevation

Detection (reported to the faculty portal in real time)
  * multiple monitors, virtual mirroring display drivers (spacedesk/Duet)
  * remote-desktop sessions, virtual machines (zero-dependency sub-ms check)
  * any non-exam application coming to the foreground
  * USB storage devices being plugged in
  * agent start / clean stop (being killed is detected server-side when the
    5-second heartbeat stops)

The agent exits automatically (releasing every hook, restoring original audio
volume, and re-enabling Task Manager) as soon as the server reports that
the candidate has submitted or the exam was concluded.
===============================================================================
"""

from __future__ import annotations

import argparse
import atexit
import base64
import getpass
import importlib.util
import json
import logging
import os
import queue
import platform
import re
import secrets
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import ctypes
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

AGENT_VERSION = "1.0.0"
IS_WINDOWS = sys.platform == "win32"
_PA_LOG = logging.getLogger("examproctor.agent")

try:
    import psutil
    _HAVE_PSUTIL = True
except ImportError:
    psutil = None
    _HAVE_PSUTIL = False

from ctypes import wintypes

if IS_WINDOWS:
    import winreg

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowW.restype = wintypes.HWND
        user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
        user32.FindWindowExW.restype = wintypes.HWND
        user32.EnableWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
        user32.EnableWindow.restype = wintypes.BOOL
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.GetSystemMenu.argtypes = [wintypes.HWND, wintypes.BOOL]
        user32.GetSystemMenu.restype = wintypes.HMENU
        user32.EnableMenuItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
        user32.EnableMenuItem.restype = wintypes.BOOL
        user32.DeleteMenu.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
        user32.DeleteMenu.restype = wintypes.BOOL
        user32.LockSetForegroundWindow.argtypes = [wintypes.UINT]
        user32.LockSetForegroundWindow.restype = wintypes.BOOL
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.DestroyWindow.restype = wintypes.BOOL
        kernel32.GetConsoleWindow.argtypes = []
        kernel32.GetConsoleWindow.restype = wintypes.HWND
    except Exception:
        pass
else:
    class _DummyWinDLL:
        def __getattr__(self, name):
            def _dummy(*args, **kwargs):
                return 0
            return _dummy

    user32 = _DummyWinDLL()
    kernel32 = _DummyWinDLL()

# -----------------------------------------------------------------------------
# Policy lists
# -----------------------------------------------------------------------------
BLACKLIST_PROCESSES = {
    # task managers / process tools
    "taskmgr.exe", "procexp.exe", "procexp64.exe", "processhacker.exe", "systeminformer.exe", "perfmon.exe", "resmon.exe",
    # AI assistants & AI IDEs
    "chatgpt.exe", "claude.exe", "copilot.exe", "gemini.exe", "perplexity.exe", "cursor.exe", "windsurf.exe",
    "antigravity.exe", "antigravity-browser.exe", "agy.exe",
    "keylo.exe", "kilo.exe", "kilocode.exe", "qoder.exe", "goose.exe", "manus.exe",
    "tabnine.exe", "codeium.exe", "github-copilot.exe", "cody.exe", "supermaven.exe", "continue.exe",
    "ollama.exe", "ollama app.exe", "lmstudio.exe", "lm studio.exe",
    "jan.exe", "gpt4all.exe", "msty.exe", "kiro.exe", "trae.exe", "zed.exe",
    # editors / IDEs (the exam IDE is in the browser)
    "code.exe", "code - insiders.exe", "vscodium.exe", "devenv.exe", "idea64.exe", "idea.exe", "pycharm64.exe",
    "pycharm.exe", "clion64.exe", "webstorm64.exe", "datagrip64.exe", "rider64.exe", "eclipse.exe", "netbeans64.exe",
    "notepad++.exe", "sublime_text.exe", "atom.exe", "spyder.exe", "jupyter-notebook.exe", "jupyter-lab.exe",
    "anaconda-navigator.exe", "thonny.exe", "codeblocks.exe", "cb_console_runner.exe", "cb_launcher.exe", "cb_share_config.exe", "devcpp.exe", "dbeaver.exe", "mysqlworkbench.exe",
    "ipython.exe", "idle.exe", "idlew.exe",
    "ssms.exe", "pgadmin4.exe", "heidisql.exe", "postman.exe", "notepad.exe", "wordpad.exe", "winword.exe",
    "onenote.exe", "obsidian.exe", "notion.exe",
    # remote desktop & screen sharing
    "anydesk.exe", "anydesk.service.exe", "teamviewer.exe", "teamviewer_service.exe", "teamviewermeeting.exe", "tv_w32.exe", "tv_x64.exe", "tvnserver.exe", "winvnc.exe", "rustdesk.exe",
    "parsec.exe", "ammyy.exe", "ammyy_admin.exe", "logmein.exe", "mstsc.exe", "vncviewer.exe", "ultraviewer.exe",
    "ultraviewer_desktop.exe", "supremo.exe", "tightvnc.exe", "realvnc.exe", "splashtop.exe", "srstreamer.exe",
    "dwagent.exe", "jumpdesktop.exe", "chrome_remote_desktop_host.exe", "remoting_host.exe", "remoting-me2me-host.exe", "remoting_me2me_host.exe", "quickassist.exe",
    "vncserver.exe", "tigervnc.exe", "tigervncserver.exe", "ultravnc.exe", "uvnc.exe",
    # screen recording / capture
    "obs64.exe", "obs32.exe", "obs.exe", "camtasia.exe", "bandicam.exe", "streamlabs obs.exe", "streamlabs-obs.exe", "streamlabs desktop.exe", "xsplit.core.exe",
    "fraps.exe", "sharex.exe", "lightshot.exe", "greenshot.exe", "snagit32.exe", "snagiteditor.exe", "loom.exe",
    "snippingtool.exe", "snippingtoolapp.exe", "screenclippinghost.exe", "screensketch.exe",
    "bcastdvr.exe", "gamebar.exe", "gamebarft.exe", "gamebarpresencewriter.exe",
    # communication & email
    "outlook.exe", "olk.exe", "hxoutlook.exe", "hxcalendarappimm.exe", "hxtsr.exe",
    "discord.exe", "discordptb.exe", "discordcanary.exe", "discorddevelopment.exe", "telegram.exe", "whatsapp.exe",
    "whatsapp.root.exe", "whatsapp.host.exe", "whatsappdesktop.exe", "whatsapp.service.exe", "slack.exe", "teams.exe", "ms-teams.exe", "msteams.exe",
    "zoom.exe", "zoommeetings.exe", "cpthost.exe", "airhost.exe", "signal.exe", "element.exe", "viber.exe", "wechat.exe", "line.exe", "messenger.exe", "skype.exe", "skypeapp.exe", "skypehost.exe", "lync.exe",
    # external browsers (v2 uses embedded ExamProctor QtWebEngine exclusively)
    "chrome.exe", "msedge.exe", "msedgeview2.exe", "msedgewebview2.exe", "firefox.exe", "brave.exe", "opera.exe", "opera_gx.exe", "vivaldi.exe", "tor.exe", "torbrowser.exe", "iexplore.exe", "arc.exe",
    "comet.exe", "dia.exe", "waterfox.exe", "librewolf.exe", "chromium.exe", "sidekick.exe", "yandex.exe", "safari.exe",
    "zen.exe", "thorium.exe", "duckduckgo.exe", "maxthon.exe", "epicprivacybrowser.exe",
    # debuggers / sniffers / cheat tools
    "cheatengine-x86_64.exe", "cheatengine.exe", "cheatengine-i386.exe", "cheat engine.exe", "cheat engine.x86_64.exe", "cheatengine.x86_64.exe",
    "x64dbg.exe", "x32dbg.exe", "ida64.exe", "ida.exe", "ollydbg.exe", "ghidra.exe",
    "wireshark.exe", "fiddler.exe", "fiddler everywhere.exe", "httpdebuggerui.exe", "charles.exe", "mitmproxy.exe", "autohotkey.exe",
    "autohotkey64.exe", "autohotkeyu64.exe", "ahk.exe",
    # virtual machines
    "vmware.exe", "vmplayer.exe", "virtualbox.exe", "virtualboxvm.exe", "qemu-system-x86_64.exe",
    # virtual displays / cameras
    "spacedesk.exe", "spacedeskservice.exe", "duetdisplay.exe", "splashtopwiredxdisplay.exe",
    # OEM / graphics control panels and gaming hubs that popup over kiosks (HP, Dell, ASUS, Lenovo, Acer, MSI)
    "igcc.exe", "intelgraphicscommandcenter.exe", "cptoolhost.exe", "igfxtray.exe", "gcctranslator.exe",
    "omencommandcenter.exe", "omengaminghub.exe", "omencap.exe", "omencommandcenterbackground.exe",
    "hpsystemeventutilityhost.exe", "hpsystemeventutility.exe", "hpcommrecovery.exe", "hphotkey.exe", "hphotkeyservice.exe",
    "armourycrate.exe", "armourycrate.usersessionhelper.exe", "armourycrate.service.exe", "asusappservice.exe", "g-helper.exe", "screenxpert.exe", "myasus.exe", "asusosd.exe",
    "awcc.exe", "awcc.service.exe", "alienwarecommandcenter.exe", "ddm.exe", "delloptimizer.exe", "dellservice.exe", "dellsupportassist.exe",
    "lenovovantage.exe", "lenovolegiontoolkit.exe", "lenovohotkeys.exe", "lenovosmartkey.exe", "vantagecoreaddin.exe",
    "nitrosense.exe", "predatorsense.exe", "quickaccess.exe", "acerportal.exe",
    "msicenter.exe", "dragoncenter.exe", "truecolor.exe",
    "radeonsoftware.exe", "amdsoftware.exe", "cncmd.exe", "nvidia share.exe",
    # interview / exam cheating assistants and more AI desktop apps
    "cluely.exe", "interviewcoder.exe", "leetcode wizard.exe", "finalroundai.exe", "parakeetai.exe", "chatbox.exe",
    "cherry studio.exe", "cherrystudio.exe", "warp.exe", "grok.exe", "deepseek.exe", "kimi.exe", "doubao.exe", "qwen.exe",
    "poe.exe", "boltai.exe", "raycast.exe", "monica.exe", "sider.exe",
    "chatgpt-desktop.exe", "chatgpt desktop.exe", "claude-desktop.exe", "claude desktop.exe",
    "gemini-desktop.exe", "gemini desktop.exe", "microsoft.copilot.exe",
    "nvidia overlay.exe", "nvidia broadcast.exe", "nvidia rtx voice.exe", "psr.exe", "bdcam.exe", "ffmpeg.exe",
    "powertoys.textextractor.exe", "powertoys.keyboardmanagerengine.exe",
    "livecaptions.exe", "voiceaccess.exe", "llama-server.exe", "koboldcpp.exe",
    "codex.exe", "pieces_os.exe",
    # phone mirroring / file sharing / clipboard sync
    "scrcpy.exe", "airdroid.exe",
    "localsend.exe", "snapdrop.exe", "pushbullet.exe", "ditto.exe", "clipclip.exe", "clipboardfusion.exe",
    # more remote-control tools
    "todesk.exe", "sunloginclient.exe", "awesun.exe", "gotomypc.exe", "screenconnect.clientservice.exe",
    "screenconnect.windowsclient.exe", "connectwisecontrol.client.exe", "radmin.exe", "rview.exe", "nomachine.exe",
    "nxplayer.exe", "zoomit.exe", "zoomit64.exe", "chromoting.exe", "meshagent.exe", "hoptodesk.exe", "remotepc.exe",
    # Windows game bar / recorders
    "outplayed.exe", "screenrec.exe", "flashback.exe", "screentogif.exe",
    # shells, subsystems, registry and admin consoles
    "regedit.exe", "mmc.exe", "wox.exe", "git-bash.exe", "mintty.exe", "wsl.exe", "wslhost.exe",
    # virtualisation helpers
    "vmware-vmx.exe", "vmware-hostd.exe", "vboxheadless.exe", "vboxsvc.exe", "windowssandbox.exe", "windowssandboxclient.exe",
    "virt-manager.exe", "genymotion.exe", "bluestacks.exe", "hd-player.exe", "nox.exe", "ldplayer.exe",
    # extra editors / IDEs / notebooks / drawing tools
    "mspaint.exe", "paintdotnet.exe", "gimp-2.10.exe", "notepad3.exe", "geany.exe", "brackets.exe", "lighttable.exe",
    "androidstudio64.exe", "studio64.exe", "xcode.exe", "rubymine64.exe", "goland64.exe", "phpstorm64.exe",
    "jupyter.exe", "rstudio.exe", "matlab.exe", "mathematica.exe", "wolframalpha.exe", "photomath.exe", "geogebra.exe",
    "stickynotes.exe", "thunderbird.exe", "excel.exe", "powerpnt.exe", "acrord32.exe", "acrobat.exe", "foxitreader.exe", "sumatrapdf.exe",
    "insomnia.exe",
    # additional v7.4 — new AI cheating tools & automation apps
    "cluely.exe", "interviewcoder.exe", "finalroundai.exe", "final round ai.exe", "parakeetai.exe",
    "chatbox.exe", "cherrystudio.exe", "cherry studio.exe",
    "warp.exe",                                          # AI terminal
    "jan.exe", "poe.exe", "monica.exe", "sider.exe",
    "kimi.exe", "doubao.exe", "qwen.exe", "deepseek.exe",
    "grok.exe", "perplexity.exe", "windsurf.exe", "trae.exe",
    "continue.exe", "aider.exe", "tabnine.exe", "codeium.exe",
    "github-copilot.exe", "copilot.exe",
    # additional remote tools, phone link & virtual KVM input sharing
    "deskreen.exe", "awesun.exe", "getscreen.exe", "remotepc.exe",
    "zohoassist.exe", "zoho assist.exe", "supremo.exe",
    "ammyy_admin.exe", "ammyy.exe",
    "phoneexperiencehost.exe", "yourphone.exe", "yourphoneserver.exe",
    "intelunison.exe", "samsungflow.exe", "glidex.exe", "spacedeskservice.exe",
    "sunshine.exe", "moonlight.exe", "msrdc.exe", "msrdcw.exe", "windowsapp.exe", "rdpclip.exe",
    "deskflow.exe", "deskflow-server.exe", "barrier.exe", "barriers.exe", "barrierc.exe",
    "synergy.exe", "synergys.exe", "synergyc.exe", "input-leap.exe",
    "mousewithoutborders.exe", "powertoys.mousewithoutborders.exe",
    "aeroadmin.exe", "anyviewer.exe", "raylink.exe",
    # additional debuggers / sniffers
    "proxyman.exe", "reqable.exe", "binaryninja.exe", "binary ninja.exe",
    "hopper.exe", "cheatengine.exe",
    # additional note / study apps
    "anki.exe", "obsidian.exe", "joplin.exe", "notion.exe", "onenote.exe",
    "notion calendar.exe", "notesnook.exe",
    # additional clipboard / sharing
    "localsend.exe", "snapdrop.exe", "pushbullet.exe", "ditto.exe",
    "clipboardfusion.exe", "clipclip.exe",
    # additional VMs
    "docker.exe", "dockerd.exe", "docker-desktop.exe", "docker desktop.exe",
    "com.docker.backend.exe", "com.docker.proxy.exe", "podman.exe", "podman desktop.exe", "rancher desktop.exe",
    # additional media
    "vlc.exe", "spotify.exe",
    # additional offline AI assistants & coding tools
    "ollama_llama_server.exe", "lm-studio.exe", "localai.exe", "anythingllm.exe", "supermaven.exe",
    # reverse engineering, sniffers & tampering tools
    "scylla.exe", "scylla_x64.exe", "scylla_x86.exe", "artmoney.exe", "tshark.exe", "dumpcap.exe",
    "soapui.exe", "burpsuite.exe", "burpsuitepro.exe", "httptoolkit.exe", "dnspy.console.exe", "dnspy.exe",
    "ilspy.exe", "x96dbg.exe", "tcpview.exe", "tcpview64.exe",
    "dotpeek.exe", "de4dot.exe",
    # tunneling & proxy bypass tools
    "ngrok.exe", "cloudflared.exe", "localtunnel.exe", "frpc.exe", "frps.exe",
    "netcat.exe", "nc.exe", "ncat.exe", "socat.exe",
    # bluetooth file transfer wizard
    "fsquirt.exe",
    # additional text expanders (could paste pre-stored answers)
    "espanso.exe", "textexpander.exe",
    # auto-clickers, macro tools & input simulation
    "autoclicker.exe", "opautoclicker.exe", "speedautoclicker.exe", "gsautoclicker.exe",
    "auto_clicker.exe", "auto-clicker.exe", "clicker.exe", "fastclicker.exe", "fast-clicker.exe",
    "tgmacro.exe", "macrorecorder.exe", "tinytask.exe", "robloxautoclicker.exe", "murgee.exe",
    "actionaz.exe", "pulover.exe", "jitbit.exe", "macroexpress.exe", "mouseclicker.exe",
    "x-mouse.exe", "xmouse.exe", "atnsoft.exe", "keysender.exe", "superkeys.exe", "minimousemacro.exe",
    "easyclicker.exe", "auto-mouse-click.exe", "automouseclicker.exe", "freeautoclicker.exe",
    # additional AI desktop assistants & coding agents
    "opendevin.exe", "devin.exe", "claude-code.exe", "claudecode.exe", "gemini-cli.exe",
    "amazon-q.exe", "bito.exe", "augment.exe", "deepseek-coder.exe", "deepseek-chat.exe",
    # additional screen recorders / capture
    "action.exe", "ezvid.exe", "screencast.exe", "snip.exe", "icecream screen recorder.exe",
    # laptop-to-smartphone screen sharing, wireless display, mirroring & persistent remote hosts
    "remoting_desktop.exe", "remoting_native_messaging_host.exe", "remoting_assistant.exe", "remoting_user_session.exe",
    "airdroidcast.exe", "airdroid cast.exe", "apowermirror.exe", "letsview.exe",
    "mirroring360.exe", "mirroring360sender.exe", "airserver.exe", "reflector.exe", "reflector4.exe",
    "lonelyscreen.exe", "anymiro.exe", "mirrorop.exe", "xdisplay.exe", "idisplay.exe", "idisplayhost.exe",
    "twomon.exe", "twomonse.exe", "easycanvas.exe", "superdisplay.exe", "superdisplayservice.exe", "yamdisplay.exe",
    "spacedeskservicetray.exe", "spacedeskconsole.exe", "duet.exe", "connectapp.exe", "miracastviewmodel.exe",
    "shellcast.exe", "castsrv.exe", "wirelessdisplay.exe", "scrcpy-noconsole.exe", "qtscrcpy.exe", "guiscrcpy.exe",
    "vysor.exe", "sndcpy.exe", "adb.exe", "crossdeviceresume.exe", "crossdeviceservice.exe", "unison.exe",
    "samsungdex.exe", "readyfor.exe", "smartconnect.exe", "kdeconnectd.exe", "kdeconnect-indicator.exe",
    "kdeconnect-app.exe", "rustdesk-tray.exe", "anydeskmsi.exe", "teamviewer_desktop.exe", "uvnc_service.exe",
    "winvnc4.exe", "vncserverui.exe", "tightvncserver.exe", "splashtopstreamer.exe", "srservice.exe",
    "srfeature.exe", "srmanager.exe", "parsecd.exe", "pservice.exe", "nomachine-service.exe", "nxsensor.exe",
    "nxnode.exe", "nxserver.exe", "nxservice.exe", "todesk_service.exe", "sunloginservice.exe",
    "awesunservice.exe", "deskin.exe", "deskin_service.exe", "meshservice.exe", "hopto.exe", "za_service.exe",
}

BLACKLIST_WINDOW_TITLES = (
    # AI assistants
    "chatgpt", "openai", "gemini", "bard", "claude", "anthropic", "copilot", "perplexity", "deepseek", "grok",
    "antigravity", "antigravity-browser",
    "mistral", "le chat", "poe.com", "character.ai", "huggingface", "hugging face", "phind", "you.com", "blackbox ai",
    "meta ai", "v0.dev", "kimi", "qwen", "chatgpt desktop", "claude desktop", "gemini desktop",
    "cluely", "interviewcoder", "interview coder", "finalroundai", "final round ai",
    "cherry studio", "cherrystudio", "warp",
    "ollama", "lm studio", "lmstudio", "jan.ai", "gpt4all", "msty",
    "codeium", "tabnine", "github copilot", "cursor ai", "windsurf",
    # cheating / tutor sites
    "stack overflow", "stackoverflow", "geeksforgeeks", "w3schools", "leetcode", "hackerrank", "codeforces",
    "programiz", "tutorialspoint", "javatpoint", "github", "gitlab", "replit", "onlinegdb", "jdoodle", "codepen",
    "jsfiddle", "godbolt", "quora", "chegg", "coursehero", "brainly", "numerade", "scribd",
    "pastebin", "gist.github", "colab", "kaggle", "jupyter",
    # communication
    "whatsapp", "telegram web", "discord", "skype", "slack", "messenger", "signal", "viber", "wechat",
    "beeper", "mattermost", "keybase", "rocketchat",
    # cloud storage / docs
    "google drive", "google docs", "onedrive", "dropbox", "icloud", "mega.nz", "box.com",
    # search / social
    "google search", "- google search", "bing", "duckduckgo", "youtube", "reddit", "instagram", "facebook", "twitter",
    "x.com", "tiktok", "linkedin",
    # email
    "mail -", "gmail", "outlook", "yahoo mail",
    # browser hints
    "extensions", "developer tools", "devtools", "incognito", "inprivate",
    # cheat tools / sniffers / remote screen-sharing & phone mirroring
    "cheat engine", "teamviewer", "anydesk", "obs studio", "obs 64", "streamlabs",
    "snipping tool", "snip & sketch", "screen capture", "screen recorder", "screen recording", "screen clip",
    "wireshark", "fiddler", "remote desktop", "quick assist", "proxyman", "charles proxy",
    "chrome remote desktop", "remotedesktop.google.com", "airdroid cast", "apowermirror",
    "letsview", "mirroring360", "spacedesk", "deskreen", "duet display", "superdisplay",
    "scrcpy", "vysor", "parsec", "rustdesk", "splashtop", "sunshine", "moonlight",
    "todesk", "sunlogin", "deskin", "awesun", "nomachine", "realvnc", "tigervnc",
    "tightvnc", "ultravnc", "zoho assist", "gotomypc", "wireless display", "phone link",
    "intel unison", "samsung flow", "kde connect", "airserver", "reflector", "lonelyscreen", "anymiro",
    "intel graphics", "intel® graphics", "intel(r) graphics", "graphics command center",
    "omen gaming hub", "omen command center", "hp system event utility",
    # other browsers
    "zen browser", "thorium", "brave", "firefox", "opera", "vivaldi", "tor browser", "arc browser",
    "yandex browser",
)

_SHORT_WINDOW_TITLE_TOKENS = ("bard", "bing", "warp", "x.com", "mail -", "extensions", "opera", "signal")
_SHORT_WINDOW_TITLE_RE = re.compile(
    r"(?:\bbard\b|\bbing\b|\bwarp\b|\bx\.com\b|^mail -\s|//extensions\b|^extensions\s*$|\bextensions\s*-\s*|\bopera\b|^signal(?:\s*[-:|]\s*|\s*$)|\bsignal\s+(?:web|app|desktop|messenger|private)\b)"
)
_LONG_WINDOW_TITLE_TOKENS = tuple(t for t in BLACKLIST_WINDOW_TITLES if t not in _SHORT_WINDOW_TITLE_TOKENS)


def _matches_blacklisted_title(low_title: str) -> bool:
    if not low_title:
        return False
    if any(k in low_title for k in _LONG_WINDOW_TITLE_TOKENS):
        return True
    return bool(_SHORT_WINDOW_TITLE_RE.search(low_title))

BLACKLIST_NAME_PATTERNS = [
    r"cheat\s*engine",
    r"teamviewer",
    r"anydesk",
    r"discord",
    r"\bobs(?:-studio|\d+)?\b",
    r"vncviewer",
    r"\bcursor(?:\s*ai|\s*ide)?\b",
    r"chatgpt",
    r"ollama",
    r"spacedesk",
    r"duetdisplay",
    r"process\s*hacker",
    r"skype",
    r"msteams",
    r"telegram",
    r"whatsapp",
    r"antigravity",
    r"\bagy\b",
    r"\bkeylo\b",
    r"\bkilo(?:code)?\b",
    r"\bkiro\b",
    r"deepseek",
    r"copilot",
    r"gemini",
    r"claude",
    r"autohotkey",
    r"wireshark",
    r"fiddler",
    r"windsurf",
    r"cluely",
    r"interview\s*coder",
    r"final\s*round\s*ai",
    r"proxyman",
    r"charles\s*proxy",
    r"karabiner",
    r"keyboard\s*maestro",
    r"bettertouchtool",
    r"hammerspoon",
    r"dnspy",
    r"ilspy",
    r"auto\s*clicker",
    r"tinytask",
    r"macro\s*recorder",
    r"tgmacro",
    r"op\s*auto\s*clicker",
    r"gs\s*auto\s*clicker",
    r"mouse\s*clicker",
    r"fast\s*clicker",
    r"speed\s*auto\s*clicker",
    r"pulover",
    r"jitbit",
    r"opendevin",
    r"\bdevin\b",
    r"claude-code",
    r"outlook",
    r"\bolk\b",
    r"hxoutlook",
    r"cpthost",
    r"bcastdvr",
    r"gamebar",
    r"remoting[_-]?(?:host|desktop|assistant|me2me|user[_-]?session|native)",
    r"chromoting",
    r"airdroid",
    r"apowermirror",
    r"letsview",
    r"mirroring360",
    r"airserver",
    r"lonelyscreen",
    r"anymiro",
    r"superdisplay",
    r"splashtop",
    r"deskreen",
    r"duetdisplay",
    r"scrcpy",
    r"qtscrcpy",
    r"guiscrcpy",
    r"vysor",
    r"kdeconnect",
    r"phoneexperience",
    r"yourphone",
    r"samsungflow",
    r"samsungdex",
    r"intelunison",
    r"miracast",
    r"connectapp",
    r"xdisplay",
    r"idisplay",
    r"rustdesk",
    r"parsec",
    r"sunshine",
    r"moonlight",
    r"todesk",
    r"sunlogin",
    r"\bdeskin\b",
    r"awesun",
    r"hoptodesk",
    r"nomachine",
    r"screenconnect",
    r"ultraviewer",
    r"supremo",
    r"ammyy",
    r"zohoassist",
    r"tigervnc",
    r"ultravnc",
    r"tightvnc",
    r"realvnc",
    r"\bvncserver\b",
]

_COMPILED_BLACKLIST_PATTERNS = [re.compile(p, re.IGNORECASE) for p in BLACKLIST_NAME_PATTERNS]

# Service-managed screen-sharing/remote-access daemons: stopping the Windows service prevents
# SCM from immediately restarting the daemon after process termination.
REMOTE_SHARING_SERVICE_MAP: Dict[str, tuple] = {
    "remoting_host": ("chromoting",),
    "remoting_desktop": ("chromoting",),
    "remoting-me2me-host": ("chromoting",),
    "remoting_me2me_host": ("chromoting",),
    "chrome_remote_desktop_host": ("chromoting",),
    "chromoting": ("chromoting",),
    "spacedesk": ("spacedeskService",),
    "spacedeskservice": ("spacedeskService",),
    "teamviewer": ("TeamViewer",),
    "teamviewer_service": ("TeamViewer",),
    "anydesk": ("AnyDesk",),
    "anydesk.service": ("AnyDesk",),
    "rustdesk": ("RustDesk",),
    "splashtop": ("SplashtopRemoteService",),
    "splashtopstreamer": ("SplashtopRemoteService",),
    "srstreamer": ("SplashtopRemoteService",),
    "srservice": ("SplashtopRemoteService",),
    "sunlogin": ("SunloginService",),
    "sunloginclient": ("SunloginService",),
    "sunloginservice": ("SunloginService",),
    "todesk": ("ToDesk_Service",),
    "todesk_service": ("ToDesk_Service",),
    "awesun": ("AweSunService",),
    "awesunservice": ("AweSunService",),
    "deskin": ("DeskInService",),
    "deskin_service": ("DeskInService",),
    "tvnserver": ("tvnserver",),
    "uvnc_service": ("uvnc_service",),
    "winvnc": ("winvnc4",),
    "winvnc4": ("winvnc4",),
    "nxservice": ("nxservice",),
    "nomachine": ("nxservice",),
    "superdisplayservice": ("superdisplay",),
    "screenconnect.clientservice": ("ScreenConnect Client",),
    "ultraviewer": ("UltraViewerService",),
    "ultraviewer_service": ("UltraViewerService",),
    "ultraviewer_desktop": ("UltraViewerService",),
    "asusappservice": ("ASUSAppService",),
    "armourycrate.service": ("ArmouryCrateService",),
    "armourycrate.usersessionhelper": ("ArmouryCrateService",),
    "awcc.service": ("AWCCService",),
    "omencap": ("HpOmenCap",),
    "sunshine": ("SunshineService",),
}

ALL_REMOTE_SHARING_SERVICES = tuple(
    dict.fromkeys(svc for svcs in REMOTE_SHARING_SERVICE_MAP.values() for svc in svcs)
)


SYSTEM_PROTECTED_PROCESSES = {
    "lockapp.exe", "logonui.exe", "consent.exe", "dwm.exe",
    "shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "textinputhost.exe", "applicationframehost.exe",
    "csrss.exe", "lsass.exe", "winlogon.exe", "services.exe", "smss.exe", "wininit.exe", "svchost.exe",
    "nvcontainer.exe", "nvdisplay.container.exe",
    "exam_proctor_agent.exe", "uai_proctor_agent.exe",
    "examproctor.exe", "examproctorservice.exe", "qtwebengineprocess.exe",
    "mobsync.exe",
}


def is_blacklisted_process(name: str) -> bool:
    """Returns True if the process name matches blacklisted executables or patterns.

    Guarantees allowed core system and agent binaries are never flagged.
    """
    if not name:
        return False
    low = name.lower().strip()
    if low in SYSTEM_PROTECTED_PROCESSES or low == os.path.basename(sys.executable).lower():
        return False
    if low in BLACKLIST_PROCESSES:
        return True
    no_punct = low.replace(" ", "").replace("-", "").replace("_", "")
    if no_punct in BLACKLIST_PROCESSES:
        return True
    base = low[:-4] if low.endswith(".exe") else low
    base_clean = base.replace(" ", "").replace("-", "").replace("_", "")
    for pat in _COMPILED_BLACKLIST_PATTERNS:
        if pat.search(base) or pat.search(base_clean):
            return True
    return False


FOREGROUND_ALLOWED = set(SYSTEM_PROTECTED_PROCESSES)
FOREGROUND_ALLOWED.add(os.path.basename(sys.executable).lower())


def kill_task_manager() -> bool:
    """Instant non-blocking termination of Task Manager and process exploration tools."""
    if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
        return False

    def _bg():
        for mgr in ("taskmgr.exe", "procexp.exe", "procexp64.exe", "processhacker.exe", "systeminformer.exe", "resmon.exe", "perfmon.exe"):
            try:
                subprocess.run(["taskkill", "/F", "/IM", mgr], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1, **_hidden_spawn_kwargs())
            except Exception:
                pass

    threading.Thread(target=_bg, daemon=True).start()
    return True

_speech_lock = threading.Lock()
_last_speech = 0.0


def _hidden_spawn_kwargs() -> Dict[str, Any]:
    """subprocess kwargs for helper processes: zero console window, zero window flash,

    and STARTF_FORCEOFFFEEDBACK so the busy cursor never flashes over kiosk mode.
    """
    if not IS_WINDOWS:
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= (0x00000001 | 0x00000080)  # STARTF_USESHOWWINDOW | STARTF_FORCEOFFFEEDBACK
    si.wShowWindow = 0  # SW_HIDE
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0), "startupinfo": si}


_speech_lock = threading.Lock()
_speech_queue: deque = deque(maxlen=16)
_speech_cond = threading.Condition(_speech_lock)
_speech_worker_started = False
_current_speech_issue = ""
_current_speech_proc: Optional[subprocess.Popen] = None
_speech_cancel_generation: Dict[str, int] = {}


def _speech_worker_loop() -> None:
    global _current_speech_issue, _current_speech_proc
    while True:
        with _speech_cond:
            while not _speech_queue:
                _speech_cond.wait()
            clean_text, issue_key, enq_gen = _speech_queue.popleft()
            if issue_key and _speech_cancel_generation.get(issue_key, 0) > enq_gen:
                continue
            _current_speech_issue = issue_key or ""
        try:
            ps_cmd = (
                "Add-Type -AssemblyName System.Speech; "
                f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{clean_text}')"
            )
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **_hidden_spawn_kwargs(),
            )
            with _speech_lock:
                _current_speech_proc = proc
            deadline = time.monotonic() + 8.0
            while proc.poll() is None:
                with _speech_lock:
                    cancelled = bool(issue_key and _speech_cancel_generation.get(issue_key, 0) > enq_gen)
                if cancelled or time.monotonic() > deadline:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    break
                time.sleep(0.05)
        except Exception:
            pass
        finally:
            with _speech_lock:
                _current_speech_proc = None
                _current_speech_issue = ""


def cancel_speech(issue_key: str) -> None:
    """Cancel any queued or active speech prompts associated with a resolved issue."""
    key = (issue_key or "").strip()
    if not key:
        return
    with _speech_cond:
        _speech_cancel_generation[key] = _speech_cancel_generation.get(key, 0) + 1
        if _speech_queue:
            kept = deque(
                (t, k, g) for (t, k, g) in _speech_queue if k != key
            )
            _speech_queue.clear()
            _speech_queue.extend(kept)
        proc = _current_speech_proc if _current_speech_issue == key else None
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass


def wait_for_speech_completion(timeout_sec: float = 6.5) -> None:
    """Wait until queued/active agent TTS finishes (up to timeout_sec) so closing cannot cut speech off."""
    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    while time.monotonic() < deadline:
        with _speech_lock:
            busy = bool(_speech_queue) or (_current_speech_proc is not None and _current_speech_proc.poll() is None)
        if not busy:
            return
        time.sleep(0.1)


def speak(text: str, issue_key: str = "") -> None:
    """Queue audible security/lock speech strictly one-by-one (wait for current utterance to finish)."""
    global _speech_worker_started
    low = (text or "").lower()
    if not re.search(r"\blocked\b", low):
        return
    clean = re.sub(r'[^A-Za-z0-9 .,!?:-]', '', text or "").strip()
    if not clean:
        return
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
        return
    try:
        key = (issue_key or "").strip()
        with _speech_cond:
            if not _speech_worker_started:
                _speech_worker_started = True
                threading.Thread(target=_speech_worker_loop, daemon=True, name="uai-tts").start()
            if any(t == clean for t, _, _ in _speech_queue):
                return
            gen = _speech_cancel_generation.get(key, 0)
            _speech_queue.append((clean, key, gen))
            _speech_cond.notify()
    except Exception:
        pass


_touchpad_orig_settings: Dict[str, Any] = {}
_touchpad_orig_types: Dict[str, int] = {}
_touchpad_snapshot_taken: bool = False
_accessibility_orig_settings: Dict[str, Tuple[Any, int]] = {}


def snapshot_touchpad_gestures() -> None:
    """Read-only snapshot of pre-exam Windows touchpad & EdgeUI settings before daemon/agent lockdown."""
    global _touchpad_orig_settings, _touchpad_orig_types, _touchpad_snapshot_taken
    if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
        return
    if _touchpad_snapshot_taken:
        return
    try:
        import winreg

        _touchpad_snapshot_taken = True
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_READ) as key:
                try:
                    val, val_type = winreg.QueryValueEx(key, "TouchGestureSetting")
                    _touchpad_orig_settings["TouchGestureSetting"] = val
                    _touchpad_orig_types["TouchGestureSetting"] = val_type
                except FileNotFoundError:
                    _touchpad_orig_settings["TouchGestureSetting"] = None
        except OSError:
            pass

        reg_specs = (
            (
                r"Software\Microsoft\Windows\CurrentVersion\PrecisionTouchPad",
                "PTP",
                (
                    "ThreeFingerSlideEnabled", "FourFingerSlideEnabled",
                    "ThreeFingerTapEnabled", "FourFingerTapEnabled",
                    "ThreeFingerSwipeEnabled", "FourFingerSwipeEnabled",
                    "ThreeFingerSlideHorzAction", "ThreeFingerSlideVertAction",
                    "FourFingerSlideHorzAction", "FourFingerSlideVertAction",
                    "ThreeFingerTapAction", "FourFingerTapAction",
                    "ThreeFingerHorzAction", "ThreeFingerUpAction", "ThreeFingerDownAction",
                    "FourFingerHorzAction", "FourFingerUpAction", "FourFingerDownAction",
                    "EnableEdgy", "AllowEdgeSwipe",
                ),
            ),
            (
                r"Software\Elantech\SmartPad",
                "ELAN_SmartPad",
                (
                    "ThreeFinger_Swipe_Enable", "ThreeFinger_Tap_Enable", "ThreeFingerMove_Enable",
                    "FourFinger_Swipe_Enable", "FourFinger_Tap_Enable", "FourFingerMove_Enable",
                    "Edge_Swipe_Enable", "Mag_Enable", "Rotation_Enable",
                    "3FingerSlideEnabled", "4FingerSlideEnabled",
                    "3FingerTapEnabled", "4FingerTapEnabled",
                    "SwitchWindow_Enable", "ShowDesktop_Enable",
                ),
            ),
            (
                r"Software\Elantech\Gesture",
                "ELAN_Gesture",
                (
                    "ThreeFinger_Swipe_Enable", "ThreeFinger_Tap_Enable", "ThreeFingerMove_Enable",
                    "FourFinger_Swipe_Enable", "FourFinger_Tap_Enable", "FourFingerMove_Enable",
                    "Edge_Swipe_Enable", "Mag_Enable", "Rotation_Enable",
                    "3FingerSlideEnabled", "4FingerSlideEnabled",
                    "3FingerTapEnabled", "4FingerTapEnabled",
                    "SwitchWindow_Enable", "ShowDesktop_Enable",
                ),
            ),
            (
                r"Software\Synaptics\SynTP\Defaults",
                "SYN_Defaults",
                (
                    "3FingerGestures", "4FingerGestures", "3FingerSwipe", "4FingerSwipe",
                    "3FingerTap", "4FingerTap", "ThreeFingerAction", "FourFingerAction",
                    "MultiFingerGestures", "ThreeFingerSwipeAction", "FourFingerSwipeAction",
                ),
            ),
            (
                r"Software\Synaptics\SynTPEnh",
                "SYN_Enh",
                (
                    "3FingerGestures", "4FingerGestures", "3FingerSwipe", "4FingerSwipe",
                    "3FingerTap", "4FingerTap", "ThreeFingerAction", "FourFingerAction",
                    "MultiFingerGestures", "ThreeFingerSwipeAction", "FourFingerSwipeAction",
                ),
            ),
            (
                r"Software\Alps\Apoint\Gesture",
                "ALPS_Gesture",
                ("ThreeFingerGesture", "FourFingerGesture", "ThreeFingerSwipe", "FourFingerSwipe", "MultiFingerEnable"),
            ),
            (
                r"Software\Alps\Apoint",
                "ALPS_Apoint",
                ("ThreeFingerGesture", "FourFingerGesture", "ThreeFingerSwipe", "FourFingerSwipe", "MultiFingerEnable"),
            ),
            (
                r"Software\ASUS\ASUS Smart Gesture",
                "ASUS",
                ("ThreeFingerSwipe", "FourFingerSwipe", "ThreeFingerTap", "FourFingerTap"),
            ),
        )
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            for subkey, pfx, keys in reg_specs:
                try:
                    with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ) as key:
                        for k in keys:
                            skey = f"{hive_name}_{pfx}_{k}"
                            try:
                                val, val_type = winreg.QueryValueEx(key, k)
                                _touchpad_orig_settings[skey] = val
                                _touchpad_orig_types[skey] = val_type
                            except FileNotFoundError:
                                _touchpad_orig_settings[skey] = None
                except OSError:
                    pass
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Policies\Microsoft\Windows\EdgeUI", 0, winreg.KEY_READ) as key:
                    for policy_key in ("AllowEdgeSwipe", "TurnOffMultitaskingGestures"):
                        skey = f"{hive_name}_{policy_key}"
                        try:
                            val, val_type = winreg.QueryValueEx(key, policy_key)
                            _touchpad_orig_settings[skey] = val
                            _touchpad_orig_types[skey] = val_type
                        except FileNotFoundError:
                            _touchpad_orig_settings[skey] = None
            except OSError:
                pass
    except Exception:
        pass


def _snapshot_accessibility_settings() -> None:
    """Snapshot pre-exam Windows accessibility flags and timing values before lockdown."""
    if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
        return
    if _accessibility_orig_settings:
        return
    try:
        import winreg
        targets = (
            (r"Control Panel\Accessibility\StickyKeys", ("Flags",)),
            (
                r"Control Panel\Accessibility\Keyboard Response",
                ("Flags", "DelayBeforeAcceptance", "AutoRepeatDelay", "AutoRepeatRate", "BounceTime"),
            ),
            (r"Control Panel\Accessibility\ToggleKeys", ("Flags",)),
        )
        for subkey, val_names in targets:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
                    for val_name in val_names:
                        try:
                            val, val_type = winreg.QueryValueEx(key, val_name)
                            _accessibility_orig_settings[f"{subkey}\\{val_name}"] = (val, val_type)
                        except FileNotFoundError:
                            pass
            except OSError:
                pass
    except Exception:
        pass


def disable_touchpad_gestures() -> bool:
    """
    Disable three- and four-finger touchpad gestures, edge swipes, and custom tab/window gestures on Windows.
    
    1. Sets HKCU\\Control Panel\\Desktop\\TouchGestureSetting = 0 (stops 3- and 4-finger gestures globally).
    2. Disables Precision Touchpad slide/swipe and tap actions in:
       HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\PrecisionTouchPad:
       - ThreeFingerSlideEnabled = 0 (stops switching apps/windows via Alt+Tab, Task View, Show Desktop)
       - FourFingerSlideEnabled = 0 (stops switching virtual desktops)
       - ThreeFingerTapEnabled = 0
       - FourFingerTapEnabled = 0
       - ThreeFingerSwipeEnabled = 0
       - FourFingerSwipeEnabled = 0
    3. Disables edge swipes in:
       HKLM & HKCU\\SOFTWARE\\Policies\\Microsoft\\Windows\\EdgeUI:
       - AllowEdgeSwipe = 0 (stops left-edge swipe for Task View and right-edge swipe for Action Center)
    4. Broadcasts WM_SETTINGCHANGE so changes take effect immediately without reboot.

    Returns:
        True if gestures were successfully disabled, False otherwise.
    """
    if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
        return False
    
    try:
        import winreg
        global _touchpad_orig_settings, _touchpad_orig_types, _touchpad_snapshot_taken
        
        # 1. Main touch/trackpad gesture setting in Control Panel\Desktop
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Control Panel\Desktop",
                0,
                winreg.KEY_READ | winreg.KEY_SET_VALUE
            )
            if "TouchGestureSetting" not in _touchpad_orig_settings:
                try:
                    val, val_type = winreg.QueryValueEx(key, "TouchGestureSetting")
                    _touchpad_orig_settings["TouchGestureSetting"] = val
                    _touchpad_orig_types["TouchGestureSetting"] = val_type
                except FileNotFoundError:
                    _touchpad_orig_settings["TouchGestureSetting"] = None
            winreg.SetValueEx(key, "TouchGestureSetting", 0, winreg.REG_DWORD, 0)
            winreg.CloseKey(key)
        except Exception as exc:
            print(f"[TOUCHPAD] Could not set TouchGestureSetting: {exc}")

        # 2. Precision Touchpad multi-finger slide/swipe and tap gestures (across HKCU and HKLM)
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            try:
                key = winreg.CreateKeyEx(
                    hive,
                    r"Software\Microsoft\Windows\CurrentVersion\PrecisionTouchPad",
                    0,
                    winreg.KEY_READ | winreg.KEY_SET_VALUE
                )
                ptp_keys = (
                    "ThreeFingerSlideEnabled",
                    "FourFingerSlideEnabled",
                    "ThreeFingerTapEnabled",
                    "FourFingerTapEnabled",
                    "ThreeFingerSwipeEnabled",
                    "FourFingerSwipeEnabled",
                    "ThreeFingerSlideHorzAction",
                    "ThreeFingerSlideVertAction",
                    "FourFingerSlideHorzAction",
                    "FourFingerSlideVertAction",
                    "ThreeFingerTapAction",
                    "FourFingerTapAction",
                    "ThreeFingerHorzAction",
                    "ThreeFingerUpAction",
                    "ThreeFingerDownAction",
                    "FourFingerHorzAction",
                    "FourFingerUpAction",
                    "FourFingerDownAction",
                    "EnableEdgy",
                    "AllowEdgeSwipe",
                )
                for k in ptp_keys:
                    skey = f"{hive_name}_PTP_{k}"
                    if skey not in _touchpad_orig_settings:
                        try:
                            val, val_type = winreg.QueryValueEx(key, k)
                            _touchpad_orig_settings[skey] = val
                            _touchpad_orig_types[skey] = val_type
                        except FileNotFoundError:
                            _touchpad_orig_settings[skey] = None
                    winreg.SetValueEx(key, k, 0, winreg.REG_DWORD, 0)
                winreg.CloseKey(key)
            except Exception as exc:
                pass

        # 2b. ELAN SmartPad (ETDCtrl.exe) multi-finger gestures (across HKCU and HKLM)
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            for elan_path, pfx in ((r"Software\Elantech\SmartPad", "ELAN_SmartPad"), (r"Software\Elantech\Gesture", "ELAN_Gesture")):
                try:
                    key = winreg.CreateKeyEx(hive, elan_path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
                    elan_keys = (
                        "ThreeFinger_Swipe_Enable", "ThreeFinger_Tap_Enable", "ThreeFingerMove_Enable",
                        "FourFinger_Swipe_Enable", "FourFinger_Tap_Enable", "FourFingerMove_Enable",
                        "Edge_Swipe_Enable", "Mag_Enable", "Rotation_Enable",
                        "3FingerSlideEnabled", "4FingerSlideEnabled",
                        "3FingerTapEnabled", "4FingerTapEnabled",
                        "SwitchWindow_Enable", "ShowDesktop_Enable"
                    )
                    for k in elan_keys:
                        skey = f"{hive_name}_{pfx}_{k}"
                        if skey not in _touchpad_orig_settings:
                            try:
                                val, val_type = winreg.QueryValueEx(key, k)
                                _touchpad_orig_settings[skey] = val
                                _touchpad_orig_types[skey] = val_type
                            except FileNotFoundError:
                                _touchpad_orig_settings[skey] = None
                        winreg.SetValueEx(key, k, 0, winreg.REG_DWORD, 0)
                    winreg.CloseKey(key)
                except Exception:
                    pass

        # 2c. Synaptics Touchpad multi-finger gestures (across HKCU and HKLM)
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            for syn_path, pfx in ((r"Software\Synaptics\SynTP\Defaults", "SYN_Defaults"), (r"Software\Synaptics\SynTPEnh", "SYN_Enh")):
                try:
                    key = winreg.CreateKeyEx(hive, syn_path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
                    syn_keys = (
                        "3FingerGestures", "4FingerGestures", "3FingerSwipe", "4FingerSwipe",
                        "3FingerTap", "4FingerTap", "ThreeFingerAction", "FourFingerAction",
                        "MultiFingerGestures", "ThreeFingerSwipeAction", "FourFingerSwipeAction"
                    )
                    for k in syn_keys:
                        skey = f"{hive_name}_{pfx}_{k}"
                        if skey not in _touchpad_orig_settings:
                            try:
                                val, val_type = winreg.QueryValueEx(key, k)
                                _touchpad_orig_settings[skey] = val
                                _touchpad_orig_types[skey] = val_type
                            except FileNotFoundError:
                                _touchpad_orig_settings[skey] = None
                        winreg.SetValueEx(key, k, 0, winreg.REG_DWORD, 0)
                    winreg.CloseKey(key)
                except Exception:
                    pass

        # 2d. ALPS Touchpad multi-finger gestures (across HKCU and HKLM)
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            for alps_path, pfx in ((r"Software\Alps\Apoint\Gesture", "ALPS_Gesture"), (r"Software\Alps\Apoint", "ALPS_Apoint")):
                try:
                    key = winreg.CreateKeyEx(hive, alps_path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
                    alps_keys = ("ThreeFingerGesture", "FourFingerGesture", "ThreeFingerSwipe", "FourFingerSwipe", "MultiFingerEnable")
                    for k in alps_keys:
                        skey = f"{hive_name}_{pfx}_{k}"
                        if skey not in _touchpad_orig_settings:
                            try:
                                val, val_type = winreg.QueryValueEx(key, k)
                                _touchpad_orig_settings[skey] = val
                                _touchpad_orig_types[skey] = val_type
                            except FileNotFoundError:
                                _touchpad_orig_settings[skey] = None
                        winreg.SetValueEx(key, k, 0, winreg.REG_DWORD, 0)
                    winreg.CloseKey(key)
                except Exception:
                    pass

        # 2e. ASUS Smart Gesture (across HKCU and HKLM)
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            try:
                key = winreg.CreateKeyEx(hive, r"Software\ASUS\ASUS Smart Gesture", 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
                asus_keys = ("ThreeFingerSwipe", "FourFingerSwipe", "ThreeFingerTap", "FourFingerTap")
                for k in asus_keys:
                    skey = f"{hive_name}_ASUS_{k}"
                    if skey not in _touchpad_orig_settings:
                        try:
                            val, val_type = winreg.QueryValueEx(key, k)
                            _touchpad_orig_settings[skey] = val
                            _touchpad_orig_types[skey] = val_type
                        except FileNotFoundError:
                            _touchpad_orig_settings[skey] = None
                    winreg.SetValueEx(key, k, 0, winreg.REG_DWORD, 0)
                winreg.CloseKey(key)
            except Exception:
                pass

        # 3. EdgeUI: Disable edge swipe & multi-tasking gestures (swiping in for Task View / Action Center)
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            try:
                key = winreg.CreateKeyEx(
                    hive,
                    r"SOFTWARE\Policies\Microsoft\Windows\EdgeUI",
                    0,
                    winreg.KEY_READ | winreg.KEY_SET_VALUE
                )
                for policy_key in ("AllowEdgeSwipe", "TurnOffMultitaskingGestures"):
                    skey = f"{hive_name}_{policy_key}"
                    if skey not in _touchpad_orig_settings:
                        try:
                            val, val_type = winreg.QueryValueEx(key, policy_key)
                            _touchpad_orig_settings[skey] = val
                            _touchpad_orig_types[skey] = val_type
                        except FileNotFoundError:
                            _touchpad_orig_settings[skey] = None
                    winreg.SetValueEx(key, policy_key, 0, winreg.REG_DWORD, 0 if policy_key == "AllowEdgeSwipe" else 1)
                winreg.CloseKey(key)
            except Exception:
                pass
        _touchpad_snapshot_taken = True

        # 3b. Do not forcefully terminate vendor driver daemons (ETDCtrl.exe, ETDCtrlHelper.exe, SynTPEnh.exe)
        # Force-killing vendor driver daemons crashes Windows Explorer shell and freezes keyboard input queues.
        # Gesture minimization attempts are instantly deflected (< 5ms) by the foreground enforcement loop.
        pass

        # 4. Broadcast WM_SETTINGCHANGE so explorer and touch drivers apply changes immediately
        try:
            user32 = ctypes.windll.user32
            HWND_BROADCAST = 0xFFFF
            WM_SETTINGCHANGE = 0x001A
            for param in ("PrecisionTouchPad", "TouchGestureSetting", "Policy", "Environment", "ImmersiveColorSet", ""):
                user32.SendMessageTimeoutW(
                    HWND_BROADCAST,
                    WM_SETTINGCHANGE,
                    0,
                    ctypes.c_wchar_p(param) if param else None,
                    0x0002,  # SMTO_ABORTIFHUNG
                    250,
                    None
                )
            # SPI_SETGESTUREVISUALIZATION (0x201B): pvParam must point to ULONG mask (0 = OFF)
            try:
                gv_off = ctypes.c_ulong(0)
                user32.SystemParametersInfoW(0x201B, 0, ctypes.byref(gv_off), 3)
            except Exception:
                pass
            # Force immediate Explorer gesture table refresh without restarting explorer.exe during active exam
            try:
                subprocess.run(
                    ["rundll32.exe", "user32.dll,UpdatePerUserSystemParameters", "1,", "True"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                    **_hidden_spawn_kwargs()
                )
            except Exception:
                pass
        except Exception:
            pass

        print("[TOUCHPAD] Three- and four-finger gestures and edge swipes disabled")
        return True
        
    except Exception as exc:
        print(f"[TOUCHPAD] Could not disable gestures: {exc}")
        return False


_WIN_NOTIF_FOCUS_KEYS = (
    (r"Software\Microsoft\Windows\CurrentVersion\PushNotifications", "ToastEnabled", 0),
    (r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings", "NOC_GLOBAL_SETTING_TOASTS_ENABLED", 0),
    (r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings", "NOC_GLOBAL_SETTING_ALLOW_NOTIFICATION_SOUND", 0),
    (r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings", "NOC_GLOBAL_SETTING_ALLOW_CRITICAL_TOASTS_ABOVE_LOCK", 0),
    (r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings", "NOC_GLOBAL_SETTING_ALLOW_TOASTS_ABOVE_LOCK", 0),
    (r"Software\Policies\Microsoft\Windows\Explorer", "DisableNotificationCenter", 1),
    (r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced", "EnableBalloonTips", 0),
    (r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", 0),
    (r"System\GameConfigStore", "GameDVR_Enabled", 0),
    (r"Control Panel\Desktop", "ForegroundLockTimeout", 200000),
)


def _suppress_windows_notifications_and_focus(state_dir: str = "") -> None:
    """Suppress Windows toast banners, Action Center, Game Bar, and background foreground stealing before exam start."""
    if not IS_WINDOWS:
        return
    sdir = state_dir or os.path.join(os.environ.get("ProgramData") or r"C:\ProgramData", "ExamProctor")
    backup_path = os.path.join(sdir, "notification_state.json")
    saved: Dict[str, Any] = {}
    already_backed_up = os.path.isfile(backup_path)
    if already_backed_up:
        try:
            with open(backup_path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                saved = loaded
        except Exception:
            already_backed_up = False

    if not already_backed_up:
        for subkey, val_name, _exam_val in _WIN_NOTIF_FOCUS_KEYS:
            bkey = f"{subkey}\\{val_name}"
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
                    orig_val, orig_type = winreg.QueryValueEx(key, val_name)
                saved[bkey] = {"exists": True, "value": orig_val, "type": orig_type}
            except FileNotFoundError:
                saved[bkey] = {"exists": False}
            except OSError:
                saved[bkey] = {"exists": False}
        try:
            os.makedirs(sdir, exist_ok=True)
            with open(backup_path, "w", encoding="utf-8") as fh:
                json.dump(saved, fh, indent=2)
        except OSError:
            pass

    for subkey, val_name, exam_val in _WIN_NOTIF_FOCUS_KEYS:
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, val_name, 0, winreg.REG_DWORD, int(exam_val))
        except OSError:
            pass

    if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
        try:
            user32.SystemParametersInfoW(0x2001, 0, ctypes.c_void_p(200000), 3)  # SPI_SETFOREGROUNDLOCKTIMEOUT
            user32.LockSetForegroundWindow(1)  # LSFW_LOCK
            user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, ctypes.c_wchar_p("Policy"), 0x0002, 150, None)
        except Exception:
            pass


def _is_system_service_session() -> bool:
    """True when running under Windows Session-0 LocalSystem (HKCU points to S-1-5-18)."""
    return bool(IS_WINDOWS and os.environ.get("USERNAME", "").strip().endswith("$"))


def _restore_windows_notifications_and_focus(state_dir: str = "") -> None:
    """Restore original Windows notification settings, Action Center, and ForegroundLockTimeout."""
    if not IS_WINDOWS:
        return
    sdir = state_dir or os.path.join(os.environ.get("ProgramData") or r"C:\ProgramData", "ExamProctor")
    backup_path = os.path.join(sdir, "notification_state.json")
    saved: Dict[str, Any] = {}
    if os.path.isfile(backup_path):
        try:
            with open(backup_path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                saved = loaded
        except Exception:
            saved = {}

    if _is_system_service_session():
        saved = {}
    else:
        for subkey, val_name, _exam_val in _WIN_NOTIF_FOCUS_KEYS:
            bkey = f"{subkey}\\{val_name}"
            meta = saved.get(bkey)
            try:
                if isinstance(meta, dict):
                    if meta.get("exists"):
                        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                            winreg.SetValueEx(key, val_name, 0, int(meta.get("type", winreg.REG_DWORD)), meta.get("value"))
                    else:
                        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                            try:
                                winreg.DeleteValue(key, val_name)
                            except FileNotFoundError:
                                pass
                else:
                    if val_name == "DisableNotificationCenter":
                        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                            try:
                                winreg.DeleteValue(key, val_name)
                            except FileNotFoundError:
                                pass
                    elif val_name == "ForegroundLockTimeout":
                        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                            winreg.SetValueEx(key, val_name, 0, winreg.REG_DWORD, 0)
            except OSError:
                pass

    if os.path.isfile(backup_path) and not _is_system_service_session():
        try:
            os.unlink(backup_path)
        except OSError:
            pass

    if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
        try:
            user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, ctypes.c_wchar_p("Policy"), 0x0002, 150, None)
        except Exception:
            pass


_suppress_tp_broadcast = False


def restore_touchpad_gestures() -> None:
    """
    Restore trackpad gestures, precision touchpad settings, and edge swipes on agent exit.
    Restores original types/values across HKCU and HKLM, and deletes values created by lockdown when orig is None.
    """
    if not IS_WINDOWS:
        return
    
    try:
        import winreg
        global _touchpad_orig_settings, _touchpad_orig_types

        def _restore_reg_keys(hive, subkey_path: str, key_names: Tuple[str, ...], key_prefix: str) -> None:
            try:
                key = winreg.OpenKey(hive, subkey_path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
            except OSError:
                return
            try:
                for k in key_names:
                    store_key = f"{key_prefix}_{k}"
                    if store_key in _touchpad_orig_settings:
                        orig = _touchpad_orig_settings[store_key]
                        if orig is None:
                            try:
                                winreg.DeleteValue(key, k)
                            except OSError:
                                pass
                        else:
                            vtype = _touchpad_orig_types.get(store_key, winreg.REG_DWORD)
                            winreg.SetValueEx(key, k, 0, vtype, orig)
                    elif not k.endswith("Action"):
                        try:
                            _, vtype = winreg.QueryValueEx(key, k)
                            winreg.SetValueEx(key, k, 0, vtype, 1)
                        except FileNotFoundError:
                            pass
            finally:
                winreg.CloseKey(key)

        # 1. Restore TouchGestureSetting
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Control Panel\Desktop",
                0,
                winreg.KEY_READ | winreg.KEY_SET_VALUE
            )
            if "TouchGestureSetting" in _touchpad_orig_settings:
                orig_tgs = _touchpad_orig_settings["TouchGestureSetting"]
                if orig_tgs is None:
                    try:
                        winreg.DeleteValue(key, "TouchGestureSetting")
                    except OSError:
                        pass
                else:
                    vtype = _touchpad_orig_types.get("TouchGestureSetting", winreg.REG_DWORD)
                    winreg.SetValueEx(key, "TouchGestureSetting", 0, vtype, orig_tgs)
            else:
                winreg.SetValueEx(key, "TouchGestureSetting", 0, winreg.REG_DWORD, 1)
            winreg.CloseKey(key)
        except Exception as exc:
            print(f"[TOUCHPAD] Could not restore TouchGestureSetting: {exc}")

        # 2. Restore PrecisionTouchPad settings (across HKCU and HKLM)
        ptp_keys = (
            "ThreeFingerSlideEnabled",
            "FourFingerSlideEnabled",
            "ThreeFingerTapEnabled",
            "FourFingerTapEnabled",
            "ThreeFingerSwipeEnabled",
            "FourFingerSwipeEnabled",
            "ThreeFingerSlideHorzAction",
            "ThreeFingerSlideVertAction",
            "FourFingerSlideHorzAction",
            "FourFingerSlideVertAction",
            "ThreeFingerHorzAction",
            "ThreeFingerUpAction",
            "ThreeFingerDownAction",
            "ThreeFingerTapAction",
            "FourFingerHorzAction",
            "FourFingerUpAction",
            "FourFingerDownAction",
            "FourFingerTapAction",
            "EnableEdgy",
            "AllowEdgeSwipe",
        )
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            _restore_reg_keys(
                hive,
                r"Software\Microsoft\Windows\CurrentVersion\PrecisionTouchPad",
                ptp_keys,
                f"{hive_name}_PTP",
            )

        # 2b. Restore ELAN SmartPad (ETDCtrl.exe) settings (across HKCU and HKLM)
        elan_keys = (
            "ThreeFinger_Swipe_Enable", "ThreeFinger_Tap_Enable", "ThreeFingerMove_Enable",
            "FourFinger_Swipe_Enable", "FourFinger_Tap_Enable", "FourFingerMove_Enable",
            "Edge_Swipe_Enable", "Mag_Enable", "Rotation_Enable",
            "3FingerSlideEnabled", "4FingerSlideEnabled",
            "3FingerTapEnabled", "4FingerTapEnabled",
            "SwitchWindow_Enable", "ShowDesktop_Enable"
        )
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            for elan_path, pfx in ((r"Software\Elantech\SmartPad", "ELAN_SmartPad"), (r"Software\Elantech\Gesture", "ELAN_Gesture")):
                _restore_reg_keys(hive, elan_path, elan_keys, f"{hive_name}_{pfx}")

        # 2c. Restore Synaptics Touchpad settings (across HKCU and HKLM)
        syn_keys = (
            "3FingerGestures", "4FingerGestures", "3FingerSwipe", "4FingerSwipe",
            "3FingerTap", "4FingerTap",
            "ThreeFingerAction", "FourFingerAction",
            "MultiFingerGestures", "ThreeFingerSwipeAction", "FourFingerSwipeAction"
        )
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            for syn_path, pfx in ((r"Software\Synaptics\SynTP\Defaults", "SYN_Defaults"), (r"Software\Synaptics\SynTPEnh", "SYN_Enh")):
                _restore_reg_keys(hive, syn_path, syn_keys, f"{hive_name}_{pfx}")

        # 2d. Restore ALPS Touchpad settings (across HKCU and HKLM)
        alps_keys = ("ThreeFingerGesture", "FourFingerGesture", "ThreeFingerSwipe", "FourFingerSwipe", "MultiFingerEnable")
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            for alps_path, pfx in ((r"Software\Alps\Apoint\Gesture", "ALPS_Gesture"), (r"Software\Alps\Apoint", "ALPS_Apoint")):
                _restore_reg_keys(hive, alps_path, alps_keys, f"{hive_name}_{pfx}")

        # 2e. Restore ASUS Smart Gesture settings (across HKCU and HKLM)
        asus_keys = ("ThreeFingerSwipe", "FourFingerSwipe", "ThreeFingerTap", "FourFingerTap")
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            _restore_reg_keys(hive, r"Software\ASUS\ASUS Smart Gesture", asus_keys, f"{hive_name}_ASUS")

        # 3. Restore EdgeUI policies (AllowEdgeSwipe, TurnOffMultitaskingGestures)
        for hive, hive_name in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            try:
                key = winreg.OpenKey(hive, r"SOFTWARE\Policies\Microsoft\Windows\EdgeUI", 0, winreg.KEY_SET_VALUE)
                for val_name in ("AllowEdgeSwipe", "TurnOffMultitaskingGestures"):
                    store_key = f"{hive_name}_{val_name}"
                    if store_key in _touchpad_orig_settings and _touchpad_orig_settings[store_key] is not None:
                        vtype = _touchpad_orig_types.get(store_key, winreg.REG_DWORD)
                        winreg.SetValueEx(key, val_name, 0, vtype, _touchpad_orig_settings[store_key])
                    else:
                        try:
                            winreg.DeleteValue(key, val_name)
                        except OSError:
                            pass
                winreg.CloseKey(key)
                try:
                    winreg.DeleteKey(hive, r"SOFTWARE\Policies\Microsoft\Windows\EdgeUI")
                except OSError:
                    pass
            except Exception:
                pass

        # 3b. Vendor touchpad daemons remain intact (no taskkill of ETDCtrl.exe, ETDCtrlHelper.exe, SynTPEnh.exe)
        pass

        # 4. Broadcast change via Win32 API and SPI_SETGESTUREVISUALIZATION (non-blocking to prevent Explorer freeze)
        try:
            user32 = ctypes.windll.user32
            # SPI_SETGESTUREVISUALIZATION = 0x201B (pvParam -> ULONG 0x1F = ON)
            gv_on = ctypes.c_ulong(0x1F)
            user32.SystemParametersInfoW(0x201B, 0, ctypes.byref(gv_on), 0x01)
            WM_SETTINGCHANGE = 0x001A
            if not _suppress_tp_broadcast:
                for param in ("PrecisionTouchPad", "TouchGestureSetting", "Policy"):
                    user32.SendNotifyMessageW(0xFFFF, WM_SETTINGCHANGE, 0, param)
        except Exception:
            pass

        # 5. Re-enable any PnP mouse/touchpad devices disabled during exam
        if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
            try:
                subprocess.run([
                    "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                    "try { Get-PnpDevice -Class Mouse, HIDClass -ErrorAction SilentlyContinue | Where-Object { $_.Status -in @('Error','Degraded','Unknown') } | Enable-PnpDevice -Confirm:$false -ErrorAction SilentlyContinue } catch {}"
                ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4, **_hidden_spawn_kwargs())
            except Exception:
                pass

        print("[TOUCHPAD] Three- and four-finger gestures and edge swipes restored")
        
    except Exception as exc:
        print(f"[TOUCHPAD] Could not restore gestures: {exc}")


def _attach_interactive_desktop() -> None:
    """Ensures current thread and process are attached to interactive desktop (winsta0\\default) without leaking Win32 handles."""
    if not IS_WINDOWS:
        return
    try:
        cur_winsta = user32.GetProcessWindowStation()
        cur_desk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
        hwinsta = user32.OpenWindowStationW("winsta0", False, 0x037F)
        if hwinsta:
            try:
                if hwinsta != cur_winsta:
                    user32.SetProcessWindowStation(hwinsta)
                hdesk = user32.OpenDesktopW("default", 0, False, 0x01FF)
                if hdesk:
                    try:
                        if hdesk != cur_desk:
                            user32.SetThreadDesktop(hdesk)
                    finally:
                        if hdesk != cur_desk:
                            user32.CloseDesktop(hdesk)
            finally:
                if hwinsta != cur_winsta:
                    user32.CloseWindowStation(hwinsta)
    except Exception:
        pass


def hide_taskbar_global() -> None:
    """Completely hide and disable the Windows Taskbar and Start button during the exam."""
    if not IS_WINDOWS:
        return
    # Under test execution, strictly prohibit finding or modifying live host desktop windows
    if (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")) and not hasattr(getattr(user32, "FindWindowW", None), "call_count"):
        return
    _attach_interactive_desktop()
    SWP_HIDE_FLAGS = 0x0080 | 0x0001 | 0x0002 | 0x0004  # SWP_HIDEWINDOW | SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER
    for cls_name in (
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "StartMenuExperienceHost",
        "XamlExplorerHostIslandWindow",
        "MultitaskingViewFrame",
        "TaskSwitcherWnd",
        "Shell_Flyout",
        "TopLevelWindowForOverflowXamlIsland",
    ):
        try:
            w = user32.FindWindowW(cls_name, None)
            if w and user32.IsWindowVisible(w):
                user32.ShowWindow(w, 0)  # SW_HIDE
                user32.EnableWindow(w, False)
                user32.SetWindowPos(w, 0, 0, 0, 0, 0, SWP_HIDE_FLAGS)
        except Exception:
            pass


def restore_taskbar_global() -> None:
    """Safely restore and re-enable the Windows Taskbar, Start button, Task Switcher, and Shell Windows upon exam conclusion."""
    if not IS_WINDOWS:
        return
    _attach_interactive_desktop()
    SWP_SHOW_FLAGS = 0x0040 | 0x0001 | 0x0002 | 0x0004  # SWP_SHOWWINDOW | SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER
    for cls_name in (
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "StartMenuExperienceHost",
        "XamlExplorerHostIslandWindow",
        "MultitaskingViewFrame",
        "TaskSwitcherWnd",
        "Shell_Flyout",
        "TopLevelWindowForOverflowXamlIsland",
    ):
        try:
            w = user32.FindWindowW(cls_name, None)
            if w:
                user32.ShowWindow(w, 5)  # SW_SHOW
                user32.EnableWindow(w, True)
                user32.SetWindowPos(w, 0, 0, 0, 0, 0, SWP_SHOW_FLAGS)
        except Exception:
            pass


def restore_topmost_windows() -> None:
    """Safely removes HWND_TOPMOST from all application windows upon exam conclusion."""
    if not IS_WINDOWS:
        return
    try:
        _attach_interactive_desktop()
        GWL_EXSTYLE = -20
        WS_EX_TOPMOST = 0x00000008
        HWND_NOTOPMOST = wintypes.HWND(-2)
        SWP_FLAGS = 0x0002 | 0x0001 | 0x0010  # SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE (never SWP_SHOWWINDOW)

        def enum_cb(hwnd, lparam):
            try:
                # Never touch or force-display hidden background/system windows
                if not user32.IsWindowVisible(hwnd):
                    return True
                ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
                if ex & WS_EX_TOPMOST:
                    buf = ctypes.create_unicode_buffer(256)
                    user32.GetClassNameW(hwnd, buf, 256)
                    if buf.value not in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "TaskSwitcherWnd", "MultitaskingViewFrame", "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow"):
                        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_FLAGS)
            except Exception:
                pass
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    except Exception:
        pass


# -----------------------------------------------------------------------------
# HTTP & SSL helper
# -----------------------------------------------------------------------------
_GLOBAL_CA_CERT: Optional[str] = None


def _find_ca_cert(explicit_path: Optional[str] = None, state_dir: Optional[str] = None) -> Optional[str]:
    """Resolves server_ca.crt path across known candidate locations."""
    candidates = []
    if explicit_path:
        candidates.append(explicit_path)
    if _GLOBAL_CA_CERT:
        candidates.append(_GLOBAL_CA_CERT)
    if state_dir:
        candidates.append(os.path.join(state_dir, "server_ca.crt"))
    candidates.extend([
        os.path.join(os.getcwd(), "server_ca.crt"),
        os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "server_ca.crt"),
        os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "UAIExam", "server_ca.crt"),
    ])
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(os.path.join(sys._MEIPASS, "server_ca.crt"))

    for p in candidates:
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    return None


def _create_ssl_context(ca_cert: Optional[str] = None, state_dir: Optional[str] = None) -> ssl.SSLContext:
    """Creates an SSL context validating against server_ca.crt if present, or system certs."""
    ca_path = _find_ca_cert(ca_cert, state_dir)
    insecure = os.environ.get("UAI_INSECURE_SSL", "").strip().lower() in ("1", "true", "yes")

    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    ctx = ssl.create_default_context()
    if ca_path:
        try:
            ctx.load_verify_locations(cafile=ca_path)
            return ctx
        except Exception:
            try:
                return ssl.create_default_context(cafile=ca_path)
            except Exception:
                pass

    # Frozen PyInstaller binaries on macOS (e.g. Python.org framework builds) can have
    # zero CAs in the default OpenSSL store; fall back to bundled certifi or OS CA bundles.
    try:
        stats = ctx.cert_store_stats()
        needs_fallback = int(stats.get("x509_ca", 0)) == 0
    except Exception:
        needs_fallback = False

    if needs_fallback:
        fallback_bundles = []
        try:
            import certifi  # type: ignore

            c_path = certifi.where()
            if c_path:
                fallback_bundles.append(c_path)
        except Exception:
            pass
        fallback_bundles.extend([
            "/etc/ssl/cert.pem",
            "/private/etc/ssl/cert.pem",
            "/etc/ssl/certs/ca-certificates.crt",
            "/etc/pki/tls/certs/ca-bundle.crt",
        ])
        for fb in fallback_bundles:
            if fb and os.path.isfile(fb):
                try:
                    ctx.load_verify_locations(cafile=fb)
                    return ctx
                except Exception:
                    pass
    return ctx


_MAC_CACHE: Optional[str] = None
_VIRTUAL_MAC_PREFIXES = ("00155d", "005056", "080027", "0a0027", "525400", "000569", "000c29", "001c14", "00163e", "001c42")


def _format_mac(clean_hex: str) -> str:
    return ":".join(clean_hex[i:i + 2].upper() for i in range(0, 12, 2))


def get_primary_mac_address() -> str:
    """Return the primary physical hardware MAC address formatted XX:XX:XX:XX:XX:XX."""
    global _MAC_CACHE
    if _MAC_CACHE is not None:
        return _MAC_CACHE
    candidates: List[str] = []
    if _HAVE_PSUTIL and psutil is not None:
        try:
            stats = psutil.net_if_stats()
            if_addrs = psutil.net_if_addrs()
            ranked: List[Tuple[int, str]] = []
            for iface, addrs in if_addrs.items():
                st = stats.get(iface)
                is_up = bool(st and getattr(st, "isup", False))
                low_name = str(iface or "").lower()
                is_loop = "loopback" in low_name or low_name == "lo"
                for addr in addrs:
                    raw = getattr(addr, "address", None)
                    if not raw:
                        continue
                    clean = re.sub(r"[^0-9a-f]", "", str(raw).lower())
                    if len(clean) != 12 or clean in ("000000000000", "ffffffffffff"):
                        continue
                    if int(clean, 16) == 0:
                        continue
                    # Prefer up physical interfaces over virtual/disconnected ones
                    prio = 0
                    if not is_up:
                        prio += 2
                    if is_loop:
                        prio += 8
                    if clean[:6] in _VIRTUAL_MAC_PREFIXES or any(v in low_name for v in ("vethernet", "docker", "wsl", "vmware", "virtualbox", "vbox", "utun", "awdl", "llw")):
                        prio += 4
                    ranked.append((prio, clean))
            ranked.sort(key=lambda item: item[0])
            for _prio, clean in ranked:
                if clean not in candidates:
                    candidates.append(clean)
        except Exception:
            pass
    try:
        node = uuid.getnode()
        if node and (node & 0x010000000000) == 0:  # ignore multicast random fallback if possible
            node_hex = f"{node:012x}".lower()
            if node_hex not in ("000000000000", "ffffffffffff") and node_hex not in candidates:
                candidates.append(node_hex)
        elif node and not candidates:
            node_hex = f"{node:012x}".lower()
            if node_hex not in ("000000000000", "ffffffffffff"):
                candidates.append(node_hex)
    except Exception:
        pass
    _MAC_CACHE = _format_mac(candidates[0]) if candidates else ""
    return _MAC_CACHE


def post_json(url: str, payload: Dict[str, Any], timeout: float = 6.0, ca_cert: Optional[str] = None, state_dir: Optional[str] = None) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "User-Agent": f"ExamProctor-Agent/{AGENT_VERSION}"}
    mac = get_primary_mac_address()
    if mac:
        req_headers["X-Device-MAC"] = mac
    req = urllib.request.Request(url, data=data, headers=req_headers)
    context = None
    if url.lower().startswith("https://"):
        context = _create_ssl_context(ca_cert, state_dir)
    with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


def post_multipart(url: str, fields: Dict[str, str], files: Dict[str, Tuple[str, bytes, str]], timeout: float = 10.0, ca_cert: Optional[str] = None, state_dir: Optional[str] = None) -> Dict[str, Any]:
    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
    lines = []
    for k, v in fields.items():
        lines.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
    for field_name, (filename, file_bytes, mime_type) in files.items():
        header = f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{filename}\"\r\nContent-Type: {mime_type}\r\n\r\n".encode("utf-8")
        lines.append(header + file_bytes + b"\r\n")
    lines.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(lines)

    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": f"ExamProctor-Agent/{AGENT_VERSION}",
            "Content-Length": str(len(body)),
        }
    )
    context = None
    if url.lower().startswith("https://"):
        context = _create_ssl_context(ca_cert, state_dir)
    with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
        return json.loads(resp.read().decode("utf-8") or "{}")


# -----------------------------------------------------------------------------
# Windows Win32 API Definitions & Keyboard Hook (64-bit safe)
# -----------------------------------------------------------------------------
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
WM_MOUSEHWHEEL = 0x020E
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_NCXBUTTONDOWN = 0x00AB
WM_NCXBUTTONUP = 0x00AC
VK = {
    "BACK": 0x08, "TAB": 0x09, "RETURN": 0x0D, "ESCAPE": 0x1B, "SPACE": 0x20,
    "PRIOR": 0x21, "NEXT": 0x22, "END": 0x23, "HOME": 0x24, "LEFT": 0x25, "UP": 0x26, "RIGHT": 0x27, "DOWN": 0x28,
    "SNAPSHOT": 0x2C, "INSERT": 0x2D, "DELETE": 0x2E,
    "LWIN": 0x5B, "RWIN": 0x5C, "APPS": 0x5D, "SLEEP": 0x5F,
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F6": 0x75, "F7": 0x76, "F8": 0x77,
    "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "SHIFT": 0x10, "LSHIFT": 0xA0, "RSHIFT": 0xA1,
    "CONTROL": 0x11, "LCONTROL": 0xA2, "RCONTROL": 0xA3,
    "MENU": 0x12, "LMENU": 0xA4, "RMENU": 0xA5,
    "BROWSER_BACK": 0xA6, "BROWSER_FORWARD": 0xA7, "BROWSER_REFRESH": 0xA8,
    "BROWSER_STOP": 0xA9, "BROWSER_SEARCH": 0xAA, "BROWSER_FAVORITES": 0xAB, "BROWSER_HOME": 0xAC,
    "LAUNCH_MAIL": 0xB4, "LAUNCH_MEDIA_SELECT": 0xB5, "LAUNCH_APP1": 0xB6, "LAUNCH_APP2": 0xB7,
}

LLKHF_EXTENDED = 0x01
LLKHF_LOWER_IL_INJECTED = 0x02
LLKHF_INJECTED = 0x10
LLKHF_ALTDOWN = 0x20
# Randomized per-process magic value so external automation cannot forge our escape/F11 injections
UAI_KEY_MAGIC = secrets.randbits(31) | 1

_agent: Optional["Watchdog"] = None
_hook_handle = None
_mouse_hook_handle = None
_hook_thread_id = 0
_winevent_hook = None
_winevent_proc_ref = None
_mouse_proc_ref = None
WM_QUIT = 0x0012

WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
ULONG_PTR = getattr(wintypes, "ULONG_PTR", ctypes.c_size_t)

class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR)
    ]

class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", wintypes.WCHAR * 32),
        ("DeviceString", wintypes.WCHAR * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", wintypes.WCHAR * 128),
        ("DeviceKey", wintypes.WCHAR * 128),
    ]

class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260)
    ]

class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]

LRESULT = ctypes.c_ssize_t
HOOKPROC = WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
WNDENUMPROC = WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
MONITORENUMPROC = WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

WINEVENTPROC = WINFUNCTYPE(
    None,
    wintypes.HANDLE,    # hWinEventHook
    wintypes.DWORD,     # event
    wintypes.HWND,      # hwnd
    ctypes.c_long,      # idObject
    ctypes.c_long,      # idChild
    wintypes.DWORD,     # idEventThread
    wintypes.DWORD      # dwmsEventTime
)

if IS_WINDOWS:
    # 64-bit safe GetWindowLongPtrW & SetWindowLongPtrW
    GetWindowLongPtrW = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    GetWindowLongPtrW.restype = ctypes.c_ssize_t

    SetWindowLongPtrW = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    SetWindowLongPtrW.restype = ctypes.c_ssize_t

    user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = ctypes.c_void_p
    user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL

    WINEVENTPROC = ctypes.WINFUNCTYPE(
        None,
        wintypes.HANDLE,    # hWinEventHook
        wintypes.DWORD,     # event
        wintypes.HWND,      # hwnd
        ctypes.c_long,      # idObject
        ctypes.c_long,      # idChild
        wintypes.DWORD,     # idEventThread
        wintypes.DWORD      # dwmsEventTime
    )
    user32.SetWinEventHook.argtypes = [
        wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE,
        WINEVENTPROC, wintypes.DWORD, wintypes.DWORD, wintypes.UINT
    ]
    user32.SetWinEventHook.restype = wintypes.HANDLE
    user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    user32.UnhookWinEvent.restype = wintypes.BOOL

    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetFocus.argtypes = [wintypes.HWND]
    user32.SetFocus.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
    user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    user32.SystemParametersInfoW.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL
    user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR, wintypes.UINT, wintypes.UINT, ctypes.POINTER(wintypes.DWORD)]
    user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    user32.SendNotifyMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR]
    user32.SendNotifyMessageW.restype = wintypes.BOOL
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.CountClipboardFormats.argtypes = []
    user32.CountClipboardFormats.restype = ctypes.c_int
    user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.EnumDisplayDevicesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD]
    user32.EnumDisplayDevicesW.restype = wintypes.BOOL
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, MONITORENUMPROC, wintypes.LPARAM]
    user32.EnumDisplayMonitors.restype = wintypes.BOOL
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetProcessWindowStation.argtypes = []
    user32.GetProcessWindowStation.restype = wintypes.HANDLE
    user32.OpenWindowStationW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD]
    user32.OpenWindowStationW.restype = wintypes.HANDLE
    user32.SetProcessWindowStation.argtypes = [wintypes.HANDLE]
    user32.SetProcessWindowStation.restype = wintypes.BOOL
    user32.CloseWindowStation.argtypes = [wintypes.HANDLE]
    user32.CloseWindowStation.restype = wintypes.BOOL
    user32.RegisterClassW.argtypes = [ctypes.c_void_p]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.GetDisplayConfigBufferSizes.argtypes = [wintypes.UINT, ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT)]
    user32.GetDisplayConfigBufferSizes.restype = ctypes.c_long
    user32.QueryDisplayConfig.argtypes = [wintypes.UINT, ctypes.POINTER(wintypes.UINT), ctypes.c_void_p, ctypes.POINTER(wintypes.UINT), ctypes.c_void_p, ctypes.c_void_p]
    user32.QueryDisplayConfig.restype = ctypes.c_long
    user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    user32.MessageBoxW.restype = ctypes.c_int

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    kernel32.ProcessIdToSessionId.restype = wintypes.BOOL
    kernel32.GetLogicalDrives.argtypes = []
    kernel32.GetLogicalDrives.restype = wintypes.DWORD
    kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetDriveTypeW.restype = wintypes.UINT
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.SetConsoleCtrlHandler.argtypes = [ctypes.c_void_p, wintypes.BOOL]
    kernel32.SetConsoleCtrlHandler.restype = wintypes.BOOL
    kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    kernel32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetConsoleMode.restype = wintypes.BOOL
    kernel32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.SetConsoleMode.restype = wintypes.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL

    try:
        dwmapi = ctypes.WinDLL("dwmapi")
        dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    except OSError:
        dwmapi = None
else:
    ULONG_PTR = ctypes.c_size_t
    dwmapi = None
    GetWindowLongPtrW = lambda *_args, **_kwargs: 0  # noqa: E731
    SetWindowLongPtrW = lambda *_args, **_kwargs: 0  # noqa: E731

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", ctypes.c_uint32),
            ("scanCode", ctypes.c_uint32),
            ("flags", ctypes.c_uint32),
            ("time", ctypes.c_uint32),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_uint32),
            ("DeviceName", ctypes.c_wchar * 32),
            ("DeviceString", ctypes.c_wchar * 128),
            ("StateFlags", ctypes.c_uint32),
            ("DeviceID", ctypes.c_wchar * 128),
            ("DeviceKey", ctypes.c_wchar * 128),
        ]

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32),
            ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_uint32),
            ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_wchar * 260),
        ]


def force_window_foreground(hwnd: int) -> bool:
    """Forces the target HWND to the foreground on Windows 10/11 by bypassing
    the Foreground Activation Lock via Thread Input Queue attachment, Alt-key state
    injection, and DWM Z-order elevation, locking it as HWND_TOPMOST.
    """
    if not IS_WINDOWS or not hwnd:
        return False
    is_mock = hasattr(getattr(user32, "SetWindowPos", None), "call_count")
    if (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")) and not is_mock:
        return False
    if not user32.IsWindow(hwnd):
        return False

    current_fg = user32.GetForegroundWindow()
    if current_fg == hwnd:
        # Preserve topmost without SWP_SHOWWINDOW churn that triggers DWM/compositor flicker
        if (GetWindowLongPtrW(hwnd, -20) & 0x0008) == 0:
            user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        return True

    curr_thread_id = kernel32.GetCurrentThreadId()
    fg_thread_id = user32.GetWindowThreadProcessId(current_fg, None) if current_fg else 0
    target_thread_id = user32.GetWindowThreadProcessId(hwnd, None)

    attached_fg = False
    attached_target = False
    if fg_thread_id and fg_thread_id != curr_thread_id:
        attached_fg = bool(user32.AttachThreadInput(curr_thread_id, fg_thread_id, True))
    if target_thread_id and target_thread_id != curr_thread_id:
        attached_target = bool(user32.AttachThreadInput(curr_thread_id, target_thread_id, True))

    old_timeout = wintypes.DWORD()
    user32.SystemParametersInfoW(0x2000, 0, ctypes.byref(old_timeout), 0)  # SPI_GETFOREGROUNDLOCKTIMEOUT
    user32.SystemParametersInfoW(0x2001, 0, None, 0)  # Temporary timeout=0 without registry/broadcast churn

    try:
        # Simulate Alt keydown/keyup to unlock foreground activation heuristic
        user32.keybd_event(VK["MENU"], 0, 0, UAI_KEY_MAGIC)
        user32.keybd_event(VK["MENU"], 0, 0x0002, UAI_KEY_MAGIC)

        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
        else:
            rc = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rc))
            sw = int(user32.GetSystemMetrics(0) or 0)
            sh = int(user32.GetSystemMetrics(1) or 0)
            already_fs = sw > 0 and sh > 0 and (rc.right - rc.left) >= sw and (rc.bottom - rc.top) >= sh
            if not already_fs:
                user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE only if not already fullscreen

        user32.BringWindowToTop(hwnd)
        # Keep HWND_TOPMOST without SWP_SHOWWINDOW when already visible to prevent desktop flash over QtWebEngine
        user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        user32.SetForegroundWindow(hwnd)
        # Focus embedded Chromium render child when present rather than stealing DOM focus onto Qt's outer frame
        try:
            focus_target = user32.FindWindowExW(hwnd, None, "Chrome_WidgetWin_0", None) or hwnd
            render_child = user32.FindWindowExW(focus_target, None, "Chrome_RenderWidgetHostHWND", None)
            user32.SetFocus(render_child or focus_target)
        except Exception:
            user32.SetFocus(hwnd)
    finally:
        user32.SystemParametersInfoW(0x2001, 0, ctypes.c_void_p(old_timeout.value), 0)
        if attached_fg:
            user32.AttachThreadInput(curr_thread_id, fg_thread_id, False)
        if attached_target:
            user32.AttachThreadInput(curr_thread_id, target_thread_id, False)

    return user32.GetForegroundWindow() == hwnd


# -----------------------------------------------------------------------------
# Windows Bluetooth Radio control (WinRT Windows.Devices.Radios.Radio)
# -----------------------------------------------------------------------------
def _win_bluetooth_radio_set(turn_on: bool, state_dir: str = "") -> Dict[str, Any]:
    """Turn Windows Bluetooth Radio Off or On via WinRT Windows.Devices.Radios.Radio."""
    result: Dict[str, Any] = {"ok": False, "was_on": False, "changed": False, "names": []}
    if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
        return result
    target_state = "On" if turn_on else "Off"
    ps_script = (
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime\n"
        "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
        "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
        "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]\n"
        "function Await($WinRtTask, $ResultType) {\n"
        "  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)\n"
        "  $netTask = $asTask.Invoke($null, @($WinRtTask))\n"
        "  $netTask.Wait(4000) | Out-Null\n"
        "  $netTask.Result\n"
        "}\n"
        "[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null\n"
        "[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null\n"
        "[Windows.Devices.Radios.RadioState,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null\n"
        "[Windows.Devices.Radios.RadioKind,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null\n"
        "$acc = Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus])\n"
        "$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])\n"
        "foreach ($r in ($radios | Where-Object { $_.Kind -eq [Windows.Devices.Radios.RadioKind]::Bluetooth })) {\n"
        "  $prev = $r.State.ToString()\n"
        f"  $want = [Windows.Devices.Radios.RadioState]::{target_state}\n"
        "  $chg = $false\n"
        "  if ($r.State -ne $want) {\n"
        "    $st = Await ($r.SetStateAsync($want)) ([Windows.Devices.Radios.RadioAccessStatus])\n"
        "    $chg = ($st -eq [Windows.Devices.Radios.RadioAccessStatus]::Allowed)\n"
        "  }\n"
        "  Write-Output ($r.Name + '|' + $prev + '|' + $chg)\n"
        "}\n"
    )
    try:
        enc = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, text=True, timeout=12, **_hidden_spawn_kwargs()
        )
        for line in (proc.stdout or "").splitlines():
            parts = line.strip().split("|")
            if len(parts) >= 3:
                result["ok"] = True
                result["names"].append(parts[0])
                if parts[1].lower() == "on":
                    result["was_on"] = True
                if parts[2].lower() == "true":
                    result["changed"] = True
    except Exception:
        pass
    if state_dir:
        bt_state_path = os.path.join(state_dir, "orig_bt_radio.json")
        if not turn_on and result["was_on"] and not os.path.exists(bt_state_path):
            try:
                os.makedirs(state_dir, exist_ok=True)
                with open(bt_state_path, "w", encoding="utf-8") as bf:
                    json.dump({"was_on": True}, bf)
            except OSError:
                pass
        elif turn_on and os.path.exists(bt_state_path):
            try:
                os.unlink(bt_state_path)
            except OSError:
                pass
    return result


# -----------------------------------------------------------------------------
# System volume (Core Audio, IAudioEndpointVolume) - kept at 100% and unmuted
# -----------------------------------------------------------------------------
class _AudioVolume:
    """Reads / forces / restores the master volume of the default playback device.

    All COM calls go through the raw vtable, so no third-party package is needed.
    """

    _CLSID = "BCDE0395-E52F-467C-8E3D-C4579291692E"     # MMDeviceEnumerator
    _IID_ENUM = "A95664D2-9614-4F35-A746-DE8DB63617E6"  # IMMDeviceEnumerator
    _IID_VOL = "5CDF2C82-841E-4546-9722-0CF74078229A"   # IAudioEndpointVolume

    def __init__(self) -> None:
        self._tls = threading.local()

    @staticmethod
    def _guid(text: str):
        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]
        u = uuid.UUID(text)
        return GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))

    @staticmethod
    def _call(ptr, index: int, *args_with_types, check: bool = True):
        if not ptr:
            raise OSError("Null COM pointer")
        vtbl = ctypes.cast(ctypes.c_void_p(ptr), ctypes.POINTER(ctypes.c_void_p))[0]
        if not vtbl:
            raise OSError("Null COM vtable")
        fn = ctypes.cast(ctypes.c_void_p(vtbl), ctypes.POINTER(ctypes.c_void_p))[index]
        types = [t for t, _ in args_with_types]
        proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)
        hr = proto(fn)(ptr, *[v for _, v in args_with_types])
        if check and hr != 0:
            raise OSError(f"COM call {index} failed (HRESULT {hr & 0xFFFFFFFF:#x})")

    def _open(self):
        ole32 = ctypes.WinDLL("ole32")
        if not getattr(self._tls, "co_init", False):
            # COINIT_APARTMENTTHREADED (2) / MTA (0) safe per-thread init; RPC_E_CHANGED_MODE is usable on Qt STA threads
            ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
            ole32.CoInitializeEx.restype = ctypes.c_long
            hr_init = ole32.CoInitializeEx(None, 0)
            if (hr_init & 0xFFFFFFFF) not in (0, 1, 0x80010106):
                raise OSError(f"CoInitializeEx failed ({hr_init & 0xFFFFFFFF:#x})")
            self._tls.co_init = True
        clsid, iid_enum, iid_vol = self._guid(self._CLSID), self._guid(self._IID_ENUM), self._guid(self._IID_VOL)
        enum = ctypes.c_void_p()
        ole32.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        ole32.CoCreateInstance.restype = ctypes.c_long
        hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 23, ctypes.byref(iid_enum), ctypes.byref(enum))
        if hr != 0 or not enum.value:
            raise OSError(f"CoCreateInstance MMDeviceEnumerator failed ({hr & 0xFFFFFFFF:#x})")
        dev, vol = ctypes.c_void_p(), ctypes.c_void_p()
        try:
            self._call(enum.value, 4, (ctypes.c_int, 0), (ctypes.c_int, 0), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(dev)))
            self._call(dev.value, 3, (ctypes.c_void_p, ctypes.addressof(iid_vol)), (ctypes.c_ulong, 23), (ctypes.c_void_p, None), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(vol)))
        finally:
            for p in (dev, enum):
                if p.value:
                    try:
                        self._call(p.value, 2, check=False)
                    except Exception:
                        pass
        return vol

    def get(self) -> Tuple[float, bool]:
        """-> (level 0..1, muted)"""
        vol = self._open()
        try:
            level, muted = ctypes.c_float(), ctypes.c_int()
            self._call(vol.value, 9, (ctypes.POINTER(ctypes.c_float), ctypes.byref(level)))
            self._call(vol.value, 15, (ctypes.POINTER(ctypes.c_int), ctypes.byref(muted)))
            return float(level.value), bool(muted.value)
        finally:
            if vol.value:
                try:
                    self._call(vol.value, 2, check=False)
                except Exception:
                    pass

    def force_full(self) -> None:
        vol = self._open()
        try:
            self._call(vol.value, 7, (ctypes.c_float, 1.0), (ctypes.c_void_p, None))
            self._call(vol.value, 14, (ctypes.c_int, 0), (ctypes.c_void_p, None))
        finally:
            if vol.value:
                try:
                    self._call(vol.value, 2, check=False)
                except Exception:
                    pass

    def restore(self, level: float, muted: bool) -> None:
        """Restores original workstation volume and mute state on teardown."""
        vol = self._open()
        try:
            self._call(vol.value, 7, (ctypes.c_float, float(level)), (ctypes.c_void_p, None))
            self._call(vol.value, 14, (ctypes.c_int, 1 if muted else 0), (ctypes.c_void_p, None))
        finally:
            if vol.value:
                try:
                    self._call(vol.value, 2, check=False)
                except Exception:
                    pass


VOLUME_KEYS = (0xAD, 0xAE, 0xAF)  # mute, volume down, volume up


def _down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _foreground_pid() -> int:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _keyboard_proc(n_code, w_param, l_param):
    """O(1) memory-only keystroke filter for WH_KEYBOARD_LL.

    Blocks all prohibited navigation, shell combos, and bypass shortcuts.
    Carefully handles AltGr chords to avoid false positive blocks on international keyboards.
    """
    if n_code >= 0 and _agent is not None and _agent.enforcing:
        kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        vk = kb.vkCode
        flags = kb.flags

        # Allow agent's own injected control keys (switcher dismissal VK_ESCAPE, foreground unlock VK_MENU, fullscreen VK_F11)
        if (flags & LLKHF_INJECTED) and kb.dwExtraInfo == UAI_KEY_MAGIC:
            return user32.CallNextHookEx(_hook_handle, n_code, w_param, l_param)

        # Prevent Windows Start Menu popup upon releasing Win key
        if w_param in (0x0101, 0x0105):  # WM_KEYUP, WM_SYSKEYUP
            if vk in (VK["LWIN"], VK["RWIN"]):
                return 1
            return user32.CallNextHookEx(_hook_handle, n_code, w_param, l_param)

        if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
            alt = bool(flags & LLKHF_ALTDOWN) or _down(VK["MENU"])
            ctrl = _down(VK["CONTROL"])
            shift = _down(VK["SHIFT"])
            win = _down(VK["LWIN"]) or _down(VK["RWIN"]) or (vk in (VK["LWIN"], VK["RWIN"]))
            blocked = None

            # 1. Volume keys and Hardware app/browser/multimedia launcher keys: swallow silently with zero anomaly
            HARDWARE_KEYS = {0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xAB, 0xAC, 0x5F}
            if vk in HARDWARE_KEYS:
                return 1

            # 2. System task switching, menu escapes, and window management
            if vk == VK["TAB"] and alt:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Alt+Tab blocked", "Window switching is not allowed.")
            elif vk == VK["ESCAPE"] and alt:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Alt+Esc blocked", "Window cycling is disabled.")
            elif vk == VK["ESCAPE"] and (ctrl or shift):
                if ctrl and shift:
                    desc = "Ctrl+Shift+Esc blocked"
                    if not isinstance(_agent, Watchdog):
                        kill_task_manager()
                elif shift:
                    desc = "Shift+Esc (Browser Task Manager) blocked"
                else:
                    desc = "Ctrl+Esc blocked"
                blocked = ("KEYBOARD_TRAP_BLOCKED", desc, "Task Manager is prohibited.")
            elif vk == VK["F4"] and alt:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Alt+F4 blocked", "Closing the examination window is disabled.")
            elif vk == VK["F4"] and ctrl:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Ctrl+F4 blocked", "Closing tabs is disabled.")
            elif vk == VK["SPACE"] and alt:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Alt+Space blocked", "System menu is disabled.")
            elif vk == VK["RETURN"] and alt:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Alt+Enter blocked", "Display switching is disabled.")
            elif (vk in (VK["LEFT"], VK["RIGHT"])) and alt:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Alt+Arrow history navigation blocked", "History navigation is disabled.")
            elif alt and vk == VK["HOME"]:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Alt+Home blocked", "Homepage navigation is disabled.")
            elif alt and not ctrl and not _down(VK["RMENU"]) and vk in (ord("Z"), ord("R")):
                blocked = ("SCREENSHOT_ATTEMPT_BLOCKED", f"Alt+{chr(vk)} (GPU overlay shortcut) blocked", "Screen overlay shortcuts are prohibited.")
            elif ctrl and alt and not _down(VK["RMENU"]) and (vk in (VK["F12"], VK["F11"], VK["F8"], VK["UP"], VK["DOWN"], VK["LEFT"], VK["RIGHT"]) or ord("0") <= vk <= ord("9")):
                return 1  # Swallow Intel graphics and display orientation hotkeys silently without anomaly
            elif win:
                if shift and vk == ord("S"):
                    blocked = ("SCREENSHOT_ATTEMPT_BLOCKED", "Win+Shift+S blocked", "Screenshots are prohibited.")
                elif vk == VK["SNAPSHOT"]:
                    blocked = ("SCREENSHOT_ATTEMPT_BLOCKED", "Win+PrintScreen blocked", "Screenshots are prohibited.")
                elif vk == VK["TAB"]:
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+Tab blocked", "Task switching is disabled.")
                elif ctrl and (vk in (ord("D"), VK["LEFT"], VK["RIGHT"], VK["F4"])):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Virtual Desktop shortcut blocked", "Virtual Desktops are prohibited.")
                elif vk == ord("R"):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+R (Run dialog) blocked", "Run command is disabled.")
                elif vk == ord("E"):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+E (File Explorer) blocked", "File Explorer is disabled.")
                elif vk == ord("L"):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+L (Lock Workstation) blocked", "Locking workstation is disabled.")
                elif vk == ord("X"):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+X (Power Menu) blocked", "Quick Link menu is disabled.")
                elif vk == ord("V"):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+V (Clipboard History) blocked", "Clipboard history is disabled.")
                elif vk in (ord("D"), ord("M")):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Desktop shortcut blocked", "Minimizing is disabled.")
                elif vk == ord("P"):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+P (Display Project) blocked", "External displays are prohibited.")
                elif vk == ord("I"):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+I (Settings) blocked", "System settings are disabled.")
                elif vk == ord("A"):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+A (Action Center) blocked", "Action Center is disabled.")
                elif vk in (ord("G"), ord("W"), ord("N"), ord("Z"), ord("K"), ord("H"), VK["SPACE"]):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Windows overlay/shell shortcut blocked", "Windows overlay shortcuts are disabled.")
                elif ord("1") <= vk <= ord("9"):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", f"Win+{chr(vk)} taskbar switch blocked", "Taskbar switching is disabled.")
                elif vk in (ord("S"), ord("Q")):
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Win+S (Search) blocked", "Search is disabled.")
                else:
                    blocked = ("KEYBOARD_TRAP_BLOCKED", "Windows key blocked", "Windows shortcuts are disabled.")
            elif vk == VK["SNAPSHOT"]:
                desc = "Alt+PrintScreen blocked" if alt else "PrintScreen blocked"
                blocked = ("SCREENSHOT_ATTEMPT_BLOCKED", desc, "Screenshots are prohibited.")
            # 3. Browser DevTools & Inspection shortcuts
            elif vk == VK["F12"] or (ctrl and shift and not alt and vk in (ord("I"), ord("J"), ord("C"), ord("M"), ord("K"), ord("E"), ord("P"))) or (ctrl and not alt and vk == ord("U")):
                blocked = ("DEVTOOLS_ATTEMPT", "DevTools shortcut blocked (OS)", "Developer tools are prohibited.")
            # 4. Function keys (F1 - F24) & browser navigation bypasses
            elif vk == VK["F1"]:
                blocked = ("FUNCTION_KEY_ATTEMPT", "F1 (Help) blocked (OS)", "Help is disabled.")
            elif vk == VK["F11"]:
                blocked = ("FUNCTION_KEY_ATTEMPT", "F11 blocked: Fullscreen toggle is disabled (OS)", "Fullscreen toggle is disabled.")
            elif 0x7C <= vk <= 0x87:
                # OEM / Copilot / hardware multimedia keys (F13-F24): swallow silently without false anomaly
                return 1
            elif VK["F1"] <= vk <= VK["F12"]:
                f_num = vk - VK["F1"] + 1
                blocked = ("FUNCTION_KEY_ATTEMPT", f"Function key F{f_num} pressed (OS)", f"Function key F{f_num} is disabled.")
            elif (alt and not _down(VK["RMENU"]) and vk == ord("D")) or (ctrl and not alt and vk in (ord("L"), ord("E"), ord("K"))):
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Address bar / search shortcut blocked", "Navigation is disabled.")
            # 5. Context menu key and Shift+F10
            elif vk == VK["APPS"] or (shift and vk == VK["F10"]):
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Context menu blocked", "Context menu is disabled.")
            # 6. Tab switching and browser navigation shortcuts
            elif vk == VK["TAB"] and ctrl:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Ctrl+Tab blocked", "Switching tabs is not allowed.")
            elif ctrl and (vk in (VK["PRIOR"], VK["NEXT"])):
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Ctrl+PageUp/Down tab switch blocked", "Switching tabs is not allowed.")
            elif ctrl and not alt and ord("1") <= vk <= ord("9"):
                blocked = ("KEYBOARD_TRAP_BLOCKED", f"Ctrl+{chr(vk)} tab switch blocked", "Switching tabs is not allowed.")
            elif ctrl and shift and vk == VK["DELETE"]:
                blocked = ("KEYBOARD_TRAP_BLOCKED", "Ctrl+Shift+Delete blocked", "Clearing browsing data is disabled.")
            elif ctrl and shift and vk in (ord("B"), ord("O"), ord("Y")):
                blocked = ("KEYBOARD_TRAP_BLOCKED", f"Ctrl+Shift+{chr(vk)} blocked", "Browser toolbars are disabled.")
            elif ctrl and not alt and vk in (ord("T"), ord("N"), ord("W"), ord("Q")):
                pref = "Ctrl+Shift+" if shift else "Ctrl+"
                blocked = ("KEYBOARD_TRAP_BLOCKED", f"{pref}{chr(vk)} blocked", "That shortcut is disabled.")
            elif ctrl and not alt and vk == ord("S") and _agent and _agent.is_browser_foreground():
                pass  # the exam IDE's Ctrl+S "Save all" must reach the page without OS hook interception
            elif ctrl and not alt and vk in (ord("O"), ord("P"), ord("S"), ord("H"), ord("J"), ord("R")):
                blocked = ("KEYBOARD_TRAP_BLOCKED", f"Ctrl+{chr(vk)} dialog/reload blocked", "")
            # 7. AltGr-aware Clipboard Paste Blocking (Ctrl+V & Shift+Insert strictly disabled; Ctrl+C stays enabled for SIGINT)
            elif shift and vk == VK["INSERT"]:
                blocked = ("CLIPBOARD_PASTE_BLOCKED", "Shift+Insert paste blocked (OS)", "Pasting is prohibited.")
            elif vk == ord("V"):
                is_rmenu = _down(VK["RMENU"])
                if ctrl and not is_rmenu:
                    blocked = ("CLIPBOARD_PASTE_BLOCKED", "Ctrl+V paste blocked (OS)", "Pasting (Ctrl+V) is disabled.")
            elif vk == ord("X"):
                is_rmenu = _down(VK["RMENU"])
                is_lmenu = _down(VK["LMENU"])
                if ctrl:
                    if is_rmenu:
                        pass
                    elif is_lmenu or not (_agent and _agent.is_browser_foreground()):
                        blocked = ("CLIPBOARD_PASTE_BLOCKED", "Cut shortcut blocked (OS)", "Pasting is prohibited.")

            # 8. Filter unauthorized synthetic keystrokes and OEM touchpad driver injections
            # Executed only after all prohibited shortcut checks above pass.
            if not blocked and (flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED)) and vk not in (VK["MENU"], VK["LMENU"], VK["RMENU"]):
                is_common_edit = (
                    vk in (
                        ord("C"), ord("S"), ord("A"), ord("Z"), ord("Y"),
                        VK["BACK"], VK["TAB"], VK["RETURN"], VK["DELETE"],
                        VK["SHIFT"], VK["LSHIFT"], VK["RSHIFT"],
                        VK["CONTROL"], VK["LCONTROL"], VK["RCONTROL"],
                        0x14, 0xE5, 0xE7,  # VK_CAPITAL, VK_PROCESSKEY, VK_PACKET
                    )
                    or (0x30 <= vk <= 0x5A and not ctrl)  # 0-9, A-Z typing (on-screen/accessibility)
                    or (VK["SPACE"] <= vk <= VK["DOWN"])
                    or (0x60 <= vk <= 0x6F)  # Numpad digits & operators
                    or (0xBA <= vk <= 0xDF or vk == 0xE2)  # Standard OEM punctuation
                )
                allowed_injected = (
                    (is_common_edit and not (alt or win))
                    or (ctrl and not (alt or win) and vk in (
                        ord("C"), ord("S"), ord("A"), ord("Z"), ord("Y"),
                    ))
                )
                if allowed_injected:
                    return user32.CallNextHookEx(_hook_handle, n_code, w_param, l_param)
                blocked = ("KEYBOARD_INJECTION_BLOCKED", f"Injected synthetic keystroke blocked: VK {hex(vk)}", "")

            if blocked:
                warn_text = blocked[2] if len(blocked) > 2 else ""
                if isinstance(_agent, Watchdog):
                    try:
                        _agent._hook_q.put_nowait((blocked[0], blocked[1], vk == VK["ESCAPE"] and ctrl and shift, warn_text))
                    except Exception:
                        pass
                else:
                    if hasattr(type(_agent), "record_blocked_key"):
                        _agent.record_blocked_key(blocked[0], blocked[1], warn_text)
                    else:
                        _agent.report(blocked[0], blocked[1])
                    try:
                        _agent.clear_clipboard()
                    except Exception:
                        pass
                return 1

    return user32.CallNextHookEx(_hook_handle, n_code, w_param, l_param)


def _mouse_proc(n_code: int, w_param: int, l_param: int) -> int:
    """O(1) low-level mouse hook to block trackpad horizontal swipe & mouse back/forward buttons."""
    if n_code >= 0 and _agent is not None and _agent.enforcing:
        # 1. Swallowing WM_MOUSEHWHEEL completely blocks trackpad 2/3-finger horizontal gestures
        # from triggering Chromium overscroll history navigation or horizontal pan bypasses.
        if w_param == WM_MOUSEHWHEEL:
            return 1
        # 2. Block hardware/driver Back & Forward navigation buttons (XBUTTON1 / XBUTTON2)
        if w_param in (WM_XBUTTONDOWN, WM_XBUTTONUP, WM_NCXBUTTONDOWN, WM_NCXBUTTONUP):
            return 1
    return user32.CallNextHookEx(_mouse_hook_handle, n_code, w_param, l_param)


# -----------------------------------------------------------------------------
# Win32 Isolated Exam Desktop Manager (CreateDesktopW / SwitchDesktop)
# -----------------------------------------------------------------------------
class DesktopIsolationManager:
    """Manages an isolated Win32 Desktop (CreateDesktopW / SwitchDesktop) for BYOD exam security."""

    def __init__(self, desktop_name: str = "SecureExamDesktop") -> None:
        self.desktop_name = desktop_name
        self.h_orig_desktop = None
        self.h_exam_desktop = None
        self.is_isolated = False

    def enter(self) -> bool:
        if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
            return False
        try:
            GENERIC_ALL = 0x10000000
            user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
            user32.CreateDesktopW.restype = wintypes.HDESK
            user32.OpenDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            user32.OpenDesktopW.restype = wintypes.HDESK
            user32.SwitchDesktop.argtypes = [wintypes.HDESK]
            user32.SwitchDesktop.restype = wintypes.BOOL
            user32.CloseDesktop.argtypes = [wintypes.HDESK]
            user32.CloseDesktop.restype = wintypes.BOOL
            user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
            user32.GetThreadDesktop.restype = wintypes.HDESK
            user32.SetThreadDesktop.argtypes = [wintypes.HDESK]
            user32.SetThreadDesktop.restype = wintypes.BOOL

            tid = kernel32.GetCurrentThreadId()
            self.h_orig_desktop = user32.GetThreadDesktop(tid)
            self.h_exam_desktop = user32.CreateDesktopW(self.desktop_name, None, None, 0, GENERIC_ALL, None)
            if not self.h_exam_desktop:
                self.h_exam_desktop = user32.OpenDesktopW(self.desktop_name, 0, False, GENERIC_ALL)
            if self.h_exam_desktop:
                user32.SetThreadDesktop(self.h_exam_desktop)
                user32.SwitchDesktop(self.h_exam_desktop)
                self.is_isolated = True
                print(f"[DESKTOP] Switched to isolated desktop '{self.desktop_name}'.")
                return True
        except Exception as exc:
            print(f"[DESKTOP] Could not isolate desktop: {exc}")
        return False

    def exit(self) -> None:
        if not self.is_isolated:
            return
        try:
            if self.h_orig_desktop:
                user32.SwitchDesktop(self.h_orig_desktop)
                user32.SetThreadDesktop(self.h_orig_desktop)
            if self.h_exam_desktop:
                user32.CloseDesktop(self.h_exam_desktop)
                self.h_exam_desktop = None
            self.is_isolated = False
            print("[DESKTOP] Restored original desktop.")
        except Exception as exc:
            print(f"[DESKTOP] Error restoring desktop: {exc}")


# -----------------------------------------------------------------------------
# Watchdog
# -----------------------------------------------------------------------------
class Watchdog:
    def __init__(self, server: str, slot_id: str, roll: str, key: str, state_dir: Optional[str] = None, ca_cert: Optional[str] = None, isolated_desktop: bool = False):
        server_str = server.strip().rstrip("/")
        if not server_str.startswith("http://") and not server_str.startswith("https://"):
            server_str = f"http://{server_str}"
        self.server = server_str
        self._server_host = urllib.parse.urlsplit(self.server).netloc.lower()
        self.slot_id = slot_id
        self.roll = roll.upper()
        self.key = key
        if not state_dir:
            if IS_WINDOWS:
                state_dir = os.path.join(os.environ.get("ProgramData", "C:\\ProgramData"), "UAIExam")
            else:
                state_dir = os.path.join(os.path.expanduser("~"), ".uai_exam")
        self.state_dir = state_dir
        self._stopped = False
        self._blanker_rects: Optional[List[Tuple[int, int, int, int]]] = None
        self._blanker_lock = threading.Lock()
        self._blanker_thread: Optional[threading.Thread] = None
        self._blanker_stop_ev = threading.Event()
        self.ca_cert = ca_cert
        self.isolated_desktop = isolated_desktop
        self._desktop_isolation = DesktopIsolationManager() if (isolated_desktop and IS_WINDOWS) else None
        if self._desktop_isolation:
            self._desktop_isolation.enter()
        self.running = True
        self.enforcing = True
        self.events: deque = deque(maxlen=500)
        self.throttle: Dict[str, float] = {}
        self._fn_key_hits: deque = deque(maxlen=32)
        self._restricted_key_hits: deque = deque(maxlen=32)
        self._last_fn_hit_ts: float = 0.0
        self._last_restricted_hit_ts: float = 0.0
        self._lock = threading.RLock()
        self._base_stop_lock = threading.RLock()
        self._wake_event = threading.Event()
        self._hook_q: "queue.SimpleQueue" = queue.SimpleQueue()
        self._worker_threads: List[threading.Thread] = []
        self.info: Dict[str, Any] = {
            "hostname": socket.gethostname(),
            "os": platform.platform(),
            "agent_version": AGENT_VERSION,
            "user": getpass.getuser(),
            "python": platform.python_version(),
            "mac_address": get_primary_mac_address(),
        }
        self._proc_ref = None
        self._last_fg = ""
        self._exam_hwnd: Optional[int] = None
        self._exam_pid: int = 0
        self._ui_bridge: Any = None
        self._exam_started: Optional[bool] = None
        self._exam_status: str = ""
        self._is_sanitized: bool = False if (
            IS_WINDOWS and not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"))
        ) else True
        self._initial_cleanup_done: bool = False
        self._svc_kill_times: Dict[int, float] = {}
        self._reported_idle_vcam: bool = False
        self._drives = self._removable_drives()
        self.vm_hint = self._detect_vm()
        self._audio = _AudioVolume() if IS_WINDOWS else None
        self._orig_vol: Optional[float] = None
        self._orig_mute: Optional[bool] = None
        self._secondary_blankers: List[int] = []
        self._reported_bt_audio_devs: Dict[str, float] = {}
        self._bt_audit_lock = threading.Lock()
        self._win_bt_radio_was_on: bool = False
        self._offline_since: Optional[float] = None
        self._offline_last_probe_ts: float = 0.0
        self._offline_probe_count: int = 0
        self._offline_restored: bool = False
        self._offline_restore_timeout: float = self._get_offline_restore_timeout_sec()
        self._start_mono: float = time.monotonic()
        self._failed_proc_strikes: Dict[Tuple[int, str], int] = {}
        self._os_shutdown_notified: bool = False
        self._camera_proctoring_enabled: bool = True
        # Snapshot Windows pre-exam accessibility & trackpad state BEFORE ENTER_EXAM_LOCK writes locks
        self._has_announced_lock: bool = False
        self._touchpad_disabled = False
        if IS_WINDOWS and not os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("UAI_MOCK_ENV"):
            _snapshot_accessibility_settings()
            snapshot_touchpad_gestures()

    @staticmethod
    def _get_offline_restore_timeout_sec() -> float:
        raw = str(os.environ.get("UAI_OFFLINE_RESTORE_SECONDS", "") or "").strip()
        if raw:
            try:
                return max(1.0, float(raw))
            except ValueError:
                pass
        return 300.0

    def _reset_offline_failsafe(self) -> None:
        self._offline_since = None
        self._offline_last_probe_ts = 0.0
        self._offline_probe_count = 0

    def _handle_offline_heartbeat_failure(self, now_mono: float, error_desc: str = "") -> bool:
        """Track server-outage elapsed time across probes, guarding against laptop sleep-wake jumps."""
        if self._offline_since is None:
            self._offline_since = now_mono
            self._offline_last_probe_ts = now_mono
            self._offline_probe_count = 1
            return False
        delta = max(0.0, now_mono - self._offline_last_probe_ts)
        if delta > 25.0:
            # Workstation was suspended/asleep during the gap; shift start forward so full active probing still runs.
            self._offline_since += delta
        self._offline_last_probe_ts = now_mono
        self._offline_probe_count += 1
        elapsed = max(0.0, now_mono - self._offline_since)
        return self._offline_probe_count >= 4 and elapsed >= self._offline_restore_timeout

    def _execute_offline_restore_failsafe(self, elapsed_s: float, error_desc: str = "") -> None:
        """Release all workstation locks cleanly when server stays unreachable past offline timeout."""
        self._offline_restored = True
        self._clean_exit = True
        self.enforcing = False
        self._exam_started = False
        sdir = self.state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam")
        try:
            os.makedirs(sdir, exist_ok=True)
            audit_file = os.path.join(sdir, "offline_restore_audit.log")
            with open(audit_file, "a", encoding="utf-8") as afh:
                afh.write(
                    f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] AUTO-RESTORE slot={self.slot_id} "
                    f"roll={self.roll} elapsed={elapsed_s:.1f}s probes={self._offline_probe_count} "
                    f"reason={error_desc[:200]}\n"
                )
        except OSError:
            pass
        print(
            f"[AGENT] Server unreachable for {elapsed_s:.1f}s ({self._offline_probe_count} probes) "
            "— triggering automatic workstation failsafe restore."
        )
        # Skip blocking _flush_final() since the server is unreachable; release OS locks immediately.
        self.stop()
        if getattr(self, "_ui_bridge", None) is None:
            try:
                if IS_WINDOWS:
                    from windows_service import send_pipe_request  # type: ignore
                    send_pipe_request({"verb": "RESTORE_ALL"})
                else:
                    from posix_daemon import send_unix_request  # type: ignore
                    send_unix_request({"verb": "RESTORE_ALL"})
            except Exception:
                pass
            if IS_WINDOWS:
                try:
                    self._ensure_explorer_running()
                except Exception:
                    pass
        self._terminate_kiosk_browser("server_offline_timeout")

    def _speak_text(self, text: str, issue_key: str = "") -> None:
        speak(text, issue_key=issue_key)

    def _cancel_speech_issue(self, issue_key: str = "") -> None:
        cancel_speech(issue_key)

    def is_browser_foreground(self) -> bool:
        """O(1) in-memory check for WH_KEYBOARD_LL to verify if browser has focus."""
        return self._last_fg in self.BROWSER_NAMES

    def _is_exam_active(self) -> bool:
        """True in standalone unit tests (before start()), or once heartbeat confirms ACTIVE status and unpaused."""
        return getattr(self, "_exam_started", None) is not False and not bool(getattr(self, "_is_paused", False))

    # ---- reporting ---------------------------------------------------------
    def record_blocked_key(self, event_type: str, detail: str, warn_text: str = "") -> None:
        """Track OS-level blocked key bursts (12s window) and forward warning text to backend."""
        now = time.time()
        is_fn = event_type == "FUNCTION_KEY_ATTEMPT"
        with self._lock:
            if is_fn:
                if now - self._last_fn_hit_ts >= 0.35:
                    self._last_fn_hit_ts = now
                    self._fn_key_hits.append(now)
                while self._fn_key_hits and now - self._fn_key_hits[0] > 12.0:
                    self._fn_key_hits.popleft()
                continuous = len(self._fn_key_hits) >= 3
            else:
                if now - self._last_restricted_hit_ts >= 0.35:
                    self._last_restricted_hit_ts = now
                    self._restricted_key_hits.append(now)
                while self._restricted_key_hits and now - self._restricted_key_hits[0] > 12.0:
                    self._restricted_key_hits.popleft()
                continuous = len(self._restricted_key_hits) >= 3
        self.report(
            event_type,
            detail,
            throttle_s=0.9 if continuous else 1.2,
            warn_text=warn_text or detail,
            continuous=continuous,
        )

    def report(self, event_type: str, detail: str, throttle_s: float = 3.0, **extra) -> None:
        key = event_type + "|" + detail[:40]
        now = time.time()
        with self._lock:
            if now - self.throttle.get(key, 0) < throttle_s:
                return
            self.throttle[key] = now
            details = {"detail": detail, "agent_time": time.strftime("%Y-%m-%dT%H:%M:%S"), **extra}
            self.events.append({"event_type": event_type, "details": details})
        wake = getattr(self, "_wake_event", None)
        if wake is not None:
            wake.set()
        try:
            print(f"[{time.strftime('%H:%M:%S')}] {event_type}: {detail}", flush=True)
        except Exception:
            pass

    def poll_status_now(self) -> Tuple[str, bool, bool]:
        """Synchronously query server heartbeat status (returns status, is_paused, finished)."""
        try:
            resp = post_json(
                f"{self.server}/api/agent/heartbeat",
                {
                    "slot_id": self.slot_id,
                    "roll_number": self.roll,
                    "agent_key": self.key,
                    "info": dict(self.info),
                    "events": [],
                },
                ca_cert=self.ca_cert,
                state_dir=self.state_dir,
                timeout=2,
            )
            status = str(resp.get("status", "")).upper()
            slot_status = str(resp.get("slot_status", "")).upper()
            is_paused = bool(resp.get("is_paused", False))
            cmd = str(resp.get("command") or "").lower()
            is_finished = (
                cmd in ("exit", "finish", "finished", "submitted", "evacuate")
                or resp.get("evacuated") is True
                or resp.get("exam_finished") is True
                or resp.get("finished") is True
                or slot_status in ("COMPLETED", "ARCHIVED", "DELETED")
                or status in ("SUBMITTED", "COMPLETED", "FINISHED", "REMOVED", "EVACUATED", "EVICTED", "EXPIRED")
            )
            if status:
                self._exam_status = status
            self._is_paused = is_paused
            if status == "ACTIVE":
                self._exam_started = True
            return status, is_paused, is_finished
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 404, 410):
                self._exam_status = "EVICTED"
                return "EVICTED", False, True
            return str(getattr(self, "_exam_status", "") or "").upper(), bool(getattr(self, "_is_paused", False)), False
        except Exception:
            return str(getattr(self, "_exam_status", "") or "").upper(), bool(getattr(self, "_is_paused", False)), False

    def notify_os_shutdown(self, reason: str = "os_shutdown") -> bool:
        """Best-effort immediate notification to server so active exams auto-submit before OS restart/shutdown."""
        with self._lock:
            if getattr(self, "_os_shutdown_notified", False):
                return False
            if getattr(self, "_clean_exit", False):
                return False
            status_u = str(getattr(self, "_exam_status", "") or "").upper()
            if status_u and status_u != "ACTIVE":
                return False
            if getattr(self, "_exam_started", None) is False:
                return False
            self._os_shutdown_notified = True
        try:
            post_json(
                f"{self.server}/api/agent/os-shutdown",
                {
                    "slot_id": self.slot_id,
                    "roll_number": self.roll,
                    "agent_key": self.key,
                    "reason": str(reason or "os_shutdown")[:80],
                },
                ca_cert=self.ca_cert,
                state_dir=self.state_dir,
                timeout=2,
            )
            return True
        except Exception:
            return False

    def heartbeat_loop(self) -> None:
        failures = 0
        wake = getattr(self, "_wake_event", None)
        while self.running:
            if wake is not None:
                wake.clear()
            batch: List[Dict[str, Any]] = []
            with self._lock:
                while self.events and len(batch) < 20:
                    batch.append(self.events.popleft())

            info = dict(self.info)
            try:
                info.update(self._live_info())
            except Exception:
                pass
            if failures > 0:
                info["reconnected_after_failures"] = failures
            try:
                resp = post_json(
                    f"{self.server}/api/agent/heartbeat",
                    {"slot_id": self.slot_id, "roll_number": self.roll, "agent_key": self.key, "info": info, "events": batch},
                    ca_cert=self.ca_cert,
                    state_dir=self.state_dir,
                )
                failures = 0
                self._hb_401_count = 0
                self._reset_offline_failsafe()
                cmd = resp.get("command")
                status = str(resp.get("status", "")).upper()
                slot_status = str(resp.get("slot_status", "")).upper()
                is_paused = bool(resp.get("is_paused", False))
                was_exam_active = bool(getattr(self, "_exam_started", False)) and not bool(getattr(self, "_is_paused", False))
                now_exam_active = (status == "ACTIVE") and not is_paused
                self._exam_status = status
                self._is_paused = is_paused
                self._exam_started = (status == "ACTIVE")
                if "enable_camera_proctoring" in resp:
                    self._camera_proctoring_enabled = bool(resp.get("enable_camera_proctoring", True))
                if not was_exam_active and now_exam_active:
                    _PA_LOG.info("[HEARTBEAT] Exam transitioned to ACTIVE (slot=%s, roll=%s, locked=%s)", self.slot_id, self.roll, resp.get("is_locked"))
                    if IS_WINDOWS and not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
                        threading.Thread(target=self._audit_audio_and_bluetooth, daemon=True).start()
                    with self._lock:
                        if resp.get("is_locked") is not True:
                            self._has_announced_lock = False
                        # Reset macOS switch strikes only on initial transition to ACTIVE (preserve across Viva Pause/Resume)
                        if not getattr(self, "_mac_initial_exam_started", False):
                            self._mac_initial_exam_started = True
                            self._mac_switch_strikes = 0
                            self._mac_switch_locked = False
                            self._mac_switch_last_ts = 0.0
                        if hasattr(self, "_mac_grace_deadline"):
                            if getattr(self, "_mac_browser_seen", False):
                                self._mac_grace_deadline = time.monotonic() + 2.0
                            else:
                                self._mac_grace_deadline = max(self._mac_grace_deadline, time.monotonic() + 5.0)
                is_evac = cmd == "evacuate" or resp.get("evacuated") is True or status == "EVACUATED"
                is_evicted = status in ("EVICTED", "EXPIRED")
                is_finished = (
                    is_evac or
                    is_evicted or
                    cmd in ("exit", "finish", "finished", "submitted") or
                    resp.get("exam_finished") is True or
                    resp.get("finished") is True or
                    slot_status in ("COMPLETED", "ARCHIVED", "DELETED") or
                    status in ("SUBMITTED", "COMPLETED", "FINISHED", "REMOVED")
                )
                if is_finished:
                    self._clean_exit = True
                    self.enforcing = False
                    self._exam_started = False
                    if is_evac:
                        print("[AGENT] Workstation evacuation ordered by invigilator — releasing all locks and restrictions.")
                        self.report("AGENT_EVACUATED_CLEANLY", "Emergency evacuation ordered by invigilator; workstation released.")
                    else:
                        print("[AGENT] Exam submitted / concluded — releasing workstation.")
                        self.report("AGENT_STOPPED_CLEANLY", "Exam finished; agent exiting.")
                    self._flush_final()
                    if is_evac:
                        # Release event tap & emit window release BEFORE slow teardown joins/defaults so macOS unlocks immediately
                        tap = getattr(self, "_tap", None)
                        if tap:
                            try:
                                tap.close()
                            except Exception:
                                pass
                        guard = getattr(self, "_guard", None)
                        if guard:
                            try:
                                guard.close()
                            except Exception:
                                pass
                        self._terminate_kiosk_browser("evacuate")
                        self.stop()
                    else:
                        if not is_evicted and not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
                            # Allow "Exam completed." voice announcement to finish before closing the embedded kiosk window.
                            time.sleep(6.5)
                            if hasattr(self, "wait_for_speech_completion"):
                                self.wait_for_speech_completion(2.0)
                            wait_for_speech_completion(2.0)
                        self.stop()
                        self._terminate_kiosk_browser("finished")
                    return
                elif cmd == "vm_blocked" or resp.get("vm_blocked") is True:
                    self._clean_exit = True
                    print("[AGENT] Virtual machine blocked by examination security policy — releasing workstation.")
                    self._speak_text("Virtual machines are not permitted for this examination.", issue_key="vm")
                    self.report("AGENT_STOPPED_CLEANLY", "Blocked due to virtual machine policy.")
                    self._flush_final()
                    self.stop()
                    self._terminate_kiosk_browser("vm_blocked")
                    return
                elif cmd == "remote_blocked" or resp.get("remote_blocked") is True:
                    self._clean_exit = True
                    print("[AGENT] Remote desktop / screen mirroring blocked by security policy — releasing workstation.")
                    self._speak_text("Remote desktop and screen mirroring are prohibited.", issue_key="remote")
                    self.report("AGENT_STOPPED_CLEANLY", "Blocked due to remote desktop policy.")
                    self._flush_final()
                    self.stop()
                    self._terminate_kiosk_browser("remote_blocked")
                    return
                if cmd == "locked" or resp.get("is_locked") is True:
                    if not self._has_announced_lock:
                        self._speak_text("System locked. Contact invigilator.", issue_key="lock")
                        self._has_announced_lock = True
                elif resp.get("is_locked") is False and cmd == "continue":
                    if getattr(self, "_has_announced_lock", False) or getattr(self, "_mac_switch_locked", False):
                        self._cancel_speech_issue("lock")
                        self._has_announced_lock = False
                        self._mac_switch_locked = False
                        self._mac_switch_strikes = 0
                        self._mac_switch_last_ts = 0.0
            except urllib.error.HTTPError as exc:
                with self._lock:
                    for ev in reversed(batch):
                        self.events.appendleft(ev)
                failures += 1
                if exc.code == 403:
                    try:
                        err_body = exc.read().decode(errors="ignore")
                    except Exception:
                        err_body = ""
                    if "virtual machine" in err_body.lower():
                        print("[AGENT] Virtual machine blocked by examination policy — releasing workstation.")
                        self._speak_text("Virtual machines are not permitted for this examination.", issue_key="vm")
                        self.report("AGENT_STOPPED_CLEANLY", "Blocked due to virtual machine policy.")
                        self._flush_final()
                        self._terminate_kiosk_browser("vm_blocked")
                        self.stop()
                        return
                if exc.code in (404, 410):
                    self._clean_exit = True
                    self.enforcing = False
                    self._exam_started = False
                    print(f"[AGENT] Exam concluded or candidate removed on server (HTTP {exc.code}) — releasing workstation.")
                    self.report("AGENT_STOPPED_CLEANLY", "Exam concluded or candidate removed; agent exiting.")
                    self._flush_final()
                    if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
                        time.sleep(6.5)
                        if hasattr(self, "wait_for_speech_completion"):
                            self.wait_for_speech_completion(2.0)
                        wait_for_speech_completion(2.0)
                    self.stop()
                    self._terminate_kiosk_browser("server_closed")
                    return
                if exc.code == 429:
                    self._reset_offline_failsafe()
                    time.sleep(min(12.0, 2.5 + failures))
                    continue
                if exc.code == 401:
                    self._reset_offline_failsafe()
                    self._hb_401_count = getattr(self, "_hb_401_count", 0) + 1
                    print("[AGENT] Server rejected agent key. Verify credentials.")
                    if self._hb_401_count >= 3:
                        _PA_LOG.warning("[HEARTBEAT] Repeated 401 (%d) — releasing session cleanly.", self._hb_401_count)
                        self._clean_exit = True
                        self.stop()
                        self._terminate_kiosk_browser("session_invalidated")
                        return
                    time.sleep(5)
                    continue
                if exc.code in (400, 403):
                    self._reset_offline_failsafe()
                elif exc.code >= 500:
                    now_mono = time.monotonic()
                    if self._handle_offline_heartbeat_failure(now_mono, f"HTTP {exc.code}"):
                        elapsed = max(0.0, now_mono - (self._offline_since or now_mono))
                        self._execute_offline_restore_failsafe(elapsed, f"HTTP {exc.code}")
                        return
            except Exception as exc:
                _PA_LOG.warning("[HEARTBEAT] Transient heartbeat error (failures=%d): %s", failures + 1, exc)
                with self._lock:
                    for ev in reversed(batch):
                        self.events.appendleft(ev)
                failures += 1
                now_mono = time.monotonic()
                if self._handle_offline_heartbeat_failure(now_mono, str(exc)):
                    elapsed = max(0.0, now_mono - (self._offline_since or now_mono))
                    self._execute_offline_restore_failsafe(elapsed, str(exc))
                    return
                if failures % 6 == 1:
                    with self._lock:
                        q_len = len(self.events)
                    print(f"[AGENT] server unreachable ({exc}); events queued: {q_len}")

            # If events remain in backlog after successful transmission, flush rapidly;
            # otherwise wait up to 8s during outages so 300s (5-minute) failsafe always gets >= 4 probes.
            with self._lock:
                has_pending = bool(self.events)
            idle_wait = 1.0 if getattr(self, "_exam_started", None) is False else 2.5
            wait_s = (
                0.25
                if (failures == 0 and has_pending)
                else (idle_wait if failures == 0 else min(8.0, 2.0 + failures))
            )
            if wake is not None:
                wake.wait(timeout=wait_s)
            else:
                time.sleep(wait_s)

    @staticmethod
    def _friendly_app_label(proc_name: str, win_title: str = "") -> str:
        low = (proc_name or "").strip().lower()
        aliases = {
            "chrome.exe": "Google Chrome",
            "msedge.exe": "Microsoft Edge",
            "firefox.exe": "Mozilla Firefox",
            "brave.exe": "Brave Browser",
            "opera.exe": "Opera Browser",
            "code.exe": "VS Code",
            "cursor.exe": "Cursor IDE",
            "windsurf.exe": "Windsurf IDE",
            "discord.exe": "Discord",
            "slack.exe": "Slack",
            "teams.exe": "Microsoft Teams",
            "ms-teams.exe": "Microsoft Teams",
            "whatsapp.exe": "WhatsApp",
            "telegram.exe": "Telegram",
            "notepad.exe": "Notepad",
            "notepad++.exe": "Notepad++",
            "winword.exe": "Microsoft Word",
            "excel.exe": "Microsoft Excel",
            "powerpnt.exe": "Microsoft PowerPoint",
            "cmd.exe": "Command Prompt",
            "powershell.exe": "PowerShell",
            "windowsterminal.exe": "Windows Terminal",
        }
        if low in aliases:
            return aliases[low]
        clean = low[:-4] if low.endswith(".exe") else low
        if clean:
            return clean.replace("_", " ").replace("-", " ").title()
        return (win_title or "Unknown App").strip()[:60]

    @staticmethod
    def get_windows_media_consent(device_kind: str = "webcam") -> str:
        """Read Windows HKCU ConsentStore Value ('granted', 'denied', or 'undetermined')."""
        if not IS_WINDOWS:
            return "granted"
        kind_low = (device_kind or "").strip().lower()
        if "mic" in kind_low:
            subkey = "microphone"
        elif "blue" in kind_low or "radio" in kind_low:
            subkey = "radios"
        else:
            subkey = "webcam"
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                path = f"SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\CapabilityAccessManager\\ConsentStore\\{subkey}"
                try:
                    with winreg.OpenKey(hive, path, 0, winreg.KEY_READ) as key:
                        val, _ = winreg.QueryValueEx(key, "Value")
                        low = str(val or "").strip().lower()
                        if low == "allow":
                            return "granted"
                        if low == "deny":
                            return "denied"
                except OSError:
                    continue
        except Exception:
            pass
        return "undetermined"

    @staticmethod
    def get_windows_bluetooth_status() -> str:
        """Check Windows Bluetooth / Radios access state via ConsentStore and cached WinRT status."""
        if not IS_WINDOWS:
            return "granted"
        st = Watchdog.get_windows_media_consent("radios")
        if st == "denied":
            return "denied"
        if st == "granted":
            return "granted"
        return getattr(Watchdog, "_win_bt_access_cache", "undetermined")

    @staticmethod
    def request_windows_bluetooth_consent() -> str:
        """Trigger Windows WinRT Radio.RequestAccessAsync() and probe Bluetooth radio presence."""
        if not IS_WINDOWS:
            return "granted"
        st = Watchdog.get_windows_media_consent("radios")
        if st in ("granted", "denied"):
            return st
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return st
        try:
            ps_script = (
                "$ErrorActionPreference='Stop';"
                "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
                "$null=[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime];"
                "$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod})[0];"
                "$op=[Windows.Devices.Radios.Radio]::RequestAccessAsync();"
                "$t=$asTask.MakeGenericMethod([Windows.Devices.Radios.RadioAccessStatus]).Invoke($null,@($op));"
                "$t.Wait(6000)|Out-Null;"
                "$acc=[string]$t.Result;"
                "$btCount=0;"
                "try{"
                "$gop=[Windows.Devices.Radios.Radio]::GetRadiosAsync();"
                "$gt=$asTask.MakeGenericMethod([Windows.Foundation.Collections.IVectorView[Windows.Devices.Radios.Radio]]).Invoke($null,@($gop));"
                "$gt.Wait(4000)|Out-Null;"
                "$btCount=@($gt.Result|Where-Object{$_.Kind -eq [Windows.Devices.Radios.RadioKind]::Bluetooth}).Count;"
                "}catch{$btCount=-1};"
                "Write-Output ($acc+'|'+$btCount)"
            )
            r = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=8.5,
                **_hidden_spawn_kwargs(),
            )
            out_up = (r.stdout or "").strip().upper()
            if "ALLOWED" in out_up:
                Watchdog._win_bt_access_cache = "granted"
                return "granted"
            if "DENIED" in out_up:
                Watchdog._win_bt_access_cache = "denied"
                return "denied"
            if out_up.endswith("|0"):
                Watchdog._win_bt_access_cache = "not_applicable"
                return "not_applicable"
        except Exception as exc:
            try:
                sys.stderr.write(f"[BT Consent Probe] {exc}\n")
            except Exception:
                pass
        return Watchdog.get_windows_bluetooth_status()

    @staticmethod
    def open_windows_privacy_settings(device_kind: str = "webcam") -> bool:
        """Open the Windows Privacy Settings page for webcam, microphone, or Bluetooth/radios."""
        if not IS_WINDOWS:
            return False
        kind_low = (device_kind or "").strip().lower()
        if "mic" in kind_low:
            uri = "ms-settings:privacy-microphone"
        elif "blue" in kind_low or "radio" in kind_low:
            uri = "ms-settings:privacy-radios"
        else:
            uri = "ms-settings:privacy-webcam"
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return True
        try:
            os.startfile(uri)
            return True
        except Exception:
            return False

    @staticmethod
    def _is_webcam_in_use_by_browser() -> bool:
        """Check Windows ConsentStore to see if browser getUserMedia already holds the webcam."""
        if not IS_WINDOWS:
            return False
        try:
            import winreg
            base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam"
            for sub in ("NonPackaged", ""):
                path = f"{base}\\{sub}" if sub else base
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ) as root:
                        idx = 0
                        while True:
                            try:
                                name = winreg.EnumKey(root, idx)
                                idx += 1
                            except OSError:
                                break
                            low = name.lower()
                            if sub == "NonPackaged" and not any(
                                b in low for b in ("chrome", "msedge", "firefox", "brave", "opera", "examproctor", "qtwebengineprocess")
                            ):
                                continue
                            try:
                                with winreg.OpenKey(root, name, 0, winreg.KEY_READ) as app_key:
                                    start_t, _ = winreg.QueryValueEx(app_key, "LastUsedTimeStart")
                                    stop_t, _ = winreg.QueryValueEx(app_key, "LastUsedTimeStop")
                                    if int(start_t) > 0 and int(stop_t) == 0:
                                        return True
                            except OSError:
                                pass
                except OSError:
                    pass
        except Exception:
            pass
        return False

    def capture_webcam_frame(self) -> Optional[bytes]:
        """Capture a single frame from the primary webcam and encode as JPEG bytes."""
        if importlib.util.find_spec("cv2") is None:
            return None
        if IS_WINDOWS and self._is_webcam_in_use_by_browser():
            return None
        try:
            import cv2
            cap = cv2.VideoCapture(0, cv2.CAP_DSHOW if IS_WINDOWS else cv2.CAP_ANY)
            if not cap.isOpened():
                return None
            try:
                # Discard 2 warmup frames so exposure/white-balance settles
                for _ in range(2):
                    cap.read()
                ret, frame = cap.read()
                if not ret or frame is None or frame.size == 0:
                    return None
                h, w = frame.shape[:2]
                if w > 640 or h > 480:
                    scale = min(640 / w, 480 / h)
                    frame = cv2.resize(frame, (int(w * scale), int(h * scale)))
                ok, enc = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                if ok:
                    return enc.tobytes()
            finally:
                cap.release()
        except Exception:
            pass
        return None

    def camera_loop(self) -> None:
        """Periodic webcam snapshot loop (baseline at startup, then every 30 seconds)."""
        if IS_WINDOWS and importlib.util.find_spec("cv2") is None:
            return
        time.sleep(3.0)
        while self.running:
            if not getattr(self, "_camera_proctoring_enabled", True):
                for _ in range(10):
                    if not self.running:
                        return
                    time.sleep(0.5)
                continue
            try:
                img_bytes = self.capture_webcam_frame()
                if img_bytes and len(img_bytes) > 200:
                    post_multipart(
                        f"{self.server}/api/agent/snapshot",
                        fields={
                            "slot_id": self.slot_id,
                            "roll_number": self.roll,
                            "agent_key": self.key,
                        },
                        files={
                            "file": ("snapshot.jpg", img_bytes, "image/jpeg"),
                        },
                        ca_cert=self.ca_cert,
                        state_dir=self.state_dir,
                        timeout=8.0,
                    )
            except Exception:
                pass

            for _ in range(30):
                if not self.running:
                    return
                time.sleep(1.0)

    def _flush_final(self) -> None:
        try:
            with self._lock:
                final_batch = list(self.events)[-20:]
            post_json(
                f"{self.server}/api/agent/heartbeat",
                {"slot_id": self.slot_id, "roll_number": self.roll, "agent_key": self.key, "info": self.info, "events": final_batch},
                timeout=4,
                ca_cert=self.ca_cert,
                state_dir=self.state_dir,
            )
        except Exception:
            pass

    def set_ui_bridge(self, bridge: Any) -> None:
        self._ui_bridge = bridge

    def _emit_ui_finish(self, reason: str = "finished") -> None:
        bridge = getattr(self, "_ui_bridge", None)
        sig = getattr(bridge, "finish_signal", None) if bridge is not None else None
        if sig is not None:
            try:
                sig.emit(reason)
            except Exception:
                pass

    def _terminate_kiosk_browser(self, reason: str = "finished") -> None:
        """Signals the embedded QtWebEngine shell to exit cleanly on exam conclusion."""
        self._emit_ui_finish(reason)

    # ---- detections -----------------------------------------------------------
    def _live_info(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if IS_WINDOWS:
            try:
                disp = self._audit_displays()
                out["monitors"] = disp["attached_monitors"]
                out["mirroring_drivers"] = disp["mirroring_drivers"]
                out["remote_session"] = bool(user32.GetSystemMetrics(0x1000))
            except Exception:
                pass
        out["foreground"] = self._last_fg
        out["vm"] = self.vm_hint
        out["sanitized"] = getattr(self, "_is_sanitized", True)
        mac = get_primary_mac_address()
        if mac:
            out["mac_address"] = mac
        return out

    @staticmethod
    def _audit_displays() -> Dict[str, Any]:
        """Audits physical monitors, extended displays, and virtual mirroring drivers."""
        if not IS_WINDOWS:
            return {
                "attached_monitors": 1,
                "mirroring_drivers": [],
                "virtual_width": 1920,
                "primary_width": 1920,
            }
        attached = 0
        mirroring = []
        idd_tokens = ("spacedesk", "duet", "splashtop", "parsec", "usbmmidd", "miracast", "virtual display", "iddsample")
        dev = DISPLAY_DEVICEW()
        idx = 0
        while True:
            dev.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            if not user32.EnumDisplayDevicesW(None, idx, ctypes.byref(dev), 0):
                break
            is_attached = bool(dev.StateFlags & 0x00000001)  # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
            is_mirror = bool(dev.StateFlags & 0x00000008)    # DISPLAY_DEVICE_MIRRORING_DRIVER
            if is_attached:
                attached += 1
            ds_low = f"{dev.DeviceString or ''} {dev.DeviceID or ''}".lower()
            if (is_mirror and is_attached) or (is_attached and any(tok in ds_low for tok in idd_tokens)):
                mirroring.append(dev.DeviceString or dev.DeviceID)
            idx += 1
        c_monitors = int(user32.GetSystemMetrics(80))
        virtual_w = int(user32.GetSystemMetrics(78))
        primary_w = int(user32.GetSystemMetrics(0))
        virtual_h = int(user32.GetSystemMetrics(79))
        primary_h = int(user32.GetSystemMetrics(1))
        real_monitors = max(c_monitors, attached) if max(c_monitors, attached) > 0 else 1
        if virtual_w > primary_w and primary_w > 0 and (virtual_w - primary_w > 300):
            real_monitors = max(real_monitors, 2)
        if virtual_h > primary_h and primary_h > 0 and (virtual_h - primary_h > 300):
            real_monitors = max(real_monitors, 2)
        # Detect cloned/mirrored physical displays using unique active target IDs (avoids hybrid GPU path count false positives)
        try:
            q_num_paths = wintypes.UINT()
            q_num_modes = wintypes.UINT()
            if user32.GetDisplayConfigBufferSizes(0x00000002, ctypes.byref(q_num_paths), ctypes.byref(q_num_modes)) == 0:
                if q_num_paths.value > 1 and hasattr(user32, "QueryDisplayConfig"):
                    class _LUID(ctypes.Structure):
                        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

                    class _PATH_SRC(ctypes.Structure):
                        _fields_ = [
                            ("adapterId", _LUID), ("id", ctypes.c_uint32),
                            ("modeInfoIdx", ctypes.c_uint32), ("statusFlags", ctypes.c_uint32),
                        ]

                    class _RATIONAL(ctypes.Structure):
                        _fields_ = [("Numerator", ctypes.c_uint32), ("Denominator", ctypes.c_uint32)]

                    class _PATH_TGT(ctypes.Structure):
                        _fields_ = [
                            ("adapterId", _LUID), ("id", ctypes.c_uint32),
                            ("modeInfoIdx", ctypes.c_uint32), ("outputTechnology", ctypes.c_uint32),
                            ("rotation", ctypes.c_uint32), ("scaling", ctypes.c_uint32),
                            ("refreshRate", _RATIONAL), ("scanLineOrdering", ctypes.c_uint32),
                            ("targetAvailable", wintypes.BOOL), ("statusFlags", ctypes.c_uint32),
                        ]

                    class _PATH_INFO(ctypes.Structure):
                        _fields_ = [("sourceInfo", _PATH_SRC), ("targetInfo", _PATH_TGT), ("flags", ctypes.c_uint32)]

                    class _MODE_INFO(ctypes.Structure):
                        _fields_ = [("_raw", ctypes.c_byte * 64)]

                    paths = (_PATH_INFO * q_num_paths.value)()
                    modes = (_MODE_INFO * max(1, q_num_modes.value))()
                    if user32.QueryDisplayConfig(0x00000002, ctypes.byref(q_num_paths), paths, ctypes.byref(q_num_modes), modes, None) == 0:
                        # Collapse internal eDP paths across Optimus iGPU/dGPU adapters onto one built-in display
                        # so dynamic MUX switching does not trigger a false MULTIPLE_MONITORS_DETECTED event.
                        unique_targets = set()
                        for p in paths[:q_num_paths.value]:
                            if not ((p.flags & 0x1) and p.targetInfo.targetAvailable):
                                continue
                            tech = int(p.targetInfo.outputTechnology)
                            if tech in (0x80000000, 11) and real_monitors <= 1:
                                unique_targets.add(("internal_panel",))
                            else:
                                unique_targets.add((p.targetInfo.adapterId.LowPart, p.targetInfo.adapterId.HighPart, p.targetInfo.id))
                        if len(unique_targets) > real_monitors and len(unique_targets) > 1:
                            real_monitors = max(real_monitors, len(unique_targets))
        except Exception:
            pass
        return {
            "attached_monitors": real_monitors,
            "mirroring_drivers": mirroring,
            "virtual_width": virtual_w,
            "primary_width": primary_w
        }

    @staticmethod
    def _detect_vm() -> str:
        """Sub-millisecond, zero-dependency virtual machine detection.

        Inspects Win32 Registry BIOS/BaseBoard keys, Hyper-V Guest Parameters,
        SCSI device map, ACPI DSDT/FADT firmware tables, PCI vendor IDs,
        display adapters, System32 guest drivers, guest-only registry services,
        active guest processes, and guest MAC OUIs.
        Guards against VBS/HVCI Hyper-V root partition false positives on physical hardware.
        """
        if not IS_WINDOWS:
            return ""
        try:
            # 1. Registry BIOS / BaseBoard Analysis
            bios_info: Dict[str, str] = {}
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\Description\System\BIOS") as key:
                    for i in range(winreg.QueryInfoKey(key)[1]):
                        name, val, _ = winreg.EnumValue(key, i)
                        if isinstance(val, str):
                            bios_info[name] = val
            except OSError:
                pass

            sys_mfg = bios_info.get("SystemManufacturer", "")
            sys_prod = bios_info.get("SystemProductName", "")
            combined = " ".join(bios_info.values()).lower()

            if "virtualbox" in combined or "innotek" in combined or "oracle corporation" in sys_mfg.lower():
                return f"VirtualBox ({sys_prod or 'Oracle VM'})"
            if "vmware" in combined:
                return f"VMware ({sys_prod or 'Guest'})"
            if "qemu" in combined or "bochs" in combined or "seabios" in combined:
                return f"QEMU/KVM ({sys_prod or 'Guest'})"
            if "xen" in combined and "hvm" in combined:
                return f"Xen HVM ({sys_prod or 'Guest'})"
            if "parallels" in combined:
                return f"Parallels ({sys_prod or 'Guest'})"
            if "microsoft corporation" in sys_mfg.lower() and "virtual machine" in combined:
                return f"Hyper-V Guest VM ({sys_prod})"

            # 2. Hyper-V Guest Parameters key (ONLY exists inside Hyper-V guest VMs, never on bare metal)
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Virtual Machine\Guest\Parameters") as hkey:
                    try:
                        vm_name = str(winreg.QueryValueEx(hkey, "VirtualMachineName")[0])
                    except OSError:
                        vm_name = "Guest"
                    return f"Hyper-V Guest VM ({vm_name})"
            except OSError:
                pass

            # 3. SCSI Map Disk Identifiers across ports 0-3
            for port in range(4):
                for bus in range(2):
                    for target in range(2):
                        try:
                            scsi_path = rf"HARDWARE\DEVICEMAP\Scsi\Scsi Port {port}\Scsi Bus {bus}\Target Id {target}\Logical Unit Id 0"
                            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, scsi_path) as key:
                                disk_id = str(winreg.QueryValueEx(key, "Identifier")[0]).lower()
                                if "vbox" in disk_id:
                                    return f"VirtualBox Disk ({disk_id})"
                                if "vmware" in disk_id:
                                    return f"VMware Disk ({disk_id})"
                                if "qemu" in disk_id or "virtio" in disk_id:
                                    return f"QEMU/VirtIO Disk ({disk_id})"
                                if "msft virtual disk" in disk_id:
                                    return f"Hyper-V Virtual Disk ({disk_id})"
                        except OSError:
                            pass

            # 4. ACPI DSDT/FADT Firmware Signatures
            for table in ("DSDT", "FADT", "FACP"):
                for sig, vname in (
                    ("VBOX__", "VirtualBox"),
                    ("VMWARE", "VMware"),
                    ("QEMU", "QEMU/KVM"),
                    ("BOCHS_", "Bochs/QEMU"),
                    ("PRLS", "Parallels"),
                ):
                    try:
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"HARDWARE\ACPI\{table}\{sig}"):
                            return f"{vname} ACPI Firmware ({table}\\{sig})"
                    except OSError:
                        pass

            # 5. PCI Hardware Vendor IDs in Enum\PCI (guest hypervisor virtual devices)
            vm_pci_tokens = (
                ("VEN_80EE", "VirtualBox Guest PCI Device"),
                ("VEN_15AD", "VMware Virtual PCI Device"),
                ("VEN_1AF4", "QEMU/KVM VirtIO Device"),
                ("VEN_1B36", "QEMU Virtual PCIe Controller"),
                ("VEN_1234&DEV_1111", "QEMU/Bochs Virtual VGA"),
                ("VEN_1AB8", "Parallels Virtual PCI Device"),
                ("VEN_5853", "Xen Platform Virtual Device"),
                ("VEN_1414&DEV_5353", "Hyper-V Virtual Display Adapter"),
            )
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\PCI") as pci_root:
                    idx = 0
                    while True:
                        try:
                            dev_key = winreg.EnumKey(pci_root, idx)
                            idx += 1
                        except OSError:
                            break
                        up_dev = dev_key.upper()
                        for tok, label in vm_pci_tokens:
                            if tok in up_dev:
                                return f"{label} ({dev_key[:40]})"
            except OSError:
                pass

            # 6. Display Class DriverDesc check
            try:
                cls_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, cls_path) as cls_root:
                    for sub in ("0000", "0001", "0002"):
                        try:
                            with winreg.OpenKey(cls_root, sub) as adapter:
                                desc = str(winreg.QueryValueEx(adapter, "DriverDesc")[0]).lower()
                                for pat, label in (
                                    ("virtualbox graphics", "VirtualBox Display Adapter"),
                                    ("vmware svga", "VMware SVGA 3D Adapter"),
                                    ("red hat qxl", "QEMU/KVM QXL Display Adapter"),
                                    ("virtio gpu", "QEMU VirtIO GPU Adapter"),
                                    ("parallels display", "Parallels Display Adapter"),
                                    ("microsoft hyper-v video", "Hyper-V Virtual Video"),
                                ):
                                    if pat in desc:
                                        return f"{label} ({desc})"
                        except OSError:
                            pass
            except OSError:
                pass

            # 7. System32\drivers Artifacts & Sandboxing Drivers
            sys_root = os.environ.get("SystemRoot", r"C:\Windows")
            vm_drivers = {
                "VBoxMouse.sys": "VirtualBox Mouse Integration",
                "VBoxGuest.sys": "VirtualBox Guest Additions",
                "VBoxSF.sys": "VirtualBox Shared Folders",
                "VBoxVideo.sys": "VirtualBox Video Driver",
                "vmmouse.sys": "VMware Pointing Device",
                "vmhgfs.sys": "VMware Shared Folders",
                "vmusbmouse.sys": "VMware USB Mouse",
                "vm3dmp.sys": "VMware 3D Driver",
                "viostor.sys": "QEMU VirtIO Storage",
                "vioscsi.sys": "QEMU VirtIO SCSI",
                "virtio.sys": "VirtIO Bus Driver",
                "prl_fs.sys": "Parallels Tools Driver",
                "prl_mouse.sys": "Parallels Mouse Driver",
                "xenevtchn.sys": "Xen Bus Driver",
            }
            for drv, label in vm_drivers.items():
                if os.path.exists(os.path.join(sys_root, "System32", "drivers", drv)):
                    return f"{label} ({drv})"

            # 8. Sandboxie DLL / Device check
            try:
                if kernel32.GetModuleHandleW("SbieDll.dll") or kernel32.GetModuleHandleW("sbiedll.dll"):
                    return "Sandboxie Container (SbieDll.dll loaded)"
            except Exception:
                pass
            try:
                with open(r"\\.\SbieDrv", "rb"):
                    return "Sandboxie Driver Active (\\.\\SbieDrv)"
            except PermissionError:
                return "Sandboxie Driver Active (\\.\\SbieDrv)"
            except FileNotFoundError:
                pass
            except Exception:
                pass

            # 9. Guest-only VM Integration Services in Registry
            # NOTE: vmicheartbeat & vmicrdv are intentionally excluded because bare-metal Windows 11
            # hosts ship those service keys with Start=3 by default.
            vm_svc_keys = [
                (r"SYSTEM\CurrentControlSet\Services\VBoxGuest", "VirtualBox Guest Service"),
                (r"SYSTEM\CurrentControlSet\Services\VBoxMouse", "VirtualBox Mouse Service"),
                (r"SYSTEM\CurrentControlSet\Services\VBoxSF", "VirtualBox Shared Folders Service"),
                (r"SYSTEM\CurrentControlSet\Services\VMTools", "VMware Tools Service"),
                (r"SYSTEM\CurrentControlSet\Services\vmmouse", "VMware Mouse Service"),
                (r"SYSTEM\CurrentControlSet\Services\QEMU-GA", "QEMU Guest Agent Service"),
                (r"SYSTEM\CurrentControlSet\Services\prl_fs", "Parallels Guest Service"),
            ]
            for svc_path, svc_name in vm_svc_keys:
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, svc_path) as sk:
                        try:
                            start_val = int(winreg.QueryValueEx(sk, "Start")[0])
                        except OSError:
                            start_val = 0
                        if start_val != 4:
                            return f"{svc_name} present"
                except OSError:
                    pass

            # 10. Running Guest Agent Daemons (fast Win32 Toolhelp32 snapshot — ~2ms, avoids psutil overhead)
            try:
                guest_procs = {
                    "vboxservice.exe": "VirtualBox Guest Service",
                    "vboxtray.exe": "VirtualBox Guest Tray",
                    "vmtoolsd.exe": "VMware Tools Daemon",
                    "vmwareuser.exe": "VMware User Agent",
                    "qemu-ga.exe": "QEMU Guest Agent",
                    "vdagent.exe": "SPICE/QEMU Guest Agent",
                    "prl_tools.exe": "Parallels Tools Agent",
                    "xenservice.exe": "Xen Guest Service",
                }
                snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)
                if snap and snap != ctypes.c_void_p(-1).value and snap != -1:
                    try:
                        entry = PROCESSENTRY32W()
                        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
                        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
                        while ok:
                            low_p = (entry.szExeFile or "").lower()
                            if low_p in guest_procs:
                                return f"{guest_procs[low_p]} running ({entry.szExeFile})"
                            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
                    finally:
                        kernel32.CloseHandle(snap)
            except Exception:
                pass

            # 11. Guest Network Adapter MAC OUI Check (excludes Hyper-V host 00:15:5d and VMware host VMnet 00:50:56:c0)
            try:
                vm_ouis = {
                    "000569": "VMware Virtual NIC",
                    "000c29": "VMware Virtual NIC",
                    "001c14": "VMware Virtual NIC",
                    "080027": "VirtualBox Virtual NIC",
                    "525400": "QEMU/KVM Virtual NIC",
                    "00163e": "Xen Virtual NIC",
                    "001c42": "Parallels Virtual NIC",
                }
                mac_candidates = [f"{uuid.getnode():012x}".lower()]
                if psutil is not None:
                    try:
                        for _iface, addrs in psutil.net_if_addrs().items():
                            for addr in addrs:
                                if getattr(addr, "address", None):
                                    clean_m = re.sub(r"[^0-9a-f]", "", addr.address.lower())
                                    if len(clean_m) == 12 and clean_m not in mac_candidates:
                                        mac_candidates.append(clean_m)
                    except Exception:
                        pass
                for mac_hex in mac_candidates:
                    oui = mac_hex[:6]
                    if oui in vm_ouis:
                        return f"{vm_ouis[oui]} ({mac_hex[:2]}:{mac_hex[2:4]}:{mac_hex[4:6]}...)"
                    if oui == "005056" and not mac_hex.startswith("005056c0"):
                        return f"VMware Virtual NIC ({mac_hex[:2]}:{mac_hex[2:4]}:{mac_hex[4:6]}...)"
            except Exception:
                pass
        except Exception:
            pass
        # 11b. Windows Sandbox / WDAGUtilityAccount user check
        try:
            if (getpass.getuser() or "").lower() == "wdagutilityaccount":
                return "Windows Sandbox (WDAGUtilityAccount)"
        except Exception:
            pass
        return ""

    @staticmethod
    def _process_path(pid: int) -> str:
        if not pid or not IS_WINDOWS:
            return ""
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return buf.value
        finally:
            kernel32.CloseHandle(handle)
        return ""

    @classmethod
    def _is_verified_system_exe(cls, pid: int, name: str) -> bool:
        if name not in SYSTEM_PROTECTED_PROCESSES:
            return False
        if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
            return True
        img = cls._process_path(pid).lower()
        if not img:
            return True
        sys_root = os.path.normpath(os.environ.get("SystemRoot", r"C:\Windows")).lower()
        return img.startswith(sys_root + "\\") or name in ("exam_proctor_agent.exe", "uai_proctor_agent.exe")

    @staticmethod
    def _process_name(pid: int) -> str:
        if not pid:
            return ""
        if _HAVE_PSUTIL and psutil is not None:
            try:
                p = psutil.Process(pid)
                return (p.name() or "").lower()
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                return ""
            except Exception:
                pass
        if not IS_WINDOWS:
            return ""
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
        finally:
            kernel32.CloseHandle(handle)
        return ""

    def _lock_window_attributes(self, hwnd: int) -> None:
        """Strips WS_MINIMIZEBOX and WS_MAXIMIZEBOX so Windows DWM and gestures cannot minimize the exam window."""
        if not IS_WINDOWS or not hwnd:
            return
        is_mock = hasattr(getattr(user32, "SetWindowPos", None), "call_count")
        if (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")) and not is_mock:
            return
        try:
            GWL_STYLE = -16
            style = GetWindowLongPtrW(hwnd, GWL_STYLE)
            if style:
                # 0x00020000 = WS_MINIMIZEBOX, 0x00010000 = WS_MAXIMIZEBOX
                new_style = style & ~0x00020000 & ~0x00010000
                if new_style != style:
                    SetWindowLongPtrW(hwnd, GWL_STYLE, new_style)
            user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0020 | 0x0040)
        except Exception:
            pass

    def _find_exam_window(self) -> Optional[int]:
        """Finds and caches the HWND and PID of the active exam kiosk window."""
        windows = self._browser_windows()
        if not windows:
            return None
        is_mock = hasattr(getattr(user32, "SetWindowPos", None), "call_count")
        for hwnd, _iconic, title, pid in windows:
            pname = self._process_name(pid).lower()
            if pname in ("code.exe", "cursor.exe", "devenv.exe", "idea64.exe", "pycharm64.exe"):
                continue
            if self._is_exam_title(title):
                self._exam_hwnd = hwnd
                self._exam_pid = pid
                self._lock_window_attributes(hwnd)
                return hwnd
        # Only accept genuine browser windows from permitted browser list
        valid_browsers = [w for w in windows if self._process_name(w[3]).lower() in self.BROWSER_NAMES]
        if valid_browsers:
            self._exam_hwnd = valid_browsers[0][0]
            self._exam_pid = valid_browsers[0][3]
            self._lock_window_attributes(self._exam_hwnd)
            return self._exam_hwnd
        return None

    def _enforce_foreground_immediate(self, hwnd: int, from_hook: bool = False) -> None:
        """Sub-millisecond foreground enforcement and unauthorized window dismissal."""
        if not IS_WINDOWS or not hwnd:
            return

        exam_hwnd = self._exam_hwnd if (self._exam_hwnd and user32.IsWindow(self._exam_hwnd)) else self._find_exam_window()
        root_hwnd = user32.GetAncestor(hwnd, 3) if hasattr(user32, "GetAncestor") else 0  # GA_ROOTOWNER
        if exam_hwnd and (hwnd == exam_hwnd or (isinstance(root_hwnd, int) and root_hwnd == exam_hwnd)):
            self._last_fg = self._process_name(self._exam_pid) or "examproctor.exe"
            return

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = self._process_name(pid.value)
        if name:
            self._last_fg = name
        title_buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title_buf, 256)
        title = title_buf.value
        class_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_buf, 256)
        cls = class_buf.value
        me = os.getpid()

        # Allow owned QtWebEngine/Chromium/IME popups, password fields & tooltips inside the exam process
        if self._exam_pid and pid.value == self._exam_pid and cls != "#32770" and not _matches_blacklisted_title(title.lower()):
            return

        # Immediate clipboard scrub only when switching away from exam process
        self.clear_clipboard()

        def _async_kill(target_pid: int, target_name: str, delay: float = 0.0) -> None:
            def _run():
                try:
                    if delay > 0:
                        time.sleep(delay)
                    self._kill_tree(target_pid, self._process_snapshot(), image_name=target_name)
                except Exception:
                    pass
            if from_hook or delay > 0:
                threading.Thread(target=_run, daemon=True).start()
            else:
                _run()

        low_title = title.lower()

        # 0. Intel Graphics, HP OMEN, Windows Security/UI & OEM Hardware OSD helpers MUST bypass blacklist/wildcard penalties
        OEM_UTILITY_EXES = {
            "igcc.exe", "intelgraphicscommandcenter.exe", "cptoolhost.exe", "igfxtray.exe", "gcctranslator.exe",
            "omencommandcenter.exe", "omengaminghub.exe", "omencap.exe", "omencommandcenterbackground.exe",
            "hpsystemeventutilityhost.exe", "hpsystemeventutility.exe", "hpcommrecovery.exe",
        }
        OEM_UTILITY_TITLES = (
            "intel graphics", "intel® graphics", "intel(r) graphics", "graphics command center",
            "omen gaming hub", "omen command center", "hp system event utility",
        )
        if name in OEM_UTILITY_EXES or any(k in low_title for k in OEM_UTILITY_TITLES):
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            if pid.value != me and pid.value != getattr(self, "_exam_pid", 0):
                _async_kill(pid.value, name, delay=0.04)
            self._focus_exam_window()
            return

        OEM_HOTKEY_HELPERS = {
            "lockapp.exe", "logonui.exe", "consent.exe", "textinputhost.exe",
            "credentialuibroker.exe", "securityhealthsystray.exe", "securityhealthhost.exe",
            "smartscreen.exe", "musnotificationux.exe", "musnotification.exe",
            "werfault.exe", "pickerhost.exe", "sihost.exe", "ctfmon.exe",
            "taskhostw.exe", "runtimebroker.exe", "audiodg.exe",
            "lenovosmartkey.exe", "lenovohotkeys.exe", "lenovovantage.exe",
            "asusosd.exe", "armourycrate.exe", "hphotkey.exe", "hphotkeyservice.exe",
            "omapsvcbroker.exe", "omencommandcenterbackground.exe", "slidetoshutdown.exe",
            "copilot_setup.exe", "synaptics.exe", "syntpenh.exe", "etdctrl.exe", "alpspoint.exe",
            "rtkngui64.exe", "ravcpl64.exe", "nahimic3.exe", "nahimicsvc.exe", "nvcontainer.exe", "nvdisplay.container.exe",
            "dellservice.exe", "dellsupportassist.exe", "itcsservice.exe",
            "shellexperiencehost.exe", "systemsettings.exe", "applicationframehost.exe",
        }
        if name in OEM_HOTKEY_HELPERS:
            try:
                if name == "slidetoshutdown.exe":
                    user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE immediately
            except Exception:
                pass
            self._focus_exam_window()
            return

        # 0b. Instant suppression of windows matching blacklisted titles (AI tools, chat apps, search, cheat tools)
        if _matches_blacklisted_title(low_title):
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            if pid.value != me and pid.value != getattr(self, "_exam_pid", 0) and not self._is_verified_system_exe(pid.value, name):
                _async_kill(pid.value, name)
            self.report("BLACKLISTED_WINDOW_DETECTED", f"Terminated window with prohibited title '{title[:60]}' ({name}, PID {pid.value})", throttle_s=10, process=name)
            self._focus_exam_window()
            return

        # 1. Instant suppression of Task Manager and process exploration tools
        if name in ("taskmgr.exe", "procexp.exe", "procexp64.exe", "processhacker.exe", "systeminformer.exe", "resmon.exe", "perfmon.exe") or "task manager" in low_title:
            try:
                handle = kernel32.OpenProcess(0x0001, False, pid.value)
                if handle:
                    kernel32.TerminateProcess(handle, 1)
                    kernel32.CloseHandle(handle)
            except Exception:
                pass
            _async_kill(pid.value, name)
            self.report("BLACKLISTED_PROCESS_KILLED", f"Instantly terminated Task Manager '{name}'", throttle_s=15, process=name)
            self._focus_exam_window()
            return

        # 2. Instant dismissal of Touchpad Gestures, Task View, Taskbar, and Windows Shell Switchers
        if cls in ("MultitaskingViewFrame", "TaskSwitcherWnd", "XamlExplorerHostIslandWindow", "Shell_Flyout", "TopLevelWindowForOverflowXamlIsland", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "StartMenuExperienceHost", "Windows.UI.Core.CoreWindow", "TaskSwitcherOverlayWnd", "ForegroundStaging") or name in ("searchapp.exe", "searchhost.exe", "startmenuexperiencehost.exe"):
            user32.keybd_event(0x1B, 0, 0, UAI_KEY_MAGIC)  # VK_ESCAPE Down
            user32.keybd_event(0x1B, 0, 2, UAI_KEY_MAGIC)  # VK_ESCAPE Up
            hide_taskbar_global()
            try:
                user32.ShowWindow(hwnd, 0)     # SW_HIDE
            except Exception:
                pass
            self._focus_exam_window()
            self.report("TOUCHPAD_GESTURE_ATTEMPT", f"Touchpad multi-finger gesture / shell access intercepted ({cls})", throttle_s=4)
            return

        # 2b. Windows Desktop & Shell background (Progman / WorkerW / Program Manager)
        # When user swipes touchpad or minimizes, Windows briefly surfaces the desktop.
        # This is the OS shell background, NOT an external intruder application.
        # We NEVER minimize Program Manager (doing so glitches/restarts explorer.exe)
        # and we NEVER count violation points for desktop exposure. We simply pull the exam kiosk back instantly!
        if (
            cls in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")
            or (name == "explorer.exe" and cls not in ("CabinetWClass", "ExploreWClass"))
        ):
            if cls in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd") or title == "Program Manager":
                user32.keybd_event(0x1B, 0, 0, UAI_KEY_MAGIC)  # VK_ESCAPE Down (dismiss any switcher)
                user32.keybd_event(0x1B, 0, 2, UAI_KEY_MAGIC)  # VK_ESCAPE Up
            self._focus_exam_window()
            return

        # 3. Suppression of rogue File Explorer windows and Common Open/Save dialogs (#32770)
        if cls == "#32770" or cls in ("CabinetWClass", "ExploreWClass") or (name == "explorer.exe" and ("CabinetWClass" in cls or "ExploreWClass" in cls)):
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            self.report("EXPLORER_ACCESS_BLOCKED", f"Blocked unauthorized File Explorer window / dialog ({cls}): {title[:60]}", throttle_s=4)
            self._focus_exam_window()
            return

        # 4. Suppression of rogue/secondary external browser windows outside embedded ExamProctor
        if name in self.BROWSER_NAMES or name in ("chrome.exe", "msedge.exe"):
            is_exam = (exam_hwnd and hwnd == exam_hwnd) or (name in self.BROWSER_NAMES and not exam_hwnd and self._is_exam_title(title))
            if not is_exam:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                if pid.value != me and pid.value != getattr(self, "_exam_pid", 0):
                    _async_kill(pid.value, name)
                self.report(
                    "BLACKLISTED_PROCESS_KILLED",
                    f"Closed unauthorized browser window '{self._friendly_app_label(name, title)}': {title[:60]}",
                    throttle_s=5,
                    process=name,
                    app_name=self._friendly_app_label(name, title),
                    window_title=title[:180],
                )
                self._focus_exam_window()
                return

        # 5. Check blacklisted / prohibited background applications
        if is_blacklisted_process(name) and pid.value != me:
            _async_kill(pid.value, name)
            _app_lbl = self._friendly_app_label(name, title)
            self.report(
                "BLACKLISTED_PROCESS_KILLED",
                f"Instantly terminated prohibited application '{_app_lbl}' (PID {pid.value})",
                throttle_s=15,
                process=name,
                app_name=_app_lbl,
                window_title=title[:180],
            )
            self._focus_exam_window()
            return

        # 6b. ExamProctor internal helper console / launcher window or brief System32 startup console flash
        if name in ("cmd.exe", "conhost.exe", "windowsterminal.exe", "openconsole.exe"):
            lower_title = title.lower()
            in_startup_window = (time.monotonic() - getattr(self, "_start_mono", 0.0)) < 10.0
            if (
                any(k in lower_title for k in ("uai", "kiosk", "launcher", "exam", "proctor"))
                or (in_startup_window and self._is_verified_system_exe(pid.value, name))
            ):
                try:
                    user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE immediately
                except Exception:
                    pass
                self._focus_exam_window()
                return

        # 7. Any other non-permitted foreground application (wildcard strict lockdown *)
        _is_protected = (
            not pid.value
            or pid.value == me
            or pid.value == getattr(self, "_exam_pid", 0)
            or name in SYSTEM_PROTECTED_PROCESSES
            or name == "explorer.exe"
            or self._is_verified_system_exe(pid.value, name)
        )
        try:
            if not _is_protected:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE immediately so intruder window vanishes sub-millisecond
        except Exception:
            pass
        if not _is_protected:
            _async_kill(pid.value, name)
        self._focus_exam_window()
        _fg_app_lbl = self._friendly_app_label(name, title)
        _fg_detail = (
            f"{_fg_app_lbl} ({name}) came to the foreground: {title[:80]}"
            if title
            else f"{_fg_app_lbl} ({name}) came to the foreground and was terminated"
        )
        self.report(
            "FOREGROUND_APP_CHANGED",
            _fg_detail,
            throttle_s=15,
            process=name,
            app_name=_fg_app_lbl,
            window_title=title[:180],
        )

    def _check_foreground(self) -> None:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return
        exam_hwnd = self._exam_hwnd if (self._exam_hwnd and user32.IsWindow(self._exam_hwnd)) else self._find_exam_window()
        if exam_hwnd and hwnd == exam_hwnd:
            cancel_speech("focus")
        self._enforce_foreground_immediate(hwnd)

    def on_foreground_event(self, hwnd: int) -> None:
        """Called directly by Windows SetWinEventHook within < 1ms on any foreground change."""
        try:
            if self.enforcing and hwnd:
                self._enforce_foreground_immediate(hwnd, from_hook=True)
        except Exception:
            pass

    def focus_enforcement_loop(self) -> None:
        """High-frequency (5ms) focus watchdog ensuring zero-latency exam kiosk lock and taskbar suppression."""
        if IS_WINDOWS:
            _attach_interactive_desktop()
        while self.running and IS_WINDOWS:
            try:
                if self.enforcing:
                    hide_taskbar_global()
                    exam_hwnd = self._exam_hwnd if (self._exam_hwnd and user32.IsWindow(self._exam_hwnd)) else self._find_exam_window()
                    if exam_hwnd:
                        if user32.IsIconic(exam_hwnd):
                            user32.ShowWindow(exam_hwnd, 9)  # SW_RESTORE
                            user32.SetForegroundWindow(exam_hwnd)
                        fg = user32.GetForegroundWindow()
                        fg_root = user32.GetAncestor(fg, 3) if (fg and hasattr(user32, "GetAncestor")) else 0
                        fg_is_exam = (fg == exam_hwnd) or (isinstance(fg_root, int) and fg_root == exam_hwnd)
                        if not fg_is_exam and fg:
                            fg_pid = wintypes.DWORD()
                            user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
                            if self._exam_pid and fg_pid.value == self._exam_pid:
                                fg_is_exam = True
                        if fg and not fg_is_exam:
                            self._enforce_foreground_immediate(fg)
                        else:
                            self._last_fg = self._process_name(self._exam_pid) or "examproctor.exe"
                            if (GetWindowLongPtrW(exam_hwnd, -20) & 0x0008) == 0:
                                user32.SetWindowPos(exam_hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
                        # Detect Virtual Desktop switch unconditionally and force return
                        if dwmapi is not None:
                            cloaked = wintypes.DWORD()
                            if dwmapi.DwmGetWindowAttribute(exam_hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
                                if cloaked.value & 0x00000002:  # DWM_CLOAKED_SHELL
                                    self.report("VIRTUAL_DESKTOP_SWITCH_DETECTED", "Candidate navigated to another Virtual Desktop; forcing return", throttle_s=3)
                                    force_window_foreground(exam_hwnd)
            except Exception:
                pass
            time.sleep(0.025)

    BROWSER_NAMES = {"examproctor.exe", "qtwebengineprocess.exe"}

    @staticmethod
    def _is_app_window(hwnd, allow_cloaked: bool = False) -> bool:
        """A real, user-visible top-level window: not owned, not a tool window, and optionally not DWM-cloaked."""
        if user32.GetWindow(hwnd, 4):  # GW_OWNER
            return False
        if GetWindowLongPtrW(hwnd, -20) & 0x00000080:  # GWL_EXSTYLE & WS_EX_TOOLWINDOW
            return False
        if not allow_cloaked and dwmapi is not None:
            cloaked = wintypes.DWORD()
            if dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:  # DWMWA_CLOAKED
                return False
        return True

    def _browser_windows(self, allow_cloaked: bool = True) -> list:
        """[(hwnd, minimised, title, pid)] for visible top-level Chrome/Edge windows in Z-order."""
        found: list = []

        def cb(hwnd, _lparam):
            try:
                if user32.IsWindowVisible(hwnd):
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if self._process_name(pid.value) in self.BROWSER_NAMES and self._is_app_window(hwnd, allow_cloaked=allow_cloaked):
                        buf = ctypes.create_unicode_buffer(300)
                        user32.GetWindowTextW(hwnd, buf, 300)
                        found.append((hwnd, bool(user32.IsIconic(hwnd)), buf.value, pid.value))
            except Exception:
                pass
            return True

        user32.EnumWindows(WNDENUMPROC(cb), 0)
        return found

    def _is_exam_title(self, title: str) -> bool:
        if not title:
            return False
        low = title.lower()
        if _matches_blacklisted_title(low):
            return False
        return "uai lab" in low or "exam" in low or "lockdown" in low or "examination" in low or bool(self._server_host and self._server_host in low)

    def _focus_exam_window(self, only_if_minimised: bool = False) -> bool:
        """Un-minimise and elevate the exam window with guaranteed foreground activation and fullscreen restoration."""
        hwnd = self._exam_hwnd if (self._exam_hwnd and user32.IsWindow(self._exam_hwnd)) else self._find_exam_window()
        if not hwnd:
            return False
        iconic = bool(user32.IsIconic(hwnd))
        if only_if_minimised and not iconic and user32.GetForegroundWindow() == hwnd:
            return False
        force_window_foreground(hwnd)
        # Ensure window spans full screen without injecting synthetic F11 (prevents modal Esc/flicker)
        try:
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            screen_w = int(user32.GetSystemMetrics(0) or 0)
            screen_h = int(user32.GetSystemMetrics(1) or 0)
            if screen_w > 0 and screen_h > 0 and ((rect.right - rect.left < screen_w) or (rect.bottom - rect.top < screen_h)):
                user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, screen_w, screen_h, 0x0010 | 0x0040)
        except Exception:
            pass
        return iconic

    def _check_virtual_desktop(self) -> None:
        """Detects if exam window has been switched away via Windows 10/11 Virtual Desktops."""
        if not IS_WINDOWS or dwmapi is None:
            return
        checked_hw = set()
        exam_hw = self._exam_hwnd
        if exam_hw and user32.IsWindow(exam_hw):
            checked_hw.add(exam_hw)
            cloaked = wintypes.DWORD()
            if dwmapi.DwmGetWindowAttribute(exam_hw, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
                if cloaked.value & 0x00000002:
                    self.report("VIRTUAL_DESKTOP_SWITCH_DETECTED", "Candidate navigated to another Virtual Desktop; forcing return", throttle_s=3)
                    force_window_foreground(exam_hw)
                    return
        windows = self._browser_windows()
        for hwnd, _iconic, title, _pid in windows:
            if hwnd not in checked_hw and self._is_exam_title(title):
                cloaked = wintypes.DWORD()
                if dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
                    if cloaked.value & 0x00000002:  # DWM_CLOAKED_SHELL / Inactive Virtual Desktop
                        self.report("VIRTUAL_DESKTOP_SWITCH_DETECTED", "Candidate navigated to another Virtual Desktop; forcing return", throttle_s=3)
                        force_window_foreground(hwnd)
                        break

    def _blanker_thread_loop(self) -> None:
        """Runs on a single dedicated thread so CreateWindowExW and DestroyWindow never cross threads."""
        _attach_interactive_desktop()
        last_rects: List[Tuple[int, int, int, int]] = []
        msg = wintypes.MSG()
        while not self._blanker_stop_ev.is_set() and self.running:
            with self._blanker_lock:
                desired = list(self._blanker_rects) if self._blanker_rects is not None else []
            if desired != last_rects:
                if len(desired) == len(self._secondary_blankers) and desired:
                    for hwnd, (bx, by, bw, bh) in zip(self._secondary_blankers, desired):
                        if user32.IsWindow(hwnd):
                            user32.SetWindowPos(hwnd, wintypes.HWND(-1), bx, by, bw, bh, 0x0040)
                else:
                    for hwnd in self._secondary_blankers:
                        try:
                            user32.DestroyWindow(hwnd)
                        except Exception:
                            pass
                    self._secondary_blankers.clear()
                    for left, top, width, height in desired:
                        hwnd = user32.CreateWindowExW(
                            0x00000008 | 0x00000080,  # WS_EX_TOPMOST | WS_EX_TOOLWINDOW
                            "STATIC",
                            "ExamProctor - Secondary Display Disabled",
                            0x90000000 | 0x00000004,  # WS_VISIBLE | WS_POPUP | SS_BLACKRECT
                            left, top, width, height,
                            None, None, None, None
                        )
                        if hwnd:
                            user32.SetWindowPos(hwnd, wintypes.HWND(-1), left, top, width, height, 0x0040)
                            self._secondary_blankers.append(hwnd)
                last_rects = desired
            elif self._secondary_blankers and desired:
                for hwnd, (bx, by, bw, bh) in zip(self._secondary_blankers, desired):
                    if user32.IsWindow(hwnd):
                        user32.SetWindowPos(hwnd, wintypes.HWND(-1), bx, by, bw, bh, 0x0040)
            try:
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
            except Exception:
                pass
            time.sleep(0.2)
        for hwnd in self._secondary_blankers:
            try:
                user32.DestroyWindow(hwnd)
            except Exception:
                pass
        self._secondary_blankers.clear()

    def _ensure_secondary_blankers(self, c_monitors: int) -> None:
        """Covers extended secondary monitors only, never covering any primary or cloned primary display."""
        if not IS_WINDOWS:
            return
        if c_monitors <= 1:
            with self._blanker_lock:
                self._blanker_rects = []
            return

        primary_rects: List[Tuple[int, int, int, int]] = []
        candidate_rects: List[Tuple[int, int, int, int]] = []

        def _enum_cb(hmon, _hdc, _lprect, _lparam):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                left = int(mi.rcMonitor.left)
                top = int(mi.rcMonitor.top)
                right = int(mi.rcMonitor.right)
                bottom = int(mi.rcMonitor.bottom)
                width = right - left
                height = bottom - top
                if width > 200 and height > 200:
                    if mi.dwFlags & 1:  # MONITORINFOF_PRIMARY
                        primary_rects.append((left, top, right, bottom))
                    else:
                        candidate_rects.append((left, top, width, height))
            return True

        MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
        user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_enum_cb), 0)

        non_primary_rects: List[Tuple[int, int, int, int]] = []
        for left, top, width, height in candidate_rects:
            right = left + width
            bottom = top + height
            overlaps_primary = False
            for pl, pt, pr, pb in primary_rects:
                iw = max(0, min(right, pr) - max(left, pl))
                ih = max(0, min(bottom, pb) - max(top, pt))
                if iw * ih > 0.30 * (width * height):
                    overlaps_primary = True
                    break
            if not overlaps_primary:
                non_primary_rects.append((left, top, width, height))

        with self._blanker_lock:
            if getattr(self, "_ui_bridge", None) is not None:
                # Native Qt MultiMonitorCurtainManager owns secondary display blanking cleanly
                self._blanker_rects = []
                return
            self._blanker_rects = non_primary_rects
            if non_primary_rects and (self._blanker_thread is None or not self._blanker_thread.is_alive()):
                self._blanker_stop_ev.clear()
                t = threading.Thread(target=self._blanker_thread_loop, daemon=True, name="blanker")
                t.start()
                self._blanker_thread = t
                self._worker_threads.append(t)

    def _close_blacklisted_browser_windows(self) -> None:
        """Close extra Chrome/Edge windows outside the designated exam kiosk window."""
        windows = self._browser_windows()
        if not windows:
            return
        exam_hwnd = self._exam_hwnd if (self._exam_hwnd and user32.IsWindow(self._exam_hwnd)) else self._find_exam_window()
        for hwnd, _iconic, title, pid in windows:
            if exam_hwnd and hwnd == exam_hwnd:
                continue
            if not exam_hwnd and self._is_exam_title(title):
                continue
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            time.sleep(0.04)
            if user32.IsWindow(hwnd) and pid != getattr(self, "_exam_pid", 0) and pid != os.getpid():
                try:
                    handle = kernel32.OpenProcess(0x0001, False, pid)
                    if handle:
                        kernel32.TerminateProcess(handle, 1)
                        kernel32.CloseHandle(handle)
                except Exception:
                    pass
            self.report("BLACKLISTED_PROCESS_KILLED", f"Closed unauthorized browser window: {title[:60]}", throttle_s=5, process="browser-window")
            if exam_hwnd:
                force_window_foreground(exam_hwnd)

    def _scan_window_titles(self) -> None:
        """Periodic scan of all top-level application windows for blacklisted window titles."""
        if not IS_WINDOWS:
            return
        me = os.getpid()
        exam_hwnd = self._exam_hwnd if (self._exam_hwnd and user32.IsWindow(self._exam_hwnd)) else self._find_exam_window()

        def cb(hwnd, _lparam):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                if exam_hwnd and hwnd == exam_hwnd:
                    return True
                if hwnd in getattr(self, "_secondary_blankers", ()):
                    return True
                # Scan both regular app windows AND WS_EX_TOOLWINDOW floating cheat overlays (only skip GW_OWNER child popups unless toolwindow)
                is_tool = bool(GetWindowLongPtrW(hwnd, -20) & 0x00000080)
                if not is_tool and not self._is_app_window(hwnd, allow_cloaked=True):
                    return True
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == me or pid.value == getattr(self, "_exam_pid", 0):
                    return True
                name = self._process_name(pid.value)
                if name in ("examproctor.exe", "examproctorfaculty.exe", "examproctorservice.exe", "qtwebengineprocess.exe") or self._is_verified_system_exe(pid.value, name):
                    return True
                if name in (
                    "igcc.exe", "intelgraphicscommandcenter.exe", "cptoolhost.exe", "igfxtray.exe", "gcctranslator.exe",
                    "omencommandcenter.exe", "omengaminghub.exe", "omencap.exe", "omencommandcenterbackground.exe",
                    "hpsystemeventutilityhost.exe", "hpsystemeventutility.exe", "hpcommrecovery.exe",
                ):
                    return True
                if dwmapi is not None:
                    cloaked = wintypes.DWORD()
                    if dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value != 0:
                        return True
                buf = ctypes.create_unicode_buffer(300)
                user32.GetWindowTextW(hwnd, buf, 300)
                title = buf.value
                if not title:
                    return True
                low = title.lower()
                if any(k in low for k in (
                    "intel graphics", "intel® graphics", "intel(r) graphics", "graphics command center",
                    "omen gaming hub", "omen command center", "hp system event utility",
                )):
                    return True
                if _matches_blacklisted_title(low):
                    user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                    if pid.value != getattr(self, "_exam_pid", 0):
                        self._kill_tree(pid.value, self._process_snapshot(), image_name=name)
                    self.report("BLACKLISTED_WINDOW_DETECTED", f"Closed prohibited application window: '{title[:60]}' ({name}, PID {pid.value})", throttle_s=10, process=name)
            except Exception:
                pass
            return True

        user32.EnumWindows(WNDENUMPROC(cb), 0)

    @staticmethod
    def _removable_drives() -> set:
        if not IS_WINDOWS:
            return set()
        drives = set()
        mask = kernel32.GetLogicalDrives()
        for i in range(26):
            if mask & (1 << i):
                letter = f"{chr(65 + i)}:\\"
                if kernel32.GetDriveTypeW(letter) == 2:  # DRIVE_REMOVABLE
                    drives.add(letter)
        return drives

    @staticmethod
    def _process_snapshot() -> list:
        """[(pid, parent_pid, exe_name_lower)] via psutil or ToolHelp32 API."""
        if _HAVE_PSUTIL and psutil is not None:
            try:
                procs = []
                for p in psutil.process_iter(['pid', 'ppid', 'name']):
                    try:
                        name = (p.info['name'] or '').lower()
                        procs.append((p.info['pid'], p.info['ppid'] or 0, name))
                    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                        continue
                return procs
            except Exception:
                pass
        if not IS_WINDOWS:
            return []
        snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if not snap or snap == ctypes.c_void_p(-1).value or snap == -1:
            return []
        procs = []
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                procs.append((int(entry.th32ProcessID), int(entry.th32ParentProcessID), entry.szExeFile.lower()))
                ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)
        return procs

    @staticmethod
    def _ancestor_pids(procs: list) -> set:
        """Return PIDs for this agent process and every ancestor up to root."""
        ppid_map = {int(pid): int(ppid) for pid, ppid, _ in procs if pid}
        anc = {os.getpid()}
        cur = os.getpid()
        for _ in range(32):
            par = ppid_map.get(cur)
            if not par or par in anc:
                break
            anc.add(par)
            cur = par
        return anc

    @staticmethod
    def _kill_tree(root_pid: int, procs: list, image_name: str = "") -> bool:
        """Terminate a process and its descendants strictly by verified PID tree. Returns True if terminated."""
        if root_pid <= 4 or root_pid in Watchdog._ancestor_pids(procs):
            return False
        if _HAVE_PSUTIL and psutil is not None:
            try:
                parent = psutil.Process(root_pid)
                children = parent.children(recursive=True)
                for child in children:
                    try:
                        child.kill()
                    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                        pass
                try:
                    parent.kill()
                    try:
                        parent.wait(timeout=0.35)
                    except (psutil.TimeoutExpired, psutil.NoSuchProcess):
                        pass
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    pass
                if not parent.is_running():
                    return True
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                return True
            except (psutil.AccessDenied, Exception):
                pass

        if not IS_WINDOWS:
            return False

        # On Windows: terminate strictly by /T /PID (never blanket /IM which could hit unrelated windows)
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(root_pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, **_hidden_spawn_kwargs())
        except Exception:
            pass

        children_map: Dict[int, list] = {}
        for pid, ppid, _ in procs:
            children_map.setdefault(ppid, []).append(pid)
        order, stack = [], [root_pid]
        while stack:
            cur = stack.pop()
            order.append(cur)
            stack.extend(c for c in children_map.get(cur, []) if c != cur and c not in order)
        for pid in reversed(order):
            handle = kernel32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
            if handle:
                try:
                    kernel32.TerminateProcess(handle, 1)
                except Exception:
                    pass
                finally:
                    kernel32.CloseHandle(handle)

        if _HAVE_PSUTIL and psutil is not None:
            try:
                return not psutil.pid_exists(root_pid)
            except Exception:
                pass
        return True

    def _daemon_kill_pids(self, pids: List[int]) -> set:
        """Ask privileged ExamProctorService (LocalSystem) to terminate stubborn/elevated PIDs."""
        if not IS_WINDOWS or not pids or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
            return set()
        now = time.monotonic()
        due: List[int] = []
        times = getattr(self, "_svc_kill_times", None)
        if times is None:
            times = {}
            self._svc_kill_times = times
        for p in pids:
            try:
                ip = int(p)
            except (TypeError, ValueError):
                continue
            if ip <= 4:
                continue
            if (now - times.get(ip, 0.0)) >= 8.0:
                times[ip] = now
                due.append(ip)
        if not due:
            return set()
        try:
            try:
                from windows_service import send_pipe_request  # type: ignore
            except ImportError:
                from client_agent.windows_service import send_pipe_request  # type: ignore
            resp = send_pipe_request({"verb": "KILL_PROHIBITED_PIDS", "pids": due}, timeout_sec=5.0)
            if isinstance(resp, dict) and resp.get("ok"):
                return {int(x) for x in (resp.get("killed") or [])}
        except Exception:
            pass
        return set()

    def _stop_remote_services(self, process_names: Optional[set] = None) -> None:
        """Stop Windows services backing remote-desktop/screen-sharing tools (throttled per service)."""
        if not IS_WINDOWS:
            return

        targets = []
        if process_names is None:
            targets = list(ALL_REMOTE_SHARING_SERVICES)
        else:
            seen = set()
            for pname in process_names:
                stem = pname.lower().strip()
                if stem.endswith(".exe"):
                    stem = stem[:-4]
                for key, svcs in REMOTE_SHARING_SERVICE_MAP.items():
                    if key in stem or stem in key:
                        for svc in svcs:
                            if svc not in seen:
                                seen.add(svc)
                                targets.append(svc)
        if not targets:
            return
        now = time.monotonic()
        due = []
        svc_times = getattr(self, "_svc_stop_times", None)
        if svc_times is None:
            svc_times = {}
            self._svc_stop_times = svc_times
        for svc in targets:
            last = svc_times.get(svc, 0.0)
            if process_names is None or (now - last) >= 3.0:
                svc_times[svc] = now
                due.append(svc)
        if not due:
            return

        def _stop_worker(service_list: list) -> None:
            for svc in service_list:
                try:
                    subprocess.run(
                        ["sc", "stop", svc],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=2,
                        **_hidden_spawn_kwargs(),
                    )
                except Exception:
                    pass

        threading.Thread(target=_stop_worker, args=(due,), daemon=True).start()

    @staticmethod
    def _visible_window_pids() -> Optional[set]:
        """Return PIDs owning at least one visible non-empty top-level window on Windows."""
        if not IS_WINDOWS or user32 is None:
            return None
        pids: set = set()
        try:
            def _cb(hwnd, _lp):
                try:
                    if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
                        if dwmapi is not None:
                            cloaked = wintypes.DWORD()
                            if dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value != 0:
                                return True
                        pid = wintypes.DWORD()
                        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                        if pid.value:
                            pids.add(int(pid.value))
                except Exception:
                    pass
                return True
            user32.EnumWindows(WNDENUMPROC(_cb), 0)
        except Exception:
            return None
        return pids

    _BACKGROUND_HELPER_SKIP_IF_INVISIBLE = frozenset({
        "msedgewebview2.exe", "msedgeview2.exe",
        "asusappservice.exe", "armourycrate.service.exe", "armourycrate.usersessionhelper.exe",
        "awcc.service.exe", "hphotkeyservice.exe", "dellservice.exe",
        "omencommandcenterbackground.exe", "nvidia overlay.exe", "nvidia share.exe", "copilot_setup.exe",
        "nvcontainer.exe", "nvdisplay.container.exe", "nvidia web helper.exe",
        "igfxem.exe", "igfxhk.exe", "igfxcuiservice.exe",
        "rtkauduservice64.exe", "realtekaudioservice.exe", "wavesmaxxaudio.exe", "nahimicservice.exe",
        "asusoptimization.exe", "lenovovantageservice.exe", "hpprintscan.exe",
        "yourphoneappproxy.exe", "phoneexperiencehost.exe",
        "gamebarpresencewriter.exe", "gamebarftserver.exe", "widgets.exe", "widgetservice.exe",
        "dellsupportassist.exe", "delloptimizer.exe", "armourycrate.exe", "lenovovantage.exe",
        "hpsystemeventutilityhost.exe", "omengaminghub.exe", "nitrosense.exe", "msicenter.exe",
        "radeonsoftware.exe", "amdsoftware.exe", "igcc.exe", "crossdeviceservice.exe",
        "crossdeviceresume.exe", "bcastdvr.exe", "hxtsr.exe", "microsoft.copilot.exe", "copilot.exe",
    })

    def _close_open_explorer_windows(self) -> None:
        """Close pre-existing File Explorer windows so they cannot capture focus underneath the exam shell."""
        if not IS_WINDOWS:
            return
        try:
            def _enum_exp(hwnd, _lp):
                try:
                    if not user32.IsWindowVisible(hwnd):
                        return True
                    cls_buf = ctypes.create_unicode_buffer(64)
                    user32.GetClassNameW(hwnd, cls_buf, 64)
                    if cls_buf.value in ("CabinetWClass", "ExploreWClass"):
                        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
                except Exception:
                    pass
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            user32.EnumWindows(WNDENUMPROC(_enum_exp), 0)
        except Exception:
            pass

    def _initial_cleanup(self) -> None:
        """Immediate pre-exam cleanup sweep to terminate all prohibited & open apps cleanly and suppress taskbar."""
        self._stop_remote_services(None)
        kill_task_manager()
        hide_taskbar_global()
        self._close_open_explorer_windows()
        if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
            _suppress_windows_notifications_and_focus(getattr(self, "state_dir", "") or "")
        try:
            if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
                user32.LockSetForegroundWindow(1)  # LSFW_LOCK = 1
        except Exception:
            pass
        self._scan_window_titles()
        me = os.getpid()
        exam_pid = int(getattr(self, "_exam_pid", 0) or 0)
        killed = set()
        failed_by_pid: Dict[int, str] = {}
        for sweep in range(3):
            try:
                procs = self._process_snapshot()
            except Exception:
                break
            vis_pids = self._visible_window_pids()
            sweep_prohibited = 0
            failed_by_pid = {}
            for pid, _ppid, name in procs:
                if pid == me or pid == exam_pid:
                    continue
                low = (name or "").lower().strip()
                is_bl = is_blacklisted_process(name)
                if is_bl and name in self._BACKGROUND_HELPER_SKIP_IF_INVISIBLE and vis_pids is not None and pid not in vis_pids:
                    continue
                is_vis = bool(
                    vis_pids is not None
                    and pid in vis_pids
                    and low
                    and low not in SYSTEM_PROTECTED_PROCESSES
                    and low not in self._STRICT_WINDOW_KEEP_EXES
                    and not self._is_verified_system_exe(pid, low)
                )
                if not (is_bl or is_vis):
                    continue
                sweep_prohibited += 1
                if self._kill_tree(pid, procs, image_name=name):
                    killed.add(name)
                else:
                    failed_by_pid[pid] = name
            if not failed_by_pid:
                if sweep_prohibited == 0:
                    break
            else:
                elevated_killed = self._daemon_kill_pids(list(failed_by_pid.keys()))
                for kpid in list(failed_by_pid.keys()):
                    if kpid in elevated_killed:
                        killed.add(failed_by_pid.pop(kpid))
            time.sleep(0.18)

        failed = [
            nm for pid, nm in failed_by_pid.items()
            if not (is_blacklisted_process(nm) and nm in self._BACKGROUND_HELPER_SKIP_IF_INVISIBLE)
        ]
        self._is_sanitized = (len(failed) == 0)
        self._initial_cleanup_done = True
        if killed:
            clean_list = ", ".join(sorted(n.replace('.exe', '') for n in killed))
            print(f"[AGENT] Initial pre-exam cleanup terminated: {clean_list}")

    _STRICT_WINDOW_KEEP_EXES = frozenset({
        "explorer.exe", "shellexperiencehost.exe", "searchhost.exe", "searchapp.exe",
        "startmenuexperiencehost.exe", "textinputhost.exe", "applicationframehost.exe",
        "sihost.exe", "ctfmon.exe", "taskhostw.exe", "runtimebroker.exe", "dwm.exe",
        "lockapp.exe", "logonui.exe", "consent.exe", "smartscreen.exe",
        "credentialuibroker.exe", "securityhealthsystray.exe", "securityhealthhost.exe",
        "musnotificationux.exe", "musnotification.exe", "pickerhost.exe", "werfault.exe", "audiodg.exe",
        "nvcontainer.exe", "nvdisplay.container.exe",
        "examproctor.exe", "qtwebengineprocess.exe", "examproctorservice.exe",
    })

    def _scan_processes(self) -> None:
        try:
            procs = self._process_snapshot()
        except Exception:
            return
        _task_mgr_exes = {"taskmgr.exe", "procexp.exe", "procexp64.exe", "processhacker.exe", "systeminformer.exe", "resmon.exe", "perfmon.exe"}
        if any((n or "").lower().strip() in _task_mgr_exes for _, _, n in procs):
            kill_task_manager()
        me = os.getpid()
        exam_pid = int(getattr(self, "_exam_pid", 0) or 0)
        killed_names = set()
        prohibited_running = []
        failed_entries = []
        vis_pids = self._visible_window_pids()
        for pid, _ppid, name in procs:
            if pid == me or pid == exam_pid:
                continue
            low = (name or "").lower().strip()
            is_blacklisted = is_blacklisted_process(name)
            is_unpermitted_visible_app = bool(
                vis_pids is not None
                and pid in vis_pids
                and low
                and low not in SYSTEM_PROTECTED_PROCESSES
                and low not in self._STRICT_WINDOW_KEEP_EXES
                and not self._is_verified_system_exe(pid, low)
            )
            if is_blacklisted or is_unpermitted_visible_app:
                if is_blacklisted and name in self._BACKGROUND_HELPER_SKIP_IF_INVISIBLE and vis_pids is not None and pid not in vis_pids:
                    continue
                success = self._kill_tree(pid, procs, image_name=name)
                ev_type = "BLACKLISTED_PROCESS_KILLED" if is_blacklisted else "UNAUTHORIZED_APP_KILLED"
                if success:
                    if name not in killed_names:
                        killed_names.add(name)
                        self.report(ev_type, f"Terminated prohibited application '{name}' (PID {pid})", throttle_s=15, process=name)
                else:
                    failed_entries.append((pid, name, is_blacklisted, ev_type))
        seen_failed_keys = set()
        strikes_map = getattr(self, "_failed_proc_strikes", None)
        if strikes_map is None:
            strikes_map = {}
            self._failed_proc_strikes = strikes_map
        if failed_entries:
            elevated_killed = self._daemon_kill_pids([e[0] for e in failed_entries])
            for pid, name, is_blacklisted, ev_type in failed_entries:
                if pid in elevated_killed:
                    if name not in killed_names:
                        killed_names.add(name)
                        self.report(ev_type, f"Terminated prohibited application '{name}' (PID {pid})", throttle_s=15, process=name)
                elif is_blacklisted:
                    if name in self._BACKGROUND_HELPER_SKIP_IF_INVISIBLE:
                        continue
                    fk = (pid, (name or "").lower().strip())
                    seen_failed_keys.add(fk)
                    strikes = strikes_map.get(fk, 0) + 1
                    strikes_map[fk] = strikes
                    prohibited_running.append(name)
                    if strikes >= 2:
                        self.report("BLACKLISTED_PROCESS_DETECTED", f"Prohibited application '{name}' is running (PID {pid}) and could not be terminated automatically", throttle_s=30, process=name)
                else:
                    prohibited_running.append(name)
        for stale_fk in list(strikes_map.keys()):
            if stale_fk not in seen_failed_keys:
                strikes_map.pop(stale_fk, None)
        if killed_names:
            self._stop_remote_services(killed_names)
        if not prohibited_running:
            cancel_speech("app")
        self._is_sanitized = (len(prohibited_running) == 0)

    def watchdog_loop(self) -> None:
        if not getattr(self, "_initial_cleanup_done", False):
            self._initial_cleanup()
        if self.vm_hint:
            self.report("VIRTUAL_MACHINE_DETECTED", f"Workstation appears to be a virtual machine: {self.vm_hint}", throttle_s=600)
        while self.running:
            try:
                if not getattr(self, "enforcing", True):
                    time.sleep(0.25)
                    continue
                if IS_WINDOWS:
                    disp = self._audit_displays()
                    c_monitors = disp["attached_monitors"]
                    self._ensure_secondary_blankers(c_monitors)
                    if c_monitors > 1:
                        self.report("MULTIPLE_MONITORS_DETECTED", f"{c_monitors} displays connected (secondary screens disabled)", throttle_s=20)
                    if disp["mirroring_drivers"]:
                        self.report("VIRTUAL_DISPLAY_DETECTED", f"Virtual mirroring driver detected: {', '.join(disp['mirroring_drivers'])}", throttle_s=30)
                    if c_monitors <= 1 and not disp["mirroring_drivers"]:
                        cancel_speech("display")
                    if user32.GetSystemMetrics(0x1000):
                        self.report("REMOTE_SESSION_DETECTED", "Running inside a Remote Desktop session", throttle_s=60)

                    self._check_virtual_desktop()
                    self._check_foreground()
                    self._close_blacklisted_browser_windows()
                    self._scan_window_titles()
                    self._check_hosts_tampering()
                    self._check_virtual_cameras()
                    if self._focus_exam_window(only_if_minimised=True):
                        self.report("WINDOW_MINIMIZED", "The exam window was minimised and has been restored", throttle_s=5)

                    drives = self._removable_drives()
                    for d in drives - self._drives:
                        self.report("USB_STORAGE_CONNECTED", f"Removable drive {d} connected", throttle_s=30)
                    self._drives = drives
                    self._scan_processes()
            except Exception as exc:
                print(f"[WATCHDOG] {exc}")
            time.sleep(0.4)  # High-frequency watchdog scan: check every 0.4 seconds matching offline enforcer

    def _check_hosts_tampering(self) -> None:
        """Inspects hosts file for DNS hijacking of university / exam domains."""
        try:
            hosts_path = os.path.expandvars(r"%SystemRoot%\System32\drivers\etc\hosts")
            if os.path.isfile(hosts_path):
                content = open(hosts_path, "r", encoding="utf-8", errors="ignore").read()
                server_host = (getattr(self, "_server_host", "") or "").split(":")[0].strip().lower()
                watch_domains = [d for d in (server_host, "examproctor", "supabase") if d and d not in ("localhost", "127.0.0.1")]
                suspicious = [
                    line for line in content.splitlines()
                    if line.strip() and not line.strip().startswith("#")
                    and any(dom in line.lower() for dom in watch_domains)
                ]
                if suspicious:
                    self.report("HOSTS_FILE_TAMPERED", f"Redirection entry in hosts file: {suspicious[0][:60]}", throttle_s=60)
        except Exception:
            pass

    def _check_virtual_cameras(self) -> None:
        """Detects active virtual camera software (CRITICAL +5) vs idle registered drivers (INFO 0)."""
        try:
            if not IS_WINDOWS:
                return
            import winreg
            _virt_cam_tokens = (
                "obs", "manycam", "vmix", "splitcam", "fakecam", "droidcam",
                "iriun", "nvidia broadcast", "xsplit", "camo", "epoccam",
                "newtek ndi", "ndi webcam", "chromacam", "snap camera", "youcam", "virtual camera",
            )
            _active_vcam_procs = {
                "obs64.exe", "obs32.exe", "obs.exe", "manycam.exe", "vmix.exe",
                "vmix64.exe", "splitcam.exe", "droidcam.exe", "droidcamapp.exe",
                "iriunwebcam.exe", "xsplit.core.exe", "xsplitvc.exe", "camo studio.exe",
                "epoccam.exe", "epoccamservice.exe", "snap camera.exe", "youcam.exe",
                "nvidia broadcast.exe", "chromacam.exe", "ndiwebcam.exe",
            }
            running_procs = [name for _, _, name in self._process_snapshot()]
            active_hits = [
                pname for pname in running_procs
                if pname in _active_vcam_procs
                or ("virtualcam" in pname or "vcam" in pname or "droidcam" in pname or "iriun" in pname)
            ]

            _scan_roots = (
                (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceClasses\{65e8773d-8f56-11d0-a3b9-00a0c9223196}"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Classes\CLSID\{860BB310-5D01-11d0-BD3B-00A0C911CE86}\Instance"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Classes\CLSID\{860BB310-5D01-11d0-BD3B-00A0C911CE86}\Instance"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Classes\CLSID\{860BB310-5D01-11d0-BD3B-00A0C911CE86}\Instance"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Classes\MediaFoundation\Transforms\Category\{e5666d6b-3422-4eb6-a421-da7db1f8e207}"),
            )
            found_labels = []
            for hive, kpath in _scan_roots:
                try:
                    with winreg.OpenKey(hive, kpath) as key:
                        count = winreg.QueryInfoKey(key)[0]
                        for i in range(count):
                            sub = winreg.EnumKey(key, i)
                            low_sub = sub.lower()
                            label = low_sub
                            if not any(v in low_sub for v in _virt_cam_tokens):
                                try:
                                    with winreg.OpenKey(key, sub) as sk:
                                        fn, _ = winreg.QueryValueEx(sk, "FriendlyName")
                                        label = str(fn or "").lower()
                                except OSError:
                                    pass
                            if any(v in label for v in _virt_cam_tokens):
                                found_labels.append(label[:60])
                                break
                except Exception:
                    continue
                if found_labels:
                    break

            if active_hits:
                desc = f"{active_hits[0]} ({found_labels[0]})" if found_labels else active_hits[0]
                self.report("VIRTUAL_CAMERA_DETECTED", f"Active virtual camera running: {desc[:60]}", throttle_s=300)
            elif found_labels and not getattr(self, "_reported_idle_vcam", False):
                # Installed drivers like OBS Virtual Camera stay in the Windows Registry even when OBS is closed.
                # Log once as informational (0 points) instead of locking candidates in a +5/+5 loop.
                self._reported_idle_vcam = True
                self.report("VIRTUAL_CAMERA_DRIVER_REGISTERED", f"Idle virtual camera driver registered (process not running): {found_labels[0]}", throttle_s=3600)
        except Exception:
            pass

    @staticmethod
    def volume_step(audio, report) -> bool:
        """One enforcement pass. Returns True if volume was changed/unmuted."""
        lvl, muted = audio.get()
        if muted or lvl < 0.99:
            audio.force_full()
            report("VOLUME_RESTORED", f"Workstation audio unmuted and restored to 100% (was {lvl * 100:.0f}%, muted={muted})")
            return True
        return False

    def _audit_audio_and_bluetooth(self) -> None:
        """Disables Windows Bluetooth radio and Bluetooth/wireless audio endpoints during the exam so announcements play on laptop speakers (0 penalty points)."""
        if not IS_WINDOWS or os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
            return
        if not (self.running and self.enforcing):
            return
        bt_lock = getattr(self, "_bt_audit_lock", None)
        if bt_lock is not None:
            if not bt_lock.acquire(timeout=0.5):
                return
        try:
            if not (self.running and self.enforcing):
                return
            bt_radio_res = _win_bluetooth_radio_set(False, state_dir=self.state_dir)
            if bt_radio_res.get("was_on"):
                self._win_bt_radio_was_on = True
            if not (self.running and self.enforcing):
                return
            ps_script = (
                "$ep = Get-PnpDevice -Class AudioEndpoint -ErrorAction SilentlyContinue | "
                "Where-Object { ($_.Status -eq 'OK' -or $_.Status -eq 'Degraded') -and ($_.InstanceId -like '*BTHENUM*' -or $_.InstanceId -like '*BTHHFENUM*' -or $_.InstanceId -like '*BTHLE*' -or $_.FriendlyName -match 'AirPods|Buds|Bluetooth|Wireless|boAt|Rockerz|USB Audio|Dongle') -and ($_.FriendlyName -notmatch 'Speaker|Built-in|Internal') }; "
                "$bt = Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | "
                "Where-Object { ($_.Status -eq 'OK' -or $_.Status -eq 'Degraded') -and ($_.InstanceId -like '*BTHENUM*' -or $_.InstanceId -like '*BTHHFENUM*' -or $_.InstanceId -like '*BTHLE*' -or $_.FriendlyName -match 'Audio|Headset|Headphone|Hands-Free|Earbuds|Pods|Avrcp|A2dp|Personal Area Network') }; "
                "$devices = @($ep) + @($bt) | Where-Object { $_ -ne $null }; "
                "if ($devices) { "
                "    foreach ($d in $devices) { Write-Output $d.FriendlyName }; "
                "    $devices | Disable-PnpDevice -Confirm:$false -ErrorAction SilentlyContinue "
                "}"
            )
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
                capture_output=True, text=True, timeout=8, **_hidden_spawn_kwargs()
            )
            if not (self.running and self.enforcing):
                return
            detected = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
            if bt_radio_res.get("changed") and not detected:
                detected = ["Bluetooth Radio"]
            if detected:
                dev_str = ", ".join(dict.fromkeys(detected))[:160]
                now_mono = time.monotonic()
                seen_bt = getattr(self, "_reported_bt_audio_devs", None)
                if seen_bt is None:
                    seen_bt = {}
                    self._reported_bt_audio_devs = seen_bt
                if dev_str not in seen_bt or (now_mono - seen_bt[dev_str]) >= 300.0:
                    seen_bt[dev_str] = now_mono
                    self.report("BLUETOOTH_AUDIO_BLOCKED", f"Bluetooth / wireless audio disabled for exam announcements: {dev_str}", throttle_s=30)
                if self._audio and self.running and self.enforcing:
                    try:
                        self._audio.force_full()
                    except Exception:
                        pass
        except Exception:
            pass
        finally:
            if bt_lock is not None:
                try:
                    bt_lock.release()
                except RuntimeError:
                    pass

    def volume_loop(self) -> None:
        if not IS_WINDOWS or not self._audio:
            return
        if self._orig_vol is None:
            try:
                self._orig_vol, self._orig_mute = self._audio.get()
            except Exception:
                pass
        warned = False
        last_bt_check = 0.0
        while self.running:
            try:
                if not getattr(self, "enforcing", True):
                    time.sleep(0.25)
                    continue
                self.volume_step(self._audio, lambda t, d: self.report(t, d, throttle_s=10))
                now = time.time()
                if now - last_bt_check >= 2.5:
                    last_bt_check = now
                    self._audit_audio_and_bluetooth()
                warned = False
            except Exception as exc:
                if not warned:
                    print(f"[VOLUME] {exc}")
                    warned = True
            time.sleep(1.0)

    def clear_clipboard(self) -> None:
        """Immediately and thoroughly flushes the Windows clipboard."""
        if not IS_WINDOWS:
            return
        try:
            if user32.OpenClipboard(None):
                user32.EmptyClipboard()
                user32.CloseClipboard()
        except Exception:
            pass

    def clipboard_loop(self) -> None:
        while self.running and IS_WINDOWS:
            if not getattr(self, "enforcing", True):
                time.sleep(0.25)
                continue
            self.clear_clipboard()
            while True:
                try:
                    item = self._hook_q.get_nowait()
                except queue.Empty:
                    break
                ev_type, ev_detail, do_kill_tm = item[0], item[1], item[2]
                warn_text = item[3] if len(item) > 3 else ""
                if do_kill_tm:
                    kill_task_manager()
                self.record_blocked_key(ev_type, ev_detail, warn_text)
                self.clear_clipboard()
            time.sleep(0.15)

    def keyboard_loop(self) -> None:
        global _hook_handle, _mouse_hook_handle, _hook_thread_id, _winevent_hook, _winevent_proc_ref, _mouse_proc_ref
        if not IS_WINDOWS:
            return
        _attach_interactive_desktop()
        _hook_thread_id = int(kernel32.GetCurrentThreadId())
        msg = wintypes.MSG()
        # Pre-initialize Win32 thread message queue so PostThreadMessageW never fails
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._proc_ref = HOOKPROC(_keyboard_proc)
        _hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc_ref, kernel32.GetModuleHandleW(None), 0)
        if not _hook_handle:
            err_code = ctypes.get_last_error()
            print(f"[HOOK] Could not install keyboard hook (error {err_code}). Run as Administrator.")
            self.report("KEYBOARD_HOOK_FAILED", f"Low-level keyboard hook failed to install (error {err_code})", throttle_s=30)
            return
        print("[HOOK] Keyboard hook installed.")

        # Hidden window listening for WM_QUERYENDSESSION / WM_ENDSESSION so logoff/shutdown restores policies cleanly
        _end_session_hwnd = None
        _wnd_proc_ref = None
        try:
            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user32.DefWindowProcW.restype = ctypes.c_ssize_t
            WNDPROC_CB = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

            def _end_wnd_proc(hwnd, umsg, wparam, lparam):
                if umsg == 0x0011:  # WM_QUERYENDSESSION: never teardown hooks prematurely if user cancels
                    return 1
                if umsg == 0x0016:  # WM_ENDSESSION
                    if wparam:
                        shut_th = threading.Thread(
                            target=self.notify_os_shutdown,
                            args=("wm_endsession",),
                            daemon=True,
                        )
                        shut_th.start()
                        shut_th.join(timeout=1.8)
                        try:
                            self.stop()
                        except Exception:
                            pass
                    return 0
                return user32.DefWindowProcW(hwnd, umsg, wparam, lparam)

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [
                    ("style", wintypes.UINT),
                    ("lpfnWndProc", WNDPROC_CB),
                    ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wintypes.HANDLE),
                    ("hIcon", wintypes.HANDLE),
                    ("hCursor", wintypes.HANDLE),
                    ("hbrBackground", wintypes.HANDLE),
                    ("lpszMenuName", wintypes.LPCWSTR),
                    ("lpszClassName", wintypes.LPCWSTR),
                ]

            _wnd_proc_ref = WNDPROC_CB(_end_wnd_proc)
            wc = WNDCLASSW()
            wc.lpfnWndProc = _wnd_proc_ref
            wc.hInstance = kernel32.GetModuleHandleW(None)
            wc.lpszClassName = "UAISessionWatcherClass"
            user32.RegisterClassW(ctypes.byref(wc))
            _end_session_hwnd = user32.CreateWindowExW(0, "UAISessionWatcherClass", "UAIWatch", 0, 0, 0, 0, 0, None, None, wc.hInstance, None)
        except Exception:
            pass

        # Register low-level mouse hook to block trackpad horizontal swipe & mouse back/forward buttons
        try:
            self._mouse_proc_ref = HOOKPROC(_mouse_proc)
            _mouse_hook_handle = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc_ref, kernel32.GetModuleHandleW(None), 0)
            if _mouse_hook_handle:
                print("[HOOK] Mouse gesture & navigation hook installed (WH_MOUSE_LL).")
        except Exception as e:
            print(f"[HOOK] Mouse hook warning: {e}")

        # Register system-wide WinEvent hook for sub-millisecond foreground & window switch cancellation
        try:
            def _we_cb(h_hook, event, hwnd, id_obj, id_child, dw_thread, dw_ms):
                if not (_agent and _agent.enforcing):
                    return
                # 0x0014 = EVENT_SYSTEM_SWITCHSTART (Alt+Tab / task switcher starting)
                # Instantly dismiss task switcher with Escape without blocking keyboard hook message pump (>300ms timeout)
                if event == 0x0014:
                    user32.keybd_event(0x1B, 0, 0, UAI_KEY_MAGIC)  # VK_ESCAPE Down
                    user32.keybd_event(0x1B, 0, 2, UAI_KEY_MAGIC)  # VK_ESCAPE Up
                    if _agent._exam_hwnd:
                        threading.Thread(target=force_window_foreground, args=(_agent._exam_hwnd,), daemon=True).start()
                    return
                # 0x0016 = EVENT_SYSTEM_MINIMIZESTART (Window minimize requested for exam window)
                if event == 0x0016:
                    if _agent._exam_hwnd and hwnd == _agent._exam_hwnd:
                        threading.Thread(target=force_window_foreground, args=(_agent._exam_hwnd,), daemon=True).start()
                    return
                # 0x000A = EVENT_SYSTEM_MOVESIZESTART (Window move/resize gesture requested)
                if event == 0x000A:
                    if _agent._exam_hwnd and hwnd == _agent._exam_hwnd:
                        user32.keybd_event(0x1B, 0, 0, UAI_KEY_MAGIC)
                        user32.keybd_event(0x1B, 0, 2, UAI_KEY_MAGIC)
                        threading.Thread(target=force_window_foreground, args=(_agent._exam_hwnd,), daemon=True).start()
                    return
                # 0x0003 = EVENT_SYSTEM_FOREGROUND
                if event == 0x0003 and hwnd:
                    threading.Thread(target=_agent.on_foreground_event, args=(hwnd,), daemon=True).start()

            _winevent_proc_ref = WINEVENTPROC(_we_cb)
            _winevent_hook = user32.SetWinEventHook(
                0x0003, 0x0017, None, _winevent_proc_ref, 0, 0, 0x0000 | 0x0002
            )
            if _winevent_hook:
                print("[HOOK] Sub-millisecond window focus hook active (0x0003-0x0017).")
        except Exception as e:
            print(f"[HOOK] SetWinEventHook warning: {e}")

        try:
            while self.running:
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:  # 0 indicates WM_QUIT, -1 indicates an error
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if _end_session_hwnd:
                try:
                    user32.DestroyWindow(_end_session_hwnd)
                except Exception:
                    pass
                _end_session_hwnd = None
            try:
                user32.UnregisterClassW("UAISessionWatcherClass", kernel32.GetModuleHandleW(None))
            except Exception:
                pass
            if _winevent_hook:
                try:
                    user32.UnhookWinEvent(_winevent_hook)
                except Exception:
                    pass
                _winevent_hook = None
            if _hook_handle:
                try:
                    user32.UnhookWindowsHookEx(_hook_handle)
                except Exception:
                    pass
                _hook_handle = None
            if _mouse_hook_handle:
                try:
                    user32.UnhookWindowsHookEx(_mouse_hook_handle)
                except Exception:
                    pass
                _mouse_hook_handle = None

    @staticmethod
    def _disable_quick_edit() -> None:
        if not IS_WINDOWS:
            return
        try:
            handle = kernel32.GetStdHandle(wintypes.DWORD(-10 & 0xFFFFFFFF))  # STD_INPUT_HANDLE
            mode = wintypes.DWORD()
            if handle and handle != ctypes.c_void_p(-1).value and kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, (mode.value | 0x0080) & ~0x0040)  # +ENABLE_EXTENDED_FLAGS, -ENABLE_QUICK_EDIT_MODE

            # Hide console window completely so no console square or terminal remains visible
            hwnd_console = kernel32.GetConsoleWindow()
            if hwnd_console:
                user32.ShowWindow(hwnd_console, 0)  # SW_HIDE (instantly hide console from screen)
                hmenu = user32.GetSystemMenu(hwnd_console, False)
                if hmenu:
                    user32.EnableMenuItem(hmenu, 0xF060, 0x0000 | 0x0001)  # SC_CLOSE, MF_BYCOMMAND | MF_GRAYED
                    user32.DeleteMenu(hmenu, 0xF060, 0x0000)
        except Exception:
            pass

    @staticmethod
    def _restore_system_policies(state_dir: str = "") -> None:
        """Removes all exam restrictions from Windows Registry across HKCU, HKLM, and HKU."""
        if not IS_WINDOWS:
            return
        sys_keys = [
            "DisableTaskMgr", "DisableLockWorkstation", "DisableChangePassword",
            "DisableRegistryTools", "HideFastUserSwitching", "NoLogoff",
        ]
        exp_keys = [
            "NoWinKeys", "NoDesktop", "NoTrayContextMenu", "NoViewContextMenu",
            "DisabledHotkeys", "DisableVirtualDesktopManager", "NoWindowsHotKey", "ClassicShell",
            "NoLogoff", "NoClose",
        ]

        # Collect loaded HKU profile SIDs (excluding _Classes)
        hku_sids: List[str] = []
        try:
            idx = 0
            while True:
                try:
                    sid = winreg.EnumKey(winreg.HKEY_USERS, idx)
                    idx += 1
                    if not sid.lower().endswith("_classes") and sid != ".DEFAULT":
                        hku_sids.append(sid)
                except OSError:
                    break
        except Exception:
            pass

        def _delete_vals(root, subkey_path: str, names: List[str]) -> None:
            try:
                with winreg.OpenKey(root, subkey_path, 0, winreg.KEY_SET_VALUE) as key:
                    for val in names:
                        try:
                            winreg.DeleteValue(key, val)
                        except FileNotFoundError:
                            pass
            except OSError:
                pass

        in_svc_session = _is_system_service_session()
        roots_base = (winreg.HKEY_LOCAL_MACHINE,) if (in_svc_session and hku_sids) else (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
        for root in roots_base:
            _delete_vals(root, r"Software\Microsoft\Windows\CurrentVersion\Policies\System", sys_keys)
            if root == winreg.HKEY_LOCAL_MACHINE:
                try:
                    with winreg.OpenKey(
                        winreg.HKEY_LOCAL_MACHINE,
                        r"Software\Microsoft\Windows\CurrentVersion\Policies\System",
                        0,
                        winreg.KEY_SET_VALUE,
                    ) as sk:
                        winreg.SetValueEx(sk, "shutdownwithoutlogon", 0, winreg.REG_DWORD, 1)
                except OSError:
                    pass
            for subkey_path in (
                r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer",
                r"SOFTWARE\Policies\Microsoft\Windows\Explorer",
                r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Policies\Explorer",
                r"SOFTWARE\WOW6432Node\Policies\Microsoft\Windows\Explorer",
            ):
                _delete_vals(root, subkey_path, exp_keys)
            _delete_vals(root, r"SOFTWARE\Policies\Microsoft\Windows\System", ["AllowClipboardHistory"])

        for sid in hku_sids:
            _delete_vals(winreg.HKEY_USERS, f"{sid}\\Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\System", sys_keys)
            for subkey_path in (
                f"{sid}\\Software\\Microsoft\\Windows\\CurrentVersion\\Policies\\Explorer",
                f"{sid}\\Software\\Policies\\Microsoft\\Windows\\Explorer",
            ):
                _delete_vals(winreg.HKEY_USERS, subkey_path, exp_keys)
            _delete_vals(winreg.HKEY_USERS, f"{sid}\\Software\\Policies\\Microsoft\\Windows\\System", ["AllowClipboardHistory"])
            _delete_vals(winreg.HKEY_USERS, f"{sid}\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced", ["DisabledHotkeys"])
            try:
                with winreg.OpenKey(winreg.HKEY_USERS, f"{sid}\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced", 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, "TaskbarSd", 0, winreg.REG_DWORD, 1)
            except OSError:
                pass

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced", 0, winreg.KEY_SET_VALUE) as key:
                try:
                    winreg.DeleteValue(key, "DisabledHotkeys")
                except FileNotFoundError:
                    pass
                winreg.SetValueEx(key, "TaskbarSd", 0, winreg.REG_DWORD, 1)
        except OSError:
            pass

        # Re-enable Windows Shell auto-restart & verify Shell across HKCU and HKLM Winlogon
        in_svc_session = _is_system_service_session()
        roots_base = (winreg.HKEY_LOCAL_MACHINE,) if (in_svc_session and hku_sids) else (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
        for root in roots_base:
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon", 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, "AutoRestartShell", 0, winreg.REG_DWORD, 1)
                    if root == winreg.HKEY_LOCAL_MACHINE:
                        winreg.SetValueEx(key, "Shell", 0, winreg.REG_SZ, "explorer.exe")
                    else:
                        try:
                            winreg.DeleteValue(key, "Shell")
                        except FileNotFoundError:
                            pass
            except OSError:
                pass

        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Clipboard", 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "EnableClipboardHistory", 0, winreg.REG_DWORD, 1)
                winreg.SetValueEx(key, "ClipboardHistoryCloudEnabled", 0, winreg.REG_DWORD, 1)
        except OSError:
            pass

        _delete_vals(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Keyboard Layout", ["Scancode Map"])

        edgeui_targets = [(winreg.HKEY_LOCAL_MACHINE, ""), *[(winreg.HKEY_USERS, f"{sid}\\") for sid in hku_sids]]
        if not (in_svc_session and hku_sids):
            edgeui_targets.insert(0, (winreg.HKEY_CURRENT_USER, ""))
        for root, prefix in edgeui_targets:
            _delete_vals(root, f"{prefix}SOFTWARE\\Policies\\Microsoft\\Windows\\EdgeUI", ["AllowEdgeSwipe", "TurnOffMultitaskingGestures"])
            try:
                winreg.DeleteKey(root, f"{prefix}SOFTWARE\\Policies\\Microsoft\\Windows\\EdgeUI")
            except OSError:
                pass

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "ScreenSaveActive", 0, winreg.REG_SZ, "1")
        except OSError:
            pass

        # Restore accessibility settings (pre-exam .reg export -> Python snapshot -> aligned defaults)
        restored_acc_from_reg = False
        if state_dir and not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
            reg_backup = os.path.join(state_dir, "orig_accessibility.reg")
            if os.path.isfile(reg_backup):
                try:
                    res_imp = subprocess.run(
                        ["reg", "import", reg_backup],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
                        **_hidden_spawn_kwargs(),
                    )
                    if res_imp.returncode == 0:
                        restored_acc_from_reg = True
                except Exception:
                    pass

        acc_defaults = (
            (r"Control Panel\Accessibility\StickyKeys", "Flags", "506"),
            (r"Control Panel\Accessibility\Keyboard Response", "Flags", "122"),
            (r"Control Panel\Accessibility\Keyboard Response", "DelayBeforeAcceptance", "0"),
            (r"Control Panel\Accessibility\Keyboard Response", "AutoRepeatDelay", "0"),
            (r"Control Panel\Accessibility\Keyboard Response", "AutoRepeatRate", "0"),
            (r"Control Panel\Accessibility\Keyboard Response", "BounceTime", "0"),
            (r"Control Panel\Accessibility\ToggleKeys", "Flags", "58"),
        )
        if not restored_acc_from_reg:
            for subkey, val_name, default_val in acc_defaults:
                snap_key = f"{subkey}\\{val_name}"
                val, val_type = _accessibility_orig_settings.get(snap_key, (default_val, winreg.REG_SZ))
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
                        winreg.SetValueEx(key, val_name, 0, val_type, val)
                except OSError:
                    pass
            for subkey, val_name, default_val in acc_defaults:
                for sid in hku_sids:
                    try:
                        with winreg.OpenKey(winreg.HKEY_USERS, f"{sid}\\{subkey}", 0, winreg.KEY_SET_VALUE) as key:
                            winreg.SetValueEx(key, val_name, 0, winreg.REG_SZ, default_val)
                    except OSError:
                        pass

        global _suppress_tp_broadcast
        try:
            _suppress_tp_broadcast = True
            restore_touchpad_gestures()
        finally:
            _suppress_tp_broadcast = False
        try:
            if state_dir and not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
                tp_reg = os.path.join(state_dir, "orig_touchpad.reg")
                if os.path.isfile(tp_reg):
                    subprocess.run(
                        ["reg", "import", tp_reg],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
                        **_hidden_spawn_kwargs(),
                    )
        except Exception:
            pass

        try:
            restore_taskbar_global()
        except Exception:
            pass

        try:
            restore_topmost_windows()
        except Exception:
            pass

        try:
            # Restore notifications, Action Center, ForegroundLockTimeout and unlock foreground window
            _restore_windows_notifications_and_focus(state_dir)
            SPI_SETFOREGROUNDLOCKTIMEOUT = 0x2001
            SPIF_UPDATEINIFILE = 0x0001
            SPIF_SENDCHANGE = 0x0002
            user32.SystemParametersInfoW(SPI_SETFOREGROUNDLOCKTIMEOUT, 0, ctypes.c_void_p(0), SPIF_UPDATEINIFILE | SPIF_SENDCHANGE)
            user32.LockSetForegroundWindow(2)  # LSFW_UNLOCK = 2
        except Exception:
            pass

        try:
            for rule_name in (
                "ExamProctor - HTTP (Port 8080)",
                "ExamProctor - HTTP (Port 8000)",
                "ExamProctor - HTTP (Port 80)",
                "ExamProctor - HTTP (Custom)",
                "ExamProctor - HTTP Outbound",
                "ExamProctor - HTTPS Outbound",
                "ExamProctor - HTTPS Redirect",
                "ExamProctor - Dev Port Outbound",
                "ExamProctor - Dev Port",
                "ExamProctor - WebSocket",
                "UAI Exam - HTTP (Port 8080)",
                "UAI Exam - HTTP (Port 8000)",
                "UAI Exam - HTTP (Port 80)",
                "UAI Exam - HTTP (Custom)",
                "UAI Exam - HTTP Outbound",
                "UAI Exam - HTTPS Outbound",
                "UAI Exam - HTTPS Redirect",
                "UAI Exam - Dev Port Outbound",
                "UAI Exam - Dev Port",
                "UAI Exam - WebSocket",
            ):
                subprocess.run(
                    ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={rule_name}"],
                    capture_output=True, timeout=3, check=False, **_hidden_spawn_kwargs()
                )
            subprocess.run(
                ["netsh", "advfirewall", "set", "allprofiles", "firewallpolicy", "blockinbound,allowoutbound"],
                capture_output=True, timeout=3, check=False, **_hidden_spawn_kwargs()
            )
            if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
                subprocess.run(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                     "Get-NetFirewallRule -DisplayName 'ExamProctor - Lock*' -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue; "
                     "Get-NetFirewallRule -DisplayName 'UAI Exam - *' -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue; "
                     "Get-NetFirewallRule -DisplayName '*sandbox*block*' -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, check=False, **_hidden_spawn_kwargs()
                )
        except Exception:
            pass

        try:
            # Terminate any rogue Intel graphics / HP OMEN GUI windows opened during session
            subprocess.run([
                "taskkill", "/F",
                "/IM", "igcc.exe", "/IM", "intelgraphicscommandcenter.exe", "/IM", "cptoolhost.exe",
                "/IM", "igfxtray.exe", "/IM", "gcctranslator.exe",
                "/IM", "OmenCommandCenter.exe", "/IM", "OmenGamingHub.exe", "/IM", "OmenCap.exe",
                "/IM", "HPSystemEventUtilityHost.exe", "/IM", "HPSystemEventUtility.exe"
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, **_hidden_spawn_kwargs())
        except Exception:
            pass

        try:
            # Re-enable Clipboard User Service, Bluetooth support service, Windows Audio service & endpoints
            subprocess.run(["sc", "config", "cbdhsvc", "start=", "auto"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False, **_hidden_spawn_kwargs())
            subprocess.run(["net", "start", "cbdhsvc"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False, **_hidden_spawn_kwargs())
            subprocess.run(["sc", "config", "bthserv", "start=", "auto"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False, **_hidden_spawn_kwargs())
            subprocess.run(["net", "start", "bthserv"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False, **_hidden_spawn_kwargs())
            subprocess.run(["sc", "config", "Audiosrv", "start=", "auto"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False, **_hidden_spawn_kwargs())
            subprocess.run(["net", "start", "Audiosrv"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False, **_hidden_spawn_kwargs())
            if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
                chk = subprocess.run(["sc", "query", "chromoting"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False, **_hidden_spawn_kwargs())
                if chk.returncode == 0:
                    subprocess.run(["sc", "config", "chromoting", "start=", "demand"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False, **_hidden_spawn_kwargs())
            ps_audio_restore = (
                "try { Get-PnpDevice -Class Bluetooth, AudioEndpoint -ErrorAction SilentlyContinue | "
                "Where-Object { $_.Status -ne 'OK' -or $_.ConfigManagerErrorCode -eq 22 } | Enable-PnpDevice -Confirm:$false -ErrorAction SilentlyContinue } catch {}"
            )
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_audio_restore],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12, check=False, **_hidden_spawn_kwargs())
            bt_state_path = os.path.join(state_dir, "orig_bt_radio.json") if state_dir else ""
            if bt_state_path and os.path.exists(bt_state_path):
                _win_bluetooth_radio_set(True, state_dir=state_dir)
        except Exception:
            pass

        try:
            def _launch_explorer_detached() -> None:
                if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV"):
                    subprocess.Popen(["explorer.exe"], shell=False)
                    return
                exp_exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")
                if not os.path.isfile(exp_exe):
                    exp_exe = "explorer.exe"
                flags = 0x01000000 | 0x00000008 | 0x00000200  # CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                try:
                    subprocess.Popen([exp_exe], shell=False, creationflags=flags)
                    return
                except OSError:
                    pass
                try:
                    subprocess.run(
                        ["powershell", "-NoProfile", "-Command",
                         "Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine='C:\\Windows\\explorer.exe'} | Out-Null"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4, check=False, **_hidden_spawn_kwargs()
                    )
                    return
                except Exception:
                    pass
                subprocess.Popen([exp_exe], shell=False, creationflags=0x00000008 | 0x00000200)

            # Refresh Windows Explorer hotkey tables & kernel FilterKeys/StickyKeys/ToggleKeys immediately without reboot
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                res = wintypes.DWORD(0)
                try:
                    class _FILTERKEYS(ctypes.Structure):
                        _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD), ("iWaitMSec", wintypes.DWORD), ("iDelayMSec", wintypes.DWORD), ("iRepeatMSec", wintypes.DWORD), ("iBounceMSec", wintypes.DWORD)]
                    class _KEYSTATE(ctypes.Structure):
                        _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD)]
                    fk = _FILTERKEYS(ctypes.sizeof(_FILTERKEYS), 0, 0, 0, 0, 0)
                    user32.SystemParametersInfoW(0x0033, ctypes.sizeof(_FILTERKEYS), ctypes.byref(fk), 0x01)
                    sk = _KEYSTATE(ctypes.sizeof(_KEYSTATE), 506)
                    user32.SystemParametersInfoW(0x003B, ctypes.sizeof(_KEYSTATE), ctypes.byref(sk), 0x01)
                    tk = _KEYSTATE(ctypes.sizeof(_KEYSTATE), 58)
                    user32.SystemParametersInfoW(0x0035, ctypes.sizeof(_KEYSTATE), ctypes.byref(tk), 0x01)
                    gv_on = ctypes.c_ulong(0x1F)
                    user32.SystemParametersInfoW(0x201B, 0, ctypes.byref(gv_on), 0x01)
                    user32.SendNotifyMessageW(0xFFFF, 0x001A, 0, "Policy")
                except Exception:
                    pass

                # Never kill explorer.exe from Session 0 / LocalSystem service context (Session 0 cannot respawn user's Session 1 shell).
                is_system_ctx = False
                try:
                    if os.environ.get("USERNAME", "").strip().upper() == "SYSTEM":
                        is_system_ctx = True
                    else:
                        sid = wintypes.DWORD(1)
                        if kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)) and int(sid.value) == 0:
                            is_system_ctx = True
                except Exception:
                    pass

                if not is_system_ctx:
                    # Only launch Explorer in an interactive session if the shell is missing;
                    # never kill an already-healthy taskbar (WM_SETTINGCHANGE above refreshes policies).
                    if not user32.FindWindowW("Shell_TrayWnd", None):
                        _launch_explorer_detached()
            else:
                if not user32.FindWindowW("Shell_TrayWnd", None):
                    _launch_explorer_detached()
        except Exception:
            pass

    _restore_task_mgr_policy = _restore_system_policies

    def start(self) -> None:
        global _agent
        _agent = self
        if getattr(self, "_exam_started", None) is None:
            self._exam_started = False
        _attach_interactive_desktop()
        self._disable_quick_edit()
        print("=" * 78)
        print(f"  UAI LAB EXAMINATIONS — SECURITY AGENT v{AGENT_VERSION}")
        print(f"  Candidate : {self.roll}    Server: {self.server}")
        print("=" * 78)
        self.report("WATCHDOG_AGENT_ONLINE", f"Agent started on {self.info['hostname']}", throttle_s=0)

        # Register cleanup on unhandled termination (main thread only for sys.excepthook)
        atexit.register(self.stop)

        if threading.current_thread() is threading.main_thread():
            orig_excepthook = sys.excepthook

            def on_exception(exc_type, exc_val, exc_tb):
                self.stop()
                orig_excepthook(exc_type, exc_val, exc_tb)

            sys.excepthook = on_exception

        if IS_WINDOWS and not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
            if not getattr(self, "_touchpad_disabled", False):
                snapshot_touchpad_gestures()
                self._touchpad_disabled = disable_touchpad_gestures()
                if self._touchpad_disabled:
                    self.report(
                        "TOUCHPAD_GESTURES_DISABLED",
                        "Three- and four-finger trackpad gestures have been disabled for exam security",
                        throttle_s=0,
                    )

        if IS_WINDOWS and not getattr(self, "_initial_cleanup_done", False):
            try:
                self._initial_cleanup()
            except Exception:
                pass

        targets = [
            self.heartbeat_loop,
            self.watchdog_loop,
            self.focus_enforcement_loop,
            self.clipboard_loop,
            self.keyboard_loop,
            self.volume_loop,
            self.camera_loop,
        ]
        for target in targets:
            th = threading.Thread(target=target, daemon=True)
            self._worker_threads.append(th)
            th.start()

        if IS_WINDOWS:
            handler_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

            def on_console(event):
                is_clean = bool(getattr(self, "_clean_exit", False))
                self.stop()
                if not is_clean:
                    self.report("AGENT_TERMINATED", f"Agent console closed (signal {event})", throttle_s=0)
                    self._flush_final()
                return False

            self._console_handler = handler_type(on_console)
            kernel32.SetConsoleCtrlHandler(self._console_handler, True)

        self._sig_exit: Optional[int] = None

        def sig_handler(signum, _frame):
            self._sig_exit = signum
            self.running = False

        try:
            signal.signal(signal.SIGINT, sig_handler)
            signal.signal(signal.SIGTERM, sig_handler)
            if hasattr(signal, "SIGHUP"):
                signal.signal(signal.SIGHUP, sig_handler)
        except Exception:
            pass

        try:
            while self.running:
                time.sleep(0.25)
        except KeyboardInterrupt:
            self._sig_exit = signal.SIGINT
        finally:
            _PA_LOG.info(
                "[AGENT] Watchdog main wait exited (running=%s, sig_exit=%s, clean_exit=%s)",
                self.running, self._sig_exit, getattr(self, "_clean_exit", False),
            )
            try:
                sys.excepthook = orig_excepthook
            except Exception:
                pass
            try:
                self.stop()
            except Exception:
                pass
            if self._sig_exit is not None and not getattr(self, "_clean_exit", False):
                try:
                    sig_name = signal.Signals(self._sig_exit).name
                except Exception:
                    sig_name = str(self._sig_exit)
                try:
                    self.report("AGENT_TERMINATED", f"Agent process signaled ({sig_name})", throttle_s=0)
                    self._flush_final()
                except Exception:
                    pass

    def stop(self) -> None:
        global _hook_handle, _mouse_hook_handle, _hook_thread_id, _winevent_hook
        stop_lock = getattr(self, "_base_stop_lock", None)
        if stop_lock is None:
            stop_lock = threading.RLock()
            self._base_stop_lock = stop_lock
        with stop_lock:
            if getattr(self, "_stopped", False):
                return
            self._stopped = True
        try:
            atexit.unregister(self.stop)
        except Exception:
            pass

        # 1. Stop enforcement & worker loops FIRST so focus_enforcement_loop cannot re-hide the taskbar
        #    and the hook thread releases WinEvent/WH_* hooks cleanly on its owning thread.
        self.running = False
        self.enforcing = False
        wake = getattr(self, "_wake_event", None)
        if wake is not None:
            wake.set()

        if IS_WINDOWS and _hook_thread_id:
            try:
                user32.PostThreadMessageW(_hook_thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass

        for th in self._worker_threads:
            if th.is_alive() and th != threading.current_thread():
                th.join(timeout=0.8)

        if IS_WINDOWS:
            _hook_thread_id = 0
            if _winevent_hook:
                try:
                    user32.UnhookWinEvent(_winevent_hook)
                except Exception:
                    pass
                _winevent_hook = None
            if _hook_handle:
                try:
                    user32.UnhookWindowsHookEx(_hook_handle)
                except Exception:
                    pass
                _hook_handle = None
            if _mouse_hook_handle:
                try:
                    user32.UnhookWindowsHookEx(_mouse_hook_handle)
                except Exception:
                    pass
                _mouse_hook_handle = None
            restore_taskbar_global()
            restore_topmost_windows()
            try:
                user32.LockSetForegroundWindow(2)  # LSFW_UNLOCK = 2
            except Exception:
                pass

        # Wait for any in-flight _audit_audio_and_bluetooth before restoring volume & Bluetooth
        bt_lock = getattr(self, "_bt_audit_lock", None)
        if bt_lock is not None:
            bt_lock.acquire(timeout=5.0)
        try:
            # 2. Restore System Volume
            if IS_WINDOWS and self._audio and self._orig_vol is not None:
                try:
                    self._audio.restore(self._orig_vol, bool(self._orig_mute))
                    print(f"[VOLUME] Restored original workstation volume to {round(self._orig_vol * 100)}%.")
                except Exception:
                    pass

            # 2b. Restore Bluetooth Service, Audio Endpoints, and Radio if disabled
            if IS_WINDOWS and not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
                try:
                    subprocess.run(["sc", "config", "bthserv", "start=", "auto"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4, check=False, **_hidden_spawn_kwargs())
                    subprocess.run(["net", "start", "bthserv"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6, check=False, **_hidden_spawn_kwargs())
                    subprocess.run(
                        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                         "try { Get-PnpDevice -Class Bluetooth, AudioEndpoint -ErrorAction SilentlyContinue | Where-Object { $_.Status -ne 'OK' -or $_.ConfigManagerErrorCode -eq 22 } | Enable-PnpDevice -Confirm:$false -ErrorAction SilentlyContinue } catch {}"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12, **_hidden_spawn_kwargs()
                    )
                    bt_state_path = os.path.join(self.state_dir, "orig_bt_radio.json") if self.state_dir else ""
                    if getattr(self, "_win_bt_radio_was_on", False) or (bt_state_path and os.path.exists(bt_state_path)):
                        _win_bluetooth_radio_set(True, state_dir=self.state_dir)
                except Exception:
                    pass
        finally:
            if bt_lock is not None:
                try:
                    bt_lock.release()
                except RuntimeError:
                    pass

        # 3. Signal secondary display blanker owner thread to destroy blanker HWNDs safely
        if IS_WINDOWS:
            with self._blanker_lock:
                self._blanker_rects = []
            self._blanker_stop_ev.set()
            if self._blanker_thread and self._blanker_thread.is_alive() and self._blanker_thread != threading.current_thread():
                self._blanker_thread.join(timeout=1.0)
            self._secondary_blankers.clear()

        # 4. Restore Task Manager & System Registry Policies
        self._restore_system_policies(self.state_dir)

        # 5. Join worker threads cleanly
        for th in self._worker_threads:
            if th.is_alive() and th != threading.current_thread():
                th.join(timeout=0.4)

        if self._desktop_isolation:
            try:
                self._desktop_isolation.exit()
            except Exception:
                pass

        print("[AGENT] Stopped. All hooks and policies restored cleanly.")


_POSIX_LOCK_FDS: List[Any] = []


def single_instance(name: str, state_dir: str = ""):
    if not IS_WINDOWS:
        try:
            import fcntl
            lock_dir = state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam")
            os.makedirs(lock_dir, exist_ok=True)
            safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
            lock_path = os.path.join(lock_dir, f"{safe_name}.lock")
            fh = open(lock_path, "w")
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _POSIX_LOCK_FDS.append(fh)
            return True
        except (ImportError, OSError):
            return False
    kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def main() -> None:
    p = argparse.ArgumentParser(description="UAI Lab Examinations security agent")
    p.add_argument("--server", "-s", default="http://localhost:8473")
    p.add_argument("--roll", "-r", default="")
    p.add_argument("--slot", default="")
    p.add_argument("--key", default="")
    p.add_argument("--lab", default="")
    p.add_argument("--state-dir", default=os.path.join(os.environ.get("ProgramData", os.path.expanduser("~")), "UAIExam"))
    p.add_argument("--ca-cert", default="", help="Path to server_ca.crt for HTTPS verification")
    p.add_argument("--insecure-ssl", action="store_true", help="Allow unverified SSL in emergency lab setup")
    p.add_argument("--policy", choices=("apply", "restore"), default="",
                   help="macOS/Linux only: apply or remove the browser lockdown policies (run as root by the launcher)")
    p.add_argument("--isolated-desktop", action="store_true", help="Run exam on an isolated Win32 Desktop without Explorer")
    p.add_argument("--check-vm", action="store_true", help="Print detected virtual machine / hypervisor and exit 42 if detected")
    p.add_argument("--check-remote", action="store_true", help="Print detected remote desktop session and exit 43 if detected")
    p.add_argument("--preflight-check", action="store_true", help="Check both VM (exit 42) and Remote Desktop (exit 43) in one fast pass")
    p.add_argument("--check-ax", action="store_true", help="Check OS accessibility/input permission and exit 0")
    p.add_argument("--preclean", action="store_true", help="Terminate all prohibited background applications and services before browser launch")
    args = p.parse_args()
    server = args.server.strip().rstrip("/")
    if not server.startswith("http://") and not server.startswith("https://"):
        server = f"http://{server}"

    # The macOS/Linux implementation lives in proctor_agent_posix.py and builds on this module's Watchdog.
    sys.modules.setdefault("proctor_agent", sys.modules[__name__])
    if args.check_ax:
        if IS_WINDOWS:
            sys.exit(0)
        import proctor_agent_posix
        sys.exit(0 if proctor_agent_posix.mac_accessibility_trusted() else 44)
    if args.preclean:
        if IS_WINDOWS:
            wd_tmp = Watchdog.__new__(Watchdog)
            wd_tmp._svc_stop_times = {}
            wd_tmp._stop_remote_services(None)
            wd_tmp._scan_window_titles = lambda: None
            me_pid = os.getpid()
            vis = wd_tmp._visible_window_pids()
            for _sweep in range(3):
                procs = wd_tmp._process_snapshot()
                rem = 0
                for pid, _ppid, name in procs:
                    if is_blacklisted_process(name) and pid != me_pid:
                        if name in wd_tmp._BACKGROUND_HELPER_SKIP_IF_INVISIBLE and vis is not None and pid not in vis:
                            continue
                        rem += 1
                        wd_tmp._kill_tree(pid, procs, image_name=name)
                if rem == 0:
                    break
                time.sleep(0.2)
            sys.exit(0)
        import proctor_agent_posix
        sys.exit(proctor_agent_posix.preclean_posix())
    def _win_detect_remote() -> str:
        if user32.GetSystemMetrics(0x1000):
            return "Windows Remote Desktop (RDP)"
        _win_rem_procs = {
            "anydesk.exe": "AnyDesk",
            "teamviewer.exe": "TeamViewer",
            "teamviewer_service.exe": "TeamViewer",
            "rustdesk.exe": "RustDesk",
            "parsec.exe": "Parsec",
            "pservice.exe": "Parsec",
            "tvnserver.exe": "TightVNC",
            "tvnviewer.exe": "TightVNC",
            "vncserver.exe": "VNC Server",
            "vncviewer.exe": "VNC Viewer",
            "winvnc.exe": "UltraVNC",
            "ultravnc.exe": "UltraVNC",
            "srservice.exe": "Splashtop",
            "splashtop.exe": "Splashtop",
            "todesk.exe": "ToDesk",
            "sunloginclient.exe": "Sunlogin",
            "deskin.exe": "DeskIn",
            "screenconnect.client.exe": "ScreenConnect",
            "quickassist.exe": "Quick Assist",
            "nomachine.exe": "NoMachine",
            "nxnode.exe": "NoMachine",
            "zohomeeting.exe": "Zoho Meeting",
            "zohoassist.exe": "Zoho Assist",
            "meshagent.exe": "MeshCentral",
            "ammyy.exe": "Ammyy Admin",
            "logmein.exe": "LogMeIn",
            "gotomypc.exe": "GoToMyPC",
            "chrome_remote_desktop_host.exe": "Chrome Remote Desktop",
            "remoting_host.exe": "Chrome Remote Desktop",
            "dwservice.exe": "DWService",
            "supremo.exe": "Supremo",
        }
        sess_name = os.environ.get("SESSIONNAME", "").strip().upper()
        if sess_name.startswith(("RDP-", "ICA-", "PCOIP-")):
            return f"Remote Session ({sess_name})"
        if psutil is not None:
            try:
                for p in psutil.process_iter(["name"]):
                    pname = (p.info.get("name") or "").lower()
                    if pname in _win_rem_procs:
                        return f"{_win_rem_procs[pname]} ({pname})"
            except Exception:
                pass
        else:
            try:
                for _pid, _ppid, pname in Watchdog._process_snapshot():
                    low_p = (pname or "").lower()
                    if low_p in _win_rem_procs:
                        return f"{_win_rem_procs[low_p]} ({low_p})"
            except Exception:
                pass
        return ""

    if args.preflight_check:
        if IS_WINDOWS:
            rem = _win_detect_remote()
            if rem:
                print(rem, flush=True)
                sys.exit(43)
            vm = Watchdog._detect_vm()
            if vm:
                print(vm, flush=True)
                sys.exit(42)
            sys.exit(0)
        else:
            import proctor_agent_posix
            rem = proctor_agent_posix.detect_remote_session()
            if rem:
                print(rem, flush=True)
                sys.exit(43)
            vm = proctor_agent_posix.detect_vm()
            if vm:
                print(vm, flush=True)
                sys.exit(42)
            sys.exit(0)
    if args.check_vm:
        if IS_WINDOWS:
            vm = Watchdog._detect_vm()
        else:
            import proctor_agent_posix
            vm = proctor_agent_posix.detect_vm()
        if vm:
            print(vm, flush=True)
            sys.exit(42)
        sys.exit(0)
    if args.check_remote:
        if IS_WINDOWS:
            rem = _win_detect_remote()
        else:
            import proctor_agent_posix
            rem = proctor_agent_posix.detect_remote_session()
        if rem:
            print(rem, flush=True)
            sys.exit(43)
        sys.exit(0)
    if args.policy:
        if IS_WINDOWS:
            print("[POLICY] Browser policies are managed by the Windows launcher; nothing to do.")
            return
        import proctor_agent_posix
        sys.exit(proctor_agent_posix.run_policy(args.policy, server, args.state_dir))

    global _GLOBAL_CA_CERT
    if args.ca_cert:
        _GLOBAL_CA_CERT = args.ca_cert
    if args.insecure_ssl:
        os.environ["UAI_INSECURE_SSL"] = "1"

    try:
        import logging_setup as _log_mod
    except Exception:
        try:
            from client_agent import logging_setup as _log_mod  # type: ignore[no-redef]
        except Exception:
            _log_mod = None  # type: ignore[assignment]
    if _log_mod is not None:
        _log_mod.scrub_runtime_env()
        try:
            _log_mod.configure_headless_logging(
                app_name="ExamProctor",
                log_dir=args.state_dir if getattr(args, "state_dir", "") else None,
            )
        except Exception:
            pass

    roll, slot, key = args.roll.strip().upper(), args.slot.strip(), args.key.strip()
    if IS_WINDOWS and roll and key:
        try:
            hwnd_console = kernel32.GetConsoleWindow()
            if hwnd_console:
                user32.ShowWindow(hwnd_console, 0)  # SW_HIDE: hide console immediately
        except Exception:
            pass
    if not single_instance("Global\\UAIExamAgent_Active", state_dir=args.state_dir):
        print("[AGENT] Another exam agent instance is already running on this workstation.")
        return
    if not (roll and slot and key):
        if sys.stdin is None or not sys.stdin.isatty():
            msg = "Launch via the ExamProctor desktop app (or supply --server, --roll, --slot, and --key)."
            _out = sys.stderr or sys.stdout
            if _out is not None:
                print(f"[AGENT] {msg}", file=_out)
            if IS_WINDOWS:
                try:
                    user32.MessageBoxW(None, msg, "UAI Exam Security Agent", 0x30)
                except Exception:
                    pass
            sys.exit(2)
        print("Register this workstation for the exam (ask the invigilator for the entry password).")
        lab = args.lab or input("Exam Lab ID (UAIEXAM-...): ").strip().upper()
        roll = roll or input("Your Roll Number: ").strip().upper()
        entry = getpass.getpass("Exam entry password: ")
        vm_hint = Watchdog._detect_vm() if IS_WINDOWS else __import__("proctor_agent_posix").detect_vm()
        while True:
            try:
                res = post_json(
                    f"{server}/api/agent/register",
                    {"exam_lab_id": lab, "entry_password": entry, "roll_number": roll, "vm_hint": vm_hint},
                    ca_cert=args.ca_cert,
                    state_dir=args.state_dir,
                )
                slot, key, roll = res["slot_id"], res["agent_key"], res["roll_number"]
                print(f"[AGENT] Registered for {res.get('exam_title')}")
                break
            except urllib.error.HTTPError as exc:
                err_msg = exc.read().decode(errors='ignore')[:250]
                print(f"[AGENT] Registration failed: {err_msg}")
                if exc.code == 403 and "virtual machine" in err_msg.lower():
                    print("[SECURITY BLOCK] Virtual machines are strictly prohibited for this exam.")
                    sys.exit(42)
                if "slot not found" in err_msg.lower() or "exam not found" in err_msg.lower():
                    lab = input("Exam Lab ID (retry): ").strip().upper()
                elif "candidate not found" in err_msg.lower() or "roll" in err_msg.lower():
                    roll = input("Your Roll Number (retry): ").strip().upper()
                entry = getpass.getpass("Exam entry password (retry): ")
            except Exception as exc:
                print(f"[AGENT] Server unreachable ({exc}); retrying in 5s...")
                time.sleep(5)

    if not single_instance(f"Global\\UAIExamAgent_{roll}", state_dir=args.state_dir):
        print("[AGENT] Another agent instance is already running for this candidate.")
        return
    if IS_WINDOWS:
        Watchdog(server, slot, roll, key, args.state_dir, ca_cert=args.ca_cert, isolated_desktop=args.isolated_desktop).start()
    else:
        import proctor_agent_posix
        proctor_agent_posix.make_watchdog(server, slot, roll, key, args.state_dir, ca_cert=args.ca_cert).start()


if __name__ == "__main__":
    main()
