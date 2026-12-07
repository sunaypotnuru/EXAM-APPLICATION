"""
Windows Security Watchdog Agent Module.
Direct implementation and wrapper for Windows candidate workstation lockdown:
- Low-level keyboard hook (WH_KEYBOARD_LL) with 64-bit alignment and graceful unhooking
- Process termination (taskkill /F /IM and /PID, Win32 OpenProcess/TerminateProcess)
- Remote access & unauthorized application blacklisting (AnyDesk, TeamViewer, Chrome Remote Desktop, VNC, RDP, Discord, Telegram)
- Screen monitoring & multi-monitor enforcement with solid black secondary window blankers
- Trackpad multi-finger gesture and edge-swipe suppression
- Zero audio disruption (silent background kills, single concise lockdown alert)
- HMAC-signed heartbeat and telemetry reporting to /api/agent/heartbeat
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CLIENT_AGENT_DIR = Path(__file__).resolve().parent.parent / "client_agent"
if str(CLIENT_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(CLIENT_AGENT_DIR))

import proctor_agent as pa

# Re-export core definitions and classes
AGENT_VERSION = pa.AGENT_VERSION
IS_WINDOWS = pa.IS_WINDOWS
BLACKLIST_PROCESSES = pa.BLACKLIST_PROCESSES
BLACKLIST_WINDOW_TITLES = pa.BLACKLIST_WINDOW_TITLES
BLACKLIST_NAME_PATTERNS = pa.BLACKLIST_NAME_PATTERNS
SYSTEM_PROTECTED_PROCESSES = pa.SYSTEM_PROTECTED_PROCESSES
VK = pa.VK
WH_KEYBOARD_LL = pa.WH_KEYBOARD_LL
KBDLLHOOKSTRUCT = pa.KBDLLHOOKSTRUCT
UAI_KEY_MAGIC = pa.UAI_KEY_MAGIC

# Function re-exports
is_blacklisted_process = pa.is_blacklisted_process


def is_blacklisted_windows(name: str, path: str = "") -> bool:
    """Checks whether a Windows process name or executable path is blacklisted."""
    candidates = []
    if name:
        candidates.append(name)
        if not name.lower().endswith(".exe"):
            candidates.append(f"{name}.exe")
    if path:
        base = os.path.basename(path)
        if base:
            candidates.append(base)
            if not base.lower().endswith(".exe"):
                candidates.append(f"{base}.exe")
    return any(is_blacklisted_process(c) for c in candidates)


kill_task_manager = pa.kill_task_manager
speak = pa.speak
post_json = pa.post_json
_keyboard_proc = pa._keyboard_proc
disable_touchpad_gestures = pa.disable_touchpad_gestures
restore_touchpad_gestures = pa.restore_touchpad_gestures
hide_taskbar_global = pa.hide_taskbar_global
restore_taskbar_global = pa.restore_taskbar_global
restore_topmost_windows = pa.restore_topmost_windows


class WindowsWatchdog(pa.Watchdog):
    """Windows-specific implementation of the candidate workstation proctor watchdog."""

    def __init__(
        self,
        server: str,
        slot_id: str,
        roll_number: str,
        key: str,
        state_dir: Optional[str] = None,
        ca_cert: Optional[str] = None,
    ):
        super().__init__(server, slot_id, roll_number, key, state_dir=state_dir, ca_cert=ca_cert)

    def terminate_unauthorized_process(self, pid: int, image_name: str = "") -> bool:
        """Terminates an unauthorized process and its process tree using taskkill and Win32 TerminateProcess."""
        procs = self._process_snapshot()
        return self._kill_tree(pid, procs, image_name=image_name)

    def count_monitors(self) -> int:
        """Returns the number of active display monitors on Windows."""
        disp = self._audit_displays()
        return int(disp.get("attached_monitors", 1))


def make_windows_watchdog(
    server: str,
    slot: str,
    roll: str,
    key: str,
    state_dir: Optional[str] = None,
    ca_cert: Optional[str] = None,
) -> WindowsWatchdog:
    """Factory helper to instantiate a WindowsWatchdog."""
    return WindowsWatchdog(server, slot, roll, key, state_dir=state_dir, ca_cert=ca_cert)


__all__ = [
    "AGENT_VERSION",
    "IS_WINDOWS",
    "BLACKLIST_PROCESSES",
    "BLACKLIST_WINDOW_TITLES",
    "BLACKLIST_NAME_PATTERNS",
    "SYSTEM_PROTECTED_PROCESSES",
    "VK",
    "WH_KEYBOARD_LL",
    "KBDLLHOOKSTRUCT",
    "UAI_KEY_MAGIC",
    "WindowsWatchdog",
    "make_windows_watchdog",
    "is_blacklisted_process",
    "is_blacklisted_windows",
    "kill_task_manager",
    "speak",
    "post_json",
    "_keyboard_proc",
    "disable_touchpad_gestures",
    "restore_touchpad_gestures",
    "hide_taskbar_global",
    "restore_taskbar_global",
    "restore_topmost_windows",
]
