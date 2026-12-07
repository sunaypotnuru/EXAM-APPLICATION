"""
===============================================================================
EXAMPROCTOR — REAL-TIME EVENT HUB
===============================================================================
In-process publish/subscribe used by the WebSocket channels:
  * faculty subscribers receive anomalies, presence, status and submission
    events (optionally filtered by slot) the moment they happen;
  * student channels receive commands (lock, unlock, pause, time extension,
    broadcast messages, forced submit, session revoked).

publish_* functions are thread-safe: they may be called from FastAPI's worker
thread-pool (synchronous DB code) or from the event loop itself.
===============================================================================
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any, Dict, Optional, Set, Tuple

from database import utcnow


class _Subscriber:
    __slots__ = ("queue", "slot_id")

    def __init__(self, slot_id: Optional[str]):
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=10000)
        self.slot_id = slot_id


class EventHub:
    def __init__(self):
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self._faculty: Set[_Subscriber] = set()
        self._students: Dict[Tuple[str, str], Set[_Subscriber]] = {}
        self._lock = threading.Lock()
        self.dropped_events: int = 0

    @staticmethod
    def _k(slot_id: str, roll: str) -> Tuple[str, str]:
        return (str(slot_id).strip(), (roll or "").strip().upper())

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    # ---- subscription management (event-loop thread) -------------------------
    def subscribe_faculty(self, slot_id: Optional[str] = None) -> _Subscriber:
        clean_sid = str(slot_id).strip() if slot_id else None
        sub = _Subscriber(clean_sid)
        with self._lock:
            self._faculty.add(sub)
        return sub

    def unsubscribe_faculty(self, sub: _Subscriber) -> None:
        with self._lock:
            self._faculty.discard(sub)

    def subscribe_student(self, slot_id: str, roll: str) -> _Subscriber:
        key = self._k(slot_id, roll)
        sub = _Subscriber(key[0])
        with self._lock:
            self._students.setdefault(key, set()).add(sub)
        return sub

    def unsubscribe_student(self, slot_id: str, roll: str, sub: _Subscriber) -> None:
        key = self._k(slot_id, roll)
        with self._lock:
            subs = self._students.get(key)
            if subs:
                subs.discard(sub)
                if not subs:
                    self._students.pop(key, None)

    def student_connection_count(self, slot_id: str, roll: str) -> int:
        key = self._k(slot_id, roll)
        with self._lock:
            return len(self._students.get(key, ()))

    # ---- publishing -------------------------------------------------------------
    def _put(self, sub: _Subscriber, msg: Dict[str, Any]) -> None:
        try:
            sub.queue.put_nowait(msg)
        except asyncio.QueueFull:
            self.dropped_events += 1
            try:
                sub.queue.get_nowait()
                sub.queue.put_nowait(msg)
            except Exception:
                pass

    def _dispatch(self, fn, *args) -> None:
        if self.loop is None or self.loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            fn(*args)
        else:
            try:
                self.loop.call_soon_threadsafe(fn, *args)
            except RuntimeError:
                pass

    def _do_publish_faculty(self, msg: Dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._faculty)
        msg_sid = str(msg.get("slot_id") or "").strip()
        for sub in subs:
            if sub.slot_id and sub.slot_id != msg_sid:
                continue
            self._put(sub, msg)

    def _do_send_student(self, slot_id: str, roll: str, msg: Dict[str, Any]) -> None:
        key = self._k(slot_id, roll)
        with self._lock:
            subs = list(self._students.get(key, ()))
        for sub in subs:
            self._put(sub, msg)

    def _do_broadcast_slot(self, slot_id: str, msg: Dict[str, Any]) -> None:
        clean_sid = str(slot_id).strip()
        with self._lock:
            targets = list(
                {
                    s
                    for (sid, _), subs in self._students.items()
                    if sid == clean_sid
                    for s in subs
                }
            )
        for sub in targets:
            self._put(sub, msg)

    def publish_faculty(self, event: str, slot_id: str = "", **data: Any) -> None:
        msg = {**data, "event": event, "slot_id": slot_id, "at": utcnow()}
        self._dispatch(self._do_publish_faculty, msg)

    def send_student(self, slot_id: str, roll: str, command: str, **data: Any) -> None:
        msg = {**data, "type": command, "at": utcnow()}
        self._dispatch(self._do_send_student, slot_id, roll, msg)

    def broadcast_slot(self, slot_id: str, command: str, **data: Any) -> None:
        msg = {**data, "type": command, "at": utcnow()}
        self._dispatch(self._do_broadcast_slot, slot_id, msg)


hub = EventHub()
