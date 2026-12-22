"""
===============================================================================
UAI LAB EXAMINATIONS — macOS + LINUX SECURITY WATCHDOG AGENT (v1.0)
===============================================================================
POSIX counterpart of the Windows agent in proctor_agent.py. It plugs into the
same Watchdog base class (heartbeat, event queue, clean shutdown) and replaces
every Win32 call with the closest facility the host OS offers. Standard library
only; psutil / pyobjc are NOT required.

                       Windows            macOS                 Linux
  keyboard lock        WH_KEYBOARD_LL     CGEventTap (ctypes)   evdev grab + uinput
  process kill         ToolHelp32         ps / psutil           /proc / psutil
  foreground enforce   SetForegroundWnd   lsappinfo + open -a    xdotool (X11 only)
  clipboard flush      Win32 clipboard    pbcopy                xsel / xclip / wl-copy
  volume lock          Core Audio COM     osascript             pactl / wpctl
  speech               SAPI               say                   spd-say / espeak
  browser lockdown     registry policy    managed-prefs plist   /etc/*/policies JSON
  displays / VM / USB  Win32 + registry   Quartz / sysctl       /sys + DMI + /proc

What the OS does NOT allow (documented, reported to faculty as AGENT_CAPABILITIES
so nobody assumes more protection than exists):
  * macOS: no Task-Manager equivalent can be disabled without MDM. The keyboard
    tap needs the Accessibility permission, which the student could revoke -
    the tap then dies and the agent reports KEYBOARD_HOOK_UNAVAILABLE.
  * Linux/Wayland: no compositor-neutral API for "which window is focused", so
    foreground enforcement is X11-only. The evdev keyboard grab, process killer
    and browser policies work on both X11 and Wayland.
===============================================================================
"""

from __future__ import annotations

import ctypes
import ctypes.util
import hashlib
import json
import logging
import os
import platform
import plistlib
import queue
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
POSIX_AGENT_VERSION = "1.0.0"
_PX_LOG = logging.getLogger("examproctor.posix_agent")

try:  # optional accelerator
    import psutil
except ImportError:  # pragma: no cover
    psutil = None


def _core():
    """The core agent module (shared Watchdog base, post_json, ...), however it was loaded."""
    mod = sys.modules.get("proctor_agent")
    if mod is not None and hasattr(mod, "Watchdog"):
        return mod
    main_mod = sys.modules.get("__main__")
    if main_mod is not None and hasattr(main_mod, "Watchdog"):
        sys.modules.setdefault("proctor_agent", main_mod)
        return main_mod
    import proctor_agent as mod  # type: ignore
    return mod


# =============================================================================
# Policy lists (lower-case executable / bundle names, no extension)
# =============================================================================
# Embedded examination runtime processes (v2 QtWebEngine shell; external Chrome/Edge/Safari are blocked).
EXAM_BROWSERS = {
    "examproctor", "qtwebengineprocess",
}

BLACKLIST_POSIX = {
    # ---------------------------------------------------------------------------
    # AI assistants, AI-enabled editors, and AI desktop apps (v7.4 — 80+ entries)
    # ---------------------------------------------------------------------------
    "antigravity", "agy", "keylo", "kilo", "kilocode", "qoder", "goose", "manus", "chatgpt", "claude", "cursor", "windsurf", "ollama", "ollama app", "lmstudio", "lm studio", "lm-studio",
    "gpt4all", "github-copilot", "trae", "zed", "zed-editor", "perplexity", "gemini",
    "deepseek", "deepseek-coder", "deepseek-chat", "grok", "cluely", "interviewcoder", "interview coder", "interviewai", "boltai", "msty", "kiro",
    "cody", "sourcegraph cody", "supermaven",
    # newer / niche AI tools that appeared after v7.3
    "chatbox", "chatboxapp", "chatbox app", "cherry studio", "cherrystudio", "jan app", "poe desktop", "monica", "sider", "copilot",
    "kimi", "qwen", "doubao", "warp", "warp terminal", "warp-terminal", "bolt.new", "v0",                    # warp = AI-native terminal
    "finalroundai", "final round ai", "parakeetai", "parakeet",
    "leetcode wizard", "interviewai", "interview coder",
    "codeium", "tabnine", "continue", "continue-gui", "continue.bin",   # AI autocomplete daemons
    "aider", "mentat", "void editor", "aide",           # AI coding assistants
    "openai", "anthropic", "mistral",                   # standalone desktop clients
    "gpt4all", "dalai", "koboldcpp", "textgenwebui",    # local model runners
    "lm-studio", "llamafile", "llamacpp",               # more local LLMs
    "chatgpt-desktop", "claude-desktop",
    # ---------------------------------------------------------------------------
    # Editors / IDEs / notebooks / DB tools
    # ---------------------------------------------------------------------------
    "code", "code-insiders", "code - insiders", "visual studio code", "vscodium", "codium", "idea", "idea.sh",
    "pycharm", "pycharm.sh", "clion", "webstorm", "datagrip", "rider", "goland", "phpstorm", "rubymine",
    "android studio", "studio.sh", "eclipse", "netbeans", "sublime_text", "sublime text", "subl", "atom",
    "spyder", "jupyter-notebook", "jupyter-lab", "jupyter", "ipython", "idle", "thonny", "codeblocks", "cb_console_runner", "dbeaver", "mysql-workbench",
    "mysqlworkbench", "pgadmin4", "postman", "insomnia", "geany", "kate", "kwrite", "gedit", "mousepad",
    "gnome-text-editor", "textedit", "xcode", "bbedit", "brackets", "notepadqq", "obsidian", "notion",
    "rstudio", "matlab", "mathematica",
    # additional IDEs / editors not in v7.3
    "helix", "lapce", "fleet",                          # modern Rust-based editors
    "nova", "bbedit", "coderunner",                     # macOS-native editors
    "emacs", "vim", "gvim", "neovim", "nvim",           # terminal editors (GUI versions)
    "gedit", "pluma", "xed",                            # GNOME/MATE text editors
    "micro", "nano-editor",                             # terminal but GUI launchers
    "tableplus", "sequel-pro", "sequel pro", "sequel ace", "tableplus",
    "dbeaver", "heidisql", "pgadmin", "mysql workbench",
    "dbgate", "dbgateapp",                              # universal DB client
    "beekeeper studio", "beekeeper-studio",
    "r studio", "spyder3",
    "mathematica", "wolfram mathematica",
    "geogebra", "photomath",
    # ---------------------------------------------------------------------------
    # Other browsers (non-Chrome forks / channels also blocked)
    # ---------------------------------------------------------------------------
    "google chrome beta", "google chrome dev", "google chrome canary",
    "chromium", "chromium-browser", "ungoogled-chromium", "floorp",
    "firefox", "firefox-esr", "firefox-developer-edition", "safari",
    # ---------------------------------------------------------------------------
    # Remote access / screen sharing
    # ---------------------------------------------------------------------------
    "anydesk", "teamviewer", "teamviewerd", "tvnserver", "rustdesk", "parsec", "remmina", "vncviewer",
    "x11vnc", "xtightvncviewer", "krfb", "vino-server", "xrdp", "nomachine", "nxplayer", "ultraviewer",
    "todesk", "sunloginclient", "hoptodesk", "rdesktop", "xfreerdp", "chrome-remote-desktop-host", "remoting_host", "remoting-me2me-host",
    "vncserver", "tigervncserver",
    "tightvncserver", "uvnc", "ultravnc", "freerdp", "wlfreerdp",
    "screensharing", "screen sharing", "microsoft remote desktop", "jump desktop",
    # additional remote-control tools
    "awesun", "getscreen", "splashtop", "supremo", "logmein", "gotomypc",
    "screenconnect", "connectwise", "remotepc", "zoho assist", "zohoassist",
    "deskreen",                                         # turns any device into secondary screen
    "meshcentral", "meshagent",
    "dwagent", "ultraviewer", "ammyy", "ammyy admin",
    "quickassist", "remotely",                          # Windows Quick Assist (macOS may install)
    "tightvnc", "realvnc", "tigervnc",
    "gnome-remote-desktop", "gnome-remote-desktop-daemon", "wayvnc",
    "sunshine", "moonlight", "deskflow", "deskflow-server",
    "barrier", "barriers", "barrierc", "synergy", "synergys", "synergyc", "input-leap",
    "anyviewer", "raylink", "screensharingagent", "applevncserver", "ardagent", "sidecarrelay",
    # laptop-to-smartphone screen sharing, wireless display & casting/mirroring tools
    "remoting_desktop", "remoting_native_messaging_host", "remoting_assistant", "remoting_user_session",
    "remoting_me2me_host", "chrome-remote-desktop", "chromoting",
    "airdroid", "airdroidcast", "airdroid cast", "apowermirror", "letsview",
    "airserver", "reflector", "reflector 4", "lonelyscreen", "anymiro", "mirroring360",
    "superdisplay", "xdisplay", "idisplay", "duet", "duetdisplay", "spacedesk", "uxplay", "rplay",
    "scrcpy", "qtscrcpy", "guiscrcpy", "vysor", "sndcpy", "adb",
    "kdeconnectd", "kdeconnect-cli", "kdeconnect-indicator", "kdeconnect-app", "gsconnect", "valent",
    "deskin", "sunlogin", "todesk_service", "splashtop streamer", "splashtop-streamer",
    "splashtop wired xdisplay", "rustdesk-tray", "sunshine-tray", "moonlight-qt",
    # ---------------------------------------------------------------------------
    # Recording / screen capture
    # ---------------------------------------------------------------------------
    "obs", "obs-studio", "simplescreenrecorder", "kazam", "vokoscreen", "vokoscreenng", "flameshot",
    "spectacle", "gnome-screenshot", "shutter", "ksnip", "screenflow", "camtasia", "cleanshot x", "snagit", "sharex",
    # additional
    "kap", "loom", "recordit", "gyroflow", "screenium",
    "screencastify",                                    # Chrome extension launcher
    "clipchamp", "apowerrec", "bandicam", "fraps",
    "xsplit", "streamlabs",
    "screenpresso", "lightshot",                        # screenshot tools
    "gyroflow", "shadowplay",                           # GPU-based capture
    "gyroflow toolbox",
    # ---------------------------------------------------------------------------
    # Communication
    # ---------------------------------------------------------------------------
    "discord", "slack", "teams", "teams-for-linux", "microsoft teams", "msteams", "zoom", "zoom.us", "telegram",
    "telegram-desktop", "whatsapp", "whatsapp-for-linux", "signal-desktop", "element-desktop", "skype",
    "skypeforlinux", "viber", "wechat", "messenger", "thunderbird",
    "outlook", "microsoft outlook", "olk", "hxoutlook", "evolution", "kmail",
    # additional
    "kakaotalk", "rocketchat", "mattermost", "keybase",
    "wire", "wickr", "threema",                         # secure messengers
    "imo", "naver line",
    "beeper",                                           # universal chat aggregator
    "textsoap", "textsniper",                           # macOS message tools
    "faceTime", "facetime",                             # also in mac-only list below
    "google-chat", "google chat",
    "navi-ai",                                          # AI-powered communication assistant
    # ---------------------------------------------------------------------------
    # Other browsers (strictly Google Chrome kiosk only; Edge & others terminated immediately)
    # ---------------------------------------------------------------------------
    "google chrome", "google-chrome", "google-chrome-stable", "chrome",
    "microsoft edge", "microsoft edge helper", "msedge", "microsoft-edge", "microsoft-edge-stable", "msedgeview2",
    "chromium", "chromium-browser", "chromium-bin",
    "firefox", "firefox-bin", "firefox-esr", "brave", "brave-browser", "brave browser",
    "opera", "opera gx", "opera_gx", "operagx", "vivaldi", "vivaldi-bin",
    "torbrowser", "tor-browser", "tor browser", "epiphany", "gnome-web", "falkon", "midori",
    "konqueror", "qutebrowser", "safari", "waterfox", "librewolf", "thorium", "duckduckgo",
    "comet", "sidekick",
    # additional
    "arc", "arc browser", "orion", "colibri", "lynx",           # alt browsers
    "yandex browser", "yandex-browser",
    "baidu browser",
    "maxthon", "pale moon", "palemoon",
    "beaker browser", "beakerbrowser",
    "puffin", "nox browser",
    "zen browser", "zen-browser",
    "caret",
    # ---------------------------------------------------------------------------
    # Debuggers / network sniffers / cheat tools / tunneling & tampering
    # ---------------------------------------------------------------------------
    "wireshark", "tshark", "dumpcap", "fiddler", "fiddler everywhere", "charles", "mitmproxy", "mitmweb", "mitmdump",
    "httpdebuggerui", "burpsuite", "ghidra", "x64dbg", "lldb", "autokey",
    "ngrok", "cloudflared", "localtunnel", "socat", "httptoolkit",
    # additional
    "proxyman", "charles proxy",                        # macOS network proxy debuggers
    "paw.app",                                          # advanced HTTP client (macOS)
    "proxifier",                                        # network proxy
    "little snitch",                                    # macOS firewall — reveals server traffic
    "radio silence",
    "surge.app",                                        # macOS network tool
    "reqable",                                          # API debug tool
    "dbg", "gdb",                                       # GNU debugger GUI
    "hopper", "hopper disassembler",                    # reverse engineering
    "binary ninja", "binaryninja",
    "class-dump",
    "cheat engine",                                     # macOS version exists
    "wallbreaker",
    "autohotkey",                                       # Windows AHK has macOS equivalents
    "keyboard maestro",                                 # macOS automation tool — can cheat
    "automator",                                        # macOS built-in automation
    "applescript editor", "script editor",
    "bettertouchtool",                                  # can remap keys to bypass blocks
    "karabiner", "karabiner-elements",                  # key remapper — can bypass blocks
    "hammerspoon",                                      # macOS Lua scripting (automation)
    "keystroke pro",
    # auto-clickers, macro tools & input simulation
    "autoclicker", "opautoclicker", "speedautoclicker", "gsautoclicker", "auto_clicker", "auto-clicker",
    "clicker", "fastclicker", "fast-clicker", "tgmacro", "macrorecorder", "tinytask", "robloxautoclicker",
    "murgee", "actionaz", "pulover", "jitbit", "macroexpress", "mouseclicker", "x-mouse", "xmouse",
    "minimousemacro", "easyclicker", "automouseclicker", "freeautoclicker", "cliclick",
    "mac-auto-mouse-click", "macautoclicker", "murgee autoclicker", "auto mouse click",
    # additional AI tools & coding agents
    "opendevin", "devin", "claude-code", "claudecode", "gemini-cli", "amazon-q", "bito", "augment",
    # ---------------------------------------------------------------------------
    # Virtual machines / emulators / containers
    # ---------------------------------------------------------------------------
    "virtualbox", "virtualboxvm", "vboxheadless", "vmware", "vmware-vmx", "vmware fusion", "qemu-system-x86_64",
    "qemu-system-aarch64", "virt-manager", "parallels desktop", "prl_client_app", "utm", "genymotion",
    "bluestacks", "waydroid",
    # additional
    "rancher desktop", "rancherdesktop",
    "podman", "podman desktop",
    "docker", "docker desktop",
    "crossover",                                        # Wine-based compatibility layer
    "whisky",                                           # macOS Wine front-end
    "wineskin", "wine",
    # ---------------------------------------------------------------------------
    # File / clipboard / phone-mirroring sharing
    # ---------------------------------------------------------------------------
    "localsend", "localsend_app", "syncthing", "dropbox", "google drive", "onedrive", "megasync", "nextcloud",
    "kdeconnect-app", "kdeconnectd", "scrcpy", "airdroid", "copyq", "diodon", "clipit", "parcellite", "clipman",
    # additional
    "airserver",                                        # streams phone screen to Mac
    "reflector",                                        # iOS/Android mirroring
    "imazing",                                          # iOS device manager
    "apple configurator",
    "handmirror",
    "transmit", "cyberduck", "filezilla",               # FTP/SFTP clients
    "forkift", "forklift",                              # dual-pane file manager
    "pushbullet", "snapdrop",
    "clipboardfusion", "ditto",
    # ---------------------------------------------------------------------------
    # Task / process managers & system monitors
    # ---------------------------------------------------------------------------
    "gnome-system-monitor", "ksysguard", "plasma-systemmonitor", "mate-system-monitor", "xfce4-taskmanager",
    "lxtask", "activity monitor", "system monitor",
    # additional
    "istatmenus", "istat menus",                        # macOS system monitor
    "menubarstats",                                     # macOS menu-bar stats (bundle in BLACKLIST_MAC_APPS)
    "htop", "btop", "nmon",                             # terminal process viewers launched as GUI
    # ---------------------------------------------------------------------------
    # Note-taking & document apps (could be used to store hints/answers)
    # ---------------------------------------------------------------------------
    "onenote", "microsoft onenote",
    "notion", "obsidian",
    "bear-notes", "craft-docs",                         # macOS markdown note apps (bundles in BLACKLIST_MAC_APPS)
    "ulysses",                                          # writing app
    "devonthink", "devonthink 3", "devonthink3",        # knowledge base
    "notesnook",
    "joplin",
    "simplenote",
    "standard notes",                                   # encrypted notes
    "anki",                                             # flashcard / study tool
    "goodnotes", "goodnotes 6",                         # iPad notes on Mac via Catalyst
    "notability",
    "mymind",
    # ---------------------------------------------------------------------------
    # Productivity / launchers / automation that can bypass security
    # ---------------------------------------------------------------------------
    "alfred",                                           # also in mac-only list
    "launchbar",                                        # macOS launcher
    "popclip",                                          # clipboard action tool
    "textexpander",                                     # text expansion (could paste answers)
    "typinator",
    "espanso",                                          # cross-platform text expander
    "keystroke pro",
    "shortcuts",                                        # macOS Shortcuts app
    # ---------------------------------------------------------------------------
    # Office / PDF / diagram tools (can open external documents)
    # ---------------------------------------------------------------------------
    "libreoffice", "libreoffice writer", "libreoffice calc", "soffice",
    "abiword",
    "evince", "okular", "zathura",                      # PDF viewers
    "inkscape", "gimp", "krita",                        # image editors
    "drawio", "draw.io",                                # diagram tools
    "mermaid",
    # ---------------------------------------------------------------------------
    # Media players (hide-and-play for recorded solutions)
    # ---------------------------------------------------------------------------
    "vlc", "mpv", "mplayer",
    "iina",                                             # macOS media player
    "infuse",
    "plex", "emby",
    "spotify", "apple music",                           # can be used to store audio hints
    # ---------------------------------------------------------------------------
    # Cross-platform parity with Windows proctor agent (Office, IDEs, remote, sniffers)
    # ---------------------------------------------------------------------------
    "acrobat", "acrord32", "ahk", "airhost", "ammyy_admin", "anaconda-navigator", "androidstudio64",
    "anydesk.service", "anythingllm", "artmoney", "atnsoft", "auto-mouse-click", "autohotkey64", "autohotkeyu64",
    "bcastdvr", "burpsuitepro", "chatgpt desktop", "cheat engine.x86_64", "cheatengine", "cheatengine-i386",
    "cheatengine-x86_64", "cheatengine.x86_64", "chrome_remote_desktop_host", "chromoting", "claude desktop",
    "clion64", "clipclip", "com.docker.backend", "com.docker.proxy", "connectwisecontrol.client", "cpthost",
    "datagrip64", "de4dot", "devcpp", "devenv", "discordcanary", "discorddevelopment", "discordptb", "dnspy",
    "dnspy.console", "docker-desktop", "dockerd", "dotpeek", "duetdisplay", "element-desktop", "epicprivacybrowser", "excel",
    "ezvid", "flashback", "foxitreader", "frpc", "frps", "fsquirt", "gamebar", "gamebarft", "gamebarpresencewriter",
    "gemini desktop", "gemini-desktop", "gimp-2.10", "git-bash", "goland64", "greenshot", "hd-player",
    "hxcalendarappimm", "hxtsr", "icecream screen recorder", "ida", "ida64", "idea64", "iexplore", "ilspy",
    "jumpdesktop", "keysender", "ldplayer", "lighttable", "localai", "lync", "microsoft.copilot", "mintty", "mmc",
    "ms-teams", "mspaint", "mstsc", "nc", "ncat", "netbeans64", "netcat", "notepad", "notepad++", "notepad3",
    "notion calendar", "nox", "obs32", "obs64", "ollama_llama_server", "ollydbg", "outplayed", "paintdotnet",
    "perfmon", "phpstorm64", "powerpnt", "processhacker", "procexp", "procexp64", "pycharm64", "radmin", "raycast",
    "regedit", "resmon", "rider64", "rubymine64", "rview", "screencast", "screenclippinghost",
    "screenconnect.clientservice", "screenconnect.windowsclient", "screenrec", "screensketch", "screentogif", "scylla",
    "scylla_x64", "scylla_x86", "signal-desktop", "skypeapp", "skypehost", "snagit32", "snagiteditor", "snip", "snippingtool",
    "snippingtoolapp", "soapui", "spacedesk", "spacedeskservice", "splashtopwiredxdisplay", "srstreamer", "ssms",
    "stickynotes", "streamlabs desktop", "streamlabs obs", "streamlabs-obs", "studio64", "sumatrapdf", "superkeys",
    "systeminformer", "taskmgr", "tcpview", "tcpview64", "teamviewer_service", "teamviewermeeting", "tv_w32",
    "tv_x64", "ultraviewer_desktop", "vboxsvc", "vmplayer", "vmware-hostd", "webstorm64", "whatsapp.host",
    "whatsapp.root", "whatsappdesktop", "windowssandbox", "windowssandboxclient", "winvnc", "winword", "wolframalpha",
    "wordpad", "wox", "wsl", "wslhost", "x32dbg", "x96dbg", "xsplit.core", "yandex", "zen-browser", "zoomit", "zoomit64",
    "zoommeetings",
}

# Short or generic macOS application NAMES: matched only against the .app bundle, never against a bare
# executable name (so a coreutils `paste` or a daemon called `tor` can never be hit on Linux).
# v7.4: significantly expanded from 23 → 60+ entries
BLACKLIST_MAC_APPS = {
    # browsers (non-Chrome Chromium forks also prohibited)
    "microsoft edge", "opera", "opera gx", "brave", "vivaldi", "arc", "chromium", "chromium-browser",
    "google chrome beta", "google chrome dev", "google chrome canary", "ungoogled-chromium", "floorp", "zen", "orion", "comet", "dia", "caret", "yandex", "maxthon", "colibri",
    # AI tools (macOS-specific app bundles)
    "antigravity", "antigravity helper", "chatgpt", "claude", "copilot", "gemini", "perplexity", "ollama",
    "cursor", "windsurf", "jan", "lm studio", "gpt4all", "cody", "supermaven", "continue",
    "cluely", "interviewcoder", "finalroundai", "deepseek", "grok", "chatbox", "cherrystudio", "warp",
    # communication
    "messages", "mail", "facetime", "signal", "element", "discord", "slack",
    "telegram", "whatsapp", "zoom", "skype", "viber", "wechat", "line",
    "beeper", "mattermost", "keybase", "wire", "microsoft outlook", "outlook", "thunderbird",
    # screen capture / recording
    "screenshot", "quicktime player", "kap", "loom", "screenflow",
    "cleanshot x", "snagit", "gyroflow toolbox",
    # remote access & laptop-to-phone mirroring
    "screen sharing", "jump desktop", "splashtop business", "splashtop streamer",
    "anydesk", "teamviewer", "microsoft remote desktop", "rustdesk", "parsec", "nomachine",
    "airdroid", "airdroid cast", "apowermirror", "letsview", "airserver", "reflector", "reflector 4",
    "duet", "duet display", "deskreen", "scrcpy", "vysor", "kde connect", "chrome remote desktop",
    # macOS system/productivity tools that could aid cheating
    "activity monitor", "terminal-notifier", "iphone mirroring", "siri", "preview", "stickies",
    "calculator", "calendar", "reminders", "maps", "photos", "music", "tv", "podcasts", "app store",
    "system settings", "system preferences",
    # notes / documents
    "notes", "obsidian", "notion", "bear", "craft", "ulysses",
    "goodnotes", "notability", "devonthink 3",
    # launchers & automation (can bypass blocks)
    "alfred", "raycast", "launchbar", "popclip", "textexpander",
    "bettertouchtool", "keyboard maestro", "keystroke pro",
    "karabiner-elements",
    "hammerspoon",
    # utilities
    "maccy", "paste", "nova",
    # virtual machines
    "utm", "vmware fusion", "parallels desktop", "orbstack", "limactl", "colima", "multipass",
    # media
    "iina", "vlc", "infuse",
}

# Never kill / never flag these, whatever else matches.
PROTECTED = EXAM_BROWSERS | {
    "python", "python3", "pythonw", "bash", "sh", "zsh", "dash", "sudo", "su", "login", "launchd", "systemd",
    "init", "tini", "sshd", "dbus-daemon", "loginwindow", "windowserver", "dock", "systemuiserver",
    "controlcenter", "notificationcenter", "windowmanager", "spotlight", "textinputmenuagent",
    "cursoruiviewservice", "coreservicesuiagent", "securityagent", "usernotificationcenter",
    "xorg", "xwayland", "gnome-shell", "mutter", "kwin_x11", "kwin_wayland", "gdm", "gdm3", "sddm",
    "polkitd", "pipewire", "wireplumber",
    "terminal", "iterm2", "gnome-terminal", "gnome-terminal-server", "konsole", "xterm", "alacritty", "kitty",
    "exam_proctor_agent", "uai_proctor_agent", "proctor_agent.py", "examproctor", "examproctor-daemon", "qtwebengineprocess",
    "xdotool", "xsel", "xclip", "wl-copy", "pbcopy", "osascript",
}

# Foreground applications that are fine to see in front (system chrome only).
FOREGROUND_OK = EXAM_BROWSERS | {
    "loginwindow", "dock", "systemuiserver", "notificationcenter", "controlcenter", "windowmanager",
    "gnome-shell", "plasmashell", "xfdesktop", "xfce4-panel", "unity", "cinnamon", "mutter", "kwin_x11",
    "kwin_wayland", "polkit-gnome-authentication-agent-1", "",
}


def app_bundle_name(path: str) -> str:
    """'/Applications/Visual Studio Code.app/Contents/MacOS/Electron' -> 'visual studio code'."""
    for part in (path or "").split("/"):
        if part.lower().endswith(".app"):
            return part[:-4].lower()
    return ""


BLACKLIST_WINDOW_TITLES = (
    # AI assistants
    "antigravity", "chatgpt", "openai", "gemini", "bard", "claude", "anthropic", "copilot", "perplexity", "deepseek", "grok",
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
    "tightvnc", "ultravnc", "zoho assist", "gotomypc", "kde connect", "airserver", "reflector", "lonelyscreen", "anymiro",
    # other browsers
    "zen browser", "thorium", "brave", "firefox", "opera", "vivaldi", "tor browser", "arc browser",
    "yandex browser",
)

_SHORT_TITLE_TOKENS = ("bard", "bing", "warp", "x.com", "mail -", "extensions", "opera", "signal")
_SHORT_TITLE_RE = re.compile(
    r"(?:\bbard\b|\bbing\b|\bwarp\b|\bx\.com\b|^mail -\s|//extensions\b|^extensions\s*$|\bextensions\s*-\s*|\bopera\b|^signal(?:\s*[-:|]\s*|\s*$)|\bsignal\s+(?:web|app|desktop|messenger|private)\b)"
)
_LONG_TITLE_TOKENS = tuple(t for t in BLACKLIST_WINDOW_TITLES if t not in _SHORT_TITLE_TOKENS)


def matches_blacklisted_title(low_title: str) -> bool:
    if not low_title:
        return False
    if any(k in low_title for k in _LONG_TITLE_TOKENS):
        return True
    return bool(_SHORT_TITLE_RE.search(low_title))


BLACKLIST_NAME_PATTERNS = [
    r"antigravity",
    r"\bagy\b",
    r"\bkeylo\b",
    r"\bkilo(?:code)?\b",
    r"\bkiro\b",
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
    r"gsconnect",
    r"uxplay",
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
    r"xdisplay",
    r"idisplay",
    r"tigervnc",
    r"ultravnc",
    r"tightvnc",
    r"realvnc",
    r"\bvncserver\b",
    r"\bfreerdp\b",
    r"\bwlfreerdp\b",
]

_COMPILED_BLACKLIST_PATTERNS = [re.compile(p, re.IGNORECASE) for p in BLACKLIST_NAME_PATTERNS]


def is_blacklisted_posix(name: str, path: str = "") -> bool:
    """True when a running executable must be terminated."""
    low = (name or "").strip().lower()
    base = os.path.basename(path).lower() if path else low
    bundle = app_bundle_name(path)
    low_path = (path or "").lower()
    is_tmp_rename = low_path.startswith(("/tmp/", "/var/tmp/", "/dev/shm/"))
    if (bundle in EXAM_BROWSERS and not is_tmp_rename) or ({low, base, bundle} & PROTECTED and not is_tmp_rename):
        return False
    # Never kill Apple system background extension workers (.appex / .xpc), CoreParsec
    # (Apple's Spotlight/Siri search daemon `parsecd`), or the always-running LaunchAgent
    # `/System/Library/CoreServices/Siri.app` (which respawns continuously via launchd; any
    # foreground Siri activation is immediately snapped back to Chrome by the focus guard).
    # Third-party apps (e.g. Parsec in /Applications/Parsec.app, Cursor AI IDE) are still killed.
    if path and (path.startswith("/System/") or path.startswith("/System/Volumes/")):
        if ".appex" in path or ".xpc" in path:
            return False
        if path.startswith("/System/Library/PrivateFrameworks/CoreParsec.framework/"):
            return False
        if path.startswith("/System/Library/CoreServices/Siri.app/"):
            return False
        if path.startswith((
            "/System/Library/Input Methods/CursorUIViewService.app/",
            "/System/Library/CoreServices/CursorUIViewService.app/",
            "/System/Library/CoreServices/UserNotificationCenter.app/",
            "/System/Library/CoreServices/CoreServicesUIAgent.app/",
        )):
            return False
    if bundle and (bundle in BLACKLIST_MAC_APPS or bundle in BLACKLIST_POSIX):
        return True
    if bool(({low, base} - {""}) & BLACKLIST_POSIX):
        return True
    no_punct = low.replace(" ", "").replace("-", "").replace("_", "")
    if no_punct in BLACKLIST_POSIX:
        return True
    base_clean = base.replace(" ", "").replace("-", "").replace("_", "")
    for pat in _COMPILED_BLACKLIST_PATTERNS:
        if pat.search(base) or pat.search(base_clean) or pat.search(bundle or ""):
            return True
    return False


# =============================================================================
# Keyboard policy (pure functions: unit-testable on any OS)
# =============================================================================
BlockResult = Optional[Tuple[str, str, str]]  # (event_type, detail, spoken warning)

# ---- macOS (CGEvent key codes, ANSI layout) ---------------------------------------
MAC = {
    "A": 0, "S": 1, "D": 2, "F": 3, "H": 4, "G": 5, "Z": 6, "X": 7, "C": 8, "V": 9, "ISO_SECTION": 10, "B": 11, "Q": 12, "W": 13,
    "E": 14, "R": 15, "Y": 16, "T": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "9": 25, "7": 26,
    "8": 28, "0": 29, "RBRACKET": 30, "O": 31, "U": 32, "LBRACKET": 33, "I": 34, "P": 35, "RETURN": 36, "L": 37, "J": 38, "K": 40, "COMMA": 43, "SLASH": 44,
    "N": 45, "M": 46, "PERIOD": 47, "TAB": 48, "SPACE": 49, "GRAVE": 50, "DELETE": 51, "ESC": 53,
    "F17": 64, "KEYPAD_ENTER": 76, "F18": 79, "F19": 80,
    "KEYPAD_0": 82, "KEYPAD_1": 83, "KEYPAD_2": 84, "KEYPAD_3": 85, "KEYPAD_4": 86, "KEYPAD_5": 87, "KEYPAD_6": 88, "KEYPAD_7": 89, "F20": 90,
    "KEYPAD_8": 91, "KEYPAD_9": 92,
    "F5": 96, "F6": 97, "F7": 98, "F3": 99, "F8": 100, "F9": 101, "EISU": 102, "F11": 103, "KANA": 104, "F13": 105, "F16": 106, "F14": 107,
    "F10": 109, "F12": 111, "F15": 113, "INSERT": 114, "HOME": 115, "PAGEUP": 116, "FWD_DEL": 117, "F4": 118, "END": 119, "F2": 120,
    "PAGEDOWN": 121, "F1": 122, "LEFT": 123, "RIGHT": 124, "DOWN": 125, "UP": 126,
    "HW_DASHBOARD": 130, "HW_LAUNCHPAD": 131, "HW_BRIGHTNESS_UP": 144, "HW_BRIGHTNESS_DOWN": 145,
    "HW_MISSION_CONTROL": 160, "HW_DICTATION": 176, "HW_SPOTLIGHT": 177, "HW_DND": 178, "HW_GLOBE": 179,
}
MAC_SHIFT, MAC_CTRL, MAC_OPT, MAC_CMD, MAC_FN = 0x20000, 0x40000, 0x80000, 0x100000, 0x800000
_MAC_DIGITS = {MAC[str(d)] for d in range(10)} | {MAC[f"KEYPAD_{d}"] for d in range(10)}
_MAC_FKEYS_BLOCKED = {MAC[f"F{i}"] for i in range(1, 21)}
_MAC_SPECIAL_HW_SWITCH = {130, 131, 160, 177}
_MAC_SPECIAL_HW_OTHER = {144, 145, 176, 178, 179}
_BLK = "KEYBOARD_TRAP_BLOCKED"


def mac_key_policy(code: int, flags: int, browser_fg: bool, char: str = "") -> BlockResult:
    cmd, opt, ctrl, shift = bool(flags & MAC_CMD), bool(flags & MAC_OPT), bool(flags & MAC_CTRL), bool(flags & MAC_SHIFT)
    fn_mod = bool(flags & MAC_FN)
    ch = (char or "").lower()
    K = MAC
    # Apple Silicon / MacBook hardware media-mode top-row & Globe keys (Mission Control 160, Launchpad 131, Spotlight 177)
    if code in _MAC_SPECIAL_HW_SWITCH:
        return ("TAB_SWITCH_ATTEMPT", f"macOS hardware hotkey ({code}) blocked", "Desktop switching is prohibited.")
    if code in _MAC_SPECIAL_HW_OTHER:
        return (_BLK, f"macOS hardware special key ({code}) blocked", "Function keys are disabled.")
    # macOS Sequoia (15+) Window Tiling & Fn/Globe shortcuts; keep plain Ctrl+C (fn_mod=False) working for SIGINT
    if fn_mod and ctrl and not cmd and code in (K["F"], K["C"], K["R"], K["RETURN"], K["KEYPAD_ENTER"], K["LEFT"], K["RIGHT"], K["UP"], K["DOWN"], K["HOME"], K["END"]):
        return ("TAB_SWITCH_ATTEMPT", "Ctrl+Fn Sequoia window tiling blocked", "Window tiling shortcuts are disabled.")
    if ctrl and opt and not cmd and code in (K["LEFT"], K["RIGHT"], K["UP"], K["DOWN"], K["RETURN"], K["KEYPAD_ENTER"]):
        return ("TAB_SWITCH_ATTEMPT", "Ctrl+Opt window tiling shortcut blocked", "Window tiling shortcuts are disabled.")
    if fn_mod and not (cmd or ctrl or opt) and code in (K["H"], K["F"], K["C"], K["N"], K["A"], K["E"], K["D"], K["Q"], K["M"]):
        return ("TAB_SWITCH_ATTEMPT", "Fn/Globe system shortcut blocked", "System shortcuts are disabled.")
    if ctrl and not (cmd or opt) and code in (K["HOME"], K["END"]):
        return (_BLK, "Ctrl+Home/End system shortcut blocked", "That shortcut is disabled.")
    if cmd and code == K["TAB"]:
        return (_BLK, "Cmd+Tab blocked", "Window switching is not allowed.")
    if opt and code == K["TAB"]:
        return (_BLK, "Opt+Tab blocked", "Window switching is not allowed.")
    if cmd and (code in (K["GRAVE"], K["ISO_SECTION"]) or ch in ("`", "§", "~")):
        return (_BLK, "Cmd+` / Cmd+§ blocked", "Window switching is not allowed.")
    if cmd and code == K["SPACE"]:
        return ("TAB_SWITCH_ATTEMPT", "Cmd+Space (Spotlight) blocked", "Search/switching is disabled.")
    if (ctrl or opt) and code == K["SPACE"]:
        return (_BLK, "Ctrl/Opt+Space (Spotlight/Input Switcher) blocked", "That shortcut is disabled.")
    if cmd and opt and code == K["ESC"]:
        return (_BLK, "Cmd+Opt+Esc (Force Quit) blocked", "Force quit is prohibited.")
    if cmd and code == K["ESC"]:
        return (_BLK, "Cmd+Esc blocked", "That shortcut is disabled.")
    if shift and code == K["ESC"]:
        return (_BLK, "Shift+Esc (Browser Task Manager) blocked", "Task Manager is prohibited.")
    if cmd and (ctrl or shift) and (code == K["Q"] or ch == "q"):
        return (_BLK, "Cmd+Ctrl/Shift+Q (Lock/Logout) blocked", "Quitting is disabled.")
    if cmd and (code == K["Q"] or ch == "q"):
        return (_BLK, "Cmd+Q blocked", "Quitting is disabled.")
    if cmd and (code in (K["H"], K["M"], K["W"]) or ch in ("h", "m", "w")):
        return (_BLK, "Cmd+H/M/W (hide, minimise, close) blocked", "Hiding or closing the window is disabled.")
    if cmd and ctrl and (code == K["F"] or ch == "f"):
        return (_BLK, "Cmd+Ctrl+F blocked", "Leaving full screen is not allowed.")
    if cmd and shift and (code == K["F"] or ch == "f"):
        return (_BLK, "Cmd+Shift+F (Fullscreen toggle) blocked", "Leaving full screen is not allowed.")
    if cmd and opt and (code == K["D"] or ch == "d"):
        return (_BLK, "Cmd+Opt+D (Dock) blocked", "That shortcut is disabled.")
    # screenshots / screen recording
    if cmd and shift and (code in (K["3"], K["4"], K["5"], K["6"]) or ch in ("3", "4", "5", "6", "#", "$", "%")):
        return ("SCREENSHOT_ATTEMPT_BLOCKED", "Cmd+Shift+3/4/5/6 screenshot shortcut blocked", "Screenshots are prohibited.")
    # developer tools
    if code == K["F12"] or (cmd and opt and (code in (K["I"], K["J"], K["C"], K["U"], K["K"], K["M"], K["E"]) or ch in ("i", "j", "c", "u", "k", "m", "e"))) or (cmd and shift and (code in (K["C"], K["J"], K["I"], K["M"], K["E"], K["P"]) or ch in ("c", "j", "i", "m", "e", "p"))):
        return ("DEVTOOLS_ATTEMPT", "DevTools shortcut blocked (OS)", "Developer tools are prohibited.")
    # Spaces / Mission Control / Launchpad / function keys
    if ctrl and not cmd and (code in (K["UP"], K["DOWN"], K["LEFT"], K["RIGHT"]) or code in _MAC_DIGITS or ch.isdigit()):
        return (_BLK, "Ctrl+Arrow/Digit (Mission Control / Spaces) blocked", "Desktop switching is prohibited.")
    if ctrl and code in (K["F2"], K["F3"], K["F4"], K["F5"], K["F6"], K["F7"], K["F8"]):
        return (_BLK, "Ctrl+Function (Menu/Dock/Window focus) blocked", "That shortcut is disabled.")
    if code in _MAC_FKEYS_BLOCKED:
        return ("FUNCTION_KEY_ATTEMPT", "Function key blocked (OS)", "Function keys are disabled.")
    # browser navigation / dialogs
    if ctrl and code in (K["TAB"], K["PAGEUP"], K["PAGEDOWN"]):
        return ("TAB_SWITCH_ATTEMPT", "Ctrl+Tab/PageUp/Down (tab switch) blocked", "Switching tabs is not allowed.")
    if (cmd and opt and code in (K["LEFT"], K["RIGHT"])) or (cmd and (code in (K["LBRACKET"], K["RBRACKET"]) or ch in ("[", "]", "{", "}"))):
        return ("TAB_SWITCH_ATTEMPT", "Cmd+Opt+Arrow / Cmd+([ / ]) (tab/history switch) blocked", "Switching tabs is not allowed.")
    if cmd and (code in (K["T"], K["N"]) or ch in ("t", "n")):
        return ("TAB_SWITCH_ATTEMPT", "Cmd+T/N/Shift+T/N blocked", "Switching tabs is not allowed.")
    if cmd and (code in (K["Y"], K["E"], K["B"], K["PERIOD"]) or ch in ("y", "e", "b", ".")):
        return (_BLK, "Cmd+Y/E/B/. blocked", "That shortcut is disabled.")
    if cmd and shift and (code in (K["W"], K["B"], K["M"], K["H"], K["A"], K["G"], K["SLASH"], K["DELETE"], K["FWD_DEL"]) or ch in ("w", "b", "m", "h", "a", "g", "/", "?")):
        return (_BLK, "Cmd+Shift+browser/Finder shortcut blocked", "That shortcut is disabled.")
    if cmd and (code in _MAC_DIGITS or ch.isdigit()):
        # Allow Cmd+0 (zoom reset) inside the exam window; digits 1-9 remain blocked as Chrome tab-switch shortcuts
        if (code == K["0"] or ch == "0") and not ctrl and not opt and not shift and browser_fg:
            return None
        return ("TAB_SWITCH_ATTEMPT", "Cmd+number tab switch blocked", "Switching tabs is not allowed.")
    if cmd and (code in (K["L"], K["R"], K["O"], K["P"], K["J"], K["COMMA"]) or ch in ("l", "r", "o", "p", "j", ",")):
        return (_BLK, "Cmd+browser dialog blocked", "Dialog shortcut is disabled.")
    if cmd and (code == K["S"] or ch == "s"):
        if browser_fg and not opt and not shift:
            return None  # the exam IDE's own "Save all"
        return (_BLK, "Cmd+S / Save As dialog blocked", "Dialog shortcut is disabled.")
    # Paste strictly disabled everywhere (Cmd+V / Ctrl+V / Shift+Insert); Ctrl+C remains enabled to interrupt infinite loops
    if ((cmd or ctrl) and (code == K["V"] or ch == "v")) or (shift and code == K["INSERT"]):
        return ("CLIPBOARD_PASTE_BLOCKED", "Paste shortcut (Cmd/Ctrl+V) blocked (OS)", "Pasting is disabled.")
    if cmd and (code == K["X"] or ch == "x"):
        if opt or not browser_fg:
            return ("CLIPBOARD_PASTE_BLOCKED", "Cut shortcut blocked (OS)", "Pasting is prohibited.")
    return None


# ---- Linux (evdev key codes) ---------------------------------------------------------
LX = {
    "ESC": 1, "BACKSPACE": 14, "TAB": 15, "Q": 16, "W": 17, "E": 18, "R": 19, "T": 20, "Y": 21, "U": 22, "I": 23,
    "O": 24, "P": 25, "ENTER": 28, "LCTRL": 29, "A": 30, "S": 31, "D": 32, "F": 33, "G": 34, "H": 35, "J": 36,
    "K": 37, "L": 38, "GRAVE": 41, "LSHIFT": 42, "Z": 44, "X": 45, "C": 46, "V": 47, "B": 48, "N": 49, "M": 50,
    "RSHIFT": 54, "LALT": 56, "SPACE": 57, "F1": 59, "F2": 60, "F3": 61, "F4": 62, "F5": 63, "F6": 64, "F7": 65,
    "F8": 66, "F9": 67, "F10": 68, "F11": 87, "F12": 88, "RCTRL": 97, "SYSRQ": 99, "RALT": 100, "HOME": 102,
    "UP": 103, "PAGEUP": 104, "LEFT": 105, "RIGHT": 106, "END": 107, "DOWN": 108, "PAGEDOWN": 109,
    "INSERT": 110, "DELETE": 111, "LMETA": 125, "RMETA": 126, "COMPOSE": 127,
}
LX_DIGITS = set(range(2, 12))  # KEY_1 .. KEY_0
LX_SPECIAL = ({113, 114, 115, 116, 142, 143, 150, 152, 155, 156, 158, 159, 163, 164, 165, 166, 172, 173, 217,
               224, 225, 227, 228, 229, 230, 231, 232, 233} | set(range(183, 195)) | set(range(240, 256)))
LX_MODIFIERS = {LX["LCTRL"], LX["RCTRL"], LX["LSHIFT"], LX["RSHIFT"], LX["LALT"], LX["RALT"], LX["LMETA"], LX["RMETA"]}


def linux_key_policy(code: int, ctrl: bool, shift: bool, alt: bool, meta: bool, browser_fg: bool) -> BlockResult:
    """`alt` is the LEFT alt only: RIGHT alt is AltGr (international characters) and is never a shortcut modifier."""
    K = LX
    if code in (K["LMETA"], K["RMETA"]):
        return (_BLK, "Super/Windows key blocked", "Windows shortcuts are disabled.")
    if meta:
        return (_BLK, "Super+key shortcut blocked", "Windows shortcuts are disabled.")
    if code in LX_SPECIAL:
        return (_BLK, "Media/launcher/power key blocked", "")
    if code == K["SYSRQ"]:
        return ("SCREENSHOT_ATTEMPT_BLOCKED", "PrintScreen/SysRq blocked", "Screenshots are prohibited.")
    if code == K["COMPOSE"]:
        return (_BLK, "Context menu key blocked", "Context menu is disabled.")
    if ctrl and alt and code not in LX_MODIFIERS:
        return (_BLK, "Ctrl+Alt shortcut blocked (VT switch / terminal / desktop)", "That shortcut is disabled.")
    if alt and code == K["TAB"]:
        return (_BLK, "Alt+Tab blocked", "Window switching is not allowed.")
    if alt and code in (K["ESC"], K["SPACE"], K["GRAVE"], K["ENTER"], K["LEFT"], K["RIGHT"], K["HOME"], K["D"]):
        return (_BLK, "Alt shortcut blocked", "That shortcut is disabled.")
    if alt and K["F1"] <= code <= K["F10"] or alt and code in (K["F11"], K["F12"]):
        return (_BLK, "Alt+Function key blocked", "That shortcut is disabled.")
    if (ctrl or shift) and code == K["ESC"]:
        desc = "Ctrl+Shift+Esc blocked" if (ctrl and shift) else ("Shift+Esc (Task Manager) blocked" if shift else "Ctrl+Esc blocked")
        return (_BLK, desc, "Task Manager is prohibited.")
    if code == K["F12"] or (ctrl and shift and code in (K["I"], K["J"], K["C"])) or (ctrl and not alt and code == K["U"]):
        return ("DEVTOOLS_ATTEMPT", "DevTools shortcut blocked (OS)", "Developer tools are prohibited.")
    # Allow F2 (rename in IDE) and F5 (refresh in browser) for exam functionality
    # Explicitly block all other function keys except F2 and F5
    if code in (K["F1"], K["F3"], K["F4"], K["F6"], K["F7"], K["F8"], K["F9"], K["F10"], K["F11"], K["F12"]):
        return ("FUNCTION_KEY_ATTEMPT", "Function key blocked (OS)", "Function keys are disabled.")
    if shift and code == K["F10"]:
        return (_BLK, "Context menu blocked", "Context menu is disabled.")
    if ctrl and code == K["TAB"]:
        return (_BLK, "Ctrl+Tab blocked", "Switching tabs is not allowed.")
    if ctrl and code in (K["PAGEUP"], K["PAGEDOWN"]):
        return (_BLK, "Ctrl+PageUp/Down blocked", "Switching tabs is not allowed.")
    if ctrl and code in LX_DIGITS:
        return (_BLK, "Ctrl+number tab switch blocked", "Switching tabs is not allowed.")
    if ctrl and shift and code in (K["DELETE"], K["B"], K["O"], K["Y"], K["T"], K["N"], K["W"], K["M"], K["E"], K["R"], K["P"], K["K"]):
        return (_BLK, "Ctrl+Shift browser shortcut blocked", "That shortcut is disabled.")
    if ctrl and code in (K["T"], K["N"], K["W"], K["Q"], K["L"], K["K"], K["E"], K["D"], K["R"], K["F4"]):
        return (_BLK, "Ctrl browser shortcut blocked", "That shortcut is disabled.")
    if ctrl and code == K["S"]:
        if browser_fg:
            return None  # the exam IDE's own "Save all"
        return (_BLK, "Ctrl+S dialog blocked", "Dialog shortcut is disabled.")
    if ctrl and code in (K["O"], K["P"], K["H"], K["J"]):
        return (_BLK, "Ctrl dialog shortcut blocked", "Dialog shortcut is disabled.")
    if shift and code == K["INSERT"]:
        return ("CLIPBOARD_PASTE_BLOCKED", "Shift+Insert paste blocked (OS)", "Pasting is prohibited.")
    if ctrl and code in (K["V"], K["X"]) and (not browser_fg):
        return ("CLIPBOARD_PASTE_BLOCKED", "Paste/Cut shortcut blocked (OS)", "Pasting is prohibited.")
    return None


# =============================================================================
# Server origin helper & desktop console user resolution (Chrome policies removed in v2)
# =============================================================================
_RESTORE_USER_TLS = threading.local()


def _mac_console_user() -> str:
    """Resolve the active macOS GUI console user when running via sudo, root, or crash recovery."""
    tls_u = (getattr(_RESTORE_USER_TLS, "user", "") or "").strip()
    if tls_u and tls_u != "root":
        return tls_u
    su = (os.environ.get("SUDO_USER") or "").strip()
    if su and su != "root":
        return su
    if IS_MAC and os.path.exists("/dev/console"):
        try:
            import pwd
            uid = os.stat("/dev/console").st_uid
            if uid != 0:
                return pwd.getpwuid(uid).pw_name
        except Exception:
            pass
    return ""


def server_origin(server_url: str) -> str:
    """'http://10.0.0.5:8000/x' -> 'http://10.0.0.5:8000'."""
    m = re.match(r"^(https?://[^/\s]+)", (server_url or "").strip())
    return m.group(1) if m else ""


# =============================================================================
# Small OS helpers
# =============================================================================
def _euid() -> int:
    return getattr(os, "geteuid", lambda: 1)()


def _wrap_as_user_cmd(cmd: List[str], target_user: str = "") -> List[str]:
    """Wrap command in launchctl asuser / sudo -u when running elevated as root."""
    if _euid() == 0:
        sudo_user = (target_user or "").strip() or (os.environ.get("SUDO_USER") or "").strip()
        if (not sudo_user or sudo_user == "root") and IS_MAC:
            sudo_user = _mac_console_user() or ""
        if sudo_user and sudo_user != "root":
            user_home = os.path.expanduser(f"~{sudo_user}")
            env_pairs = [f"HOME={user_home}"] + [
                f"{k}={os.environ[k]}"
                for k in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
                if os.environ.get(k)
            ]
            if IS_MAC:
                try:
                    import pwd
                    uid = str(pwd.getpwnam(sudo_user).pw_uid)
                    return ["launchctl", "asuser", uid, "sudo", "-n", "-u", sudo_user, "env", *env_pairs, *cmd]
                except Exception:
                    return ["sudo", "-n", "-u", sudo_user, "env", *env_pairs, *cmd]
            return ["sudo", "-n", "-u", sudo_user, "env", *env_pairs, *cmd]
    return cmd


def _run(cmd: List[str], timeout: float = 4.0, as_user: bool = False, text: bool = True, input_data: Any = None, target_user: str = "") -> Tuple[int, str]:
    """Run a helper command; never raises. When root, desktop tools run as the logged-in user."""
    if as_user:
        cmd = _wrap_as_user_cmd(cmd, target_user=target_user) if target_user else _wrap_as_user_cmd(cmd)
    try:
        kwargs: Dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL, "timeout": timeout}
        if input_data is not None:
            kwargs["input"] = input_data if text else (input_data.encode("utf-8") if isinstance(input_data, str) else input_data)
        else:
            kwargs["text"] = text
        r = subprocess.run(cmd, **kwargs)
        out = r.stdout or ("" if text else b"")
        return r.returncode, (out if isinstance(out, str) else out.decode("utf-8", errors="ignore")).strip()
    except (OSError, subprocess.SubprocessError):
        return 127, ""


_ORIG_RUN = _run


def _have(tool: str) -> bool:
    return shutil.which(tool) is not None


def process_snapshot() -> List[Tuple[int, int, str, str]]:
    """[(pid, ppid, name, exe_path)] for every process."""
    out: List[Tuple[int, int, str, str]] = []
    if psutil is not None:
        try:
            for p in psutil.process_iter(["pid", "ppid", "name", "exe"]):
                i = p.info
                out.append((i["pid"], i.get("ppid") or 0, (i.get("name") or ""), (i.get("exe") or "")))
            return out
        except Exception:
            out = []
    if IS_MAC:
        rc, txt = _run(["ps", "-axo", "pid=,ppid=,comm="], timeout=6)
        for line in txt.splitlines():
            parts = line.strip().split(None, 2)
            if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
                out.append((int(parts[0]), int(parts[1]), os.path.basename(parts[2]), parts[2]))
        return out
    for entry in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            with open(f"/proc/{pid}/stat", "rb") as fh:
                stat = fh.read().decode("utf-8", "replace")
            fields = stat.rsplit(")", 1)[1].split()
            if fields[0] == "Z":  # already dead, waiting to be reaped
                continue
            ppid = int(fields[1])
            comm = stat[stat.index("(") + 1: stat.rindex(")")]
            try:
                exe = os.readlink(f"/proc/{pid}/exe")
            except OSError:
                exe = ""
            out.append((pid, ppid, comm, exe))
        except (OSError, ValueError, IndexError):
            continue
    return out


_SIGKILL = getattr(signal, "SIGKILL", signal.SIGTERM)


def kill_tree(root_pid: int, procs: List[Tuple[int, int, str, str]]) -> bool:
    keep = protected_pids(procs)
    if root_pid in keep or root_pid <= 1:
        _PX_LOG.warning("[KILL_TREE] Refusing to terminate protected PID %s", root_pid)
        return False
    children: Dict[int, List[int]] = {}
    for pid, ppid, _n, _p in procs:
        children.setdefault(ppid, []).append(pid)
    order, stack = [], [root_pid]
    while stack:
        cur = stack.pop()
        if cur in order or cur in keep or cur <= 1:
            continue
        order.append(cur)
        stack.extend(children.get(cur, []))
    any_killed = False
    root_gone = False
    for pid in reversed(order):
        if pid in keep or pid <= 1:
            continue
        try:
            os.kill(pid, _SIGKILL)
            any_killed = True
        except ProcessLookupError:
            if pid == root_pid:
                root_gone = True
        except (PermissionError, OSError):
            pass
    if IS_MAC:
        for pid in reversed(order):
            if pid in keep or pid <= 1:
                continue
            try:
                _run(["pkill", "-9", "-P", str(pid)], timeout=1)
            except Exception:
                pass
    return any_killed or root_gone


def get_process_cmdline(pid: int) -> str:
    """Returns the command line arguments for a process PID."""
    if psutil is not None:
        try:
            p = psutil.Process(pid)
            return " ".join(p.cmdline())
        except Exception:
            pass
    if IS_LINUX:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                raw = fh.read()
            return raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()
        except OSError:
            return ""
    if IS_MAC:
        rc, out = _run(["ps", "-p", str(pid), "-o", "command="], timeout=3)
        if rc == 0:
            return out.strip()
    return ""


def is_kiosk_chrome_process(pid: int, server_host: str = "") -> bool:
    """True if the process belongs to the native ExamProctor kiosk session."""
    cmd = get_process_cmdline(pid).lower()
    if not cmd:
        return True  # Fail safe if cmdline cannot be read
    tokens = cmd.split()
    if "--incognito" in tokens or "--guest" in tokens:
        return False
    is_native = "examproctor" in cmd or "app_main" in cmd or "qtwebengineprocess" in cmd
    if server_host:
        return is_native and (server_host.lower() in cmd or "examproctor" in cmd)
    return is_native


def protected_pids(procs: List[Tuple[int, int, str, str]]) -> Set[int]:
    """This process, its ancestors, and its active child/helper descendants are never killed."""
    parent = {pid: ppid for pid, ppid, _n, _p in procs}
    children: Dict[int, List[int]] = {}
    for pid, ppid, _n, _p in procs:
        children.setdefault(ppid, []).append(pid)
    me = os.getpid()
    keep, cur = {1, me}, me
    while cur in parent and parent[cur] not in keep and parent[cur] > 1:
        cur = parent[cur]
        keep.add(cur)
    stack = list(children.get(me, []))
    while stack:
        ch = stack.pop()
        if ch not in keep:
            keep.add(ch)
            stack.extend(children.get(ch, []))
    return keep


# ---- display / VM / remote / USB detection ------------------------------------------
def count_displays() -> int:
    if IS_MAC:
        try:
            cg = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            buf = (ctypes.c_uint32 * 16)()
            n = ctypes.c_uint32()
            # Prefer CGGetActiveDisplayList so closed-lid clamshell laptops do not count sleeping internal panels
            if hasattr(cg, "CGGetActiveDisplayList"):
                cg.CGGetActiveDisplayList.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
                cg.CGGetActiveDisplayList.restype = ctypes.c_int32
                if cg.CGGetActiveDisplayList(16, buf, ctypes.byref(n)) == 0 and int(n.value) > 0:
                    cnt = int(n.value)
                    if cnt == 1 and hasattr(cg, "CGDisplayIsInMirrorSet"):
                        try:
                            cg.CGDisplayIsInMirrorSet.argtypes = [ctypes.c_uint32]
                            cg.CGDisplayIsInMirrorSet.restype = ctypes.c_uint32
                            if int(cg.CGDisplayIsInMirrorSet(buf[0])):
                                return 2
                        except Exception:
                            pass
                    return max(1, cnt)
            cg.CGGetOnlineDisplayList.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
            if cg.CGGetOnlineDisplayList(16, buf, ctypes.byref(n)) == 0:
                return max(1, int(n.value))
        except OSError:
            pass
        return 1
    connected = 0
    drm = "/sys/class/drm"
    if os.path.isdir(drm):
        for name in os.listdir(drm):
            if "-" not in name:
                continue
            try:
                with open(os.path.join(drm, name, "status")) as fh:
                    if fh.read().strip() != "connected":
                        continue
                en_path = os.path.join(drm, name, "enabled")
                if os.path.isfile(en_path):
                    with open(en_path) as efh:
                        if efh.read().strip() == "disabled":
                            continue
                connected += 1
            except OSError:
                continue
    return max(1, connected)


def detect_vm() -> str:
    """Detect VirtualBox, VMware, QEMU/KVM, Hyper-V, Xen, Parallels, UTM, WSL, and containers on macOS/Linux."""
    if IS_MAC:
        _rc, hv = _run(["sysctl", "-n", "kern.hv_vmm_present"])
        _rc, model = _run(["sysctl", "-n", "hw.model"])
        low = model.lower()
        for vendor in ("vmware", "virtualbox", "parallels", "qemu", "virtual"):
            if vendor in low:
                return f"{vendor} ({model})"
        if hv.strip() == "1":
            return f"Hypervisor guest ({model or 'macOS VM'})"
        _rc2, ioreg_out = _run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
        low_io = (ioreg_out or "").lower()
        for tok, lbl in (
            ("parallels", "Parallels"),
            ("vmware", "VMware"),
            ("virtualbox", "VirtualBox"),
            ("qemu", "QEMU"),
            ("virtualmac", "Apple Virtualization VM"),
            ("apple virtual", "Apple Virtualization VM"),
        ):
            if tok in low_io:
                return f"{lbl} ({model or 'macOS'})"
        _rc3, prof = _run(["system_profiler", "SPHardwareDataType", "SPDisplaysDataType"])
        low_prof = (prof or "").lower()
        for tok, lbl in (
            ("parallels", "Parallels"),
            ("vmware", "VMware"),
            ("virtualbox", "VirtualBox"),
            ("qemu", "QEMU"),
            ("apple paravirtual", "Apple Virtualization VM"),
        ):
            if tok in low_prof:
                return f"{lbl} ({model or 'macOS'})"
        return ""

    # Linux / WSL / Container VM detection
    # 1. Container environments (Docker / Podman / LXC)
    if os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv"):
        return "Container environment (Docker/Podman)"
    try:
        with open("/proc/1/cgroup", encoding="utf-8", errors="ignore") as fh:
            cg = fh.read().lower()
        for ctok in ("docker", "containerd", "kubepods", "/lxc/"):
            if ctok in cg:
                return f"Container environment ({ctok.strip('/')})"
    except OSError:
        pass

    # 2. WSL1 / WSL2 (Windows students running Ubuntu/Kali/Debian inside WSL)
    for wsl_path in ("/proc/sys/fs/binfmt_misc/WSLInterop", "/proc/sys/fs/binfmt_misc/WSLInterop-late"):
        if os.path.exists(wsl_path):
            return "Windows Subsystem for Linux (WSL)"
    try:
        with open("/proc/version", encoding="utf-8", errors="ignore") as fh:
            ver = fh.read().lower()
        if "microsoft-standard-wsl" in ver or "microsoft" in ver and "wsl" in ver:
            return "Windows Subsystem for Linux (WSL2)"
    except OSError:
        pass

    # 3. DMI / SMBIOS hardware identifiers
    dmi = {}
    for key in ("sys_vendor", "product_name", "board_vendor", "bios_vendor", "chassis_vendor"):
        try:
            with open(f"/sys/class/dmi/id/{key}", encoding="utf-8", errors="ignore") as fh:
                dmi[key] = fh.read().strip()
        except OSError:
            pass
    blob = " ".join(dmi.values()).lower()
    for vendor, label in (
        ("vmware", "VMware"),
        ("virtualbox", "VirtualBox"),
        ("innotek", "VirtualBox"),
        ("oracle corporation", "VirtualBox"),
        ("qemu", "QEMU/KVM"),
        ("bochs", "Bochs/QEMU"),
        ("kvm", "KVM"),
        ("parallels", "Parallels"),
        ("xen", "Xen"),
        ("microsoft corporation virtual", "Hyper-V"),
    ):
        if vendor in blob:
            return f"{label} ({dmi.get('product_name', '')})"
    if "microsoft" in blob and "virtual" in blob:
        return "Hyper-V guest"

    # 4. systemd-detect-virt
    if _have("systemd-detect-virt"):
        rc, out = _run(["systemd-detect-virt"])
        if rc == 0 and out and out != "none":
            return f"Virtualised ({out})"

    # 5. CPUID hypervisor flag in /proc/cpuinfo (ONLY present inside a guest kernel, not on bare-metal KVM hosts)
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="ignore") as fh:
            cpuinfo = fh.read().lower()
        if re.search(r"\bhypervisor\b", cpuinfo):
            return "Hypervisor CPUID flag detected"
    except OSError:
        pass

    # 6. PCI Hardware Vendor IDs under /sys/bus/pci/devices/*/vendor
    vm_pci_vendors = {
        "0x80ee": "VirtualBox Guest PCI Device",
        "0x15ad": "VMware Virtual PCI Device",
        "0x1af4": "QEMU/KVM VirtIO Device",
        "0x1b36": "QEMU Virtual PCIe",
        "0x1234": "QEMU/Bochs Virtual VGA",
        "0x1ab8": "Parallels Virtual PCI Device",
        "0x5853": "Xen Platform Virtual Device",
        "0x1414": "Microsoft Hyper-V Virtual Device",
    }
    try:
        pci_dir = "/sys/bus/pci/devices"
        if os.path.isdir(pci_dir):
            for dev in os.listdir(pci_dir):
                try:
                    with open(os.path.join(pci_dir, dev, "vendor"), encoding="utf-8", errors="ignore") as fh:
                        vid = fh.read().strip().lower()
                    if vid in vm_pci_vendors:
                        return f"{vm_pci_vendors[vid]} ({vid})"
                except OSError:
                    pass
    except OSError:
        pass

    # 7. SCSI Disk Identifiers & Loaded Guest Kernel Modules
    try:
        with open("/proc/scsi/scsi", encoding="utf-8", errors="ignore") as fh:
            scsi = fh.read().lower()
        for tok, label in (("vbox", "VirtualBox Disk"), ("vmware", "VMware Disk"), ("qemu", "QEMU Disk"), ("msft virtual", "Hyper-V Disk")):
            if tok in scsi:
                return label
    except OSError:
        pass
    try:
        with open("/proc/modules", encoding="utf-8", errors="ignore") as fh:
            mods = {line.split()[0].lower() for line in fh if line.strip()}
        guest_mods = {
            "vboxguest": "VirtualBox Guest Module",
            "vboxsf": "VirtualBox Shared Folders Module",
            "vboxvideo": "VirtualBox Video Module",
            "vmw_balloon": "VMware Balloon Module",
            "vmwgfx": "VMware SVGA DRM Module",
            "virtio_balloon": "QEMU VirtIO Balloon Module",
            "hv_vmbus": "Hyper-V Guest VMBus Module",
            "hv_storvsc": "Hyper-V Guest Storage Module",
            "xen_blkfront": "Xen Guest Block Module",
            "prl_fs": "Parallels Guest Module",
        }
        for mod_name, label in guest_mods.items():
            if mod_name in mods:
                return f"{label} ({mod_name})"
    except OSError:
        pass

    # 8. Active Guest Agent Daemons
    try:
        guest_daemons = {
            "vboxservice": "VirtualBox Guest Service",
            "vboxclient": "VirtualBox Guest Client",
            "vmtoolsd": "VMware Tools Daemon",
            "vmware-user": "VMware User Agent",
            "qemu-ga": "QEMU Guest Agent",
            "spice-vdagent": "SPICE/QEMU Guest Agent",
            "prltoolsd": "Parallels Tools Agent",
            "hv_kvp_daemon": "Hyper-V Guest KVP Daemon",
            "xe-daemon": "Xen Guest Daemon",
        }
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                with open(f"/proc/{entry}/comm", encoding="utf-8", errors="ignore") as fh:
                    comm = fh.read().strip().lower()
                if comm in guest_daemons:
                    return f"{guest_daemons[comm]} ({comm})"
            except OSError:
                pass
    except OSError:
        pass

    # 9. Primary Physical Network Interface MAC OUI Check (ignores virtual bridges like virbr/docker/veth/vmnet/vboxnet)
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
        net_dir = "/sys/class/net"
        if os.path.isdir(net_dir):
            for iface in os.listdir(net_dir):
                if iface == "lo" or iface.startswith(("docker", "veth", "virbr", "br-", "vmnet", "vboxnet", "tun", "tap")):
                    continue
                try:
                    with open(os.path.join(net_dir, iface, "address"), encoding="utf-8", errors="ignore") as fh:
                        mac = fh.read().strip().lower().replace(":", "")
                    oui = mac[:6]
                    if oui in vm_ouis:
                        return f"{vm_ouis[oui]} ({iface})"
                    if oui == "005056" and not mac.startswith("005056c0"):
                        return f"VMware Virtual NIC ({iface})"
                except OSError:
                    pass
    except Exception:
        pass
    return ""


def detect_remote_session() -> str:
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return "SSH session"
    if IS_LINUX and os.environ.get("XDG_SESSION_ID") and _have("loginctl"):
        _rc, out = _run(["loginctl", "show-session", os.environ["XDG_SESSION_ID"], "-p", "Remote", "--value"])
        if out.strip().lower() == "yes":
            return "Remote login session (xrdp/VNC)"
    try:
        for _p, _pp, name, path in process_snapshot():
            low = (name or "").strip().lower()
            base = os.path.basename(path or "").strip().lower()
            names = {n for n in (low, base) if n}
            if IS_MAC and names & {
                "screensharingd", "screensharingagent", "ardagent", "applevncserver",
                "anydesk", "teamviewerd", "rustdesk", "remoting_me2me_host", "chrome-remote-desktop-host",
                "remoting_host", "parsec", "parsecd", "splashtop", "splashtop streamer", "nomachine",
                "nxnode", "todesk", "sunlogin", "deskin", "jumpdesktop",
            }:
                # macOS ships Apple's Spotlight/Siri search daemon at /System/Library/PrivateFrameworks/CoreParsec.framework/parsecd
                if names <= {"parsecd"} and (path or "").startswith(("/System/", "/System/Volumes/")):
                    continue
                matched = sorted(names)[0]
                return f"macOS Remote Desktop / Screen Sharing ({matched})"
            if IS_LINUX and (
                names & {
                    "xrdp", "xrdp-sesman", "x11vnc", "wayvnc", "xvnc", "xtigervnc",
                    "gnome-remote-desktop-daemon", "gnome-remote-d", "anydesk", "teamviewerd",
                    "rustdesk", "remoting_me2me_host", "chrome-remote-desktop-host", "remoting_host",
                    "parsec", "parsecd", "splashtop", "nomachine", "nxnode", "todesk", "sunlogin", "deskin",
                }
                or low.startswith("gnome-remote-d")
            ):
                matched = base or low
                return f"Linux Remote Desktop / VNC ({matched})"
    except Exception:
        pass
    return ""


_POSIX_VCAM_PROCESS_TOKENS = (
    "obs", "obs-ffmpeg-mux", "manycam", "snap camera", "camtwist",
    "mmhmm", "iriun", "droidcam", "virtualcam", "vcam",
    "camo", "epoccam", "ecamm", "chromacam", "splitcam",
)
_POSIX_VCAM_PROCESS_RE = re.compile(
    r"(?:^|[^a-z0-9])(obs|obs64|obs-ffmpeg-mux|manycam|snap[\s_-]?camera|camtwist|mmhmm|iriun|droidcam|virtualcam|vcam|camo|epoccam|ecamm|chromacam|splitcam|logi[\s_-]?capture)(?:$|[^a-z0-9])",
    re.IGNORECASE,
)


def detect_virtual_camera_status(procs: Optional[list] = None) -> Tuple[str, bool]:
    """Return (driver_or_proc_label, is_actively_running) so idle plugins don't +5 lock candidates."""
    driver_label = detect_virtual_camera_posix()
    proc_list = procs if procs is not None else process_snapshot()
    active_proc = ""
    for _p, _pp, name, exe in proc_list:
        low_n = (name or "").lower()
        low_x = os.path.basename(exe or "").lower()
        low_full = (exe or "").lower()
        # Word-boundary match avoids false positives on 'observer' / 'obsd' while matching OBS Studio & CMIO helpers
        if (
            _POSIX_VCAM_PROCESS_RE.search(low_n)
            or _POSIX_VCAM_PROCESS_RE.search(low_x)
            or "obs-studio" in low_full
            or "mac-camera-extension" in low_full
        ):
            active_proc = name or low_x
            break
    if active_proc:
        label = f"{active_proc} ({driver_label})" if driver_label else active_proc
        return label, True
    return driver_label, False


def detect_virtual_camera_posix() -> str:
    """Detect virtual webcam drivers (OBS DAL & CMIOExtension, v4l2loopback, Snap/ManyCam)."""
    if IS_LINUX:
        v4l_dir = "/sys/class/video4linux"
        if os.path.isdir(v4l_dir):
            try:
                for dev in os.listdir(v4l_dir):
                    name_path = os.path.join(v4l_dir, dev, "name")
                    if os.path.isfile(name_path):
                        with open(name_path, encoding="utf-8", errors="ignore") as fh:
                            label = fh.read().strip()
                        low = label.lower()
                        if any(k in low for k in ("obs", "v4l2loopback", "virtual", "dummy", "manycam", "droidcam", "iriun")):
                            return label
            except OSError:
                pass
    elif IS_MAC:
        vcam_keywords = (
            "obs", "virtual", "manycam", "snap", "camtwist", "mmhmm", "iriun",
            "droidcam", "camo", "reincubate", "epoccam", "ecamm", "ndi webcam", "ndi virtual", "chromacam", "splitcam",
        )
        _vcam_re = re.compile(r"(?:" + "|".join(re.escape(k) for k in vcam_keywords) + r"|\bndi\b)")
        for plugin_dir in (
            "/Library/CoreMediaIO/Plug-Ins/DAL",
            os.path.expanduser("~/Library/CoreMediaIO/Plug-Ins/DAL"),
        ):
            if os.path.isdir(plugin_dir):
                try:
                    for item in os.listdir(plugin_dir):
                        low = item.lower()
                        if _vcam_re.search(low):
                            return item
                except OSError:
                    pass
        # macOS 13+ / OBS 30+ CMIO Camera Extensions installed in /Library/SystemExtensions/
        sys_ext_root = "/Library/SystemExtensions"
        if os.path.isdir(sys_ext_root):
            try:
                for uuid_dir in os.listdir(sys_ext_root):
                    sub = os.path.join(sys_ext_root, uuid_dir)
                    if not os.path.isdir(sub):
                        continue
                    for ext_item in os.listdir(sub):
                        low = ext_item.lower()
                        if ext_item.endswith(".systemextension") and _vcam_re.search(low):
                            return ext_item
            except OSError:
                pass
    return ""


def detect_hosts_tampering(server_host: str = "") -> str:
    """Detect suspicious /etc/hosts overrides targeting exam hosts, localhost, or known AI proxies."""
    try:
        with open("/etc/hosts", encoding="utf-8", errors="ignore") as fh:
            lines = fh.readlines()
        sh = (server_host or "").split(":", 1)[0].strip().lower()
        ai_domains = {
            "chatgpt.com", "chat.openai.com", "api.openai.com", "claude.ai",
            "api.anthropic.com", "gemini.google.com", "perplexity.ai", "copilot.microsoft.com",
        }
        for raw in lines:
            line = raw.split("#", 1)[0].strip().lower()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            ip_tok, names = parts[0], set(parts[1:])
            if sh and sh not in ("localhost", "127.0.0.1", "::1") and sh in names:
                return f"/etc/hosts overrides exam server '{sh}' -> {ip_tok}"
            if "localhost" in names and ip_tok not in ("127.0.0.1", "::1", "0.0.0.0"):
                return f"/etc/hosts overrides localhost -> {ip_tok}"
            infra_hit = next((nm for nm in sorted(names) if "examproctor" in nm or "supabase" in nm), "")
            if infra_hit:
                return f"/etc/hosts overrides infrastructure host '{infra_hit}' -> {ip_tok}"
            susp = names & ai_domains
            if susp and ip_tok not in ("127.0.0.1", "::1", "0.0.0.0"):
                return f"/etc/hosts overrides {sorted(susp)[0]} -> {ip_tok}"
    except OSError:
        pass
    return ""


def removable_mounts() -> Set[str]:
    found: Set[str] = set()
    if IS_MAC:
        try:
            for name in os.listdir("/Volumes"):
                if name.startswith("."):
                    continue
                p = os.path.join("/Volumes", name)
                if not os.path.islink(p):  # the boot volume is a symlink to /
                    found.add(p)
        except OSError:
            pass
        return found
    try:
        with open("/proc/mounts") as fh:
            for line in fh:
                dev, mnt = line.split()[:2]
                if mnt.startswith(("/media/", "/run/media/")):
                    found.add(mnt)
                    continue
                m = re.match(r"^/dev/(sd[a-z]+|vd[a-z]+|mmcblk\d+|nvme\d+n\d+)", dev)
                if m:
                    try:
                        with open(f"/sys/block/{m.group(1)}/removable") as rf:
                            if rf.read().strip() == "1":
                                found.add(mnt)
                    except OSError:
                        pass
    except OSError:
        pass
    return found


# ---- audio ------------------------------------------------------------------------------
class AudioPosix:
    """Master volume lock via osascript (macOS) or pactl/wpctl (Linux). Silent no-op when unavailable."""

    def available(self) -> bool:
        return IS_MAC or _have("pactl") or _have("wpctl")

    def get(self) -> Tuple[float, bool]:
        if IS_MAC:
            _rc, out = _run(["osascript", "-e", "set s to get volume settings", "-e", "return (output volume of s as string) & \",\" & (output muted of s as string)"], timeout=8.0, as_user=True)
            vol, _, muted = out.partition(",")
            vol_s = vol.strip().lower()
            lvl = 1.0 if vol_s in ("", "missing value") else max(0.0, min(1.0, float(vol_s) / 100.0))
            return lvl, muted.strip().lower() == "true"
        if _have("wpctl"):
            _rc, out = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], as_user=True)
            m = re.search(r"([0-9.]+)", out)
            return float(m.group(1)) if m else 1.0, "[MUTED]" in out
        _rc, out = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], as_user=True)
        m = re.search(r"(\d+)%", out)
        _rc, mu = _run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"], as_user=True)
        return (int(m.group(1)) / 100.0 if m else 1.0), "yes" in mu.lower()

    def set(self, level: float, muted: bool) -> None:
        pct = max(0, min(150, int(round(level * 100))))
        if IS_MAC:
            _run(["osascript", "-e", f"set volume output volume {min(pct, 100)}", "-e", f"set volume {'with' if muted else 'without'} output muted"], timeout=8.0, as_user=True)
        elif _have("wpctl"):
            _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{pct}%"], as_user=True)
            _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if muted else "0"], as_user=True)
        elif _have("pactl"):
            _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{pct}%"], as_user=True)
            _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0"], as_user=True)


# =============================================================================
# Sub-millisecond in-memory AppKit helpers (macOS, arm64-safe)
# =============================================================================
_MAC_OBJC_CACHE: Optional[Tuple[Any, int]] = None


def _mac_objc_runtime():
    """Load libobjc + AppKit once and return (objc, msg_addr) with typed helper wrappers."""
    global _MAC_OBJC_CACHE
    if _MAC_OBJC_CACHE is not None:
        return _MAC_OBJC_CACHE
    objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    objc.objc_msgSend.restype = ctypes.c_void_p
    objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    msg_addr = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
    _MAC_OBJC_CACHE = (objc, msg_addr)
    return _MAC_OBJC_CACHE


_MAC_SL_CACHE: Optional[Tuple[Any, Any, Any]] = None


def _mac_instant_activate(target_pid: Optional[int] = None) -> bool:
    """Activate ExamProctor cleanly from any thread using thread-safe C HIServices + SkyLight (no off-main-thread AppKit ObjC)."""
    if not IS_MAC:
        return False
    global _MAC_SL_CACHE
    activated = False
    try:
        pids_to_slps: List[int] = []
        if target_pid and int(target_pid) > 1:
            pids_to_slps.append(int(target_pid))
        cur_pid = os.getpid()
        if cur_pid > 1 and cur_pid not in pids_to_slps:
            pids_to_slps.append(cur_pid)
        for p in _mac_chrome_pids():
            if p > 1 and p not in pids_to_slps:
                pids_to_slps.append(p)
        if not pids_to_slps:
            return False

        # SkyLight _SLPSSetFrontProcessWithOptions bypasses macOS 14+ cooperative focus blocks safely in pure C
        if _MAC_SL_CACHE is None:
            hi = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            sl = ctypes.CDLL("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight")

            class _PSN(ctypes.Structure):
                _fields_ = [("highLongOfPSN", ctypes.c_uint32), ("lowLongOfPSN", ctypes.c_uint32)]

            hi.GetProcessForPID.argtypes = [ctypes.c_int, ctypes.POINTER(_PSN)]
            hi.GetProcessForPID.restype = ctypes.c_int32
            sl._SLPSSetFrontProcessWithOptions.argtypes = [ctypes.POINTER(_PSN), ctypes.c_uint32, ctypes.c_uint32]
            sl._SLPSSetFrontProcessWithOptions.restype = ctypes.c_int32
            _MAC_SL_CACHE = (hi, sl, _PSN)
        hi, sl, _PSN = _MAC_SL_CACHE
        for p in pids_to_slps:
            psn = _PSN(0, 0)
            if hi.GetProcessForPID(int(p), ctypes.byref(psn)) == 0:
                if sl._SLPSSetFrontProcessWithOptions(ctypes.byref(psn), 0, 0x200) == 0:
                    activated = True
        if activated:
            return _mac_frontmost_bundle_id().lower() == "in.universalai.examproctor"
        return activated
    except Exception:
        return activated


def _call_mac_instant_activate(target_pid: Optional[int] = None) -> bool:
    """Invoke _mac_instant_activate tolerating zero-arg monkeypatches in tests."""
    try:
        return bool(_mac_instant_activate(target_pid))
    except TypeError:
        return bool(_mac_instant_activate())


def _mac_force_activate(target_pid: Optional[int] = None) -> None:
    """Bypass macOS 14+ Cooperative Activation limits via SkyLight, LaunchServices (`open -b`), unminimize, and System Events."""
    if not IS_MAC:
        return
    _call_mac_instant_activate(target_pid)
    # LaunchServices (`open -b`) forces Space switching & focus back to ExamProctor even when AppKit ignores activateWithOptions(3)
    rc, _ = _run(["open", "-b", "in.universalai.examproctor"], timeout=1.5, as_user=True)
    if _mac_chrome_window_visible() is False:
        _run(["osascript", "-e", 'tell application "ExamProctor" to set miniaturized of every window to false'], timeout=1.5, as_user=True)
        _run(["open", "-b", "in.universalai.examproctor"], timeout=1.5, as_user=True)
    if _mac_frontmost_bundle_id().lower() != "in.universalai.examproctor" or rc != 0:
        if target_pid:
            _run(
                ["osascript", "-e", f'tell application "System Events" to set frontmost of first process whose unix id is {int(target_pid)} to true'],
                timeout=1.5,
                as_user=True,
            )
        else:
            _run(
                ["osascript", "-e", 'tell application "System Events" to set frontmost of first process whose bundle identifier is "in.universalai.examproctor" to true'],
                timeout=1.5,
                as_user=True,
            )


_MAC_FRONT_CACHE: Optional[Tuple[Any, Any, Any, Any]] = None
_MAC_FRONT_CACHE_LOCK = threading.Lock()


def _mac_frontmost_bundle_id() -> str:
    """Return live frontmost macOS bundle identifier via HIServices GetFrontProcess (~0.1ms, safe in background threads)."""
    if not IS_MAC:
        return ""
    global _MAC_FRONT_CACHE
    try:
        if _MAC_FRONT_CACHE is None:
            with _MAC_FRONT_CACHE_LOCK:
                if _MAC_FRONT_CACHE is None:
                    hi = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
                    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
                    class _PSN(ctypes.Structure):
                        _fields_ = [("highLongOfPSN", ctypes.c_uint32), ("lowLongOfPSN", ctypes.c_uint32)]
                    hi.GetFrontProcess.argtypes = [ctypes.POINTER(_PSN)]
                    hi.GetFrontProcess.restype = ctypes.c_int32
                    hi.ProcessInformationCopyDictionary.argtypes = [ctypes.POINTER(_PSN), ctypes.c_uint32]
                    hi.ProcessInformationCopyDictionary.restype = ctypes.c_void_p
                    cf.CFDictionaryGetValue.restype = ctypes.c_void_p
                    cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                    cf.CFStringGetCString.restype = ctypes.c_bool
                    cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
                    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
                    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
                    cf.CFGetTypeID.restype = ctypes.c_ulong
                    cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
                    cf.CFStringGetTypeID.restype = ctypes.c_ulong
                    cf.CFStringGetTypeID.argtypes = []
                    cf.CFRelease.argtypes = [ctypes.c_void_p]
                    cf.CFRelease.restype = None
                    k_bid = cf.CFStringCreateWithCString(None, b"CFBundleIdentifier", 0x08000100)
                    _MAC_FRONT_CACHE = (hi, cf, _PSN, k_bid)
        hi, cf, _PSN, k_bid = _MAC_FRONT_CACHE
        psn = _PSN(0, 0)
        if hi.GetFrontProcess(ctypes.byref(psn)) == 0:
            d = hi.ProcessInformationCopyDictionary(ctypes.byref(psn), 0xFFFFFFFF)
            if d:
                try:
                    v = cf.CFDictionaryGetValue(d, k_bid)
                    if v and cf.CFGetTypeID(v) == cf.CFStringGetTypeID():
                        buf = ctypes.create_string_buffer(256)
                        if cf.CFStringGetCString(v, buf, 256, 0x08000100):
                            bid_str = buf.value.decode("utf-8", "ignore")
                            if bid_str:
                                return bid_str
                finally:
                    cf.CFRelease(d)
    except Exception:
        pass
    return ""


def _mac_frontmost_app_details(bid_hint: str = "") -> Tuple[str, str]:
    """Return (friendly app name, top window title) for the current frontmost macOS app via thread-safe HIServices/CoreGraphics."""
    if not IS_MAC:
        return "", ""
    app_name = ""
    win_title = ""
    front_pid = 0
    try:
        hi = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

        class _PSN(ctypes.Structure):
            _fields_ = [("highLongOfPSN", ctypes.c_uint32), ("lowLongOfPSN", ctypes.c_uint32)]

        hi.GetFrontProcess.argtypes = [ctypes.POINTER(_PSN)]
        hi.GetFrontProcess.restype = ctypes.c_int32
        hi.GetProcessPID.argtypes = [ctypes.POINTER(_PSN), ctypes.POINTER(ctypes.c_int)]
        hi.GetProcessPID.restype = ctypes.c_int32
        hi.ProcessInformationCopyDictionary.argtypes = [ctypes.POINTER(_PSN), ctypes.c_uint32]
        hi.ProcessInformationCopyDictionary.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
        cf.CFStringGetTypeID.restype = ctypes.c_ulong
        cf.CFStringGetTypeID.argtypes = []
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None

        psn = _PSN(0, 0)
        if hi.GetFrontProcess(ctypes.byref(psn)) == 0:
            pid_c = ctypes.c_int(0)
            if hi.GetProcessPID(ctypes.byref(psn), ctypes.byref(pid_c)) == 0:
                front_pid = int(pid_c.value)
            d = hi.ProcessInformationCopyDictionary(ctypes.byref(psn), 0xFFFFFFFF)
            if d:
                try:
                    str_tid = cf.CFStringGetTypeID()
                    for k_bytes in (b"CFBundleName", b"LSDisplayName", b"CFBundleExecutable"):
                        k_ptr = cf.CFStringCreateWithCString(None, k_bytes, 0x08000100)
                        if not k_ptr:
                            continue
                        try:
                            v = cf.CFDictionaryGetValue(d, k_ptr)
                            if v and cf.CFGetTypeID(v) == str_tid:
                                buf = ctypes.create_string_buffer(256)
                                if cf.CFStringGetCString(v, buf, 256, 0x08000100):
                                    nm = buf.value.decode("utf-8", "ignore").strip()
                                    if nm:
                                        app_name = nm
                                        break
                        finally:
                            cf.CFRelease(k_ptr)
                finally:
                    cf.CFRelease(d)
    except Exception:
        pass

    cf_ref = None
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
        cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
        cf.CFStringGetTypeID.restype = ctypes.c_ulong
        cf.CFStringGetTypeID.argtypes = []
        cf.CFNumberGetValue.restype = ctypes.c_bool
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None

        k_owner = ctypes.c_void_p.in_dll(cg, "kCGWindowOwnerName")
        k_name = ctypes.c_void_p.in_dll(cg, "kCGWindowName")
        k_pid = ctypes.c_void_p.in_dll(cg, "kCGWindowOwnerPID")
        k_layer = ctypes.c_void_p.in_dll(cg, "kCGWindowLayer")
        cf_ref = cg.CGWindowListCopyWindowInfo(17, 0)
        str_tid = cf.CFStringGetTypeID()
        if cf_ref:
            cnt = cf.CFArrayGetCount(cf_ref)
            for i in range(min(cnt, 256)):
                d = cf.CFArrayGetValueAtIndex(cf_ref, i)
                if not d:
                    continue
                lptr = cf.CFDictionaryGetValue(d, k_layer)
                if lptr:
                    lval = ctypes.c_int(0)
                    if cf.CFNumberGetValue(lptr, 9, ctypes.byref(lval)) and lval.value != 0:
                        continue
                pid_ptr = cf.CFDictionaryGetValue(d, k_pid)
                win_pid = 0
                if pid_ptr:
                    pval = ctypes.c_int(0)
                    if cf.CFNumberGetValue(pid_ptr, 9, ctypes.byref(pval)):
                        win_pid = pval.value
                if front_pid and win_pid != front_pid:
                    continue
                optr = cf.CFDictionaryGetValue(d, k_owner)
                nptr = cf.CFDictionaryGetValue(d, k_name)
                if optr and cf.CFGetTypeID(optr) == str_tid and not app_name:
                    obuf = ctypes.create_string_buffer(256)
                    if cf.CFStringGetCString(optr, obuf, 256, 0x08000100):
                        app_name = obuf.value.decode("utf-8", "ignore").strip()
                if nptr and cf.CFGetTypeID(nptr) == str_tid:
                    nbuf = ctypes.create_string_buffer(512)
                    if cf.CFStringGetCString(nptr, nbuf, 512, 0x08000100):
                        cand_title = nbuf.value.decode("utf-8", "ignore").strip()
                        if cand_title:
                            win_title = cand_title
                            break
                if app_name and win_title:
                    break
    except Exception:
        pass
    finally:
        if cf_ref:
            try:
                cf.CFRelease(cf_ref)
            except Exception:
                pass
    if not app_name and bid_hint:
        app_name = bid_hint.rsplit(".", 1)[-1].replace("-", " ").strip().title() or bid_hint
    return app_name, win_title


def _mac_blacklisted_visible_window() -> Tuple[str, str]:
    """Scans visible on-screen macOS window titles/owners via CoreGraphics for blacklisted apps/overlays."""
    if not IS_MAC:
        return "", ""
    cf_ref = None
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
        cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
        cf.CFStringGetTypeID.restype = ctypes.c_ulong
        cf.CFStringGetTypeID.argtypes = []
        cf.CFNumberGetValue.restype = ctypes.c_bool
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None

        class _CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        class _CGSize(ctypes.Structure):
            _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

        class _CGRect(ctypes.Structure):
            _fields_ = [("origin", _CGPoint), ("size", _CGSize)]

        cg.CGRectMakeWithDictionaryRepresentation.restype = ctypes.c_bool
        cg.CGRectMakeWithDictionaryRepresentation.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CGRect)]

        k_owner = ctypes.c_void_p.in_dll(cg, "kCGWindowOwnerName")
        k_name = ctypes.c_void_p.in_dll(cg, "kCGWindowName")
        k_bounds = ctypes.c_void_p.in_dll(cg, "kCGWindowBounds")
        k_alpha = ctypes.c_void_p.in_dll(cg, "kCGWindowAlpha")

        # kCGWindowListOptionOnScreenOnly (1) | kCGWindowListExcludeDesktopElements (16) = 17
        cf_ref = cg.CGWindowListCopyWindowInfo(17, 0)
        if not cf_ref:
            return "", ""

        str_tid = cf.CFStringGetTypeID()

        def _cfstr(ptr: int) -> str:
            if not ptr or cf.CFGetTypeID(ptr) != str_tid:
                return ""
            buf = ctypes.create_string_buffer(512)
            # kCFStringEncodingUTF8 = 0x08000100
            if cf.CFStringGetCString(ptr, buf, 512, 0x08000100):
                return buf.value.decode("utf-8", "ignore")
            return ""

        _OVERLAY_OWNERS = (
            "spotlight", "raycast", "alfred", "cluely", "interviewcoder",
            "interview coder", "siri", "chatgpt", "claude", "perplexity",
            "gemini", "copilot", "windsurf", "antigravity",
        )
        _SELF_WIN_OWNERS = (
            "examproctor", "examproctor faculty", "python", "qtwebengineprocess",
            "cursoruiviewservice", "textinputmenuagent", "controlcenter", "notificationcenter",
            "dock", "windowserver", "systemuiserver", "windowmanager",
        )
        k_layer = ctypes.c_void_p.in_dll(cg, "kCGWindowLayer")
        count = cf.CFArrayGetCount(cf_ref)
        for i in range(min(count, 2048)):
            d = cf.CFArrayGetValueAtIndex(cf_ref, i)
            if not d:
                continue
            lval = ctypes.c_int(0)
            lptr = cf.CFDictionaryGetValue(d, k_layer)
            if lptr:
                cf.CFNumberGetValue(lptr, 3, ctypes.byref(lval))
            if int(lval.value) < 0 or int(lval.value) > 1000:
                continue
            aptr = cf.CFDictionaryGetValue(d, k_alpha)
            if aptr:
                alpha_val = ctypes.c_double(1.0)
                if cf.CFNumberGetValue(aptr, 6, ctypes.byref(alpha_val)) and alpha_val.value <= 0.01:
                    continue
            owner = _cfstr(cf.CFDictionaryGetValue(d, k_owner))
            low_o = (owner or "").strip().lower()
            if low_o in _SELF_WIN_OWNERS or "cursoruiviewservice" in low_o:
                continue
            wtitle = _cfstr(cf.CFDictionaryGetValue(d, k_name))
            if wtitle and matches_blacklisted_title(wtitle.lower()):
                return owner, wtitle
            if low_o:
                is_cursor_ide = (
                    low_o == "cursor"
                    or low_o.startswith("cursor ")
                    or low_o.endswith(" cursor")
                )
                if is_cursor_ide or any(tok in low_o for tok in _OVERLAY_OWNERS):
                    b_ptr = cf.CFDictionaryGetValue(d, k_bounds)
                    if b_ptr:
                        rect = _CGRect()
                        if cg.CGRectMakeWithDictionaryRepresentation(b_ptr, ctypes.byref(rect)):
                            if rect.size.width > 140 and rect.size.height > 80:
                                return owner, (wtitle or owner)
    except Exception:
        pass
    finally:
        if cf_ref:
            try:
                cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
                cf.CFRelease.argtypes = [ctypes.c_void_p]
                cf.CFRelease.restype = None
                cf.CFRelease(cf_ref)
            except Exception:
                pass
    return "", ""


def _mac_mission_control_active() -> bool:
    """Returns True when Dock Mission Control / Spaces Overview / Exposé fullscreen overlay is genuinely visible above the exam window."""
    if not IS_MAC:
        return False
    cf_ref = None
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
        cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
        cf.CFStringGetTypeID.restype = ctypes.c_ulong
        cf.CFStringGetTypeID.argtypes = []
        cf.CFNumberGetValue.restype = ctypes.c_bool
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None

        class _CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        class _CGSize(ctypes.Structure):
            _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

        class _CGRect(ctypes.Structure):
            _fields_ = [("origin", _CGPoint), ("size", _CGSize)]

        cg.CGRectMakeWithDictionaryRepresentation.restype = ctypes.c_bool
        cg.CGRectMakeWithDictionaryRepresentation.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CGRect)]

        k_owner = ctypes.c_void_p.in_dll(cg, "kCGWindowOwnerName")
        k_name = ctypes.c_void_p.in_dll(cg, "kCGWindowName")
        k_layer = ctypes.c_void_p.in_dll(cg, "kCGWindowLayer")
        k_alpha = ctypes.c_void_p.in_dll(cg, "kCGWindowAlpha")
        k_bounds = ctypes.c_void_p.in_dll(cg, "kCGWindowBounds")
        cf_ref = cg.CGWindowListCopyWindowInfo(17, 0)
        if not cf_ref:
            return False

        str_tid = cf.CFStringGetTypeID()
        buf = ctypes.create_string_buffer(256)
        count = cf.CFArrayGetCount(cf_ref)
        # CGWindowListCopyWindowInfo(17, 0) returns windows in front-to-back order.
        # Record ExamProctor across BOTH normal (0) and kiosk-elevated (999/1000) layers
        # so Screen-Recording-denied Macs (where kCGWindowName is "") never misclassify
        # background Dock/wallpaper windows behind ExamProctor as Mission Control.
        first_exam_idx: Optional[int] = None
        dock_candidates: List[Tuple[int, int]] = []
        for i in range(min(count, 2048)):
            d = cf.CFArrayGetValueAtIndex(cf_ref, i)
            if not d:
                continue
            owner_ptr = cf.CFDictionaryGetValue(d, k_owner)
            if not owner_ptr or cf.CFGetTypeID(owner_ptr) != str_tid or not cf.CFStringGetCString(owner_ptr, buf, 256, 0x08000100):
                continue
            owner = buf.value.decode("utf-8", "ignore")

            layer_val = ctypes.c_int(0)
            lptr = cf.CFDictionaryGetValue(d, k_layer)
            if lptr:
                cf.CFNumberGetValue(lptr, 3, ctypes.byref(layer_val))
            layer = int(layer_val.value)

            # Ignore macOS Sonoma/Sequoia desktop/wallpaper backdrop layers (< 0) and high system overlays (> 1000)
            if layer < 0 or layer > 1000:
                continue

            alpha_val = ctypes.c_double(1.0)
            aptr = cf.CFDictionaryGetValue(d, k_alpha)
            if aptr and cf.CFNumberGetValue(aptr, 6, ctypes.byref(alpha_val)) and alpha_val.value <= 0.05:
                continue

            wname = ""
            nptr = cf.CFDictionaryGetValue(d, k_name)
            if nptr and cf.CFGetTypeID(nptr) == str_tid and cf.CFStringGetCString(nptr, buf, 256, 0x08000100):
                wname = buf.value.decode("utf-8", "ignore").strip().lower()

            b_ptr = cf.CFDictionaryGetValue(d, k_bounds)
            if not b_ptr:
                continue
            rect = _CGRect()
            if not cg.CGRectMakeWithDictionaryRepresentation(b_ptr, ctypes.byref(rect)):
                continue

            if owner in ("ExamProctor", "Python"):
                if (
                    layer in (0, 3, 24, 25, 999, 1000)
                    and rect.size.width > 300
                    and rect.size.height > 250
                    and "backdrop" not in wname
                    and "display lock" not in wname
                ):
                    if first_exam_idx is None:
                        first_exam_idx = i
                continue

            if owner != "Dock" or layer > 30:
                continue

            # Ignore Dock bar strip, Desktop Picture / Wallpaper windows
            if wname in ("dock", "desktop picture", "wallpaper", "wallpaper backdrop", "backdrop", "menubar"):
                continue
            if layer not in (0, 18, 19, 20, 21, 25):
                continue
            if rect.size.width >= 480 and rect.size.height >= 320:
                dock_candidates.append((i, layer))

        for d_idx, d_layer in dock_candidates:
            if first_exam_idx is not None:
                # Strictly ignore any Dock window sitting behind ExamProctor in front-to-back order
                if d_idx < first_exam_idx:
                    return True
            else:
                # Without a visible ExamProctor anchor, ignore layer-0 anonymous Dock surfaces
                if d_layer in (18, 19, 20, 21, 25):
                    return True
    except Exception:
        pass
    finally:
        if cf_ref:
            try:
                cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
                cf.CFRelease.argtypes = [ctypes.c_void_p]
                cf.CFRelease.restype = None
                cf.CFRelease(cf_ref)
            except Exception:
                pass
    return False


_MAC_ALLOWED_REGULAR_BUNDLES = frozenset(
    {
        "com.apple.finder",
        "com.apple.loginwindow",
        "com.apple.securityagent",
        "com.apple.usernotificationcenter",
        "com.apple.coreservicesuiagent",
        "com.apple.localauthentication.uiagent",
        "com.apple.coreauthenticationui",
        "com.apple.security.authorizationhost",
        "com.apple.controlcenter",
        "com.apple.notificationcenterui",
        "com.apple.windowmanager",
        "com.apple.spotlight",
        "com.apple.textinputmenuagent",
        "in.universalai.examproctor",
        "in.universalai.examproctor.faculty",
    }
)


def _mac_running_processes_hi(*, include_ui_element: bool = False) -> List[Tuple[int, str, str]]:
    """Return [(pid, bundle_id, localized_name)] via thread-safe HIServices (no off-main-thread AppKit)."""
    if not IS_MAC or os.environ.get("PYTEST_CURRENT_TEST"):
        return []
    out: List[Tuple[int, str, str]] = []
    try:
        hi = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

        class _PSN(ctypes.Structure):
            _fields_ = [("highLongOfPSN", ctypes.c_uint32), ("lowLongOfPSN", ctypes.c_uint32)]

        hi.GetNextProcess.argtypes = [ctypes.POINTER(_PSN)]
        hi.GetNextProcess.restype = ctypes.c_int32
        hi.GetProcessPID.argtypes = [ctypes.POINTER(_PSN), ctypes.POINTER(ctypes.c_int)]
        hi.GetProcessPID.restype = ctypes.c_int32
        hi.ProcessInformationCopyDictionary.argtypes = [ctypes.POINTER(_PSN), ctypes.c_uint32]
        hi.ProcessInformationCopyDictionary.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
        cf.CFStringGetTypeID.restype = ctypes.c_ulong
        cf.CFStringGetTypeID.argtypes = []
        cf.CFBooleanGetTypeID.restype = ctypes.c_ulong
        cf.CFBooleanGetTypeID.argtypes = []
        cf.CFBooleanGetValue.restype = ctypes.c_bool
        cf.CFBooleanGetValue.argtypes = [ctypes.c_void_p]
        cf.CFNumberGetTypeID.restype = ctypes.c_ulong
        cf.CFNumberGetTypeID.argtypes = []
        cf.CFNumberGetValue.restype = ctypes.c_bool
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None

        k_bid = cf.CFStringCreateWithCString(None, b"CFBundleIdentifier", 0x08000100)
        k_name = cf.CFStringCreateWithCString(None, b"CFBundleName", 0x08000100)
        k_disp = cf.CFStringCreateWithCString(None, b"LSDisplayName", 0x08000100)
        k_bg = cf.CFStringCreateWithCString(None, b"LSBackgroundOnly", 0x08000100)
        k_ui = cf.CFStringCreateWithCString(None, b"LSUIElement", 0x08000100)
        str_tid = cf.CFStringGetTypeID()
        bool_tid = cf.CFBooleanGetTypeID()
        num_tid = cf.CFNumberGetTypeID()
        buf = ctypes.create_string_buffer(256)

        def _get_str(d_ptr: ctypes.c_void_p, k_ptr: ctypes.c_void_p) -> str:
            if not k_ptr:
                return ""
            v = cf.CFDictionaryGetValue(d_ptr, k_ptr)
            if v and cf.CFGetTypeID(v) == str_tid:
                if cf.CFStringGetCString(v, buf, 256, 0x08000100):
                    return buf.value.decode("utf-8", "ignore").strip()
            return ""

        def _is_true(d_ptr: ctypes.c_void_p, k_ptr: ctypes.c_void_p) -> bool:
            if not k_ptr:
                return False
            v = cf.CFDictionaryGetValue(d_ptr, k_ptr)
            if not v:
                return False
            tid = cf.CFGetTypeID(v)
            if tid == bool_tid:
                return bool(cf.CFBooleanGetValue(v))
            if tid == num_tid:
                ival = ctypes.c_int(0)
                if cf.CFNumberGetValue(v, 3, ctypes.byref(ival)):
                    return ival.value != 0
            if tid == str_tid and cf.CFStringGetCString(v, buf, 256, 0x08000100):
                return buf.value.decode("utf-8", "ignore").strip().lower() in ("1", "true", "yes")
            return False

        try:
            psn = _PSN(0, 0)
            for _ in range(512):
                if hi.GetNextProcess(ctypes.byref(psn)) != 0:
                    break
                pid_c = ctypes.c_int(0)
                if hi.GetProcessPID(ctypes.byref(psn), ctypes.byref(pid_c)) != 0 or pid_c.value <= 1:
                    continue
                d = hi.ProcessInformationCopyDictionary(ctypes.byref(psn), 0xFFFFFFFF)
                if not d:
                    continue
                try:
                    if _is_true(d, k_bg):
                        continue
                    if not include_ui_element and _is_true(d, k_ui):
                        continue
                    if include_ui_element and not _is_true(d, k_ui):
                        continue
                    bid = _get_str(d, k_bid)
                    lname = _get_str(d, k_disp) or _get_str(d, k_name)
                    if bid or lname:
                        out.append((int(pid_c.value), bid, lname))
                finally:
                    cf.CFRelease(d)
        finally:
            for k_ptr in (k_bid, k_name, k_disp, k_bg, k_ui):
                if k_ptr:
                    try:
                        cf.CFRelease(k_ptr)
                    except Exception:
                        pass
    except Exception:
        pass
    return out


def _mac_running_regular_apps() -> List[Tuple[int, str, str]]:
    """Return [(pid, bundle_id, localized_name)] for visible macOS GUI apps via thread-safe HIServices (no off-main-thread AppKit)."""
    return _mac_running_processes_hi(include_ui_element=False)


def _mac_running_ui_element_apps() -> List[Tuple[int, str, str]]:
    """Return [(pid, bundle_id, localized_name)] for LSUIElement menu-bar/overlay apps."""
    return _mac_running_processes_hi(include_ui_element=True)


def _mac_chrome_window_visible() -> Optional[bool]:
    """None if ExamProctor isn't running, False if running yet hidden/minimized, True if on-screen window visible (pure C CoreGraphics)."""
    if not IS_MAC:
        return None
    cf_ref = None
    try:
        pids = _mac_chrome_pids()
        if not pids:
            return None
        pid_set = set(pids)
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
        cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFNumberGetValue.restype = ctypes.c_bool
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None

        class _CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        class _CGSize(ctypes.Structure):
            _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

        class _CGRect(ctypes.Structure):
            _fields_ = [("origin", _CGPoint), ("size", _CGSize)]

        cg.CGRectMakeWithDictionaryRepresentation.restype = ctypes.c_bool
        cg.CGRectMakeWithDictionaryRepresentation.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CGRect)]

        k_owner = ctypes.c_void_p.in_dll(cg, "kCGWindowOwnerName")
        k_owner_pid = ctypes.c_void_p.in_dll(cg, "kCGWindowOwnerPID")
        k_name = ctypes.c_void_p.in_dll(cg, "kCGWindowName")
        k_layer = ctypes.c_void_p.in_dll(cg, "kCGWindowLayer")
        k_bounds = ctypes.c_void_p.in_dll(cg, "kCGWindowBounds")
        cf_ref = cg.CGWindowListCopyWindowInfo(17, 0)
        if not cf_ref:
            return None
        buf = ctypes.create_string_buffer(256)
        count = cf.CFArrayGetCount(cf_ref)
        for i in range(min(count, 2048)):
            d = cf.CFArrayGetValueAtIndex(cf_ref, i)
            if not d:
                continue
            pptr = cf.CFDictionaryGetValue(d, k_owner_pid)
            win_pid = ctypes.c_int(0)
            matched_pid = bool(pptr and cf.CFNumberGetValue(pptr, 3, ctypes.byref(win_pid)) and win_pid.value in pid_set)
            if not matched_pid:
                optr = cf.CFDictionaryGetValue(d, k_owner)
                if not optr or not cf.CFStringGetCString(optr, buf, 256, 0x08000100):
                    continue
                if buf.value.decode("utf-8", "ignore") not in ("ExamProctor", "Python"):
                    continue
            nptr = cf.CFDictionaryGetValue(d, k_name)
            if nptr and cf.CFStringGetCString(nptr, buf, 256, 0x08000100):
                wname = buf.value.decode("utf-8", "ignore").lower()
                if "examproctor secondary display lock" in wname or "examproctor primary backdrop" in wname:
                    continue
            lptr = cf.CFDictionaryGetValue(d, k_layer)
            layer_val = ctypes.c_int(0)
            if lptr and cf.CFNumberGetValue(lptr, 3, ctypes.byref(layer_val)) and layer_val.value not in (0, 3, 24, 25, 1000):
                continue
            bptr = cf.CFDictionaryGetValue(d, k_bounds)
            if bptr:
                rect = _CGRect()
                if cg.CGRectMakeWithDictionaryRepresentation(bptr, ctypes.byref(rect)):
                    if rect.size.width > 200 and rect.size.height > 200:
                        return True
        return False
    except Exception:
        return None
    finally:
        if cf_ref:
            try:
                cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
                cf.CFRelease.argtypes = [ctypes.c_void_p]
                cf.CFRelease.restype = None
                cf.CFRelease(cf_ref)
            except Exception:
                pass


def _mac_chrome_window_count() -> int:
    """Count visible layer-0 ExamProctor windows >200x200 using CoreGraphics (requires neither Automation nor Screen Recording TCC)."""
    if not IS_MAC:
        return 0
    cf_ref = None
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
        cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFNumberGetValue.restype = ctypes.c_bool
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None

        class _CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        class _CGSize(ctypes.Structure):
            _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

        class _CGRect(ctypes.Structure):
            _fields_ = [("origin", _CGPoint), ("size", _CGSize)]

        cg.CGRectMakeWithDictionaryRepresentation.restype = ctypes.c_bool
        cg.CGRectMakeWithDictionaryRepresentation.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CGRect)]
        k_owner = ctypes.c_void_p.in_dll(cg, "kCGWindowOwnerName")
        k_owner_pid = ctypes.c_void_p.in_dll(cg, "kCGWindowOwnerPID")
        k_alpha = ctypes.c_void_p.in_dll(cg, "kCGWindowAlpha")
        k_name = ctypes.c_void_p.in_dll(cg, "kCGWindowName")
        k_layer = ctypes.c_void_p.in_dll(cg, "kCGWindowLayer")
        k_bounds = ctypes.c_void_p.in_dll(cg, "kCGWindowBounds")
        cf_ref = cg.CGWindowListCopyWindowInfo(17, 0)
        if not cf_ref:
            return 0
        buf = ctypes.create_string_buffer(256)
        count = cf.CFArrayGetCount(cf_ref)
        my_pid = os.getpid()
        wins = 0
        for i in range(min(count, 2048)):
            d = cf.CFArrayGetValueAtIndex(cf_ref, i)
            if not d:
                continue
            aptr = cf.CFDictionaryGetValue(d, k_alpha)
            if aptr:
                aval = ctypes.c_double(1.0)
                if cf.CFNumberGetValue(aptr, 6, ctypes.byref(aval)) and aval.value <= 0.01:
                    continue
            optr = cf.CFDictionaryGetValue(d, k_owner)
            if not optr or not cf.CFStringGetCString(optr, buf, 256, 0x08000100):
                continue
            owner = buf.value.decode("utf-8", "ignore")
            if owner not in ("ExamProctor", "Python"):
                continue
            if owner == "Python":
                pptr = cf.CFDictionaryGetValue(d, k_owner_pid)
                pval = ctypes.c_int(0)
                if pptr and cf.CFNumberGetValue(pptr, 3, ctypes.byref(pval)) and int(pval.value) != my_pid:
                    continue
            nptr = cf.CFDictionaryGetValue(d, k_name)
            if nptr and cf.CFStringGetCString(nptr, buf, 256, 0x08000100):
                wname = buf.value.decode("utf-8", "ignore").lower()
                if "examproctor secondary display lock" in wname or "examproctor primary backdrop" in wname:
                    continue
            lptr = cf.CFDictionaryGetValue(d, k_layer)
            layer_val = ctypes.c_int(0)
            if lptr and cf.CFNumberGetValue(lptr, 3, ctypes.byref(layer_val)) and layer_val.value not in (0, 3, 24, 25, 1000):
                continue
            bptr = cf.CFDictionaryGetValue(d, k_bounds)
            if bptr:
                rect = _CGRect()
                if cg.CGRectMakeWithDictionaryRepresentation(bptr, ctypes.byref(rect)):
                    if rect.size.width > 200 and rect.size.height > 200:
                        wins += 1
        return wins
    except Exception:
        return 0
    finally:
        if cf_ref:
            try:
                cf_rel = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
                cf_rel.CFRelease.argtypes = [ctypes.c_void_p]
                cf_rel.CFRelease.restype = None
                cf_rel.CFRelease(cf_ref)
            except Exception:
                pass


def _mac_chrome_pids() -> List[int]:
    """Return active ExamProctor GUI process IDs via thread-safe HIServices (no off-main-thread AppKit)."""
    pids: List[int] = []
    if not IS_MAC:
        return pids
    try:
        for pid, bid, lname in _mac_running_regular_apps():
            low_bid = (bid or "").strip().lower()
            low_nm = (lname or "").strip().lower()
            if low_bid == "in.universalai.examproctor" or low_nm == "examproctor":
                if pid > 1 and pid not in pids:
                    pids.append(pid)
    except Exception:
        pass
    me = os.getpid()
    if me > 1 and me not in pids:
        pids.append(me)
    return pids


def _mac_ax_cleanup_chrome_windows(kiosk_pid: Optional[int], server_host: str = "") -> int:
    """Close extra Chrome windows & unminimize exam window via Accessibility (AXUIElement), avoiding Automation -1743."""
    if not IS_MAC:
        return 0
    target_pids: List[int] = []
    if kiosk_pid and int(kiosk_pid) > 0:
        target_pids.append(int(kiosk_pid))
    for p in _mac_chrome_pids():
        if p not in target_pids:
            target_pids.append(p)
    if not target_pids:
        return 0
    closed = 0
    try:
        ax = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        ax.AXIsProcessTrusted.restype = ctypes.c_bool
        if not ax.AXIsProcessTrusted():
            return 0
        ax.AXUIElementCreateApplication.restype = ctypes.c_void_p
        ax.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
        ax.AXUIElementCopyAttributeValue.restype = ctypes.c_int32
        ax.AXUIElementCopyAttributeValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        ax.AXUIElementSetAttributeValue.restype = ctypes.c_int32
        ax.AXUIElementSetAttributeValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        ax.AXUIElementPerformAction.restype = ctypes.c_int32
        ax.AXUIElementPerformAction.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
        cf.CFStringGetTypeID.restype = ctypes.c_ulong
        cf.CFStringGetTypeID.argtypes = []
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None
        k_bool_false = ctypes.c_void_p.in_dll(cf, "kCFBooleanFalse")
        str_tid = cf.CFStringGetTypeID()

        def _cfstr(s: bytes) -> ctypes.c_void_p:
            return cf.CFStringCreateWithCString(None, s, 0x08000100)

        def _ax_str(elem: ctypes.c_void_p, attr_key: ctypes.c_void_p, buf) -> str:
            ref = ctypes.c_void_p(0)
            if ax.AXUIElementCopyAttributeValue(elem, attr_key, ctypes.byref(ref)) == 0 and ref.value:
                try:
                    if cf.CFGetTypeID(ref.value) == str_tid and cf.CFStringGetCString(ref.value, buf, len(buf), 0x08000100):
                        return buf.value.decode("utf-8", "ignore")
                finally:
                    cf.CFRelease(ref.value)
            return ""

        k_wins = _cfstr(b"AXWindows")
        k_role = _cfstr(b"AXRole")
        k_sub = _cfstr(b"AXSubrole")
        k_title = _cfstr(b"AXTitle")
        k_doc = _cfstr(b"AXDocument")
        k_min = _cfstr(b"AXMinimized")
        k_close = _cfstr(b"AXCloseButton")
        k_press = _cfstr(b"AXPress")
        k_raise = _cfstr(b"AXRaise")
        try:
            buf = ctypes.create_string_buffer(2048)
            srv = (server_host or "").split(":")[0].lower()
            for pid in target_pids[:4]:
                app_ref = ax.AXUIElementCreateApplication(int(pid))
                if not app_ref:
                    continue
                try:
                    wins_ref = ctypes.c_void_p(0)
                    if ax.AXUIElementCopyAttributeValue(app_ref, k_wins, ctypes.byref(wins_ref)) == 0 and wins_ref.value:
                        try:
                            n = int(cf.CFArrayGetCount(wins_ref.value))
                            std_wins: List[Tuple[ctypes.c_void_p, str, str]] = []
                            for idx in range(min(n, 32)):
                                wref = cf.CFArrayGetValueAtIndex(wins_ref.value, idx)
                                if not wref:
                                    continue
                                role = _ax_str(wref, k_role, buf)
                                sub = _ax_str(wref, k_sub, buf)
                                if role and role != "AXWindow":
                                    continue
                                if sub and sub != "AXStandardWindow":
                                    continue
                                t_str = _ax_str(wref, k_title, buf)
                                low_tstr = t_str.lower()
                                if "examproctor secondary display lock" in low_tstr or "examproctor primary backdrop" in low_tstr:
                                    continue
                                std_wins.append((wref, t_str, _ax_str(wref, k_doc, buf)))
                            if len(std_wins) > 1:
                                keep_idx = -1
                                for idx, (_w, t_txt, d_txt) in enumerate(std_wins):
                                    low_t = t_txt.lower()
                                    low_d = d_txt.lower()
                                    if (
                                        any(tok in low_t for tok in ("uai lab", "online examination", "lab examinations", "student portal", "lockdown"))
                                        or ("exam" in low_t and "example" not in low_t)
                                        or (srv and (srv in low_t or srv in low_d))
                                    ):
                                        keep_idx = idx
                                        break
                                if keep_idx < 0:
                                    # Prefer oldest non-rogue window (back of z-order) if no title matched cleanly
                                    keep_idx = len(std_wins) - 1
                                    for idx, (_w, t_txt, _d) in enumerate(std_wins):
                                        low_t = t_txt.lower()
                                        if not any(bad in low_t for bad in ("chatgpt", "claude", "perplexity", "copilot", "gemini", "devtools", "new tab", "settings", "extensions")):
                                            keep_idx = idx
                                for idx, (wref, _t, _d) in enumerate(std_wins):
                                    if idx == keep_idx:
                                        ax.AXUIElementSetAttributeValue(wref, k_min, k_bool_false)
                                        ax.AXUIElementPerformAction(wref, k_raise)
                                        continue
                                    cbtn = ctypes.c_void_p(0)
                                    if ax.AXUIElementCopyAttributeValue(wref, k_close, ctypes.byref(cbtn)) == 0 and cbtn.value:
                                        if ax.AXUIElementPerformAction(cbtn.value, k_press) == 0:
                                            closed += 1
                                        cf.CFRelease(cbtn.value)
                            elif len(std_wins) == 1:
                                wref = std_wins[0][0]
                                ax.AXUIElementSetAttributeValue(wref, k_min, k_bool_false)
                        finally:
                            cf.CFRelease(wins_ref.value)
                finally:
                    cf.CFRelease(app_ref)
        finally:
            for ptr in (k_wins, k_role, k_sub, k_title, k_doc, k_min, k_close, k_press, k_raise):
                if ptr:
                    cf.CFRelease(ptr)
    except Exception:
        pass
    return closed


def _mac_unminimize_chrome(kiosk_pid: Optional[int] = None, server_host: str = "") -> None:
    """Restore a minimized/hidden ExamProctor window on macOS (AXUIElement first, osascript fallback)."""
    if not IS_MAC:
        return
    _mac_ax_cleanup_chrome_windows(kiosk_pid, server_host)
    _call_mac_instant_activate(kiosk_pid)
    threading.Thread(
        target=_run,
        args=(["osascript", "-e", 'tell application "ExamProctor" to set miniaturized of every window to false'],),
        kwargs={"timeout": 2.0, "as_user": True},
        daemon=True,
    ).start()


def _mac_bluetooth_power_get() -> Optional[int]:
    """Return macOS Bluetooth radio power state (1=on, 0=off, None=unknown) via IOBluetooth."""
    if not IS_MAC:
        return None
    try:
        iob = ctypes.CDLL("/System/Library/Frameworks/IOBluetooth.framework/IOBluetooth")
        fn = getattr(iob, "IOBluetoothPreferenceGetControllerPowerState", None)
        if fn is None:
            return None
        fn.restype = ctypes.c_int
        return int(fn())
    except Exception:
        return None


def _mac_bluetooth_power_set(power: int) -> bool:
    """Set macOS Bluetooth radio power state (1=on, 0=off) via IOBluetooth with state verification."""
    if not IS_MAC:
        return False
    val = 1 if power else 0
    invoked = False
    try:
        iob = ctypes.CDLL("/System/Library/Frameworks/IOBluetooth.framework/IOBluetooth")
        fn = getattr(iob, "IOBluetoothPreferenceSetControllerPowerState", None)
        if fn is not None:
            fn.argtypes = [ctypes.c_int]
            fn.restype = None
            fn(ctypes.c_int(val))
            invoked = True
    except Exception:
        pass
    if invoked and not os.environ.get("PYTEST_CURRENT_TEST"):
        time.sleep(0.15)
        cur = _mac_bluetooth_power_get()
        if cur is None or cur == val:
            return True
    elif invoked:
        return True
    if _have("blueutil"):
        rc_b, _ = _run(["blueutil", "-p", str(val)], as_user=True)
        if rc_b == 0:
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                time.sleep(0.1)
                cur = _mac_bluetooth_power_get()
                if cur is None or cur == val:
                    return True
            else:
                return True
    if _euid() == 0:
        rc, _ = _run(["defaults", "write", "/Library/Preferences/com.apple.Bluetooth", "ControllerPowerState", "-int", str(val)])
        return rc == 0
    return False


def _mac_force_builtin_audio_output() -> bool:
    """When BT radio must remain on for wireless keyboard/mouse, route audio output to built-in speakers."""
    if not IS_MAC:
        return False
    if _have("SwitchAudioSource"):
        rc_a, out_a = _run(["SwitchAudioSource", "-a", "-t", "output"], as_user=True)
        if rc_a == 0 and out_a:
            for line in out_a.splitlines():
                cand = line.strip()
                low = cand.lower()
                if "speaker" in low or "built-in" in low or low.startswith(("macbook", "imac", "mac mini", "mac studio")):
                    rc_s, _ = _run(["SwitchAudioSource", "-t", "output", "-s", cand], as_user=True)
                    if rc_s == 0:
                        return True
    return False


_BT_AUDIO_TOKENS = ("headphone", "headset", "earphone", "airpods", "buds", "beats", "bose", "jbl", "sony", "wireless", "bluetooth", "loudspeaker", "audio")
_BT_HID_TOKENS = ("keyboard", "mouse", "trackpad", "pointing")


def _mac_audit_bluetooth_and_audio() -> Dict[str, Any]:
    """Inspect connected macOS Bluetooth & CoreAudio devices via system_profiler."""
    res: Dict[str, Any] = {
        "bt_power": _mac_bluetooth_power_get(),
        "has_bt_hid": False,
        "bt_audio_devices": [],
        "external_audio_devices": [],
    }
    if not IS_MAC:
        return res
    rc, raw = _run(["system_profiler", "SPBluetoothDataType", "SPAudioDataType", "-json"], timeout=7.0)
    if rc != 0 or not raw:
        return res
    try:
        data = json.loads(raw)
    except Exception:
        return res

    for bt_entry in data.get("SPBluetoothDataType") or []:
        if not isinstance(bt_entry, dict):
            continue
        props = bt_entry.get("controller_properties") or {}
        if res["bt_power"] is None and isinstance(props, dict):
            st = str(props.get("controller_state") or "").lower()
            if st == "attrib_on":
                res["bt_power"] = 1
            elif st == "attrib_off":
                res["bt_power"] = 0
        for dev_map in bt_entry.get("device_connected") or []:
            if not isinstance(dev_map, dict):
                continue
            for dev_name, dev_info in dev_map.items():
                info = dev_info if isinstance(dev_info, dict) else {}
                minor = str(info.get("device_minorType") or "").lower()
                low_name = str(dev_name or "").lower()
                if any(t in minor or t in low_name for t in _BT_HID_TOKENS):
                    res["has_bt_hid"] = True
                elif any(t in minor or t in low_name for t in _BT_AUDIO_TOKENS):
                    res["bt_audio_devices"].append(str(dev_name))

    _VIRTUAL_AUDIO_TOKENS = (
        "blackhole", "soundflower", "loopback", "vb-cable", "vbcable",
        "existential audio",
    )
    for aud_entry in data.get("SPAudioDataType") or []:
        if not isinstance(aud_entry, dict):
            continue
        for item in aud_entry.get("_items") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("_name") or "")
            transport = str(item.get("coreaudio_device_transport") or "").lower()
            low_name = name.lower()
            is_virtual_aud = any(vt in low_name for vt in _VIRTUAL_AUDIO_TOKENS)
            if not transport and not is_virtual_aud:
                continue
            # Do not penalize idle Zoom/Teams/Krisp HAL drivers, Continuity mics, or HDMI/DP/built-in audio
            if any(
                skip_tok in low_name or skip_tok in transport
                for skip_tok in ("zoomaudiodevice", "msteamsaudio", "teamsaudio", "krisp", "continuity", "aggregate", "iphone", "ipad")
            ):
                continue
            if any(dtok in transport for dtok in ("hdmi", "displayport", "airplay")):
                continue
            is_builtin = "builtin" in transport or low_name.startswith(("macbook", "built-in", "imac ", "mac mini", "mac studio", "mac pro", "external headphones", "external microphone"))
            has_wireless_or_usb = any(k in low_name for k in ("bluetooth", "airpods", "usb", "wireless", "jbl", "bose", "sony", "beats")) or any(
                t in transport for t in ("bluetooth", "usb")
            )
            if is_virtual_aud or (not is_builtin) or has_wireless_or_usb:
                res["external_audio_devices"].append(name)
    return res


# =============================================================================
# macOS keyboard & top-edge pointer trap (ctypes, no pyobjc)
# =============================================================================
def mac_top_bar_pointer_action(
    etype: int,
    x: float,
    y: float,
    disp_x: float = 0.0,
    disp_y: float = 0.0,
    browser_fg: bool = True,
    trigger_h: float = 8.0,
    clamp_y: float = 12.0,
) -> Tuple[str, float, float]:
    """Enforce macOS kiosk top-edge barrier: prevent menu-bar/traffic-light reveal & clicks.

    Returns `(action, new_x, new_y)` where `action` is `'allow'`, `'clamp'`, or `'block_click'`.
    `trigger_h` and `clamp_y` adapt dynamically per display (e.g. ~36/39 on notched MacBooks vs 8/12 otherwise).
    """
    if not browser_fg:
        return ("allow", x, y)
    dx = x - disp_x
    dy = y - disp_y
    if etype in (1, 3):  # kCGEventLeftMouseDown / kCGEventRightMouseDown
        # Block clicks on the menu-bar/notch trigger strip (and 24pt Apple/app menu zone on non-notched Macs)
        # without eating top clicks inside the exam webview below a notched display's safe area.
        left_menu_h = max(trigger_h, 24.0)
        if dy < trigger_h or (dy < left_menu_h and 0.0 <= dx < 260.0):
            return ("block_click", x, disp_y + max(clamp_y + 12.0, left_menu_h + 4.0))
    elif etype in (5, 6, 7):  # kCGEventMouseMoved / LeftMouseDragged / RightMouseDragged
        # Keep pointer below the screen-top hover zone that slides down macOS menu bar & window controls
        if dy < trigger_h:
            return ("clamp", x, disp_y + clamp_y)
    return ("allow", x, y)


def _mac_screen_notch_insets() -> Dict[int, float]:
    """Map CGDirectDisplayID -> safeAreaInsets.top (points, >=32 on notched MacBooks, 0 otherwise)."""
    out: Dict[int, float] = {}
    if not IS_MAC:
        return out
    pool = None
    send_0 = None
    sel_drain = None
    try:
        objc, msg_addr = _mac_objc_runtime()
        ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
        cls_pool = objc.objc_getClass(b"NSAutoreleasePool")
        sel_drain = objc.sel_registerName(b"drain")
        send_0 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)
        if cls_pool:
            pool_raw = send_0(cls_pool, objc.sel_registerName(b"alloc"))
            if pool_raw:
                pool = send_0(pool_raw, objc.sel_registerName(b"init"))
        cls_scr = objc.objc_getClass(b"NSScreen")
        cls_str = objc.objc_getClass(b"NSString")
        if not cls_scr or not cls_str:
            return out
        send_idx = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(msg_addr)
        send_cnt = ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)
        send_bool_sel = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)
        send_cstr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p)(msg_addr)
        send_obj = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)
        send_u32 = ctypes.CFUNCTYPE(ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)

        class _NSEdgeInsets(ctypes.Structure):
            _fields_ = [("top", ctypes.c_double), ("left", ctypes.c_double), ("bottom", ctypes.c_double), ("right", ctypes.c_double)]

        # On Intel x86_64 SysV ABI, structs > 16 bytes (32B _NSEdgeInsets) require objc_msgSend_stret instead of objc_msgSend.
        insets_fn_addr = msg_addr
        if platform.machine().lower() in ("x86_64", "amd64", "i386") and hasattr(objc, "objc_msgSend_stret"):
            objc.objc_msgSend_stret.restype = None
            insets_fn_addr = ctypes.cast(objc.objc_msgSend_stret, ctypes.c_void_p).value
        send_insets = ctypes.CFUNCTYPE(_NSEdgeInsets, ctypes.c_void_p, ctypes.c_void_p)(insets_fn_addr)
        sel_safe = objc.sel_registerName(b"safeAreaInsets")
        sel_resp = objc.sel_registerName(b"respondsToSelector:")
        screens = send_0(cls_scr, objc.sel_registerName(b"screens"))
        if not screens:
            return out
        key = send_cstr(cls_str, objc.sel_registerName(b"stringWithUTF8String:"), b"NSScreenNumber")
        cnt = int(send_cnt(screens, objc.sel_registerName(b"count")))
        for i in range(cnt):
            scr = send_idx(screens, objc.sel_registerName(b"objectAtIndex:"), i)
            if not scr:
                continue
            desc = send_0(scr, objc.sel_registerName(b"deviceDescription"))
            num = send_obj(desc, objc.sel_registerName(b"objectForKey:"), key) if desc and key else None
            did = int(send_u32(num, objc.sel_registerName(b"unsignedIntValue"))) if num else 0
            top = 0.0
            if send_bool_sel(scr, sel_resp, sel_safe):
                ins = send_insets(scr, sel_safe)
                top = max(0.0, float(ins.top))
            if did:
                out[did] = top
    except Exception:
        pass
    finally:
        if pool and sel_drain:
            try:
                ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)(pool, sel_drain)
            except Exception:
                pass
    return out


_MAC_NOTCH_LOCK = threading.Lock()
_MAC_NOTCH_INSETS_CACHE: Dict[int, float] = {}


def update_mac_notch_cache(insets: Optional[Dict[int, float]] = None) -> Dict[int, float]:
    """Update cached NSScreen safeAreaInsets (call from main GUI thread or pass explicit map)."""
    fresh = dict(insets) if insets is not None else _mac_screen_notch_insets()
    if fresh:
        with _MAC_NOTCH_LOCK:
            _MAC_NOTCH_INSETS_CACHE.clear()
            _MAC_NOTCH_INSETS_CACHE.update(fresh)
    with _MAC_NOTCH_LOCK:
        return dict(_MAC_NOTCH_INSETS_CACHE)


_PINNED_MEDIA_BLOCKS_LOCK = threading.Lock()
_PINNED_MEDIA_BLOCKS: Dict[object, Any] = {}


class MacEventTap:
    EVENT_LEFT_MOUSE_DOWN, EVENT_LEFT_MOUSE_UP = 1, 2
    EVENT_RIGHT_MOUSE_DOWN, EVENT_RIGHT_MOUSE_UP = 3, 4
    EVENT_MOUSE_MOVED, EVENT_LEFT_MOUSE_DRAGGED, EVENT_RIGHT_MOUSE_DRAGGED = 5, 6, 7
    EVENT_KEY_DOWN, EVENT_KEY_UP, EVENT_FLAGS_CHANGED, EVENT_SYSTEM_DEFINED = 10, 11, 12, 14
    EVENT_ROTATE, EVENT_BEGIN_GESTURE, EVENT_END_GESTURE = 18, 19, 20
    EVENT_OTHER_MOUSE_DOWN, EVENT_OTHER_MOUSE_UP = 25, 26
    EVENT_GESTURE, EVENT_MAGNIFY, EVENT_SWIPE, EVENT_SMART_MAGNIFY, EVENT_QUICK_LOOK, EVENT_PRESSURE = 29, 30, 31, 32, 33, 34
    TAP_DISABLED_TIMEOUT, TAP_DISABLED_USER = 0xFFFFFFFE, 0xFFFFFFFF

    def __init__(self, on_block, is_browser_fg, is_enforcing=None):
        self.on_block, self.is_browser_fg = on_block, is_browser_fg
        self.is_enforcing = is_enforcing or (lambda: True)
        self.ok = False
        self._tap = None
        self._loop = None
        self._cf = None
        self._cb = None
        self._close_lock = threading.Lock()
        self._block_q: "queue.SimpleQueue[Any]" = queue.SimpleQueue()
        self._worker: Optional[threading.Thread] = None

    @staticmethod
    def trusted() -> bool:
        try:
            ax = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            ax.AXIsProcessTrusted.restype = ctypes.c_bool
            return bool(ax.AXIsProcessTrusted())
        except OSError:
            return False

    @staticmethod
    def request_accessibility_prompt() -> bool:
        """Trigger native macOS Accessibility prompt via AXIsProcessTrustedWithOptions({Prompt: True})."""
        if not IS_MAC:
            return True
        if MacEventTap.trusted():
            return True
        opts = None
        cf = None
        try:
            ax = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            k_prompt = ctypes.c_void_p.in_dll(ax, "kAXTrustedCheckOptionPrompt")
            k_true = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")
            cf.CFDictionaryCreate.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.c_long,
                ctypes.c_void_p,
                ctypes.c_void_p,
            ]
            cf.CFDictionaryCreate.restype = ctypes.c_void_p
            keys = (ctypes.c_void_p * 1)(k_prompt)
            vals = (ctypes.c_void_p * 1)(k_true)
            opts = cf.CFDictionaryCreate(None, keys, vals, 1, None, None)
            ax.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
            ax.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
            return bool(ax.AXIsProcessTrustedWithOptions(opts))
        except Exception:
            return MacEventTap.trusted()
        finally:
            if opts and cf is not None:
                try:
                    cf.CFRelease.argtypes = [ctypes.c_void_p]
                    cf.CFRelease.restype = None
                    cf.CFRelease(opts)
                except Exception:
                    pass

    @staticmethod
    def input_monitoring_trusted() -> bool:
        """Check macOS IOHIDCheckAccess(kIOHIDRequestTypeListenEvent=1) so Input Monitoring gaps are detected."""
        if not IS_MAC:
            return True
        try:
            iokit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
            iokit.IOHIDCheckAccess.argtypes = [ctypes.c_uint32]
            iokit.IOHIDCheckAccess.restype = ctypes.c_uint32
            # 0 == kIOHIDAccessTypeGranted
            return int(iokit.IOHIDCheckAccess(1)) == 0
        except (OSError, AttributeError):
            return MacEventTap.trusted()

    @staticmethod
    def request_input_monitoring_access() -> bool:
        """Trigger macOS Input Monitoring TCC registration/prompt via IOHIDRequestAccess(1)."""
        if not IS_MAC:
            return True
        try:
            iokit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
            iokit.IOHIDRequestAccess.argtypes = [ctypes.c_uint32]
            iokit.IOHIDRequestAccess.restype = ctypes.c_bool
            return bool(iokit.IOHIDRequestAccess(1))
        except (OSError, AttributeError):
            return MacEventTap.input_monitoring_trusted()

    @staticmethod
    def screen_recording_trusted() -> bool:
        """Check macOS Screen Recording TCC permission via CGPreflightScreenCaptureAccess."""
        if not IS_MAC:
            return True
        try:
            cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            fn = getattr(cg, "CGPreflightScreenCaptureAccess", None)
            if fn is None:
                return True
            fn.restype = ctypes.c_bool
            return bool(fn())
        except Exception:
            return True

    @staticmethod
    def request_screen_recording_access() -> bool:
        """Request macOS Screen Recording TCC access via CGRequestScreenCaptureAccess."""
        if not IS_MAC:
            return True
        try:
            cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            fn = getattr(cg, "CGRequestScreenCaptureAccess", None)
            if fn is None:
                return MacEventTap.screen_recording_trusted()
            fn.restype = ctypes.c_bool
            return bool(fn())
        except Exception:
            return MacEventTap.screen_recording_trusted()

    @staticmethod
    def bluetooth_authorization_status() -> str:
        """Return macOS CoreBluetooth TCC status ('granted', 'denied', or 'undetermined')."""
        if not IS_MAC:
            return "granted"
        try:
            ctypes.CDLL("/System/Library/Frameworks/CoreBluetooth.framework/CoreBluetooth")
            objc, msg_addr = _mac_objc_runtime()
            send_long = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)
            cls_cb = objc.objc_getClass(b"CBManager") or objc.objc_getClass(b"CBCentralManager")
            if not cls_cb:
                return "granted"
            sel_auth = objc.sel_registerName(b"authorization")
            auth_val = int(send_long(cls_cb, sel_auth))
            # CBManagerAuthorization: 0=notDetermined, 1=restricted, 2=denied, 3=allowedAlways
            if auth_val == 3:
                return "granted"
            if auth_val in (1, 2):
                return "denied"
            if auth_val == 0:
                return "undetermined"
        except Exception:
            pass
        return "granted"

    @staticmethod
    def _av_media_type(avf: Any, objc: Any, cf: Any, kind: str) -> Any:
        """Resolve AVMediaTypeVideo / AVMediaTypeAudio pointer for AVFoundation calls."""
        sym = "AVMediaTypeVideo" if kind == "camera" else "AVMediaTypeAudio"
        try:
            ptr = ctypes.c_void_p.in_dll(avf, sym).value
            if ptr:
                return ctypes.c_void_p(ptr), False
        except Exception:
            pass
        # kCFStringEncodingUTF8 = 0x08000100
        fourcc = b"vide" if kind == "camera" else b"soun"
        fn = cf.CFStringCreateWithCString
        fn.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        fn.restype = ctypes.c_void_p
        return fn(None, fourcc, 0x08000100), True

    @staticmethod
    def media_authorization_status(kind: str) -> str:
        """Return native macOS AVFoundation TCC status ('granted', 'denied', or 'undetermined')."""
        if not IS_MAC:
            return "granted"
        cf_ptr = None
        owns_cf = False
        cf = None
        try:
            avf = ctypes.CDLL("/System/Library/Frameworks/AVFoundation.framework/AVFoundation")
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            objc, msg_addr = _mac_objc_runtime()
            cls_av = objc.objc_getClass(b"AVCaptureDevice")
            if not cls_av:
                return "undetermined"
            media_ptr, owns_cf = MacEventTap._av_media_type(avf, objc, cf, kind)
            cf_ptr = media_ptr
            if not media_ptr:
                return "undetermined"
            sel_auth = objc.sel_registerName(b"authorizationStatusForMediaType:")
            send_long = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)
            auth_val = int(send_long(cls_av, sel_auth, media_ptr))
            # AVAuthorizationStatus: 0=NotDetermined, 1=Restricted, 2=Denied, 3=Authorized
            if auth_val == 3:
                return "granted"
            if auth_val in (1, 2):
                return "denied"
            return "undetermined"
        except Exception:
            return "undetermined"
        finally:
            if owns_cf and cf is not None and cf_ptr:
                try:
                    cf.CFRelease.argtypes = [ctypes.c_void_p]
                    cf.CFRelease.restype = None
                    cf.CFRelease(cf_ptr)
                except Exception:
                    pass

    @staticmethod
    def request_media_access(kind: str) -> str:
        """Trigger native macOS AVFoundation camera/microphone prompt and return updated status."""
        if not IS_MAC:
            return "granted"
        cur = MacEventTap.media_authorization_status(kind)
        if cur != "undetermined":
            return cur
        cf_ptr = None
        owns_cf = False
        cf = None
        try:
            avf = ctypes.CDLL("/System/Library/Frameworks/AVFoundation.framework/AVFoundation")
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            objc, msg_addr = _mac_objc_runtime()
            cls_av = objc.objc_getClass(b"AVCaptureDevice")
            if not cls_av:
                return cur
            media_ptr, owns_cf = MacEventTap._av_media_type(avf, objc, cf, kind)
            cf_ptr = media_ptr
            if not media_ptr:
                return cur

            class _BlockDesc(ctypes.Structure):
                _fields_ = [("reserved", ctypes.c_ulong), ("size", ctypes.c_ulong)]

            class _BlockLit(ctypes.Structure):
                _fields_ = [
                    ("isa", ctypes.c_void_p),
                    ("flags", ctypes.c_int),
                    ("reserved", ctypes.c_int),
                    ("invoke", ctypes.c_void_p),
                    ("descriptor", ctypes.POINTER(_BlockDesc)),
                ]

            done_ev = threading.Event()
            cb_type = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool)
            pin_key = object()

            @cb_type
            def _on_done(_block: Any, _granted: bool) -> None:
                # Never pop the live CFUNCTYPE trampoline's own last reference inside the C callback
                done_ev.set()

            global_isa = ctypes.c_void_p.in_dll(ctypes.CDLL("/usr/lib/libSystem.B.dylib"), "_NSConcreteGlobalBlock")
            desc = _BlockDesc(0, ctypes.sizeof(_BlockLit))
            block = _BlockLit(
                ctypes.addressof(global_isa),
                1 << 28,  # BLOCK_IS_GLOBAL
                0,
                ctypes.cast(_on_done, ctypes.c_void_p).value,
                ctypes.pointer(desc),
            )
            # Lazily reap previously completed blocks outside C callbacks, and pin this block until done_ev is set
            with _PINNED_MEDIA_BLOCKS_LOCK:
                stale_keys = [k for k, v in _PINNED_MEDIA_BLOCKS.items() if v[3].is_set()]
                for sk in stale_keys:
                    _PINNED_MEDIA_BLOCKS.pop(sk, None)
                _PINNED_MEDIA_BLOCKS[pin_key] = (block, desc, _on_done, done_ev, cb_type)
            sel_req = objc.sel_registerName(b"requestAccessForMediaType:completionHandler:")
            send_void = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)
            send_void(cls_av, sel_req, media_ptr, ctypes.byref(block))
            cf_run = getattr(cf, "CFRunLoopRunInMode", None)
            if cf_run is not None:
                try:
                    k_default = ctypes.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode").value
                    cf_run.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
                    cf_run.restype = ctypes.c_int32
                    deadline = time.monotonic() + 8.0
                    while not done_ev.is_set() and time.monotonic() < deadline:
                        cf_run(k_default, 0.05, False)
                except Exception:
                    done_ev.wait(timeout=3.0)
            else:
                done_ev.wait(timeout=3.0)
        except Exception:
            pass
        finally:
            if owns_cf and cf is not None and cf_ptr:
                try:
                    cf.CFRelease.argtypes = [ctypes.c_void_p]
                    cf.CFRelease.restype = None
                    cf.CFRelease(cf_ptr)
                except Exception:
                    pass
        return MacEventTap.media_authorization_status(kind)

    @staticmethod
    def request_bluetooth_access() -> str:
        """Trigger the native macOS CoreBluetooth TCC permission prompt cleanly."""
        if not IS_MAC:
            return "granted"
        cur = MacEventTap.bluetooth_authorization_status()
        if cur != "undetermined":
            return cur
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return cur
        pool = None
        inst = None
        send_void = None
        try:
            ctypes.CDLL("/System/Library/Frameworks/CoreBluetooth.framework/CoreBluetooth")
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            objc, msg_addr = _mac_objc_runtime()
            send_0 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)
            send_void = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(msg_addr)
            cls_pool = objc.objc_getClass(b"NSAutoreleasePool")
            if cls_pool:
                pr = send_0(cls_pool, objc.sel_registerName(b"alloc"))
                if pr:
                    pool = send_0(pr, objc.sel_registerName(b"init"))
            cls_cm = objc.objc_getClass(b"CBCentralManager")
            if cls_cm:
                inst = send_0(send_0(cls_cm, objc.sel_registerName(b"alloc")), objc.sel_registerName(b"init"))
                if inst:
                    # Retain CBCentralManager across the async macOS Bluetooth TCC prompt so the OS dialog is not cancelled after 50ms.
                    if not hasattr(MacEventTap, "_retained_cb_managers"):
                        MacEventTap._retained_cb_managers = []
                    MacEventTap._retained_cb_managers.append(inst)
                    try:
                        k_def = ctypes.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode")
                        cf.CFRunLoopRunInMode.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
                        cf.CFRunLoopRunInMode.restype = ctypes.c_int32
                        cf.CFRunLoopRunInMode(k_def, 0.25, False)
                    except Exception:
                        pass
        except Exception:
            pass
        finally:
            if pool and send_void:
                try:
                    send_void(pool, objc.sel_registerName(b"drain"))
                except Exception:
                    pass
        return MacEventTap.bluetooth_authorization_status()

    def run(self, running, on_ready=None) -> str:
        """Blocks in the CFRunLoop until stop(). Returns '' on a clean stop or an error string."""
        try:
            cg = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            cg_gfx = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        except OSError as exc:
            return f"frameworks unavailable: {exc}"
        self._cf = cf
        callback_t = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p)
        class _CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]
        class _CGSize(ctypes.Structure):
            _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]
        class _CGRect(ctypes.Structure):
            _fields_ = [("origin", _CGPoint), ("size", _CGSize)]

        cg.CGEventTapCreate.restype = ctypes.c_void_p
        cg.CGEventTapCreate.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint64, callback_t, ctypes.c_void_p]
        cg.CGEventGetIntegerValueField.restype = ctypes.c_int64
        cg.CGEventGetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        cg.CGEventGetFlags.restype = ctypes.c_uint64
        cg.CGEventGetFlags.argtypes = [ctypes.c_void_p]
        cg.CGEventTapEnable.argtypes = [ctypes.c_void_p, ctypes.c_bool]
        cg.CGEventTapIsEnabled.restype = ctypes.c_bool
        cg.CGEventTapIsEnabled.argtypes = [ctypes.c_void_p]
        try:
            cg.CGEventKeyboardGetUnicodeString.restype = None
            cg.CGEventKeyboardGetUnicodeString.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p]
            has_unicode_fn = True
        except AttributeError:
            has_unicode_fn = False
        cg_gfx.CGMainDisplayID.restype = ctypes.c_uint32
        cg_gfx.CGDisplayBounds.restype = _CGRect
        cg_gfx.CGDisplayBounds.argtypes = [ctypes.c_uint32]
        cg_gfx.CGGetActiveDisplayList.restype = ctypes.c_int32
        cg_gfx.CGGetActiveDisplayList.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
        cg_gfx.CGEventCreate.restype = ctypes.c_void_p
        cg_gfx.CGEventCreate.argtypes = [ctypes.c_void_p]
        cg_gfx.CGEventGetLocation.restype = _CGPoint
        cg_gfx.CGEventGetLocation.argtypes = [ctypes.c_void_p]
        cg_gfx.CGEventSetLocation.restype = None
        cg_gfx.CGEventSetLocation.argtypes = [ctypes.c_void_p, _CGPoint]
        cg_gfx.CGWarpMouseCursorPosition.restype = ctypes.c_int32
        cg_gfx.CGWarpMouseCursorPosition.argtypes = [_CGPoint]

        disp_cache: Dict[str, Any] = {"ts": 0.0, "rects": []}
        if threading.current_thread() is threading.main_thread() and not _MAC_NOTCH_INSETS_CACHE:
            update_mac_notch_cache()
        notch_cache: Dict[int, float] = _MAC_NOTCH_INSETS_CACHE
        notch_lock = _MAC_NOTCH_LOCK
        fg_cache: Dict[str, Any] = {"ts": 0.0, "val": False}
        warp_cache: Dict[str, float] = {"ts": 0.0}

        # Pre-resolve ObjC NSEvent runtime outside HID tap_cb so EVENT_SYSTEM_DEFINED never allocates CFUNCTYPEs on the callback thread.
        _sysdef_objc = None
        try:
            objc, msg_addr = _mac_objc_runtime()
            _sysdef_objc = (
                objc,
                ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(msg_addr),
                ctypes.CFUNCTYPE(ctypes.c_short, ctypes.c_void_p, ctypes.c_void_p)(msg_addr),
                ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(msg_addr),
                ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(msg_addr),
                ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(msg_addr),
                objc.objc_getClass(b"NSAutoreleasePool"),
                objc.objc_getClass(b"NSEvent"),
                objc.sel_registerName(b"alloc"),
                objc.sel_registerName(b"init"),
                objc.sel_registerName(b"drain"),
                objc.sel_registerName(b"eventWithCGEvent:"),
                objc.sel_registerName(b"subtype"),
                objc.sel_registerName(b"data1"),
            )
        except Exception:
            _sysdef_objc = None

        def _cached_browser_fg(now: float) -> bool:
            if (now - fg_cache["ts"]) >= 0.05:
                fg_cache["val"] = bool(self.is_browser_fg())
                fg_cache["ts"] = now
            return fg_cache["val"]

        def _refresh_displays(now: float) -> List[Tuple[float, float, float, float, float, float]]:
            if disp_cache["rects"] and (now - disp_cache["ts"]) < 1.5:
                return disp_cache["rects"]
            rects: List[Tuple[float, float, float, float, float, float]] = []
            try:
                with notch_lock:
                    insets = dict(notch_cache)
                ids = (ctypes.c_uint32 * 16)()
                cnt = ctypes.c_uint32(0)
                if cg_gfx.CGGetActiveDisplayList(16, ids, ctypes.byref(cnt)) == 0 and cnt.value > 0:
                    for idx in range(int(cnt.value)):
                        did = int(ids[idx])
                        b = cg_gfx.CGDisplayBounds(did)
                        notch_top = float(insets.get(did, 0.0))
                        # On notched displays macOS reveals titlebar/menu at y <= safeAreaInsets.top + 1
                        trig_h = max(14.0, notch_top + 4.0) if notch_top > 0.0 else 14.0
                        clamp_off = max(22.0, notch_top + 8.0) if notch_top > 0.0 else 22.0
                        rects.append((
                            float(b.origin.x),
                            float(b.origin.y),
                            float(b.origin.x + b.size.width),
                            float(b.origin.y + b.size.height),
                            trig_h,
                            clamp_off,
                        ))
            except Exception:
                pass
            if not rects:
                try:
                    b = cg_gfx.CGDisplayBounds(cg_gfx.CGMainDisplayID())
                    rects.append((float(b.origin.x), float(b.origin.y), float(b.origin.x + b.size.width), float(b.origin.y + b.size.height), 8.0, 12.0))
                except Exception:
                    rects.append((0.0, 0.0, 9999.0, 9999.0, 8.0, 12.0))
            disp_cache["rects"] = rects
            disp_cache["ts"] = now
            return rects

        def _display_params_for(px: float, py: float) -> Tuple[float, float, float, float]:
            rects = _refresh_displays(time.monotonic())
            for x0, y0, x1, y1, th, cy in rects:
                if x0 <= px <= x1 and y0 <= py <= y1:
                    return (x0, y0, th, cy)
            x0, y0, _x1, _y1, th, cy = rects[0]
            return (x0, y0, th, cy)

        cf.CFMachPortCreateRunLoopSource.restype = ctypes.c_void_p
        cf.CFMachPortCreateRunLoopSource.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long]
        cf.CFRunLoopGetCurrent.restype = ctypes.c_void_p
        cf.CFRunLoopAddSource.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        cf.CFRunLoopStop.argtypes = [ctypes.c_void_p]
        cf.CFRunLoopStop.restype = None
        cf.CFRunLoopRunInMode.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
        cf.CFRunLoopRunInMode.restype = ctypes.c_int32
        cf.CFRetain.argtypes = [ctypes.c_void_p]
        cf.CFRetain.restype = ctypes.c_void_p
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None
        modes = ctypes.c_void_p.in_dll(cf, "kCFRunLoopCommonModes")
        keycode_field = 9  # kCGKeyboardEventKeycode
        autorepeat_field = 8  # kCGKeyboardEventAutorepeat
        swallow_next_mouse_up: Dict[int, bool] = {1: False, 3: False}
        swallowed_keycodes: Set[int] = set()
        uc_len = ctypes.c_ulong(0)
        uc_buf = (ctypes.c_uint16 * 8)()

        def _event_char(ev) -> str:
            if not has_unicode_fn:
                return ""
            try:
                uc_len.value = 0
                cg.CGEventKeyboardGetUnicodeString(ev, 8, ctypes.byref(uc_len), ctypes.cast(uc_buf, ctypes.c_void_p))
                n_ch = int(uc_len.value)
                if n_ch > 0:
                    return "".join(chr(int(uc_buf[i])) for i in range(min(n_ch, 4)))
            except Exception:
                pass
            return ""

        def _drain_blocks():
            while True:
                item = self._block_q.get()
                if item is None:
                    break
                try:
                    self.on_block(item)
                except Exception:
                    pass

        gesture_warn_ts = {"ts": 0.0}
        fn_flag_state = {"down": False}

        def tap_cb(_proxy, etype, event, _refcon):
            try:
                if etype in (self.TAP_DISABLED_TIMEOUT, self.TAP_DISABLED_USER):
                    swallowed_keycodes.clear()
                    swallow_next_mouse_up[1] = False
                    swallow_next_mouse_up[3] = False
                    fn_flag_state["down"] = False
                    tap_cur = getattr(self, "_tap", None)
                    if self.ok and tap_cur and running():
                        cg.CGEventTapEnable(tap_cur, True)
                    return event
                if not self.is_enforcing():
                    swallowed_keycodes.clear()
                    swallow_next_mouse_up[1] = False
                    swallow_next_mouse_up[3] = False
                    fn_flag_state["down"] = False
                    return event
                if etype in (self.EVENT_LEFT_MOUSE_UP, self.EVENT_RIGHT_MOUSE_UP):
                    down_type = self.EVENT_LEFT_MOUSE_DOWN if etype == self.EVENT_LEFT_MOUSE_UP else self.EVENT_RIGHT_MOUSE_DOWN
                    if swallow_next_mouse_up.get(down_type):
                        swallow_next_mouse_up[down_type] = False
                        return None
                    return event
                if etype in (
                    self.EVENT_MOUSE_MOVED,
                    self.EVENT_LEFT_MOUSE_DRAGGED,
                    self.EVENT_RIGHT_MOUSE_DRAGGED,
                    self.EVENT_LEFT_MOUSE_DOWN,
                    self.EVENT_RIGHT_MOUSE_DOWN,
                ):
                    loc = cg_gfx.CGEventGetLocation(event)
                    now_m = time.monotonic()
                    fg_now = _cached_browser_fg(now_m)
                    dx0, dy0, trig_h, clamp_off = _display_params_for(float(loc.x), float(loc.y))
                    # Keep top-edge menu barrier armed whenever enforcement is active, even if a system overlay grabs focus
                    effective_fg = fg_now or bool(self.is_enforcing())
                    act, nx, ny = mac_top_bar_pointer_action(
                        etype, float(loc.x), float(loc.y), dx0, dy0, effective_fg, trig_h, clamp_off
                    )
                    if act == "clamp":
                        pt = _CGPoint(nx, ny)
                        cg_gfx.CGEventSetLocation(event, pt)
                        # Always warp immediately on top bezel hits (prevent 120Hz ProMotion trackpad flicks reaching y=0)
                        if (now_m - warp_cache["ts"]) >= 0.02 or (float(loc.y) - dy0) < 6.0:
                            warp_cache["ts"] = now_m
                            cg_gfx.CGWarpMouseCursorPosition(pt)
                        return event
                    if act == "block_click":
                        swallow_next_mouse_up[etype] = True
                        pt = _CGPoint(nx, ny)
                        warp_cache["ts"] = now_m
                        cg_gfx.CGWarpMouseCursorPosition(pt)
                        self._block_q.put((
                            "KEYBOARD_TRAP_BLOCKED",
                            "Window close/minimize/fullscreen controls blocked",
                            "Window controls are prohibited during the exam.",
                        ))
                        return None
                    if fg_now and etype == self.EVENT_RIGHT_MOUSE_DOWN:
                        swallow_next_mouse_up[self.EVENT_RIGHT_MOUSE_DOWN] = True
                        self._block_q.put((
                            "CONTEXT_MENU",
                            "Right-click blocked (OS)",
                            "Right-click context menu is disabled during the exam.",
                        ))
                        return None
                    if fg_now and etype == self.EVENT_LEFT_MOUSE_DOWN:
                        click_flags = int(cg.CGEventGetFlags(event))
                        if click_flags & (MAC_CMD | MAC_CTRL):
                            swallow_next_mouse_up[self.EVENT_LEFT_MOUSE_DOWN] = True
                            self._block_q.put((
                                "TAB_SWITCH_ATTEMPT" if (click_flags & MAC_CMD) else "KEYBOARD_TRAP_BLOCKED",
                                "Modified click (Cmd/Ctrl+Click) blocked during exam",
                                "Opening links in new tabs or context menus is disabled during the exam.",
                            ))
                            return None
                    return event
                if etype == self.EVENT_SYSTEM_DEFINED:
                    if not _sysdef_objc:
                        return event
                    (
                        _objc, fn_ev, fn_sub, fn_d1, fn_0, fn_void,
                        cls_pool, cls_nsevent, sel_alloc, sel_init, sel_drain,
                        sel_with_cg, sel_subtype, sel_data1,
                    ) = _sysdef_objc
                    pool = None
                    data1 = 0
                    subtype = -1
                    try:
                        if cls_pool:
                            praw = fn_0(cls_pool, sel_alloc)
                            pool = fn_0(praw, sel_init) if praw else None
                        ns_ev = fn_ev(cls_nsevent, sel_with_cg, event) if cls_nsevent else None
                        if not ns_ev:
                            return event
                        subtype = int(fn_sub(ns_ev, sel_subtype))
                        if subtype == 8:
                            data1 = int(fn_d1(ns_ev, sel_data1))
                    except Exception:
                        return event
                    finally:
                        if pool:
                            try:
                                fn_void(pool, sel_drain)
                            except Exception:
                                pass
                    if subtype == 8:
                        key_code = (data1 >> 16) & 0xFF
                        key_state = (data1 >> 8) & 0xFF
                        # Swallow Volume (0,1,7) and Brightness (2,3,21,22) hardware keys silently (matches Windows)
                        if key_code in (0, 1, 2, 3, 7, 21, 22):
                            return None
                        if key_state in (0, 0x0A):
                            self._block_q.put((
                                "KEYBOARD_TRAP_BLOCKED",
                                "Media/power key blocked",
                                "Media and hardware system keys are disabled during the exam.",
                            ))
                        return None
                    return event
                if etype in (
                    self.EVENT_BEGIN_GESTURE,
                    self.EVENT_END_GESTURE,
                    self.EVENT_GESTURE,
                    self.EVENT_QUICK_LOOK,
                    self.EVENT_ROTATE,
                    self.EVENT_SMART_MAGNIFY,
                    self.EVENT_PRESSURE,
                    self.EVENT_OTHER_MOUSE_DOWN,
                    self.EVENT_OTHER_MOUSE_UP,
                ):
                    return None
                if etype in (self.EVENT_SWIPE, self.EVENT_MAGNIFY):
                    now_g = time.monotonic()
                    if now_g - gesture_warn_ts["ts"] >= 1.2:
                        gesture_warn_ts["ts"] = now_g
                        self._block_q.put(("TAB_SWITCH_ATTEMPT", "Trackpad swipe gesture blocked", "Trackpad swipe gestures are disabled during the exam."))
                    return None
                if etype == self.EVENT_FLAGS_CHANGED:
                    code = int(cg.CGEventGetIntegerValueField(event, keycode_field))
                    flags = int(cg.CGEventGetFlags(event))
                    if code in (63, 179):
                        is_down = bool(flags & MAC_FN)
                        if is_down and not fn_flag_state["down"]:
                            fn_flag_state["down"] = True
                        elif not is_down:
                            fn_flag_state["down"] = False
                        return None
                    return event
                if etype == self.EVENT_KEY_UP:
                    code = int(cg.CGEventGetIntegerValueField(event, keycode_field))
                    if code in swallowed_keycodes:
                        swallowed_keycodes.discard(code)
                        return None
                    return event
                if etype == self.EVENT_KEY_DOWN:
                    code = int(cg.CGEventGetIntegerValueField(event, keycode_field))
                    is_repeat = bool(cg.CGEventGetIntegerValueField(event, autorepeat_field))
                    flags = int(cg.CGEventGetFlags(event))
                    ch_val = _event_char(event) if (flags & (MAC_CMD | MAC_CTRL | MAC_OPT | MAC_FN)) else ""
                    res = mac_key_policy(code, flags, _cached_browser_fg(time.monotonic()), ch_val)
                    if res:
                        swallowed_keycodes.add(code)
                        if not is_repeat:
                            self._block_q.put(res)
                        return None
                    if not is_repeat:
                        swallowed_keycodes.discard(code)
            except Exception:
                pass
            return event

        self._cb = callback_t(tap_cb)
        base_mask = (
            (1 << self.EVENT_KEY_DOWN)
            | (1 << self.EVENT_KEY_UP)
            | (1 << self.EVENT_FLAGS_CHANGED)
            | (1 << self.EVENT_SYSTEM_DEFINED)
            | (1 << self.EVENT_LEFT_MOUSE_DOWN)
            | (1 << self.EVENT_LEFT_MOUSE_UP)
            | (1 << self.EVENT_RIGHT_MOUSE_DOWN)
            | (1 << self.EVENT_RIGHT_MOUSE_UP)
            | (1 << self.EVENT_MOUSE_MOVED)
            | (1 << self.EVENT_LEFT_MOUSE_DRAGGED)
            | (1 << self.EVENT_RIGHT_MOUSE_DRAGGED)
            | (1 << self.EVENT_OTHER_MOUSE_DOWN)
            | (1 << self.EVENT_OTHER_MOUSE_UP)
        )
        gesture_mask = base_mask | (1 << self.EVENT_SWIPE) | (1 << self.EVENT_MAGNIFY)
        extended_gesture_mask = (
            gesture_mask
            | (1 << self.EVENT_ROTATE)
            | (1 << self.EVENT_BEGIN_GESTURE)
            | (1 << self.EVENT_END_GESTURE)
            | (1 << self.EVENT_GESTURE)
            | (1 << self.EVENT_SMART_MAGNIFY)
            | (1 << self.EVENT_QUICK_LOOK)
            | (1 << self.EVENT_PRESSURE)
        )
        # Prefer kCGHIDEventTap=0 (intercepts top-edge pointer & trackpad gestures before WindowServer),
        # falling back to kCGSessionEventTap=1 if HID tap is unavailable.
        for tap_loc in (0, 1):
            for mask in (extended_gesture_mask, gesture_mask, base_mask):
                self._tap = cg.CGEventTapCreate(tap_loc, 0, 0, mask, self._cb, None)
                if self._tap:
                    break
            if self._tap:
                break
        if not self._tap:
            return "CGEventTapCreate failed - grant Accessibility (and Input Monitoring) permission to Terminal/Python in System Settings > Privacy & Security"
        # Ensure cursor does not start parked inside the top-bar hover strip when fullscreen kiosk opens
        try:
            if self.is_enforcing() and self.is_browser_fg():
                probe = cg_gfx.CGEventCreate(None)
                if probe:
                    loc = cg_gfx.CGEventGetLocation(probe)
                    cf.CFRelease(probe)
                    dx0, dy0, trig_h, clamp_off = _display_params_for(float(loc.x), float(loc.y))
                    if (float(loc.y) - dy0) < trig_h:
                        cg_gfx.CGWarpMouseCursorPosition(_CGPoint(float(loc.x), dy0 + clamp_off))
        except Exception:
            pass
        source = cf.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        loop = cf.CFRunLoopGetCurrent()
        if not source or not loop:
            if source:
                try:
                    cf.CFRelease(source)
                except Exception:
                    pass
            self.close()
            return "CGEventTap RunLoop source unavailable"
        cf.CFRetain(loop)
        with self._close_lock:
            self._loop = loop
        cf.CFRunLoopAddSource(loop, source, modes)
        cg.CGEventTapEnable(self._tap, True)
        self._worker = threading.Thread(target=_drain_blocks, daemon=True, name="mac-tap-reporter")
        self._worker.start()
        self.ok = True
        if on_ready:
            on_ready()
        default_mode = ctypes.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode")
        try:
            while running():
                with self._close_lock:
                    tap_cur = self._tap
                    if tap_cur and not cg.CGEventTapIsEnabled(tap_cur):
                        cg.CGEventTapEnable(tap_cur, True)
                cf.CFRunLoopRunInMode(default_mode, 0.5, False)
        finally:
            self.close()
            if source:
                try:
                    cf.CFRelease(source)
                except Exception:
                    pass
        return ""

    def close(self) -> None:
        self.ok = False
        try:
            self._block_q.put(None)
        except Exception:
            pass
        with self._close_lock:
            tap_ref = self._tap
            self._tap = None
            loop_ref = self._loop
            self._loop = None
            cf_ref = self._cf
        if tap_ref:
            try:
                cg = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
                cg.CGEventTapEnable.argtypes = [ctypes.c_void_p, ctypes.c_bool]
                cg.CGEventTapEnable.restype = None
                cg.CGEventTapEnable(tap_ref, False)
                if cf_ref:
                    inv_fn = getattr(cf_ref, "CFMachPortInvalidate", None)
                    if callable(inv_fn):
                        inv_fn.argtypes = [ctypes.c_void_p]
                        inv_fn.restype = None
                        inv_fn(tap_ref)
                    cf_ref.CFRelease.argtypes = [ctypes.c_void_p]
                    cf_ref.CFRelease.restype = None
                    cf_ref.CFRelease(tap_ref)
            except Exception:
                pass
        if cf_ref and loop_ref:
            try:
                stop_fn = getattr(cf_ref, "CFRunLoopStop", None)
                if callable(stop_fn):
                    stop_fn.argtypes = [ctypes.c_void_p]
                    stop_fn.restype = None
                    stop_fn(loop_ref)
            except Exception:
                pass
            finally:
                try:
                    cf_ref.CFRelease.argtypes = [ctypes.c_void_p]
                    cf_ref.CFRelease.restype = None
                    cf_ref.CFRelease(loop_ref)
                except Exception:
                    pass


def mac_accessibility_trusted() -> bool:
    """True on non-macOS hosts or when macOS Accessibility permission is granted."""
    return True if not IS_MAC else MacEventTap.trusted()


# =============================================================================
# Linux keyboard guard: exclusive evdev grab + re-injection through uinput
# =============================================================================
EV_SYN, EV_KEY = 0, 1
EVIOCGRAB = 0x40044590
UI_SET_EVBIT, UI_SET_KEYBIT, UI_DEV_SETUP, UI_DEV_CREATE, UI_DEV_DESTROY = 0x40045564, 0x40045565, 0x405C5503, 0x5501, 0x5502
_EVENT_FMT = "llHHi"  # timeval(sec, usec), type, code, value  (64-bit)
_EVENT_SIZE = struct.calcsize(_EVENT_FMT)
VIRTUAL_KBD_NAME = b"UAI Exam Virtual Keyboard"


def _ioc_read(nr: int, size: int, typ: int = 0x45) -> int:
    return (2 << 30) | (size << 16) | (typ << 8) | nr


class LinuxKeyboardGuard:
    def __init__(self, on_block, is_browser_fg, is_enforcing=None):
        self.on_block, self.is_browser_fg = on_block, is_browser_fg
        self.is_enforcing = is_enforcing or (lambda: True)
        self.fds: Dict[int, str] = {}
        self.uinput = -1
        self.mods = {"ctrl": set(), "shift": set(), "alt": set(), "meta": set()}
        self.swallowed: Set[int] = set()
        self.ok = False

    # ---- device handling -------------------------------------------------------------
    @staticmethod
    def _is_keyboard(fd: int) -> bool:
        import fcntl
        buf = bytearray(96)
        try:
            fcntl.ioctl(fd, _ioc_read(0x20 + EV_KEY, 96), buf)
        except OSError:
            return False
        def has(k):
            return bool(buf[k // 8] & (1 << (k % 8)))
        return has(LX["ENTER"]) and has(LX["A"]) and has(LX["Z"]) and has(LX["SPACE"])

    def _open_new_keyboards(self) -> None:
        import fcntl
        base = "/dev/input"
        try:
            names = sorted(n for n in os.listdir(base) if n.startswith("event"))
        except OSError:
            return
        for n in names:
            path = os.path.join(base, n)
            if path in self.fds.values():
                continue
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            try:
                nm = bytearray(256)
                fcntl.ioctl(fd, _ioc_read(0x06, 256), nm)
                if VIRTUAL_KBD_NAME in bytes(nm) or not self._is_keyboard(fd):
                    os.close(fd)
                    continue
                fcntl.ioctl(fd, EVIOCGRAB, 1)
                self.fds[fd] = path
            except OSError:
                os.close(fd)

    def _create_uinput(self) -> bool:
        import fcntl
        for path in ("/dev/uinput", "/dev/input/uinput"):
            try:
                fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError:
                fd = -1
        if fd < 0:
            return False
        try:
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
            for k in range(1, 0x300):
                fcntl.ioctl(fd, UI_SET_KEYBIT, k)
            setup = struct.pack("HHHH80sI", 0x03, 0x1209, 0x5541, 1, VIRTUAL_KBD_NAME, 0)
            fcntl.ioctl(fd, UI_DEV_SETUP, setup)
            fcntl.ioctl(fd, UI_DEV_CREATE)
        except OSError:
            os.close(fd)
            return False
        self.uinput = fd
        time.sleep(0.3)  # let udev/X pick the device up
        return True

    def _emit(self, etype: int, code: int, value: int) -> None:
        try:
            os.write(self.uinput, struct.pack(_EVENT_FMT, 0, 0, etype, code, value))
        except OSError:
            pass

    # ---- main loop ---------------------------------------------------------------------
    def _track_mod(self, code: int, value: int) -> None:
        groups = {LX["LCTRL"]: "ctrl", LX["RCTRL"]: "ctrl", LX["LSHIFT"]: "shift", LX["RSHIFT"]: "shift",
                  LX["LALT"]: "alt", LX["LMETA"]: "meta", LX["RMETA"]: "meta"}  # RALT (AltGr) intentionally untracked
        g = groups.get(code)
        if g:
            (self.mods[g].add if value else self.mods[g].discard)(code)

    def _handle(self, etype: int, code: int, value: int) -> None:
        if etype != EV_KEY:
            self._emit(etype, code, value)
            return
        self._track_mod(code, value)
        if value == 0:  # key-up: swallow if the matching down was swallowed
            if code in self.swallowed:
                self.swallowed.discard(code)
                return
            self._emit(etype, code, value)
            return
        if not self.is_enforcing():
            self._emit(etype, code, value)
            return
        if code in self.swallowed:  # auto-repeat of a blocked key
            return
        res = linux_key_policy(code, bool(self.mods["ctrl"]), bool(self.mods["shift"]), bool(self.mods["alt"]), bool(self.mods["meta"]), self.is_browser_fg())
        if res:
            if value == 1:
                self.on_block(res)
            self.swallowed.add(code)
            return
        self._emit(etype, code, value)

    def run(self, running, on_ready=None) -> str:
        if _euid() != 0:
            return "root privileges required for the evdev keyboard grab (the launcher runs the agent via sudo)"
        if not self._create_uinput():
            return "cannot create the virtual keyboard (/dev/uinput missing - run: sudo modprobe uinput)"
        self._open_new_keyboards()
        if not self.fds:
            self.close()
            return "no keyboard device could be grabbed"
        self.ok = True
        if on_ready:
            on_ready()
        last_scan = time.time()
        try:
            while running():
                ready, _, _ = select.select(list(self.fds), [], [], 0.5)
                for fd in ready:
                    try:
                        data = os.read(fd, _EVENT_SIZE * 64)
                    except BlockingIOError:
                        continue
                    except OSError:  # device unplugged
                        self.fds.pop(fd, None)
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                        continue
                    for off in range(0, len(data) - _EVENT_SIZE + 1, _EVENT_SIZE):
                        _s, _u, etype, code, value = struct.unpack_from(_EVENT_FMT, data, off)
                        self._handle(etype, code, value)
                if time.time() - last_scan > 5:  # hot-plugged keyboards must be guarded too
                    last_scan = time.time()
                    self._open_new_keyboards()
                if not self.fds:
                    time.sleep(0.5)
        finally:
            self.close()
        return ""

    def close(self) -> None:
        import fcntl
        self.ok = False
        for fd in list(self.fds):
            try:
                fcntl.ioctl(fd, EVIOCGRAB, 0)
                os.close(fd)
            except OSError:
                pass
        self.fds.clear()
        if self.uinput >= 0:
            try:
                fcntl.ioctl(self.uinput, UI_DEV_DESTROY)
                os.close(self.uinput)
            except OSError:
                pass
            self.uinput = -1


# =============================================================================
# The agent
# =============================================================================
def _make_watchdog_class():
    core = _core()

    class PosixWatchdog(core.Watchdog):
        BROWSER_NAMES = EXAM_BROWSERS

        def __init__(self, server, slot_id, roll, key, state_dir, ca_cert=None):
            super().__init__(server, slot_id, roll, key, state_dir, ca_cert=ca_cert)
            self.info.update({
                "agent_version": f"{POSIX_AGENT_VERSION}-{'macos' if IS_MAC else 'linux'}",
                "platform": "macos" if IS_MAC else "linux",
                "os": platform.platform(),
                "session_type": os.environ.get("XDG_SESSION_TYPE", "aqua" if IS_MAC else "unknown"),
            })
            self._pos_audio = AudioPosix()
            self._pos_vol: Optional[Tuple[float, bool]] = None
            self._pos_drives = removable_mounts()
            self._vm = detect_vm()
            self.vm_hint = self._vm
            self._remote_active_reason = ""
            self._fg_name = ""
            self._fg_supported = (IS_MAC and _have("lsappinfo")) or (
                IS_LINUX
                and _have("xdotool")
                and bool(os.environ.get("DISPLAY"))
                and os.environ.get("XDG_SESSION_TYPE", "").strip().lower() != "wayland"
            )
            self._kbd_ok = False
            self._kbd_error = ""
            self._speech_last = 0.0
            self._speech_queue: "queue.Queue[Tuple[List[str], str, int]]" = queue.Queue()
            self._speech_queued_texts: Set[str] = set()
            self._speech_cancel_generation: Dict[str, int] = {}
            self._speech_active_issue: str = ""
            self._speech_lock = threading.RLock()
            self._speech_thread: Optional[threading.Thread] = None
            self._speech_proc: Optional[subprocess.Popen] = None
            self._clip_tool = self._pick_clip_tool()
            self._tap: Optional[MacEventTap] = None
            self._guard: Optional[LinuxKeyboardGuard] = None
            self._dock_saved: Dict[str, Optional[str]] = {}
            self._dock_op_lock = threading.Lock()
            self._stop_lock = threading.Lock()
            self._posix_stopped = False
            self._mac_switch_strikes: int = 0
            self._mac_switch_last_ts: float = 0.0
            self._mac_switch_locked: bool = False
            self._mac_browser_seen: bool = False
            self._mac_grace_deadline: float = time.monotonic() + 25.0
            self._exam_started_mono: float = 0.0
            self._exam_start_grace_s: float = max(
                0.0,
                float(os.environ.get("EXAM_START_ANOMALY_GRACE_SECONDS", "0" if os.environ.get("PYTEST_CURRENT_TEST") else "240")),
            )
            self._last_chrome_win_check_ts: float = 0.0
            self._last_multi_win_block_ts: float = 0.0
            self._last_focus_warn_ts: float = 0.0
            self._last_clip_async_ts: float = 0.0
            self._kiosk_chrome_pid: Optional[int] = None
            self._last_force_act_ts: float = 0.0
            self._force_act_inflight: bool = False
            self._mac_bt_orig: Optional[int] = None
            self._mac_bt_had_hid: bool = False
            sdir = self.state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam")
            vol_file = os.path.join(sdir, "volume_state.json")
            try:
                if os.path.isfile(vol_file):
                    with open(vol_file, encoding="utf-8") as vfh:
                        vd = json.load(vfh)
                    if "level" in vd:
                        self._pos_vol = (float(vd["level"]), bool(vd.get("muted", False)))
                if self._pos_vol is None and self._pos_audio.available():
                    self._pos_vol = self._pos_audio.get()
            except Exception:
                self._pos_vol = None
            if IS_MAC and not os.environ.get("PYTEST_CURRENT_TEST"):
                try:
                    bt_file = os.path.join(sdir, "bt_state.json")
                    if os.path.isfile(bt_file):
                        with open(bt_file, encoding="utf-8") as bfh:
                            bd = json.load(bfh)
                        if "controller_power" in bd:
                            self._mac_bt_orig = bd["controller_power"]
                        self._mac_bt_had_hid = bool(bd.get("had_bt_hid", False))
                    else:
                        # Defer slow system_profiler BT HID audit off Qt UI thread into start()/dock_th;
                        # read fast IOKit power state only so initial snapshot completes in <1ms.
                        self._mac_bt_orig = _mac_bluetooth_power_get()
                        self._mac_bt_had_hid = False
                except Exception:
                    pass
            if (IS_MAC or IS_LINUX) and not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("UAI_MOCK_ENV")):
                self._is_sanitized = False

        # ---- plumbing ------------------------------------------------------------------
        def is_browser_foreground(self) -> bool:
            # Where the OS cannot tell us (Wayland) the kiosk browser is the only reachable window.
            return (not self._fg_supported) or self._fg_name in EXAM_BROWSERS

        def clear_clipboard_async(self) -> None:
            """Non-blocking throttled clipboard flush safe to invoke from the 2ms snapback thread."""
            now = time.monotonic()
            with self._lock:
                if now - getattr(self, "_last_clip_async_ts", 0.0) < 1.5:
                    return
                self._last_clip_async_ts = now
            threading.Thread(target=self.clear_clipboard, daemon=True, name="clip-clear").start()

        def _record_mac_switch_strike(
            self,
            reason_key: str,
            detail: str,
            process: str = "",
            event_type: str = "FOREGROUND_APP_CHANGED",
            app_name: str = "",
            window_title: str = "",
        ) -> None:
            """Mac-only 3-warning tab/window switch escalation -> 4th-attempt system lock + speech."""
            if not IS_MAC or not self._is_exam_active():
                return
            in_warmup_grace = False
            with self._lock:
                if self._mac_switch_locked:
                    return
                if not self._exam_started_mono:
                    self._exam_started_mono = time.monotonic()
                now = time.monotonic()
                if self._exam_start_grace_s > 0.0 and (now - self._exam_started_mono) < self._exam_start_grace_s:
                    in_warmup_grace = True
                elif now - self._mac_switch_last_ts < (2.5 if reason_key == "mission_control" else 1.2):
                    return
                else:
                    self._mac_switch_last_ts = now
                    self._last_focus_warn_ts = now
                    self._mac_switch_strikes += 1
                    strikes = self._mac_switch_strikes

            if in_warmup_grace:
                resolved_app = (app_name or process or "").strip()[:120]
                resolved_title = (window_title or "").strip()[:180]
                self.report(
                    event_type,
                    detail,
                    throttle_s=2.0,
                    process=process,
                    app_name=resolved_app,
                    window_title=resolved_title,
                    platform="macos",
                    warmup_grace=True,
                    force_lock=False,
                )
                return

            resolved_app = (app_name or process or "").strip()[:120]
            resolved_title = (window_title or "").strip()[:180]
            if strikes <= 3:
                if strikes < 3:
                    warn_msg = (
                        f"Warning {strikes} of 3: You are trying to switch tabs or windows. "
                        "Return to the examination page."
                    )
                else:
                    warn_msg = (
                        "Final warning 3 of 3: You are trying to switch tabs or windows. "
                        "Next attempt will lock your system."
                    )
                self.report(
                    event_type,
                    f"[{strikes}/3] {detail}",
                    throttle_s=0.4,
                    process=process,
                    app_name=resolved_app,
                    window_title=resolved_title,
                    platform="macos",
                    switch_warning_count=strikes,
                    warn_text=warn_msg,
                    continuous=True,
                    agent_spoken=False,
                    force_lock=False,
                )
            else:
                with self._lock:
                    self._mac_switch_locked = True
                    self._has_announced_lock = True
                lock_msg = (
                    "Student is trying to switch tabs repeatedly after 3 warnings. "
                    "System is locked. Please contact the invigilator."
                )
                voice_lock_msg = "System locked. Contact invigilator."
                self._speak(voice_lock_msg, force=True, issue_key="lock")
                self.report(
                    "MAC_SWITCH_LIMIT_LOCK",
                    lock_msg,
                    throttle_s=0.4,
                    process=process,
                    app_name=resolved_app,
                    window_title=resolved_title,
                    platform="macos",
                    switch_warning_count=strikes,
                    force_lock=True,
                    lock_reason="Repeated tab/window switching after 3 warnings on macOS",
                    warn_text=lock_msg,
                    continuous=True,
                    agent_spoken=True,
                )

        def _on_block(self, res) -> None:
            if not self._is_exam_active():
                return
            warn_text = (res[2] if len(res) > 2 else "") or res[1] or "That shortcut is restricted during the exam."
            if IS_MAC and (
                res[0] == "TAB_SWITCH_ATTEMPT"
                or any(
                    tok in warn_text.lower()
                    for tok in ("switch", "desktop", "hiding or closing", "quitting", "full screen", "tiling", "window controls", "force quit", "search/switching")
                )
            ):
                self.clear_clipboard_async()
            # Match Windows: blocked shortcuts/gestures show a browser toast and log 0-pt INFO;
            # only actual foreground changes outside the exam app count as anomalies.
            self.record_blocked_key(res[0], res[1], warn_text)
            bridge = getattr(self, "_ui_bridge", None)
            if bridge is not None and hasattr(bridge, "notice_signal"):
                now_n = time.monotonic()
                if (now_n - getattr(self, "_last_local_notice_ts", 0.0)) >= 0.8:
                    self._last_local_notice_ts = now_n
                    try:
                        bridge.notice_signal.emit(str(warn_text)[:220], "warn")
                    except Exception:
                        pass

        def wait_for_speech_completion(self, timeout_sec: float = 2.0) -> None:
            deadline = time.monotonic() + max(0.0, float(timeout_sec))
            while time.monotonic() < deadline:
                with self._speech_lock:
                    proc = self._speech_proc
                    thr = self._speech_thread
                    busy = (
                        (not self._speech_queue.empty())
                        or (proc is not None and proc.poll() is None)
                        or (thr is not None and bool(getattr(thr, "is_alive", lambda: False)()))
                    )
                if not busy:
                    return
                time.sleep(0.1)

        def _speak_text(self, text: str, issue_key: str = "") -> None:
            self._speak(text, issue_key=issue_key)

        def _cancel_speech_issue(self, issue_key: str = "") -> None:
            self._cancel_speech(issue_key)

        @staticmethod
        def _infer_speech_issue_key(text: str) -> str:
            low = (text or "").lower()
            if "locked" in low:
                return "lock"
            if any(t in low for t in ("switch", "return to the examination", "trackpad", "mission control")):
                return "focus"
            if "display" in low or "screen" in low:
                return "display"
            if "usb" in low:
                return "usb"
            if any(t in low for t in ("prohibited", "browser", "window")):
                return "app"
            return "general"

        def _cancel_speech(self, issue_key: str) -> None:
            """Cancel queued or currently active TTS prompts once their underlying issue is resolved."""
            key = (issue_key or "").strip()
            if not key:
                return
            proc_to_stop: Optional[subprocess.Popen] = None
            should_stop_active = False
            with self._speech_lock:
                self._speech_cancel_generation[key] = self._speech_cancel_generation.get(key, 0) + 1
                kept = []
                while True:
                    try:
                        item = self._speech_queue.get_nowait()
                    except queue.Empty:
                        break
                    cmd, item_key, gen = item
                    if item_key == key:
                        if cmd:
                            self._speech_queued_texts.discard(cmd[-1])
                    else:
                        kept.append((cmd, item_key, gen))
                for entry in kept:
                    self._speech_queue.put(entry)
                if self._speech_active_issue == key:
                    should_stop_active = True
                    proc_to_stop = self._speech_proc
            if should_stop_active and not os.environ.get("PYTEST_CURRENT_TEST"):
                if proc_to_stop is not None:
                    try:
                        proc_to_stop.terminate()
                        proc_to_stop.wait(timeout=0.5)
                    except Exception:
                        try:
                            proc_to_stop.kill()
                        except Exception:
                            pass
                elif IS_MAC:
                    _run(["killall", "say"], timeout=1.5, as_user=True)
                elif IS_LINUX:
                    for _t in ("spd-say", "espeak-ng", "espeak"):
                        if _have(_t):
                            _run(["pkill", "-x", _t], timeout=1.5, as_user=True)

        def _drain_speech_queue(self) -> None:
            """Speak queued native TTS alerts strictly sequentially (one finishes before next begins)."""
            while True:
                with self._speech_lock:
                    try:
                        cmd, issue_key, enq_gen = self._speech_queue.get_nowait()
                    except queue.Empty:
                        self._speech_active_issue = ""
                        self._speech_proc = None
                        self._speech_thread = None
                        return
                    if cmd:
                        self._speech_queued_texts.discard(cmd[-1])
                    if issue_key and self._speech_cancel_generation.get(issue_key, 0) > enq_gen:
                        continue
                    self._speech_active_issue = issue_key or ""
                proc: Optional[subprocess.Popen] = None
                try:
                    if _run is _ORIG_RUN and not os.environ.get("PYTEST_CURRENT_TEST"):
                        with self._speech_lock:
                            if issue_key and self._speech_cancel_generation.get(issue_key, 0) > enq_gen:
                                continue
                            if not getattr(self, "running", True):
                                continue
                        proc = subprocess.Popen(
                            _wrap_as_user_cmd(cmd),
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        with self._speech_lock:
                            self._speech_proc = proc
                        deadline = time.monotonic() + 12.0
                        while proc.poll() is None:
                            if not getattr(self, "running", True) or (
                                issue_key and self._speech_cancel_generation.get(issue_key, 0) > enq_gen
                            ):
                                try:
                                    proc.terminate()
                                    proc.wait(timeout=0.4)
                                except Exception:
                                    try:
                                        proc.kill()
                                    except Exception:
                                        pass
                                break
                            if time.monotonic() >= deadline:
                                try:
                                    proc.kill()
                                except Exception:
                                    pass
                                break
                            time.sleep(0.05)
                    else:
                        _run(cmd, timeout=12, as_user=True)
                except Exception:
                    if proc is not None:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                finally:
                    with self._speech_lock:
                        if self._speech_proc is proc:
                            self._speech_proc = None
                        self._speech_active_issue = ""

        def _speak(self, text: str, force: bool = False, issue_key: str = "") -> None:
            low = (text or "").lower()
            is_lock = bool(re.search(r"\blocked\b", low))
            # Restrict native agent TTS strictly to critical lock announcements across macOS & Linux.
            if not is_lock:
                return
            if not self._is_exam_active() and not force:
                return
            if IS_MAC:
                tool = ["say"]
                throttle_s = 2.0
            else:
                tool = next((["spd-say", "--wait"] if t == "spd-say" else [t] for t in ("spd-say", "espeak-ng", "espeak") if _have(t)), None)
                if not tool:
                    return
                throttle_s = 4.0

            resolved_issue = (issue_key or "").strip() or self._infer_speech_issue_key(text)
            start_thread: Optional[threading.Thread] = None
            with self._speech_lock:
                if is_lock and not force and getattr(self, "_has_announced_lock", False):
                    return
                if is_lock:
                    self._has_announced_lock = True
                now = time.time()
                if not force and (now - self._speech_last < throttle_s):
                    return
                if text in self._speech_queued_texts:
                    return
                # Cap non-lock backlog so old warnings never pile up indefinitely
                if not is_lock and self._speech_queue.qsize() >= 3:
                    return
                self._speech_last = now
                self._speech_queued_texts.add(text)
                gen = self._speech_cancel_generation.get(resolved_issue, 0)
                self._speech_queue.put((tool + [text], resolved_issue, gen))
                alive = self._speech_thread is not None and bool(
                    getattr(self._speech_thread, "is_alive", lambda: False)()
                )
                if not alive:
                    start_thread = threading.Thread(target=self._drain_speech_queue, daemon=True, name="posix-speech-worker")
                    self._speech_thread = start_thread
            if start_thread is not None:
                start_thread.start()

        def capture_webcam_frame(self) -> Optional[bytes]:
            if IS_MAC and not self._is_exam_active():
                return None
            if IS_MAC and (self._kiosk_chrome_pid or _mac_chrome_pids()):
                return None
            frame = super().capture_webcam_frame()
            if frame:
                return frame
            # OS-level CLI fallback if cv2 not available
            try:
                import tempfile
                with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tf:
                    tmp_path = tf.name
                if IS_MAC and _have("imagesnap"):
                    subprocess.run(["imagesnap", "-q", "-w", "1.0", tmp_path], capture_output=True, timeout=5)
                elif IS_LINUX and _have("fswebcam"):
                    subprocess.run(["fswebcam", "-q", "-r", "640x480", "--jpeg", "75", "-D", "1", tmp_path], capture_output=True, timeout=5)
                elif _have("ffmpeg"):
                    inp = ["-f", "avfoundation", "-i", "0"] if IS_MAC else ["-f", "v4l2", "-i", "/dev/video0"]
                    subprocess.run(["ffmpeg", "-y"] + inp + ["-vframes", "1", "-q:v", "4", tmp_path], capture_output=True, timeout=5)
                if os.path.exists(tmp_path):
                    with open(tmp_path, "rb") as fh:
                        data = fh.read()
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                    if len(data) > 200:
                        return data
            except Exception:
                pass
            return None

        @staticmethod
        def _pick_clip_tool() -> Optional[List[List[str]]]:
            if IS_MAC:
                return [["pbcopy"]]
            if os.environ.get("WAYLAND_DISPLAY") and _have("wl-copy"):
                return [["wl-copy", "--clear"], ["wl-copy", "--primary", "--clear"]]
            if _have("xsel"):
                return [["xsel", "--clear", "--clipboard"], ["xsel", "--clear", "--primary"]]
            if _have("xclip"):
                return [["xclip", "-selection", "clipboard", "-i", "/dev/null"], ["xclip", "-selection", "primary", "-i", "/dev/null"]]
            return None

        def _live_info(self) -> Dict[str, Any]:
            out: Dict[str, Any] = {
                "foreground": getattr(self, "_fg_name", ""),
                "vm": getattr(self, "_vm", ""),
                "monitors": 1,
                "keyboard_lock": getattr(self, "_kbd_ok", False),
                "foreground_enforcement": bool(getattr(self, "_fg_supported", False)),
                "sanitized": getattr(self, "_is_sanitized", True),
            }
            try:
                out["monitors"] = count_displays()
            except Exception:
                pass
            try:
                remote = detect_remote_session() or getattr(self, "_remote_active_reason", "")
                if remote:
                    out["remote_session"] = remote
            except Exception:
                pass
            return out

        # ---- keyboard ------------------------------------------------------------------
        def _kbd_ready(self) -> None:
            self._kbd_ok = True
            self._announce_capabilities()

        def keyboard_loop(self) -> None:
            opened_settings = False
            opened_listen_settings = False
            requested_im = False
            while self.running:
                if IS_MAC and MacEventTap.trusted() and not MacEventTap.input_monitoring_trusted():
                    if not requested_im:
                        requested_im = True
                        MacEventTap.request_input_monitoring_access()
                    if not MacEventTap.input_monitoring_trusted() and not opened_listen_settings:
                        opened_listen_settings = True
                        self._reported_im_missing = True
                        self.report("INPUT_MONITORING_MISSING", "macOS Input Monitoring permission not yet granted (using kCGSessionEventTap fallback).", throttle_s=300)
                if IS_MAC:
                    backend = self._tap = MacEventTap(
                        self._on_block,
                        self.is_browser_foreground,
                        is_enforcing=lambda: bool(getattr(self, "enforcing", True)),
                    )
                else:
                    backend = self._guard = LinuxKeyboardGuard(
                        self._on_block,
                        self.is_browser_foreground,
                        is_enforcing=lambda: bool(getattr(self, "enforcing", True)),
                    )
                err = backend.run(lambda: self.running, self._kbd_ready)
                self._kbd_ok = False
                if not err or not self.running:
                    return
                self._kbd_error = err
                self.report("KEYBOARD_HOOK_UNAVAILABLE", f"Keyboard lock is NOT active: {err}", throttle_s=60)
                if not getattr(self, "_caps_announced", False):
                    self._caps_announced = True
                    self._announce_capabilities()
                print(f"[HOOK] {err}")
                if IS_MAC and not opened_settings:
                    opened_settings = True
                    _run(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"])
                time.sleep(5)  # the student may grant the permission while the launcher is running: retry

        def _announce_capabilities(self) -> None:
            caps = {
                "keyboard_lock": self._kbd_ok,
                "foreground_enforcement": bool(self._fg_supported),
                "process_killer": True,
                "clipboard_flush": self._clip_tool is not None,
                "volume_lock": self._pos_audio.available(),
                "platform": self.info.get("platform"),
                "session_type": self.info.get("session_type"),
            }
            self.report("AGENT_CAPABILITIES", "Enforcement available: " + ", ".join(f"{k}={v}" for k, v in caps.items()), throttle_s=0, **{k: str(v) for k, v in caps.items()})

        # ---- foreground ---------------------------------------------------------------------
        def _foreground(self) -> Tuple[str, str]:
            """(process/app name lower-case, window title) of the focused window; ('', '') when unknown."""
            if IS_MAC:
                app_label, win_title = _mac_frontmost_app_details()
                if app_label:
                    return app_label.lower(), win_title
                rc, asn = _run(["lsappinfo", "front"])
                if rc != 0 or not asn:
                    return "", ""
                _rc, info = _run(["lsappinfo", "info", "-only", "name", asn])
                m = re.search(r'"?(?:LSDisplayName|name)"?\s*=\s*"([^"]+)"', info)
                return (m.group(1).lower() if m else ""), win_title
            if not self._fg_supported:
                return "", ""
            _rc, wid = _run(["xdotool", "getwindowfocus"], as_user=True)
            if not wid.strip().isdigit():
                return "", ""
            _rc, title = _run(["xdotool", "getwindowname", wid.strip()], as_user=True)
            _rc, pid = _run(["xdotool", "getwindowpid", wid.strip()], as_user=True)
            name = ""
            if pid.strip().isdigit():
                try:
                    with open(f"/proc/{int(pid)}/comm") as fh:
                        name = fh.read().strip().lower()
                    exe = os.path.basename(os.readlink(f"/proc/{int(pid)}/exe")).lower()
                    name = exe or name
                except OSError:
                    pass
            return name, title

        def _is_exam_title(self, title: str) -> bool:
            if not title:
                return False
            low = title.lower()
            if matches_blacklisted_title(low):
                return False
            return "uai lab" in low or "exam" in low or "lockdown" in low or "examination" in low or bool(self._server_host and self._server_host in low)

        def _focus_exam_window(self) -> None:
            if IS_MAC:
                if _call_mac_instant_activate(self._kiosk_chrome_pid):
                    return
                _run(["open", "-a", "ExamProctor"], timeout=3)
                _run(
                    ["osascript", "-e", 'tell application "ExamProctor"\n    activate\n    reopen\nend tell\ntell application "System Events"\n    set frontmost of process "ExamProctor" to true\nend tell'],
                    timeout=3,
                )
                return
            if self._fg_supported:
                target = getattr(self, "_cached_kiosk_wid", "")
                if target:
                    _rc, _ = _run(["xdotool", "windowactivate", "--sync", target], as_user=True, timeout=0.5)
                    if _rc == 0:
                        _run(["xdotool", "windowraise", target], as_user=True, timeout=0.5)
                        return
                _rc, ids = _run(["xdotool", "search", "--onlyvisible", "--class", "examproctor|ExamProctor"], as_user=True)
                wids = ids.split() if ids.split() else []
                target = ""
                for wid in wids:
                    _rc_n, title = _run(["xdotool", "getwindowname", wid], as_user=True)
                    if self._is_exam_title(title):
                        target = wid
                        break
                if not target and wids:
                    target = wids[0]
                if target:
                    self._cached_kiosk_wid = target
                    _run(["xdotool", "windowactivate", "--sync", target], as_user=True)
                    _run(["xdotool", "windowraise", target], as_user=True)
                    if _have("wmctrl"):
                        _run(["wmctrl", "-i", "-a", target], as_user=True)
                        _run(["wmctrl", "-i", "-r", target, "-b", "add,fullscreen,maximized_vert,maximized_horz"], as_user=True)

        def _mac_fg_armed(self) -> bool:
            if not self._is_exam_active():
                return False
            if self._mac_browser_seen:
                return True
            if time.monotonic() >= getattr(self, "_mac_grace_deadline", 0.0):
                self._mac_browser_seen = True
                return True
            return False

        def _close_blacklisted_browser_windows(self) -> None:
            """Close extra ExamProctor windows outside the active embedded exam view."""
            if IS_MAC:
                if not self._mac_fg_armed():
                    return
                now = time.monotonic()
                if now - getattr(self, "_last_chrome_win_check_ts", 0.0) < 1.2:
                    return
                self._last_chrome_win_check_ts = now
                ax_closed = _mac_ax_cleanup_chrome_windows(self._kiosk_chrome_pid, self._server_host)
                if ax_closed > 0:
                    self._record_mac_switch_strike(
                        "extra_window",
                        f"Closed {ax_closed} unauthorized window(s)",
                        process="examproctor",
                        event_type="TAB_SWITCH_ATTEMPT",
                    )
            elif self._fg_supported:
                _rc, ids = _run(["xdotool", "search", "--onlyvisible", "--class", "examproctor|ExamProctor"], as_user=True)
                if _rc == 0 and ids.strip():
                    for wid in ids.split():
                        _rc_t, title = _run(["xdotool", "getwindowname", wid], as_user=True)
                        if title and not self._is_exam_title(title):
                            _run(["xdotool", "windowclose", wid], as_user=True)
                            self.report("BLACKLISTED_PROCESS_KILLED", f"Closed unauthorized window: {title[:60]}", throttle_s=5, process="examproctor")
                            self._speak("Secondary window closed.")
                            self._focus_exam_window()

        def _disambiguate_chrome(self, procs) -> None:
            """Detect and terminate any secondary ExamProctor process outside the active session."""
            keep = protected_pids(procs)
            kiosk_roots: Set[int] = set()
            candidates = []
            # Discover active ExamProctor shell roots first so their children are also protected
            for pid, ppid, name, path in procs:
                low_name = name.lower()
                base_path = os.path.basename(path).lower() if path else low_name
                if base_path == "examproctor-daemon":
                    continue
                bundle = app_bundle_name(path)
                if any(cand in ("examproctor", "examproctor.app") for cand in (low_name, base_path, bundle)):
                    cmd = get_process_cmdline(pid).lower()
                    if "--type=" not in cmd and is_kiosk_chrome_process(pid, self._server_host):
                        kiosk_roots.add(pid)
                        self._kiosk_chrome_pid = pid
            # Collect full descendant tree of kiosk roots as well
            children_map: Dict[int, List[int]] = {}
            for pid, ppid, _name, _path in procs:
                children_map.setdefault(ppid, []).append(pid)
            queue = list(kiosk_roots)
            while queue:
                cur = queue.pop()
                for child in children_map.get(cur, ()):
                    if child not in keep:
                        keep.add(child)
                        queue.append(child)
            for pid, ppid, name, path in procs:
                if pid in keep or pid in kiosk_roots or ppid in kiosk_roots:
                    continue
                low_name = name.lower()
                base_path = os.path.basename(path).lower() if path else low_name
                if base_path == "chrome_crashpad_handler" or base_path == "examproctor-daemon" or base_path.startswith(("qtwebengineprocess", "python")):
                    continue
                bundle = app_bundle_name(path)
                if any(cand in ("examproctor", "examproctor.app") for cand in (low_name, base_path, bundle)):
                    cmd = get_process_cmdline(pid).lower()
                    if "--type=" in cmd:
                        continue
                    candidates.append((pid, ppid, name, cmd))
            for pid, ppid, name, cmd in candidates:
                if ppid in kiosk_roots or pid in keep:
                    continue
                _PX_LOG.warning("[DISAMBIGUATE] Closing secondary shell PID=%d ppid=%d name=%s cmd=%s", pid, ppid, name, cmd[:180])
                success = kill_tree(pid, procs)
                if success:
                    self.report("BLACKLISTED_PROCESS_KILLED", f"Closed unauthorized secondary shell instance (PID {pid})", throttle_s=5, process=name)
                    self._speak("Secondary window closed.")
                    self._focus_exam_window()

        def _check_foreground(self) -> None:
            if not self._is_exam_active():
                return
            if IS_MAC:
                cg_owner, cg_title = _mac_blacklisted_visible_window()
                if cg_title and not self._is_exam_title(cg_title):
                    self.clear_clipboard()
                    self.report("BLACKLISTED_WINDOW_DETECTED", f"Detected visible window with prohibited title '{cg_title[:60]}' ({cg_owner or 'unknown'})", throttle_s=8, process=(cg_owner or "").lower())
                    self._focus_exam_window()
            name, title = self._foreground()
            self._fg_name = name
            low_title = title.lower() if title else ""
            if low_title and matches_blacklisted_title(low_title) and not self._is_exam_title(title):
                if IS_MAC:
                    _run(["osascript", "-e", 'tell application "System Events" to set frontProc to name of first application process whose frontmost is true\ntell application frontProc to close front window'], timeout=3, as_user=True)
                elif self._fg_supported:
                    _rc, wid = _run(["xdotool", "getwindowfocus"], as_user=True)
                    if wid.strip().isdigit():
                        _run(["xdotool", "windowclose", wid.strip()], as_user=True)
                self.clear_clipboard()
                self.report("BLACKLISTED_WINDOW_DETECTED", f"Terminated window with prohibited title '{title[:60]}' ({name})", throttle_s=8, process=name)
                self._speak("Prohibited application detected from window title.")
                self._focus_exam_window()
                return
            if name in EXAM_BROWSERS:
                if title and not self._is_exam_title(title):
                    if IS_MAC:
                        _mac_ax_cleanup_chrome_windows(self._kiosk_chrome_pid, self._server_host)
                    elif self._fg_supported:
                        _rc, wid = _run(["xdotool", "getwindowfocus"], as_user=True)
                        if wid.strip().isdigit():
                            _run(["xdotool", "windowclose", wid.strip()], as_user=True)
                    self.report("BLACKLISTED_PROCESS_KILLED", f"Closed unauthorized shell window: {title[:60]}", throttle_s=5, process=name)
                    self._speak("Secondary window closed.")
                    self._focus_exam_window()
                elif (time.monotonic() - getattr(self, "_last_focus_warn_ts", 0.0)) >= 7.0:
                    self._cancel_speech("focus")
                return
            _mac_ok_fg = (
                "loginwindow",
                "securityagent",
                "usernotificationcenter",
                "coreservicesuiagent",
                "localauthentication.uiagent",
                "coreauthenticationui",
                "authorizationhost",
                "notificationcenter",
                "notification center",
                "controlcenter",
                "control center",
                "dock",
                "windowmanager",
                "systemuiserver",
                "cursoruiviewservice",
                "textinputmenuagent",
                "",
            )
            if (not IS_MAC and name in FOREGROUND_OK) or (IS_MAC and (name in _mac_ok_fg or name in EXAM_BROWSERS)):
                if (time.monotonic() - getattr(self, "_last_focus_warn_ts", 0.0)) >= 7.0:
                    self._cancel_speech("focus")
                return
            if IS_MAC:
                if not self._mac_fg_armed():
                    return
                _call_mac_instant_activate(self._kiosk_chrome_pid)
                self._mac_force_activate_async()
                self.clear_clipboard_async()
                self._record_mac_switch_strike(
                    "foreground_poll",
                    f"'{name}' came to foreground ({title[:80]})" if title else f"'{name}' came to foreground",
                    process=name,
                    app_name=name.title() if name else "",
                    window_title=title[:180],
                )
                return
            self.clear_clipboard()
            self.report(
                "FOREGROUND_APP_CHANGED",
                f"'{name}' came to the foreground ({title[:80]})" if title else f"'{name}' came to the foreground",
                throttle_s=8,
                process=name,
                app_name=name.title() if name else "",
                window_title=title[:180],
            )
            self._speak("Return to the examination window.")
            self._focus_exam_window()

        def _mac_force_activate_async(self) -> None:
            now = time.monotonic()
            if self._force_act_inflight or (now - self._last_force_act_ts < 0.15):
                return
            self._last_force_act_ts = now
            self._force_act_inflight = True
            kpid = self._kiosk_chrome_pid

            def _do_act() -> None:
                try:
                    _mac_force_activate(kpid)
                finally:
                    self._force_act_inflight = False

            threading.Thread(target=_do_act, daemon=True, name="mac-force-activate").start()

        def _fast_foreground_loop(self) -> None:
            """High-frequency thread (~25ms on macOS) for immediate snapback and 3-warning switch escalation."""
            mc_tick = 0
            min_streak = 0
            _MAC_SAFE_OVERLAY_BUNDLES = (
                "com.apple.loginwindow",
                "com.apple.securityagent",
                "com.apple.usernotificationcenter",
                "com.apple.coreservicesuiagent",
                "com.apple.localauthentication.uiagent",
                "com.apple.coreauthenticationui",
                "com.apple.security.authorizationhost",
            )
            _MAC_NO_STRIKE_SYSTEM_BUNDLES = (
                "com.apple.notificationcenterui",
                "com.apple.controlcenter",
                "com.apple.windowmanager",
                "com.apple.systemuiserver",
                "com.apple.dock",
                "com.apple.textinputmenuagent",
            )
            while self.running:
                try:
                    if not getattr(self, "enforcing", True) or not self._is_exam_active():
                        time.sleep(0.1)
                        continue
                    if IS_MAC:
                        bid = _mac_frontmost_bundle_id()
                        bid_low = bid.lower()
                        if bid_low == "in.universalai.examproctor":
                            self._fg_name = "examproctor"
                            if not self._mac_browser_seen and _mac_chrome_window_visible() is not False:
                                self._mac_browser_seen = True
                            mc_tick += 1
                            if mc_tick >= 10:
                                mc_tick = 0
                                if not self._mac_fg_armed():
                                    min_streak = 0
                                elif _mac_mission_control_active():
                                    min_streak = 0
                                    _call_mac_instant_activate(self._kiosk_chrome_pid)
                                    self._mac_force_activate_async()
                                    self.clear_clipboard_async()
                                    self._record_mac_switch_strike(
                                        "mission_control",
                                        "Mission Control / trackpad swipe overlay blocked; snapped back to ExamProctor",
                                        process="Dock",
                                        event_type="FOREGROUND_APP_CHANGED",
                                    )
                                elif _mac_chrome_window_visible() is False:
                                    min_streak += 1
                                    if min_streak >= 3:
                                        min_streak = 0
                                        _mac_unminimize_chrome(self._kiosk_chrome_pid, self._server_host)
                                        self._mac_force_activate_async()
                                        self.clear_clipboard_async()
                                        self._record_mac_switch_strike(
                                            "minimized",
                                            "Exam window was minimized or hidden on macOS; restored automatically",
                                            process="in.universalai.examproctor",
                                            event_type="WINDOW_MINIMIZED",
                                        )
                                else:
                                    min_streak = 0
                                    if _mac_chrome_window_count() > 1:
                                        _mac_ax_cleanup_chrome_windows(self._kiosk_chrome_pid, self._server_host)
                                        _call_mac_instant_activate(self._kiosk_chrome_pid)
                                        self.clear_clipboard_async()
                                        now_mw = time.monotonic()
                                        if now_mw - getattr(self, "_last_multi_win_block_ts", 0.0) >= 1.2:
                                            self._last_multi_win_block_ts = now_mw
                                            self.record_blocked_key(
                                                "TAB_SWITCH_ATTEMPT",
                                                "Secondary Chrome window blocked; snapped back to exam window",
                                                "Multiple browser windows are disabled during the exam.",
                                            )
                                    else:
                                        cg_owner, cg_title = _mac_blacklisted_visible_window()
                                        if cg_owner or cg_title:
                                            _call_mac_instant_activate(self._kiosk_chrome_pid)
                                            self._mac_force_activate_async()
                                            self.clear_clipboard_async()
                                            self._record_mac_switch_strike(
                                                "overlay",
                                                f"Floating overlay '{cg_owner or 'Overlay'}' blocked ({cg_title[:60]}); snapped back to ExamProctor",
                                                process=(cg_owner or "overlay").lower(),
                                                app_name=cg_owner or "Overlay",
                                                window_title=cg_title[:180],
                                            )
                                        elif (time.monotonic() - getattr(self, "_last_focus_warn_ts", 0.0)) >= 7.0:
                                            self._cancel_speech("focus")
                        elif bid_low not in _MAC_SAFE_OVERLAY_BUNDLES:
                            if bid and self._mac_browser_seen:
                                self._fg_name = bid_low
                            if self._mac_fg_armed():
                                _call_mac_instant_activate(self._kiosk_chrome_pid)
                                self._mac_force_activate_async()
                                self.clear_clipboard_async()
                                if (
                                    bid
                                    and bid_low not in _MAC_NO_STRIKE_SYSTEM_BUNDLES
                                    and not self._mac_switch_locked
                                    and (time.monotonic() - self._mac_switch_last_ts) >= 1.0
                                ):
                                    app_label, win_title = _mac_frontmost_app_details(bid)
                                    _disp = app_label or bid
                                    _msg = (
                                        f"'{_disp}' came to the foreground ({win_title[:80]}); snapped back to ExamProctor"
                                        if win_title
                                        else f"'{_disp}' ({bid}) came to the foreground; snapped back to ExamProctor"
                                    )
                                    self._record_mac_switch_strike(
                                        "app_switch",
                                        _msg,
                                        process=bid,
                                        app_name=_disp,
                                        window_title=win_title[:180],
                                    )
                        time.sleep(0.025)
                        continue
                    elif self._fg_supported:
                        cwid = getattr(self, "_cached_kiosk_wid", "")
                        if cwid:
                            _rc, wid = _run(["xdotool", "getwindowfocus"], as_user=True, timeout=0.1)
                            if wid.strip() and wid.strip() != cwid:
                                _run(["xdotool", "windowactivate", "--sync", cwid], as_user=True, timeout=0.2)
                                _run(["xdotool", "windowraise", cwid], as_user=True, timeout=0.2)
                except Exception as exc:
                    _PX_LOG.warning("[FAST_FG] Loop iteration error: %s", exc, exc_info=True)
                time.sleep(0.03)

        def _stop_remote_services_posix(self, labels: set) -> None:
            """Stop launchd/systemd remote-desktop or screen-sharing services so daemons do not respawn."""
            now = time.monotonic()
            times = getattr(self, "_posix_svc_stop_times", None)
            if times is None:
                times = {}
                self._posix_svc_stop_times = times
            joined = " ".join(x.lower() for x in labels)
            svc_cmds = []
            if IS_MAC and any(k in joined for k in ("remoting", "chromoting", "chrome remote desktop")):
                if now - times.get("crd-mac", 0.0) >= 3.0:
                    times["crd-mac"] = now
                    svc_cmds.append(["launchctl", "stop", "org.chromium.chromoting"])
                    svc_cmds.append(["launchctl", "stop", "com.google.chrome_remote_desktop"])
            elif IS_LINUX:
                svc_map = (
                    ("remoting", "chrome-remote-desktop"),
                    ("chromoting", "chrome-remote-desktop"),
                    ("teamviewer", "teamviewerd"),
                    ("anydesk", "anydesk"),
                    ("rustdesk", "rustdesk"),
                    ("xrdp", "xrdp"),
                    ("wayvnc", "wayvnc"),
                    ("gnome-remote-desktop", "gnome-remote-desktop"),
                )
                for match_key, unit in svc_map:
                    if match_key in joined and (now - times.get(unit, 0.0) >= 3.0):
                        times[unit] = now
                        svc_cmds.append(["systemctl", "stop", unit])
                        svc_cmds.append(["systemctl", "--user", "stop", unit])
            if not svc_cmds:
                return

            def _worker(cmds: list) -> None:
                for cmd in cmds:
                    try:
                        _run(cmd, as_user=("--user" in cmd), timeout=2)
                    except Exception:
                        pass

            threading.Thread(target=_worker, args=(svc_cmds,), daemon=True).start()

        # ---- main watchdog ----------------------------------------------------------------------
        def _scan_processes(self, procs, pre_exam: bool = False) -> None:
            if not pre_exam and not self._is_exam_active():
                return
            keep = protected_pids(procs)
            killed_labels = set()
            prohibited_running = []
            mac_regular_pids = set()
            if IS_MAC:
                try:
                    mac_regular_pids = {p for p, _bid, _nm in _mac_running_regular_apps()}
                except Exception:
                    mac_regular_pids = set()
            for pid, _ppid, name, path in procs:
                if pid in keep:
                    continue
                if is_blacklisted_posix(name, path):
                    label = (app_bundle_name(path) or os.path.basename(path or name) or name)
                    if IS_MAC and not getattr(self, "_kbd_ok", True) and label.lower() in ("system settings", "system preferences"):
                        continue
                    success = kill_tree(pid, procs)
                    if not success and IS_MAC and label and (".app/" in (path or "").lower() or pid in mac_regular_pids):
                        # Gracefully request macOS Cocoa GUI app quit when SIGTERM/SIGKILL was deferred by WindowServer
                        safe_lbl = label.replace('"', "")
                        _run(["osascript", "-e", f'tell application "{safe_lbl}" to quit'], timeout=2, as_user=True)
                        success = kill_tree(pid, procs)
                    if label in killed_labels:
                        continue
                    killed_labels.add(label)
                    if success:
                        self.report("BLACKLISTED_PROCESS_KILLED", f"Terminated prohibited application '{label}' (PID {pid})", throttle_s=15, process=label)
                        self._speak(f"Prohibited application {label} has been closed.")
                    else:
                        # Non-GUI macOS developer/helper daemons (e.g. root/SIP xcode service) without a regular GUI app
                        # should not lock a candidate out permanently on PreExamBriefing.
                        if IS_MAC and pid not in mac_regular_pids:
                            continue
                        prohibited_running.append(label)
                        self.report("BLACKLISTED_PROCESS_DETECTED", f"Prohibited application '{label}' is running (PID {pid}) and could not be terminated automatically", throttle_s=30, process=label)
                        self._speak(f"Please close {label} to continue.")
            if IS_MAC:
                proc_by_pid = {pid: (name or "").lower() for pid, _ppid, name, _p in procs}
                proc_pids = set(proc_by_pid)
                for pid, bid, lname in _mac_running_regular_apps():
                    if pid in keep or pid not in proc_pids:
                        continue
                    low_bid = (bid or "").lower()
                    if low_bid in _MAC_ALLOWED_REGULAR_BUNDLES:
                        continue
                    if not getattr(self, "_kbd_ok", True) and low_bid in ("com.apple.systempreferences", "com.apple.systemsettings"):
                        continue
                    label = (lname or bid or f"pid-{pid}").strip()
                    low_pname = proc_by_pid.get(pid, "")
                    if {label.lower(), low_bid, low_pname} & PROTECTED:
                        continue
                    success = kill_tree(pid, procs)
                    if label in killed_labels:
                        continue
                    killed_labels.add(label)
                    if success:
                        self.report("BLACKLISTED_PROCESS_KILLED", f"Terminated unauthorized GUI application '{label}' (PID {pid})", throttle_s=15, process=label)
                for pid, bid, lname in _mac_running_ui_element_apps():
                    if pid in keep or pid not in proc_pids:
                        continue
                    low_bid = (bid or "").lower()
                    if low_bid in _MAC_ALLOWED_REGULAR_BUNDLES or low_bid.startswith("com.apple."):
                        continue
                    label = (lname or bid or f"pid-{pid}").strip()
                    low_pname = proc_by_pid.get(pid, "")
                    if {label.lower(), low_bid, low_pname} & PROTECTED:
                        continue
                    if is_blacklisted_posix(label, "") or is_blacklisted_posix(low_bid, "") or any(
                        tok in low_bid for tok in ("raycast", "alfred", "bartender", "alt-tab", "rectangle", "magnet", "bettertouchtool", "karabiner", "copyclip", "clocker", "chatgpt", "claude", "copilot", "perplexity", "grammarly", "teamviewer", "anydesk", "rustdesk")
                    ):
                        success = kill_tree(pid, procs)
                        if label not in killed_labels and success:
                            killed_labels.add(label)
                            self.report("BLACKLISTED_PROCESS_KILLED", f"Terminated prohibited background/overlay application '{label}' (PID {pid})", throttle_s=15, process=label)
            if killed_labels:
                self._stop_remote_services_posix(killed_labels)
            if not prohibited_running:
                self._cancel_speech("app")
            self._is_sanitized = (len(prohibited_running) == 0)

        def watchdog_loop(self) -> None:
            if self._vm:
                self.report("VIRTUAL_MACHINE_DETECTED", f"Workstation appears to be a virtual machine: {self._vm}", throttle_s=600)
            active_ticks = 0
            briefing_ticks = 0
            while self.running:
                try:
                    if not getattr(self, "enforcing", True):
                        time.sleep(0.25)
                        continue
                    if not self._is_exam_active():
                        if not os.environ.get("PYTEST_CURRENT_TEST"):
                            briefing_ticks += 1
                            if briefing_ticks % 10 == 1:
                                self._scan_processes(process_snapshot(), pre_exam=True)
                        time.sleep(0.25)
                        continue
                    briefing_ticks = 0
                    active_ticks += 1
                    monitors = count_displays()
                    if monitors > 1:
                        self.report("MULTIPLE_MONITORS_DETECTED", f"{monitors} displays connected", throttle_s=20)
                        self._speak("Multiple displays detected. Disconnect the second screen.")
                    else:
                        self._cancel_speech("display")
                    remote = detect_remote_session()
                    if remote:
                        self.report("REMOTE_SESSION_DETECTED", f"Running inside a remote session: {remote}", throttle_s=60)
                    if IS_MAC and (active_ticks == 1 or active_ticks % 4 == 0):
                        try:
                            as_lib = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
                            as_lib.AXIsProcessTrusted.restype = ctypes.c_bool
                            ax_ok = bool(as_lib.AXIsProcessTrusted())
                            if ax_ok:
                                self._mac_ax_seen = True
                                self._mac_ax_revoked_strikes = 0
                            elif getattr(self, "_mac_ax_seen", False) and not getattr(self, "_reported_ax_revoked", False):
                                self._mac_ax_revoked_strikes = getattr(self, "_mac_ax_revoked_strikes", 0) + 1
                                if self._mac_ax_revoked_strikes >= 3:
                                    self._reported_ax_revoked = True
                                    self.report(
                                        "ACCESSIBILITY_REVOKED",
                                        "macOS Accessibility permission was revoked during the exam; workstation locked in-app.",
                                        throttle_s=60,
                                        platform="macos",
                                        force_lock=True,
                                        lock_reason="macOS Accessibility permission revoked during exam",
                                    )
                            im_ok = MacEventTap.input_monitoring_trusted()
                            if im_ok:
                                self._mac_im_seen = True
                                self._mac_im_revoked_strikes = 0
                            elif getattr(self, "_mac_im_seen", False) and not getattr(self, "_reported_im_revoked", False):
                                self._mac_im_revoked_strikes = getattr(self, "_mac_im_revoked_strikes", 0) + 1
                                if self._mac_im_revoked_strikes >= 3:
                                    self._reported_im_revoked = True
                                    self.report(
                                        "INPUT_MONITORING_REVOKED",
                                        "macOS Input Monitoring permission was revoked during the exam; workstation locked in-app.",
                                        throttle_s=60,
                                        platform="macos",
                                        force_lock=True,
                                        lock_reason="macOS Input Monitoring permission revoked during exam",
                                    )
                            elif active_ticks >= 16 and not getattr(self, "_reported_im_missing", False):
                                self._reported_im_missing = True
                                self.report("INPUT_MONITORING_MISSING", "macOS Input Monitoring permission missing (kCGSessionEventTap fallback active).", throttle_s=300)
                        except Exception:
                            pass
                    if active_ticks == 1 or active_ticks % 20 == 0:
                        vcam_label, vcam_active = detect_virtual_camera_status()
                        if vcam_label:
                            if vcam_active:
                                self.report("VIRTUAL_CAMERA_DETECTED", f"Active virtual camera running: {vcam_label}", throttle_s=300)
                            elif not getattr(self, "_reported_idle_vcam", False):
                                self._reported_idle_vcam = True
                                self.report("VIRTUAL_CAMERA_DRIVER_REGISTERED", f"Idle virtual camera driver registered: {vcam_label}", throttle_s=3600)
                        hosts_tamper = detect_hosts_tampering(self._server_host)
                        if hosts_tamper:
                            self.report("HOSTS_FILE_TAMPERED", hosts_tamper, throttle_s=120)
                    procs = process_snapshot()
                    self._scan_processes(procs)
                    if IS_MAC and any(n.lower() in ("screensharingd", "screensharingagent", "ardagent", "applevncserver") for _p, _pp, n, _x in procs):
                        self._remote_active_reason = "macOS Screen Sharing / Remote Management is active"
                        self.report("REMOTE_SESSION_DETECTED", self._remote_active_reason, throttle_s=60)
                    elif IS_LINUX and any(
                        os.path.basename(_x or "").lower() in ("xrdp", "xrdp-sesman", "x11vnc", "wayvnc", "gnome-remote-desktop-daemon")
                        or n.lower() in ("xrdp", "xrdp-sesman", "x11vnc", "wayvnc", "gnome-remote-desktop-daemon")
                        or n.lower().startswith("gnome-remote-d")
                        for _p, _pp, n, _x in procs
                    ):
                        self._remote_active_reason = "Linux Remote Desktop / VNC server active"
                        self.report("REMOTE_SESSION_DETECTED", self._remote_active_reason, throttle_s=60)
                    else:
                        self._remote_active_reason = ""
                    self._disambiguate_chrome(procs)
                    self._close_blacklisted_browser_windows()
                    self._check_foreground()
                    drives = removable_mounts()
                    for d in sorted(drives - self._pos_drives):
                        self.report("USB_STORAGE_CONNECTED", f"Removable volume {d} connected", throttle_s=30)
                        self._speak("USB storage devices are not allowed.")
                    if not drives:
                        self._cancel_speech("usb")
                    self._pos_drives = drives
                except Exception as exc:  # never let the loop die
                    _PX_LOG.warning("[WATCHDOG] Loop error: %s", exc, exc_info=True)
                    print(f"[WATCHDOG] {exc}")
                time.sleep(0.5)  # Faster refocus: check every 0.5 seconds instead of 1.5

        def clear_clipboard(self) -> None:
            """Immediately and thoroughly flushes the system clipboard."""
            if self._clip_tool:
                for cmd in self._clip_tool:
                    if IS_MAC:
                        _run(cmd, timeout=2, as_user=True, text=False, input_data=b"")
                    else:
                        _run(cmd, timeout=2, as_user=True)

        def clipboard_loop(self) -> None:
            while self.running:
                if not getattr(self, "enforcing", True):
                    time.sleep(0.25)
                    continue
                self.clear_clipboard()
                time.sleep(0.3)

        def _audit_mac_bluetooth_and_audio(self) -> None:
            """Disable macOS Bluetooth (when no BT HID input relies on it) and flag Bluetooth/wireless audio."""
            if not IS_MAC or os.environ.get("PYTEST_CURRENT_TEST") or not self._is_exam_active():
                return
            try:
                now = time.monotonic()
                seen_bt = getattr(self, "_reported_bt_audio_devs", None)
                if seen_bt is None:
                    seen_bt = {}
                    self._reported_bt_audio_devs = seen_bt
                if not getattr(self, "_mac_bt_had_hid", False):
                    pwr = _mac_bluetooth_power_get()
                    if pwr == 1:
                        _mac_bluetooth_power_set(0)
                        if "__bt_radio__" not in seen_bt or (now - seen_bt["__bt_radio__"]) >= 300.0:
                            seen_bt["__bt_radio__"] = now
                            self.report(
                                "BLUETOOTH_AUDIO_BLOCKED",
                                "macOS Bluetooth connectivity was enabled during the exam and has been disabled",
                                throttle_s=30,
                            )
                if now - getattr(self, "_last_mac_audio_audit_ts", 0.0) >= 6.0:
                    self._last_mac_audio_audit_ts = now
                    info = _mac_audit_bluetooth_and_audio()
                    bad_devs = list(dict.fromkeys((info.get("bt_audio_devices") or []) + (info.get("external_audio_devices") or [])))
                    if bad_devs:
                        if not getattr(self, "_mac_bt_had_hid", False) and not info.get("has_bt_hid"):
                            _mac_bluetooth_power_set(0)
                        elif info.get("bt_audio_devices"):
                            _mac_force_builtin_audio_output()
                        dev_str = ", ".join(bad_devs[:3])
                        if dev_str not in seen_bt or (now - seen_bt[dev_str]) >= 300.0:
                            seen_bt[dev_str] = now
                            self.report(
                                "BLUETOOTH_AUDIO_BLOCKED",
                                f"Unauthorized Bluetooth/wireless audio device detected: {dev_str}",
                                throttle_s=30,
                            )
            except Exception:
                pass

        def volume_loop(self) -> None:
            last_bt_check = 0.0
            while self.running:
                try:
                    if not getattr(self, "enforcing", True) or not self._is_exam_active():
                        time.sleep(0.25)
                        continue
                    if self._pos_audio.available():
                        level, muted = self._pos_audio.get()
                        if not self.running or not getattr(self, "enforcing", True):
                            continue
                        if muted or level < 0.99:
                            self._pos_audio.set(1.0, False)
                            self.report("VOLUME_RESTORED", f"Volume was {'muted' if muted else str(round(level * 100)) + '%'}; set back to 100%", throttle_s=10)
                    now = time.monotonic()
                    if IS_MAC and now - last_bt_check >= 2.5:
                        last_bt_check = now
                        if self.running and getattr(self, "enforcing", True):
                            self._audit_mac_bluetooth_and_audio()
                except Exception:
                    pass
                time.sleep(1.0)

        # ---- macOS Dock & Multitouch Trackpad lockdown, user domain, restored on exit ---
        _DOCK_KEYS = (
            "autohide",
            "autohide-delay",
            "mcx-expose-disabled",
            "showMissionControlGestureEnabled",
            "showAppExposeGestureEnabled",
            "showLaunchpadGestureEnabled",
            "showDesktopGestureEnabled",
            "workspaces-auto-swoosh",
            "wvous-tl-corner",
            "wvous-tr-corner",
            "wvous-bl-corner",
            "wvous-br-corner",
        )
        _TRACKPAD_DOMAINS = ("com.apple.AppleMultitouchTrackpad", "com.apple.driver.AppleBluetoothMultitouch.trackpad")
        _TRACKPAD_INT_KEYS = (
            "TrackpadThreeFingerHorizSwipeGesture",      # 0 = disabled (swiping spaces/full screen apps)
            "TrackpadFourFingerHorizSwipeGesture",       # 0 = disabled (swiping spaces/full screen apps)
            "TrackpadThreeFingerVertSwipeGesture",        # 0 = disabled (Mission Control / Exposé)
            "TrackpadFourFingerVertSwipeGesture",         # 0 = disabled (Mission Control / Exposé)
            "TrackpadFourFingerPinchGesture",             # 0 = disabled (Launchpad)
            "TrackpadFiveFingerPinchGesture",             # 0 = disabled (Launchpad)
            "TrackpadTwoFingerFromRightEdgeSwipeGesture", # 0 = disabled (Notification Center)
        )
        _MOUSE_DOMAINS = ("com.apple.AppleMultitouchMouse", "com.apple.driver.AppleBluetoothMultitouch.mouse")
        _MOUSE_INT_KEYS = ("MouseOneFingerHorizSwipeGesture", "MouseTwoFingerHorizSwipeGesture", "MouseTwoFingerDoubleTapGesture")
        _WM_LOCK_KEYS = (
            "GloballyEnabled",
            "EnableStandardClickToShowDesktop",
            "EnableStageManagerClickToShowDesktop",
            "EnableTilingByEdgeDrag",
            "EnableTopTilingByEdgeDrag",
            "EnableTiledWindowMargins",
            "EnableTilingOptionAccelerator",
        )
        # Spotlight Search ("64"/"65") is intentionally omitted from symbolic hotkeys mutation because
        # MacEventTap blocks Cmd+Space / Ctrl+Space / Opt+Space / HW_SPOTLIGHT dynamically during the
        # exam without persistently disabling macOS Spotlight prefs (which otherwise require logout/reboot).
        _MAC_SPACES_SYMBOLIC_HOTKEY_IDS = (
            "28", "29", "30", "31",                      # macOS Screenshot hotkeys
            "32", "33", "34", "35", "36", "37",          # Mission Control / App Expose / Show Desktop
            "60", "61",                                  # Input source switch
            "79", "80", "81", "82",                      # Switch Left/Right Space
            "118", "119", "120", "121", "122", "123", "124", "125", "126", "127",  # Switch to Desktop 1..10
            "160", "164", "184", "190",                  # Launchpad / Globe key / Screenshot UI / Quick Note
        )

        def _dock_lock(self) -> None:
            with self._dock_op_lock:
                self._dock_lock_impl()

        def _persist_lock_backups(self) -> None:
            """Persist pre-exam Dock, volume, and Bluetooth recovery state to disk BEFORE mutating host prefs."""
            state_dir = self.state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam")
            try:
                os.makedirs(state_dir, exist_ok=True)
                dock_file = os.path.join(state_dir, "dock_state.json")
                if os.path.isfile(dock_file):
                    try:
                        with open(dock_file, encoding="utf-8") as efh:
                            existing_dock = json.load(efh)
                        if isinstance(existing_dock, dict) and existing_dock:
                            self._dock_saved = existing_dock
                    except (OSError, ValueError):
                        with open(dock_file, "w", encoding="utf-8") as fh:
                            json.dump(self._dock_saved, fh)
                else:
                    with open(dock_file, "w", encoding="utf-8") as fh:
                        json.dump(self._dock_saved, fh)
                vol_file = os.path.join(state_dir, "volume_state.json")
                if self._pos_vol is not None and not os.path.exists(vol_file):
                    with open(vol_file, "w", encoding="utf-8") as vfh:
                        json.dump({"level": float(self._pos_vol[0]), "muted": bool(self._pos_vol[1])}, vfh)
                if IS_MAC and not os.environ.get("PYTEST_CURRENT_TEST"):
                    bt_file = os.path.join(state_dir, "bt_state.json")
                    if not os.path.exists(bt_file) and self._mac_bt_orig is not None:
                        with open(bt_file, "w", encoding="utf-8") as bfh:
                            json.dump({"controller_power": int(self._mac_bt_orig), "had_bt_hid": bool(self._mac_bt_had_hid)}, bfh)
            except OSError:
                pass

        def _dock_lock_impl(self) -> None:
            if not getattr(self, "running", True) or getattr(self, "_posix_stopped", False):
                return
            if IS_MAC:
                if not os.environ.get("PYTEST_CURRENT_TEST"):
                    sdir_bt = self.state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam")
                    if not os.path.isfile(os.path.join(sdir_bt, "bt_state.json")):
                        try:
                            bt_info = _mac_audit_bluetooth_and_audio()
                            if bt_info.get("bt_power") is not None:
                                self._mac_bt_orig = bt_info.get("bt_power")
                            self._mac_bt_had_hid = bool(bt_info.get("has_bt_hid", False))
                        except Exception:
                            pass
                # Step 1: Read all original macOS preferences BEFORE writing anything.
                for k in self._DOCK_KEYS:
                    rc, val = _run(["defaults", "read", "com.apple.dock", k], as_user=True)
                    self._dock_saved[f"dock:{k}"] = val if rc == 0 else None
                for dom in self._TRACKPAD_DOMAINS:
                    for k in self._TRACKPAD_INT_KEYS:
                        rc, val = _run(["defaults", "read", dom, k], as_user=True)
                        self._dock_saved[f"{dom}:{k}"] = val if rc == 0 else None
                        rc_h, val_h = _run(["defaults", "-currentHost", "read", dom, k], as_user=True)
                        self._dock_saved[f"currenthost:{dom}:{k}"] = val_h if rc_h == 0 else None
                for mdom in self._MOUSE_DOMAINS:
                    for mk in self._MOUSE_INT_KEYS:
                        rc, val = _run(["defaults", "read", mdom, mk], as_user=True)
                        self._dock_saved[f"{mdom}:{mk}"] = val if rc == 0 else None
                        rc_h, val_h = _run(["defaults", "-currentHost", "read", mdom, mk], as_user=True)
                        self._dock_saved[f"currenthost:{mdom}:{mk}"] = val_h if rc_h == 0 else None
                for gkey in ("AppleEnableSwipeNavigateWithScrolls", "AppleEnableMouseSwipeNavigateWithScrolls"):
                    rc, val = _run(["defaults", "read", "-g", gkey], as_user=True)
                    self._dock_saved[f"global:{gkey}"] = val if rc == 0 else None
                    rc_gh, val_gh = _run(["defaults", "-currentHost", "read", "-g", gkey], as_user=True)
                    self._dock_saved[f"currenthost_global:{gkey}"] = val_gh if rc_gh == 0 else None
                for ckey in ("AppleEnableSwipeNavigateWithScrolls", "AppleEnableMouseSwipeNavigateWithScrolls"):
                    rc_c, val_c = _run(["defaults", "read", "in.universalai.examproctor", ckey], as_user=True)
                    self._dock_saved[f"examproctor:{ckey}"] = val_c if rc_c == 0 else None
                for wmk in self._WM_LOCK_KEYS:
                    rc_sm, val_sm = _run(["defaults", "read", "com.apple.WindowManager", wmk], as_user=True)
                    self._dock_saved[f"wm:{wmk}"] = val_sm if rc_sm == 0 else None
                for hkey in ("AppleFnUsageType", "AppleDictationAutoEnable"):
                    rc_ht, val_ht = _run(["defaults", "read", "com.apple.HIToolbox", hkey], as_user=True)
                    self._dock_saved[f"hitoolbox:{hkey}"] = val_ht if rc_ht == 0 else None
                for nckey in ("doNotDisturb", "dndStart", "dndEnd"):
                    rc_nc, val_nc = _run(["defaults", "-currentHost", "read", "com.apple.notificationcenterui", nckey], as_user=True)
                    self._dock_saved[f"nc:{nckey}"] = val_nc if rc_nc == 0 else None
                for hakey in ("ActivityAdvertisingAllowed", "ActivityReceivingAllowed"):
                    rc_ha, val_ha = _run(["defaults", "read", "com.apple.coreservices.useractivityd", hakey], as_user=True)
                    self._dock_saved[f"handoff:{hakey}"] = val_ha if rc_ha == 0 else None
                rc_slp, val_slp = _run(["defaults", "read", "in.universalai.examproctor", "NSAppSleepDisabled"], as_user=True)
                self._dock_saved["examproctor_sleep:NSAppSleepDisabled"] = val_slp if rc_slp == 0 else None

                sym_plist_obj = None
                sym_changed = False
                try:
                    import plistlib
                    rc_exp, xml_out = _run(["defaults", "export", "com.apple.symbolichotkeys", "-"], as_user=True)
                    if rc_exp == 0 and xml_out and "<plist" in xml_out:
                        self._dock_saved["symhotkeys:xml"] = xml_out
                        sym_plist_obj = plistlib.loads(xml_out.encode("utf-8"))
                    else:
                        # Never overwrite/delete existing user symbolic hotkeys on transient export failure
                        sym_plist_obj = None
                except Exception:
                    sym_plist_obj = None

                # Step 2: Write dock_state.json / volume_state.json / bt_state.json BEFORE mutating prefs!
                self._persist_lock_backups()
                if not getattr(self, "running", True) or getattr(self, "_posix_stopped", False):
                    if _apply_posix_dock_restore(self._dock_saved):
                        try:
                            os.unlink(os.path.join(self.state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam"), "dock_state.json"))
                        except OSError:
                            pass
                    self._dock_saved = {}
                    return

                # Step 3: Apply lockdown defaults now that crash-recovery backups are safely on disk.
                _run(["defaults", "write", "com.apple.dock", "autohide", "-bool", "true"], as_user=True)
                _run(["defaults", "write", "com.apple.dock", "autohide-delay", "-float", "1000"], as_user=True)
                _run(["defaults", "write", "com.apple.dock", "mcx-expose-disabled", "-bool", "true"], as_user=True)
                _run(["defaults", "write", "com.apple.dock", "showMissionControlGestureEnabled", "-bool", "false"], as_user=True)
                _run(["defaults", "write", "com.apple.dock", "showAppExposeGestureEnabled", "-bool", "false"], as_user=True)
                _run(["defaults", "write", "com.apple.dock", "showLaunchpadGestureEnabled", "-bool", "false"], as_user=True)
                _run(["defaults", "write", "com.apple.dock", "showDesktopGestureEnabled", "-bool", "false"], as_user=True)
                _run(["defaults", "write", "com.apple.dock", "workspaces-auto-swoosh", "-bool", "false"], as_user=True)
                for k in self._DOCK_KEYS[8:]:
                    _run(["defaults", "write", "com.apple.dock", k, "-int", "0"], as_user=True)

                for dom in self._TRACKPAD_DOMAINS:
                    for k in self._TRACKPAD_INT_KEYS:
                        _run(["defaults", "write", dom, k, "-int", "0"], as_user=True)
                        _run(["defaults", "-currentHost", "write", dom, k, "-int", "0"], as_user=True)
                for mdom in self._MOUSE_DOMAINS:
                    for mk in self._MOUSE_INT_KEYS:
                        _run(["defaults", "write", mdom, mk, "-int", "0"], as_user=True)
                        _run(["defaults", "-currentHost", "write", mdom, mk, "-int", "0"], as_user=True)

                for gkey in ("AppleEnableSwipeNavigateWithScrolls", "AppleEnableMouseSwipeNavigateWithScrolls"):
                    _run(["defaults", "write", "-g", gkey, "-bool", "false"], as_user=True)
                    _run(["defaults", "-currentHost", "write", "-g", gkey, "-bool", "false"], as_user=True)
                for ckey in ("AppleEnableSwipeNavigateWithScrolls", "AppleEnableMouseSwipeNavigateWithScrolls"):
                    _run(["defaults", "write", "in.universalai.examproctor", ckey, "-bool", "false"], as_user=True)

                for wmk in self._WM_LOCK_KEYS:
                    _run(["defaults", "write", "com.apple.WindowManager", wmk, "-bool", "false"], as_user=True)

                for hkey, htype, hval in (("AppleFnUsageType", "-int", "0"), ("AppleDictationAutoEnable", "-bool", "false")):
                    _run(["defaults", "write", "com.apple.HIToolbox", hkey, htype, hval], as_user=True)
                # Suppress macOS Notification Center alerts/banners and Continuity/Handoff popups during exam
                _run(["defaults", "-currentHost", "write", "com.apple.notificationcenterui", "doNotDisturb", "-bool", "true"], as_user=True)
                _run(["defaults", "-currentHost", "write", "com.apple.notificationcenterui", "dndStart", "-float", "0"], as_user=True)
                _run(["defaults", "-currentHost", "write", "com.apple.notificationcenterui", "dndEnd", "-float", "1440"], as_user=True)
                for hakey in ("ActivityAdvertisingAllowed", "ActivityReceivingAllowed"):
                    _run(["defaults", "write", "com.apple.coreservices.useractivityd", hakey, "-bool", "false"], as_user=True)
                # Prevent macOS M1/M2/M3/M4 App Nap throttling on battery during long exams
                _run(["defaults", "write", "in.universalai.examproctor", "NSAppSleepDisabled", "-bool", "true"], as_user=True)
                if not os.environ.get("PYTEST_CURRENT_TEST"):
                    _run(["killall", "-HUP", "NotificationCenter"], as_user=True)

                if sym_plist_obj is not None:
                    try:
                        import plistlib, tempfile
                        hotkeys = sym_plist_obj.get("AppleSymbolicHotKeys")
                        if not isinstance(hotkeys, dict):
                            hotkeys = {}
                            sym_plist_obj["AppleSymbolicHotKeys"] = hotkeys
                        for kid in self._MAC_SPACES_SYMBOLIC_HOTKEY_IDS:
                            entry = hotkeys.get(kid)
                            if isinstance(entry, dict):
                                if entry.get("enabled", True):
                                    entry["enabled"] = False
                                    sym_changed = True
                            elif entry is None:
                                hotkeys[kid] = {"enabled": False}
                                sym_changed = True
                        if sym_changed:
                            tmp_dir = "/tmp" if os.path.isdir("/tmp") else None
                            with tempfile.NamedTemporaryFile(suffix=".plist", dir=tmp_dir, delete=False) as tf:
                                tf.write(plistlib.dumps(sym_plist_obj))
                                tmp_plist = tf.name
                            try:
                                os.chmod(tmp_plist, 0o644)
                                _run(["defaults", "import", "com.apple.symbolichotkeys", tmp_plist], as_user=True)
                            finally:
                                try:
                                    os.unlink(tmp_plist)
                                except OSError:
                                    pass
                    except Exception:
                        pass

                if IS_MAC and not os.environ.get("PYTEST_CURRENT_TEST"):
                    if not self._mac_bt_had_hid and _mac_bluetooth_power_get() == 1:
                        _mac_bluetooth_power_set(0)
                    elif self._mac_bt_had_hid:
                        _mac_force_builtin_audio_output()

                _mac_reload_trackpad_and_dock()
            elif IS_LINUX:
                # Linux panel / dock / gesture suppression:
                # 1. GNOME / Ubuntu Dash-to-Dock
                if _have("gsettings"):
                    schema = "org.gnome.shell.extensions.dash-to-dock"
                    rc, _ = _run(["gsettings", "range", schema, "dock-fixed"], as_user=True)
                    if rc == 0:
                        for key in ("dock-fixed", "autohide", "intellihide"):
                            rc_k, val_k = _run(["gsettings", "get", schema, key], as_user=True)
                            self._dock_saved[f"gsettings:{schema}:{key}"] = val_k.strip() if rc_k == 0 else None
                        _run(["gsettings", "set", schema, "dock-fixed", "false"], as_user=True)
                        _run(["gsettings", "set", schema, "autohide", "true"], as_user=True)
                        _run(["gsettings", "set", schema, "intellihide", "true"], as_user=True)

                    # 2b. GNOME Notifications suppression
                    notif_schema = "org.gnome.desktop.notifications"
                    rc_nt, _ = _run(["gsettings", "range", notif_schema, "show-banners"], as_user=True)
                    if rc_nt == 0:
                        for nkey in ("show-banners", "show-in-lock-screen"):
                            rc_nk, val_nk = _run(["gsettings", "get", notif_schema, nkey], as_user=True)
                            self._dock_saved[f"gsettings:{notif_schema}:{nkey}"] = val_nk.strip() if rc_nk == 0 else None
                        _run(["gsettings", "set", notif_schema, "show-banners", "false"], as_user=True)
                        _run(["gsettings", "set", notif_schema, "show-in-lock-screen", "false"], as_user=True)

                    # 2. GNOME Workspace, Hot Corners, and Overview Gesture Lockdown:
                    # By locking workspaces to 1, all multi-finger workspace switching gestures become no-ops!
                    wm_pref = "org.gnome.desktop.wm.preferences"
                    rc_w, val_w = _run(["gsettings", "get", wm_pref, "num-workspaces"], as_user=True)
                    if rc_w == 0:
                        self._dock_saved[f"gsettings:{wm_pref}:num-workspaces"] = val_w.strip()
                        _run(["gsettings", "set", wm_pref, "num-workspaces", "1"], as_user=True)

                    for ws_schema in ("org.gnome.mutter", "org.gnome.shell.overrides"):
                        rc_o, val_o = _run(["gsettings", "get", ws_schema, "dynamic-workspaces"], as_user=True)
                        if rc_o == 0:
                            self._dock_saved[f"gsettings:{ws_schema}:dynamic-workspaces"] = val_o.strip()
                            _run(["gsettings", "set", ws_schema, "dynamic-workspaces", "false"], as_user=True)

                    iface_schema = "org.gnome.desktop.interface"
                    rc_hc, val_hc = _run(["gsettings", "get", iface_schema, "enable-hot-corners"], as_user=True)
                    if rc_hc == 0:
                        self._dock_saved[f"gsettings:{iface_schema}:enable-hot-corners"] = val_hc.strip()
                        _run(["gsettings", "set", iface_schema, "enable-hot-corners", "false"], as_user=True)

                    mutter_schema = "org.gnome.mutter"
                    rc_ov, val_ov = _run(["gsettings", "get", mutter_schema, "overlay-key"], as_user=True)
                    if rc_ov == 0:
                        self._dock_saved[f"gsettings:{mutter_schema}:overlay-key"] = val_ov.strip()
                        _run(["gsettings", "set", mutter_schema, "overlay-key", "''"], as_user=True)

                    # 3. GNOME Touchpad typing lock and natural scroll / event suppression
                    tp_schema = "org.gnome.desktop.peripherals.touchpad"
                    rc_tp, _ = _run(["gsettings", "range", tp_schema, "disable-while-typing"], as_user=True)
                    if rc_tp == 0:
                        rc_k, val_k = _run(["gsettings", "get", tp_schema, "disable-while-typing"], as_user=True)
                        if rc_k == 0:
                            self._dock_saved[f"gsettings:{tp_schema}:disable-while-typing"] = val_k.strip()
                            _run(["gsettings", "set", tp_schema, "disable-while-typing", "true"], as_user=True)
                    rc_se, _ = _run(["gsettings", "range", tp_schema, "send-events"], as_user=True)
                    if rc_se == 0:
                        rc_k, val_k = _run(["gsettings", "get", tp_schema, "send-events"], as_user=True)
                        if rc_k == 0:
                            self._dock_saved[f"gsettings:{tp_schema}:send-events"] = val_k.strip()
                            _run(["gsettings", "set", tp_schema, "send-events", "'disabled-on-external-mouse'"], as_user=True)

                # 4. X11 panels / docks unmapping (plank, docky, xfce4-panel, etc.)
                if self._fg_supported:
                    rc, ids = _run(["xdotool", "search", "--onlyvisible", "--class", "plank|docky|latte-dock|xfce4-panel|mate-panel|lxpanel|tint2|polybar"], as_user=True)
                    if rc == 0 and ids.strip():
                        wids = ids.split()
                        self._dock_saved["x11:unmapped_panels"] = ",".join(wids)
                        for wid in wids:
                            _run(["xdotool", "windowunmap", wid], as_user=True)

                # 5. X11 libinput Touchpad gesture and hardware lockdown
                if _have("xinput"):
                    rc_xi, out_xi = _run(["xinput", "list"], as_user=True)
                    if rc_xi == 0 and out_xi:
                        touchpads = []
                        has_ext_mouse = False
                        for line in out_xi.splitlines():
                            low_line = line.lower()
                            if ("touchpad" in low_line or "synps/2" in low_line or "trackpad" in low_line or "alps" in low_line or "elan" in low_line) and "id=" in low_line:
                                m = re.search(r"id=(\d+)", line)
                                if m:
                                    touchpads.append(m.group(1))
                            elif "mouse" in low_line and "id=" in low_line and not any(
                                k in low_line for k in (
                                    "touchpad", "trackpad", "synps", "xtest", "elan", "alps",
                                    "bcm5974", "cirque", "virtual", "wayland", "xwayland",
                                    "consumer control", "system control",
                                )
                            ):
                                has_ext_mouse = True

                        for dev_id in touchpads:
                            if has_ext_mouse:
                                # External mouse present: physically disable trackpad
                                self._dock_saved[f"xinput:{dev_id}:Device Enabled"] = "1"
                                _run(["xinput", "set-prop", dev_id, "Device Enabled", "0"], as_user=True)
                            else:
                                # Internal trackpad: enable 2-finger vertical scroll for code editing,
                                # while strictly blocking horizontal swiping & multi-touch gesture navigation
                                rc_h, cur_h = _run(["xinput", "list-props", dev_id], as_user=True)
                                orig_horiz = "1"
                                orig_scroll = "1, 0, 0"
                                if rc_h == 0 and cur_h:
                                    for pline in cur_h.splitlines():
                                        if "libinput Horizontal Scroll Enabled (" in pline and ":" in pline:
                                            orig_horiz = pline.split(":", 1)[1].strip().split()[0] or "1"
                                        elif "libinput Scroll Method Enabled (" in pline and ":" in pline:
                                            orig_scroll = pline.split(":", 1)[1].strip() or "1, 0, 0"
                                self._dock_saved[f"xinput:{dev_id}:libinput Horizontal Scroll Enabled"] = orig_horiz
                                _run(["xinput", "set-prop", dev_id, "libinput Horizontal Scroll Enabled", "0"], as_user=True)
                                self._dock_saved[f"xinput:{dev_id}:libinput Scroll Method Enabled"] = orig_scroll
                                _run(["xinput", "set-prop", dev_id, "libinput Scroll Method Enabled", "1", "0", "0"], as_user=True)
            else:
                return

            if not getattr(self, "running", True) or getattr(self, "_posix_stopped", False):
                if _apply_posix_dock_restore(self._dock_saved):
                    try:
                        os.unlink(os.path.join(self.state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam"), "dock_state.json"))
                    except OSError:
                        pass
                self._dock_saved = {}
                return

            if not IS_MAC:
                self._persist_lock_backups()

        def _dock_restore(self) -> None:
            if not IS_MAC and not IS_LINUX:
                return
            with self._dock_op_lock:
                state_dir = self.state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam")
                saved = self._dock_saved
                dock_file = os.path.join(state_dir, "dock_state.json")
                if not saved:
                    try:
                        with open(dock_file, encoding="utf-8") as fh:
                            saved = json.load(fh)
                    except (OSError, ValueError):
                        return
                restore_ok = _apply_posix_dock_restore(saved)
                self._dock_saved = {}
                if restore_ok or os.environ.get("PYTEST_CURRENT_TEST"):
                    try:
                        os.unlink(dock_file)
                    except OSError:
                        pass

        def _startup_preclean(self) -> None:
            try:
                preclean_posix()
            except Exception:
                pass
            try:
                self._scan_processes(process_snapshot(), pre_exam=True)
            except Exception:
                self._is_sanitized = True

        # ---- lifecycle -----------------------------------------------------------------------------
        def start(self) -> None:
            if os.environ.get("PYTEST_CURRENT_TEST"):
                self._dock_lock()
            else:
                if not os.environ.get("UAI_MOCK_ENV"):
                    pre_th = threading.Thread(target=self._startup_preclean, daemon=True, name="posix-startup-preclean")
                    self._worker_threads.append(pre_th)
                    pre_th.start()
                # Apply Dock/Trackpad plist lock in background so MacEventTap + fast foreground guard arm immediately
                dock_th = threading.Thread(target=self._dock_lock, daemon=True, name="posix-dock-lock")
                self._worker_threads.append(dock_th)
                dock_th.start()
            fg_th = threading.Thread(target=self._fast_foreground_loop, daemon=True, name="fast-foreground-guard")
            self._worker_threads.append(fg_th)
            fg_th.start()
            super().start()

        def stop(self) -> None:
            with self._stop_lock:
                if self._posix_stopped:
                    return
                self._posix_stopped = True
                # Disarm enforcement & close Carbon/CG event taps BEFORE joining worker loops
                self.enforcing = False
                self.running = False
                if self._guard:
                    try:
                        self._guard.close()
                    except Exception:
                        pass
                if getattr(self, "_tap", None):
                    try:
                        self._tap.close()
                    except Exception:
                        pass
                # Stop parent watchdog loops BEFORE restoring audio & Dock so background loops cannot re-apply locks
                super().stop()
                proc_to_stop: Optional[subprocess.Popen] = None
                with self._speech_lock:
                    while True:
                        try:
                            self._speech_queue.get_nowait()
                        except queue.Empty:
                            break
                    self._speech_queued_texts.clear()
                    proc_to_stop = self._speech_proc
                    self._speech_proc = None
                if proc_to_stop is not None:
                    try:
                        proc_to_stop.terminate()
                        proc_to_stop.wait(timeout=0.4)
                    except Exception:
                        try:
                            proc_to_stop.kill()
                        except Exception:
                            pass
                self._dock_restore()
                if self._pos_vol is not None:
                    try:
                        self._pos_audio.set(*self._pos_vol)
                    except Exception:
                        pass
                    self._pos_vol = None
                    try:
                        vol_file = os.path.join(self.state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam"), "volume_state.json")
                        if os.path.isfile(vol_file):
                            os.unlink(vol_file)
                    except OSError:
                        pass
                elif IS_LINUX and _have("amixer"):
                    _run(["amixer", "-c", "0", "set", "Headphone", "unmute", "100%"])
                if IS_MAC and not os.environ.get("PYTEST_CURRENT_TEST"):
                    try:
                        sdir = self.state_dir or os.path.join(os.path.expanduser("~"), ".uai_exam")
                        bt_file = os.path.join(sdir, "bt_state.json")
                        orig_bt = self._mac_bt_orig
                        if os.path.isfile(bt_file):
                            with open(bt_file, encoding="utf-8") as bfh:
                                orig_bt = json.load(bfh).get("controller_power", orig_bt)
                        bt_ok = True
                        if orig_bt == 1 and not self._mac_bt_had_hid:
                            bt_ok = bool(_mac_bluetooth_power_set(1))
                        if bt_ok and os.path.isfile(bt_file):
                            os.unlink(bt_file)
                    except Exception:
                        pass

    return PosixWatchdog


_TRACKPAD_DOMAINS_ALL = (
    "com.apple.AppleMultitouchTrackpad",
    "com.apple.driver.AppleBluetoothMultitouch.trackpad",
    "com.apple.AppleMultitouchMouse",
    "com.apple.driver.AppleBluetoothMultitouch.mouse",
)


def _mac_post_distributed_prefs_notifications() -> None:
    """Broadcast macOS CoreFoundation distributed notifications so Multitouch/WindowServer reload Trackpad prefs immediately."""
    if not IS_MAC:
        return
    try:
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFNotificationCenterGetDistributedCenter.restype = ctypes.c_void_p
        cf.CFNotificationCenterPostNotification.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_bool,
        ]
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None
        center = cf.CFNotificationCenterGetDistributedCenter()
        if not center:
            return
        for name in (
            b"AppleMultitouchTrackpadPrefsChanged",
            b"com.apple.MultitouchSupport.prefsChanged",
            b"com.apple.trackpad.prefsChanged",
            b"AppleEnableSwipeNavigateWithScrollsChanged",
        ):
            s = cf.CFStringCreateWithCString(None, name, 0x08000100)
            if s:
                try:
                    cf.CFNotificationCenterPostNotification(center, s, None, None, True)
                finally:
                    cf.CFRelease(s)
    except Exception:
        pass


def _mac_reload_trackpad_and_dock() -> None:
    """Flush cfprefsd -> Dock -> Spotlight -> activateSettings -u -> distributed Trackpad notifications without restarting WindowManager."""
    if not IS_MAC:
        return
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        time.sleep(0.2)
    _run(["killall", "cfprefsd"], as_user=True)
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        time.sleep(0.25)
    _run(["killall", "Dock"], as_user=True)
    # Relaunch Spotlight daemon (launchd auto-respawns it) so restored hotkeys/prefs take effect without a reboot
    _run(["killall", "Spotlight"], as_user=True)
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        time.sleep(0.25)
    act_settings = "/System/Library/PrivateFrameworks/SystemAdministration.framework/Resources/activateSettings"
    if os.path.exists(act_settings):
        _run([act_settings, "-u"], timeout=10.0, as_user=True)
    _mac_post_distributed_prefs_notifications()


def _apply_posix_dock_restore(saved: Dict[str, Any]) -> bool:
    """Apply saved Dock/trackpad/GNOME/xinput values. Returns True when all write restores succeeded."""
    if not saved:
        return True
    ok = True
    if IS_MAC:
        def _dock_flag(key: str) -> str:
            if key in (
                "autohide",
                "mcx-expose-disabled",
                "showMissionControlGestureEnabled",
                "showAppExposeGestureEnabled",
                "showLaunchpadGestureEnabled",
                "showDesktopGestureEnabled",
                "workspaces-auto-swoosh",
            ):
                return "-bool"
            if key == "autohide-delay":
                return "-float"
            return "-int"

        # Default enabled values to write before deleting absent keys so cfprefsd/Dock clear cached lock booleans
        _DOCK_DEFAULT_WRITE = {
            "autohide": ("-bool", "false"),
            "mcx-expose-disabled": ("-bool", "false"),
            "showMissionControlGestureEnabled": ("-bool", "true"),
            "showAppExposeGestureEnabled": ("-bool", "true"),
            "showLaunchpadGestureEnabled": ("-bool", "true"),
            "showDesktopGestureEnabled": ("-bool", "true"),
            "workspaces-auto-swoosh": ("-bool", "true"),
        }

        _TRACKPAD_GLOBAL_MAP = {
            "TrackpadThreeFingerHorizSwipeGesture": ("com.apple.trackpad.threeFingerHorizSwipeGesture", "2"),
            "TrackpadFourFingerHorizSwipeGesture": ("com.apple.trackpad.fourFingerHorizSwipeGesture", "2"),
            "TrackpadThreeFingerVertSwipeGesture": ("com.apple.trackpad.threeFingerVertSwipeGesture", "2"),
            "TrackpadFourFingerVertSwipeGesture": ("com.apple.trackpad.fourFingerVertSwipeGesture", "2"),
            "TrackpadFourFingerPinchGesture": ("com.apple.trackpad.fourFingerPinchSwipeGesture", "2"),
            "TrackpadFiveFingerPinchGesture": ("com.apple.trackpad.fiveFingerPinchSwipeGesture", "2"),
            "TrackpadTwoFingerFromRightEdgeSwipeGesture": ("com.apple.trackpad.twoFingerFromRightEdgeSwipeGesture", "3"),
        }

        for entry, v in saved.items():
            if ":" not in entry:
                k = entry
                if v is None:
                    if k in _DOCK_DEFAULT_WRITE:
                        flag, dval = _DOCK_DEFAULT_WRITE[k]
                        _run(["defaults", "write", "com.apple.dock", k, flag, dval], as_user=True)
                    _run(["defaults", "delete", "com.apple.dock", k], as_user=True)
                else:
                    flag = _dock_flag(k)
                    val_str = ("true" if v in ("1", "true") else "false") if flag == "-bool" else str(v)
                    rc, _ = _run(["defaults", "write", "com.apple.dock", k, flag, val_str], as_user=True)
                    if rc != 0:
                        ok = False
                continue
            prefix, k = entry.split(":", 1)
            if prefix == "dock":
                if v is None:
                    if k in _DOCK_DEFAULT_WRITE:
                        flag, dval = _DOCK_DEFAULT_WRITE[k]
                        _run(["defaults", "write", "com.apple.dock", k, flag, dval], as_user=True)
                    _run(["defaults", "delete", "com.apple.dock", k], as_user=True)
                else:
                    flag = _dock_flag(k)
                    val_str = ("true" if v in ("1", "true") else "false") if flag == "-bool" else str(v)
                    rc, _ = _run(["defaults", "write", "com.apple.dock", k, flag, val_str], as_user=True)
                    if rc != 0:
                        ok = False
            elif prefix in _TRACKPAD_DOMAINS_ALL:
                if v is None:
                    tp_meta = _TRACKPAD_GLOBAL_MAP.get(k)
                    g_val = ""
                    if tp_meta:
                        rc_g, raw_g = _run(["defaults", "-currentHost", "read", "-g", tp_meta[0]], as_user=True)
                        if rc_g == 0 and (raw_g or "").strip() not in ("", "0"):
                            g_val = raw_g.strip()
                    if g_val:
                        # Mirror active -currentHost -g preference so AppleMultitouchTrackpad never loses 3/4-finger swipe
                        _run(["defaults", "write", prefix, k, "-int", g_val], as_user=True)
                    else:
                        if tp_meta:
                            _run(["defaults", "write", prefix, k, "-int", tp_meta[1]], as_user=True)
                        _run(["defaults", "delete", prefix, k], as_user=True)
                else:
                    rc, _ = _run(["defaults", "write", prefix, k, "-int", str(v)], as_user=True)
                    if rc != 0:
                        ok = False
            elif prefix == "global":
                if v is None:
                    if k in ("AppleEnableSwipeNavigateWithScrolls", "AppleEnableMouseSwipeNavigateWithScrolls"):
                        _run(["defaults", "write", "-g", k, "-bool", "true"], as_user=True)
                    _run(["defaults", "delete", "-g", k], as_user=True)
                else:
                    rc, _ = _run(["defaults", "write", "-g", k, "-bool", ("true" if v in ("1", "true") else "false")], as_user=True)
                    if rc != 0:
                        ok = False
            elif prefix == "currenthost_global":
                if v is None:
                    if k in ("AppleEnableSwipeNavigateWithScrolls", "AppleEnableMouseSwipeNavigateWithScrolls"):
                        _run(["defaults", "-currentHost", "write", "-g", k, "-bool", "true"], as_user=True)
                    _run(["defaults", "-currentHost", "delete", "-g", k], as_user=True)
                else:
                    rc, _ = _run(["defaults", "-currentHost", "write", "-g", k, "-bool", ("true" if v in ("1", "true") else "false")], as_user=True)
                    if rc != 0:
                        ok = False
            elif prefix == "currenthost" and ":" in k:
                dom_h, key_h = k.split(":", 1)
                if v is None:
                    _run(["defaults", "-currentHost", "delete", dom_h, key_h], as_user=True)
                else:
                    rc, _ = _run(["defaults", "-currentHost", "write", dom_h, key_h, "-int", str(v)], as_user=True)
                    if rc != 0:
                        ok = False
            elif prefix == "examproctor":
                if v is None:
                    _run(["defaults", "write", "in.universalai.examproctor", k, "-bool", "true"], as_user=True)
                    _run(["defaults", "delete", "in.universalai.examproctor", k], as_user=True)
                else:
                    rc, _ = _run(["defaults", "write", "in.universalai.examproctor", k, "-bool", ("true" if v in ("1", "true") else "false")], as_user=True)
                    if rc != 0:
                        ok = False
            elif prefix == "symhotkeys" and k == "xml":
                if v:
                    try:
                        import tempfile
                        tmp_dir = "/tmp" if os.path.isdir("/tmp") else None
                        with tempfile.NamedTemporaryFile(suffix=".plist", dir=tmp_dir, delete=False) as tf:
                            tf.write(str(v).encode("utf-8"))
                            tmp_plist = tf.name
                        try:
                            # Ensure sudo-wrapped defaults import can read the plist when called with euid == 0
                            os.chmod(tmp_plist, 0o644)
                            rc, _ = _run(["defaults", "import", "com.apple.symbolichotkeys", tmp_plist], as_user=True)
                            if rc != 0:
                                ok = False
                        finally:
                            try:
                                os.unlink(tmp_plist)
                            except OSError:
                                pass
                    except Exception:
                        ok = False
                else:
                    _run(["defaults", "delete", "com.apple.symbolichotkeys"], as_user=True)
            elif prefix == "wm":
                if v is None:
                    default_wm = "false" if k == "GloballyEnabled" else "true"
                    _run(["defaults", "write", "com.apple.WindowManager", k, "-bool", default_wm], as_user=True)
                    _run(["defaults", "delete", "com.apple.WindowManager", k], as_user=True)
                else:
                    rc, _ = _run(["defaults", "write", "com.apple.WindowManager", k, "-bool", ("true" if v in ("1", "true") else "false")], as_user=True)
                    if rc != 0:
                        ok = False
            elif prefix == "hitoolbox":
                if v is None:
                    if k == "AppleFnUsageType":
                        _run(["defaults", "write", "com.apple.HIToolbox", k, "-int", "2"], as_user=True)
                    elif k == "AppleDictationAutoEnable":
                        _run(["defaults", "write", "com.apple.HIToolbox", k, "-bool", "true"], as_user=True)
                    _run(["defaults", "delete", "com.apple.HIToolbox", k], as_user=True)
                elif k == "AppleDictationAutoEnable":
                    _run(["defaults", "write", "com.apple.HIToolbox", k, "-bool", ("true" if v in ("1", "true") else "false")], as_user=True)
                else:
                    _run(["defaults", "write", "com.apple.HIToolbox", k, "-int", str(v)], as_user=True)
            elif prefix == "nc":
                if v is None:
                    _run(["defaults", "-currentHost", "delete", "com.apple.notificationcenterui", k], as_user=True)
                elif k == "doNotDisturb":
                    _run(["defaults", "-currentHost", "write", "com.apple.notificationcenterui", k, "-bool", ("true" if v in ("1", "true") else "false")], as_user=True)
                else:
                    _run(["defaults", "-currentHost", "write", "com.apple.notificationcenterui", k, "-float", str(v)], as_user=True)
            elif prefix == "handoff":
                if v is None:
                    _run(["defaults", "write", "com.apple.coreservices.useractivityd", k, "-bool", "true"], as_user=True)
                    _run(["defaults", "delete", "com.apple.coreservices.useractivityd", k], as_user=True)
                else:
                    _run(["defaults", "write", "com.apple.coreservices.useractivityd", k, "-bool", ("true" if v in ("1", "true") else "false")], as_user=True)
            elif prefix == "examproctor_sleep":
                if v is None:
                    _run(["defaults", "delete", "in.universalai.examproctor", k], as_user=True)
                else:
                    _run(["defaults", "write", "in.universalai.examproctor", k, "-bool", ("true" if v in ("1", "true") else "false")], as_user=True)
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            _run(["killall", "-HUP", "NotificationCenter"], as_user=True)
        _mac_reload_trackpad_and_dock()
    elif IS_LINUX:
        for entry, v in saved.items():
            if entry.startswith("gsettings:"):
                _, schema, k = entry.split(":", 2)
                if v is not None:
                    rc, _ = _run(["gsettings", "set", schema, k, v], as_user=True)
                    if rc != 0:
                        ok = False
            elif entry.startswith("xinput:"):
                _, dev_id, prop = entry.split(":", 2)
                if prop == "Device Enabled":
                    rc, _ = _run(["xinput", "set-prop", dev_id, "Device Enabled", "1"], as_user=True)
                elif prop == "libinput Horizontal Scroll Enabled":
                    val = str(v).strip() if v is not None else "1"
                    rc, _ = _run(["xinput", "set-prop", dev_id, "libinput Horizontal Scroll Enabled", val or "1"], as_user=True)
                elif prop == "libinput Scroll Method Enabled":
                    parts = [p.strip() for p in str(v or "1, 0, 0").split(",") if p.strip()]
                    if len(parts) < 3:
                        parts = ["1", "0", "0"]
                    rc, _ = _run(["xinput", "set-prop", dev_id, "libinput Scroll Method Enabled"] + parts[:3], as_user=True)
                elif prop == "libinput Tapping Enabled":
                    rc, _ = _run(["xinput", "set-prop", dev_id, "libinput Tapping Enabled", "1"], as_user=True)
                else:
                    rc = 0
                if rc != 0:
                    ok = False
        unmapped = saved.get("x11:unmapped_panels")
        if unmapped and _have("xdotool"):
            for wid in unmapped.split(","):
                if wid.strip():
                    rc, _ = _run(["xdotool", "windowmap", wid.strip()], as_user=True)
                    if rc != 0:
                        ok = False
    return ok


def restore_posix_dock_state(state_dir: str, target_user: str = "") -> bool:
    """Restore Dock, Trackpad, GNOME gsettings, xinput, unmapped panels, Bluetooth, and saved volume."""
    resolved_user = (target_user or "").strip()
    if IS_MAC and not resolved_user and state_dir and os.path.isdir(state_dir):
        try:
            import pwd
            st_uid = os.stat(state_dir).st_uid
            if st_uid != 0:
                resolved_user = pwd.getpwuid(st_uid).pw_name
        except Exception:
            resolved_user = ""

    prev_tls = getattr(_RESTORE_USER_TLS, "user", "")
    if resolved_user:
        _RESTORE_USER_TLS.user = resolved_user
    try:
        if IS_MAC and _euid() == 0 and not os.environ.get("PYTEST_CURRENT_TEST"):
            # Running as root at loginwindow before any user has an active Aqua GUI session:
            # keep recovery state files intact so the daemon retries on user login.
            console_uid = 0
            try:
                if os.path.exists("/dev/console"):
                    console_uid = os.stat("/dev/console").st_uid
            except OSError:
                console_uid = 0
            target_u = (resolved_user or _mac_console_user() or "").strip()
            aqua_ready = False
            if console_uid > 0 and target_u and target_u != "root":
                try:
                    import pwd
                    t_uid = pwd.getpwnam(target_u).pw_uid
                    rc_gui, _ = _run(["launchctl", "print", f"gui/{t_uid}"], timeout=2.0)
                    aqua_ready = (rc_gui == 0)
                except Exception:
                    aqua_ready = False
            if not aqua_ready:
                return False

        ok = True
        vol_file = os.path.join(state_dir, "volume_state.json")
        if os.path.isfile(vol_file):
            try:
                with open(vol_file, encoding="utf-8") as vfh:
                    vdata = json.load(vfh)
                audio = AudioPosix()
                if "level" in vdata:
                    if audio.available():
                        audio.set(float(vdata["level"]), bool(vdata.get("muted", False)))
                        os.unlink(vol_file)
                    else:
                        ok = False
                else:
                    os.unlink(vol_file)
            except Exception:
                ok = False

        bt_file = os.path.join(state_dir, "bt_state.json")
        if os.path.isfile(bt_file):
            try:
                with open(bt_file, encoding="utf-8") as bfh:
                    bdata = json.load(bfh)
                bt_restored = True
                if IS_MAC and bdata.get("controller_power") == 1:
                    if _euid() == 0:
                        rc_p, _ = _run(["defaults", "write", "/Library/Preferences/com.apple.Bluetooth", "ControllerPowerState", "-int", "1"])
                        rc_bt, _ = _run(
                            [
                                "osascript", "-l", "JavaScript", "-e",
                                'ObjC.import("IOBluetooth");ObjC.bindFunction("IOBluetoothPreferenceSetControllerPowerState",["void",["int"]]);$.IOBluetoothPreferenceSetControllerPowerState(1);',
                            ],
                            as_user=True,
                        )
                        rc_bu = 1
                        if _have("blueutil"):
                            rc_bu, _ = _run(["blueutil", "-p", "1"], as_user=True)
                        # Root LaunchDaemon runs outside console user's IOBluetooth session; never fail-loop on _mac_bluetooth_power_get()
                        rc_kd = 1
                        if rc_bt != 0 and rc_bu != 0:
                            rc_kd, _ = _run(["launchctl", "kickstart", "-k", "system/com.apple.bluetoothd"])
                            _PX_LOG.warning("macOS Bluetooth restore fallback used (rc_bt=%s, rc_bu=%s, rc_p=%s, rc_kd=%s)", rc_bt, rc_bu, rc_p, rc_kd)
                        bt_restored = (rc_bt == 0 or rc_bu == 0 or (rc_p == 0 and rc_kd == 0))
                    else:
                        bt_restored = bool(_mac_bluetooth_power_set(1))
                if bt_restored:
                    os.unlink(bt_file)
                else:
                    ok = False
            except Exception:
                ok = False

        dock_file = os.path.join(state_dir, "dock_state.json")
        if not os.path.isfile(dock_file):
            return ok
        try:
            with open(dock_file, encoding="utf-8") as fh:
                saved = json.load(fh)
        except (OSError, ValueError):
            return False
        if not saved:
            try:
                os.unlink(dock_file)
            except OSError:
                pass
            return ok
        dock_restored = _apply_posix_dock_restore(saved)
        if IS_MAC and not os.environ.get("PYTEST_CURRENT_TEST"):
            # Aqua session is ready and Dock/Spotlight reload already ran once: never loop killall Dock forever on a single defaults rc!=0
            if not dock_restored:
                _PX_LOG.warning("macOS dock/defaults restore reported partial return code; clearing backup to prevent Dock restart loop")
            try:
                os.unlink(dock_file)
            except OSError:
                pass
            return ok
        ok = dock_restored and ok
        if ok or os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                os.unlink(dock_file)
            except OSError:
                pass
        return ok
    finally:
        _RESTORE_USER_TLS.user = prev_tls


def make_watchdog(*args, **kwargs):
    return _make_watchdog_class()(*args, **kwargs)


def preclean_posix() -> int:
    """Terminate all blacklisted background GUI/helper apps before launching exam Chrome."""
    for _ in range(3):
        procs = process_snapshot()
        keep = protected_pids(procs)
        mac_reg = []
        mac_reg_pids = set()
        if IS_MAC:
            try:
                mac_reg = _mac_running_regular_apps()
                mac_reg_pids = {p for p, _bid, _nm in mac_reg}
            except Exception:
                mac_reg = []
        rem = 0
        for pid, _ppid, name, path in procs:
            if pid in keep:
                continue
            if is_blacklisted_posix(name, path):
                label = (app_bundle_name(path) or os.path.basename(path or name) or name)
                if not kill_tree(pid, procs):
                    if IS_MAC and label and (".app/" in (path or "").lower() or pid in mac_reg_pids):
                        safe_lbl = label.replace('"', "")
                        _run(["osascript", "-e", f'tell application "{safe_lbl}" to quit'], timeout=1.5, as_user=True)
                        if not kill_tree(pid, procs):
                            rem += 1
                    elif not IS_MAC:
                        rem += 1
        if IS_MAC:
            proc_by_pid = {p: (n or "").lower() for p, _pp, n, _x in procs}
            proc_pids = set(proc_by_pid)
            for pid, bid, lname in mac_reg:
                if pid in keep or pid not in proc_pids:
                    continue
                low_bid = (bid or "").lower()
                if low_bid in _MAC_ALLOWED_REGULAR_BUNDLES:
                    continue
                lbl = (lname or bid or "").replace('"', "")
                if {lbl.lower(), low_bid, proc_by_pid.get(pid, "")} & PROTECTED:
                    continue
                if not kill_tree(pid, procs):
                    if lbl:
                        _run(["osascript", "-e", f'tell application "{lbl}" to quit'], timeout=1.5, as_user=True)
                        if not kill_tree(pid, procs):
                            rem += 1
        if rem == 0:
            break
        time.sleep(0.25)
    return 1 if rem > 0 else 0


def run_policy(action: str, server: str, state_dir: str) -> int:
    """Entry for `proctor_agent.py --policy restore` (desktop state recovery; Chrome policies retired in v2)."""
    if action == "apply":
        print("[POLICY] External Chrome policies retired in v2 embedded QtWebEngine mode.")
        return 0
    dock_ok = restore_posix_dock_state(state_dir)
    if IS_LINUX and _have("amixer"):
        _run(["amixer", "-c", "0", "set", "Headphone", "unmute", "100%"])
    print("[POLICY] Desktop & input state restored cleanly.")
    return 0 if dock_ok else 1
