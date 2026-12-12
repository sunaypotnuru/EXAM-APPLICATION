"""
Verification tests for:
- Foreground application & window title capture in anomaly logs
- macOS & Windows Bluetooth permission preflight & TCC wiring
- Student clickable non-tabular anomaly summary endpoint & UI wiring
- Role-based 2-option publishing (Marks Only vs Marks & Transcripts),
  DEAN / EXAM_DEPT roles, Admin transcript grant, per-student transcript publish,
  absent candidate grading, co-invigilator RBAC hardening, and legacy DB migration.
"""
import os
import sqlite3
import tempfile
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parent.parent
EXAMPROCTOR_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
)


def _mk_headers(token: str):
    return {"Authorization": f"Bearer {token}", "User-Agent": "ExamProctorFaculty/2.0"}


def _stu_headers(token: str):
    return {"Authorization": f"Bearer {token}", "User-Agent": EXAMPROCTOR_UA}


def test_foreground_app_preservation_and_student_anomalies(client, fac):
    """Distinct foreground apps switched within cooldown must both log with app_name/window_title & appear in /api/student/anomalies."""
    lab_id = "FGAPP-TEST-01"
    cr = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": lab_id,
            "exam_title": "Foreground App Tracking Exam",
            "faculty_in_charge": "Prof. Ada",
            "target_year": "2nd Year",
            "duration_mins": 60,
            "num_sets": 1,
            "entry_password": "entry-fg-1",
            "viva_password": "viva-fg-1",
            "finish_password": "finish-fg-1",
            "allowed_languages": ["python"],
            "require_agent": False,
        },
    )
    assert cr.status_code == 200, cr.text
    slot = cr.json()["slot"]
    sid = slot["id"]
    pws = client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=fac).json()

    assert (
        client.put(
            f"/api/faculty/slots/{sid}/papers/SET_A",
            headers=fac,
            json={"title": "Q1", "description": "Print hello", "files": [{"file_path": "main.py", "file_content": "print(1)\n"}], "test_cases": []},
        ).status_code
        == 200
    )
    roll = "FGSTU01"
    assert (
        client.post(
            f"/api/faculty/slots/{sid}/candidates",
            headers=fac,
            json={"roll_number": roll, "full_name": "Foreground Tester", "password": "pw-fg"},
        ).status_code
        == 200
    )
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200

    s_login = client.post(
        "/api/student/login",
        headers={"User-Agent": EXAMPROCTOR_UA},
        json={"exam_lab_id": lab_id, "entry_password": pws["entry_password"], "roll_number": roll, "password": "pw-fg"},
    )
    assert s_login.status_code == 200, s_login.text
    shdr = _stu_headers(s_login.json()["token"])
    assert client.post("/api/student/start", headers=shdr).status_code == 200

    from main import service

    fresh_slot = service.require_slot(sid)
    fresh_cand = service.get_candidate(sid, roll, fresh=True)
    r1 = service.log_event(
        fresh_slot,
        fresh_cand,
        "FOREGROUND_APP_CHANGED",
        {"detail": "Discord came to foreground", "app_name": "Discord", "window_title": "#answers", "process": "discord.exe"},
        source="AGENT",
    )
    r2 = service.log_event(
        fresh_slot,
        service.get_candidate(sid, roll, fresh=True),
        "FOREGROUND_APP_CHANGED",
        {"detail": "VS Code came to foreground", "app_name": "VS Code", "window_title": "cheat.py", "process": "code.exe"},
        source="AGENT",
    )
    assert not r1.get("throttled")
    assert not r2.get("throttled")
    # Second distinct focus event inside 8s keeps 0 duplicate points while preserving telemetry row!
    assert r2["points_added"] == 0

    anom_res = client.get("/api/student/anomalies", headers=shdr)
    assert anom_res.status_code == 200, anom_res.text
    anoms = anom_res.json()["anomalies"]
    apps = [a.get("app_name") for a in anoms if a.get("event_type") == "FOREGROUND_APP_CHANGED"]
    assert "Discord" in apps and "VS Code" in apps
    assert all("client_ip" not in a for a in anoms)

    # Also included in /api/student/state
    st_res = client.get("/api/student/state", headers=shdr)
    assert st_res.status_code == 200
    assert any(a.get("app_name") == "VS Code" for a in (st_res.json().get("anomalies") or []))

    # Add an absent/unsubmitted LAB candidate, conclude, grade manually, and verify evaluate doesn't wipe or run empty files
    abs_roll = "FGABSENT02"
    assert client.post(f"/api/faculty/slots/{sid}/candidates", headers=fac, json={"roll_number": abs_roll, "full_name": "Absent Lab Stu", "password": "pw-ab"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/complete", headers=fac).status_code == 200
    assert client.put(f"/api/faculty/slots/{sid}/candidates/{abs_roll}/marks", headers=fac, json={"faculty_marks": 8.0, "faculty_remarks": "Viva only"}).status_code == 200
    ev_lab_abs = client.post(f"/api/faculty/slots/{sid}/candidates/{abs_roll}/evaluate", headers=fac)
    assert ev_lab_abs.status_code == 400
    subs_rows = client.get(f"/api/faculty/slots/{sid}/submissions", headers=fac).json()["submissions"]
    abs_sub = next(x for x in subs_rows if x["roll_number"] == abs_roll)
    assert abs_sub["faculty_marks"] == 8.0 and abs_sub["score"] is None


def test_role_based_publish_dean_exam_dept_and_co_invigilator_hardening(client, fac):
    """Verify 2-option publishing, DEAN/EXAM_DEPT access, admin grant, per-student transcript, absent grading & co-invig RBAC."""
    fac1_email = "prof.owner@example.test"
    fac2_email = "prof.coinvig@example.test"
    dean_email = "dean.academics@example.test"
    exam_email = "controller.exams@example.test"
    pw = "SecurePass#2026"

    for em in (fac1_email, fac2_email, dean_email, exam_email):
        client.delete(f"/api/faculty/users/{em}", headers=fac)

    assert client.post("/api/faculty/users", headers=fac, json={"email": fac1_email, "password": pw, "full_name": "Prof. Owner", "role": "FACULTY"}).status_code == 200
    assert client.post("/api/faculty/users", headers=fac, json={"email": fac2_email, "password": pw, "full_name": "Prof. CoInvig", "role": "FACULTY"}).status_code == 200
    assert client.post("/api/faculty/users", headers=fac, json={"email": dean_email, "password": pw, "full_name": "Dr. Dean", "role": "DEAN"}).status_code == 200
    assert client.post("/api/faculty/users", headers=fac, json={"email": exam_email, "password": pw, "full_name": "Exam Controller", "role": "EXAM_DEPT"}).status_code == 200

    h_fac1 = _mk_headers(client.post("/api/faculty/login", json={"email": fac1_email, "password": pw}).json()["token"])
    h_fac2 = _mk_headers(client.post("/api/faculty/login", json={"email": fac2_email, "password": pw}).json()["token"])
    h_dean = _mk_headers(client.post("/api/faculty/login", json={"email": dean_email, "password": pw}).json()["token"])
    h_exam = _mk_headers(client.post("/api/faculty/login", json={"email": exam_email, "password": pw}).json()["token"])

    # Owner creates an MCQ slot with co-invigilator fac2
    cr = client.post(
        "/api/faculty/slots",
        headers=h_fac1,
        json={
            "exam_lab_id": "PUB-ROLE-01",
            "exam_title": "Two-Option Publish & Dean Exam",
            "faculty_in_charge": "Prof. Owner",
            "target_year": "3rd Year",
            "duration_mins": 45,
            "num_sets": 1,
            "exam_type": "MCQ",
            "assigned_invigilators": [fac2_email],
            "entry_password": "entry-pub-1",
            "viva_password": "viva-pub-1",
            "finish_password": "finish-pub-1",
        },
    )
    assert cr.status_code == 200, cr.text
    sid = cr.json()["slot"]["id"]

    assert (
        client.put(
            f"/api/faculty/slots/{sid}/papers/SET_A",
            headers=h_fac1,
            json={
                "title": "MCQ Set A",
                "description": "",
                "questions": [
                    {"id": "q1", "prompt": "2+2?", "options": ["3", "4", "5", "6"], "correct_option": "B", "marks": 10},
                ],
            },
        ).status_code
        == 200
    )

    roll1, roll2 = "PUBSTU01", "PUBSTU02"
    for rn, nm in ((roll1, "Active Stu"), (roll2, "Absent Stu")):
        assert client.post("/api/faculty/students", headers=fac, json={"roll_number": rn, "full_name": nm, "year": "3rd Year", "password": "stu-pw"}).status_code == 200
        assert client.post(f"/api/faculty/slots/{sid}/candidates", headers=h_fac1, json={"roll_number": rn, "full_name": nm, "password": "stu-pw"}).status_code == 200

    # Non-owner co-invigilator RBAC checks
    assert client.put(f"/api/faculty/slots/{sid}", headers=h_fac2, json={"duration_mins": 120}).status_code == 403
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=h_fac2).status_code == 403
    assert client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=h_fac2).status_code == 403
    assert client.get(f"/api/faculty/slots/{sid}/papers", headers=h_fac2).status_code == 403
    # DEAN & EXAM_DEPT can read papers on non-owned slots, but cannot mutate papers
    assert client.get(f"/api/faculty/slots/{sid}/papers", headers=h_dean).status_code == 200
    assert client.get(f"/api/faculty/slots/{sid}/papers", headers=h_exam).status_code == 200
    assert client.put(f"/api/faculty/slots/{sid}/papers/SET_A", headers=h_dean, json={"title": "Blocked"}).status_code == 403
    co_cands = client.get(f"/api/faculty/slots/{sid}/candidates", headers=h_fac2).json()["candidates"]
    assert all("password_plain" not in c for c in co_cands)
    co_files = client.get(f"/api/faculty/slots/{sid}/candidates/{roll1}/files", headers=h_fac2).json()
    assert "password_plain" not in co_files["candidate"]
    if co_files.get("mcq_paper"):
        assert all("correct_option" not in q and "correct_options" not in q for q in co_files["mcq_paper"].get("questions", []))

    # Owner launches & completes slot
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=h_fac1).status_code == 200
    pws = client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=h_fac1).json()
    s1 = client.post(
        "/api/student/login",
        headers={"User-Agent": EXAMPROCTOR_UA},
        json={"exam_lab_id": "PUB-ROLE-01", "entry_password": pws["entry_password"], "roll_number": roll1, "password": "stu-pw"},
    ).json()["token"]
    assert client.post("/api/student/start", headers=_stu_headers(s1)).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/complete", headers=h_fac1).status_code == 200

    # Grade absent/unsubmitted roll2 cleanly without 404
    g_abs = client.put(
        f"/api/faculty/slots/{sid}/candidates/{roll2}/marks",
        headers=h_fac1,
        json={"faculty_marks": 4.5, "faculty_remarks": "Oral make-up"},
    )
    assert g_abs.status_code == 200, g_abs.text
    assert g_abs.json()["submission"]["faculty_marks"] == 4.5

    # Portal logins for both students
    p1 = {"Authorization": f"Bearer {client.post('/api/student/portal-login', json={'identifier': roll1, 'password': 'stu-pw'}, headers={'User-Agent': EXAMPROCTOR_UA}).json()['token']}", "User-Agent": EXAMPROCTOR_UA}
    p2 = {"Authorization": f"Bearer {client.post('/api/student/portal-login', json={'identifier': roll2, 'password': 'stu-pw'}, headers={'User-Agent': EXAMPROCTOR_UA}).json()['token']}", "User-Agent": EXAMPROCTOR_UA}

    # Faculty WITHOUT can_publish_transcripts cannot publish full transcripts (403), ONLY Marks Only (200)
    assert client.post(f"/api/faculty/slots/{sid}/publish-results", headers=h_fac1, json={"mode": "MARKS_AND_TRANSCRIPTS"}).status_code == 403
    assert client.post(f"/api/faculty/slots/{sid}/candidates/{roll1}/publish-transcript", headers=h_fac1, json={"published": True}).status_code == 403
    pub_marks = client.post(f"/api/faculty/slots/{sid}/publish-results", headers=h_fac1, json={"mode": "MARKS_ONLY"})
    assert pub_marks.status_code == 200, pub_marks.text
    assert pub_marks.json()["marks_published"] is True
    assert pub_marks.json()["results_published"] is False

    # Student 2 sees marks in portal summary, but transcript endpoint is 403 (Marks Only)
    p2_list = client.get("/api/student/portal/exams", headers=p2).json()["completed"]
    p2_slot = next(x for x in p2_list if x["slot_id"] == sid)
    assert p2_slot["marks_published"] is True
    assert p2_slot["submission"]["faculty_marks"] == 4.5
    assert p2_slot["transcript_published"] is False
    assert client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p2).status_code == 403

    # DEAN publishes individual student transcript ONLY for roll1 -> faculty cannot unpublish transcripts
    assert client.post(f"/api/faculty/slots/{sid}/candidates/{roll1}/publish-transcript", headers=h_dean, json={"published": True}).status_code == 200
    tr_r1 = client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p1)
    assert tr_r1.status_code == 200
    assert tr_r1.json()["examination"].get("results_published_at")
    assert client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p2).status_code == 403
    assert client.post(f"/api/faculty/slots/{sid}/publish-results", headers=h_fac1, json={"mode": "NONE"}).status_code == 403

    # Absent/manual-only MCQ candidate keeps manual marks cleanly
    p2_check = client.get("/api/student/portal/exams", headers=p2).json()["completed"]
    p2_sub = next(x for x in p2_check if x["slot_id"] == sid)["submission"]
    assert p2_sub["faculty_marks"] == 4.5 and p2_sub["max_score"] == 10.0

    # EXAM_DEPT publishes slot-wide Marks & Transcripts, then revokes roll2 only
    assert client.post(f"/api/faculty/slots/{sid}/publish-results", headers=h_exam, json={"mode": "MARKS_AND_TRANSCRIPTS"}).status_code == 200
    assert client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p2).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/candidates/{roll2}/publish-transcript", headers=h_dean, json={"published": False}).status_code == 200
    assert client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p1).status_code == 200
    assert client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p2).status_code == 403

    # Super Admin grants fac1 can_publish_transcripts -> now fac1 CAN publish transcripts
    assert client.put(f"/api/faculty/users/{fac1_email}", headers=fac, json={"can_publish_transcripts": True}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/publish-results", headers=h_fac1, json={"mode": "MARKS_AND_TRANSCRIPTS"}).status_code == 200
    assert client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p2).status_code == 200

    # Cleanup test users
    for em in (fac1_email, fac2_email, dean_email, exam_email):
        client.delete(f"/api/faculty/users/{em}", headers=fac)


def test_bluetooth_and_ui_structural_wiring():
    """Verify Bluetooth TCC/WinRT hooks and non-tabular student clickable anomaly UI."""
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    pa_src = (ROOT / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    px_src = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    assert '"bluetooth"' in ws_src and "Privacy_Bluetooth" in ws_src and "bluetooth_authorization_status" in ws_src
    assert "get_windows_bluetooth_status" in ws_src and "request_windows_bluetooth_consent" in ws_src
    assert "ms-settings:privacy-radios" in pa_src and "Radio" in pa_src
    assert "_win_no_window_kwargs" not in pa_src and "_hidden_spawn_kwargs" in pa_src
    assert "user32.GetWindowLongW(hwnd" not in pa_src
    assert "CBManager" in px_src and "CBCentralManager" in px_src and "_mac_frontmost_app_details" in px_src

    api_src = (ROOT / "frontend" / "src" / "services" / "api.js").read_text(encoding="utf-8")
    assert "X-Snapshot-Placeholder" in api_src
    side_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "Sidebar.jsx").read_text(encoding="utf-8")
    assert "k !== 'audit'" in side_src

    anom_modal = (ROOT / "frontend" / "src" / "components" / "Student" / "AnomalyListModal.jsx").read_text(encoding="utf-8")
    assert "<table" not in anom_modal.lower() and "Foreground App:" in anom_modal
    sv_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    mcq_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentMCQView.jsx").read_text(encoding="utf-8")
    assert "AnomalyListModal" in sv_src and "AnomalyListModal" in mcq_src

    rt_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "ResultsTab.jsx").read_text(encoding="utf-8")
    assert "Publish Marks Only" in rt_src and "Publish Marks & Transcripts" in rt_src
    assert "publishCandidateTranscript" in rt_src


def test_sqlite_legacy_faculty_role_check_migration():
    """Verify legacy 3-role SQLite faculty_users tables migrate cleanly to accept DEAN and EXAM_DEPT."""
    from database import SQLiteBackend

    with tempfile.TemporaryDirectory() as td:
        db_file = Path(td) / "legacy.sqlite"
        conn = sqlite3.connect(db_file)
        conn.execute(
            """
            CREATE TABLE faculty_users (
                email TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                designation TEXT NOT NULL DEFAULT 'Assistant Professor',
                department TEXT NOT NULL DEFAULT 'CS',
                role TEXT NOT NULL DEFAULT 'FACULTY' CHECK (role IN ('SUPER_ADMIN', 'FACULTY', 'INVIGILATOR')),
                is_active INTEGER NOT NULL DEFAULT 1,
                token_version INTEGER NOT NULL DEFAULT 1,
                created_by TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                last_login_at TEXT,
                password_changed_at TEXT,
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.execute(
            "INSERT INTO faculty_users (email, password_hash, full_name, role) VALUES ('old@test.edu', 'h', 'Old Fac', 'FACULTY')"
        )
        conn.commit()
        conn.close()

        sb = SQLiteBackend(str(db_file))
        try:
            sb.insert(
                "faculty_users",
                {
                    "email": "dean@test.edu",
                    "password_hash": "h2",
                    "full_name": "Dean",
                    "role": "DEAN",
                    "can_publish_transcripts": True,
                },
            )
            rows = sb.select("faculty_users", {"email": "dean@test.edu"})
            assert rows and rows[0]["role"] == "DEAN" and rows[0]["can_publish_transcripts"] is True
        finally:
            sb.close()


def test_supabase_fallback_prunes_synced_columns_on_write():
    """Successful PostgREST writes must prune synced columns from _fallback_cache while keeping unmigrated fields."""
    from database import SupabaseBackend

    class _FakeResp:
        def __init__(self, payload):
            self.status_code = 200
            self.text = ""
            self._payload = payload

        def json(self):
            return self._payload

    sb = object.__new__(SupabaseBackend)
    sb._lock = __import__("threading").RLock()
    sb._missing_columns = {}
    sb._missing_tables = set()
    sb._fallback_path = None
    sb._fallback_dirty = False
    sb._fallback_last_save = 0.0
    sb._fallback_cache = {
        "exam_slots": {
            "slot-1": {
                "marks_published": False,
                "results_publish_mode": "NONE",
                "custom_unmigrated": "cached_val",
            }
        }
    }
    sb._request = lambda method, table, json=None, params=None, headers=None: _FakeResp(
        [{"id": "slot-1", "marks_published": True, "results_publish_mode": "MARKS_ONLY"}]
    )

    updated = sb.update(
        "exam_slots",
        {"marks_published": True, "results_publish_mode": "MARKS_ONLY"},
        {"id": "slot-1"},
    )
    assert len(updated) == 1
    assert updated[0]["marks_published"] is True
    assert updated[0]["results_publish_mode"] == "MARKS_ONLY"
    assert updated[0]["custom_unmigrated"] == "cached_val"
    assert "marks_published" not in sb._fallback_cache["exam_slots"]["slot-1"]
    assert "results_publish_mode" not in sb._fallback_cache["exam_slots"]["slot-1"]
    assert sb._fallback_cache["exam_slots"]["slot-1"]["custom_unmigrated"] == "cached_val"

    # Also verify upsert/insert prune synced columns from _fallback_cache
    sb._fallback_cache["exam_slots"]["slot-2"] = {"marks_published": False, "custom_unmigrated": "u2"}
    sb._request = lambda method, table, json=None, params=None, headers=None: _FakeResp(
        [{"id": "slot-2", "marks_published": True}]
    )
    up_rows = sb.upsert(
        "exam_slots",
        {"id": "slot-2", "marks_published": True},
        on_conflict="id",
    )
    assert up_rows[0]["marks_published"] is True
    assert up_rows[0]["custom_unmigrated"] == "u2"
    assert "marks_published" not in sb._fallback_cache["exam_slots"]["slot-2"]

    rows = sb._enrich_rows(
        "exam_slots",
        [{"id": "slot-1", "marks_published": True, "results_publish_mode": "MARKS_ONLY"}],
    )
    assert rows[0]["marks_published"] is True
    assert rows[0]["results_publish_mode"] == "MARKS_ONLY"
    assert rows[0]["custom_unmigrated"] == "cached_val"


def test_mac_address_tracking_reconnect_zero_penalty_and_ui_upgrades(client, fac):
    """Verify MAC capture across faculty/student/reconnect, 5-min timeout, Audit eye modal, disabled lock, and slot form."""
    import sys as _sys
    if str(ROOT / "client_agent") not in _sys.path:
        _sys.path.insert(0, str(ROOT / "client_agent"))
    import proctor_agent as pa
    import main as backend_main
    from main import presence, service, repo

    # 1. Agent 5-minute offline reconnect timeout & helper MAC format
    assert pa.Watchdog._get_offline_restore_timeout_sec() == 300.0
    mac_local = pa.get_primary_mac_address()
    assert mac_local == "" or len(mac_local) == 17

    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert "X-Device-MAC" in ws_src
    assert "&gt; 5 Minutes" in ws_src

    # 2. Create slot, enroll candidate, launch slot, login with X-Device-MAC, agent reconnect with MAC
    fac_mac = "AA:BB:CC:DD:EE:01"
    stu_mac = "11:22:33:44:55:66"
    assert client.post("/api/faculty/students", headers=fac, json={"roll_number": "MACSTU01", "full_name": "Mac Tester", "year": "1st Year", "password": "pw"}).status_code == 200
    cr = client.post(
        "/api/faculty/slots",
        headers={**fac, "X-Device-MAC": fac_mac},
        json={
            "exam_lab_id": "MAC-TEST-01",
            "exam_title": "MAC Tracking Verification",
            "faculty_in_charge": "Prof. Mac",
            "target_year": "1st Year",
            "duration_mins": 60,
            "num_sets": 1,
            "late_entry_mins": 30,
            "entry_password": "entry-mac-1",
            "viva_password": "viva-mac-1",
            "finish_password": "finish-mac-1",
        },
    )
    assert cr.status_code == 200, cr.text
    sid = cr.json()["slot"]["id"]
    assert cr.json()["slot"]["late_entry_mins"] == 30
    assert client.post(f"/api/faculty/slots/{sid}/candidates", headers=fac, json={"roll_number": "MACSTU01", "full_name": "Mac Tester", "password": "pw"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200

    # Audit log recorded faculty MAC address from X-Device-MAC
    aud = client.get("/api/faculty/audit?limit=50", headers=fac).json()["audit"]
    assert any(a.get("action") == "SLOT_CREATED" and a.get("target") == "MAC-TEST-01" and a.get("mac_address") == fac_mac for a in aud), aud[:5]

    # Student logs in with X-Device-MAC, registers agent, and starts exam
    s_login = client.post(
        "/api/student/login",
        headers={"User-Agent": EXAMPROCTOR_UA, "X-Device-MAC": stu_mac},
        json={"exam_lab_id": "MAC-TEST-01", "entry_password": "entry-mac-1", "roll_number": "MACSTU01", "password": "pw"},
    )
    assert s_login.status_code == 200, s_login.text
    s_tok = s_login.json()["token"]
    agent_reg = client.post(
        "/api/agent/register",
        headers={"X-Device-MAC": stu_mac},
        json={"exam_lab_id": "MAC-TEST-01", "entry_password": "entry-mac-1", "roll_number": "MACSTU01"},
    )
    assert agent_reg.status_code == 200, agent_reg.text
    agent_key = agent_reg.json()["agent_key"]
    assert client.post("/api/student/start", headers=_stu_headers(s_tok)).status_code == 200

    # Simulate agent disconnect/reconnect -> reconnect sends same MAC -> zero anomaly points added, MAC stored
    presence.clear_candidate(sid, "MACSTU01")
    hb1 = client.post(
        "/api/agent/heartbeat",
        headers={"X-Device-MAC": stu_mac},
        json={
            "slot_id": sid,
            "roll_number": "MACSTU01",
            "agent_key": agent_key,
            "info": {"hostname": "LAPTOP-MAC", "mac_address": stu_mac, "reconnected_after_failures": 5},
            "events": [],
        },
    )
    assert hb1.status_code == 200, hb1.text
    cand = service.get_candidate(sid, "MACSTU01", fresh=True)
    assert cand["mac_address"] == stu_mac
    assert cand["violation_points"] == 0  # Zero anomaly counted on reconnect!

    # Telemetry rows expose candidate_status and slot_status for frontend Lock disablement
    tel = client.get("/api/faculty/telemetry?limit=50", headers=fac).json()["telemetry"]
    mac_evt = [t for t in tel if t.get("slot_id") == sid and t.get("roll_number") == "MACSTU01"]
    assert mac_evt and mac_evt[0]["candidate_status"] == "ACTIVE" and mac_evt[0]["slot_status"] == "LAUNCHED"

    # Second laptop MAC during active exam logs DEVICE_MAC_CHANGED (+2 pts) and mac_history tracks both
    stu_mac2 = "11:22:33:44:55:99"
    hb2 = client.post(
        "/api/agent/heartbeat",
        headers={"X-Device-MAC": stu_mac2},
        json={
            "slot_id": sid,
            "roll_number": "MACSTU01",
            "agent_key": agent_key,
            "info": {"hostname": "LAPTOP-OTHER", "mac_address": stu_mac2},
            "events": [],
        },
    )
    assert hb2.status_code == 200
    cand2 = service.get_candidate(sid, "MACSTU01", fresh=True)
    assert len(cand2.get("agent_info", {}).get("mac_history", [])) == 2
    assert any(t["event_type"] == "DEVICE_MAC_CHANGED" for t in repo.select("security_telemetry", {"slot_id": sid, "roll_number": "MACSTU01"}))

    # 3. Verify frontend UI structural requirements
    audit_jsx = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "AuditPage.jsx").read_text(encoding="utf-8")
    assert "MAC Address" in audit_jsx and "IP Address" in audit_jsx
    assert "View activity details" in audit_jsx and "selectedAudit" in audit_jsx
    assert '<td className="f-detail mono">' not in audit_jsx

    anom_jsx = (ROOT / "frontend" / "src" / "components" / "Faculty" / "AnomalyTable.jsx").read_text(encoding="utf-8")
    assert "disabled={lockDisabled}" in anom_jsx

    slot_modal = (ROOT / "frontend" / "src" / "components" / "Faculty" / "SlotFormModal.jsx").read_text(encoding="utf-8")
    assert "late_entry_mins: slot ? (slot.late_entry_mins ?? 0) : 30" in slot_modal
    assert "whiteSpace: 'nowrap'" in slot_modal and "Late entry window (min)" in slot_modal

    sec_yml_p = ROOT / ".github" / "workflows" / "security-scan.yml"
    if sec_yml_p.is_file():
        assert "pattern: '*report*'" in sec_yml_p.read_text(encoding="utf-8")
