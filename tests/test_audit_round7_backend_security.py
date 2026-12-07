"""
===============================================================================
TEST SUITE: ROUND 7 BACKEND AND API SECURITY HARDENING AUDIT
===============================================================================
Verifies:
  1. Authorization & Role Bypasses (faculty_editor, super_admin_auth, kiosk_auth)
  2. Path traversal defenses (artifact paths, safe_rel_path, symlink rejection)
  3. Database query safety & identifier validation
  4. Submission immutability and post-submission write lockouts
  5. Faculty grading bounds and input validation
  6. Robustness against malformed/Unicode tokens
===============================================================================
"""

import io
import uuid
import pytest
import zipfile
from fastapi import HTTPException

from main import faculty_editor, super_admin_auth, kiosk_auth
from exam_service import service, ServiceError
from security import verify_token, sign_token, agent_key, hash_password
from database import repo, _check_ident
from evidence_packager import verify_and_unpack
from polyglot_sandbox import safe_rel_path
from config import HMAC_SECRET_KEY, SUPER_ADMIN_EMAIL, SUPER_ADMIN_PASSWORD


@pytest.fixture
def test_slot_and_cand():
    uid = uuid.uuid4().hex[:6].upper()
    slot = service.create_slot(
        {
            "exam_lab_id": f"UAIEXAM-R7-{uid}",
            "exam_title": "Round 7 Security Hardening",
            "faculty_in_charge": "Prof. Security",
            "entry_password": "enter-r7-pw",
            "viva_password": "viva-r7-pw",
            "finish_password": "finish-r7-pw",
            "duration_mins": 120,
            "num_sets": 2,
        },
        {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"},
    )
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": f"UAIR7{uid}",
            "full_name": "R7 Candidate",
            "password": "cand-password",
            "assigned_set": "SET_A",
        },
        {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"},
    )
    slot = service.launch_slot(
        slot["id"], {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"}
    )
    return slot, cand


def test_faculty_editor_strictly_enforces_roles():
    # Only FACULTY and SUPER_ADMIN allowed; INVIGILATOR or unrecognized roles rejected with 403
    invigilator = {"email": "inv@test.com", "role": "INVIGILATOR"}
    with pytest.raises(HTTPException) as exc1:
        faculty_editor(invigilator)
    assert exc1.value.status_code == 403

    unknown_role = {"email": "guest@test.com", "role": "GUEST"}
    with pytest.raises(HTTPException) as exc2:
        faculty_editor(unknown_role)
    assert exc2.value.status_code == 403

    faculty_user = {"email": "fac@test.com", "role": "FACULTY"}
    assert faculty_editor(faculty_user) == faculty_user

    admin_user = {"email": "admin@test.com", "role": "SUPER_ADMIN"}
    assert faculty_editor(admin_user) == admin_user
    assert super_admin_auth(admin_user) == admin_user


def test_super_admin_self_demotion_prevention(client, test_slot_and_cand):
    # Verify Super Admin cannot accidentally demote their own account role via /api/faculty/users
    admin_token = sign_token("faculty", {"email": SUPER_ADMIN_EMAIL, "tv": 1}, 3600)
    headers = {"Authorization": f"Bearer {admin_token}"}
    res = client.post(
        "/api/faculty/users",
        headers=headers,
        json={
            "email": SUPER_ADMIN_EMAIL,
            "password": "NewSuper123!",  # Fixed: strong password
            "full_name": "Prof. Sunay Potnuru",
            "role": "INVIGILATOR",
        },
    )
    assert res.status_code == 400
    assert "demote" in res.json()["detail"].lower()


def test_kiosk_auth_dependency(client, test_slot_and_cand):
    slot, cand = test_slot_and_cand
    valid_key = agent_key(slot["id"], cand["roll_number"])

    # Missing kiosk authentication headers -> 401
    class DummyReq:
        def __init__(self, headers=None, query=None):
            self.headers = headers or {}
            self.query_params = query or {}

    with pytest.raises(HTTPException) as exc:
        kiosk_auth(DummyReq())
    assert exc.value.status_code == 401

    # Valid kiosk headers -> resolves slot and candidate
    req = DummyReq(
        headers={
            "x-slot-id": slot["id"],
            "x-roll-number": cand["roll_number"],
            "x-agent-key": valid_key,
        }
    )
    resolved_slot, resolved_cand = kiosk_auth(req)
    assert resolved_slot["id"] == slot["id"]
    assert resolved_cand["roll_number"] == cand["roll_number"]


def test_verify_token_malformed_and_unicode():
    # Must never raise 500 unhandled errors on malformed, non-string, or non-ASCII tokens
    assert verify_token(None, "student") is None
    assert verify_token(12345, "student") is None
    assert verify_token("", "student") is None
    assert verify_token("no_dots_here", "student") is None
    assert verify_token("malformed.sig", "student") is None
    assert verify_token("invalid_base64_!@#$.sig", "student") is None
    assert verify_token("unicode_token_\u2603_\U0001f600.sig", "student") is None


def test_safe_rel_path_windows_reserved_device_names():
    # Reserved device names like CON, PRN, NUL, AUX, COM0-9, LPT0-9 must be rejected
    with pytest.raises(ValueError):
        safe_rel_path("nul.txt")
    with pytest.raises(ValueError):
        safe_rel_path("com1")
    with pytest.raises(ValueError):
        safe_rel_path("com0.py")
    with pytest.raises(ValueError):
        safe_rel_path("lpt0")
    with pytest.raises(ValueError):
        safe_rel_path("conin$.txt")
    with pytest.raises(ValueError):
        safe_rel_path("sub/conout$.dat")


def test_submission_immutability_post_sealing(test_slot_and_cand):
    slot, cand = test_slot_and_cand
    # Start candidate exam and write initial solution
    cand = service.start_exam(slot, cand)
    service.save_drafts(
        slot, cand, [{"file_path": "solution.py", "file_content": "initial code"}]
    )

    # Seal submission
    sub = service.seal_submission(slot, cand, mode="MANUAL", submitted_by="student")
    assert sub["status"] == "VERIFIED"

    # Attempting to save, delete, or rename drafts must now be blocked
    with pytest.raises(ServiceError) as exc_save:
        service.save_drafts(
            slot, cand, [{"file_path": "solution.py", "file_content": "tampered code"}]
        )
    assert exc_save.value.status == 403
    assert "already submitted" in exc_save.value.detail.lower()

    with pytest.raises(ServiceError) as exc_del:
        service.delete_draft(slot, cand, "solution.py")
    assert exc_del.value.status == 403
    assert "already submitted" in exc_del.value.detail.lower()

    with pytest.raises(ServiceError) as exc_ren:
        service.rename_draft(slot, cand, "solution.py", "solution_renamed.py")
    assert exc_ren.value.status == 403
    assert "already submitted" in exc_ren.value.detail.lower()

    # Drafts content remains unchanged
    drafts = service.get_drafts(slot["id"], cand["roll_number"])
    sol = next(d for d in drafts if d["file_path"] == "solution.py")
    assert sol["file_content"] == "initial code"


def test_grade_submission_bounds_validation(test_slot_and_cand):
    slot, cand = test_slot_and_cand
    cand = service.start_exam(slot, cand)
    service.seal_submission(slot, cand, mode="MANUAL")
    # CRITICAL-002: Use super admin actor who has access to the slot
    actor = {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"}

    # Negative marks rejected
    with pytest.raises(ServiceError) as exc1:
        service.grade_submission(
            slot["id"], cand["roll_number"], -5.0, "remarks", actor
        )
    assert exc1.value.status == 400

    # Marks > 1000 rejected
    with pytest.raises(ServiceError) as exc2:
        service.grade_submission(
            slot["id"], cand["roll_number"], 1500.0, "remarks", actor
        )
    assert exc2.value.status == 400

    # NaN / Inf marks rejected
    with pytest.raises(ServiceError) as exc3:
        service.grade_submission(
            slot["id"], cand["roll_number"], float("nan"), "remarks", actor
        )
    assert exc3.value.status == 400

    with pytest.raises(ServiceError) as exc4:
        service.grade_submission(
            slot["id"], cand["roll_number"], float("inf"), "remarks", actor
        )
    assert exc4.value.status == 400

    # Valid marks accepted
    res = service.grade_submission(
        slot["id"], cand["roll_number"], 85.5, "Good job", actor
    )
    assert res["faculty_marks"] == 85.5


def test_database_identifier_and_query_safety():
    # Database identifier checks reject illegal identifiers (prevent injection)
    assert _check_ident("users") == "users"
    assert _check_ident("exam_slots") == "exam_slots"
    with pytest.raises(ValueError):
        _check_ident("users; DROP TABLE exam_slots;--")
    with pytest.raises(ValueError):
        _check_ident("users 1=1")
    with pytest.raises(ValueError):
        _check_ident("exam-slots")

    # SQLite select with offset only (LIMIT -1 OFFSET x)
    rows = repo.select("exam_slots", limit=None, offset=0)
    assert isinstance(rows, list)


def test_evidence_packager_symlink_detection_in_archive(tmp_path):
    # Construct a container with an archive entry flagged as a symlink
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zi = zipfile.ZipInfo("symlink_entry")
        # 0o120000 in upper 16 bits indicates symlink
        zi.external_attr = 0o120000 << 16
        zf.writestr(zi, "/etc/passwd")

    import base64
    import hmac
    import hashlib
    import json
    import uuid

    zip_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    meta = json.dumps(
        {
            "roll_number": "UAISYM01",
            "student_name": "Test",
            "timestamp": "2026-01-01T00:00:00Z",
        }
    )
    body = f'''# LAYER 1
WORKSPACE_ARCHIVE_B64 = """
{zip_b64}
"""
METADATA_JSON = """
{meta}
"""
'''
    body = body.replace("\r\n", "\n").rstrip("\n")
    marker_uuid = str(uuid.uuid4())
    sig = hmac.new(HMAC_SECRET_KEY, body.encode("utf-8"), hashlib.sha256).hexdigest()
    container = body + f"""
# INTEGRITY_BLOCK_{marker_uuid}_START
HMAC_SIGNATURE = "{sig}"
"""
    # When extract_dir is provided, verify_and_unpack must detect the symlink and raise PermissionError
    with pytest.raises(PermissionError) as exc:
        verify_and_unpack(container, extract_dir=str(tmp_path))
    assert "symlink" in str(exc.value).lower()


def test_invigilator_unassigned_slot_access_denied(client, test_slot_and_cand):
    slot, cand = test_slot_and_cand
    inv_email = "inv_unassigned@test.com"
    repo.upsert(
        "faculty_users",
        {
            "email": inv_email,
            "password_hash": "dummy",
            "full_name": "Unassigned Invigilator",
            "role": "INVIGILATOR",
            "is_active": True,
            "token_version": 1,
            "created_at": "2026-01-01T00:00:00Z",
        },
        "email",
    )

    token = sign_token("faculty", {"email": inv_email, "tv": 1}, 3600)
    headers = {"Authorization": f"Bearer {token}"}

    # Slot must not be visible in list_slots
    r = client.get("/api/faculty/slots", headers=headers)
    assert r.status_code == 200
    assert not any(s["id"] == slot["id"] for s in r.json().get("slots", []))

    # All slot endpoints must return 403 Forbidden
    assert (
        client.get(f"/api/faculty/slots/{slot['id']}", headers=headers).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/faculty/slots/{slot['id']}/passwords/reveal", headers=headers
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/faculty/slots/{slot['id']}/candidates", headers=headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/lock",
            headers=headers,
            json={"reason": "test"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/pause",
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/extend",
            headers=headers,
            json={"minutes": 10},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/evacuate",
            headers=headers,
            json={"reason": "test"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/message",
            headers=headers,
            json={"message": "test"},
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/files",
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/faculty/slots/{slot['id']}/audit", headers=headers
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/faculty/slots/{slot['id']}/results.csv", headers=headers
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/marks",
            headers=headers,
            json={"faculty_marks": 10},
        ).status_code
        == 403
    )

    # Global audit log and global telemetry must block invigilator
    assert client.get("/api/faculty/audit", headers=headers).status_code == 403
    assert client.get("/api/faculty/telemetry", headers=headers).status_code == 403


def test_invigilator_assigned_slot_permitted_and_restricted_actions(
    client, test_slot_and_cand
):
    slot, cand = test_slot_and_cand
    inv_email = "inv_assigned@test.com"
    repo.upsert(
        "faculty_users",
        {
            "email": inv_email,
            "password_hash": "dummy",
            "full_name": "Assigned Invigilator",
            "role": "INVIGILATOR",
            "is_active": True,
            "token_version": 1,
            "created_at": "2026-01-01T00:00:00Z",
        },
        "email",
    )

    # Assign invigilator to slot
    repo.update(
        "exam_slots", {"assigned_invigilators": [inv_email]}, {"id": slot["id"]}
    )
    service._invalidate_slot(slot)

    token = sign_token("faculty", {"email": inv_email, "tv": 1}, 3600)
    headers = {"Authorization": f"Bearer {token}"}

    # Invigilator CAN access slot details & candidate list, but must NOT see password_plain in cand_files
    res = client.get(f"/api/faculty/slots/{slot['id']}", headers=headers)
    assert res.status_code == 200
    res_cands = client.get(
        f"/api/faculty/slots/{slot['id']}/candidates", headers=headers
    )
    assert res_cands.status_code == 200
    res_files = client.get(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/files",
        headers=headers,
    )
    assert res_files.status_code == 200
    assert "password_plain" not in (res_files.json().get("candidate") or {})

    # Start candidate so live actions (pause, evacuate) are valid
    service.start_exam(slot, cand)

    # Invigilator CAN lock and unlock
    r_lock = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/lock",
        headers=headers,
        json={"reason": "Suspicious tab switch"},
    )
    assert r_lock.status_code == 200
    assert r_lock.json()["candidate"]["is_locked"] is True

    r_unlock = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/unlock",
        headers=headers,
    )
    assert r_unlock.status_code == 200
    assert r_unlock.json()["candidate"]["is_locked"] is False

    # Invigilator CAN viva pause and resume
    r_pause = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/pause",
        headers=headers,
    )
    assert r_pause.status_code == 200
    assert r_pause.json()["candidate"]["is_paused"] is True

    r_resume = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/resume",
        headers=headers,
    )
    assert r_resume.status_code == 200
    assert r_resume.json()["candidate"]["is_paused"] is False

    # Invigilator CAN extend time
    r_ext = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/extend",
        headers=headers,
        json={"minutes": 15},
    )
    assert r_ext.status_code == 200
    assert r_ext.json()["updated"] >= 1

    # Invigilator CAN message
    r_msg = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/message",
        headers=headers,
        json={"message": "Please adjust camera angle"},
    )
    assert r_msg.status_code == 200

    # Invigilator CAN trigger emergency evacuation
    r_evac = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/evacuate",
        headers=headers,
        json={"reason": "Blue screen of death"},
    )
    assert r_evac.status_code == 200
    assert r_evac.json()["candidate"]["is_evacuated"] is True

    # Invigilator CANNOT enter viva or alter grading marks (restricted to faculty/admin)
    service.seal_submission(
        slot, cand, mode="FORCED", submitted_by="inv_assigned@test.com"
    )
    r_marks = client.put(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/marks",
        headers=headers,
        json={"faculty_marks": 18.5, "faculty_remarks": "Solid viva answers"},
    )
    assert r_marks.status_code == 403

    # Invigilator CANNOT perform structural changes (delete slot, modify config, alter papers, create slot)
    r_del = client.delete(f"/api/faculty/slots/{slot['id']}", headers=headers)
    assert r_del.status_code == 403

    r_upd = client.put(
        f"/api/faculty/slots/{slot['id']}",
        headers=headers,
        json={"exam_title": "Tampered Title"},
    )
    assert r_upd.status_code == 403

    r_paper = client.put(
        f"/api/faculty/slots/{slot['id']}/papers/SET_A",
        headers=headers,
        json={"title": "Hacked Paper"},
    )
    assert r_paper.status_code == 403

    r_create = client.post(
        "/api/faculty/slots",
        headers=headers,
        json={
            "exam_lab_id": "UAIEXAM-INVIG-CREATE",
            "exam_title": "Invigilator Exam",
            "faculty_in_charge": "Invigilator",
            "entry_password": "pass1",
            "viva_password": "pass2",
            "finish_password": "pass3",
        },
    )
    assert r_create.status_code == 403


def test_super_admin_unrestricted_scope(client, test_slot_and_cand):
    slot, _ = test_slot_and_cand
    admin_token = sign_token("faculty", {"email": SUPER_ADMIN_EMAIL, "tv": 1}, 3600)
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Super Admin can view slot even if not in assigned_invigilators
    res = client.get(f"/api/faculty/slots/{slot['id']}", headers=headers)
    assert res.status_code == 200
    assert res.json()["id"] == slot["id"]

    # Super Admin can view audit logs and user management
    assert client.get("/api/faculty/audit", headers=headers).status_code == 200
    assert client.get("/api/faculty/telemetry", headers=headers).status_code == 200
    assert client.get("/api/faculty/users", headers=headers).status_code == 200


def test_service_layer_defense_in_depth(test_slot_and_cand):
    slot, cand = test_slot_and_cand
    unassigned_actor = {
        "email": "unassigned_inv@test.com",
        "role": "INVIGILATOR",
        "full_name": "Unassigned",
    }

    with pytest.raises(ServiceError) as exc:
        service.set_lock(slot["id"], cand["roll_number"], True, unassigned_actor)
    assert exc.value.status == 403

    with pytest.raises(ServiceError) as exc:
        service.extend_time(slot["id"], 10, unassigned_actor)
    assert exc.value.status == 403

    with pytest.raises(ServiceError) as exc:
        service.reset_session(slot["id"], cand["roll_number"], unassigned_actor)
    assert exc.value.status == 403

    with pytest.raises(ServiceError) as exc:
        service.evacuate_candidate(slot["id"], cand["roll_number"], unassigned_actor)
    assert exc.value.status == 403

    with pytest.raises(ServiceError) as exc:
        service.send_message(slot["id"], "msg", unassigned_actor)
    assert exc.value.status == 403

    with pytest.raises(ServiceError) as exc:
        service.create_slot({"exam_lab_id": "UAIEXAM-TEST-X"}, unassigned_actor)
    assert exc.value.status == 403

    with pytest.raises(ServiceError) as exc:
        service.update_slot(slot["id"], {"exam_title": "New"}, unassigned_actor)
    assert exc.value.status == 403

    with pytest.raises(ServiceError) as exc:
        service.delete_slot(slot["id"], unassigned_actor)
    assert exc.value.status == 403

    with pytest.raises(ServiceError) as exc:
        service.update_question_set(
            slot["id"], "SET_A", {"title": "New"}, unassigned_actor
        )
    assert exc.value.status == 403

    with pytest.raises(ServiceError) as exc:
        service.grade_submission(
            slot["id"], cand["roll_number"], 15.0, "viva", unassigned_actor
        )
    assert exc.value.status == 403


def test_public_and_super_admin_branding(client):
    # 1. Public unauthenticated access to branding
    res = client.get("/api/public/branding")
    assert res.status_code == 200
    branding = res.json()
    assert "institution_name" in branding
    assert "portal_title" in branding
    assert "short_name" in branding
    assert "logo_url" in branding

    # 2. Non-admin cannot update branding (HTTP 403)
    faculty_email = "prof_brand_test@test.com"
    repo.upsert(
        "faculty_users",
        {
            "email": faculty_email,
            "password_hash": "dummy",
            "full_name": "Prof Brand",
            "role": "FACULTY",
            "is_active": True,
            "token_version": 1,
        },
        on_conflict="email",
    )

    faculty_token = sign_token("faculty", {"email": faculty_email, "tv": 1}, 3600)

    forbidden_payload = {"institution_name": "Hacked University"}
    res = client.put(
        "/api/faculty/settings/branding",
        json=forbidden_payload,
        headers={"Authorization": f"Bearer {faculty_token}"},
    )
    assert res.status_code == 403

    # 3. Super admin can update branding
    repo.upsert(
        "faculty_users",
        {
            "email": SUPER_ADMIN_EMAIL,
            "password_hash": hash_password(
                SUPER_ADMIN_PASSWORD, validate_strength=False
            ),
            "full_name": "Super Admin",
            "role": "SUPER_ADMIN",
            "is_active": True,
            "token_version": 1,
        },
        on_conflict="email",
    )

    admin_token = sign_token("faculty", {"email": SUPER_ADMIN_EMAIL, "tv": 1}, 3600)
    new_branding = {
        "institution_name": "Metropolitan Technical University",
        "portal_title": "MTU Online Examinations",
        "short_name": "MTU",
        "logo_url": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
    }
    res = client.put(
        "/api/faculty/settings/branding",
        json=new_branding,
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    updated = res.json()
    assert updated["institution_name"] == "Metropolitan Technical University"
    assert updated["portal_title"] == "MTU Online Examinations"
    assert updated["short_name"] == "MTU"
    assert updated["logo_url"] == "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="

    # Public branding reflects update
    res = client.get("/api/public/branding")
    assert res.status_code == 200
    assert res.json()["institution_name"] == "Metropolitan Technical University"

    # 4. Super admin GET settings branding
    res = client.get(
        "/api/faculty/settings/branding",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    assert res.json()["short_name"] == "MTU"

    # 5. Oversized logo payload rejected
    oversized = {"logo_url": "data:image/png;base64," + ("A" * 2_600_000)}
    res = client.put(
        "/api/faculty/settings/branding",
        json=oversized,
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 400


def test_custom_roll_and_exam_lab_id_prefixes(client):
    admin_actor = {
        "email": SUPER_ADMIN_EMAIL,
        "role": "SUPER_ADMIN",
        "full_name": "Admin",
    }

    # Create slot with custom non-UAI lab ID (e.g. STANFORD-2026-CS101)
    slot_id_custom = "STANFORD-2026-CS101"
    slot = service.create_slot(
        {
            "exam_lab_id": slot_id_custom,
            "exam_title": "Advanced Distributed Systems Midterm",
            "faculty_in_charge": "Prof. Turing",
            "entry_password": "custom_entry_pw",
            "viva_password": "custom_viva_pw",
            "finish_password": "custom_finish_pw",
            "num_sets": 1,
        },
        admin_actor,
    )
    assert slot["exam_lab_id"] == slot_id_custom

    # Enroll student with custom non-UAI roll number (e.g. 2026CS901)
    custom_roll = "2026CS901"
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": custom_roll,
            "full_name": "Ananya Gupta",
            "password": "stud_pass_901",
            "assigned_set": "SET_A",
        },
        admin_actor,
    )
    assert cand["roll_number"] == custom_roll

    # Launch slot so students can log in
    service.launch_slot(slot["id"], admin_actor)

    # Verify student can authenticate with custom credentials via public student login API
    res = client.post(
        "/api/student/login",
        json={
            "exam_lab_id": slot_id_custom,
            "entry_password": "custom_entry_pw",
            "roll_number": custom_roll,
            "password": "stud_pass_901",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert "token" in body
    assert body["state"]["roll_number"] == custom_roll
    assert body["state"]["slot"]["exam_lab_id"] == slot_id_custom


def test_faculty_cand_run_code(client, test_slot_and_cand):
    slot, cand = test_slot_and_cand
    admin_token = sign_token("faculty", {"email": SUPER_ADMIN_EMAIL, "tv": 1}, 3600)

    # 1. Start exam and save draft code for candidate
    cand = service.start_exam(slot, cand)
    service.save_drafts(
        slot,
        cand,
        [
            {
                "file_path": "solution.py",
                "file_content": "import sys\nname = sys.stdin.read().strip()\nprint(f'Hello {name} from Polyglot Sandbox!')\n",
            }
        ],
    )

    # 2. Faculty executes draft code with custom stdin
    res = client.post(
        f"/api/faculty/slots/{slot['id']}/candidates/{cand['roll_number']}/run",
        json={"entry_file": "solution.py", "stdin": "Prof. Evaluator"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "Hello Prof. Evaluator from Polyglot Sandbox!" in data["stdout"]
    assert data["exit_code"] == 0
