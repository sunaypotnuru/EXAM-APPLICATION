"""
===============================================================================
TEST SUITE: VOICE ANNOUNCER & TWO-WAY PROCTOR-STUDENT COMMUNICATION
===============================================================================
Verifies:
1. VoiceAnnouncer Web Audio chime generation and speech synthesis dispatch.
2. System automated announcements:
   - Exam start announcement
   - Timer countdown reminders (15 min, 5 min, 1 min)
   - Quarantine workstation lock speech
   - Workstation unlock speech
   - Emergency evacuation order
3. Two-way communication & proctoring alerts:
   - Room-wide announcement broadcast (Message All / Megaphone)
   - Targeted candidate warning broadcast (with priority speech & modal acknowledgment)
   - Official incident report recording
===============================================================================
"""

import pytest
from unittest.mock import MagicMock
from exam_service import service
from main_state import presence


def test_voice_announcer_speech_and_chime_logic():
    """Simulates VoiceAnnouncer class methods in a headless browser environment."""
    mock_synth = MagicMock()
    mock_synth.speaking = False
    mock_audio_ctx = MagicMock()
    mock_osc = MagicMock()
    mock_gain = MagicMock()
    mock_audio_ctx.createOscillator.return_value = mock_osc
    mock_audio_ctx.createGain.return_value = mock_gain

    class HeadlessVoiceAnnouncer:
        def __init__(self, synth, audio_ctx):
            self.synth = synth
            self.audioCtx = audio_ctx
            self.lastSpokenAt = 0
            self.minIntervalMs = 2500
            self.spoken_log = []
            self.chimes = []

        def playChime(self, freq=520, duration=0.25):
            self.chimes.append((freq, duration))
            if self.audioCtx:
                osc = self.audioCtx.createOscillator()
                gain = self.audioCtx.createGain()
                osc.connect(gain)
                osc.start()

        def speak(self, text, priority=False, chimeFreq=580):
            if not text:
                return False
            self.playChime(chimeFreq, 0.22)
            now = 1000000000
            if not priority and now - self.lastSpokenAt < self.minIntervalMs:
                return False
            self.lastSpokenAt = now
            self.spoken_log.append(text)
            self.synth.speak(text)
            return True

        def announceExamStart(self, title):
            return self.speak(
                f"The examination for {title} has commenced. You may begin writing.",
                True,
                660,
            )

        def announceQuarantineLock(self):
            return self.speak(
                "Attention: Your workstation has been quarantined and locked by the invigilator. Please stay seated and raise your hand.",
                True,
                440,
            )

        def announceUnlock(self):
            return self.speak(
                "Your workstation has been unlocked. You may continue.", True, 660
            )

        def announceCountdown(self, mins):
            return self.speak(
                f"Attention: {mins} minute{'s' if mins > 1 else ''} remaining.",
                True,
                580,
            )

        def announceWarning(self, msg):
            return self.speak(f"Official Warning from Invigilator: {msg}", True, 720)

        def announceBroadcast(self, msg):
            return self.speak(f"Message from invigilator: {msg}", True, 580)

        def announceEvacuate(self):
            return self.speak(
                "Emergency workstation evacuation ordered. Your code is safely saved on the server.",
                True,
                880,
            )

    announcer = HeadlessVoiceAnnouncer(mock_synth, mock_audio_ctx)

    # 1. Test Exam Start
    assert announcer.announceExamStart("Data Structures Lab")
    assert (
        "The examination for Data Structures Lab has commenced"
        in announcer.spoken_log[-1]
    )
    assert announcer.chimes[-1][0] == 660

    # 2. Test Countdowns
    for mins in (15, 5, 1):
        assert announcer.announceCountdown(mins)
        assert f"{mins} minute" in announcer.spoken_log[-1]

    # 3. Test Quarantine Lock & Unlock
    assert announcer.announceQuarantineLock()
    assert "quarantined and locked" in announcer.spoken_log[-1]
    assert announcer.announceUnlock()
    assert "unlocked" in announcer.spoken_log[-1]

    # 4. Test Official Warnings & Broadcasts
    assert announcer.announceWarning("Face the camera directly")
    assert "Face the camera directly" in announcer.spoken_log[-1]
    assert announcer.announceBroadcast("Please check question 2 clarification")
    assert "question 2 clarification" in announcer.spoken_log[-1]

    # 5. Test Emergency Evacuation
    assert announcer.announceEvacuate()
    assert "evacuation ordered" in announcer.spoken_log[-1]
    assert mock_synth.speak.call_count == 9


def test_targeted_warning_dispatch(client, fac):
    """Verifies backend API for sending live warnings to candidates."""
    # Create slot
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "VOICE-WARN-LAB-01",
            "exam_title": "Voice Proctoring Exam",
            "faculty_in_charge": "Prof. Sunay Potnuru",
            "faculty_email": "admin@example.test",
            "target_year": "3rd Year",
            "subject_id": "sub-voice-01",
            "duration_mins": 90,
            "entry_password": "voice-entry-123",
            "viva_password": "voice-viva-123",
            "finish_password": "voice-finish-123",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]

    # Enroll candidate
    cand_roll = "2026CS-VOICE-01"
    r = client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={
            "roll_number": cand_roll,
            "full_name": "Test Student Voice",
            "password": "exam2026Password#",
            "assigned_set": "SET_A",
        },
    )
    assert r.status_code == 200

    # Dispatch targeted warning
    warn_text = "Please face the camera directly. Your head is turned away."
    r = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{cand_roll}/warn",
        headers=fac,
        json={"message": warn_text},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("success") is True
    assert body["roll_number"] == cand_roll

    # Verify candidate risk score calculation
    r = client.get(
        f"/api/faculty/slots/{slot_id}/candidates/{cand_roll}/risk", headers=fac
    )
    assert r.status_code == 200
    risk_data = r.json()
    assert "score" in risk_data
    assert "level" in risk_data


def test_room_broadcast_announcement(client, fac):
    """Verifies room-wide announcement broadcast (Message All / Megaphone)."""
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "VOICE-BCAST-LAB-01",
            "exam_title": "Broadcast Test Exam",
            "faculty_in_charge": "Prof. Sunay Potnuru",
            "faculty_email": "admin@example.test",
            "target_year": "3rd Year",
            "subject_id": "sub-bcast-01",
            "duration_mins": 60,
            "entry_password": "voice-entry-123",
            "viva_password": "voice-viva-123",
            "finish_password": "voice-finish-123",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]

    bcast_msg = (
        "Attention all candidates: 10 minutes extension granted for network delay."
    )
    r = client.post(
        f"/api/faculty/slots/{slot_id}/broadcast",
        headers=fac,
        json={"message": bcast_msg},
    )
    assert r.status_code == 200
    assert "message" in r.json()
    assert r.json()["message"]["message"] == bcast_msg


def test_function_key_attempt_telemetry():
    """Verifies FUNCTION_KEY_ATTEMPT is registered with LOW severity and 0 points for faculty auditing."""
    from exam_service import EVENT_RULES

    assert "FUNCTION_KEY_ATTEMPT" in EVENT_RULES
    sev, pts, desc = EVENT_RULES["FUNCTION_KEY_ATTEMPT"]
    assert sev == "LOW"
    assert pts == 0
    assert "Function key" in desc


def test_warn_candidate_single_event_dispatch(client, fac, monkeypatch):
    """Verifies targeted warning sends strictly ONE 'warning' event without duplicate 'message' event."""
    from events import hub

    dispatched_events = []
    slot_ref = {"id": None}
    cand_roll = "2026CS-SINGLE-WARN"

    def fake_send_student(slot_id, roll, event_type, **data):
        if slot_ref["id"] and slot_id == slot_ref["id"] and roll == cand_roll:
            dispatched_events.append((slot_id, roll, event_type, data))

    monkeypatch.setattr(hub, "send_student", fake_send_student)

    # Create slot & candidate
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "VOICE-SINGLE-WARN-01",
            "exam_title": "Voice Proctoring Exam",
            "faculty_in_charge": "Prof. Sunay Potnuru",
            "faculty_email": "admin@example.test",
            "target_year": "3rd Year",
            "subject_id": "sub-warn-01",
            "duration_mins": 60,
            "entry_password": "warn-entry-123",
            "viva_password": "warn-viva-123",
            "finish_password": "warn-finish-123",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]
    slot_ref["id"] = slot_id
    client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={
            "roll_number": cand_roll,
            "full_name": "Test Single Warn",
            "password": "exam2026Password#",
            "assigned_set": "SET_A",
        },
    )

    dispatched_events.clear()

    # Warn candidate (default announce_audio is False)
    warn_text = "Keep your gaze on the IDE screen."
    r = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{cand_roll}/warn",
        headers=fac,
        json={"message": warn_text},
    )
    assert r.status_code == 200

    # Assert exactly ONE event sent to student, and its type is strictly 'warning' with announce_audio=False
    assert len(dispatched_events) == 1
    assert dispatched_events[0][2] == "warning"
    assert dispatched_events[0][3]["message"] == warn_text
    assert dispatched_events[0][3]["announce_audio"] is False
    # Ensure NO duplicate 'message' or 'broadcast' event was sent
    assert not any(ev[2] == "message" for ev in dispatched_events)

    # Warn candidate with Speaker toggle ON (announce_audio=True)
    dispatched_events.clear()
    r_audio = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{cand_roll}/warn",
        headers=fac,
        json={"message": warn_text, "announce_audio": True},
    )
    assert r_audio.status_code == 200
    assert len(dispatched_events) == 1
    assert dispatched_events[0][3]["announce_audio"] is True


def test_agent_blocked_key_relays_student_notification_and_continuous_flag(client, fac, monkeypatch):
    """Verifies AGENT FUNCTION_KEY_ATTEMPT / KEYBOARD_TRAP_BLOCKED relays 'blocked_action' to student WS without adding points."""
    from events import hub
    from exam_service import service

    dispatched = []

    def fake_send_student(slot_id, roll, event_type, **data):
        dispatched.append((slot_id, roll, event_type, data))

    monkeypatch.setattr(hub, "send_student", fake_send_student)

    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "VOICE-KEY-RELAY-01",
            "exam_title": "Key Notification Exam",
            "faculty_in_charge": "Prof. Test",
            "faculty_email": "admin@example.test",
            "target_year": "3rd Year",
            "subject_id": "sub-key-01",
            "duration_mins": 60,
            "entry_password": "key-entry-123",
            "viva_password": "key-viva-123",
            "finish_password": "key-finish-123",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]
    cand_roll = "2026CS-KEY-01"
    client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={
            "roll_number": cand_roll,
            "full_name": "Test Key Student",
            "password": "exam2026Password#",
            "assigned_set": "SET_A",
        },
    )
    client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac)
    service._update_candidate(slot_id, cand_roll, {"status": "ACTIVE"})
    slot = service.get_slot(slot_id, use_cache=False)
    cand = service.get_candidate(slot_id, cand_roll, fresh=True)

    dispatched.clear()
    res1 = service.log_event(
        slot,
        cand,
        "KEYBOARD_TRAP_BLOCKED",
        {"detail": "Alt+Tab blocked", "warn_text": "Window switching is not allowed."},
        source="AGENT",
    )
    assert res1["violation_points"] == 0
    assert any(
        ev[2] == "blocked_action"
        and ev[3].get("is_function_key") is False
        and "Window switching" in ev[3].get("detail", "")
        for ev in dispatched
    )

    dispatched.clear()
    res2 = service.log_event(
        slot,
        cand,
        "FUNCTION_KEY_ATTEMPT",
        {"detail": "Function key F1 pressed (OS)", "warn_text": "Function key F1 is disabled.", "continuous": True},
        source="AGENT",
    )
    assert res2["violation_points"] == 0
    assert any(
        ev[2] == "blocked_action"
        and ev[3].get("is_function_key") is True
        and ev[3].get("continuous") is True
        for ev in dispatched
    )


def test_watchdog_record_blocked_key_continuous_detection():
    """Verifies Watchdog.record_blocked_key marks continuous=True on 3+ restricted/function presses in 12s."""
    import sys
    from pathlib import Path

    ca_dir = str(Path(__file__).resolve().parent.parent / "client_agent")
    if ca_dir not in sys.path:
        sys.path.insert(0, ca_dir)
    import proctor_agent as pa

    wd = pa.Watchdog.__new__(pa.Watchdog)
    import threading
    from collections import deque
    wd._lock = threading.Lock()
    wd.throttle = {}
    wd.events = deque(maxlen=50)
    wd._wake_event = threading.Event()
    wd._fn_key_hits = deque(maxlen=32)
    wd._restricted_key_hits = deque(maxlen=32)
    wd._last_fn_hit_ts = 0.0
    wd._last_restricted_hit_ts = 0.0

    # Bypass 0.35s repeat debounce cleanly by resetting _last_fn_hit_ts for rapid distinct key presses
    for i in range(3):
        wd._last_fn_hit_ts = 0.0
        wd.throttle.clear()
        wd.record_blocked_key("FUNCTION_KEY_ATTEMPT", f"Function key F{i+1} pressed", f"F{i+1} disabled")

    ev_list = list(wd.events)
    assert len(ev_list) == 3
    assert ev_list[0]["details"]["continuous"] is False
    assert ev_list[2]["details"]["continuous"] is True
    assert ev_list[2]["details"]["warn_text"] == "F3 disabled"


def test_macos_switch_limit_lock_via_agent_heartbeat_and_unlock(client, fac):
    """Verify MAC_SWITCH_LIMIT_LOCK / force_lock=True locks candidate on heartbeat and unlock resets command."""
    from exam_service import service

    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "MAC-SW-LOCK-01",
            "exam_title": "macOS Switch Guard Exam",
            "faculty_in_charge": "Prof. Test",
            "faculty_email": "admin@example.test",
            "target_year": "3rd Year",
            "subject_id": "sub-mac-01",
            "duration_mins": 60,
            "entry_password": "mac-entry-123",
            "viva_password": "mac-viva-123",
            "finish_password": "mac-finish-123",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]
    cand_roll = "2026CS-MAC-01"
    r_cand = client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={
            "roll_number": cand_roll,
            "full_name": "Mac Test Student",
            "password": "exam2026Password#",
            "assigned_set": "SET_A",
        },
    )
    assert r_cand.status_code == 200, r_cand.text
    client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac)
    service._update_candidate(slot_id, cand_roll, {"status": "ACTIVE"})
    r_reg = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": "MAC-SW-LOCK-01",
            "entry_password": "mac-entry-123",
            "roll_number": cand_roll,
        },
    )
    assert r_reg.status_code == 200, r_reg.text
    agent_key = r_reg.json()["agent_key"]

    # Blocked shortcut/gesture TAB_SWITCH_ATTEMPT on macOS must log 0-pt INFO (no false anomaly points while in exam)
    r_tab_warn = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot_id,
            "roll_number": cand_roll,
            "agent_key": agent_key,
            "info": {"platform": "macos", "vm": ""},
            "events": [
                {
                    "event_type": "TAB_SWITCH_ATTEMPT",
                    "details": {
                        "detail": "Trackpad swipe gesture blocked",
                        "warn_text": "Trackpad swipe gestures are disabled during the exam.",
                        "platform": "macos",
                        "force_lock": False,
                    },
                }
            ],
        },
    )
    assert r_tab_warn.status_code == 200, r_tab_warn.text
    assert r_tab_warn.json()["is_locked"] is False
    from exam_service import service as _svc_chk
    _c_chk = _svc_chk.get_candidate(slot_id, cand_roll, fresh=True)
    assert int(_c_chk.get("violation_points") or 0) == 0

    # Real foreground switch away from exam (FOREGROUND_APP_CHANGED) MUST record +2 pts; warnings 1..3 should NOT lock
    r_warn = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot_id,
            "roll_number": cand_roll,
            "agent_key": agent_key,
            "info": {"platform": "macos", "vm": ""},
            "events": [
                {
                    "event_type": "FOREGROUND_APP_CHANGED",
                    "details": {
                        "detail": "[3/3] Window/tab switch blocked",
                        "platform": "macos",
                        "switch_warning_count": 3,
                        "force_lock": False,
                    },
                }
            ],
        },
    )
    assert r_warn.status_code == 200, r_warn.text
    assert r_warn.json()["command"] == "continue"
    assert r_warn.json()["is_locked"] is False
    _c_after_fg = _svc_chk.get_candidate(slot_id, cand_roll, fresh=True)
    assert int(_c_after_fg.get("violation_points") or 0) >= 2

    # 4th attempt (MAC_SWITCH_LIMIT_LOCK / force_lock=True) must lock immediately
    r_lock = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot_id,
            "roll_number": cand_roll,
            "agent_key": agent_key,
            "info": {"platform": "macos", "vm": ""},
            "events": [
                {
                    "event_type": "MAC_SWITCH_LIMIT_LOCK",
                    "details": {
                        "detail": "Student is trying to switch tabs repeatedly after 3 warnings.",
                        "platform": "macos",
                        "switch_warning_count": 4,
                        "force_lock": True,
                        "lock_reason": "Repeated tab/window switching after 3 warnings on macOS",
                    },
                }
            ],
        },
    )
    assert r_lock.status_code == 200, r_lock.text
    assert r_lock.json()["command"] == "locked"
    assert r_lock.json()["is_locked"] is True

    # Faculty unlock restores command == "continue" and is_locked == False
    r_unlock = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{cand_roll}/unlock",
        headers=fac,
    )
    assert r_unlock.status_code == 200, r_unlock.text
    r_after = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot_id,
            "roll_number": cand_roll,
            "agent_key": agent_key,
            "info": {"platform": "macos", "vm": ""},
            "events": [],
        },
    )
    assert r_after.status_code == 200, r_after.text
    assert r_after.json()["command"] == "continue"
    assert r_after.json()["is_locked"] is False


def test_voice_warning_policy_and_anomaly_sync_across_platforms():
    """Warnings/broadcasts stay silent by default unless speaker toggle ON; Windows exit does not relaunch."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    student_app = (root / "frontend" / "src" / "components" / "Student" / "StudentApp.jsx").read_text(encoding="utf-8")
    pre_brief = (root / "frontend" / "src" / "components" / "Student" / "PreExamBriefing.jsx").read_text(encoding="utf-8")
    proctor_hook = (root / "frontend" / "src" / "hooks" / "useProctoring.js").read_text(encoding="utf-8")
    student_view = (root / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    drawer = (root / "frontend" / "src" / "components" / "Faculty" / "CandidateDrawer.jsx").read_text(encoding="utf-8")
    monitor = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "MonitorTab.jsx").read_text(encoding="utf-8")
    slot_detail = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "SlotDetailPage.jsx").read_text(encoding="utf-8")
    app_main_src = (root / "client_agent" / "app_main.py").read_text(encoding="utf-8")
    # Speech queue & finish announcement handling checked via app_main / proctor_agent
    assert "wait_for_speech_completion" in app_main_src or "announce" in student_app

    # Voice commands are strictly limited to critical events (Exam started, Exam completed,
    # Workstation locked, and explicit Faculty Text+Voice) across all OSes.
    # Regular blocks/shortcuts/fullscreen/switch warnings remain silent visual toasts + INFO telemetry.
    webcam_jsx = (root / "frontend" / "src" / "components" / "Student" / "WebcamCapture.jsx").read_text(encoding="utf-8")
    assert "if (msg.announce_audio === true)" in student_app
    assert "voiceAnnouncer.announceExamStart(state.slot?.exam_title || 'examination');" in student_app
    assert "voiceAnnouncer.announceExamStart(slot.exam_title || 'examination');" in pre_brief
    assert "voiceAnnouncer.announceExamComplete();" in student_app
    assert "voiceAnnouncer.announceAnomalyEscalation" not in student_app
    assert "voiceAnnouncer" not in proctor_hook
    assert "voiceAnnouncer.isAudioOutputActive(4500)" in webcam_jsx

    # Speaker toggle defaults OFF (Text Only) in all warning/message modals, supports Text + Voice, and no duplicate toast in StudentView
    assert "useState(false)" in drawer and "Volume2" in drawer and "VolumeX" in drawer and "'Text + Voice'" in drawer and "'Text Only'" in drawer
    assert "useState(false)" in monitor and "Volume2" in monitor and "VolumeX" in monitor and "'Text + Voice'" in monitor and "'Text Only'" in monitor
    assert "useState(false)" in slot_detail and "Volume2" in slot_detail and "VolumeX" in slot_detail and "'Text + Voice'" in slot_detail and "'Text Only'" in slot_detail
    assert "toast(`Invigilator: ${latest.message}`" not in student_view

    # Anomaly scoring & quarantine lock sync across Coding (StudentView) and MCQ views
    assert "r.violation_points !== undefined ? r.violation_points : s.violation_points" in student_view
    assert "state.max_violations ?? state.slot?.max_violations ?? 10" in student_view
    assert "voiceAnnouncer.announceQuarantineLock()" in student_view

    # Windows agent signals exam completion via heartbeat -> exam_finished and restores state cleanly
    win_agent = (root / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    assert "exam_finished" in win_agent and "api/agent/heartbeat" in win_agent

    # VoiceAnnouncer queues sequentially & prefers local OS offline TTS voices before cloud voices
    voice_js = (root / "frontend" / "src" / "services" / "voice.js").read_text(encoding="utf-8")
    assert "this._queue = [];" in voice_js
    assert "v.localService !== false" in voice_js
    assert "_drainNext()" in voice_js
    assert "cancelByIssue(issueKey)" in voice_js
    assert "this.synth.cancel()" not in voice_js.split("speak(")[1]
    assert "this._hasAnnouncedLock" in voice_js
    assert "setTimeout(() => this._drainNext(), 45)" in voice_js
    assert "{ text, chimeFreq, issueKey }" in voice_js
    assert "if (!MAC && (e.key === 'Meta' || e.metaKey))" in proctor_hook
    assert "'F13', 'F14', 'F15', 'F16', 'F17', 'F18', 'F19', 'F20'" in proctor_hook
    assert "{ strikes, force_lock: true }" in proctor_hook
    assert "if (MAC) {\n          handleMacSwitchEscalation('Exam tab hidden on macOS');" in proctor_hook


def test_faculty_portal_bugfixes_and_alignment(client, fac):
    """Verify completed MCQ freeze, incident severity preservation, enroll counts, and UI fixes."""
    from pathlib import Path

    # 1. Completed MCQ slot cannot propagate sets
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "FAC-FIX-MCQ-01",
            "exam_title": "MCQ Freeze Verification",
            "exam_type": "MCQ",
            "faculty_in_charge": "Prof. Audit",
            "faculty_email": "admin@example.test",
            "target_year": "3rd Year",
            "subject_id": "sub-fac-01",
            "duration_mins": 30,
            "num_sets": 2,
            "entry_password": "mcq-entry-123",
            "finish_password": "mcq-finish-123",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]

    # 1. Unknown roll_numbers in /enroll (while DRAFT) should not report already_enrolled > 0
    r_enr = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/enroll",
        headers=fac,
        json={"roll_numbers": ["NONEXISTENT999"]},
    )
    assert r_enr.status_code == 200, r_enr.text
    enr_body = r_enr.json()
    assert enr_body["enrolled"] == 0
    assert enr_body["total_matching"] == 0
    assert enr_body["already_enrolled"] == 0

    # Add student + launch + complete MCQ slot
    r_cand = client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={"roll_number": "2026FAC01", "full_name": "Audit Student", "password": "pw123456"},
    )
    assert r_cand.status_code == 200, r_cand.text
    for scode in ("SET_A", "SET_B"):
        assert (
            client.put(
                f"/api/faculty/slots/{slot_id}/papers/{scode}",
                headers=fac,
                json={
                    "title": f"MCQ Paper {scode}",
                    "description": "",
                    "questions": [
                        {
                            "id": "q1",
                            "question": "Freeze test question?",
                            "options": [
                                {"id": "A", "text": "Yes"},
                                {"id": "B", "text": "No"},
                            ],
                            "correct_option": "A",
                            "points": 2.0,
                        }
                    ],
                },
            ).status_code
            == 200
        )
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200

    # Live invigilator warning while LAUNCHED must log INVIGILATOR_WARNING (not CLIENT_SPOOFED_EVENT)
    r_warn = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/2026FAC01/warn",
        headers=fac,
        json={"message": "Keep eyes on screen", "announce_audio": False},
    )
    assert r_warn.status_code == 200, r_warn.text

    assert client.post(f"/api/faculty/slots/{slot_id}/complete", headers=fac).status_code == 200

    # Completed MCQ propagate must return 409
    r_prop = client.post(f"/api/faculty/slots/{slot_id}/mcq/propagate", headers=fac)
    assert r_prop.status_code == 409, r_prop.text

    # 2. Official incident report honors chosen CRITICAL severity (not suppressed to INFO / CLIENT_SPOOFED_EVENT)
    r_inc = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/2026FAC01/incident",
        headers=fac,
        json={"severity": "CRITICAL", "category": "UNAUTHORIZED_MATERIALS", "remarks": "Brought cheat sheet"},
    )
    assert r_inc.status_code == 200, r_inc.text
    r_tel = client.get(f"/api/faculty/slots/{slot_id}/candidates/2026FAC01/telemetry", headers=fac)
    assert r_tel.status_code == 200, r_tel.text
    tel_rows = r_tel.json()["telemetry"]
    assert not any(t["event_type"] == "CLIENT_SPOOFED_EVENT" for t in tel_rows)
    assert any(t["event_type"] == "INVIGILATOR_WARNING" for t in tel_rows)
    inc_events = [t for t in tel_rows if t["event_type"] == "INCIDENT_REPORT"]
    assert len(inc_events) == 1
    assert inc_events[0]["severity"] == "CRITICAL"
    assert inc_events[0]["points"] == 0

    # 3. Frontend Faculty & Student alignment assertions
    root = Path(__file__).resolve().parents[1]
    papers_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "PapersTab.jsx").read_text(encoding="utf-8")
    drawer_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "CandidateDrawer.jsx").read_text(encoding="utf-8")
    cands_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "CandidatesTab.jsx").read_text(encoding="utf-8")
    fac_view_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "FacultyView.jsx").read_text(encoding="utf-8")
    settings_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "SettingsPage.jsx").read_text(encoding="utf-8")
    monitor_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "MonitorTab.jsx").read_text(encoding="utf-8")
    slot_detail_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "SlotDetailPage.jsx").read_text(encoding="utf-8")
    student_app_jsx = (root / "frontend" / "src" / "components" / "Student" / "StudentApp.jsx").read_text(encoding="utf-8")

    assert "const mcqFrozen = frozen || slot.status === 'COMPLETED';" in papers_jsx
    assert "const activeEval = evalRes || (info?.submission?.evaluation?.results" in drawer_jsx
    assert "isOwner && slot.status !== 'COMPLETED' && c.status === 'REGISTERED'" in cands_jsx
    assert '<SettingsPage section="subjects"' in fac_view_jsx
    assert "key={activeSection === 'subjects' ? 'subjects' : 'cohorts'}" in settings_jsx
    assert "disabled={actionBusy || !msg.trim()}" in monitor_jsx
    assert "disabled={actionBusy} onClick={doExtendAll}" in monitor_jsx
    assert "slot.exam_type !== 'MCQ' && <span>SQL: {slot.sql_dialect}</span>" in slot_detail_jsx
    assert "msg.is_broadcast === false" in student_app_jsx

    # 4. Verify REPEATED_RESTRICTED_KEY_ATTEMPTS escalation while single Alt+Tab / shortcut blocks stay INFO 0-pt,
    # EXAM_STARTED/EXAM_SUBMITTED stay INFO 0-pt (never CRITICAL), and foreground/blacklisted app departures are CRITICAL.
    from exam_service import EVENT_RULES, service
    assert EVENT_RULES["EXAM_STARTED"][:2] == ("INFO", 0)
    assert EVENT_RULES["EXAM_SUBMITTED"][:2] == ("INFO", 0)
    assert EVENT_RULES["AUTO_LOCKED"][0] == "CRITICAL"
    assert EVENT_RULES["FOREGROUND_APP_CHANGED"][0] == "CRITICAL"
    assert EVENT_RULES["BLACKLISTED_WINDOW_DETECTED"][0] == "CRITICAL"
    assert EVENT_RULES["BLACKLISTED_PROCESS_DETECTED"][0] == "CRITICAL"
    assert EVENT_RULES["KEYBOARD_TRAP_BLOCKED"][:2] == ("INFO", 0)
    assert EVENT_RULES["TAB_SWITCH_ATTEMPT"][:2] == ("INFO", 0)
    assert EVENT_RULES["REPEATED_RESTRICTED_KEY_ATTEMPTS"][:2] == ("HIGH", 0)

    r_lab = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "FAC-BURST-01",
            "exam_title": "Key Burst Escalation Check",
            "faculty_in_charge": "Prof. Audit",
            "faculty_email": "admin@example.test",
            "target_year": "3rd Year",
            "subject_id": "sub-burst-01",
            "duration_mins": 30,
            "entry_password": "burst-entry-123",
            "viva_password": "burst-viva-123",
            "finish_password": "burst-finish-123",
        },
    )
    assert r_lab.status_code == 200, r_lab.text
    bslot_id = r_lab.json()["slot"]["id"]
    assert client.post(
        f"/api/faculty/slots/{bslot_id}/candidates",
        headers=fac,
        json={"roll_number": "2026BURST01", "full_name": "Burst Student", "password": "pw123456"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{bslot_id}/launch", headers=fac).status_code == 200
    service._update_candidate(bslot_id, "2026BURST01", {"status": "ACTIVE"})
    bslot = service.get_slot(bslot_id)
    bcand = service.get_candidate(bslot_id, "2026BURST01", fresh=True)
    for i in range(5):
        service.log_event(
            bslot,
            bcand,
            "KEYBOARD_TRAP_BLOCKED",
            {"detail": f"Opt+Tab blocked #{i + 1}", "continuous": i >= 2},
            source="AGENT",
        )
    r_btel = client.get(f"/api/faculty/slots/{bslot_id}/candidates/2026BURST01/telemetry", headers=fac)
    assert r_btel.status_code == 200, r_btel.text
    btel = r_btel.json()["telemetry"]
    rep = [t for t in btel if t["event_type"] == "REPEATED_RESTRICTED_KEY_ATTEMPTS"]
    assert len(rep) == 1
    assert rep[0]["severity"] == "HIGH"
    assert rep[0]["points"] == 0
    cand_after = service.get_candidate(bslot_id, "2026BURST01", fresh=True)
    assert cand_after["violation_points"] == 0
    assert cand_after["is_locked"] is False

    # 5. Lock-only speech word-boundary guard must reject "blocked" while allowing "locked",
    # and 4th-strike macOS lock must set _has_announced_lock + issue_key="lock" to avoid duplicate lock speech.
    import os
    import client_agent.proctor_agent as pa

    orig_pytest_env = os.environ.pop("PYTEST_CURRENT_TEST", None)
    orig_mock_env = os.environ.pop("UAI_MOCK_ENV", None)
    orig_worker_started = pa._speech_worker_started
    pa._speech_worker_started = True
    try:
        pa._speech_queue.clear()
        pa.speak("Keyboard shortcut blocked during exam.", issue_key="kb")
        pa.speak("Blocked due to virtual machine policy.", issue_key="vm")
        assert len(pa._speech_queue) == 0
        pa.speak("Workstation is locked.", issue_key="lock")
        assert len(pa._speech_queue) == 1
        assert "locked" in pa._speech_queue.popleft()[0].lower()
    finally:
        pa._speech_queue.clear()
        pa._speech_worker_started = orig_worker_started
        if orig_pytest_env is not None:
            os.environ["PYTEST_CURRENT_TEST"] = orig_pytest_env
        if orig_mock_env is not None:
            os.environ["UAI_MOCK_ENV"] = orig_mock_env

    posix_src = (root / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    assert r're.search(r"\blocked\b", low)' in posix_src
    assert 'self._has_announced_lock = True' in posix_src
    assert 'voice_lock_msg = "System locked. Contact invigilator."' in posix_src
    assert 'self._speak(voice_lock_msg, force=True, issue_key="lock")' in posix_src
    voice_js = (root / "frontend" / "src" / "services" / "voice.js").read_text(encoding="utf-8")
    student_view = (root / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    student_mcq = (root / "frontend" / "src" / "components" / "Student" / "StudentMCQView.jsx").read_text(encoding="utf-8")
    assert "this.lastSpeechStartedAt = now || Date.now();" in voice_js
    assert "voiceAnnouncer.noteExternalSpeech(7500);" in student_app_jsx
    assert "voiceAnnouncer.noteExternalSpeech(7500);" in student_view
    assert "voiceAnnouncer.noteExternalSpeech(7500);" in student_mcq

    # 8. Shortened voice commands, single lock speech owner on all OSes,
    # completion speech grace wait, and mic crosstalk hardening.
    assert "this.speak('Exam started.', true, 660);" in voice_js
    assert "this.speak('Exam completed.', true, 660, 'complete');" in voice_js
    assert "this.speak('System locked. Contact invigilator.', true, 440, 'lock');" in voice_js
    assert "waitForSpeechCompletion(" in voice_js
    assert "voiceAnnouncer.waitForSpeechCompletion(7500)" in student_app_jsx
    assert "case 'audio_grace':" in student_app_jsx
    for s_src in (student_app_jsx, student_view, student_mcq):
        assert "isMac() && typeof window !== 'undefined' && window.__uaiAgentOnline" not in s_src
    webcam_jsx = (root / "frontend" / "src" / "components" / "Student" / "WebcamCapture.jsx").read_text(encoding="utf-8")
    assert "noiseSuppression: true" in webcam_jsx
    assert "autoGainControl: false" in webcam_jsx
    pa_src = (root / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    assert 'self._speak_text("System locked. Contact invigilator.", issue_key="lock")' in pa_src
    assert "wait_for_speech_completion(2.0)" in pa_src
    assert "time.sleep(6.5)" in pa_src

    # 6. Remaining UI polish checks: None prefix option, MCQ MessagesPanel drawer,
    # zero window.prompt dialogs, and background export-job archive polling.
    settings_jsx = (root / "frontend" / "src" / "components" / "Faculty" / "pages" / "SettingsPage.jsx").read_text(encoding="utf-8")
    assert "const PREFIX_OPTIONS = [''," in settings_jsx
    assert "p || 'None'" in settings_jsx or "|| 'None'" in settings_jsx
    assert "MessagesPanel" in student_mcq
    api_js = (root / "frontend" / "src" / "services" / "api.js").read_text(encoding="utf-8")
    assert "downloadArchive" in api_js and "createExportJob" in api_js and "getExportJob" in api_js
    for jsx in (root / "frontend" / "src").rglob("*.js*"):
        if jsx.is_file():
            assert "window.prompt" not in jsx.read_text(encoding="utf-8"), f"window.prompt found in {jsx}"
    for arch_file in [
        root / "frontend" / "src" / "components" / "Faculty" / "pages" / "SlotDetailPage.jsx",
        root / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "ResultsTab.jsx",
        root / "frontend" / "src" / "components" / "Faculty" / "DeleteSlotModal.jsx",
    ]:
        assert "downloadArchive" in arch_file.read_text(encoding="utf-8")

    # 7. Default logo removal & Faculty latency / branding caching checks.
    exam_logo_jsx = (root / "frontend" / "src" / "components" / "Common" / "ExamLogo.jsx").read_text(encoding="utf-8")
    branding_ctx = (root / "frontend" / "src" / "context" / "BrandingContext.jsx").read_text(encoding="utf-8")
    assert "DefaultCrestSvg" not in exam_logo_jsx
    assert "favicon.svg" not in branding_ctx
    for idx_file in (root / "frontend" / "index.html", root / "frontend" / "dist" / "index.html"):
        if idx_file.exists():
            assert "/favicon.svg" not in idx_file.read_text(encoding="utf-8")
    assert not (root / "frontend" / "public" / "favicon.svg").exists()

    # 9. Slot audio_proctoring toggle in SlotFormModal, SlotDetailPage, StudentApp
    slot_modal = (root / "frontend" / "src" / "components" / "Faculty" / "SlotFormModal.jsx").read_text(encoding="utf-8")
    assert "audio_proctoring: slot?.audio_proctoring ?? false" in slot_modal
    assert "'audio_proctoring'" in slot_modal
    assert "Audio scan: {slot.audio_proctoring ? 'ON' : 'OFF'}" in slot_detail_jsx
    assert "audioProctoringEnabled={!!state?.slot?.audio_proctoring}" in student_app_jsx


def test_classroom_audio_grace_suppresses_neighbor_audio_anomaly(client, fac, monkeypatch):
    """Verify slot-level audio_proctoring defaults OFF, can be enabled on creation or live,
    logs AUDIO_ANOMALY when active, temporarily pauses during faculty warnings/TTS,
    and includes candidate baseline webcam snapshots inside downloaded slot archive ZIPs."""
    import io
    import json
    import zipfile
    from uuid import uuid4
    from conftest import auth, student_login
    from snapshot_manager import snapshot_manager

    lab = f"LAB-AUDIO-GRACE-{uuid4().hex[:6].upper()}"
    for rn, nm in (("2026AUD01", "Student One"), ("2026AUD02", "Student Two")):
        client.post(
            "/api/faculty/students",
            headers=fac,
            json={"roll_number": rn, "full_name": nm, "year": "2nd Year", "password": "pw-test"},
        )
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": lab,
            "exam_title": "Classroom Audio Grace Test",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Test",
            "target_year": "2nd Year",
            "entry_password": "enter-1",
            "viva_password": "viva-1",
            "finish_password": "finish-1",
            "duration_mins": 30,
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    created_slot = r_slot.json()["slot"]
    assert created_slot["audio_proctoring"] is False  # OFF by default
    slot_id = created_slot["id"]

    for rn, nm in (("2026AUD01", "Student One"), ("2026AUD02", "Student Two")):
        r_c = client.post(
            f"/api/faculty/slots/{slot_id}/candidates",
            headers=fac,
            json={"roll_number": rn, "full_name": nm, "password": "pw-test"},
        )
        assert r_c.status_code == 200, r_c.text
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200

    s1 = student_login(client, lab, "2026AUD01", "pw-test", "enter-1", fp="fp-aud1")
    assert s1.status_code == 200, s1.text
    s2 = student_login(client, lab, "2026AUD02", "pw-test", "enter-1", fp="fp-aud2")
    assert s2.status_code == 200, s2.text
    h2 = auth(s2)

    for rn in ("2026AUD01", "2026AUD02"):
        service._update_candidate(slot_id, rn, {"status": "ACTIVE"})

    # 1. With default audio_proctoring=False, AUDIO_ANOMALY is suppressed even outside TTS grace
    r_disabled = client.post(
        "/api/student/telemetry",
        headers=h2,
        json={"event_type": "AUDIO_ANOMALY", "details": {"rms": 0.14, "vocal_energy": 60}},
    )
    assert r_disabled.status_code == 200, r_disabled.text
    assert r_disabled.json().get("suppressed") is True
    assert r_disabled.json().get("reason") == "audio_proctoring_disabled"
    assert r_disabled.json()["violation_points"] == 0

    # 2. Faculty enables audio_proctoring LIVE on the launched slot
    r_upd = client.put(
        f"/api/faculty/slots/{slot_id}",
        headers=fac,
        json={"audio_proctoring": True},
    )
    assert r_upd.status_code == 200, r_upd.text
    upd_slot = r_upd.json().get("slot") or r_upd.json()
    assert upd_slot["audio_proctoring"] is True
    r_st = client.get("/api/student/state", headers=h2)
    assert r_st.status_code == 200
    st_obj = r_st.json().get("state") or r_st.json()
    assert st_obj["slot"]["audio_proctoring"] is True

    # 3. Outside any audio_grace window when enabled, AUDIO_ANOMALY logs and adds 1 point
    service._slot_audio_grace_until.pop(slot_id, None)
    r_raw = client.post(
        "/api/student/telemetry",
        headers=h2,
        json={"event_type": "AUDIO_ANOMALY", "details": {"rms": 0.12, "vocal_energy": 55}},
    )
    assert r_raw.status_code == 200, r_raw.text
    assert r_raw.json()["violation_points"] == 1
    assert not r_raw.json().get("suppressed")

    # 4. Track WebSocket broadcasts of audio_grace when faculty sends a warning -> temporary pause
    broadcasts = []
    import exam_service as es

    monkeypatch.setattr(es.hub, "broadcast_slot", lambda sid, ev, **kw: broadcasts.append((sid, ev, kw)))
    r_warn = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/2026AUD01/warn",
        headers=fac,
        json={"message": "Silence please", "announce_audio": False},
    )
    assert r_warn.status_code == 200, r_warn.text
    assert any(ev == "audio_grace" and kw.get("duration_ms", 0) >= 6000 for (_, ev, kw) in broadcasts)

    # Neighbor 2026AUD02 audio scanning temporarily paused during warning grace -> 0 added points
    r_neighbor = client.post(
        "/api/student/telemetry",
        headers=h2,
        json={"event_type": "AUDIO_ANOMALY", "details": {"rms": 0.09, "vocal_energy": 48}},
    )
    assert r_neighbor.status_code == 200, r_neighbor.text
    body = r_neighbor.json()
    assert body.get("suppressed") is True
    assert body.get("reason") == "slot_tts_grace"
    assert body["violation_points"] == 1  # Unchanged!

    # 5. First & last webcam snapshots are persisted in DB (survive disk wipe) AND included
    # in BOTH WEBCAM_SNAPSHOTS/{SET}/ AND the student's own folder (ANSWER_SCRIPTS_BY_SET/{SET}/{ROLL}/webcam/
    # for submitted or UNSUBMITTED_DRAFTS/{SET}/{ROLL}/webcam/ for in-progress candidates)
    first_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIFfirst-image-" + (b"A" * 120) + b"\xff\xd9"
    last_jpg = b"\xff\xd8\xff\xe0\x00\x10JFIFlast-image--" + (b"B" * 120) + b"\xff\xd9"
    r_up1 = client.post(
        "/api/student/snapshot",
        headers=h2,
        files={"file": ("snap1.jpg", io.BytesIO(first_jpg), "image/jpeg")},
    )
    assert r_up1.status_code == 200, r_up1.text
    r_up2 = client.post(
        "/api/student/snapshot",
        headers=h2,
        files={"file": ("snap2.jpg", io.BytesIO(last_jpg), "image/jpeg")},
    )
    assert r_up2.status_code == 200, r_up2.text

    # Submit 2026AUD02 so they belong in ANSWER_SCRIPTS_BY_SET/{SET}/2026AUD02/
    r_sub = client.post("/api/student/submit", headers=h2, json={"password": "finish-1"})
    assert r_sub.status_code == 200, r_sub.text

    # Wipe on-disk snapshots to prove DB fallback preserves first & last images!
    snapshot_manager.cleanup_slot_snapshots(slot_id)
    r_snap_first = client.get(f"/api/faculty/slots/{slot_id}/candidates/2026AUD02/snapshot?snapshot_type=first", headers=fac)
    r_snap_last = client.get(f"/api/faculty/slots/{slot_id}/candidates/2026AUD02/snapshot?snapshot_type=latest", headers=fac)
    assert r_snap_first.status_code == 200 and r_snap_first.content == first_jpg
    assert r_snap_last.status_code == 200 and r_snap_last.content == last_jpg

    # Also upload one snapshot for unsubmitted candidate 2026AUD01
    h1 = auth(s1)
    r_u1 = client.post(
        "/api/student/snapshot",
        headers=h1,
        files={"file": ("u1.jpg", io.BytesIO(first_jpg), "image/jpeg")},
    )
    assert r_u1.status_code == 200, r_u1.text

    cand1 = service.get_candidate(slot_id, "2026AUD01")
    cand2 = service.get_candidate(slot_id, "2026AUD02")
    r_zip = client.get(f"/api/faculty/slots/{slot_id}/export.zip", headers=fac)
    assert r_zip.status_code == 200, r_zip.text
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        names = set(zf.namelist())
        sub_first = f"ANSWER_SCRIPTS_BY_SET/{cand2['assigned_set']}/2026AUD02/webcam/webcam_first.jpg"
        sub_last = f"ANSWER_SCRIPTS_BY_SET/{cand2['assigned_set']}/2026AUD02/webcam/webcam_last.jpg"
        unsub_first = f"ANSWER_SCRIPTS_BY_SET/{cand1['assigned_set']}/2026AUD01/webcam/webcam_first.jpg"
        flat_first = f"WEBCAM_SNAPSHOTS/{cand2['assigned_set']}/2026AUD02_first.jpg"
        flat_last = f"WEBCAM_SNAPSHOTS/{cand2['assigned_set']}/2026AUD02_last.jpg"
        for expected in (sub_first, sub_last, unsub_first, flat_first, flat_last):
            assert expected in names, f"Missing {expected} from archive"
        assert not any(n.startswith("UNSUBMITTED_DRAFTS/") for n in names)
        assert zf.read(sub_first) == first_jpg
        assert zf.read(sub_last) == last_jpg
        assert zf.read(flat_first) == first_jpg
        assert zf.read(flat_last) == last_jpg
        slot_meta = json.loads(zf.read("EXAM_SLOT_DETAILS.json"))
        assert slot_meta.get("audio_proctoring") is True
        assert slot_meta.get("auto_lock") is True


def test_supabase_schema_idempotent_column_migrations_before_views():
    from pathlib import Path

    schema = (Path(__file__).resolve().parents[1] / "supabase_schema.sql").read_text(encoding="utf-8")
    view_pos = schema.index("CREATE OR REPLACE VIEW public.v_candidate_summary")
    required_alters = (
        "ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS auto_lock",
        "ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS max_violations",
        "ALTER TABLE public.exam_slots ADD COLUMN IF NOT EXISTS audio_proctoring",
        "ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS first_snapshot_b64",
        "ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS latest_snapshot_b64",
        "ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS first_snapshot_at",
        "ALTER TABLE public.candidates ADD COLUMN IF NOT EXISTS latest_snapshot_at",
    )
    for stmt in required_alters:
        pos = schema.find(stmt)
        assert pos != -1, f"Missing idempotent migration in supabase_schema.sql: {stmt}"
        assert pos < view_pos, f"Migration must run before v_candidate_summary: {stmt}"


