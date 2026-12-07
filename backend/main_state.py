"""
Runtime (in-memory) state shared by the API, WebSockets and the background
proctoring monitor: browser / agent presence per candidate.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional, Tuple

from config import AGENT_TIMEOUT_SECONDS, HEARTBEAT_TIMEOUT_SECONDS

BOOT_TIME = time.time()


class Presence:
    def __init__(self):
        self._browser: Dict[Tuple[str, str], float] = {}
        self._browser_conns: Dict[Tuple[str, str], int] = {}
        self._agent: Dict[Tuple[str, str], float] = {}
        self._agent_info: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._evacuated: Dict[Tuple[str, str], bool] = {}
        self._browser_focus: Dict[Tuple[str, str], bool] = {}
        self._browser_visible: Dict[Tuple[str, str], bool] = {}
        self._browser_fs: Dict[Tuple[str, str], bool] = {}
        self._lock = threading.Lock()
        # last reported state, used by the monitor to emit transitions once
        self.reported_browser: Dict[Tuple[str, str], bool] = {}
        self.reported_agent: Dict[Tuple[str, str], bool] = {}
        self.monitor_last_tick: float = 0.0

    @staticmethod
    def _k(slot_id: str, roll: str) -> Tuple[str, str]:
        return (str(slot_id).strip(), (roll or "").strip().upper())

    def record_monitor_tick(self) -> None:
        self.monitor_last_tick = time.time()

    def get_reported_agent(self, slot_id: str, roll: str) -> Optional[bool]:
        with self._lock:
            return self.reported_agent.get(self._k(slot_id, roll))

    def set_reported_agent(self, slot_id: str, roll: str, val: bool) -> None:
        with self._lock:
            self.reported_agent[self._k(slot_id, roll)] = val

    def get_reported_browser(
        self, slot_id: str, roll: str, default: bool = True
    ) -> bool:
        with self._lock:
            return self.reported_browser.get(self._k(slot_id, roll), default)

    def set_reported_browser(self, slot_id: str, roll: str, val: bool) -> None:
        with self._lock:
            self.reported_browser[self._k(slot_id, roll)] = val

    def browser_seen(self, slot_id: str, roll: str) -> None:
        with self._lock:
            self._browser[self._k(slot_id, roll)] = time.time()

    def browser_heartbeat(
        self,
        slot_id: str,
        roll: str,
        focus: bool = True,
        visible: bool = True,
        fs: bool = True,
    ) -> None:
        key = self._k(slot_id, roll)
        with self._lock:
            self._browser[key] = time.time()
            self._browser_focus[key] = bool(focus)
            self._browser_visible[key] = bool(visible)
            self._browser_fs[key] = bool(fs)

    def browser_connected(self, slot_id: str, roll: str, delta: int) -> None:
        with self._lock:
            key = self._k(slot_id, roll)
            if delta < 0 and key not in self._browser_conns and key not in self._browser:
                return
            self._browser_conns[key] = max(0, self._browser_conns.get(key, 0) + delta)
            if delta > 0 or self._browser.get(key, 0.0) > 0.0:
                self._browser[key] = time.time()

    def init_offline(self, slot_id: str, roll: str) -> None:
        with self._lock:
            key = self._k(slot_id, roll)
            if key not in self._browser_conns:
                self._browser_conns[key] = 0
            if key not in self._browser:
                self._browser[key] = 0.0

    def agent_seen(self, slot_id: str, roll: str, info: Dict[str, Any]) -> None:
        with self._lock:
            key = self._k(slot_id, roll)
            self._agent[key] = time.time()
            self._agent_info[key] = info

    def agent_gone(self, slot_id: str, roll: str) -> None:
        with self._lock:
            key = self._k(slot_id, roll)
            self._agent.pop(key, None)
            self._agent_info.pop(key, None)
            self.reported_agent.pop(key, None)

    def set_evacuated(self, slot_id: str, roll: str, val: bool) -> None:
        with self._lock:
            key = self._k(slot_id, roll)
            if val:
                self._evacuated[key] = True
            else:
                self._evacuated.pop(key, None)

    def is_evacuated(self, slot_id: str, roll: str) -> bool:
        with self._lock:
            return self._evacuated.get(self._k(slot_id, roll), False)

    def clear_candidate(self, slot_id: str, roll: str) -> None:
        with self._lock:
            key = self._k(slot_id, roll)
            self._browser.pop(key, None)
            self._browser_conns.pop(key, None)
            self._browser_focus.pop(key, None)
            self._browser_visible.pop(key, None)
            self._browser_fs.pop(key, None)
            self._agent.pop(key, None)
            self._agent_info.pop(key, None)
            self._evacuated.pop(key, None)
            self.reported_browser.pop(key, None)
            self.reported_agent.pop(key, None)

    # Alias for backwards compatibility
    student_left = clear_candidate

    def clear_slot(self, slot_id: str) -> None:
        clean_sid = str(slot_id).strip()
        with self._lock:
            keys_to_del = [
                k
                for k in (
                    set(self._browser.keys())
                    | set(self._agent.keys())
                    | set(self._browser_conns.keys())
                    | set(self._evacuated.keys())
                    | set(self.reported_browser.keys())
                    | set(self.reported_agent.keys())
                    | set(self._browser_focus.keys())
                    | set(self._browser_visible.keys())
                    | set(self._browser_fs.keys())
                    | set(self._agent_info.keys())
                )
                if k[0] == clean_sid
            ]
            for k in keys_to_del:
                self._browser.pop(k, None)
                self._browser_conns.pop(k, None)
                self._browser_focus.pop(k, None)
                self._browser_visible.pop(k, None)
                self._browser_fs.pop(k, None)
                self._agent.pop(k, None)
                self._agent_info.pop(k, None)
                self._evacuated.pop(k, None)
                self.reported_browser.pop(k, None)
                self.reported_agent.pop(k, None)

    def get(self, slot_id: str, roll: str) -> Dict[str, Any]:
        now = time.time()
        key = self._k(slot_id, roll)
        with self._lock:
            b = self._browser.get(key, 0)
            conns = self._browser_conns.get(key, 0)
            a = self._agent.get(key, 0)
            info = dict(self._agent_info.get(key) or {})
            evac = self._evacuated.get(key, False)
            focus = self._browser_focus.get(key, True)
            visible = self._browser_visible.get(key, True)
            fullscreen = self._browser_fs.get(key, True)
        return {
            "browser_online": conns > 0 and now - b < HEARTBEAT_TIMEOUT_SECONDS,
            "browser_last_seen": b or None,
            "agent_online": now - a < AGENT_TIMEOUT_SECONDS,
            "agent_last_seen": a or None,
            "agent_info": info,
            "is_evacuated": evac,
            "focus": focus,
            "visible": visible,
            "fullscreen": fullscreen,
        }

    def ws_conns_count(self, slot_id: str, roll: str) -> int:
        with self._lock:
            return self._browser_conns.get(self._k(slot_id, roll), 0)

    def online_count(self, slot_ids: Optional[Any] = None) -> int:
        now = time.time()
        allowed = {str(s).strip() for s in slot_ids} if slot_ids is not None else None
        with self._lock:
            return sum(
                1
                for k, t in self._browser.items()
                if (allowed is None or k[0] in allowed)
                and self._browser_conns.get(k, 0) > 0
                and now - t < HEARTBEAT_TIMEOUT_SECONDS
            )

    def keys(self):
        with self._lock:
            return set(self._browser.keys()) | set(self._agent.keys())


presence = Presence()
