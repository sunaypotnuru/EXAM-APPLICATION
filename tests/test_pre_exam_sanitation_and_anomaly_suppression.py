import uuid
import pytest
from exam_service import service, ServiceError
from main_state import presence


@pytest.fixture
def test_setup():
    uid = uuid.uuid4().hex[:6].upper()
    faculty_user = {
        "email": "faculty@uai.edu",
        "role": "FACULTY",
        "full_name": "Dr. Invigilator",
    }
    slot = service.create_slot(
        {
            "exam_lab_id": f"TEST-SUPP-{uid}",
            "exam_title": "Sanitation Test Lab",
            "faculty_in_charge": "Dr. Invigilator",
            "entry_password": "enter-pw",
            "viva_password": "viva-pw",
            "finish_password": "finish-pw",
            "duration_mins": 90,
            "num_sets": 1,
            "require_agent": True,
            "max_violations": 10,
            "auto_lock": True,
        },
        faculty_user,
    )

    roll = f"CAND-{uid}"
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": roll,
            "full_name": "Sanitation Test Student",
            "password": "cand-pw",
            "assigned_set": "SET_A",
        },
        faculty_user,
    )

    service.launch_slot(slot["id"], faculty_user)
    slot = service.get_slot(slot["id"])
    cand = service.get_candidate(slot["id"], roll)
    return slot, cand


def test_pre_exam_process_kills_are_suppressed_as_info(test_setup):
    slot, cand = test_setup
    assert cand["status"] == "REGISTERED"

    # Pre-exam process killed event while candidate is REGISTERED
    res = service.log_event(
        slot,
        cand,
        "BLACKLISTED_PROCESS_KILLED",
        {
            "process": "chatgpt.exe",
            "detail": "Terminated prohibited application 'chatgpt.exe'",
        },
        source="AGENT",
    )

    # Must be downgraded to INFO with 0 violation points during pre-exam setup
    assert res["severity"] == "INFO"
    assert res["violation_points"] == 0
    assert res["is_locked"] is False


def test_active_exam_process_kills_are_info_events_and_detected_are_critical(
    test_setup,
):
    slot, cand = test_setup

    # Candidate starts exam -> status ACTIVE
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": True})
    cand = service.start_exam(slot, cand)
    assert cand["status"] == "ACTIVE"

    # Terminated background application is an INFO event with 0 violation points (does not inflate anomaly count)
    res = service.log_event(
        slot,
        cand,
        "BLACKLISTED_PROCESS_KILLED",
        {
            "process": "chatgpt.exe",
            "detail": "Terminated prohibited application 'chatgpt.exe'",
        },
        source="AGENT",
    )

    assert res["severity"] == "INFO"
    assert res["violation_points"] == 0
    assert res["is_locked"] is False

    # Unkillable prohibited application running is a CRITICAL anomaly with 3 violation points
    res_detected = service.log_event(
        slot,
        cand,
        "BLACKLISTED_PROCESS_DETECTED",
        {
            "process": "chatgpt.exe",
            "detail": "Prohibited application 'chatgpt.exe' running and cannot be terminated",
        },
        source="AGENT",
    )
    assert res_detected["severity"] == "CRITICAL"
    assert res_detected["violation_points"] == 3
    assert res_detected["is_locked"] is False


def test_start_exam_blocks_until_workstation_is_sanitized(test_setup):
    slot, cand = test_setup
    assert cand["status"] == "REGISTERED"

    # Agent is online, but sanitized is False (prohibited applications still closing)
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": False})

    # Should raise ServiceError 412
    with pytest.raises(ServiceError) as exc_info:
        service.start_exam(slot, cand)
    assert exc_info.value.status == 412
    assert "Prohibited applications are still closing" in str(exc_info.value.detail)

    # Agent reports sanitized is True (all prohibited applications terminated)
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": True})

    started = service.start_exam(slot, cand)
    assert started["status"] == "ACTIVE"


def test_benign_launcher_and_settings_focus_events_do_not_penalize_candidate(
    test_setup,
):
    slot, cand = test_setup

    # Candidate starts exam -> status ACTIVE
    presence.agent_seen(slot["id"], cand["roll_number"], {"sanitized": True})
    cand = service.start_exam(slot, cand)
    assert cand["status"] == "ACTIVE"

    # 1. cmd.exe with Kiosk Launcher title coming to foreground
    res_cmd = service.log_event(
        slot,
        cand,
        "FOREGROUND_APP_CHANGED",
        {
            "process": "cmd.exe",
            "detail": "'cmd.exe' came to the foreground (Administrator:  UAI Lab Examinations - Secure Kiosk Launcher)",
        },
        source="AGENT",
    )
    # Must be 0 violation points and INFO severity
    assert res_cmd["violation_points"] == 0
    assert res_cmd["severity"] == "INFO"
    assert res_cmd["is_locked"] is False

    # 2. ApplicationFrameHost.exe (Windows Settings) coming to foreground
    res_settings = service.log_event(
        slot,
        cand,
        "FOREGROUND_APP_CHANGED",
        {
            "process": "applicationframehost.exe",
            "detail": "'applicationframehost.exe' came to the foreground (Settings)",
        },
        source="AGENT",
    )
    # Must be 0 violation points and INFO severity
    assert res_settings["violation_points"] == 0
    assert res_settings["severity"] == "INFO"
    assert res_settings["is_locked"] is False

    # 3. Explorer / Program Manager desktop swipe transition
    res_explorer = service.log_event(
        slot,
        cand,
        "FOREGROUND_APP_CHANGED",
        {
            "process": "explorer.exe",
            "detail": "'explorer.exe' came to the foreground (Program Manager)",
        },
        source="AGENT",
    )
    assert res_explorer["violation_points"] == 0
    assert res_explorer["severity"] == "INFO"
    assert res_explorer["is_locked"] is False

    # 4. Unauthorized intruder application (e.g. Discord, Notepad) MUST still be penalized with 2 points
    res_intruder = service.log_event(
        slot,
        cand,
        "FOREGROUND_APP_CHANGED",
        {
            "process": "discord.exe",
            "detail": "'discord.exe' came to the foreground (Discord - #general)",
        },
        source="AGENT",
    )
    assert res_intruder["violation_points"] == 2
    assert res_intruder["severity"] == "CRITICAL"
    assert res_intruder["is_locked"] is False
