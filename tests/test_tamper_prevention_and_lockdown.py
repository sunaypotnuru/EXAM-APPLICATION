"""
===============================================================================
TEST SUITE: TAMPER PREVENTION, MOBILE BLOCKING & SUBMISSION LOCKDOWN
===============================================================================
Verifies:
  1. Mobile devices (iOS, Android, tablets) are strictly blocked from student login & endpoints.
  2. Device & session lockdown: active sessions cannot be hijacked from secondary workstations.
  3. Submission failure resilience: failed submissions leave candidate ACTIVE to retry.
  4. Post-submission absolute lockout: submitted candidates cannot read questions, drafts, or tamper.
  5. Faculty force-submit locks out candidate workspace permanently.
===============================================================================
"""

import pytest
from conftest import auth
from exam_service import service
from main_state import presence


@pytest.fixture
def tamper_env(client, fac):
    """Sets up a clean, isolated live examination slot with 2 enrolled candidates."""
    import uuid

    uid = uuid.uuid4().hex[:6].upper()
    lab_id = f"UAIEXAM-TAMP-{uid}"
    entry_pw = "enter-tamp-123"
    viva_pw = "viva-tamp-456"
    finish_pw = "finish-tamp-789"

    # Create candidates first
    c1_roll = f"TAMP_{uid}_01"
    c2_roll = f"TAMP_{uid}_02"
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": c1_roll,
            "full_name": "Student Alpha",
            "year": "2nd Year",
            "password": "pw-tamper-01",
        },
    )
    client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": c2_roll,
            "full_name": "Student Beta",
            "year": "2nd Year",
            "password": "pw-tamper-02",
        },
    )

    # Create slot with all required fields
    slot_res = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": lab_id,
            "exam_title": "Tamper Prevention & Lockdown Exam",
            "faculty_in_charge": "Dr. Security",
            "target_year": "2nd Year",
            "entry_password": entry_pw,
            "viva_password": viva_pw,
            "finish_password": finish_pw,
            "duration_mins": 90,
            "num_sets": 1,
            "exam_type": "LAB",
            "allowed_languages": ["python"],
        },
    )
    assert slot_res.status_code == 200, slot_res.text
    slot = slot_res.json()["slot"]

    # Enrol candidates
    client.post(
        f"/api/faculty/slots/{slot['id']}/candidates",
        headers=fac,
        json={"roll_number": c1_roll, "password": "pw-tamper-01"},
    )
    client.post(
        f"/api/faculty/slots/{slot['id']}/candidates",
        headers=fac,
        json={"roll_number": c2_roll, "password": "pw-tamper-02"},
    )

    # Launch slot
    client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac)

    return {
        "slot": slot,
        "slot_id": slot["id"],
        "lab_id": lab_id,
        "entry_pw": entry_pw,
        "finish_pw": finish_pw,
        "c1": c1_roll,
        "c2": c2_roll,
    }


def test_mobile_devices_blocked_from_login(client, tamper_env):
    """Smartphones and tablets must be completely barred from student login."""
    mobile_user_agents = [
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1",
        "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Mobile Safari/537.36",
        "Mozilla/5.0 (iPad; CPU OS 16_6 like Mac OS X) AppleWebKit/605.1.15 Version/16.6 Mobile/15E148 Safari/604.1",
        "Mozilla/5.0 (Linux; U; Android 4.4.2; en-us; LGMS323 Build/KOT49I.MS32310c) AppleWebKit/537.36 Mobile Safari/537.36",
        "Opera/9.80 (Android; Opera Mini/36.2.2254/191.314; U; en) Presto/2.12.423 Version/12.16",
    ]

    for ua in mobile_user_agents:
        resp = client.post(
            "/api/student/login",
            json={
                "exam_lab_id": tamper_env["lab_id"],
                "entry_password": tamper_env["entry_pw"],
                "roll_number": tamper_env["c1"],
                "password": "pw-tamper-01",
                "fingerprint": "fp-mobile",
            },
            headers={"User-Agent": ua},
        )
        assert resp.status_code == 403
        assert (
            "Mobile devices, smartphones, and tablets are strictly prohibited"
            in resp.json()["detail"]
        )

    # Also test X-Client-Device: mobile header override
    resp2 = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": tamper_env["lab_id"],
            "entry_password": tamper_env["entry_pw"],
            "roll_number": tamper_env["c1"],
            "password": "pw-tamper-01",
            "fingerprint": "fp-mobile",
        },
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15",
            "X-Client-Device": "mobile",
        },
    )
    assert resp2.status_code == 403


def test_mobile_devices_blocked_from_authenticated_api(client, tamper_env):
    """Even if an attacker obtains a JWT token, student endpoints reject mobile User-Agents."""
    # Log in from an authorized desktop workstation
    desktop_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122.0.0.0 Safari/537.36 ExamProctor/2.0"
    login_resp = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": tamper_env["lab_id"],
            "entry_password": tamper_env["entry_pw"],
            "roll_number": tamper_env["c1"],
            "password": "pw-tamper-01",
            "fingerprint": "fp-desktop",
        },
        headers={"User-Agent": desktop_ua},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["token"]

    # Authorized desktop request succeeds
    state_res = client.get(
        "/api/student/state",
        headers={"Authorization": f"Bearer {token}", "User-Agent": desktop_ua},
    )
    assert state_res.status_code == 200

    # Mobile request with valid token is blocked with 403
    mobile_ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
    blocked_res = client.get(
        "/api/student/state",
        headers={"Authorization": f"Bearer {token}", "User-Agent": mobile_ua},
    )
    assert blocked_res.status_code == 403
    assert (
        "Mobile devices, smartphones, and tablets are strictly prohibited"
        in blocked_res.json()["detail"]
    )


def test_active_session_lockdown_and_invigilator_reset(client, fac, tamper_env):
    """
    While a candidate is ACTIVE on workstation A, a login attempt from workstation B
    is rejected unless the invigilator resets the session.
    """
    desktop_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0.0.0 ExamProctor/2.0"

    # 1. Log in and start exam on Workstation A (IP: 192.168.1.10)
    slot, cand, sid = service.student_login(
        tamper_env["lab_id"],
        tamper_env["entry_pw"],
        tamper_env["c1"],
        "pw-tamper-01",
        ip="192.168.1.10",
        user_agent=desktop_ua,
        fingerprint="fp-workstation-A",
    )
    service.start_exam(slot, cand)
    presence.browser_seen(slot["id"], cand["roll_number"])

    # Verify candidate is ACTIVE
    fresh = service.get_candidate(slot["id"], cand["roll_number"], fresh=True)
    assert fresh["status"] == "ACTIVE"
    assert fresh["last_ip"] == "192.168.1.10"

    # 2. Re-login from same Workstation A succeeds (page reload / reconnect)
    slot_reload, cand_reload, sid_reload = service.student_login(
        tamper_env["lab_id"],
        tamper_env["entry_pw"],
        tamper_env["c1"],
        "pw-tamper-01",
        ip="192.168.1.10",
        user_agent=desktop_ua,
        fingerprint="fp-workstation-A",
    )
    assert cand_reload["status"] == "ACTIVE"

    # 3. Candidate walks out or secondary computer B tries to hijack session (IP: 192.168.1.99)
    presence.browser_seen(slot["id"], cand["roll_number"])
    with pytest.raises(Exception) as exc_info:
        service.student_login(
            tamper_env["lab_id"],
            tamper_env["entry_pw"],
            tamper_env["c1"],
            "pw-tamper-01",
            ip="192.168.1.99",
            user_agent=desktop_ua,
            fingerprint="fp-workstation-B",
        )
    assert "An active examination session is already in progress on workstation" in str(
        exc_info.value
    )
    assert "Concurrent logins from secondary devices are strictly prohibited" in str(
        exc_info.value
    )

    # 4. Invigilator resets session via faculty API (candidate moved legitimately)
    reset_res = client.post(
        f"/api/faculty/slots/{tamper_env['slot_id']}/candidates/{tamper_env['c1']}/reset-session",
        headers=fac,
    )
    assert reset_res.status_code == 200

    # 5. Workstation B can now legitimately log in
    slot_b, cand_b, sid_b = service.student_login(
        tamper_env["lab_id"],
        tamper_env["entry_pw"],
        tamper_env["c1"],
        "pw-tamper-01",
        ip="192.168.1.99",
        user_agent=desktop_ua,
        fingerprint="fp-workstation-B",
    )
    assert cand_b["status"] == "ACTIVE"
    assert cand_b["last_ip"] == "192.168.1.99"


def test_submission_failure_resilience_and_retry(client, tamper_env):
    """
    If submission fails (e.g. wrong finish password), candidate remains ACTIVE,
    drafts remain safe, and submission can be retried.
    """
    desktop_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0.0.0 ExamProctor/2.0"
    login_res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": tamper_env["lab_id"],
            "entry_password": tamper_env["entry_pw"],
            "roll_number": tamper_env["c2"],
            "password": "pw-tamper-02",
            "fingerprint": "fp-desk",
        },
        headers={"User-Agent": desktop_ua},
    )
    h = auth(login_res)

    # Start exam
    client.post("/api/student/start", headers=h)

    # Save work
    save_res = client.put(
        "/api/student/save",
        headers=h,
        json={
            "files": [{"file_path": "main.py", "file_content": "print('hello world')"}],
            "keystrokes": 15,
        },
    )
    assert save_res.status_code == 200

    # Attempt submission with WRONG finish password -> fails
    wrong_sub = client.post(
        "/api/student/submit",
        headers=h,
        json={"password": "wrong-finish-password"},
    )
    assert wrong_sub.status_code == 401
    assert "Invalid finish password" in wrong_sub.json()["detail"]

    # Verify candidate is STILL ACTIVE and drafts are intact
    state_res = client.get("/api/student/state", headers=h)
    assert state_res.status_code == 200
    assert state_res.json()["status"] == "ACTIVE"

    files_res = client.get("/api/student/files", headers=h)
    assert files_res.status_code == 200
    assert any(f["file_path"] == "main.py" for f in files_res.json()["files"])

    # Submit with CORRECT finish password -> succeeds
    good_sub = client.post(
        "/api/student/submit",
        headers=h,
        json={
            "password": tamper_env["finish_pw"],
            "files": [{"file_path": "main.py", "file_content": "print('hello world')"}],
        },
    )
    assert good_sub.status_code == 200
    assert good_sub.json()["success"] is True
    assert len(good_sub.json()["hmac_signature"]) == 64


def test_post_submission_absolute_lockout(client, tamper_env):
    """
    Once marked SUBMITTED, all write/read/tamper endpoints are permanently locked out.
    """
    desktop_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0.0.0 ExamProctor/2.0"
    login_res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": tamper_env["lab_id"],
            "entry_password": tamper_env["entry_pw"],
            "roll_number": tamper_env["c1"],
            "password": "pw-tamper-01",
            "fingerprint": "fp-desk",
        },
        headers={"User-Agent": desktop_ua},
    )
    h = auth(login_res)

    # Start and submit exam
    client.post("/api/student/start", headers=h)
    sub = client.post(
        "/api/student/submit",
        headers=h,
        json={
            "password": tamper_env["finish_pw"],
            "files": [{"file_path": "sol.py", "file_content": "print(42)"}],
        },
    )
    assert sub.status_code == 200

    # 1. Login attempt after submission is rejected with 403
    relogin = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": tamper_env["lab_id"],
            "entry_password": tamper_env["entry_pw"],
            "roll_number": tamper_env["c1"],
            "password": "pw-tamper-01",
            "fingerprint": "fp-desk",
        },
        headers={"User-Agent": desktop_ua},
    )
    assert relogin.status_code == 403
    assert "already submitted" in relogin.json()["detail"].lower()

    # 2. Existing session token cannot read question paper
    paper_res = client.get("/api/student/paper", headers=h)
    assert paper_res.status_code == 403

    # 3. Existing session token cannot read drafts
    files_res = client.get("/api/student/files", headers=h)
    assert files_res.status_code == 403

    # 4. Existing session token cannot save or tamper with files
    save_res = client.put(
        "/api/student/save",
        headers=h,
        json={"files": [{"file_path": "tampered.py", "file_content": "malicious"}]},
    )
    assert save_res.status_code == 403

    # 5. Existing session token cannot delete or rename files
    del_res = client.post(
        "/api/student/files/delete", headers=h, json={"file_path": "sol.py"}
    )
    assert del_res.status_code == 403

    # 6. Existing session token cannot execute code or tests
    run_res = client.post(
        "/api/student/run", headers=h, json={"entry_file": "sol.py", "stdin": ""}
    )
    assert run_res.status_code == 403

    # 7. Re-submitting returns 409
    resub_res = client.post(
        "/api/student/submit", headers=h, json={"password": tamper_env["finish_pw"]}
    )
    assert resub_res.status_code == 409

    # 8. GET /api/student/state STILL works (allows UI to render the sealed card)
    state_res = client.get("/api/student/state", headers=h)
    assert state_res.status_code == 200
    assert state_res.json()["status"] == "SUBMITTED"


def test_faculty_force_submit_locks_workspace(client, fac, tamper_env):
    """Invigilator force-submit immediately marks candidate SUBMITTED and seals workspace."""
    desktop_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0.0.0 ExamProctor/2.0"
    login_res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": tamper_env["lab_id"],
            "entry_password": tamper_env["entry_pw"],
            "roll_number": tamper_env["c2"],
            "password": "pw-tamper-02",
            "fingerprint": "fp-desk",
        },
        headers={"User-Agent": desktop_ua},
    )
    h = auth(login_res)
    client.post("/api/student/start", headers=h)

    # Faculty triggers force-submit
    force_res = client.post(
        f"/api/faculty/slots/{tamper_env['slot_id']}/candidates/{tamper_env['c2']}/force-submit",
        headers=fac,
    )
    assert force_res.status_code == 200
    assert force_res.json()["success"] is True

    # Candidate workspace is now sealed and locked
    assert client.get("/api/student/paper", headers=h).status_code == 403
    assert (
        client.put("/api/student/save", headers=h, json={"files": []}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/student/run", headers=h, json={"entry_file": "a.py"}
        ).status_code
        == 403
    )

    # Candidate CANNOT login again after force-submit
    relogin = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": tamper_env["lab_id"],
            "entry_password": tamper_env["entry_pw"],
            "roll_number": tamper_env["c2"],
            "password": "pw-tamper-02",
        },
        headers={"User-Agent": desktop_ua, "X-Forwarded-For": "192.168.1.155"},
    )
    assert relogin.status_code == 403
    assert "already submitted" in relogin.text.lower()


def test_workstation_ip_tracked_in_audit_and_candidates(client, fac, tamper_env):
    """Verifies candidate workstation IP is saved to candidates and audit logs."""
    workstation_ip = "192.168.1.201"
    desktop_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0.0.0 ExamProctor/2.0"

    login_res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": tamper_env["lab_id"],
            "entry_password": tamper_env["entry_pw"],
            "roll_number": tamper_env["c1"],
            "password": "pw-tamper-01",
            "fingerprint": "fp-ip-test",
        },
        headers={"User-Agent": desktop_ua, "X-Forwarded-For": workstation_ip},
    )
    assert login_res.status_code == 200
    h = auth(login_res)

    # 1. Candidate record has last_ip set
    cand_info = service.get_candidate(tamper_env["slot_id"], tamper_env["c1"])
    assert cand_info["last_ip"] == workstation_ip

    # 2. Candidate starts exam and submits telemetry
    client.post("/api/student/start", headers=h)
    client.post(
        "/api/student/telemetry",
        headers={**h, "X-Forwarded-For": workstation_ip},
        json={"event_type": "TAB_SWITCH", "details": {"count": 1}},
    )

    # 3. Check telemetry client_ip
    telem = service.telemetry(tamper_env["slot_id"], tamper_env["c1"])
    assert any(t.get("client_ip") == workstation_ip for t in telem)

    # 4. Check audit log for candidate actions
    slot_audit_res = client.get(
        f"/api/faculty/slots/{tamper_env['slot_id']}/audit", headers=fac
    )
    assert slot_audit_res.status_code == 200
    audits = slot_audit_res.json()["audit"]
    # At least one audit record targets c1 and has the workstation IP
    c1_audits = [a for a in audits if a.get("target") == tamper_env["c1"]]
    assert len(c1_audits) > 0
    assert any(a.get("ip") == workstation_ip for a in c1_audits)
