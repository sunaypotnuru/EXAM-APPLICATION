import pytest
from unittest.mock import MagicMock, patch
from main import app, _is_authorized_faculty_override, StudentUnlockReq
from config import SUPER_ADMIN_PASSWORD


def test_is_authorized_faculty_override_superadmin():
    is_override, role_desc = _is_authorized_faculty_override(SUPER_ADMIN_PASSWORD, {})
    assert is_override is True
    assert "Super Administrator" in role_desc


def test_is_authorized_faculty_override_empty():
    is_override, role_desc = _is_authorized_faculty_override("", {})
    assert is_override is False
    assert role_desc == ""


def test_is_authorized_faculty_override_wrong():
    is_override, role_desc = _is_authorized_faculty_override(
        "completely_wrong_pass_12345", {}
    )
    assert is_override is False
    assert role_desc == ""


@pytest.mark.asyncio
async def test_student_unlock_endpoint_logic():
    # Verify StudentUnlockReq schema and endpoint import
    from main import student_in_person_unlock, StudentUnlockReq

    assert student_in_person_unlock is not None
    assert StudentUnlockReq(password="test").password == "test"


def test_verify_student_credentials_success(client):
    from exam_service import service

    res = service.verify_student_credentials(
        "UAI05BT12500", "test@gmail.com", "exam2026"
    )
    assert res["status"] == "success"
    assert res["verified"] is True
    assert res["student"]["roll_number"] == "UAI05BT12500"
    assert res["download_urls"]["windows_installer"] == "/api/kiosk/installer/windows"
    assert res["download_urls"]["macos_installer"] == "/api/kiosk/installer/macos"
    assert res["download_urls"]["linux_installer"] == "/api/kiosk/installer/linux"
    assert res["recovery_actions"]["uri"] == "examproctor://restore"
    assert res["recovery_actions"]["cli"] == "ExamProctor --restore"
    assert res["recovery_actions"]["restore_script_windows"] == "/api/kiosk/restore-script/windows"
    assert res["recovery_actions"]["restore_script_macos"] == "/api/kiosk/restore-script/macos"
    assert res["download_urls"]["windows_restore_script"] == "/api/kiosk/restore-script/windows"
    assert res["download_urls"]["macos_restore_script"] == "/api/kiosk/restore-script/macos"


def test_verify_student_credentials_invalid_password(client):
    from exam_service import service, ServiceError

    with pytest.raises(ServiceError) as exc:
        service.verify_student_credentials(
            "UAI05BT12500", "test@gmail.com", "wrongpass"
        )
    assert exc.value.status == 401
    assert "Invalid password" in exc.value.detail


def test_verify_student_credentials_not_found(client):
    from exam_service import service, ServiceError

    with pytest.raises(ServiceError) as exc:
        service.verify_student_credentials(
            "NONEXISTENT999", "nonexistent@gmail.com", "exam2026"
        )
    assert exc.value.status == 401
    assert "not found in the database" in exc.value.detail


def test_api_unlock_verify_endpoint(client):
    resp = client.post(
        "/api/unlock/verify",
        json={
            "uuid": "UAI05BT12500",
            "email": "student@gmail.com",
            "password": "exam2026",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is True
    assert data["student"]["roll_number"] == "UAI05BT12500"


def test_api_unlock_verify_invalid(client):
    resp = client.post(
        "/api/unlock/verify",
        json={
            "uuid": "UAI05BT12500",
            "email": "student@gmail.com",
            "password": "incorrectpassword",
        },
    )
    assert resp.status_code == 401


def test_restore_scripts_download(client):
    # In v2 native architecture, legacy .bat / .ps1 / .sh recovery scripts are retired (410 Gone)
    assert client.get("/api/kiosk/restore_workstation.bat").status_code == 410
    assert client.get("/unlock.ps1").status_code == 410
    assert client.get("/api/kiosk/restore_workstation.sh").status_code == 410
    # Native recovery flows work via examproctor://restore and ExamProctor --restore
    import sys
    from pathlib import Path

    client_dir = str(Path(__file__).resolve().parent.parent / "client_agent")
    if client_dir not in sys.path:
        sys.path.insert(0, client_dir)
    import app_main

    intent = app_main.parse_launch_intent(["examproctor://restore"])
    assert intent.action == "restore"


def test_emergency_restore_script_endpoints(client):
    """Verify standalone emergency .bat and .sh restore script downloads work cleanly."""
    win_head = client.head("/api/kiosk/restore-script/windows")
    assert win_head.status_code == 200
    assert "ExamProctor_Restore_Windows.bat" in win_head.headers.get("content-disposition", "")

    win_resp = client.get("/api/kiosk/restore-script/windows")
    assert win_resp.status_code == 200
    assert b"\r\n" in win_resp.content
    assert b"DisableTaskMgr" in win_resp.content
    assert b"explorer.exe" in win_resp.content
    assert b"ThreeFingerSlideEnabled" in win_resp.content
    assert b"bthserv" in win_resp.content
    assert b"S-1-12-1-" in win_resp.content
    assert b"touchpad_lock_backup.json" in win_resp.content
    assert b"Synaptics" in win_resp.content
    assert b"ExamProctor - Lock*" in win_resp.content
    assert b"'ExamProctor - *'" not in win_resp.content

    mac_head = client.head("/api/kiosk/restore-script/macos")
    assert mac_head.status_code == 200
    assert "ExamProctor_Restore_macOS.sh" in mac_head.headers.get("content-disposition", "")

    mac_resp = client.get("/api/kiosk/restore-script/macos")
    assert mac_resp.status_code == 200
    assert b"\r" not in mac_resp.content
    assert mac_resp.content.startswith(b"#!/usr/bin/env bash\n")
    assert b"TrackpadThreeFingerHorizSwipeGesture" in mac_resp.content
    assert b"IOBluetoothPreferenceSetControllerPowerState" in mac_resp.content
    assert b"com.apple.symbolichotkeys" in mac_resp.content
    assert b"MouseTwoFingerHorizSwipeGesture" in mac_resp.content
    assert b"EnableTilingByEdgeDrag" in mac_resp.content
    assert b"in.universalai.examproctor" in mac_resp.content
    assert b"wvous-tl-corner" in mac_resp.content

    bad_resp = client.get("/api/kiosk/restore-script/beos")
    assert bad_resp.status_code == 400


def test_branding_short_name_dynamic():
    from exam_service import service

    actor = {"email": "admin@institution.edu", "role": "SUPER_ADMIN"}
    orig = service.get_branding()
    try:
        service.update_branding({"short_name": "EXAM"}, actor)
        b = service.get_branding()
        assert b.get("short_name") == "EXAM"

        service.update_branding({"short_name": "TESTLAB"}, actor)
        b2 = service.get_branding()
        assert b2.get("short_name") == "TESTLAB"

        # Mixed/lowercase short_name must be preserved verbatim (no forced uppercase)
        service.update_branding({"short_name": "MyUni"}, actor)
        b3 = service.get_branding()
        assert b3.get("short_name") == "MyUni"
    finally:
        service.update_branding(orig, actor)


def test_frontend_short_name_preserves_admin_casing():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for rel in (
        "frontend/src/components/Faculty/pages/SettingsPage.jsx",
        "frontend/src/components/Common/ExamLogo.jsx",
        "frontend/src/components/Student/UnlockPortal.jsx",
        "frontend/src/components/Student/StudentLoginModal.jsx",
        "frontend/src/components/Faculty/SlotFormModal.jsx",
    ):
        src = (root / rel).read_text(encoding="utf-8")
        for line in src.splitlines():
            if "short_name" in line:
                assert ".toUpperCase()" not in line, f"{rel} still uppercases short_name: {line}"


def test_student_unlock_redacts_sensitive_candidate_fields(client, fac):
    from conftest import student_login, auth
    from exam_service import service

    client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": "UNLOCKSEC01", "full_name": "Unlock Sec Tester", "year": "2nd Year", "password": "pw-unlock-1"},
    )
    sl_r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-UNLOCK-SEC",
            "exam_title": "Unlock Redaction Test",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Sec",
            "target_year": "2nd Year",
            "entry_password": "enter-sec",
            "viva_password": "viva-sec",
            "finish_password": "finish-sec",
            "duration_mins": 30,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "require_agent": False,
            "auto_enroll": True,
        },
    )
    assert sl_r.status_code == 200, sl_r.text
    slot_id = sl_r.json()["slot"]["id"]
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200
    login_r = student_login(client, "UAIEXAM-UNLOCK-SEC", "UNLOCKSEC01", password="pw-unlock-1", entry="enter-sec")
    assert login_r.status_code == 200, login_r.text
    shdr = auth(login_r)
    service.set_lock(slot_id, "UNLOCKSEC01", True, {"email": "admin@institution.edu", "role": "SUPER_ADMIN", "full_name": "Admin"}, "test")
    resp = client.post("/api/student/unlock", headers=shdr, json={"password": "finish-sec"})
    assert resp.status_code == 200, resp.text
    cand_pub = resp.json().get("candidate") or {}
    assert cand_pub.get("is_locked") is False
    for secret_col in ("password_hash", "password_plain", "active_session_id"):
        assert secret_col not in cand_pub


def test_dual_viva_start_end_passwords_and_neutral_lock_screen(client, fac):
    """Verify Start Viva pauses, End Viva resumes & unlocks workstation, Start Viva cannot resume/unlock, and lock UI never hints Viva End."""
    from pathlib import Path
    from conftest import student_login, auth
    from exam_service import service

    assert (
        client.post(
            "/api/faculty/students",
            headers=fac,
            json={"roll_number": "VIVASTU01", "full_name": "Viva Dual Tester", "year": "2nd Year", "password": "pw-viva-1"},
        ).status_code
        == 200
    )
    sl_r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-DUAL-VIVA",
            "exam_title": "Dual Viva Password Exam",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Dual",
            "entry_password": "enter-dual-1",
            "viva_password": "viva-start-1",
            "viva_end_password": "viva-end-1",
            "finish_password": "finish-dual-1",
            "duration_mins": 45,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "require_agent": False,
            "auto_enroll": True,
        },
    )
    assert sl_r.status_code == 200, sl_r.text
    slot = sl_r.json()["slot"]
    slot_id = slot["id"]
    for hidden_pw in ("entry_password", "viva_password", "viva_end_password", "finish_password"):
        assert hidden_pw not in slot

    # Duplicate Start/End viva password must be rejected
    dup_r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-DUAL-DUP",
            "exam_title": "Dup Test",
            "faculty_in_charge": "Dr. Dup",
            "entry_password": "enter-dup-1",
            "viva_password": "same-viva-1",
            "viva_end_password": "same-viva-1",
            "finish_password": "finish-dup-1",
        },
    )
    assert dup_r.status_code == 400

    pws = client.post(f"/api/faculty/slots/{slot_id}/passwords/reveal", headers=fac).json()
    assert pws["viva_password"] == "viva-start-1"
    assert pws["viva_end_password"] == "viva-end-1"

    assert (
        client.post(
            f"/api/faculty/slots/{slot_id}/candidates",
            headers=fac,
            json={"roll_number": "VIVASTU01", "full_name": "Viva Dual Tester", "password": "pw-viva-1"},
        ).status_code
        == 200
    )
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200
    login_r = student_login(client, "UAIEXAM-DUAL-VIVA", "VIVASTU01", password="pw-viva-1", entry="enter-dual-1")
    assert login_r.status_code == 200, login_r.text
    shdr = auth(login_r)
    assert client.post("/api/student/start", headers=shdr).status_code == 200

    # 1. Start Viva password pauses; End Viva password cannot pause
    assert client.post("/api/student/viva", headers=shdr, json={"action": "PAUSE", "password": "viva-end-1"}).status_code == 401
    p_res = client.post("/api/student/viva", headers=shdr, json={"action": "PAUSE", "password": "viva-start-1"})
    assert p_res.status_code == 200 and p_res.json()["is_paused"] is True

    # 2. Public Start Viva password CANNOT resume; End Viva password resumes
    assert client.post("/api/student/viva", headers=shdr, json={"action": "RESUME", "password": "viva-start-1"}).status_code == 401
    r_res = client.post("/api/student/viva", headers=shdr, json={"action": "RESUME", "password": "viva-end-1"})
    assert r_res.status_code == 200 and r_res.json()["is_paused"] is False

    # 3. Workstation locked: Start Viva cannot unlock; End Viva unlocks
    service.set_lock(slot_id, "VIVASTU01", True, {"email": "admin@example.test", "role": "SUPER_ADMIN", "full_name": "Admin"}, "test")
    assert client.post("/api/student/unlock", headers=shdr, json={"password": "viva-start-1"}).status_code == 401
    u_res = client.post("/api/student/unlock", headers=shdr, json={"password": "viva-end-1"})
    assert u_res.status_code == 200 and u_res.json()["candidate"]["is_locked"] is False

    # 4. Locked screen modal UI must never reveal/mention Viva End or Viva password
    root = Path(__file__).resolve().parent.parent
    lock_src = (root / "frontend" / "src" / "components" / "Student" / "LockdownOverlay.jsx").read_text(encoding="utf-8")
    modal_section = lock_src.split("Invigilator In-Person Unlock")[1].split("</form>")[0]
    assert "viva" not in modal_section.lower()

    client.post(f"/api/faculty/slots/{slot_id}/complete", headers=fac)
    client.delete(f"/api/faculty/slots/{slot_id}", headers=fac)
