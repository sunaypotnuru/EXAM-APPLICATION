"""
Cross-Platform Proctoring Agent Orchestration Module.
Provides a unified entry point and abstraction for candidate workstation lockdown
across Windows, Linux, and macOS:

1. Process termination and blacklisting:
   - Windows: taskkill /F /IM and /PID + Win32 TerminateProcess
   - Linux: SIGKILL with children-first tree termination
   - macOS: SIGKILL + pkill -9 -P fallback

2. Remote access tool detection:
   - AnyDesk, TeamViewer, Chrome Remote Desktop (chrome-remote-desktop-host, remoting-me2me-host),
     VNC (vncserver, tigervnc, tightvnc, x11vnc, realvnc), RDP (mstsc, xrdp, remmina, freerdp),
     Discord, Telegram, WhatsApp, Slack, Zoom, and AI cheating tools.

3. Screen monitoring & multi-monitor enforcement:
   - Windows: EnumDisplayMonitors + topmost solid black blankers
   - Linux: /sys/class/drm connected port counting
   - macOS: Quartz CGGetOnlineDisplayList

4. Keyboard trap and hook safety:
   - Windows: WH_KEYBOARD_LL with UnhookWindowsHookEx & WM_QUIT
   - Linux: evdev EVIOCGRAB + uinput with fcntl release & UI_DEV_DESTROY
   - macOS: CGEventTap with CGEventTapEnable(tap, False) & CFRunLoopStop
   - Clean shutdown guarantees on SIGINT, SIGTERM, and console close

5. Zero audio disruption:
   - Background application kills, window focus switches, and secondary display detections
     are completely silent. Only a single concise alert sounds if the exam is locked.

6. Heartbeat & telemetry reporting:
   - HMAC-signed heartbeat and telemetry events sent to backend /api/agent/heartbeat.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

# Ensure agent directory and client_agent directory are on sys.path
AGENT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = AGENT_DIR.parent
CLIENT_AGENT_DIR = PROJECT_ROOT / "client_agent"

for p in (str(AGENT_DIR), str(CLIENT_AGENT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import agent_windows
import agent_linux
import agent_macos


def get_current_os() -> str:
    """Returns 'windows', 'linux', or 'macos'."""
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def is_blacklisted(name: str, path: str = "") -> bool:
    """Universal blacklist check across Windows, macOS, and Linux."""
    os_name = get_current_os()
    if os_name == "windows":
        return agent_windows.is_blacklisted_windows(name, path)
    elif os_name == "macos":
        return agent_macos.is_blacklisted_macos(name, path)
    else:
        return agent_linux.is_blacklisted_linux(name, path)


def terminate_unauthorized_process(pid: int, name: str = "", path: str = "") -> bool:
    """Universal unauthorized process termination across Windows, Linux, and macOS."""
    os_name = get_current_os()
    if os_name == "windows":
        try:
            procs = agent_windows.pa._process_snapshot() if hasattr(agent_windows.pa, "_process_snapshot") else None
            hidden_kw = agent_windows.pa._hidden_spawn_kwargs() if hasattr(agent_windows.pa, "_hidden_spawn_kwargs") else {}
        except Exception:
            procs = None
            hidden_kw = {}
        killed = False
        if name:
            try:
                img = name if name.lower().endswith(".exe") else f"{name}.exe"
                res = subprocess.run(["taskkill", "/F", "/IM", img], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, **hidden_kw)
                if res.returncode == 0:
                    killed = True
            except Exception:
                pass
        try:
            res = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, **hidden_kw)
            if res.returncode == 0:
                killed = True
        except Exception:
            pass
        if not killed and pid:
            try:
                import ctypes
                k32 = ctypes.windll.kernel32
                h = k32.OpenProcess(0x0001, False, int(pid))
                if h:
                    try:
                        if k32.TerminateProcess(h, 1):
                            killed = True
                    finally:
                        k32.CloseHandle(h)
            except Exception:
                pass
        return killed
    elif os_name == "macos":
        # macOS: kill_tree (SIGKILL) + pkill -9 -P
        procs = agent_macos.process_snapshot_macos()
        return agent_macos.kill_tree_macos(pid, procs)
    else:
        # Linux: kill_tree (SIGKILL)
        procs = agent_linux.process_snapshot_linux()
        return agent_linux.kill_tree_linux(pid, procs)


def count_connected_monitors() -> int:
    """Universal active display / monitor detection."""
    os_name = get_current_os()
    if os_name == "windows":
        try:
            import ctypes
            from ctypes import wintypes
            return max(1, ctypes.windll.user32.GetSystemMetrics(80))  # SM_CMONITORS
        except Exception:
            return 1
    elif os_name == "macos":
        return agent_macos.count_displays_macos()
    else:
        return agent_linux.count_displays_linux()


def compute_agent_key(slot_id: str, roll_number: str, secret_key: bytes) -> str:
    """Computes the HMAC-SHA256 signature matching backend/security.py agent_key()."""
    import base64
    msg = f"agent|{slot_id.strip()}|{roll_number.strip().upper()}".encode("utf-8")
    sig = hmac.new(secret_key, msg, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")


def verify_agent_key(slot_id: str, roll_number: str, key: str, secret_key: bytes) -> bool:
    """Verifies candidate agent key against backend secret."""
    expected = compute_agent_key(slot_id, roll_number, secret_key)
    return hmac.compare_digest(expected.encode("utf-8"), (key or "").encode("utf-8", "replace"))


def get_proctor_agent(
    server: str,
    slot_id: str,
    roll_number: str,
    key: str,
    state_dir: Optional[str] = None,
    ca_cert: Optional[str] = None,
) -> Union[agent_windows.WindowsWatchdog, agent_linux.LinuxWatchdog, agent_macos.MacWatchdog]:
    """Universal factory returning the active OS watchdog agent instance."""
    os_name = get_current_os()
    if os_name == "windows":
        return agent_windows.make_windows_watchdog(server, slot_id, roll_number, key, state_dir=state_dir, ca_cert=ca_cert)
    elif os_name == "macos":
        return agent_macos.make_mac_watchdog(server, slot_id, roll_number, key, state_dir=state_dir, ca_cert=ca_cert)
    else:
        return agent_linux.make_linux_watchdog(server, slot_id, roll_number, key, state_dir=state_dir, ca_cert=ca_cert)


__all__ = [
    "get_current_os",
    "is_blacklisted",
    "terminate_unauthorized_process",
    "count_connected_monitors",
    "compute_agent_key",
    "verify_agent_key",
    "get_proctor_agent",
]
