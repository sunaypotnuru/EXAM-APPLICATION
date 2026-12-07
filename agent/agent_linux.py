"""
Linux Security Watchdog Agent Module.
Direct implementation and wrapper for Linux candidate workstation lockdown:
- Exclusive keyboard grab via evdev (EVIOCGRAB) + uinput virtual device re-injection
- Clean hook release on exit (EVIOCGRAB release + uinput destruction) preventing unresponsive workstation
- Process termination via SIGKILL (kill_tree children-before-parent ordering)
- Remote access & unauthorized application blacklisting (AnyDesk, TeamViewer, Chrome Remote Desktop, VNC, RDP, Discord, Telegram)
- Screen monitoring & multi-monitor enforcement via /sys/class/drm
- Window focus / foreground management via X11 xdotool
- Clipboard clearing via xsel, xclip, wl-copy
- Zero audio disruption (silent background terminations, single concise lockdown alert)
- HMAC-signed heartbeat and telemetry reporting to /api/agent/heartbeat
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

CLIENT_AGENT_DIR = Path(__file__).resolve().parent.parent / "client_agent"
if str(CLIENT_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(CLIENT_AGENT_DIR))

import proctor_agent_posix as px

IS_LINUX = px.IS_LINUX
POSIX_AGENT_VERSION = px.POSIX_AGENT_VERSION
EXAM_BROWSERS = px.EXAM_BROWSERS
BLACKLIST_POSIX = px.BLACKLIST_POSIX
BLACKLIST_WINDOW_TITLES = px.BLACKLIST_WINDOW_TITLES
BLACKLIST_NAME_PATTERNS = px.BLACKLIST_NAME_PATTERNS
LX = px.LX

# Core Linux keyboard guard
LinuxKeyboardGuard = px.LinuxKeyboardGuard
linux_key_policy = px.linux_key_policy

# Function re-exports
is_blacklisted_linux = px.is_blacklisted_posix
count_displays_linux = px.count_displays
kill_tree_linux = px.kill_tree
process_snapshot_linux = px.process_snapshot
protected_pids_linux = px.protected_pids
detect_vm_linux = px.detect_vm
detect_remote_session_linux = px.detect_remote_session

# Base class from proctor_agent_posix
_BasePosixWatchdog = px._make_watchdog_class()


class LinuxWatchdog(_BasePosixWatchdog):
    """Linux-specific implementation of the candidate workstation proctor watchdog."""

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

    def terminate_unauthorized_process(self, pid: int) -> bool:
        """Terminates an unauthorized process and its tree using SIGKILL."""
        procs = px.process_snapshot()
        return px.kill_tree(pid, procs)

    def count_monitors(self) -> int:
        """Returns the number of connected displays via /sys/class/drm."""
        return px.count_displays()


def make_linux_watchdog(
    server: str,
    slot: str,
    roll: str,
    key: str,
    state_dir: Optional[str] = None,
    ca_cert: Optional[str] = None,
) -> LinuxWatchdog:
    """Factory helper to instantiate a LinuxWatchdog."""
    return LinuxWatchdog(server, slot, roll, key, state_dir=state_dir, ca_cert=ca_cert)


__all__ = [
    "IS_LINUX",
    "POSIX_AGENT_VERSION",
    "EXAM_BROWSERS",
    "BLACKLIST_POSIX",
    "BLACKLIST_WINDOW_TITLES",
    "BLACKLIST_NAME_PATTERNS",
    "LX",
    "LinuxKeyboardGuard",
    "linux_key_policy",
    "LinuxWatchdog",
    "make_linux_watchdog",
    "is_blacklisted_linux",
    "count_displays_linux",
    "kill_tree_linux",
    "process_snapshot_linux",
    "protected_pids_linux",
    "detect_vm_linux",
    "detect_remote_session_linux",
]
