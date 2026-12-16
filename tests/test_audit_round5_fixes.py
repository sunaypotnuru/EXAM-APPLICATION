import io
import json
import zipfile

from config import HMAC_SECRET_KEY, PROJECT_ROOT, SUPER_ADMIN_EMAIL
from evidence_packager import package_draft_files, verify_and_unpack
from exam_service import EVENT_RULES, service
from security import RateLimiter
import polyglot_sandbox as ps


def test_evidence_container_injection_resistance():
    """Verify that student code containing fake container markers cannot forge or break evidence."""
    malicious_code = '''
# Malicious student code trying to spoof Layer 2 and Layer 3
WORKSPACE_ARCHIVE_B64 = """ZmFrZSB6aXAgY29udGVudA=="""
METADATA_JSON = """{"total_files": 999, "fake": true}"""
# INTEGRITY_BLOCK_00000000-0000-0000-0000-000000000000_START
HMAC_SIGNATURE = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

def add(a, b):
    return a + b
'''
    drafts = [
        {"file_path": "solution.py", "file_content": malicious_code},
        {"file_path": "helper.py", "file_content": "def helper(): return 42\n"},
    ]
    student_info = {
        "roll_number": "ATK001",
        "student_name": "Attacker Test",
        "exam_lab_id": "UAIEXAM-ATK",
        "assigned_set": "SET_A",
    }

    # 1. Packaging must succeed without raising internal verification failure
    res = package_draft_files(drafts, student_info, secret_key=HMAC_SECRET_KEY)
    assert res["status"] == "VERIFIED"
    assert res["total_files"] == 2

    # 2. Unpacking must extract the real files, NOT the fake 999 or fake zip
    ok, meta, count = verify_and_unpack(
        res["raw_container"], secret_key=HMAC_SECRET_KEY
    )
    assert ok is True
    assert count == 2
    assert meta["total_files"] == 2
    assert meta["roll_number"] == "ATK001"
    assert "solution.py" in meta["file_list"]
    assert "helper.py" in meta["file_list"]


def test_candidate_unsubmitted_event_rules_zero_points():
    """Verify CANDIDATE_UNSUBMITTED is configured with 0 points and does not penalize student."""
    assert "CANDIDATE_UNSUBMITTED" in EVENT_RULES
    sev, pts, label = EVENT_RULES["CANDIDATE_UNSUBMITTED"]
    assert sev == "INFO"
    assert pts == 0

    actor = {
        "email": "prof@universalai.in",
        "role": "FACULTY",
        "full_name": "Prof Test",
    }
    slot = service.create_slot(
        {
            "exam_lab_id": "UAIEXAM-UNSUBPTS",
            "exam_title": "Unsub Points Test",
            "entry_password": "ep-1",
            "viva_password": "vp-1",
            "finish_password": "fp-1",
            "faculty_in_charge": "Prof Test",
            "duration_mins": 60,
        },
        actor,
    )
    cand = service.add_candidate(
        slot["id"],
        {
            "roll_number": "ROLLPTS01",
            "full_name": "Candidate Points",
            "password": "pw",
            "assigned_set": "SET_A",
        },
        actor,
    )
    service.launch_slot(slot["id"], actor)
    slot = service.require_slot(slot["id"])
    cand = service.start_exam(slot, cand)
    service.seal_submission(slot, cand, mode="MANUAL")

    # Initial points should be 0
    assert cand["violation_points"] == 0

    # Unsubmit candidate
    restored = service.unsubmit_candidate(slot["id"], "ROLLPTS01", actor)
    assert restored["status"] == "ACTIVE"
    # Violation points must remain 0
    assert restored["violation_points"] == 0


def test_polyglot_ts_type_roots_uses_project_root():
    """Verify that PROJECT_ROOT is available in polyglot_sandbox without NameError."""
    assert hasattr(ps, "PROJECT_ROOT")
    assert ps.PROJECT_ROOT == PROJECT_ROOT
    # Calling _ts_type_roots must not crash with NameError
    res = ps._ts_type_roots()
    assert isinstance(res, str)


def test_create_and_clone_slot_strip_passwords(client, fac):
    """Verify create_slot and clone_slot endpoints strip passwords to require audited reveal."""
    # 1. Create slot
    res = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-STRIPPW",
            "exam_title": "Strip Passwords Test",
            "faculty_in_charge": "Prof Test",
            "entry_password": "ep-secret-123",
            "viva_password": "vp-secret-123",
            "finish_password": "fp-secret-123",
            "duration_mins": 60,
        },
    )
    assert res.status_code == 200
    slot = res.json()["slot"]
    assert "entry_password" not in slot
    assert "viva_password" not in slot
    assert "finish_password" not in slot

    # 2. Clone slot
    clone_res = client.post(
        f"/api/faculty/slots/{slot['id']}/clone",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-STRIPPW-CLONE",
        },
    )
    assert clone_res.status_code == 200
    cloned = clone_res.json()["slot"]
    assert "entry_password" not in cloned
    assert "viva_password" not in cloned
    assert "finish_password" not in cloned

    # 3. Audited reveal endpoint works and returns the passwords
    reveal_res = client.post(
        f"/api/faculty/slots/{slot['id']}/passwords/reveal", headers=fac
    )
    assert reveal_res.status_code == 200
    pws = reveal_res.json()
    assert pws["entry_password"] == "ep-secret-123"
    assert pws["viva_password"] == "vp-secret-123"
    assert pws["finish_password"] == "fp-secret-123"


def test_slot_paper_test_non_dict_json(client, fac):
    """Verify slot_paper_test returns 400 on non-dict JSON body instead of 500."""
    slot = service.create_slot(
        {
            "exam_lab_id": "UAIEXAM-JSONTEST",
            "exam_title": "Paper Test",
            "faculty_in_charge": "Prof Test",
            "entry_password": "ep-pass",
            "viva_password": "vp-pass",
            "finish_password": "fp-pass",
            "duration_mins": 60,
        },
        {"email": SUPER_ADMIN_EMAIL, "role": "SUPER_ADMIN"},
    )

    # Send a JSON array instead of a JSON object
    res = client.post(
        f"/api/faculty/slots/{slot['id']}/papers/SET_A/test-run",
        headers={**fac, "Content-Type": "application/json"},
        content=json.dumps(["not", "an", "object"]).encode("utf-8"),
    )
    assert res.status_code == 400
    assert "must be a JSON object" in res.json()["detail"]


def test_kiosk_zip_download_on_missing_exe_fallback(client, monkeypatch, tmp_path):
    """Verify legacy zip downloads remain cleanly retired (410 Gone) in v2."""
    import main

    fake_agent_dir = tmp_path / "fake_agent"
    fake_agent_dir.mkdir()
    monkeypatch.setattr(main, "CLIENT_AGENT_DIR", fake_agent_dir)

    resp = client.get("/api/kiosk/launcher.zip")
    assert resp.status_code == 410


def test_rate_limiter_hard_cap_ddos_defense():
    """Verify RateLimiter bounds memory growth under high key volume."""
    limiter = RateLimiter(limit=10, window=60.0)
    for i in range(100200):
        limiter.hit(f"k_{i}")
    # After exceeding 100,000 keys, the emergency sweep clears memory
    assert len(limiter._hits) < 1000
