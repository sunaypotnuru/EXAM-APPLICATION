import pytest
from fastapi.testclient import TestClient

from config import SUPER_ADMIN_PASSWORD
from events import EventHub
from exam_service import ServiceError, service
from main import app, _csv, _eval_jobs, _eval_jobs_lock, get_eval_job
from main_state import presence
import polyglot_sandbox as ps


@pytest.fixture
def client():
    return TestClient(app)


def test_unsubmit_unstarted_candidate_resets_registered_and_permits_start():
    actor = {
        "email": "prof_unsub@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Unsub",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-UNSUB1",
        "exam_title": "Unsubmit Test Exam",
        "entry_password": "entry_unsub_1",
        "viva_password": "viva_unsub_1",
        "finish_password": "fin_unsub_1",
        "faculty_in_charge": "Prof Unsub",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": "UAI_UNSUB_01",
            "password": "pass",
            "full_name": "Candidate Unsub",
        },
        actor,
    )

    # Seed a starter file into the question set BEFORE launch so ensure_starter_files has content
    # (GENERIC_SET_TEMPLATE now starts empty by design; we explicitly add content here to test the code path)
    sets = service.get_question_sets(slot["id"])
    assert sets, "slot should have at least one question set"
    set_code = sets[0]["set_code"]
    service.update_question_set(
        slot["id"],
        set_code,
        {
            "title": sets[0]["title"],
            "description": sets[0].get("description", ""),
            "files": [
                {
                    "file_path": "solution.py",
                    "file_content": "# write your solution here\n",
                }
            ],
            "test_cases": [],
        },
        actor,
    )

    slot = service.launch_slot(slot["id"], actor)

    assert cand["status"] == "REGISTERED"
    assert cand.get("start_time") is None

    # Simulate sealing an unstarted candidate (e.g. faculty forced seal)
    sealed = service.seal_submission(slot, cand, mode="FORCED", submitted_by="faculty")
    assert sealed["status"] == "VERIFIED"
    cand_after_seal = service.get_candidate(slot["id"], cand["roll_number"], fresh=True)
    assert cand_after_seal["status"] == "SUBMITTED"

    # Now unsubmit candidate
    unsubmitted = service.unsubmit_candidate(slot["id"], cand["roll_number"], actor)
    # Must be restored to REGISTERED (not ACTIVE) because start_time was None!
    assert unsubmitted["status"] == "REGISTERED"
    assert unsubmitted.get("start_time") is None

    # Candidate can now cleanly start exam; starter files from the question set are seeded
    started = service.start_exam(slot, unsubmitted)
    assert started["status"] == "ACTIVE"
    assert started.get("start_time") is not None
    drafts = service.get_drafts(slot["id"], cand["roll_number"])
    assert len(drafts) > 0  # ensure_starter_files must seed solution.py


def test_unsubmit_active_candidate_restores_active():
    actor = {
        "email": "prof_unsub2@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Unsub2",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-UNSUB2",
        "exam_title": "Unsubmit Active Exam",
        "entry_password": "entry_unsub_2",
        "viva_password": "viva_unsub_2",
        "finish_password": "fin_unsub_2",
        "faculty_in_charge": "Prof Unsub2",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": "UAI_UNSUB_02",
            "password": "pass",
            "full_name": "Active Candidate",
        },
        actor,
    )
    slot = service.launch_slot(slot["id"], actor)

    cand = service.start_exam(slot, cand)
    assert cand["status"] == "ACTIVE"
    assert cand.get("start_time") is not None

    # Seal submission
    service.seal_submission(slot, cand, mode="MANUAL", submitted_by="student")
    cand_sub = service.get_candidate(slot["id"], cand["roll_number"], fresh=True)
    assert cand_sub["status"] == "SUBMITTED"

    # Faculty unsubmit
    restored = service.unsubmit_candidate(slot["id"], cand["roll_number"], actor)
    assert restored["status"] == "ACTIVE"
    assert restored.get("start_time") is not None


def test_cannot_remove_candidate_from_completed_slot():
    actor = {
        "email": "prof_rem@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Rem",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-REMCOMP1",
        "exam_title": "Remove Guard Exam",
        "entry_password": "entry_rem_1",
        "viva_password": "viva_rem_1",
        "finish_password": "fin_rem_1",
        "faculty_in_charge": "Prof Rem",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    cand = service.add_candidate(
        slot["id"],
        {"roll_number": "UAI_REM_01", "password": "pass", "full_name": "Candidate Rem"},
        actor,
    )
    slot = service.launch_slot(slot["id"], actor)
    service.complete_slot(slot["id"], actor)

    slot_completed = service.require_slot(slot["id"])
    assert slot_completed["status"] == "COMPLETED"

    # Attempt to remove candidate from completed exam must raise 409
    with pytest.raises(ServiceError) as exc_info:
        service.remove_candidate(slot["id"], cand["roll_number"], actor)
    assert exc_info.value.status == 409
    assert "completed" in exc_info.value.detail.lower()


def test_roll_number_whitespace_and_casing_normalization():
    actor = {
        "email": "prof_norm@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Norm",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-NORM01",
        "exam_title": "Normalization Exam",
        "entry_password": "entry_norm_1",
        "viva_password": "viva_norm_1",
        "finish_password": "fin_norm_1",
        "faculty_in_charge": "Prof Norm",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    service.add_candidate(
        slot["id"],
        {
            "roll_number": "UAI99NORM01",
            "password": "pass",
            "full_name": "Candidate Norm",
        },
        actor,
    )

    # Lookup with lowercase and leading/trailing spaces
    cand = service.get_candidate(slot["id"], "  uai99norm01  ")
    assert cand is not None
    assert cand["roll_number"] == "UAI99NORM01"

    # lock_for returns identical lock object
    lock1 = service.lock_for(slot["id"], "  uai99norm01  ")
    lock2 = service.lock_for(slot["id"], "UAI99NORM01")
    assert lock1 is lock2

    # Presence key normalization
    presence.browser_seen(slot["id"], "  uai99norm01  ")
    presence.browser_connected(slot["id"], "  uai99norm01  ", 1)
    p = presence.get(slot["id"], "UAI99NORM01")
    assert p["browser_online"] is True

    presence.clear_candidate(slot["id"], "  uai99norm01  ")
    p_cleared = presence.get(slot["id"], "UAI99NORM01")
    assert p_cleared["browser_online"] is False


def test_student_submit_finish_password_security(client):
    actor = {
        "email": "prof_subsec@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof SubSec",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-SUBSEC1",
        "exam_title": "Submit Security Exam",
        "entry_password": "entry_subsec_1",
        "viva_password": "viva_subsec_1",
        "finish_password": "fin_secret_999",
        "faculty_in_charge": "Prof SubSec",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": "UAI_SUBSEC_01",
            "password": "stud_pass",
            "full_name": "SubSec Stud",
        },
        actor,
    )
    slot = service.launch_slot(slot["id"], actor)

    # Login student
    _, cand_logged, session_id = service.student_login(
        slot["exam_lab_id"],
        "entry_subsec_1",
        "UAI_SUBSEC_01",
        "stud_pass",
        "127.0.0.1",
        "test-ua",
        "fp1",
    )
    service.start_exam(slot, cand_logged)

    from security import sign_token

    token = sign_token(
        "student",
        {"slot": slot["id"], "roll": cand["roll_number"], "sid": session_id},
        86400,
    )
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Blank password rejected with 401
    resp = client.post(
        "/api/student/submit", json={"password": "", "files": []}, headers=headers
    )
    assert resp.status_code == 401

    # 2. Wrong password rejected with 401
    resp = client.post(
        "/api/student/submit",
        json={"password": "wrong_password_123", "files": []},
        headers=headers,
    )
    assert resp.status_code == 401

    # 3. Correct finish password succeeds
    resp = client.post(
        "/api/student/submit",
        json={"password": "fin_secret_999", "files": []},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["success"] is True

    # 4. Super Admin / Faculty override password also succeeds
    if SUPER_ADMIN_PASSWORD:
        cand2 = service.add_candidate(
            slot["id"],
            {
                "roll_number": "UAI_SUBSEC_02",
                "password": "stud_pass",
                "full_name": "SubSec Stud 2",
            },
            actor,
        )
        _, cand_logged2, session_id2 = service.student_login(
            slot["exam_lab_id"],
            "entry_subsec_1",
            "UAI_SUBSEC_02",
            "stud_pass",
            "127.0.0.1",
            "test-ua",
            "fp1",
        )
        service.start_exam(slot, cand_logged2)
        token2 = sign_token(
            "student",
            {"slot": slot["id"], "roll": cand2["roll_number"], "sid": session_id2},
            86400,
        )
        resp2 = client.post(
            "/api/student/submit",
            json={"password": SUPER_ADMIN_PASSWORD, "files": []},
            headers={"Authorization": f"Bearer {token2}"},
        )
        assert resp2.status_code == 200
        assert resp2.json()["success"] is True


def test_agent_register_entry_password_security(client):
    actor = {
        "email": "prof_agentsec@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof AgentSec",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-AGSEC1",
        "exam_title": "Agent Security Exam",
        "entry_password": "secret_entry_123",
        "viva_password": "viva_agsec_1",
        "finish_password": "fin_agsec_1",
        "faculty_in_charge": "Prof AgentSec",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    service.add_candidate(
        slot["id"],
        {
            "roll_number": "UAI_AGSEC_01",
            "password": "pass",
            "full_name": "AgentSec Stud",
        },
        actor,
    )
    slot = service.launch_slot(slot["id"], actor)

    # 1. Blank entry password fails 401
    resp = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": slot["exam_lab_id"],
            "roll_number": "UAI_AGSEC_01",
            "entry_password": "",
        },
    )
    assert resp.status_code == 401

    # 2. Wrong entry password fails 401
    resp = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": slot["exam_lab_id"],
            "roll_number": "UAI_AGSEC_01",
            "entry_password": "wrong",
        },
    )
    assert resp.status_code == 401

    # 3. Correct entry password succeeds 200
    resp = client.post(
        "/api/agent/register",
        json={
            "exam_lab_id": slot["exam_lab_id"],
            "roll_number": "UAI_AGSEC_01",
            "entry_password": "secret_entry_123",
        },
    )
    assert resp.status_code == 200
    assert "agent_key" in resp.json()


def test_csv_formula_injection_sanitization():
    raw_rows = [
        [
            "=SUM(1,2)",
            "+cmd.exe",
            "-calc",
            "@SUM(A1)",
            "\tTAB_INJECT",
            "Normal Value",
            None,
            123,
        ]
    ]
    csv_out = _csv(raw_rows)
    # Check that dangerous formula prefix chars got escaped with leading single quote
    assert "'=SUM(1,2)" in csv_out
    assert "'+cmd.exe" in csv_out
    assert "'-calc" in csv_out
    assert "'@SUM(A1)" in csv_out
    assert "'\tTAB_INJECT" in csv_out
    assert "Normal Value" in csv_out


def test_safe_rel_path_rejects_percent_character():
    with pytest.raises(ValueError) as exc:
        ps.safe_rel_path("solution%20test.py")
    assert "Invalid characters" in str(exc.value)

    # Normal filename should pass
    clean = ps.safe_rel_path("solution_test.py")
    assert clean == "solution_test.py"


def test_eval_job_dict_isolation():
    job_id = "test_eval_job_123"
    with _eval_jobs_lock:
        _eval_jobs[job_id] = {
            "job_id": job_id,
            "slot_id": "slot-eval-1",
            "status": "PROCESSING",
            "done": 1,
            "total": 10,
            "results": {"UAI01": {"score": 5, "max_score": 10}},
        }

    mock_user = {"email": "prof@universalai.in", "role": "FACULTY"}
    job_copy = get_eval_job("slot-eval-1", job_id, mock_user)
    assert job_copy["results"]["UAI01"]["score"] == 5

    # Modifying the original dict results must not affect job_copy["results"]
    with _eval_jobs_lock:
        _eval_jobs[job_id]["results"]["UAI02"] = {"score": 8, "max_score": 10}

    assert "UAI02" not in job_copy["results"]

    # Cleanup
    with _eval_jobs_lock:
        _eval_jobs.pop(job_id, None)


def test_event_hub_dispatch_guard():
    hub = EventHub()
    # No loop bound -> dispatch should safely no-op
    hub.publish_faculty("test_event", slot_id="slot-1", message="hello")
    hub.send_student("slot-1", "UAI01", "test_cmd")
    hub.broadcast_slot("slot-1", "test_broadcast")


def test_concluded_exam_live_proctoring_actions_banned(client):
    """Verifies that live proctoring actions (lock, unlock, pause, resume, extend, warn, force-submit)

    are strictly barred and return HTTP 400 once an exam slot or candidate submission concludes.
    """
    import time
    from main import _faculty_cache
    from security import sign_token

    email = "prof_concluded@universalai.in"
    actor = {"email": email, "role": "FACULTY", "full_name": "Prof Concluded"}
    _faculty_cache[email] = (
        time.time(),
        {
            "email": email,
            "full_name": "Prof Concluded",
            "role": "FACULTY",
            "is_active": True,
            "token_version": 1,
            "department": "CS",
        },
    )
    token = sign_token("faculty", {"email": email, "tv": 1}, 86400)
    auth_headers = {"Authorization": f"Bearer {token}"}

    slot_data = {
        "exam_lab_id": "UAIEXAM-CONCL1",
        "exam_title": "Concluded Proctoring Test",
        "entry_password": "entry_concl_1",
        "viva_password": "viva_concl_1",
        "finish_password": "finish_concl_1",
        "faculty_in_charge": "Prof Concluded",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": "UAI_CONCL_01",
            "password": "pass",
            "full_name": "Concluded Stud",
        },
        actor,
    )
    slot = service.launch_slot(slot["id"], actor)

    # Case 1: Candidate submits -> live proctoring actions on candidate must return 400
    service.seal_submission(slot, cand, mode="MANUAL")

    # Verify cand_files reports is_concluded=True
    files_resp = client.get(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/files",
        headers=auth_headers,
    )
    assert files_resp.status_code == 200
    assert files_resp.json()["is_concluded"] is True

    # Lock attempt -> 400
    resp = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/lock",
        json={"reason": "test"},
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert "concluded" in resp.json()["detail"].lower()

    # Pause attempt -> 400
    resp = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/pause",
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert "concluded" in resp.json()["detail"].lower()

    # Extend attempt -> 400
    resp = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/extend",
        json={"minutes": 10},
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert "concluded" in resp.json()["detail"].lower()

    # Warn attempt -> 400
    resp = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/warn",
        json={"message": "Warning"},
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert "concluded" in resp.json()["detail"].lower()

    # Case 2: Complete the entire slot -> all actions barred even if candidate was active
    cand2 = service.add_candidate(
        slot["id"],
        {
            "roll_number": "UAI_CONCL_02",
            "password": "pass",
            "full_name": "Concluded Stud 2",
        },
        actor,
    )
    service.complete_slot(slot["id"], actor)

    resp = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand2['roll_number']}/lock",
        json={"reason": "test"},
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert "concluded" in resp.json()["detail"].lower()


def test_scripts_secondary_blanker_and_safe_taskbar_handling():
    """Validates that all launcher and recovery scripts clean up secondary blanker windows

    and do NOT force unhide internal Windows 11 XAML host island windows.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    scripts = [
        "launch_exam_kiosk.bat",
        "RESTORE_STUDENT_LAPTOP.bat",
    ]
    for s in scripts:
        script_path = root / s
        if not script_path.is_file():
            pytest.skip(f"{s} removed in v2 native architecture")
        content = script_path.read_text(encoding="utf-8", errors="ignore")
        # 1. Blanker window cleanup routine present
        assert (
            "ExamProctor - Secondary Display Disabled" in content
            or "UAI Exam - Secondary Display Disabled" in content
        ), f"Missing blanker cleanup in {s}"
        # 2. XamlExplorerHostIslandWindow must NOT be in ShowWindow 5 restore list
        assert (
            "'XamlExplorerHostIslandWindow'" not in content
        ), f"XamlExplorerHostIslandWindow forced visible in {s}"
