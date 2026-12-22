"""
Regression tests for:
- In-app auto-updater ('Restart to Update'): /api/kiosk/app-manifest, app_main download/SHA-256 verification,
  and Windows Service / POSIX Daemon elevated update handlers
- allow_file_create=False server enforcement + late read_only dataset propagation + .xlsx/.bin dataset extensions
- PDF paper preservation across slot clone and export ZIP
- paused_total_secs banking across MCQ submit, reset_session, and evacuate
- Faculty non-owner transcript publish guard, live-slot lock-all/message guard, delete 404, CSP blob:, and Session-0 restore
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXAMPROCTOR_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
)


def _stu_headers(token: str):
    return {"Authorization": f"Bearer {token}", "User-Agent": EXAMPROCTOR_UA}


def _fac_headers(token: str):
    return {"Authorization": f"Bearer {token}", "User-Agent": "ExamProctorFaculty/2.0"}


def test_kiosk_app_manifest_update_detection_and_installer_sha(client, tmp_path, monkeypatch):
    import main

    fake_msi = tmp_path / "ExamProctor-x64.msi"
    payload_bytes = b"fake-msi-installer-binary-content-v2"
    fake_msi.write_bytes(payload_bytes)
    expected_sha = hashlib.sha256(payload_bytes).hexdigest()

    monkeypatch.setattr(
        main,
        "_resolve_native_installer",
        lambda os_name, arch="", format="": ("windows", "msi", fake_msi),
    )

    cur_hash = main.compute_agent_bundle_hash()

    r_up = client.get(
        "/api/kiosk/app-manifest",
        params={
            "os_name": "windows",
            "arch": "x64",
            "format": "msi",
            "role": "student",
            "current_version": main.APP_VERSION,
            "current_bundle_hash": "000000000000000000000000",
        },
    )
    assert r_up.status_code == 200, r_up.text
    d = r_up.json()
    assert d["available"] is True
    assert d["bundle_hash"] == cur_hash
    assert d["sha256"] == expected_sha
    assert d["size"] == len(payload_bytes)
    assert d["update_available"] is True
    assert "/api/kiosk/installer/windows" in d["download_url"]

    # Same bundle hash -> no update
    r_same = client.get(
        "/api/kiosk/app-manifest",
        params={
            "os_name": "windows",
            "current_version": main.APP_VERSION,
            "current_bundle_hash": cur_hash,
        },
    )
    assert r_same.status_code == 200
    assert r_same.json()["update_available"] is False

    # Already applied exact installer sha -> no update even if hash differs
    r_applied = client.get(
        "/api/kiosk/app-manifest",
        params={
            "os_name": "windows",
            "current_version": main.APP_VERSION,
            "current_bundle_hash": "deadbeefdeadbeefdeadbeef",
            "current_installer_sha256": expected_sha,
        },
    )
    assert r_applied.status_code == 200
    assert r_applied.json()["update_available"] is False


def test_app_main_check_and_download_apply_update_sha_verification(tmp_path, monkeypatch):
    from client_agent import app_main

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))

    good_bytes = b"verified-installer-payload"
    good_sha = hashlib.sha256(good_bytes).hexdigest()

    class _FakeResp:
        def __init__(self, raw: bytes):
            self._buf = io.BytesIO(raw)
            self.headers = {"Content-Length": str(len(raw))}

        def read(self, n: int = -1) -> bytes:
            return self._buf.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    manifest_json = json.dumps(
        {
            "version": "1.0.0",
            "bundle_hash": "abcdef123456abcdef123456",
            "available": True,
            "filename": "ExamProctor-x64.msi",
            "size": len(good_bytes),
            "sha256": good_sha,
            "download_url": "/api/kiosk/installer/windows?format=msi",
            "update_available": True,
        }
    ).encode("utf-8")

    with mock.patch("urllib.request.urlopen", return_value=_FakeResp(manifest_json)):
        chk = app_main.check_for_app_update("http://127.0.0.1:8473", app_role="student")
    assert chk["ok"] is True
    assert chk["update_available"] is True

    # Mismatch SHA-256 must fail cleanly and clean temp file
    bad_manifest = {
        "filename": "ExamProctor-x64.msi",
        "size": len(good_bytes),
        "sha256": "0" * 64,
        "download_url": "/api/kiosk/installer/windows?format=msi",
    }
    with mock.patch("urllib.request.urlopen", return_value=_FakeResp(good_bytes)):
        with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
            app_main.download_and_apply_update("http://127.0.0.1:8473", bad_manifest, app_role="student")

    # Matching SHA-256 under PYTEST_CURRENT_TEST succeeds cleanly and saves applied_installer_sha256
    pcts = []
    good_manifest = {
        "filename": "ExamProctor-x64.msi",
        "size": len(good_bytes),
        "sha256": good_sha,
        "download_url": "/api/kiosk/installer/windows?format=msi",
    }
    with mock.patch("urllib.request.urlopen", return_value=_FakeResp(good_bytes)):
        res = app_main.download_and_apply_update(
            "http://127.0.0.1:8473",
            good_manifest,
            app_role="student",
            on_progress=lambda p, s: pcts.append((p, s)),
        )
    assert res["ok"] is True
    assert res["sha256"] == good_sha
    assert Path(res["path"]).read_bytes() == good_bytes
    assert (100, "installing") in pcts
    meta = app_main._local_build_metadata("student")
    assert meta["applied_installer_sha256"] == good_sha


def test_service_and_posix_daemon_install_update_guards(tmp_path):
    from client_agent.posix_daemon import PosixRecoveryCoordinator
    from client_agent.windows_service import WindowsRecoveryCoordinator

    msi = tmp_path / "update.msi"
    msi.write_bytes(b"msi-bytes")
    msi_sha = hashlib.sha256(b"msi-bytes").hexdigest()

    pkg = tmp_path / "update.pkg"
    pkg.write_bytes(b"pkg-bytes")
    pkg_sha = hashlib.sha256(b"pkg-bytes").hexdigest()

    bad_ext = tmp_path / "bad.txt"
    bad_ext.write_bytes(b"not-an-installer")

    win_coord = WindowsRecoveryCoordinator(state_dir=tmp_path / "win_state", system_executor=lambda op, p: True)
    assert win_coord.handle_request({"verb": "INSTALL_APP_UPDATE", "installer_path": str(bad_ext), "sha256": msi_sha})["ok"] is False
    assert win_coord.handle_request({"verb": "INSTALL_APP_UPDATE", "installer_path": str(msi), "sha256": "a" * 64})["ok"] is False
    ok_win = win_coord.handle_request({"verb": "INSTALL_APP_UPDATE", "installer_path": str(msi), "sha256": msi_sha})
    assert ok_win["ok"] is True

    # Reject while active exam PID is alive (os.getpid())
    win_coord._active_pid = os.getpid()
    win_coord._active_create_time = None
    assert "active exam" in win_coord.handle_request({"verb": "INSTALL_APP_UPDATE", "installer_path": str(msi), "sha256": msi_sha})["error"].lower()

    px_coord = PosixRecoveryCoordinator(state_dir=tmp_path / "px_state", system_executor=lambda op, p: True)
    assert px_coord.handle_request({"verb": "INSTALL_PKG_UPDATE", "pkg_path": str(bad_ext), "sha256": pkg_sha})["ok"] is False
    assert px_coord.handle_request({"verb": "INSTALL_PKG_UPDATE", "pkg_path": str(pkg), "sha256": "b" * 64})["ok"] is False
    ok_px = px_coord.handle_request({"verb": "INSTALL_PKG_UPDATE", "pkg_path": str(pkg), "sha256": pkg_sha})
    assert ok_px["ok"] is True

    px_coord._active_pid = os.getpid()
    px_coord._active_create_time = None
    assert "active exam" in px_coord.handle_request({"verb": "INSTALL_PKG_UPDATE", "pkg_path": str(pkg), "sha256": pkg_sha})["error"].lower()


def test_allow_file_create_false_and_dataset_extensions_and_clone_pdf(client, fac):
    import base64
    import main

    # 1. Create slot with allow_file_create=False
    cr = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "LOCKFILES-01",
            "exam_title": "Restricted File Workspace Exam",
            "faculty_in_charge": "Prof. Turing",
            "target_year": "3rd Year",
            "duration_mins": 60,
            "num_sets": 1,
            "entry_password": "entry-lf-1",
            "viva_password": "viva-lf-1",
            "finish_password": "finish-lf-1",
            "allowed_languages": ["python"],
            "allow_file_create": False,
            "require_agent": False,
        },
    )
    assert cr.status_code == 200, cr.text
    slot = cr.json()["slot"]
    sid = slot["id"]
    assert slot["allow_file_create"] is False

    # Enroll student
    roll = "UAILOCKF01"
    enr = client.post(
        f"/api/faculty/slots/{sid}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "Dataset Student", "password": "pw1", "assigned_set": "SET_A"},
    )
    assert enr.status_code == 200, enr.text

    # Save paper with starter main.py + read-only .xlsx dataset
    xlsx_b64 = "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64," + base64.b64encode(b"PK\x03\x04xlsx").decode()
    pdf_b64 = "data:application/pdf;base64," + base64.b64encode(b"%PDF-1.4 sample paper").decode()
    pr = client.put(
        f"/api/faculty/slots/{sid}/papers/SET_A",
        headers=fac,
        json={
            "title": "Dataset Task",
            "description": "Analyze data.xlsx in main.py",
            "paper_mode": "pdf",
            "question_paper_pdf_b64": pdf_b64,
            "question_paper_pdf_name": "question.pdf",
            "files": [
                {"file_path": "main.py", "file_content": "print('starter')\n", "read_only": False},
                {"file_path": "data.xlsx", "file_content": xlsx_b64, "read_only": True},
            ],
            "test_cases": [],
        },
    )
    assert pr.status_code == 200, pr.text

    # Clone slot -> cloned slot retains PDF paper & starter files & allow_file_create=False
    cl = client.post(f"/api/faculty/slots/{sid}/clone", headers=fac, json={"exam_lab_id": "LOCKFILES-CLONE-01"})
    assert cl.status_code == 200, cl.text
    csid = cl.json()["slot"]["id"]
    assert cl.json()["slot"]["allow_file_create"] is False
    cp = client.get(f"/api/faculty/slots/{csid}/papers", headers=fac).json()["question_sets"][0]
    assert cp.get("question_paper_pdf_b64") == pdf_b64
    assert any(f["file_path"] == "data.xlsx" for f in cp.get("files", []))

    # Export original slot -> ZIP includes PDF paper
    exp = client.get(f"/api/faculty/slots/{sid}/export.zip", headers=fac)
    assert exp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exp.content)) as zf:
        names = zf.namelist()
        assert any(n.endswith(".pdf") for n in names), names

    # Launch slot and log student in
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200
    pws = client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=fac).json()
    tok = client.post(
        "/api/student/login",
        headers={"User-Agent": EXAMPROCTOR_UA},
        json={"exam_lab_id": "LOCKFILES-01", "entry_password": pws["entry_password"], "roll_number": roll, "password": "pw1"},
    ).json()["token"]
    shdr = _stu_headers(tok)
    assert client.post("/api/student/start", headers=shdr).status_code == 200

    # Student sees main.py and data.xlsx
    st = client.get("/api/student/files", headers=shdr).json()
    paths = {f["file_path"] for f in st["files"]}
    assert {"main.py", "data.xlsx"}.issubset(paths)

    # Editing starter file main.py succeeds (200)
    assert client.post(
        "/api/student/save",
        headers=shdr,
        json={"files": [{"file_path": "main.py", "file_content": "print('edited')\n"}]},
    ).status_code == 200

    # Creating new file or folder is blocked with 403
    r_new = client.post(
        "/api/student/save",
        headers=shdr,
        json={"files": [{"file_path": "cheat.py", "file_content": "print(1)\n"}]},
    )
    assert r_new.status_code == 403

    r_dir = client.post(
        "/api/student/save",
        headers=shdr,
        json={"files": [{"file_path": "extra_dir", "file_content": "", "is_directory": True}]},
    )
    assert r_dir.status_code == 403

    # Renaming or deleting starter file is blocked with 403
    assert client.post("/api/student/files/rename", headers=shdr, json={"old_path": "main.py", "new_path": "other.py"}).status_code == 403
    assert client.post("/api/student/files/delete", headers=shdr, json={"file_path": "main.py"}).status_code == 403

    # Late read-only dataset added directly via service propagates on ensure_starter_files even when drafts already exist
    main.service._write_question_set(
        sid,
        "SET_A",
        "Dataset Task",
        "Analyze data.xlsx in main.py",
        [
            {"file_path": "main.py", "file_content": "print('starter')\n", "read_only": False},
            {"file_path": "data.xlsx", "file_content": xlsx_b64, "read_only": True},
            {"file_path": "extra_dataset.bin", "file_content": "data:application/octet-stream;base64,AQID", "read_only": True},
        ],
        [],
        paper_mode="pdf",
        question_paper_pdf_b64=pdf_b64,
        question_paper_pdf_name="question.pdf",
    )
    with main.service._cache_lock:
        main.service._qsets_cache.pop(sid, None)
    st_after = client.get("/api/student/files", headers=shdr).json()
    assert "extra_dataset.bin" in {f["file_path"] for f in st_after["files"]}


def test_viva_pause_secs_banked_and_audit_rbac_and_csp_and_restore(client, fac):
    import main
    from datetime import datetime, timezone, timedelta

    # 1. CSP connect-src allows blob: (PDF preview fetch)
    hr = client.get("/api/health")
    assert hr.status_code == 200
    assert "blob:" in hr.headers.get("Content-Security-Policy", "")

    # 2. Delete nonexistent faculty returns 404
    assert client.delete("/api/faculty/users/doesnotexist@example.test", headers=fac).status_code == 404

    # 3. Create faculty with can_publish_transcripts=True (not owner of slot created by admin) + Exam Dept
    fac_other = "pubother@example.test"
    fac_pw = "Str0ng#Vault!99"
    assert client.post(
        "/api/faculty/users",
        headers=fac,
        json={"email": fac_other, "password": fac_pw, "full_name": "Prof Other", "role": "FACULTY", "can_publish_transcripts": True},
    ).status_code in (200, 201)
    tok_other = client.post("/api/faculty/login", json={"email": fac_other, "password": fac_pw}).json()["token"]

    exam_dept = "edcheck@example.test"
    assert client.post(
        "/api/faculty/users",
        headers=fac,
        json={"email": exam_dept, "password": fac_pw, "full_name": "Exam Dept Check", "role": "EXAM_DEPT"},
    ).status_code in (200, 201)
    tok_ed = client.post("/api/faculty/login", json={"email": exam_dept, "password": fac_pw}).json()["token"]

    # 3a. Coding slot to test viva pause banking on reset-session & evacuate
    cr_code = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "VIVA-CODE-01",
            "exam_title": "Coding Viva Pause Bank",
            "faculty_in_charge": "Admin",
            "target_year": "1st Year",
            "duration_mins": 45,
            "num_sets": 1,
            "entry_password": "e-vc1",
            "viva_password": "v-vc1",
            "finish_password": "f-vc1",
            "require_agent": False,
        },
    )
    assert cr_code.status_code == 200
    csid_v = cr_code.json()["slot"]["id"]
    for rno, sname in (("UAI_VB1", "S1"), ("UAI_VB2", "S2")):
        assert client.post(
            f"/api/faculty/slots/{csid_v}/candidates",
            headers=fac,
            json={"roll_number": rno, "full_name": sname, "password": "pw1", "assigned_set": "SET_A"},
        ).status_code == 200
    assert client.post(f"/api/faculty/slots/{csid_v}/launch", headers=fac).status_code == 200
    pws_c = client.post(f"/api/faculty/slots/{csid_v}/passwords/reveal", headers=fac).json()
    past_iso = (datetime.now(timezone.utc) - timedelta(seconds=35)).isoformat()
    for rno in ("UAI_VB1", "UAI_VB2"):
        t = client.post(
            "/api/student/login",
            headers={"User-Agent": EXAMPROCTOR_UA},
            json={"exam_lab_id": "VIVA-CODE-01", "entry_password": pws_c["entry_password"], "roll_number": rno, "password": "pw1"},
        ).json()["token"]
        assert client.post("/api/student/start", headers=_stu_headers(t)).status_code == 200
        assert client.post(f"/api/faculty/slots/{csid_v}/candidates/{rno}/pause", headers=fac, json={"reason": "viva"}).status_code == 200
        main.repo.update("candidates", {"pause_started_at": past_iso}, {"slot_id": csid_v, "roll_number": rno})

    assert client.post(f"/api/faculty/slots/{csid_v}/candidates/UAI_VB1/reset-session", headers=fac, json={"reason": "reset"}).status_code == 200
    c1 = main.service.get_candidate(csid_v, "UAI_VB1", fresh=True)
    assert int(c1.get("paused_total_secs") or 0) >= 30 and c1.get("pause_started_at") in (None, "")

    assert client.post(f"/api/faculty/slots/{csid_v}/candidates/UAI_VB2/evacuate", headers=fac, json={"reason": "power outage"}).status_code == 200
    c2 = main.service.get_candidate(csid_v, "UAI_VB2", fresh=True)
    assert int(c2.get("paused_total_secs") or 0) >= 30 and c2.get("pause_started_at") in (None, "")

    # 3b. MCQ slot owned by admin -> MCQ submit paused_total_secs, completed lock-all/message 400, transcript ownership
    cr = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "VIVA-BANK-01",
            "exam_title": "Viva Pause & Publish Audit",
            "faculty_in_charge": "Admin",
            "target_year": "1st Year",
            "duration_mins": 45,
            "num_sets": 1,
            "exam_type": "MCQ",
            "entry_password": "e-vb1",
            "viva_password": "v-vb1",
            "finish_password": "f-vb1",
            "require_agent": False,
        },
    )
    assert cr.status_code == 200
    sid = cr.json()["slot"]["id"]

    assert client.put(
        f"/api/faculty/slots/{sid}/papers/SET_A",
        headers=fac,
        json={
            "title": "MCQ",
            "questions": [{"id": "q1", "prompt": "1+1?", "options": ["1", "2", "3", "4"], "correct_option": "B", "marks": 2}],
        },
    ).status_code == 200
    assert client.post(
        f"/api/faculty/slots/{sid}/candidates",
        headers=fac,
        json={"roll_number": "UAI_VB3", "full_name": "S3", "password": "pw1", "assigned_set": "SET_A"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200
    pws = client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=fac).json()

    t3 = client.post(
        "/api/student/login",
        headers={"User-Agent": EXAMPROCTOR_UA},
        json={"exam_lab_id": "VIVA-BANK-01", "entry_password": pws["entry_password"], "roll_number": "UAI_VB3", "password": "pw1"},
    ).json()["token"]
    assert client.post("/api/student/start", headers=_stu_headers(t3)).status_code == 200
    main.repo.update("candidates", {"is_paused": True, "pause_started_at": past_iso}, {"slot_id": sid, "roll_number": "UAI_VB3"})

    assert client.post("/api/student/mcq/submit", headers=_stu_headers(t3), json={"password": pws["finish_password"]}).status_code == 200
    c3 = main.service.get_candidate(sid, "UAI_VB3", fresh=True)
    assert int(c3.get("paused_total_secs") or 0) >= 30 and c3.get("pause_started_at") in (None, "")

    # Complete slot -> lock-all & message return 400; non-owner faculty gets 403 on transcript publish, EXAM_DEPT gets 200
    assert client.post(f"/api/faculty/slots/{sid}/complete", headers=fac).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/lock-all", headers=fac, json={"reason": "test"}).status_code == 400
    assert client.post(f"/api/faculty/slots/{sid}/message", headers=fac, json={"message": "hi"}).status_code == 400
    assert client.post(
        f"/api/faculty/slots/{sid}/candidates/UAI_VB3/publish-transcript",
        headers=_fac_headers(tok_other),
        json={"published": True},
    ).status_code == 403
    assert client.post(
        f"/api/faculty/slots/{sid}/candidates/UAI_VB3/publish-transcript",
        headers=_fac_headers(tok_ed),
        json={"published": True},
    ).status_code == 200


def test_restore_scripts_and_session0_notification_state(tmp_path):
    win_bat = (ROOT / "scripts" / "ExamProctor_Restore_Windows.bat").read_text(encoding="utf-8")
    mac_sh = (ROOT / "scripts" / "ExamProctor_Restore_macOS.sh").read_text(encoding="utf-8")

    # Never delete faculty/server inbound firewall rule
    assert "ExamProctor - Server" not in win_bat
    # Await WinRT SetStateAsync Task instead of fire-and-forget
    assert "AsTask" in win_bat and "SetStateAsync('On')" in win_bat
    # macOS kill pattern covers unified /Applications/ExamProctor.app
    assert "ExamProctor.app" in mac_sh

    # Session 0 preserve notification_state.json for service HKU iteration
    from client_agent import proctor_agent as pa

    notif_file = tmp_path / "notification_state.json"
    notif_file.write_text("{}", encoding="utf-8")
    with mock.patch.object(pa, "_is_system_service_session", return_value=True):
        pa._restore_windows_notifications_and_focus(str(tmp_path))
    assert notif_file.is_file()


def test_server_downtime_auto_pause_compensation_and_updater_plist(client, fac):
    from datetime import datetime, timedelta, timezone
    import main

    plist_text = (ROOT / "installer" / "macos" / "com.examproctor.daemon.plist").read_text(encoding="utf-8")
    assert "<key>AbandonProcessGroup</key>" in plist_text

    cr = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "DOWNTIME-TEST-01",
            "exam_title": "Server Downtime Timer Pause Test",
            "faculty_in_charge": "Admin",
            "target_year": "2nd Year",
            "duration_mins": 30,
            "num_sets": 1,
            "entry_password": "e-dt1",
            "viva_password": "v-dt1",
            "finish_password": "f-dt1",
            "require_agent": False,
        },
    )
    assert cr.status_code == 200
    sid = cr.json()["slot"]["id"]
    for rno, nm in (("DT_ACTIVE", "Active"), ("DT_PAUSED", "Paused"), ("DT_REG", "Registered")):
        assert client.post(
            f"/api/faculty/slots/{sid}/candidates",
            headers=fac,
            json={"roll_number": rno, "full_name": nm, "password": "pw1", "assigned_set": "SET_A"},
        ).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200
    pws = client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=fac).json()

    for rno in ("DT_ACTIVE", "DT_PAUSED"):
        t = client.post(
            "/api/student/login",
            headers={"User-Agent": EXAMPROCTOR_UA},
            json={"exam_lab_id": "DOWNTIME-TEST-01", "entry_password": pws["entry_password"], "roll_number": rno, "password": "pw1"},
        ).json()["token"]
        assert client.post("/api/student/start", headers=_stu_headers(t)).status_code == 200

    # Backdate start_time to 10 min ago and server_last_alive_at to 3 min ago (180s outage)
    ten_min_ago = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
    three_min_ago = (datetime.now(timezone.utc) - timedelta(seconds=180)).isoformat()
    main.repo.update("candidates", {"start_time": ten_min_ago, "paused_total_secs": 0, "is_paused": False}, {"slot_id": sid, "roll_number": "DT_ACTIVE"})
    main.repo.update("candidates", {"start_time": ten_min_ago, "paused_total_secs": 0, "is_paused": True, "pause_started_at": three_min_ago}, {"slot_id": sid, "roll_number": "DT_PAUSED"})
    main.repo.upsert("system_settings", {"key": "server_last_alive_at", "value": three_min_ago, "updated_at": three_min_ago}, "key")

    # Snapshot other LAUNCHED slots' active candidates so this test leaves shared DB untouched
    other_active_backup = []
    for sl in main.repo.select("exam_slots", {"status": "LAUNCHED"}):
        if sl["id"] == sid:
            continue
        for oc in main.repo.select("candidates", {"slot_id": sl["id"], "status": "ACTIVE"}, limit=5000):
            other_active_backup.append((sl["id"], oc["roll_number"], int(oc.get("paused_total_secs") or 0)))

    try:
        res = main.service.compensate_server_downtime()
        assert res["compensated"] is True
        assert 175 <= res["downtime_secs"] <= 190
        assert res["affected"] >= 1
    finally:
        for osid, oroll, opaused in other_active_backup:
            main.repo.update("candidates", {"paused_total_secs": opaused}, {"slot_id": osid, "roll_number": oroll})

    c_act = main.service.get_candidate(sid, "DT_ACTIVE", fresh=True)
    c_pau = main.service.get_candidate(sid, "DT_PAUSED", fresh=True)
    c_reg = main.service.get_candidate(sid, "DT_REG", fresh=True)
    assert 175 <= int(c_act.get("paused_total_secs") or 0) <= 190
    assert int(c_pau.get("paused_total_secs") or 0) == 0  # not double-counted
    assert int(c_reg.get("paused_total_secs") or 0) == 0  # not started yet

    # Short restart (<30s) or huge overnight gap (>2h) must NOT compensate
    short_ts = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    main.repo.upsert("system_settings", {"key": "server_last_alive_at", "value": short_ts, "updated_at": short_ts}, "key")
    assert main.service.compensate_server_downtime()["compensated"] is False

    old_ts = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    main.repo.upsert("system_settings", {"key": "server_last_alive_at", "value": old_ts, "updated_at": old_ts}, "key")
    assert main.service.compensate_server_downtime()["compensated"] is False

