"""
Verification tests for:
- Foreground application & window title capture in anomaly logs
- macOS & Windows Bluetooth permission preflight & TCC wiring
- Student clickable non-tabular anomaly summary endpoint & UI wiring
- Role-based 2-option publishing (Marks Only vs Marks & Transcripts),
  4 Roles (SUPER_ADMIN / EXAM_DEPT / FACULTY / INVIGILATOR), Admin transcript grant, per-student transcript publish,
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


def test_role_based_publish_exam_dept_and_co_invigilator_hardening(client, fac):
    """Verify strictly 4 roles, 2-option publishing, EXAM_DEPT access, admin grant, per-student transcript, absent grading & co-invig RBAC."""
    fac1_email = "prof.owner@example.test"
    fac2_email = "prof.coinvig@example.test"
    exam_email = "controller.exams@example.test"
    pw = "SecurePass#2026"

    for em in (fac1_email, fac2_email, exam_email):
        client.delete(f"/api/faculty/users/{em}", headers=fac)

    # DEAN role must be rejected (strictly 4 roles: SUPER_ADMIN, EXAM_DEPT, FACULTY, INVIGILATOR)
    assert client.post("/api/faculty/users", headers=fac, json={"email": "legacy.dean@example.test", "password": pw, "full_name": "Legacy Dean", "role": "DEAN"}).status_code == 400

    assert client.post("/api/faculty/users", headers=fac, json={"email": fac1_email, "password": pw, "full_name": "Prof. Owner", "role": "FACULTY"}).status_code == 200
    assert client.post("/api/faculty/users", headers=fac, json={"email": fac2_email, "password": pw, "full_name": "Prof. CoInvig", "role": "FACULTY"}).status_code == 200
    assert client.post("/api/faculty/users", headers=fac, json={"email": exam_email, "password": pw, "full_name": "Exam Controller", "role": "EXAM_DEPT"}).status_code == 200

    h_fac1 = _mk_headers(client.post("/api/faculty/login", json={"email": fac1_email, "password": pw}).json()["token"])
    h_fac2 = _mk_headers(client.post("/api/faculty/login", json={"email": fac2_email, "password": pw}).json()["token"])
    h_exam = _mk_headers(client.post("/api/faculty/login", json={"email": exam_email, "password": pw}).json()["token"])

    # Owner creates an MCQ slot with co-invigilator fac2
    cr = client.post(
        "/api/faculty/slots",
        headers=h_fac1,
        json={
            "exam_lab_id": "PUB-ROLE-01",
            "exam_title": "Two-Option Publish & Exam Dept",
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
    # EXAM_DEPT can read papers on non-owned slots, but cannot mutate papers
    assert client.get(f"/api/faculty/slots/{sid}/papers", headers=h_exam).status_code == 200
    assert client.put(f"/api/faculty/slots/{sid}/papers/SET_A", headers=h_exam, json={"title": "Blocked"}).status_code == 403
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

    # EXAM_DEPT publishes individual student transcript ONLY for roll1 -> faculty cannot unpublish transcripts
    assert client.post(f"/api/faculty/slots/{sid}/candidates/{roll1}/publish-transcript", headers=h_exam, json={"published": True}).status_code == 200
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
    assert client.post(f"/api/faculty/slots/{sid}/candidates/{roll2}/publish-transcript", headers=h_exam, json={"published": False}).status_code == 200
    assert client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p1).status_code == 200
    assert client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p2).status_code == 403

    # Super Admin grants fac1 can_publish_transcripts -> now fac1 CAN publish transcripts
    assert client.put(f"/api/faculty/users/{fac1_email}", headers=fac, json={"can_publish_transcripts": True}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/publish-results", headers=h_fac1, json={"mode": "MARKS_AND_TRANSCRIPTS"}).status_code == 200
    assert client.get(f"/api/student/portal/exams/{sid}/transcript", headers=p2).status_code == 200

    # Cleanup test users
    for em in (fac1_email, fac2_email, exam_email):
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
    """Verify legacy SQLite faculty_users tables migrate cleanly to 4 roles (DEAN -> EXAM_DEPT)."""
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
                role TEXT NOT NULL DEFAULT 'FACULTY' CHECK (role IN ('SUPER_ADMIN', 'DEAN', 'FACULTY', 'INVIGILATOR')),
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
        conn.execute(
            "INSERT INTO faculty_users (email, password_hash, full_name, role) VALUES ('legacydean@test.edu', 'h2', 'Legacy Dean', 'DEAN')"
        )
        conn.commit()
        conn.close()

        sb = SQLiteBackend(str(db_file))
        try:
            migrated = sb.select("faculty_users", {"email": "legacydean@test.edu"})
            assert migrated and migrated[0]["role"] == "EXAM_DEPT" and migrated[0]["can_publish_transcripts"] is True
            sb.insert(
                "faculty_users",
                {
                    "email": "controller@test.edu",
                    "password_hash": "h3",
                    "full_name": "Exam Controller",
                    "role": "EXAM_DEPT",
                    "can_publish_transcripts": True,
                },
            )
            rows = sb.select("faculty_users", {"email": "controller@test.edu"})
            assert rows and rows[0]["role"] == "EXAM_DEPT" and rows[0]["can_publish_transcripts"] is True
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


def test_question_paper_pdf_mode_and_read_only_workspace(client, fac):
    """Faculty can upload PDF or type manual paper; students view PDF/manual paper read-only and cannot delete it."""
    import base64

    sl = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "PDF-PAPER-01",
            "exam_title": "PDF Question Paper Lab",
            "subject_name": "Computer Science",
            "faculty_in_charge": "Prof. Test",
            "entry_password": "entry-pdf1",
            "viva_password": "viva-pdf1",
            "finish_password": "fin-pdf1",
            "num_sets": 2,
            "allowed_languages": ["python"],
        },
    )
    assert sl.status_code == 200, sl.text
    sid = sl.json()["slot"]["id"]

    # Invalid non-PDF rejected with 400
    bad_b64 = base64.b64encode(b"not a real pdf").decode("ascii")
    r_bad = client.put(
        f"/api/faculty/slots/{sid}/papers/SET_A",
        headers=fac,
        json={"paper_mode": "pdf", "question_paper_pdf_b64": f"data:application/pdf;base64,{bad_b64}", "question_paper_pdf_name": "bad.pdf"},
    )
    assert r_bad.status_code == 400

    # Valid minimal PDF accepted & hydrated cleanly without leaking sentinel into starter files
    minimal_pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    pdf_b64 = base64.b64encode(minimal_pdf).decode("ascii")
    r_ok = client.put(
        f"/api/faculty/slots/{sid}/papers/SET_A",
        headers=fac,
        json={
            "title": "Ignored Custom Header",
            "description": "Read carefully before coding.",
            "paper_mode": "pdf",
            "question_paper_pdf_b64": f"data:application/pdf;base64,{pdf_b64}",
            "question_paper_pdf_name": "Lab_Midterm_Set_A.pdf",
            "files": [{"file_path": "solution.py", "file_content": "print(1)\n", "read_only": False}],
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    qs = r_ok.json()["question_set"]
    assert qs["paper_mode"] == "pdf" and qs["has_pdf"] is True
    assert [f["file_path"] for f in qs["files"]] == ["solution.py"]

    assert client.put(f"/api/faculty/slots/{sid}/papers/SET_B", headers=fac, json={"paper_mode": "pdf", "question_paper_pdf_b64": f"data:application/pdf;base64,{pdf_b64}"}).status_code == 200
    r_man_pre = client.put(
        f"/api/faculty/slots/{sid}/papers/SET_B",
        headers=fac,
        json={"description": "Manual prompt", "paper_mode": "manual", "files": [{"file_path": "main.py", "file_content": "", "read_only": False}]},
    )
    assert r_man_pre.status_code == 200 and r_man_pre.json()["question_set"]["paper_mode"] == "manual" and r_man_pre.json()["question_set"]["has_pdf"] is False

    assert client.post("/api/faculty/students", headers=fac, json={"roll_number": "PDFSTU01", "full_name": "PDF Student", "year": "3rd Year", "password": "pw"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/candidates", headers=fac, json={"roll_number": "PDFSTU01", "full_name": "PDF Student", "password": "pw", "assigned_set": "SET_A"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200
    pws = client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=fac).json()

    stu_tok = client.post(
        "/api/student/login",
        headers={"User-Agent": EXAMPROCTOR_UA},
        json={"exam_lab_id": "PDF-PAPER-01", "entry_password": pws["entry_password"], "roll_number": "PDFSTU01", "password": "pw"},
    ).json()["token"]
    assert client.post("/api/student/start", headers=_stu_headers(stu_tok)).status_code == 200

    p = client.get("/api/student/paper", headers=_stu_headers(stu_tok)).json()
    assert p["paper_mode"] == "pdf" and p["has_pdf"] is True
    assert p["workspace_paper_file"] == "Question_Paper_Set_A.pdf"
    assert [f["file_path"] for f in p["files"]] == ["solution.py"]

    pdf_resp = client.get("/api/student/paper/pdf", headers=_stu_headers(stu_tok))
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"].startswith("application/pdf")
    assert pdf_resp.content.startswith(b"%PDF-")

    files_resp = client.get("/api/student/files", headers=_stu_headers(stu_tok)).json()
    assert [f["file_path"] for f in files_resp["files"]] == ["solution.py"]
    assert "Question_Paper_Set_A.pdf" in files_resp["read_only"]
    assert client.post("/api/student/files/delete", headers=_stu_headers(stu_tok), json={"file_path": "Question_Paper_Set_A.pdf"}).status_code == 403

    r_man = client.put(
        f"/api/faculty/slots/{sid}/papers/SET_B",
        headers=fac,
        json={"description": "Manual prompt", "paper_mode": "manual", "files": [{"file_path": "main.py", "file_content": "", "read_only": False}]},
    )
    # Launched slots freeze paper edits (409)
    assert r_man.status_code == 409


def test_final_ui_zoom_sound_hover_and_alignment_contracts():
    """Verify source-level contracts for question naming, zoom, hover overlay, alignment, chime, and lag fixes."""
    sv_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    assert "Question Paper Set ${paperSetLetter}" in sv_src
    assert "question-marks-badge" not in sv_src
    assert "stu-paper-expand-win" in sv_src and "stu-paper-resize-handle" in sv_src
    # Opened read-only question paper file sheet must NOT show a duplicate Expand button
    readonly_sheet_block = sv_src.split("stu-paper-readonly-sheet")[1].split("{paper?.has_pdf")[0]
    assert "Expand" not in readonly_sheet_block
    assert "variant=\"hover-overlay\"" in sv_src

    anom_src = (ROOT / "frontend" / "src" / "components" / "Student" / "AnomalyListModal.jsx").read_text(encoding="utf-8")
    stu_css = (ROOT / "frontend" / "src" / "styles" / "student.css").read_text(encoding="utf-8")
    fac_css = (ROOT / "frontend" / "src" / "styles" / "faculty.css").read_text(encoding="utf-8")
    assert ".ide-center { flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; }" in stu_css
    assert ".ide-status { height: 32px; flex-shrink: 0;" in stu_css
    assert ".f-stats.compact { grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); }" in fac_css
    assert ".f-stat > div:not(.f-stat-icon) { min-width: 0; flex: 1; overflow-wrap: anywhere; word-break: break-word; }" in fac_css
    assert "stu-anomaly-blur-overlay" in anom_src and "backdrop-filter: blur(" in stu_css
    assert "color: #000000" in stu_css and "color: #ffffff" in stu_css

    zoom_src = (ROOT / "frontend" / "src" / "utils" / "appZoom.js").read_text(encoding="utf-8")
    proctor_js = (ROOT / "frontend" / "src" / "hooks" / "useProctoring.js").read_text(encoding="utf-8")
    posix_src = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    shell_py = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    sc_src = (ROOT / "frontend" / "src" / "components" / "Student" / "ShortcutsModal.jsx").read_text(encoding="utf-8")
    assert "setZoomFactor" in zoom_src and "setZoomFactor" in shell_py
    assert "PlaybackRequiresUserGesture" in shell_py
    assert "Full-app zoom shortcuts" in proctor_js and "Digit0" in proctor_js
    assert 'code == K["0"]' in posix_src
    assert "Display & Screen Zoom" in sc_src and "macLiteral" in sc_src

    mcq_rev_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "CandidateMCQReview.jsx").read_text(encoding="utf-8")
    mcq_tab_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "PapersTab.jsx").read_text(encoding="utf-8")
    mcq_stu_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentMCQView.jsx").read_text(encoding="utf-8")
    assert "Upload Diagram Image" in mcq_tab_src and "image_b64" in mcq_tab_src
    assert "currentQ.image_b64" in mcq_stu_src and "enlargedDiagram" in mcq_stu_src
    assert "q.image_b64" in mcq_rev_src


def test_mcq_diagram_image_upload_propagation_and_student_delivery(client, fac):
    """Faculty can attach diagram images to MCQ questions, reject invalid types, propagate sets, and serve students."""
    png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    img_uri = f"data:image/png;base64,{png_b64}"

    sl = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "MCQ-IMG-01",
            "exam_title": "Diagram MCQ Exam",
            "subject_name": "Digital Logic",
            "faculty_in_charge": "Prof. Diagram",
            "exam_type": "MCQ",
            "entry_password": "entry-img1",
            "viva_password": "viva-img1",
            "finish_password": "fin-img1",
            "num_sets": 2,
        },
    )
    assert sl.status_code == 200, sl.text
    sid = sl.json()["slot"]["id"]

    # Non-raster / SVG rejected
    r_bad = client.put(
        f"/api/faculty/slots/{sid}/papers/SET_A",
        headers=fac,
        json={
            "title": "MCQ Diag",
            "questions": [
                {
                    "id": "q1",
                    "question": "Identify gate",
                    "image_b64": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
                    "options": ["AND", "OR", "XOR", "NAND"],
                    "correct_option": "A",
                    "points": 2,
                }
            ],
        },
    )
    assert r_bad.status_code == 400

    # Valid PNG diagram uploaded & auto-propagated to SET_B
    r_ok = client.put(
        f"/api/faculty/slots/{sid}/papers/SET_A",
        headers=fac,
        json={
            "title": "MCQ Diag",
            "sync_all_sets": True,
            "questions": [
                {
                    "id": "q1",
                    "question": "Identify the logic gate in the diagram.",
                    "image_b64": img_uri,
                    "options": ["AND", "OR", "XOR", "NAND"],
                    "correct_option": "A",
                    "points": 2,
                }
            ],
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    all_sets = client.get(f"/api/faculty/slots/{sid}/papers", headers=fac).json()["question_sets"]
    set_b = next(s for s in all_sets if s["set_code"] == "SET_B")
    assert set_b["questions"][0]["image_b64"] == img_uri

    assert client.post("/api/faculty/students", headers=fac, json={"roll_number": "IMGSTU01", "full_name": "Img Student", "year": "4th Year", "password": "pw"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/candidates", headers=fac, json={"roll_number": "IMGSTU01", "full_name": "Img Student", "password": "pw", "assigned_set": "SET_B"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200
    pws = client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=fac).json()

    stu_tok = client.post(
        "/api/student/login",
        headers={"User-Agent": EXAMPROCTOR_UA},
        json={"exam_lab_id": "MCQ-IMG-01", "entry_password": pws["entry_password"], "roll_number": "IMGSTU01", "password": "pw"},
    ).json()["token"]
    assert client.post("/api/student/start", headers=_stu_headers(stu_tok)).status_code == 200
    q_res = client.get("/api/student/mcq/questions", headers=_stu_headers(stu_tok)).json()
    assert q_res["questions"][0]["image_b64"] == img_uri
    assert "correct_option" not in q_res["questions"][0]

    set_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "SettingsPage.jsx").read_text(encoding="utf-8")
    fac_css = (ROOT / "frontend" / "src" / "styles" / "faculty.css").read_text(encoding="utf-8")
    audio_src = (ROOT / "frontend" / "src" / "utils" / "facultyAudio.js").read_text(encoding="utf-8")
    assert 'input[type="checkbox"]' in fac_css and "width: auto !important" in fac_css
    assert "justifyContent: 'flex-start'" in set_src and "Test Alert Chime" in set_src
    assert "playFacultyAnomalyBeep" in audio_src and "_buildGentleChimeWavDataUri" in audio_src

    mon_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "MonitorTab.jsx").read_text(encoding="utf-8")
    assert "SharedMonitorClockContext" in mon_src and "interval: 45000" in mon_src


def test_exam_start_anomaly_grace_window_pauses_score_but_preserves_blacklist(client, fac, monkeypatch):
    """First 4 min after exam start pause anomaly point counting & auto-lock while blacklisted process killing & logging stay active."""
    import sys
    from datetime import datetime, timedelta, timezone
    from database import repo

    if str(ROOT / "client_agent") not in sys.path:
        sys.path.insert(0, str(ROOT / "client_agent"))
    import proctor_agent as pa

    assert pa.is_blacklisted_process("discord.exe")

    slot_res = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "GRACE-240-01",
            "subject_code": "CS240",
            "exam_title": "Warmup Grace Exam",
            "faculty_in_charge": "Dr. Grace",
            "duration_mins": 60,
            "question_sets_count": 1,
            "entry_password": "enter-240",
            "viva_password": "viva-240",
            "finish_password": "finish-240",
            "auto_lock": True,
            "max_violations": 5,
            "enable_camera_proctoring": False,
        },
    )
    assert slot_res.status_code == 200, slot_res.text
    sid = slot_res.json()["slot"]["id"]

    assert client.post("/api/faculty/students", headers=fac, json={"roll_number": "GRACE01", "full_name": "Grace Student", "year": "4th Year", "password": "pw"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/candidates", headers=fac, json={"roll_number": "GRACE01", "full_name": "Grace Student", "password": "pw"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200
    pws = client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=fac).json()

    stu_tok = client.post(
        "/api/student/login",
        headers={"User-Agent": EXAMPROCTOR_UA},
        json={"exam_lab_id": "GRACE-240-01", "entry_password": pws["entry_password"], "roll_number": "GRACE01", "password": "pw"},
    ).json()["token"]
    assert client.post("/api/student/start", headers=_stu_headers(stu_tok)).status_code == 200

    monkeypatch.setenv("EXAM_START_ANOMALY_GRACE_SECONDS", "240")

    # Within first 4 minutes: foreground app popup + focus blur + threshold lock request do not add points or lock
    r1 = client.post(
        "/api/student/telemetry",
        headers=_stu_headers(stu_tok),
        json={"event_type": "FOREGROUND_APP_CHANGED", "details": {"process": "updater.exe", "window_title": "Updater"}},
    )
    assert r1.status_code == 200
    j1 = r1.json()
    assert j1["warmup_grace"] is True
    assert j1["points_added"] == 0
    assert j1["violation_points"] == 0
    assert j1["is_locked"] is False

    r_lock = client.post(
        "/api/student/telemetry",
        headers=_stu_headers(stu_tok),
        json={"event_type": "LOCKDOWN_THRESHOLD_EXCEEDED", "details": {"force_lock": True, "strikes": 5}},
    )
    assert r_lock.status_code == 200
    jl = r_lock.json()
    assert jl["warmup_grace"] is True
    assert jl["points_added"] == 0
    assert jl["violation_points"] == 0
    assert jl["is_locked"] is False

    # Blacklisted app detection still logs at HIGH/CRITICAL while keeping score paused during warmup
    r_bl = client.post(
        "/api/student/telemetry",
        headers=_stu_headers(stu_tok),
        json={"event_type": "BLACKLISTED_PROCESS_DETECTED", "details": {"process": "discord.exe", "detail": "Terminated blacklisted app discord.exe"}},
    )
    assert r_bl.status_code == 200
    jbl = r_bl.json()
    assert jbl["warmup_grace"] is True
    assert jbl["points_added"] == 0
    assert jbl["severity"] in ("HIGH", "CRITICAL")

    # After 4 minutes (>240s elapsed): anomalies count normally
    past_start = (datetime.now(timezone.utc) - timedelta(seconds=300)).isoformat()
    repo.update("candidates", {"start_time": past_start}, {"slot_id": sid, "roll_number": "GRACE01"})
    r_after = client.post(
        "/api/student/telemetry",
        headers=_stu_headers(stu_tok),
        json={"event_type": "FOREGROUND_APP_CHANGED", "details": {"process": "chrome.exe", "window_title": "Search"}},
    )
    assert r_after.status_code == 200
    ja = r_after.json()
    assert ja["warmup_grace"] is False
    assert ja["points_added"] > 0
    assert ja["violation_points"] > 0


def test_os_notification_and_foreground_lock_suppression_restore(tmp_path, monkeypatch):
    """Verify Windows notification/ForegroundLockTimeout & POSIX NotificationCenter/Handoff/GNOME restore logic."""
    import sys

    if str(ROOT / "client_agent") not in sys.path:
        sys.path.insert(0, str(ROOT / "client_agent"))
    import proctor_agent as pa
    import proctor_agent_posix as pap

    assert any(k[1] == "ToastEnabled" for k in pa._WIN_NOTIF_FOCUS_KEYS)
    assert any(k[1] == "ForegroundLockTimeout" and k[2] == 200000 for k in pa._WIN_NOTIF_FOCUS_KEYS)

    # Verify Windows backup/restore state machine with an in-memory winreg double (never mutating host registry)
    fake_reg: dict[tuple[str, str], tuple[object, int]] = {
        (r"Software\Microsoft\Windows\CurrentVersion\PushNotifications", "ToastEnabled"): (1, 4),
        (r"Control Panel\Desktop", "ForegroundLockTimeout"): (0, 4),
    }

    class _FakeKey:
        def __init__(self, subkey: str):
            self.subkey = subkey

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeWinReg:
        HKEY_CURRENT_USER = "HKCU"
        KEY_READ = 1
        KEY_SET_VALUE = 2
        REG_DWORD = 4

        @staticmethod
        def OpenKey(root, subkey, reserved=0, access=0):
            return _FakeKey(subkey)

        @staticmethod
        def CreateKeyEx(root, subkey, reserved=0, access=0):
            return _FakeKey(subkey)

        @staticmethod
        def QueryValueEx(key, name):
            if (key.subkey, name) not in fake_reg:
                raise FileNotFoundError(name)
            return fake_reg[(key.subkey, name)]

        @staticmethod
        def SetValueEx(key, name, reserved, typ, val):
            fake_reg[(key.subkey, name)] = (val, typ)

        @staticmethod
        def DeleteValue(key, name):
            if (key.subkey, name) not in fake_reg:
                raise FileNotFoundError(name)
            fake_reg.pop((key.subkey, name))

    monkeypatch.setattr(pa, "IS_WINDOWS", True)
    monkeypatch.setattr(pa, "winreg", _FakeWinReg(), raising=False)
    sdir = tmp_path / "win_state"
    pa._suppress_windows_notifications_and_focus(str(sdir))
    assert (sdir / "notification_state.json").is_file()
    assert fake_reg[(r"Software\Microsoft\Windows\CurrentVersion\PushNotifications", "ToastEnabled")][0] == 0
    assert fake_reg[(r"Control Panel\Desktop", "ForegroundLockTimeout")][0] == 200000
    assert fake_reg[(r"Software\Policies\Microsoft\Windows\Explorer", "DisableNotificationCenter")][0] == 1

    pa._restore_windows_notifications_and_focus(str(sdir))
    assert not (sdir / "notification_state.json").exists()
    assert fake_reg[(r"Software\Microsoft\Windows\CurrentVersion\PushNotifications", "ToastEnabled")][0] == 1
    assert fake_reg[(r"Control Panel\Desktop", "ForegroundLockTimeout")][0] == 0
    assert (r"Software\Policies\Microsoft\Windows\Explorer", "DisableNotificationCenter") not in fake_reg

    # Verify macOS Notification Center / Handoff / NSAppSleepDisabled restore commands
    cmds = []
    monkeypatch.setattr(pap, "IS_MAC", True)
    monkeypatch.setattr(pap, "IS_LINUX", False)
    monkeypatch.setattr(pap, "_run", lambda cmd, **kw: (cmds.append(cmd), (0, ""))[1])
    ok = pap._apply_posix_dock_restore(
        {
            "nc:doNotDisturb": None,
            "handoff:ActivityAdvertisingAllowed": "1",
            "examproctor_sleep:NSAppSleepDisabled": None,
        }
    )
    assert ok is True
    assert ["defaults", "-currentHost", "delete", "com.apple.notificationcenterui", "doNotDisturb"] in cmds
    assert ["defaults", "write", "com.apple.coreservices.useractivityd", "ActivityAdvertisingAllowed", "-bool", "true"] in cmds
    assert ["defaults", "delete", "in.universalai.examproctor", "NSAppSleepDisabled"] in cmds


def test_clean_role_options_publish_options_default_zero_marks_and_macos_compat():
    """Verify clean role dropdowns, 2-option publish modal without descriptions, default 0 marks, and macOS 12+ M1-M4 compatibility."""
    set_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "SettingsPage.jsx").read_text(encoding="utf-8")
    assert "own exams & marks only" not in set_src
    assert "manage own exams, marks only by default" not in set_src
    assert "By default Faculty can only publish summary marks" not in set_src
    assert '<option value="FACULTY">Faculty</option>' in set_src
    assert '<option value="EXAM_DEPT">Exam Dept</option>' in set_src
    assert "Allow publishing student transcripts" in set_src

    rt_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "ResultsTab.jsx").read_text(encoding="utf-8")
    assert "Publish Marks Only" in rt_src and "Publish Marks & Transcripts" in rt_src
    assert "Releases scores, faculty marks, and grading remarks" not in rt_src
    assert "faculty_marks ?? 0" in rt_src

    cd_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "CandidateDrawer.jsx").read_text(encoding="utf-8")
    assert "setMarks('0')" in cd_src
    assert "info?.submission?.faculty_marks ?? 0" in cd_src

    spd_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
    assert "sub?.score != null ? sub.score : 0" in spd_src

    mac_build = (ROOT / "scripts" / "build_macos_installer.sh").read_text(encoding="utf-8")
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert 'MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-12.0}"' in mac_build
    assert '"LSMinimumSystemVersion" string "12.0"' in mac_build
    assert '"NSSupportsAutomaticGraphicsSwitching" bool "true"' in mac_build
    assert "--disable-features=CalculateNativeWinOcclusion" in ws_src


def test_scheduled_auto_launch_and_cross_admin_oversight_audit(client, fac):
    """Verify scheduled_start auto-launch, stop auto-launch, cross-admin read-only oversight, and full view/tamper slot audit."""
    from datetime import datetime, timedelta, timezone
    from main import service

    admin2_email = "second.admin@example.test"
    pw = "AdminSecond#2026"
    client.delete(f"/api/faculty/users/{admin2_email}", headers=fac)
    assert (
        client.post(
            "/api/faculty/users",
            headers=fac,
            json={"email": admin2_email, "password": pw, "full_name": "Second Admin", "role": "SUPER_ADMIN"},
        ).status_code
        == 200
    )
    h_admin2 = _mk_headers(client.post("/api/faculty/login", json={"email": admin2_email, "password": pw}).json()["token"])

    future_ts = (datetime.now(timezone.utc) + timedelta(minutes=25)).isoformat()
    past_ts = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()

    cr = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "AUTOL-RBAC-01",
            "exam_title": "Scheduled Auto Launch & Oversight Exam",
            "faculty_in_charge": "Admin Creator",
            "duration_mins": 60,
            "num_sets": 1,
            "scheduled_start": future_ts,
            "entry_password": "entry-al-1",
            "viva_password": "viva-al-1",
            "finish_password": "finish-al-1",
        },
    )
    assert cr.status_code == 200, cr.text
    sid = cr.json()["slot"]["id"]

    # Add paper & candidate
    assert client.put(f"/api/faculty/slots/{sid}/papers/SET_A", headers=fac, json={"title": "Set A", "description": "Solve", "files": [{"file_path": "main.py", "file_content": "print(1)\n"}]}).status_code == 200
    assert client.post("/api/faculty/students", headers=fac, json={"roll_number": "ALSTU01", "full_name": "Auto Student", "year": "1st Year", "password": "pw"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/candidates", headers=fac, json={"roll_number": "ALSTU01", "full_name": "Auto Student", "password": "pw"}).status_code == 200

    # Future schedule must not launch yet
    assert sid not in service.process_scheduled_auto_launches()
    assert service.require_slot(sid)["status"] == "DRAFT"

    # Second SUPER_ADMIN can view slot, papers, and candidates (logged!) but cannot modify (403 + SLOT_CHANGE_BLOCKED logged!)
    assert client.get(f"/api/faculty/slots/{sid}", headers=h_admin2).status_code == 200
    assert client.get(f"/api/faculty/slots/{sid}/papers", headers=h_admin2).status_code == 200
    assert client.get(f"/api/faculty/slots/{sid}/candidates/ALSTU01/files", headers=h_admin2).status_code == 200

    assert client.put(f"/api/faculty/slots/{sid}", headers=h_admin2, json={"duration_mins": 90}).status_code == 403
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=h_admin2).status_code == 403
    assert client.post(f"/api/faculty/slots/{sid}/passwords/reveal", headers=h_admin2).status_code == 403
    assert client.put(f"/api/faculty/slots/{sid}/papers/SET_A", headers=h_admin2, json={"title": "Tampered"}).status_code == 403

    audit_rows = client.get(f"/api/faculty/slots/{sid}/audit", headers=h_admin2).json()["audit"]
    actions_by_admin2 = {r["action"] for r in audit_rows if r["actor"] == admin2_email}
    assert {"SLOT_VIEWED", "PAPER_VIEWED", "CANDIDATE_VIEWED", "SLOT_CHANGE_BLOCKED"}.issubset(actions_by_admin2)

    # Owner stops auto-launch (scheduled_start = None), then reschedules to past timestamp -> auto-launches cleanly!
    stop_res = client.put(f"/api/faculty/slots/{sid}", headers=fac, json={"scheduled_start": None})
    assert stop_res.status_code == 200 and not stop_res.json().get("scheduled_start")
    assert sid not in service.process_scheduled_auto_launches()
    assert service.require_slot(sid)["status"] == "DRAFT"

    resched = client.put(f"/api/faculty/slots/{sid}", headers=fac, json={"scheduled_start": past_ts})
    assert resched.status_code == 200
    launched = service.process_scheduled_auto_launches()
    assert service.require_slot(sid)["status"] == "LAUNCHED"
    assert sid in launched or any(
        r.get("action") == "SLOT_LAUNCHED" for r in client.get(f"/api/faculty/slots/{sid}/audit", headers=fac).json()["audit"]
    )

    # Cleanup
    client.post(f"/api/faculty/slots/{sid}/complete", headers=fac)
    client.delete(f"/api/faculty/slots/{sid}", headers=fac)
    client.delete(f"/api/faculty/users/{admin2_email}", headers=fac)


def test_fresh_login_and_web_preview_run_and_ui_contracts():
    """Verify volatile session purge on reopen, HTML/CSS/React Run->Preview wiring, and strict 4-role UI."""
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert "NoPersistentCookies" in ws_src and "AllowPersistentCookies" not in ws_src

    api_src = (ROOT / "frontend" / "src" / "services" / "api.js").read_text(encoding="utf-8")
    main_src = (ROOT / "frontend" / "src" / "main.jsx").read_text(encoding="utf-8")
    assert "uai_tab_alive_ts" in main_src and "uai_tab_unload_ts" in main_src
    assert "_isNativeAppRuntime" not in api_src

    sv_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    tp_src = (ROOT / "frontend" / "src" / "components" / "Student" / "TerminalPanel.jsx").read_text(encoding="utf-8")
    assert "handleRunOverride" in sv_src and "isPreviewTarget" in sv_src and "onRunOverride" in tp_src

    sd_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "SlotDetailPage.jsx").read_text(encoding="utf-8")
    act_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "ActivityTab.jsx").read_text(encoding="utf-8")
    set_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "SettingsPage.jsx").read_text(encoding="utf-8")
    assert "doStopAutoLaunch" in sd_src and "Scheduled for automatic launch:" in sd_src and "View-Only Oversight" in sd_src
    assert "MAC Address" in act_src and "selectedAudit" in act_src
    assert '<option value="DEAN">' not in set_src

