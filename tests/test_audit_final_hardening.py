import io
import json
import os
import tempfile
import time
import zipfile
import pytest
from fastapi.testclient import TestClient

from config import PROJECT_ROOT, SUPER_ADMIN_EMAIL
from database import repo
from events import EventHub
from exam_service import ServiceError, service
from main import app


def test_clone_slot_distinct_entry_password():
    actor = {
        "email": "prof@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Test",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-CLONETEST1",
        "exam_title": "Original Exam",
        "entry_password": "orig_pass_123",
        "viva_password": "viva_pass_123",
        "finish_password": "fin_pass_123",
        "faculty_in_charge": "Prof Test",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)

    # 1. Clone without providing new password -> should auto-generate a fresh distinct password
    cloned = service.clone_slot(slot["id"], "UAIEXAM-CLONETEST2", actor)
    assert cloned["exam_lab_id"] == "UAIEXAM-CLONETEST2"
    assert cloned["entry_password"] != slot["entry_password"]
    assert len(cloned["entry_password"]) >= 4

    # 2. Clone with explicit new entry password
    cloned2 = service.clone_slot(
        slot["id"], "UAIEXAM-CLONETEST3", actor, entry_password="custom_fresh_pw"
    )
    assert cloned2["entry_password"] == "custom_fresh_pw"


def test_seal_submission_defends_draft_and_clears_session():
    actor = {
        "email": "prof@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Test",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-SEALTEST",
        "exam_title": "Draft Seal Test",
        "entry_password": "enter_pass_123",
        "viva_password": "viva_pass_123",
        "finish_password": "fin_pass_123",
        "faculty_in_charge": "Prof Test",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": "ROLLSEAL01",
            "full_name": "Student Seal",
            "password": "pw123",
            "assigned_set": "SET_A",
        },
        actor,
    )

    # In DRAFT mode, seal_submission must raise 409
    with pytest.raises(ServiceError) as exc:
        service.seal_submission(slot, cand, mode="MANUAL")
    assert exc.value.status == 409

    # Now launch exam
    service.launch_slot(slot["id"], actor)
    slot = service.require_slot(slot["id"])

    # Start candidate exam
    cand = service.start_exam(slot, cand)
    assert cand["status"] == "ACTIVE"
    # Emulate an active session id
    repo.update(
        "candidates",
        {"active_session_id": "active_sess_xyz"},
        {"slot_id": slot["id"], "roll_number": "ROLLSEAL01"},
    )
    cand = service.get_candidate(slot["id"], "ROLLSEAL01", fresh=True)
    assert cand["active_session_id"] == "active_sess_xyz"

    # Seal submission
    sub = service.seal_submission(slot, cand, mode="MANUAL")
    assert sub["status"] == "VERIFIED"

    # Candidate status must be SUBMITTED and active_session_id must be cleared to ""
    cand_after = service.get_candidate(slot["id"], "ROLLSEAL01", fresh=True)
    assert cand_after["status"] == "SUBMITTED"
    assert cand_after["active_session_id"] == ""


def test_unsubmit_candidate_workflow():
    actor = {
        "email": "prof@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Test",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-UNSUBMIT1",
        "exam_title": "Unsubmit Test",
        "entry_password": "enter_pass_123",
        "viva_password": "viva_pass_123",
        "finish_password": "fin_pass_123",
        "faculty_in_charge": "Prof Test",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": "ROLLUNSUB01",
            "full_name": "Student Unsub",
            "password": "pw123",
            "assigned_set": "SET_A",
        },
        actor,
    )
    service.launch_slot(slot["id"], actor)
    slot = service.require_slot(slot["id"])
    cand = service.start_exam(slot, cand)

    # Submit
    service.seal_submission(slot, cand, mode="MANUAL")
    cand = service.get_candidate(slot["id"], "ROLLUNSUB01", fresh=True)
    assert cand["status"] == "SUBMITTED"
    assert (
        len(
            repo.select(
                "final_submissions",
                {"slot_id": slot["id"], "roll_number": "ROLLUNSUB01"},
            )
        )
        == 1
    )

    # Unsubmit candidate
    restored = service.unsubmit_candidate(slot["id"], "ROLLUNSUB01", actor)
    assert restored["status"] == "ACTIVE"
    assert restored["end_time"] is None
    # final_submissions row must be gone
    assert (
        len(
            repo.select(
                "final_submissions",
                {"slot_id": slot["id"], "roll_number": "ROLLUNSUB01"},
            )
        )
        == 0
    )


def test_completed_exam_test_cases_update_resets_scores():
    actor = {
        "email": "prof@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Test",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-SCORETEST",
        "exam_title": "Score Reset Test",
        "entry_password": "enter_pass_123",
        "viva_password": "viva_pass_123",
        "finish_password": "fin_pass_123",
        "faculty_in_charge": "Prof Test",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": "ROLLSCORE01",
            "full_name": "Student Score",
            "password": "pw123",
            "assigned_set": "SET_A",
        },
        actor,
    )
    service.launch_slot(slot["id"], actor)
    slot = service.require_slot(slot["id"])
    cand = service.start_exam(slot, cand)
    service.seal_submission(slot, cand, mode="MANUAL")

    # Mark submission completed and assign an arbitrary score
    service.complete_slot(slot["id"], actor)
    repo.update(
        "final_submissions",
        {"score": 95.0},
        {"slot_id": slot["id"], "roll_number": "ROLLSCORE01"},
    )
    sub = repo.select(
        "final_submissions", {"slot_id": slot["id"], "roll_number": "ROLLSCORE01"}
    )[0]
    assert sub["score"] == 95.0

    # Faculty updates test cases for SET_A
    new_tcs = [
        {
            "name": "New Test 1",
            "stdin": "1\n",
            "expected_output": "1",
            "marks": 10,
            "hidden": False,
        }
    ]
    service.update_question_set(slot["id"], "SET_A", {"test_cases": new_tcs}, actor)

    # Score must be cleared to None to signal re-evaluation
    sub_after = repo.select(
        "final_submissions", {"slot_id": slot["id"], "roll_number": "ROLLSCORE01"}
    )[0]
    assert sub_after["score"] is None


def test_event_hub_dropped_events_and_maxsize():
    hub = EventHub()
    sub = hub.subscribe_faculty()
    assert sub.queue.maxsize == 10000
    assert hub.dropped_events == 0

    # Fill queue to simulate overflow
    for i in range(10000):
        sub.queue.put_nowait({"i": i})

    assert sub.queue.full()
    # Adding one more should increment dropped_events
    hub._put(sub, {"i": 10001})
    assert hub.dropped_events == 1


def test_export_zip_sanitized_test_cases():
    actor = {
        "email": "prof@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Test",
    }
    slot_data = {
        "exam_lab_id": "UAIEXAM-EXPOK1",
        "exam_title": "Export Test Cases Clean",
        "entry_password": "enter_pass_123",
        "viva_password": "viva_pass_123",
        "finish_password": "fin_pass_123",
        "faculty_in_charge": "Prof Test",
        "duration_mins": 60,
    }
    slot = service.create_slot(slot_data, actor)
    # Set public & hidden test cases
    tcs = [
        {
            "name": "Public 1",
            "stdin": "1",
            "expected_output": "1",
            "marks": 5,
            "hidden": False,
        },
        {
            "name": "Hidden Secret",
            "stdin": "99",
            "expected_output": "99",
            "marks": 5,
            "hidden": True,
        },
    ]
    service.update_question_set(slot["id"], "SET_A", {"test_cases": tcs}, actor)

    try:
        from main import _build_export_zip
    except ModuleNotFoundError:
        from backend.main import _build_export_zip
    raw_zip = _build_export_zip(slot["id"])
    zf = zipfile.ZipFile(io.BytesIO(raw_zip))
    namelist = zf.namelist()

    # Plain generic test_cases.json must NOT exist
    assert "QUESTION_PAPERS/SET_A/test_cases.json" not in namelist
    # Instead, properly segregated test cases exist
    assert "QUESTION_PAPERS/SET_A/test_cases_public.json" in namelist
    assert "QUESTION_PAPERS/SET_A/internal_audit_test_cases_all.json" in namelist

    pub_data = json.loads(
        zf.read("QUESTION_PAPERS/SET_A/test_cases_public.json").decode()
    )
    assert len(pub_data) == 1
    assert pub_data[0]["name"] == "Public 1"


def test_health_check_monitor_status():
    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] in ("ok", "degraded")
    assert "version" in data
    assert "database" in data
    assert "monitor" in data


def test_unsubmit_api_endpoint(client, fac):
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-UNSUBAPI",
            "exam_title": "Unsubmit API Test",
            "faculty_in_charge": "Dr. Unsub",
            "entry_password": "enter-unsub",
            "viva_password": "viva-unsub",
            "finish_password": "finish-unsub",
            "duration_mins": 30,
            "num_sets": 1,
            "auto_enroll": False,
        },
    )
    assert r.status_code == 200
    slot = r.json()["slot"]
    sid = slot["id"]

    # Add candidate
    client.post(
        f"/api/faculty/slots/{sid}/candidates",
        headers=fac,
        json={
            "roll_number": "ROLLUNSUB02",
            "full_name": "Unsub Tester",
            "password": "pw",
            "assigned_set": "SET_A",
        },
    )
    # Launch slot
    client.post(f"/api/faculty/slots/{sid}/launch", headers=fac)

    # Candidate starts and submits
    cand_login = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": "UAIEXAM-UNSUBAPI",
            "entry_password": "enter-unsub",
            "roll_number": "ROLLUNSUB02",
            "password": "pw",
        },
    ).json()
    token = cand_login["token"]
    stu_headers = {"Authorization": f"Bearer {token}"}
    client.post("/api/student/start", headers=stu_headers)

    # Save files & submit
    put_res = client.put(
        "/api/student/files",
        headers=stu_headers,
        json={"files": [{"file_path": "solution.py", "file_content": "print('done')"}]},
    )
    assert put_res.status_code == 200
    sub_res = client.post(
        "/api/student/submit", headers=stu_headers, json={"password": "finish-unsub"}
    )
    assert sub_res.status_code == 200

    # Check that candidate is submitted
    cand_data = client.get(f"/api/faculty/slots/{sid}/candidates", headers=fac).json()
    c = next(x for x in cand_data["candidates"] if x["roll_number"] == "ROLLUNSUB02")
    assert c["status"] == "SUBMITTED"

    # Faculty calls unsubmit endpoint
    res = client.post(
        f"/api/faculty/slots/{sid}/candidates/ROLLUNSUB02/unsubmit", headers=fac
    )
    assert res.status_code == 200
    assert res.json()["success"] is True
    assert res.json()["candidate"]["status"] == "ACTIVE"


def test_verify_evidence_size_cap(client, fac):
    # Exceeding 32MB limit should return 413
    huge_data = b"X" * (33 * 1024 * 1024)
    res = client.post(
        "/api/faculty/verify-evidence",
        headers=fac,
        files={
            "file": ("evidence.py", io.BytesIO(huge_data), "application/octet-stream")
        },
    )
    assert res.status_code == 413


def test_upload_students_row_and_size_caps(client, fac):
    # Test row cap (> 5,000 rows)
    header = "roll_number,full_name,department\n"
    rows = "\n".join([f"ROLL_{i},Student {i},CSE" for i in range(5005)])
    csv_bytes = (header + rows).encode("utf-8")

    res = client.post(
        "/api/faculty/students/upload",
        headers=fac,
        files={"file": ("students.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert res.status_code == 400
    assert "5,000" in res.json()["detail"]


def test_main_state_presence_type_hints():
    import typing
    from main_state import Presence

    hints = typing.get_type_hints(Presence.get_reported_agent)
    assert "return" in hints
    assert hints["return"] == typing.Optional[bool]


def test_context_menu_telemetry_rule():
    from exam_service import EVENT_RULES

    assert "CONTEXT_MENU" in EVENT_RULES
    sev, pts, label = EVENT_RULES["CONTEXT_MENU"]
    assert sev == "LOW"
    assert pts == 0
    assert "context menu" in label.lower()


def test_slot_passwords_reveal(client, fac):
    slot_data = {
        "exam_lab_id": "UAIEXAM-REVTEST",
        "exam_title": "Reveal Passwords Test",
        "entry_password": "enter-rev-123",
        "viva_password": "viva-rev-123",
        "finish_password": "fin-rev-123",
        "faculty_in_charge": "Prof Test",
        "duration_mins": 60,
    }
    slot = service.create_slot(
        slot_data, {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"}
    )
    res = client.post(f"/api/faculty/slots/{slot['id']}/passwords/reveal", headers=fac)
    assert res.status_code == 200
    pws = res.json()
    assert pws["entry_password"] == "enter-rev-123"
    assert pws["viva_password"] == "viva-rev-123"
    assert pws["finish_password"] == "fin-rev-123"

    # Verify audit log recorded PASSWORDS_REVEALED
    audit = repo.select(
        "audit_log", {"slot_id": slot["id"], "action": "PASSWORDS_REVEALED"}
    )
    assert len(audit) >= 1


def test_clone_slot_rotates_all_passwords():
    actor = {
        "email": "prof@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Test",
    }
    src_data = {
        "exam_lab_id": "UAIEXAM-SRC-CLONE",
        "exam_title": "Clone Source",
        "entry_password": "src-entry-123",
        "viva_password": "src-viva-123",
        "finish_password": "src-fin-123",
        "faculty_in_charge": "Prof Test",
        "duration_mins": 60,
    }
    src_slot = service.create_slot(src_data, actor)
    cloned = service.clone_slot(src_slot["id"], "UAIEXAM-CLONED-01", actor)
    assert cloned["exam_lab_id"] == "UAIEXAM-CLONED-01"
    assert cloned["entry_password"] != src_slot["entry_password"]
    assert cloned["viva_password"] != src_slot["viva_password"]
    assert cloned["finish_password"] != src_slot["finish_password"]


def test_slot_detail_does_not_leak_passwords(client, fac):
    slot = service.create_slot(
        {
            "exam_lab_id": "UAIEXAM-NOLEAK",
            "exam_title": "x",
            "entry_password": "ep-123",
            "viva_password": "vp-123",
            "finish_password": "fp-123",
            "faculty_in_charge": "T",
            "duration_mins": 60,
        },
        {"email": "t@x", "role": "FACULTY"},
    )
    detail = client.get(f"/api/faculty/slots/{slot['id']}", headers=fac).json()
    assert "entry_password" not in detail
    assert "viva_password" not in detail
    assert "finish_password" not in detail


def test_export_job_202_async_workflow(client, fac):
    slot = service.create_slot(
        {
            "exam_lab_id": "UAIEXAM-EXPJOB",
            "exam_title": "Async Export Test",
            "entry_password": "ep-1",
            "viva_password": "vp-1",
            "finish_password": "fp-1",
            "faculty_in_charge": "T",
            "duration_mins": 60,
        },
        {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"},
    )

    res = client.post(f"/api/faculty/slots/{slot['id']}/export-job", headers=fac)
    assert res.status_code == 202
    data = res.json()
    assert data["status"] == "BUILDING"
    job_id = data["job_id"]

    # Poll status (up to 15s)
    for _ in range(150):
        poll = client.get(
            f"/api/faculty/slots/{slot['id']}/export-job/{job_id}", headers=fac
        ).json()
        if poll["status"] == "READY":
            break
        time.sleep(0.1)
    else:
        pytest.fail("Export job timed out waiting for READY status")

    assert poll["status"] == "READY"
    dl_res = client.get(
        f"/api/faculty/slots/{slot['id']}/export-job/{job_id}/download", headers=fac
    )
    assert dl_res.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(dl_res.content))
    assert "EXAM_SLOT_DETAILS.json" in zf.namelist()

    # Second download must also succeed (BLOCKER-2 idempotency)
    dl_res2 = client.get(
        f"/api/faculty/slots/{slot['id']}/export-job/{job_id}/download", headers=fac
    )
    assert dl_res2.status_code == 200
    zf2 = zipfile.ZipFile(io.BytesIO(dl_res2.content))
    assert "EXAM_SLOT_DETAILS.json" in zf2.namelist()


def test_evaluate_all_async_workflow(client, fac):
    slot = service.create_slot(
        {
            "exam_lab_id": "UAIEXAM-EVALJOB",
            "exam_title": "Async Eval Test",
            "entry_password": "ep-1",
            "viva_password": "vp-1",
            "finish_password": "fp-1",
            "faculty_in_charge": "T",
            "duration_mins": 60,
        },
        {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"},
    )

    res = client.post(
        f"/api/faculty/slots/{slot['id']}/evaluate-all?async_mode=true", headers=fac
    )
    assert res.status_code == 202
    data = res.json()
    assert data["status"] == "PROCESSING"
    job_id = data["job_id"]

    for _ in range(150):
        poll = client.get(
            f"/api/faculty/slots/{slot['id']}/evaluate-job/{job_id}", headers=fac
        ).json()
        if poll["status"] == "COMPLETED":
            break
        time.sleep(0.1)
    else:
        pytest.fail("Evaluation job timed out waiting for COMPLETED status")

    assert poll["status"] == "COMPLETED"


def test_export_job_error_state(client, fac, monkeypatch):
    import main

    slot = service.create_slot(
        {
            "exam_lab_id": "UAIEXAM-EXPERR",
            "exam_title": "Export Err Test",
            "entry_password": "ep-1",
            "viva_password": "vp-1",
            "finish_password": "fp-1",
            "faculty_in_charge": "T",
            "duration_mins": 60,
        },
        {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"},
    )

    def _failing_build(sid):
        raise RuntimeError("Simulated export disk failure")

    monkeypatch.setattr(main, "_build_export_zip_file", _failing_build)

    res = client.post(f"/api/faculty/slots/{slot['id']}/export-job", headers=fac)
    assert res.status_code == 202
    job_id = res.json()["job_id"]

    for _ in range(150):
        poll = client.get(
            f"/api/faculty/slots/{slot['id']}/export-job/{job_id}", headers=fac
        ).json()
        if poll["status"] == "ERROR":
            break
        time.sleep(0.1)
    else:
        pytest.fail("Export job failed to enter ERROR state")

    assert poll["status"] == "ERROR"
    assert "Simulated export disk failure" in poll["error"]

    # Attempting to download must fail with 409
    dl = client.get(
        f"/api/faculty/slots/{slot['id']}/export-job/{job_id}/download", headers=fac
    )
    assert dl.status_code == 409


def test_evaluate_all_async_error_state(client, fac, monkeypatch):
    import main

    slot = service.create_slot(
        {
            "exam_lab_id": "UAIEXAM-EVALERR",
            "exam_title": "Async Eval Err Test",
            "entry_password": "ep-1",
            "viva_password": "vp-1",
            "finish_password": "fp-1",
            "faculty_in_charge": "T",
            "duration_mins": 60,
        },
        {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"},
    )
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": "ROLLEVALERR1",
            "full_name": "S",
            "password": "p",
            "assigned_set": "SET_A",
        },
        {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"},
    )
    service.launch_slot(slot["id"], {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"})
    slot = service.require_slot(slot["id"])
    cand = service.start_exam(slot, cand)
    service.seal_submission(slot, cand, mode="MANUAL")

    async def _failing_eval(sid, roll):
        raise RuntimeError("Simulated single submission evaluation error")

    monkeypatch.setattr(main.service, "evaluate_submission", _failing_eval)

    res = client.post(
        f"/api/faculty/slots/{slot['id']}/evaluate-all?async_mode=true", headers=fac
    )
    assert res.status_code == 202
    job_id = res.json()["job_id"]
    for _ in range(150):
        poll = client.get(
            f"/api/faculty/slots/{slot['id']}/evaluate-job/{job_id}", headers=fac
        ).json()
        if poll["status"] == "COMPLETED":
            break
        time.sleep(0.1)
    else:
        pytest.fail("Evaluation job timed out")
    assert poll["status"] == "COMPLETED"
    assert "error" in poll["results"]["ROLLEVALERR1"]
    assert (
        "Simulated single submission evaluation error"
        in poll["results"]["ROLLEVALERR1"]["error"]
    )


def test_upload_students_size_cap(client, fac):
    # Exceeding 10MB limit should return 413
    huge_csv = b"roll_number,full_name,department\n" + (b"X" * (10 * 1024 * 1024 + 10))
    res = client.post(
        "/api/faculty/students/upload",
        headers=fac,
        files={"file": ("huge_students.csv", io.BytesIO(huge_csv), "text/csv")},
    )
    assert res.status_code == 413
    assert "10 MB" in res.json()["detail"]


def test_sweep_jobs_prunes_stale_files_and_metadata():
    import main

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    tmp.write(b"PK mock zip")
    tmp.close()
    job_id = "test-stale-job-id"
    with main._export_jobs_lock:
        main._export_jobs[job_id] = {
            "job_id": job_id,
            "slot_id": "test-slot",
            "exam_lab_id": "TEST",
            "status": "READY",
            "filename": "test.zip",
            "created_at": "2020-01-01T00:00:00Z",
            "created_ts": time.time() - 8000.0,
            "file_path": tmp.name,
            "error": None,
        }
    eval_id = "test-stale-eval-id"
    with main._eval_jobs_lock:
        main._eval_jobs[eval_id] = {
            "job_id": eval_id,
            "slot_id": "test-slot",
            "status": "COMPLETED",
            "created_ts": time.time() - 8000.0,
        }

    assert os.path.exists(tmp.name)
    main._sweep_jobs(max_age_s=7200.0)

    # Disk file and in-memory entries must be swept
    assert not os.path.exists(tmp.name)
    with main._export_jobs_lock:
        assert job_id not in main._export_jobs
    with main._eval_jobs_lock:
        assert eval_id not in main._eval_jobs


def test_api_js_exports_reveal_passwords():
    api_js_path = PROJECT_ROOT / "frontend" / "src" / "services" / "api.js"
    if not api_js_path.is_file():
        api_js_path = PROJECT_ROOT / "frontend-react" / "src" / "services" / "api.js"
    if not api_js_path.is_file():
        pytest.skip("Frontend source tree is not mounted in container runtime")
    api_js = api_js_path.read_text(encoding="utf-8")
    assert "revealPasswords:" in api_js
    assert "/passwords/reveal" in api_js


def test_docker_secrets_convention_env_str():
    """Verify env_str reads from {VAR}_FILE per Docker secrets convention (MEDIUM-004)."""
    from config import env_str

    with tempfile.NamedTemporaryFile("w+", delete=False) as f:
        f.write("super_secret_file_value_12345\n")
        f.flush()
        f_path = f.name
    try:
        os.environ["TEST_SECRET_FILE"] = f_path
        os.environ.pop("TEST_SECRET", None)
        assert env_str("TEST_SECRET") == "super_secret_file_value_12345"

        # When explicit env var is set, it takes precedence
        os.environ["TEST_SECRET"] = "explicit_override"
        assert env_str("TEST_SECRET") == "explicit_override"
    finally:
        os.environ.pop("TEST_SECRET", None)
        os.environ.pop("TEST_SECRET_FILE", None)
        if os.path.exists(f_path):
            os.unlink(f_path)


def test_pbkdf2_iterations_configurable():
    """Verify PBKDF2 iterations are configurable via env (LOW-002)."""
    import security

    assert security._PBKDF2_ITERATIONS >= 100_000
    pw = "TestSecurePassword2026"
    hashed = security.hash_password(pw)
    assert hashed.startswith(f"pbkdf2_sha256${security._PBKDF2_ITERATIONS}$")
    assert security.verify_password(pw, hashed) is True
    assert security.verify_password("wrong", hashed) is False


def test_log_sanitization_removes_sensitive_data():
    """Verify exception and log sanitization prevents credential leakage (MEDIUM-005)."""
    from main import _sanitize_log_message

    assert _sanitize_log_message(None) == ""
    sample = "DatabaseError: password='super_secret_password' failed for potnuru.sunay@universalai.in"
    sanitized = _sanitize_log_message(sample)
    assert "super_secret_password" not in sanitized
    assert "potnuru.sunay@universalai.in" not in sanitized
    assert "***REDACTED***" in sanitized

    jwt_sample = "AuthError: eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSJ9.1234567890abcdef"
    assert "eyJhbGciOi" not in _sanitize_log_message(jwt_sample)
    assert "***JWT_REDACTED***" in _sanitize_log_message(jwt_sample)


def test_sandbox_rate_limiter():
    """Verify sandbox code execution rate limiting protects against DoS (LOW-007)."""
    from security import RateLimiter

    limiter = RateLimiter(limit=3, window_seconds=60)
    key = "run|slot-test|UAI001"
    assert limiter.hit(key) is True
    assert limiter.hit(key) is True
    assert limiter.hit(key) is True
    assert limiter.hit(key) is False  # 4th call within window is blocked
