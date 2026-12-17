"""
Comprehensive v2 Native Architecture, Download Gate, Student Self-Service,
Strict Lockdown, Database Resilience, and Previously Untested Endpoint Suite.
"""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parent.parent
CLIENT_AGENT = ROOT / "client_agent"
if str(CLIENT_AGENT) not in sys.path:
    sys.path.insert(0, str(CLIENT_AGENT))

import app_main  # noqa: E402
import proctor_agent  # noqa: E402
import web_shell  # noqa: E402
import windows_service  # noqa: E402
import posix_daemon  # noqa: E402
from conftest import auth, student_login  # noqa: E402
from database import SQLiteBackend, SupabaseBackend  # noqa: E402


CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
EXAMPROCTOR_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
)
FACULTY_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 ExamProctorFaculty/2.0"
)
EDGE_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0"
)
TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
TINY_PNG_DATA_URL = f"data:image/png;base64,{TINY_PNG_B64}"


# ---------------------------------------------------------------------------
# 1. Server Port 8473 Configuration & Firewall Defaults
# ---------------------------------------------------------------------------
def test_default_server_port_is_8473():
    if (ROOT / ".env.example").is_file():
        assert "HOST_PORT=8473" in (ROOT / ".env.example").read_text(encoding="utf-8")
    if (ROOT / "docker-compose.yml").is_file():
        assert "HOST_PORT:-8473" in (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    if (ROOT / "frontend" / "vite.config.js").is_file():
        assert "'8473'" in (ROOT / "frontend" / "vite.config.js").read_text(encoding="utf-8")
    for bat in ("open_server_firewall.bat", "pre_exam_check.bat", "quick_deploy.bat", "SETUP_GPU_DOCKER.bat"):
        p = ROOT / bat
        if p.is_file():
            txt = p.read_text(encoding="utf-8")
            assert "8473" in txt, f"{bat} missing default port 8473"


# ---------------------------------------------------------------------------
# 2. External Browser = Auth + Download Gate Only; Native App = Exam Entry
# ---------------------------------------------------------------------------
def test_external_browsers_blocked_from_exam_entry_but_allowed_for_download_gate(client, fac):
    roll = f"UAIGATE{int(time.time()) % 10000:04d}"
    lab_id = f"UAI-GATE-{int(time.time()) % 10000:04d}"
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": roll, "full_name": "Gate Student", "year": "4th Year", "password": "Password#1"},
    ).status_code == 200
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": lab_id,
            "exam_title": "Download Gate Test",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Gate",
            "target_year": "4th Year",
            "entry_password": "enter-gate",
            "viva_password": "viva-gate",
            "finish_password": "finish-gate",
            "duration_mins": 30,
            "auto_enroll": True,
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    slot_id = r_slot.json()["slot"]["id"]
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200

    # Plain Chrome & Edge MUST be rejected on /api/student/login
    for ua in (CHROME_UA, EDGE_UA):
        r_ext = client.post(
            "/api/student/login",
            headers={"User-Agent": ua},
            json={
                "exam_lab_id": lab_id,
                "entry_password": "enter-gate",
                "roll_number": roll,
                "password": "Password#1",
                "fingerprint": "fp-ext",
            },
        )
        assert r_ext.status_code == 403

    # External Chrome CAN sign into portal-login to verify & download
    plog = client.post(
        "/api/student/portal-login",
        headers={"User-Agent": CHROME_UA},
        json={"identifier": roll, "password": "Password#1"},
    )
    assert plog.status_code == 200, plog.text
    ptok = plog.json()["token"]

    # External Chrome CANNOT invoke portal/launch-exam
    assert (
        client.post(
            "/api/student/portal/launch-exam",
            headers={"Authorization": f"Bearer {ptok}", "User-Agent": CHROME_UA},
            json={"slot_id": slot_id, "entry_password": "enter-gate"},
        ).status_code
        == 403
    )

    # Inside ExamProctor/2.0 native runtime, launch-exam + bootstrap + login succeed
    l_ok = client.post(
        "/api/student/portal/launch-exam",
        headers={"Authorization": f"Bearer {ptok}", "User-Agent": EXAMPROCTOR_UA},
        json={"slot_id": slot_id, "entry_password": "enter-gate"},
    )
    assert l_ok.status_code == 200, l_ok.text
    parsed = app_main.parse_examproctor_uri(l_ok.json()["launch_uri"])
    ex = client.post("/api/agent/exchange-ticket", json={"ticket": parsed.ticket, "vm_hint": ""})
    assert ex.status_code == 200
    boot_tok = ex.json()["kiosk_bootstrap_token"]

    # External Chrome cannot redeem bootstrap token
    assert (
        client.post(
            "/api/student/bootstrap-login",
            headers={"User-Agent": CHROME_UA},
            json={"bootstrap_token": boot_tok, "fingerprint": "fp-chr"},
        ).status_code
        == 403
    )
    # Faculty Desktop UA cannot enter student exam routes
    assert (
        client.post(
            "/api/student/bootstrap-login",
            headers={"User-Agent": FACULTY_UA},
            json={"bootstrap_token": boot_tok, "fingerprint": "fp-fac"},
        ).status_code
        == 403
    )
    # ExamProctor Desktop UA redeems bootstrap token cleanly
    boot_ok = client.post(
        "/api/student/bootstrap-login",
        headers={"User-Agent": EXAMPROCTOR_UA},
        json={"bootstrap_token": boot_tok, "fingerprint": "fp-native"},
    )
    assert boot_ok.status_code == 200, boot_ok.text


def test_faculty_login_native_flag_and_faculty_installer_route(client):
    from conftest import ADMIN_EMAIL, ADMIN_PASSWORD

    r_web = client.post(
        "/api/faculty/login",
        headers={"User-Agent": CHROME_UA},
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert r_web.status_code == 200
    assert r_web.json().get("is_native_runtime") is False

    r_app = client.post(
        "/api/faculty/login",
        headers={"User-Agent": FACULTY_UA},
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    assert r_app.status_code == 200
    assert r_app.json().get("is_native_runtime") is True

    # Installer route for faculty-windows either serves packaged file (200) or clean 404 before build
    inst = client.get("/api/kiosk/installer/faculty-windows")
    assert inst.status_code in (200, 404)


# ---------------------------------------------------------------------------
# 3. Student Self-Service Profile Picture & Password Change -> Admin Reflection
# ---------------------------------------------------------------------------
def test_student_portal_self_service_password_and_profile_photo(client, fac):
    roll = f"UAISELF{int(time.time()) % 10000:04d}"
    orig_pw = "StartPass#1"
    new_pw = "MyNewPass#99"
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": roll, "full_name": "Self Service Student", "year": "4th Year", "password": orig_pw},
    ).status_code == 200

    # Enroll into an open slot so we can verify candidate row password sync too
    s_resp = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": f"UAI-SELF-{roll[-4:]}",
            "exam_title": "Self Password Slot",
            "faculty_in_charge": "Dr. Test",
            "target_year": "4th Year",
            "entry_password": "enter-self",
            "viva_password": "viva-self",
            "finish_password": "finish-self",
            "auto_enroll": True,
        },
    )
    assert s_resp.status_code == 200
    slot_id = s_resp.json()["slot"]["id"]
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200

    plog = client.post("/api/student/portal-login", json={"identifier": roll, "password": orig_pw})
    assert plog.status_code == 200
    pheaders = {"Authorization": f"Bearer {plog.json()['token']}"}

    # Profile photo validation & update
    assert client.post(
        "/api/student/portal/profile",
        headers=pheaders,
        json={"profile_pic_b64": "https://evil.example/a.png"},
    ).status_code == 400
    assert client.post(
        "/api/student/portal/profile",
        headers=pheaders,
        json={"profile_pic_b64": f"data:image/png;base64,{'A' * 500005}"},
    ).status_code == 413

    up_pic = client.post(
        "/api/student/portal/profile",
        headers=pheaders,
        json={"profile_pic_b64": TINY_PNG_DATA_URL},
    )
    assert up_pic.status_code == 200, up_pic.text
    assert up_pic.json()["profile_pic_b64"] == TINY_PNG_DATA_URL
    assert client.get("/api/student/portal/profile", headers=pheaders).json()["profile_pic_b64"] == TINY_PNG_DATA_URL

    # Password validation & update (returns 400 rather than 401 so portal stays signed in)
    assert client.post(
        "/api/student/portal/change-password",
        headers=pheaders,
        json={"current_password": "wrong", "new_password": new_pw},
    ).status_code == 400
    assert client.post(
        "/api/student/portal/change-password",
        headers=pheaders,
        json={"current_password": orig_pw, "new_password": "short"},
    ).status_code == 400

    ch_ok = client.post(
        "/api/student/portal/change-password",
        headers=pheaders,
        json={"current_password": orig_pw, "new_password": new_pw},
    )
    assert ch_ok.status_code == 200, ch_ok.text
    assert ch_ok.json()["updated_enrollments"] >= 1

    # Admin directory shows updated password_plain & profile_pic_b64
    stu_dir = client.get("/api/faculty/students?year=4th Year", headers=fac)
    assert stu_dir.status_code == 200
    rec = next(s for s in stu_dir.json()["students"] if s["roll_number"] == roll)
    assert rec["password_plain"] == new_pw
    assert rec["profile_pic_b64"] == TINY_PNG_DATA_URL

    # Old password fails, new password logs into portal AND into enrolled exam slot
    assert client.post("/api/student/portal-login", json={"identifier": roll, "password": orig_pw}).status_code == 401
    assert client.post("/api/student/portal-login", json={"identifier": roll, "password": new_pw}).status_code == 200
    assert (
        client.post(
            "/api/student/login",
            headers={"User-Agent": EXAMPROCTOR_UA},
            json={
                "exam_lab_id": f"UAI-SELF-{roll[-4:]}",
                "entry_password": "enter-self",
                "roll_number": roll,
                "password": new_pw,
                "fingerprint": "fp-newpw",
            },
        ).status_code
        == 200
    )


# ---------------------------------------------------------------------------
# 4. Strict App Lockdown (`keylo.exe` + AI + Wildcard Visible GUI Kill)
# ---------------------------------------------------------------------------
def test_strict_blacklist_and_wildcard_visible_app_termination():
    for proc in (
        "keylo.exe", "antigravity.exe", "agy.exe", "cursor.exe", "kiro.exe",
        "code.exe", "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe",
    ):
        assert proctor_agent.is_blacklisted_process(proc) is True, f"{proc} must be blacklisted"

    # Protected ExamProctor binaries & explorer shell remain protected
    for safe in ("examproctor.exe", "qtwebengineprocess.exe", "examproctorservice.exe", "dwm.exe"):
        assert proctor_agent.is_blacklisted_process(safe) is False

    wd = proctor_agent.Watchdog("http://localhost:8473", "slot-1", "ROLL1", "key1", ".")
    killed_pids = []
    wd._visible_window_pids = MagicMock(return_value={2022, 3033})
    wd._process_snapshot = MagicMock(
        return_value=[
            (2022, 1, "random_cheat_viewer.exe"),
            (3033, 1, "examproctor.exe"),
            (4044, 1, "keylo.exe"),
        ]
    )
    wd._is_verified_system_exe = MagicMock(return_value=False)
    wd._kill_tree = MagicMock(side_effect=lambda pid, procs, image_name="": killed_pids.append((pid, image_name)) or True)
    wd._stop_remote_services = MagicMock()
    wd.report = MagicMock()

    wd._scan_processes()
    assert (2022, "random_cheat_viewer.exe") in killed_pids
    assert (4044, "keylo.exe") in killed_pids
    assert all(pid != 3033 for pid, _ in killed_pids)


# ---------------------------------------------------------------------------
# 5. Client Agent Faculty Role, Branding Icon ICO & Bridge Cleanup
# ---------------------------------------------------------------------------
def test_app_main_faculty_intent_and_branding_ico_conversion(tmp_path):
    fac_intent = app_main.parse_launch_intent(["--faculty", "--server", "http://192.168.137.1:8473"])
    assert fac_intent.action == "faculty"
    assert fac_intent.app_role == "faculty"
    assert fac_intent.server_url == "http://192.168.137.1:8473"

    raw = base64.b64decode(TINY_PNG_B64)
    out_ico = tmp_path / "branding.ico"
    ok = web_shell.build_ico_from_image_bytes(raw, out_ico)
    if web_shell._qt_available():
        assert ok is True
        data = out_ico.read_bytes()
        # ICO header: reserved(0), type(1=icon), image count(6 sizes)
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        assert (reserved, kind, count) == (0, 1, 6)

    # Verify _LocalhostTcpBridge cleanup doesn't get shadowed by AgentHookBridge
    ws_src = (CLIENT_AGENT / "web_shell.py").read_text(encoding="utf-8")
    assert "hook_bridge = AgentHookBridge()" in ws_src
    assert "bridge.stop()" in ws_src


# ---------------------------------------------------------------------------
# 6. Database Schema Migration & Supabase Fallback Resilience
# ---------------------------------------------------------------------------
def test_sqlite_legacy_migration_and_supabase_profile_pic_fallback(tmp_path):
    db_file = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE exam_slots (id TEXT PRIMARY KEY, exam_lab_id TEXT UNIQUE, exam_title TEXT)")
    conn.execute("CREATE TABLE code_drafts (id TEXT PRIMARY KEY, slot_id TEXT, roll_number TEXT, file_path TEXT, content TEXT)")
    conn.execute("CREATE TABLE academic_students (id TEXT PRIMARY KEY, roll_number TEXT UNIQUE, full_name TEXT, year TEXT, password_hash TEXT)")
    conn.commit()
    conn.close()

    backend = SQLiteBackend(str(db_file))
    try:
        cols_slots = {r["name"] for r in backend.conn.execute("PRAGMA table_info(exam_slots)").fetchall()}
        cols_drafts = {r["name"] for r in backend.conn.execute("PRAGMA table_info(code_drafts)").fetchall()}
        cols_stu = {r["name"] for r in backend.conn.execute("PRAGMA table_info(academic_students)").fetchall()}
        assert {"sql_dialect", "created_by", "faculty_email"}.issubset(cols_slots)
        assert "is_directory" in cols_drafts
        assert "profile_pic_b64" in cols_stu
    finally:
        backend.close()

    supa = SupabaseBackend(rest_url="https://mock.supabase.co/rest/v1", key="mock-key")
    err_resp = MagicMock()
    err_resp.status_code = 400
    err_resp.text = '{"code":"PGRST204","message":"Could not find the \'profile_pic_b64\' column of \'academic_students\' in the schema cache"}'
    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.json.return_value = [{"id": "stu-r1", "roll_number": "R1", "full_name": "Student One"}]
    supa.client.request = MagicMock(side_effect=[err_resp, ok_resp])

    rows = supa.update("academic_students", {"profile_pic_b64": TINY_PNG_DATA_URL, "updated_at": "now"}, where={"roll_number": "R1"})
    assert rows[0]["profile_pic_b64"] == TINY_PNG_DATA_URL
    assert "profile_pic_b64" in supa._missing_columns.get("academic_students", set())


# ---------------------------------------------------------------------------
# 7. Coverage of Missing Backend Endpoints & WebSocket Paths
# ---------------------------------------------------------------------------
def test_missing_student_mcq_sql_unlock_and_logout_endpoints(client, fac):
    # Create MCQ slot
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": "UAIMCQ01", "full_name": "MCQ Student", "year": "1st Year", "password": "pw1"},
    ).status_code == 200
    mcq_slot_r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": f"UAI-MCQ-{int(time.time()) % 10000}",
            "exam_title": "MCQ Endpoints Slot",
            "exam_type": "MCQ",
            "faculty_in_charge": "Dr. MCQ",
            "target_year": "1st Year",
            "entry_password": "mcq-entry",
            "viva_password": "mcq-viva",
            "finish_password": "mcq-finish",
            "auto_enroll": True,
        },
    )
    assert mcq_slot_r.status_code == 200
    mslot = mcq_slot_r.json()["slot"]
    for scode in mslot.get("set_codes") or ["SET_A"]:
        assert (
            client.put(
                f"/api/faculty/slots/{mslot['id']}/papers/{scode}",
                headers=fac,
                json={
                    "title": f"MCQ Set {scode}",
                    "description": "",
                    "questions": [
                        {
                            "id": "q1",
                            "question": "2+2=?",
                            "options": [
                                {"id": "A", "text": "3"},
                                {"id": "B", "text": "4"},
                                {"id": "C", "text": "5"},
                                {"id": "D", "text": "6"},
                            ],
                            "correct_option": "B",
                            "points": 2.0,
                        }
                    ],
                },
            ).status_code
            == 200
        )
    assert client.post(f"/api/faculty/slots/{mslot['id']}/launch", headers=fac).status_code == 200

    s_login = student_login(client, mslot["exam_lab_id"], "UAIMCQ01", password="pw1", entry="mcq-entry")
    assert s_login.status_code == 200
    shdr = auth(s_login)
    assert client.post("/api/student/start", headers=shdr, json={"vm_hint": ""}).status_code == 200

    # MCQ HTTP endpoints
    qs = client.get("/api/student/mcq/questions", headers=shdr)
    assert qs.status_code == 200
    q_list = qs.json()["questions"]
    assert len(q_list) >= 1
    correct_opt_id = next(o["id"] for o in q_list[0]["options"] if o["text"] == "4")
    assert client.post(
        "/api/student/mcq/response",
        headers=shdr,
        json={"question_id": q_list[0]["id"], "selected_option": correct_opt_id, "marked_review": False},
    ).status_code == 200
    # /api/student/sql-info blocked on MCQ slot (403)
    assert client.get("/api/student/sql-info", headers=shdr).status_code == 403

    # Lock & unlock student via HTTP /api/student/unlock
    assert client.post(f"/api/faculty/slots/{mslot['id']}/candidates/UAIMCQ01/lock", headers=fac, json={"reason": "test lock"}).status_code == 200
    assert client.post("/api/student/unlock", headers=shdr, json={"password": "wrong-password"}).status_code in (401, 403)
    assert client.post("/api/student/unlock", headers=shdr, json={"password": "mcq-viva"}).status_code == 200

    # Submit MCQ & logout
    sub = client.post("/api/student/mcq/submit", headers=shdr, json={"password": "mcq-finish"})
    assert sub.status_code == 200
    assert (sub.json().get("evaluation") or {}).get("score", 0) >= 2
    assert client.post("/api/student/logout", headers=shdr).status_code == 200


def test_missing_faculty_slot_candidate_agent_and_user_endpoints(client, fac, live_slot):
    # Clone live_slot into an isolated slot so session-scoped live_slot remains untouched
    cov_lab = f"COVGATE-{int(time.time()) % 10000}"
    src_clone = client.post(
        f"/api/faculty/slots/{live_slot['id']}/clone",
        headers=fac,
        json={"exam_lab_id": cov_lab, "entry_password": "enter-1"},
    )
    assert src_clone.status_code == 200, src_clone.text
    slot_id = src_clone.json()["slot"]["id"]
    assert client.put(
        f"/api/faculty/slots/{slot_id}",
        headers=fac,
        json={"entry_password": "enter-1", "viva_password": "viva-1", "finish_password": "finish-1"},
    ).status_code == 200
    roll = "UAICOV003"
    assert client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "Coverage Student", "password": "pw-test"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200

    # Excel template & profile update
    tpl = client.get("/api/faculty/students/template", headers=fac)
    assert tpl.status_code == 200
    assert ".xlsx" in tpl.headers.get("content-disposition", "")
    assert client.patch("/api/faculty/profile", headers=fac, json={"full_name": "Admin Verified"}).status_code == 200

    # Clone, shuffle, lock-all, reopen, messages, candidate actions, snapshot & evaluate-all
    assert client.get(f"/api/faculty/slots/{slot_id}/messages", headers=fac).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/candidates/{roll}/set", headers=fac, json={"assigned_set": "SET_B"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/shuffle", headers=fac, json={"mode": "balanced"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/candidates/{roll}/incident-note", headers=fac, json={"reason": "Checked desk"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/candidates/{roll}/reset-session", headers=fac).status_code == 200

    # Agent register + agent snapshot + snapshot-info
    reg = client.post(
        "/api/agent/register",
        json={"exam_lab_id": cov_lab, "entry_password": "enter-1", "roll_number": roll},
    )
    assert reg.status_code == 200
    akey = reg.json()["agent_key"]
    tiny_jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 160 + b"\xff\xd9"
    snap = client.post(
        "/api/agent/snapshot",
        data={"slot_id": slot_id, "roll_number": roll, "agent_key": akey},
        files={"file": ("cam.jpg", io.BytesIO(tiny_jpg), "image/jpeg")},
    )
    assert snap.status_code == 200
    assert client.get(f"/api/faculty/slots/{slot_id}/candidates/{roll}/snapshot-info", headers=fac).status_code == 200

    # Student runs SQL-info / submit / evaluate-all / export-job / evidence
    s_in = student_login(client, cov_lab, roll, password="pw-test", entry="enter-1")
    sh = auth(s_in)
    assert client.post("/api/student/start", headers=sh).status_code == 200
    assert client.get("/api/student/sql-info", headers=sh).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/candidates/{roll}/run", headers=fac, json={"entry_file": "sum.py", "stdin": "4 5\n"}).status_code == 200
    assert client.post("/api/student/submit", headers=sh, json={"password": "finish-1"}).status_code == 200
    assert client.get(f"/api/faculty/slots/{slot_id}/candidates/{roll}/evidence", headers=fac).status_code == 200

    ev = client.post(f"/api/faculty/slots/{slot_id}/evaluate-all?async_mode=false&force=true", headers=fac)
    assert ev.status_code == 200

    ex_job = client.post(f"/api/faculty/slots/{slot_id}/export-job", headers=fac)
    assert ex_job.status_code in (200, 202)
    job_id = ex_job.json()["job_id"]
    for _ in range(50):
        st = client.get(f"/api/faculty/slots/{slot_id}/export-job/{job_id}", headers=fac).json()
        if st.get("status") in ("READY", "DONE", "done", "ERROR", "FAILED"):
            break
        time.sleep(0.1)
    assert st.get("status") in ("READY", "DONE", "done")
    assert client.get(f"/api/faculty/slots/{slot_id}/export-job/{job_id}/download", headers=fac).status_code == 200

    assert client.post(f"/api/faculty/slots/{slot_id}/lock-all", headers=fac, json={"reason": "Security lock all"}).status_code == 200
    cloned = client.post(f"/api/faculty/slots/{slot_id}/clone", headers=fac, json={"exam_lab_id": f"CLONE-{int(time.time()) % 10000}"})
    assert cloned.status_code == 200
    cloned_id = cloned.json()["slot"]["id"]
    assert client.post(
        f"/api/faculty/slots/{cloned_id}/candidates",
        headers=fac,
        json={"roll_number": "UAITEST000", "full_name": "Tester 0", "password": "pw-test"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{cloned_id}/launch", headers=fac).status_code == 200
    assert client.post(f"/api/faculty/slots/{cloned_id}/complete", headers=fac).status_code == 200
    assert client.post(f"/api/faculty/slots/{cloned_id}/reopen", headers=fac).status_code == 200

    # Faculty WebSocket subscribe & ping
    from concurrent.futures import CancelledError as _FuturesCancelledError

    f_tok = fac["Authorization"].split(" ", 1)[1]
    ws_verified = False
    try:
        with client.websocket_connect(f"/ws/faculty?token={f_tok}&slot_id={slot_id}") as ws:
            hello = ws.receive_json()
            assert hello.get("event") == "hello"
            ws.send_json({"type": "ping"})
            msg = ws.receive_json()
            assert msg.get("event") == "pong"
            ws.send_json({"type": "subscribe", "slot_id": cloned_id})
            ws.send_json({"type": "ping"})
            msg2 = ws.receive_json()
            assert msg2.get("event") in ("pong", "subscribed", "snapshot")
            ws_verified = True
            try:
                ws.close()
            except Exception:
                pass
    except _FuturesCancelledError:
        pass  # Starlette TestClient portal exit timing on Windows
    assert ws_verified

    # PATCH /api/faculty/users/{email} & logout token revocation
    temp_email = f"tempfac{int(time.time()) % 10000}@example.test"
    assert client.post(
        "/api/faculty/users",
        headers=fac,
        json={"email": temp_email, "full_name": "Temp Fac", "password": "TempPass#2026!", "role": "FACULTY"},
    ).status_code == 200
    assert client.patch(f"/api/faculty/users/{temp_email}", headers=fac, json={"is_active": False}).status_code == 200
    assert client.patch(f"/api/faculty/users/{temp_email}", headers=fac, json={"is_active": True}).status_code == 200
    tl = client.post("/api/faculty/login", json={"email": temp_email, "password": "TempPass#2026!"})
    assert tl.status_code == 200
    thdr = {"Authorization": f"Bearer {tl.json()['token']}"}
    # Self-service password change alias (/api/faculty/change-password) revokes session cleanly
    ch_fac = client.post(
        "/api/faculty/change-password",
        headers=thdr,
        json={"current_password": "TempPass#2026!", "new_password": "TempPass#2027!"},
    )
    assert ch_fac.status_code == 200, ch_fac.text
    assert client.get("/api/faculty/me", headers=thdr).status_code == 401
    tl2 = client.post("/api/faculty/login", json={"email": temp_email, "password": "TempPass#2027!"})
    assert tl2.status_code == 200
    thdr2 = {"Authorization": f"Bearer {tl2.json()['token']}"}
    # Non-admin FACULTY can update full_name, but CANNOT change designation or department (403)
    assert client.patch("/api/faculty/profile", headers=thdr2, json={"full_name": "Temp Fac Updated"}).status_code == 200
    assert client.patch("/api/faculty/profile", headers=thdr2, json={"designation": "Dean"}).status_code == 403
    assert client.patch("/api/faculty/profile", headers=thdr2, json={"department": "Other Dept"}).status_code == 403
    assert client.post("/api/faculty/logout", headers=thdr2).status_code == 200
    assert client.get("/api/faculty/me", headers=thdr2).status_code == 401

    # Retired v1 routes remain 410 Gone
    for p in ("/api/kiosk/download.zip", "/unlock.bat", "/api/kiosk/emergency-unlock.bat", "/api/kiosk/unlock.ps1", "/unlock.sh", "/api/kiosk/emergency-unlock.sh"):
        assert client.get(p).status_code == 410


# ---------------------------------------------------------------------------
# 8. Frontend Native Runtime Detection, Auth-First Portal & Isolation Checks
# ---------------------------------------------------------------------------
def test_frontend_native_detection_and_bootstrap_fix():
    node = shutil.which("node")
    api_js = ROOT / "frontend" / "src" / "services" / "api.js"
    if not node or not api_js.is_file():
        pytest.skip("Node not present")
    js = r"""
import fs from 'node:fs';
const src = fs.readFileSync(process.argv[1], 'utf8');
const m1 = src.match(/export function detectNativeRuntime\(\) \{[\s\S]*?\n\}/);
const m2 = src.match(/export function detectBrowser\(\) \{[\s\S]*?\n\}/);
const fnCode = m1[0].replace('export ', '') + '\n' + m2[0].replace('export ', '');
const evalRt = (ua) => new Function('navigator', 'window', fnCode + '; return { rt: detectNativeRuntime(), br: detectBrowser() };')({ userAgent: ua }, { chrome: {} });
const stu = evalRt('Mozilla/5.0 Chrome/126.0.0.0 ExamProctor/2.0');
const fac = evalRt('Mozilla/5.0 Chrome/126.0.0.0 ExamProctorFaculty/2.0');
const chr = evalRt('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36');
if (!stu.rt.isStudentNative || stu.rt.isFacultyNative || !stu.br.allowed) process.exit(1);
if (!fac.rt.isFacultyNative || fac.rt.isStudentNative || fac.br.allowed) process.exit(2);
if (chr.rt.isStudentNative || chr.rt.isFacultyNative || chr.br.allowed) process.exit(3);
"""
    r = subprocess.run([node, "--input-type=module", "-e", js, str(api_js)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, f"JS runtime detection failed ({r.returncode}): {r.stderr}"

    # Verify bootstrapLogin object bug fix, zero pre-login student download prompt, and Faculty Browser Portal
    stu_app_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentApp.jsx").read_text(encoding="utf-8")
    assert "bootstrap_token: bootstrapToken" in stu_app_src
    assert "if (!browserCheck.allowed && state)" in stu_app_src

    stu_dash_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
    assert "stu-download-box" not in stu_dash_src
    pre_login_block = stu_dash_src.split("/* ======================= SIDEBAR + MAIN SHELL =======================")[0]
    assert "installerUrl(" not in pre_login_block

    fac_view_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "FacultyView.jsx").read_text(encoding="utf-8")
    fac_sidebar_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "Sidebar.jsx").read_text(encoding="utf-8")
    downloads_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "DownloadsPage.jsx").read_text(encoding="utf-8")
    assert "DownloadsPage" in fac_view_src and "isFacultyNative" in fac_view_src
    assert "FacultyDownloadGate" not in fac_view_src
    assert "isUnsupportedMobile" in fac_view_src
    assert "Download Apps" in fac_sidebar_src and "navGo('downloads')" in fac_sidebar_src
    assert "ExamProctor Faculty Desktop" in downloads_src and "ExamProctor Student Kiosk" in downloads_src
    fac_portal_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "FacultyBrowserPortal.jsx").read_text(encoding="utf-8")
    assert "My Exam Slots" in fac_portal_src and "Profile & Password" in fac_portal_src and "facultyApi.changePassword" in fac_portal_src


def test_student_faculty_runtime_and_installer_isolation():
    stu_prefs = app_main._default_prefs_path("student")
    fac_prefs = app_main._default_prefs_path("faculty")
    assert stu_prefs != fac_prefs
    assert "ExamProctorFaculty" in str(fac_prefs) or "examproctor-faculty" in str(fac_prefs)
    fac_icon = str(app_main._branding_icon_path("faculty"))
    assert fac_icon != str(app_main._branding_icon_path("student"))
    assert "ExamProctorFaculty" in fac_icon or "examproctor-faculty" in fac_icon

    sc_intent = app_main.parse_launch_intent(["--faculty", "--self-check"])
    assert sc_intent.action == "self-check" and sc_intent.app_role == "faculty"
    if web_shell._qt_available():
        assert app_main.run_self_check("student") == 0
        assert app_main.run_self_check("faculty") == 0

    ws_src = (CLIENT_AGENT / "web_shell.py").read_text(encoding="utf-8")
    assert "QApplication.instance() or _ExamQApplication(clean_argv)" in ws_src
    assert 'self._profile.setPersistentCookiesPolicy(' in ws_src
    assert 'QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies' in ws_src
    assert 'AllowPersistentCookies' not in ws_src

    for wxs_name in ("Product.wxs", "FacultyProduct.wxs"):
        wxs_path = ROOT / "installer" / "windows" / wxs_name
        if wxs_path.is_file():
            wxs_src = wxs_path.read_text(encoding="utf-8")
            assert 'AllowDowngrades="yes"' in wxs_src
