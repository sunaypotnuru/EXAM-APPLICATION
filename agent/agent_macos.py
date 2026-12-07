"""
macOS Security Watchdog Agent Module.
Direct implementation and wrapper for macOS candidate workstation lockdown:
- Low-level keyboard hook via CGEventTap (CoreGraphics / CoreFoundation ctypes)
- Clean hook release on exit (CGEventTapEnable(tap, False) + CFRunLoopStop) preventing unresponsive keyboard
- Process termination via SIGKILL and pkill -9 -P (kill_tree children-before-parent ordering)
- Remote access & unauthorized application blacklisting (AnyDesk, TeamViewer, Chrome Remote Desktop, VNC, RDP, Discord, Telegram)
- Screen monitoring & multi-monitor enforcement via Quartz CGGetOnlineDisplayList
- Foreground enforcement via lsappinfo and osascript ensuring Google Chrome kiosk retains focus
- Dock autohide and trackpad swipe gesture suppression & restoration
- Clipboard clearing via pbcopy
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

IS_MAC = px.IS_MAC
POSIX_AGENT_VERSION = px.POSIX_AGENT_VERSION
EXAM_BROWSERS = px.EXAM_BROWSERS
BLACKLIST_POSIX = px.BLACKLIST_POSIX
BLACKLIST_MAC_APPS = px.BLACKLIST_MAC_APPS
BLACKLIST_WINDOW_TITLES = px.BLACKLIST_WINDOW_TITLES
BLACKLIST_NAME_PATTERNS = px.BLACKLIST_NAME_PATTERNS
MAC = px.MAC
MAC_SHIFT = px.MAC_SHIFT
MAC_CTRL = px.MAC_CTRL
MAC_OPT = px.MAC_OPT
MAC_CMD = px.MAC_CMD

# Core macOS event tap
MacEventTap = px.MacEventTap
mac_key_policy = px.mac_key_policy
app_bundle_name = px.app_bundle_name

# Function re-exports
is_blacklisted_macos = px.is_blacklisted_posix
count_displays_macos = px.count_displays
kill_tree_macos = px.kill_tree
process_snapshot_macos = px.process_snapshot
protected_pids_macos = px.protected_pids
detect_vm_macos = px.detect_vm
detect_remote_session_macos = px.detect_remote_session

# Base class from proctor_agent_posix
_BasePosixWatchdog = px._make_watchdog_class()


class MacWatchdog(_BasePosixWatchdog):
    """macOS-specific implementation of the candidate workstation proctor watchdog."""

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
        """Terminates an unauthorized process and its tree using SIGKILL and pkill."""
        procs = px.process_snapshot()
        return px.kill_tree(pid, procs)

    def count_monitors(self) -> int:
        """Returns the number of active displays via Quartz CGGetOnlineDisplayList."""
        return px.count_displays()


def make_mac_watchdog(
    server: str,
    slot: str,
    roll: str,
    key: str,
    state_dir: Optional[str] = None,
    ca_cert: Optional[str] = None,
) -> MacWatchdog:
    """Factory helper to instantiate a MacWatchdog."""
    return MacWatchdog(server, slot, roll, key, state_dir=state_dir, ca_cert=ca_cert)


__all__ = [
    "IS_MAC",
    "POSIX_AGENT_VERSION",
    "EXAM_BROWSERS",
    "BLACKLIST_POSIX",
    "BLACKLIST_MAC_APPS",
    "BLACKLIST_WINDOW_TITLES",
    "BLACKLIST_NAME_PATTERNS",
    "MAC",
    "MAC_SHIFT",
    "MAC_CTRL",
    "MAC_OPT",
    "MAC_CMD",
    "MacEventTap",
    "mac_key_policy",
    "app_bundle_name",
    "MacWatchdog",
    "make_mac_watchdog",
    "is_blacklisted_macos",
    "count_displays_macos",
    "kill_tree_macos",
    "process_snapshot_macos",
    "protected_pids_macos",
    "detect_vm_macos",
    "detect_remote_session_macos",
]
