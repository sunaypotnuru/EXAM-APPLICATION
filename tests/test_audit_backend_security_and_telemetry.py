"""
===============================================================================
TEST SUITE: BACKEND SECURITY & TELEMETRY AUDIT VERIFICATION
===============================================================================
Verifies:
  1. Anomaly Inflation Prevention (Locked workstation suppresses focus/blur/switch spam)
  2. Post-Exam & Evacuation Suppression (No false strikes or agent/browser offline alerts)
  3. Lock/Unlock State Synchronization (Cache invalidation, WebSocket broadcast, status reflection)
  4. Concurrency & Race Conditions (Thread safety, RLock reentrancy, presence locking)
===============================================================================
"""

import threading
import time
import uuid
import pytest

from database import repo
from exam_service import service
from events import hub
from main import _monitor_tick
from main_state import presence


@pytest.fixture
def audit_env():
    uid = uuid.uuid4().hex[:6].upper()
    faculty_user = {
        "email": f"faculty_{uid}@uai.edu",
        "role": "FACULTY",
        "full_name": "Auditor Faculty",
    }
    slot = service.create_slot(
        {
            "exam_lab_id": f"AUDIT-{uid}",
            "exam_title": "Security & Telemetry Audit Slot",
            "faculty_in_charge": "Auditor Faculty",
            "entry_password": "enter-audit-pw",
            "viva_password": "viva-audit-pw",
            "finish_password": "finish-audit-pw",
            "duration_mins": 90,
            "num_sets": 2,
            "auto_lock": True,
            "max_violations": 5,
            "require_agent": True,
        },
        faculty_user,
    )

    roll = f"ROLL-{uid}"
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": roll,
            "full_name": "Audit Candidate",
            "password": "cand-audit-pw",
            "assigned_set": "SET_A",
        },
        faculty_user,
    )

    slot = service.launch_slot(slot["id"], faculty_user)
    cand = service.get_candidate(slot["id"], roll, fresh=True)
    return slot, cand, faculty_user


# =============================================================================
# 1. Anomaly Inflation Prevention Tests
# =============================================================================
def test_locked_workstation_suppresses_anomalies(audit_env):
    slot, cand, faculty_user = audit_env
    # Candidate starts exam -> ACTIVE
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": True})
    cand = service.start_exam(slot, cand)
    assert cand["status"] == "ACTIVE"

    # Faculty locks candidate
    cand = service.set_lock(
        slot["id"], cand["roll_number"], True, faculty_user, "Suspected anomaly"
    )
    assert cand["is_locked"] is True

    suppressed_events = [
        "WINDOW_BLUR",
        "WINDOW_BLUR_RETURN",
        "FOREGROUND_APP_CHANGED",
        "WINDOW_MINIMIZED",
        "LOCKDOWN_THRESHOLD_EXCEEDED",
        "TAB_SWITCH",
        "TAB_SWITCH_RETURN",
    ]

    initial_telem_count = repo.count(
        "security_telemetry",
        {"slot_id": slot["id"], "roll_number": cand["roll_number"]},
    )

    for ev in suppressed_events:
        res = service.log_event(
            slot, cand, ev, {"detail": f"Simulated {ev}"}, source="BROWSER"
        )
        assert res.get("throttled") is True
        assert res.get("is_locked") is True
        assert res.get("violation_points") == 0

    # Ensure no rows were added to security_telemetry for any of these events
    final_telem_count = repo.count(
        "security_telemetry",
        {"slot_id": slot["id"], "roll_number": cand["roll_number"]},
    )
    assert final_telem_count == initial_telem_count

    # Candidate points in DB must still be 0
    refreshed = service.get_candidate(slot["id"], cand["roll_number"], fresh=True)
    assert refreshed.get("violation_points", 0) == 0


def test_locked_workstation_suppression_with_stale_cand_ref(audit_env):
    slot, cand, faculty_user = audit_env
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": True})
    cand = service.start_exam(slot, cand)

    # Save a stale copy of cand where is_locked is False
    stale_cand = dict(cand)
    assert stale_cand["is_locked"] is False

    # Lock candidate in DB
    service.set_lock(
        slot["id"], cand["roll_number"], True, faculty_user, "Lock for test"
    )

    # Call log_event with stale_cand dict: service must recognize current lock state and suppress
    res = service.log_event(
        slot,
        stale_cand,
        "WINDOW_BLUR",
        {"detail": "Window blur with stale ref"},
        source="BROWSER",
    )
    assert res.get("throttled") is True
    assert res.get("is_locked") is True
    assert res.get("violation_points") == 0


# =============================================================================
# 2. Post-Exam & Evacuation Suppression Tests
# =============================================================================
def test_post_exam_submitted_suppresses_offline_and_strikes(audit_env):
    slot, cand, faculty_user = audit_env
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": True})
    cand = service.start_exam(slot, cand)

    # Save a draft and seal submission
    service.save_drafts(
        slot, cand, [{"file_path": "main.py", "file_content": "print('done')"}]
    )
    service.seal_submission(slot, cand, mode="MANUAL", submitted_by="cand")

    submitted_cand = service.get_candidate(slot["id"], cand["roll_number"], fresh=True)
    assert submitted_cand["status"] == "SUBMITTED"

    # Routine disconnects/window closures must be throttled
    post_exam_events = [
        "AGENT_OFFLINE",
        "HEARTBEAT_LOST",
        "PAGE_UNLOAD",
        "WINDOW_MINIMIZED",
        "WINDOW_BLUR",
        "FOREGROUND_APP_CHANGED",
        "NETWORK_OFFLINE",
        "LOCKDOWN_THRESHOLD_EXCEEDED",
        "TAB_SWITCH",
    ]
    for ev in post_exam_events:
        res = service.log_event(
            slot, submitted_cand, ev, {"detail": f"Simulated {ev}"}, source="SERVER"
        )
        assert res.get("throttled") is True

    # Monitor tick must not generate any offline alarms
    initial_alerts = repo.count(
        "security_telemetry",
        {
            "slot_id": slot["id"],
            "roll_number": cand["roll_number"],
            "event_type": ["AGENT_OFFLINE", "HEARTBEAT_LOST"],
        },
    )
    _monitor_tick(scan_deadlines=False)
    final_alerts = repo.count(
        "security_telemetry",
        {
            "slot_id": slot["id"],
            "roll_number": cand["roll_number"],
            "event_type": ["AGENT_OFFLINE", "HEARTBEAT_LOST"],
        },
    )
    assert final_alerts == initial_alerts


def test_evacuation_suppresses_watchdog_alarms(audit_env):
    slot, cand, faculty_user = audit_env
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": True})
    cand = service.start_exam(slot, cand)

    # Evacuate candidate
    service.evacuate_candidate(
        slot["id"], cand["roll_number"], faculty_user, "Hardware malfunction"
    )
    assert presence.is_evacuated(slot["id"], cand["roll_number"]) is True

    evac_cand = service.get_candidate(slot["id"], cand["roll_number"], fresh=True)

    # Calling log_event with AGENT_OFFLINE or HEARTBEAT_LOST must be throttled
    res = service.log_event(
        slot,
        evac_cand,
        "AGENT_OFFLINE",
        {"detail": "Agent stopped on evacuation"},
        source="SERVER",
    )
    assert res.get("throttled") is True

    res2 = service.log_event(
        slot, evac_cand, "HEARTBEAT_LOST", {"detail": "Browser closed"}, source="SERVER"
    )
    assert res2.get("throttled") is True

    # Background monitor must skip evacuated candidate
    _monitor_tick(scan_deadlines=False)
    evac_alerts = repo.count(
        "security_telemetry",
        {
            "slot_id": slot["id"],
            "roll_number": cand["roll_number"],
            "event_type": ["AGENT_OFFLINE", "HEARTBEAT_LOST"],
        },
    )
    assert evac_alerts == 0


# =============================================================================
# 3. Lock/Unlock State Synchronization Tests
# =============================================================================
def test_lock_unlock_state_sync_and_cache_invalidation(audit_env):
    slot, cand, faculty_user = audit_env
    roll = cand["roll_number"]
    presence.agent_seen(slot["id"], roll, {"sanitized": True})
    cand = service.start_exam(slot, cand)

    # 1. Lock candidate
    locked = service.set_lock(
        slot["id"], roll, True, faculty_user, "Invigilator inspection"
    )
    assert locked["is_locked"] is True
    assert "inspection" in locked["lock_reason"]

    # Candidate cache & summary cache should reflect is_locked
    cached = service.get_candidate(slot["id"], roll, fresh=False)
    assert cached["is_locked"] is True

    summaries = service.candidate_summaries(slot["id"])
    s_cand = next(s for s in summaries if s["roll_number"] == roll)
    assert s_cand["is_locked"] is True

    # 2. Unlock candidate
    unlocked = service.set_lock(slot["id"], roll, False, faculty_user)
    assert unlocked["is_locked"] is False
    assert unlocked["violation_points"] == 0
    assert unlocked["lock_reason"] == ""

    # Cache should immediately reflect unlock
    cached_after = service.get_candidate(slot["id"], roll, fresh=False)
    assert cached_after["is_locked"] is False

    summaries_after = service.candidate_summaries(slot["id"])
    s_cand_after = next(s for s in summaries_after if s["roll_number"] == roll)
    assert s_cand_after["is_locked"] is False


def test_auto_lock_on_violation_threshold(audit_env):
    slot, cand, faculty_user = audit_env
    roll = cand["roll_number"]
    presence.agent_seen(slot["id"], roll, {"sanitized": True})
    cand = service.start_exam(slot, cand)

    # max_violations is 5
    # Log critical violation (DEVTOOLS_OPEN has 4 points)
    res1 = service.log_event(
        slot,
        cand,
        "DEVTOOLS_OPEN",
        {"detail": "Devtools detected open"},
        source="BROWSER",
    )
    assert res1["violation_points"] == 4
    assert res1["is_locked"] is False

    # Log second violation (TAB_SWITCH has 2 points -> total 6 >= 5 threshold)
    cand_fresh = service.get_candidate(slot["id"], roll, fresh=True)
    res2 = service.log_event(
        slot, cand_fresh, "TAB_SWITCH", {"detail": "Switched tabs"}, source="BROWSER"
    )
    assert res2["is_locked"] is True
    assert res2["violation_points"] == 6

    # Candidate in DB and cache is now locked
    final_cand = service.get_candidate(slot["id"], roll, fresh=True)
    assert final_cand["is_locked"] is True
    assert "Auto-locked" in final_cand["lock_reason"]


# =============================================================================
# 4. Concurrency & Race Conditions Tests
# =============================================================================
def test_concurrent_lock_and_events(audit_env):
    slot, cand, faculty_user = audit_env
    roll = cand["roll_number"]
    presence.agent_seen(slot["id"], roll, {"sanitized": True})
    cand = service.start_exam(slot, cand)

    errors = []

    def _lock_worker():
        try:
            for _ in range(10):
                service.set_lock(
                    slot["id"], roll, True, faculty_user, "Concurrent lock"
                )
                time.sleep(0.01)
                service.set_lock(slot["id"], roll, False, faculty_user)
                time.sleep(0.01)
        except Exception as exc:
            errors.append(f"Lock worker error: {exc}")

    def _telemetry_worker():
        try:
            for _ in range(20):
                c = service.get_candidate(slot["id"], roll, fresh=False) or cand
                service.log_event(
                    slot, c, "SUSPICIOUS_TYPING", {"detail": "typing"}, source="BROWSER"
                )
                time.sleep(0.01)
        except Exception as exc:
            errors.append(f"Telemetry worker error: {exc}")

    def _draft_worker():
        try:
            for i in range(10):
                c = service.get_candidate(slot["id"], roll, fresh=False) or cand
                if not c.get("is_locked"):
                    try:
                        service.save_drafts(
                            slot,
                            c,
                            [{"file_path": "test.py", "file_content": f"# edit {i}"}],
                        )
                    except Exception:
                        pass
                time.sleep(0.01)
        except Exception as exc:
            errors.append(f"Draft worker error: {exc}")

    threads = [
        threading.Thread(target=_lock_worker),
        threading.Thread(target=_telemetry_worker),
        threading.Thread(target=_draft_worker),
    ]

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    # Candidate should still be in a valid consistent state
    final_cand = service.get_candidate(slot["id"], roll, fresh=True)
    assert final_cand is not None
    assert isinstance(final_cand.get("is_locked"), bool)


def test_presence_thread_safety():
    slot_id = "THREAD-PRESENCE-SLOT"
    rolls = [f"ROLL-{i}" for i in range(10)]
    errors = []

    def _worker(worker_id):
        try:
            for roll in rolls:
                presence.browser_seen(slot_id, roll)
                presence.browser_heartbeat(
                    slot_id, roll, focus=True, visible=True, fs=True
                )
                presence.browser_connected(slot_id, roll, +1)
                presence.agent_seen(slot_id, roll, {"worker": worker_id})
                presence.set_evacuated(slot_id, roll, True)
                _ = presence.is_evacuated(slot_id, roll)
                presence.set_evacuated(slot_id, roll, False)
                _ = presence.get(slot_id, roll)
                presence.browser_connected(slot_id, roll, -1)
        except Exception as exc:
            errors.append(f"Worker {worker_id} error: {exc}")

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    presence.clear_slot(slot_id)


def test_realtime_anomaly_broadcast_and_summary_cache_invalidation(audit_env, monkeypatch):
    """Verify log_event invalidates summary cache even on 0-pt anomalies and emits exact WS counts."""
    import events as ev_mod

    slot, cand, _ = audit_env
    roll = cand["roll_number"]
    presence.agent_seen(slot["id"], roll, {"sanitized": True})
    cand = service.start_exam(slot, cand)

    # Warm summary cache
    initial_summaries = service.candidate_summaries(slot["id"])
    assert slot["id"] in service._summary_cache
    assert next(s for s in initial_summaries if s["roll_number"] == roll)["total_violations"] == 0

    fac_events = []
    stu_events = []
    monkeypatch.setattr(ev_mod.hub, "publish_faculty", lambda event, slot_id="", **data: fac_events.append((event, slot_id, data)))
    monkeypatch.setattr(ev_mod.hub, "send_student", lambda slot_id, r, cmd, **data: stu_events.append((slot_id, r, cmd, data)))

    # Log a 0-point non-INFO anomaly (VOLUME_RESTORED has severity=LOW, points=0)
    cand_fresh = service.get_candidate(slot["id"], roll, fresh=True)
    res = service.log_event(
        slot,
        cand_fresh,
        "VOLUME_RESTORED",
        {"detail": "Workstation volume lowered"},
        source="AGENT",
    )

    # Summary cache must have been invalidated immediately
    assert slot["id"] not in service._summary_cache

    # Updated candidate_summaries must reflect total_violations immediately
    updated_summaries = service.candidate_summaries(slot["id"])
    s_cand = next(s for s in updated_summaries if s["roll_number"] == roll)
    assert s_cand["total_violations"] >= 1
    assert res["total_violations"] == s_cand["total_violations"]

    # Faculty telemetry broadcast includes authoritative counts; student receives instant violation_update
    telem_publishes = [d for ev, sid, d in fac_events if ev == "telemetry" and sid == slot["id"]]
    assert telem_publishes
    payload = telem_publishes[-1]["telemetry"]
    assert payload["total_violations"] == s_cand["total_violations"]
    assert payload["violation_points"] == s_cand["violation_points"]
    assert payload["is_anomaly"] is True

    stu_updates = [d for sid, r, cmd, d in stu_events if cmd == "violation_update" and sid == slot["id"] and r == roll]
    assert stu_updates
    assert stu_updates[-1]["total_violations"] == s_cand["total_violations"]
    assert stu_updates[-1]["violation_points"] == s_cand["violation_points"]


def test_watchdog_report_wakes_heartbeat_immediately():
    """Verify Watchdog.report signals _wake_event so queued anomalies flush without 5s sleep."""
    import sys
    from pathlib import Path

    root = str(Path(__file__).resolve().parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    from client_agent import proctor_agent as pa

    wd = pa.Watchdog.__new__(pa.Watchdog)
    wd.throttle = {}
    wd._lock = threading.Lock()
    wd._wake_event = threading.Event()
    wd.events = pa.deque(maxlen=500)
    assert wd._wake_event.is_set() is False

    wd.report("TAB_SWITCH", "Candidate switched tabs", throttle_s=0)
    assert wd._wake_event.is_set() is True
    assert len(wd.events) == 1


def test_agent_offline_differentiates_agent_kill_vs_simultaneous_sleep(audit_env, monkeypatch):
    """Killing only the agent while browser stays online scores CRITICAL +4; simultaneous laptop sleep/disconnect scores +0 on AGENT_OFFLINE."""
    import main as backend_main
    from datetime import datetime, timedelta, timezone
    from pathlib import Path

    slot, cand, _ = audit_env
    # Case 1: Candidate actively taking exam; browser online, agent killed -> CRITICAL +4
    import sys as _sys
    monkeypatch.setattr(_sys.modules[_monitor_tick.__module__], "BOOT_TIME", time.time() - 600)
    pkey = presence._k(slot["id"], cand["roll_number"])
    presence.clear_candidate(slot["id"], cand["roll_number"])
    presence.browser_connected(slot["id"], cand["roll_number"], 1)
    presence.browser_seen(slot["id"], cand["roll_number"])
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": True})
    cand_active = service.start_exam(slot, cand)
    cand_active = service._update_candidate(
        slot["id"],
        cand["roll_number"],
        {"start_time": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()},
    )
    assert cand_active["status"] == "ACTIVE"
    _monitor_tick(scan_deadlines=False)  # baseline: both browser and agent reported online

    # Expire only agent heartbeat (>25s), keep browser fresh
    with presence._lock:
        presence._agent[pkey] = time.time() - 60
        presence._browser[pkey] = time.time()
    _monitor_tick(scan_deadlines=False)

    t_kill = repo.select(
        "security_telemetry",
        {"slot_id": slot["id"], "roll_number": cand["roll_number"], "event_type": "AGENT_OFFLINE"},
    )
    assert len(t_kill) == 1
    assert t_kill[0]["severity"] == "CRITICAL"
    assert t_kill[0]["points"] == 4
    assert t_kill[0]["details"].get("browser_online") is True
    assert service.get_candidate(slot["id"], cand["roll_number"], fresh=True)["violation_points"] == 4

    # Case 2: Fresh candidate closes laptop / drops Wi-Fi (both browser & agent expire together) -> HEARTBEAT_LOST +2 only, AGENT_OFFLINE INFO +0
    service._update_candidate(
        slot["id"],
        cand["roll_number"],
        {"violation_points": 0, "is_locked": False, "lock_reason": ""},
    )
    repo.delete("security_telemetry", {"slot_id": slot["id"], "roll_number": cand["roll_number"]})
    presence.clear_candidate(slot["id"], cand["roll_number"])
    presence.browser_connected(slot["id"], cand["roll_number"], 1)
    presence.browser_seen(slot["id"], cand["roll_number"])
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": True})
    _monitor_tick(scan_deadlines=False)  # baseline online again
    with presence._lock:
        presence._browser[pkey] = time.time() - 60
        presence._agent[pkey] = time.time() - 60
    _monitor_tick(scan_deadlines=False)

    t_hb = repo.select(
        "security_telemetry",
        {"slot_id": slot["id"], "roll_number": cand["roll_number"], "event_type": "HEARTBEAT_LOST"},
    )
    t_sleep = repo.select(
        "security_telemetry",
        {"slot_id": slot["id"], "roll_number": cand["roll_number"], "event_type": "AGENT_OFFLINE"},
    )
    assert len(t_hb) == 1 and t_hb[0]["points"] == 2
    assert len(t_sleep) == 1
    assert t_sleep[0]["severity"] == "INFO"
    assert t_sleep[0]["points"] == 0
    assert t_sleep[0]["details"].get("simultaneous_disconnect") is True
    assert t_sleep[0]["details"].get("browser_online") is False
    # Must NOT stack +2 +4 = +6 (only +2 from HEARTBEAT_LOST)
    assert service.get_candidate(slot["id"], cand["roll_number"], fresh=True)["violation_points"] == 2
    presence.clear_candidate(slot["id"], cand["roll_number"])

    hook_src = (Path(__file__).resolve().parent.parent / "frontend" / "src" / "hooks" / "useProctoring.js").read_text(encoding="utf-8")
    assert "if (unloading) return;" in hook_src
    assert "navigator.onLine === false" in hook_src
    assert "clearTimeout(unloadTimer)" in hook_src


def test_viva_resume_clears_paused_mcq_session_reset_and_epoch_zero_eviction(monkeypatch):
    """Verify RESUME clears paused MCQ state, session_reset skips HEARTBEAT_LOST, and epoch=0 triggers EVICTED."""
    import sys as _sys
    from datetime import datetime, timedelta, timezone
    from fastapi.testclient import TestClient
    import main as backend_main
    from main import agent_key

    monkeypatch.setattr(_sys.modules[_monitor_tick.__module__], "BOOT_TIME", time.time() - 600)
    uid = uuid.uuid4().hex[:6].upper()
    fac = {"email": f"fac_{uid}@uai.edu", "role": "FACULTY", "full_name": "Viva Fac"}
    slot = service.create_slot(
        {
            "exam_lab_id": f"VIVA-{uid}",
            "exam_title": "MCQ Resume & Epoch Test",
            "faculty_in_charge": "Viva Fac",
            "entry_password": "enter-viva-pw",
            "viva_password": "viva-start-pw",
            "viva_end_password": "viva-end-pw",
            "finish_password": "finish-viva-pw",
            "duration_mins": 60,
            "exam_type": "MCQ",
            "allow_viva_pause": False,
            "require_agent": False,
        },
        fac,
    )
    roll = f"VR-{uid}"
    service.add_candidate(
        slot["id"],
        {"roll_number": roll, "full_name": "Viva Student", "password": "pw", "assigned_set": "SET_A"},
        fac,
    )
    for scode in slot.get("set_codes") or ["SET_A", "SET_B", "SET_C", "SET_D"]:
        service.update_question_set(
            slot["id"],
            scode,
            {
                "title": f"Viva Test {scode}",
                "description": "",
                "questions": [
                    {
                        "id": "vq1",
                        "question": "1 + 1 = ?",
                        "options": [
                            {"id": "A", "text": "1"},
                            {"id": "B", "text": "2"},
                            {"id": "C", "text": "3"},
                            {"id": "D", "text": "4"},
                        ],
                        "correct_option": "B",
                        "points": 1.0,
                    }
                ],
            },
            fac,
        )
    slot = service.launch_slot(slot["id"], fac)
    client = TestClient(backend_main.app)

    login_r = client.post(
        "/api/student/login",
        json={"exam_lab_id": slot["exam_lab_id"], "roll_number": roll, "password": "pw", "entry_password": "enter-viva-pw"},
    )
    assert login_r.status_code == 200, login_r.text
    st_tok = login_r.json()["token"]
    hdrs = {"Authorization": f"Bearer {st_tok}"}
    assert client.post("/api/student/start", json={}, headers=hdrs).status_code == 200

    # Stale paused flag should be rescuable via RESUME even on MCQ / allow_viva_pause=False
    service._update_candidate(slot["id"], roll, {"is_paused": True})
    res_p = client.post("/api/student/viva", json={"action": "PAUSE", "password": "viva-start-pw"}, headers=hdrs)
    assert res_p.status_code == 400
    res_r = client.post("/api/student/viva", json={"action": "RESUME", "password": "viva-end-pw"}, headers=hdrs)
    assert res_r.status_code == 200, res_r.text
    assert service.get_candidate(slot["id"], roll, fresh=True)["is_paused"] is False

    # Reset session bumps epoch >= 1 and sets session_reset; old epoch=0 heartbeat must receive EVICTED,
    # and _monitor_tick must NOT log HEARTBEAT_LOST for reset candidate.
    presence.clear_candidate(slot["id"], roll)
    service.reset_session(slot["id"], roll, fac)
    service._update_candidate(
        slot["id"],
        roll,
        {"status": "ACTIVE", "start_time": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()},
    )
    _monitor_tick(scan_deadlines=False)
    hb_lost = repo.select("security_telemetry", {"slot_id": slot["id"], "roll_number": roll, "event_type": "HEARTBEAT_LOST"})
    assert hb_lost == []

    # Simulate candidate re-enrolling cleanly (clears session_reset while keeping session_epoch >= 1)
    c_now = service.get_candidate(slot["id"], roll, fresh=True)
    ai = dict(c_now.get("agent_info") or {})
    ai.pop("session_reset", None)
    ai["session_epoch"] = max(1, int(ai.get("session_epoch") or 1))
    service._update_candidate(slot["id"], roll, {"agent_info": ai})

    hb_old = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot["id"],
            "roll_number": roll,
            "agent_key": agent_key(slot["id"], roll),
            "info": {"session_epoch": 0},
        },
    )
    assert hb_old.status_code == 200, hb_old.text
    assert hb_old.json()["status"] == "EVICTED"
    assert hb_old.json()["command"] == "exit"

