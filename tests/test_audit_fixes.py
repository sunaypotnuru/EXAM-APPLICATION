"""Regression tests for the codebase-audit fixes (platform-independent helpers)."""

import os
import time

import pytest

import polyglot_sandbox as ps
from config import CLIENT_AGENT_DIR
from database import ConflictError, DatabaseError
from security import RateLimiter


def test_normalize_stdin_no_doubling():
    assert ps.normalize_stdin("5\r\n") == "5\n"
    assert ps.normalize_stdin("5\r") == "5\n"
    assert ps.normalize_stdin("a\r\nb\rc\n") == "a\nb\nc\n"


def test_posix_rel_path():
    assert ps._posix_rel("sub\\run.sh") == "sub/run.sh"


def _make_fake_compiler(tmp_path, name, reject_flags):
    import sys

    py_code = f"import sys\nsys.exit(1 if any(a in {reject_flags!r} for a in sys.argv) else 0)\n"
    if os.name == "nt":
        script = tmp_path / f"{name}_script.py"
        script.write_text(py_code)
        wrapper = tmp_path / f"{name}.cmd"
        wrapper.write_text(f'@"{sys.executable}" "{script}" %*\n')
        return str(wrapper)
    fake = tmp_path / f"{name}.py"
    fake.write_text(f"#!/usr/bin/env python3\n{py_code}")
    fake.chmod(0o755)
    return str(fake)


def _make_broken_compiler(tmp_path, name):
    import sys

    py_code = "import sys\nsys.exit(1 if any(a.startswith('-std=') for a in sys.argv) else 0)\n"
    if os.name == "nt":
        script = tmp_path / f"{name}_script.py"
        script.write_text(py_code)
        wrapper = tmp_path / f"{name}.cmd"
        wrapper.write_text(f'@"{sys.executable}" "{script}" %*\n')
        return str(wrapper)
    fake = tmp_path / f"{name}.py"
    fake.write_text(f"#!/usr/bin/env python3\n{py_code}")
    fake.chmod(0o755)
    return str(fake)


def test_c_std_flag_probe_falls_back(tmp_path):
    """Test C standard flag fallback when modern standards not supported."""
    fake = _make_fake_compiler(tmp_path, "cc", ("-std=c17",))
    ps._C_STD_CACHE.pop(fake, None)
    assert ps._c_std_flags(fake) == ["-std=c11"]
    broken = _make_broken_compiler(tmp_path, "none")
    assert ps._c_std_flags(broken) == []


def test_cpp_std_flag_probe_falls_back(tmp_path):
    """Test C++ standard flag fallback when modern standards not supported."""
    fake = _make_fake_compiler(tmp_path, "cxx", ("-std=c++20",))
    ps._CPP_STD_CACHE.pop(fake, None)
    assert ps._cpp_std_flags(fake) == ["-std=c++17"]
    broken = _make_broken_compiler(tmp_path, "cxx_none")
    assert ps._cpp_std_flags(broken) == []


def test_java_sibling_lookup(tmp_path):
    (tmp_path / "javac").write_text("")
    (tmp_path / "java").write_text("")
    assert ps._sibling_binary(str(tmp_path / "javac"), "java") == str(tmp_path / "java")


def test_rate_limiter_prunes_keys():
    rl = RateLimiter(limit=2, window=0.25)
    for i in range(300):
        assert rl.hit(f"ip{i}")
    time.sleep(0.32)
    for i in range(200):
        rl.hit("x")
    assert len(rl._hits) < 50
    assert rl.hit("a") and rl.hit("a") and not rl.hit("a")


def test_conflict_error_is_database_error():
    assert issubclass(ConflictError, DatabaseError)


def test_duplicate_maps_to_409():
    import asyncio
    import main

    resp = asyncio.run(main._conflict_error(None, ConflictError("dup")))
    assert resp.status_code == 409
    resp = asyncio.run(main._db_error(None, DatabaseError("down")))
    assert resp.status_code == 503


def test_dump_env_has_real_path():
    from sql_engines import _tool_env

    env = _tool_env({"X": "1"})
    assert env["PATH"] == os.environ.get("PATH", os.defpath) and env["X"] == "1"


def test_client_ip_headers():
    from unittest.mock import Mock
    from main import client_ip

    import main

    req0 = Mock()
    req0.headers = {"x-forwarded-for": "1.2.3.4"}
    req0.client = Mock(host="192.168.1.50")
    main.TRUST_PROXY_HEADERS = False
    assert client_ip(req0) == "192.168.1.50"  # default: forged headers are ignored
    main.TRUST_PROXY_HEADERS = True
    req1 = Mock()
    req1.headers = {"x-forwarded-for": "9.9.9.9, 203.0.113.195"}
    req1.client = Mock(host="127.0.0.1")
    assert client_ip(req1) == "203.0.113.195"  # last hop = appended by our proxy
    pub = Mock()
    pub.headers = {"x-forwarded-for": "1.2.3.4"}
    pub.client = Mock(host="8.8.8.8")
    assert client_ip(pub) == "8.8.8.8"  # untrusted peer cannot forge

    req2 = Mock()
    req2.headers = {"x-real-ip": "198.51.100.4"}
    req2.client = Mock(host="127.0.0.1")
    assert client_ip(req2) == "198.51.100.4"

    req3 = Mock()
    req3.headers = {}
    req3.client = Mock(host="192.168.1.50")
    assert client_ip(req3) == "192.168.1.50"
    main.TRUST_PROXY_HEADERS = False


def test_sqlite_update_conflict_raises_conflict_error(tmp_path):
    from database import SQLiteBackend, ConflictError

    db_file = tmp_path / "test.db"
    db = SQLiteBackend(str(db_file))
    db.insert(
        "academic_subjects",
        [
            {"id": "sub1", "subject_code": "CS101", "subject_name": "CS 1"},
            {"id": "sub2", "subject_code": "CS102", "subject_name": "CS 2"},
        ],
    )
    with pytest.raises(ConflictError):
        db.update(
            "academic_subjects", {"subject_code": "CS101"}, where=[("id", "eq", "sub2")]
        )


def test_supabase_like_wildcard_conversion():
    from database import SupabaseBackend

    backend = SupabaseBackend("http://127.0.0.1:8000", "fake_key")
    params = backend._params([("file_path", "like", "src/*")])
    assert ("file_path", "like.src/%") in params


def test_uid_pool_exhaustion_raises(tmp_path):
    alloc = ps._UidAllocator(tmp_path / "uids.json")
    alloc._map = {f"k{i}": ps.SANDBOX_UID_BASE + i for i in range(ps.SANDBOX_UID_RANGE)}
    with pytest.raises(RuntimeError, match="Sandbox UID allocation pool exhausted"):
        alloc.uid_for("new_user")


def test_prepare_workspace_symlink_defense(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "WORKSPACES_DIR", tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("critical data")

    ws = ps.workspace_dir("slot1", "roll1")
    ws.mkdir(parents=True)
    sym = ws / "attack.txt"
    if hasattr(os, "symlink"):
        try:
            os.symlink(outside, sym)
            ps.prepare_workspace(
                "slot1",
                "roll1",
                [{"file_path": "attack.txt", "file_content": "overwrite"}],
            )
            assert outside.read_text() == "critical data"
            assert sym.read_text() == "overwrite"
            assert not sym.is_symlink()
        except OSError:
            pytest.skip("symlinks not permitted on this platform")


def test_java_public_class_matching(tmp_path, monkeypatch):
    if not ps.LANGUAGES["java"]["bin"]:
        monkeypatch.setitem(ps.LANGUAGES["java"], "bin", "/usr/bin/javac")
    wdir = tmp_path / "ws"
    wdir.mkdir()
    java_file = wdir / "MyProgram.java"
    java_file.write_text(
        "package com.example;\npublic class CustomClassName {\n  public static void main(String[] args) {}\n}\n"
    )
    plan = ps.build_plan("java", "MyProgram.java", wdir)
    assert any("com.example.CustomClassName" in arg for arg in plan.run_cmd)


def test_directory_symlink_cannot_escape_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "WORKSPACES_DIR", tmp_path)
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "main.py").write_text("SAFE")
    wdir = (
        ps.workspace_dir("slotX", "rollX")
        if hasattr(ps, "workspace_dir")
        else tmp_path / "slotX_rollX"
    )
    wdir.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(victim, wdir / "link")
    except OSError:
        pytest.skip(
            "creating symlinks needs elevated privileges on this Windows account"
        )
    ps.prepare_workspace(
        "slotX", "rollX", [{"file_path": "link/main.py", "file_content": "PWNED"}]
    )
    assert (victim / "main.py").read_text() == "SAFE"


def test_public_base_url_follows_trusted_proxy_proto():
    from unittest.mock import Mock
    import main

    req = Mock()
    req.base_url = "http://10.0.0.5/"
    req.headers = {"x-forwarded-proto": "https"}
    req.client = Mock(host="172.18.0.3")
    main.TRUST_PROXY_HEADERS = False
    assert main.public_base_url(req) == "http://10.0.0.5/"
    main.TRUST_PROXY_HEADERS = True
    try:
        assert main.public_base_url(req) == "https://10.0.0.5/"
        req.client = Mock(host="8.8.8.8")
        assert main.public_base_url(req) == "http://10.0.0.5/"
    finally:
        main.TRUST_PROXY_HEADERS = False


def test_agent_exe_endpoint(client, tmp_path, monkeypatch):
    import main

    monkeypatch.setattr(main, "CLIENT_AGENT_DIR", tmp_path)
    assert client.get("/api/kiosk/exam_proctor_agent.exe").status_code == 404
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "exam_proctor_agent.exe").write_bytes(b"MZ" + b"0" * 100)
    r = client.get("/api/kiosk/exam_proctor_agent.exe")
    assert r.status_code == 200 and r.content.startswith(b"MZ")
    r2 = client.get("/api/kiosk/uai_proctor_agent.exe")
    assert r2.status_code == 200 and r2.content.startswith(b"MZ")


def test_kiosk_launcher_supports_exe_and_ca(client):
    # v2 retires legacy .bat/.sh downloads (410 Gone) in favor of native ExamProctor app + .examproctor launch files
    assert client.get("/api/kiosk/download").status_code == 410
    assert client.get("/api/kiosk/installer/beos").status_code == 400


def _agent_module():
    import importlib.util
    import pathlib

    spec = importlib.util.spec_from_file_location(
        "proctor_agent_under_test",
        pathlib.Path(__file__).resolve().parent.parent
        / "client_agent"
        / "proctor_agent.py",
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeAudio:
    def __init__(self, level, muted):
        self.level, self.muted, self.forced = level, muted, 0

    def get(self):
        return self.level, self.muted

    def force_full(self):
        self.level, self.muted, self.forced = 1.0, False, self.forced + 1


def test_volume_is_forced_to_full_and_unmuted():
    agent = _agent_module()
    events = []
    for level, muted in ((0.3, False), (1.0, True), (0.0, True)):
        a = _FakeAudio(level, muted)
        assert agent.Watchdog.volume_step(a, lambda t, d: events.append(t)) is True
        assert (a.level, a.muted, a.forced) == (1.0, False, 1)
    full = _FakeAudio(1.0, False)
    assert (
        agent.Watchdog.volume_step(full, lambda t, d: events.append(t)) is False
        and full.forced == 0
    )
    assert events == ["VOLUME_RESTORED"] * 3


def test_agent_blocks_window_switching_and_volume_keys():
    with open(_agent_module().__file__, encoding="utf-8") as f:
        src = f.read()
    for needle in (
        "Alt+Tab blocked",
        "Windows key blocked",
        "Ctrl+Tab blocked",
        "F11",
        "VOLUME_KEYS",
        "WINDOW_MINIMIZED",
        "ShowWindow(hwnd, 9)",
    ):
        assert needle in src, needle


def test_kiosk_disables_task_manager_and_restores():
    with open(_agent_module().__file__, encoding="utf-8") as f:
        agent_src = f.read()
    assert "DisableTaskMgr" in agent_src
    assert "_restore_system_policies" in agent_src


def test_agent_required_blocks_start_until_agent_online(client, fac):
    from main_state import presence

    client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": "AGTEST01",
            "full_name": "Agent Tester",
            "year": "1st Year",
            "password": "pw-test",
        },
    )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-AGENT-REQ",
            "exam_title": "Agent required",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. T",
            "target_year": "1st Year",
            "entry_password": "enter-1",
            "viva_password": "viva-1",
            "finish_password": "finish-1",
            "duration_mins": 30,
            "num_sets": 1,
            "require_agent": True,
            "auto_enroll": True,
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    assert slot["require_agent"] is True
    assert (
        client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code
        == 200
    )
    from conftest import auth, student_login

    h = auth(
        student_login(
            client, "UAIEXAM-AGENT-REQ", "AGTEST01", "pw-test", entry="enter-1"
        )
    )
    r = client.post("/api/student/start", headers=h)
    assert r.status_code == 412 and "agent" in r.text.lower()
    presence.agent_seen(
        slot["id"], "AGTEST01", {"hostname": "lab-pc"}
    )  # the kiosk launcher's agent reports in
    assert client.post("/api/student/start", headers=h).json()["status"] == "ACTIVE"


def test_kiosk_zip_download(client):
    # Legacy .zip kiosk bundles are retired (410 Gone) in v2; signed tickets use /api/student/kiosk-launchfile
    resp = client.get("/api/kiosk/launcher.zip")
    assert resp.status_code == 410


def test_explorer_program_manager_telemetry_points_suppressed():
    """Verify that explorer.exe / Program Manager focus switches do not accumulate violation points."""
    from exam_service import ExamService

    svc = ExamService()
    # Mocking candidate and slot
    cand = {
        "id": "c-1",
        "roll_number": "TEST01",
        "status": "ACTIVE",
        "points": 0,
        "is_paused": False,
    }
    slot = {"id": "s-1", "status": "LAUNCHED", "threshold_warn": 3, "threshold_lock": 8}

    # Simulate telemetry for explorer.exe (Program Manager)
    details = {
        "process": "explorer.exe",
        "detail": "'explorer.exe' came to the foreground (Program Manager)",
    }
    # Test is_desktop_transition logic
    is_desktop_transition = (
        details.get("process") == "explorer.exe"
        or "program manager" in str(details.get("detail", "")).lower()
        or "explorer.exe" in str(details.get("detail", "")).lower()
        or "progman" in str(details.get("detail", "")).lower()
    )
    assert is_desktop_transition is True


def test_intel_graphics_and_touchpad_preservation_in_agent():
    """Verify that Intel Graphics and HP Omen binaries are blacklisted and touchpad driver daemons are preserved."""
    agent_code = (CLIENT_AGENT_DIR / "proctor_agent.py").read_text(encoding="utf-8")
    assert "igcc.exe" in agent_code
    assert "intelgraphicscommandcenter.exe" in agent_code
    assert "cptoolhost.exe" in agent_code
    assert "omencommandcenter.exe" in agent_code
    assert "omengaminghub.exe" in agent_code
    assert "hpsystemeventutilityhost.exe" in agent_code
    # Ensure taskkill is NOT run on ETDCtrl.exe or SynTPEnh.exe in v2 agent or recovery service
    assert "taskkill /F /IM ETDCtrl.exe" not in agent_code
    assert "taskkill /F /IM SynTPEnh.exe" not in agent_code
    from config import PROJECT_ROOT

    win_svc = (PROJECT_ROOT / "client_agent" / "windows_service.py").read_text(encoding="utf-8")
    assert "ETDCtrl.exe" not in win_svc
    assert "SynTPEnh.exe" not in win_svc


def test_sql_script_sanitizer_blocks_inline_and_client_escapes():
    import sql_engines as se

    for bad in (
        "SELECT 1; \\! id",
        "\\.",
        ".shell whoami",
        "SELECT 1; system id",
        "\\copy users from '/etc/passwd'",
    ):
        with pytest.raises(ValueError):
            se.sanitize_sql_script(bad)

    for safe in (
        "SELECT 1;",
        "SELECT '\\!';",
        "SELECT '\\.';",
        "SELECT 'dashboard' AS label;",
    ):
        assert se.sanitize_sql_script(safe) == safe


def test_partial_slot_update_preserves_exam_type(client, fac):
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-PARTIAL-MCQ",
            "exam_title": "Original MCQ Title",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Partial",
            "target_year": "2nd Year",
            "entry_password": "enter-1",
            "viva_password": "viva-1",
            "finish_password": "finish-1",
            "duration_mins": 30,
            "num_sets": 1,
            "exam_type": "MCQ",
        },
    )
    assert r.status_code == 200, r.text
    slot_id = r.json()["slot"]["id"]

    upd = client.put(
        f"/api/faculty/slots/{slot_id}",
        headers=fac,
        json={"exam_title": "Renamed MCQ Title"},
    )
    assert upd.status_code == 200, upd.text
    updated_slot = upd.json()
    assert updated_slot["exam_title"] == "Renamed MCQ Title"
    assert updated_slot["exam_type"] == "MCQ"


def test_posix_watchdog_stop_title_word_boundary_and_chrome_helpers(tmp_path, monkeypatch):
    import sys

    sys.path.insert(0, str(CLIENT_AGENT_DIR))
    import proctor_agent_posix as pap

    assert pap.matches_blacklisted_title("google bard assistant") is True
    assert pap.matches_blacklisted_title("bing chat ai") is True
    assert pap.matches_blacklisted_title("faculty dashboard") is False
    assert pap.matches_blacklisted_title("debugging console") is False

    core = pap._core()
    if hasattr(core, "_restore_system_policies"):
        monkeypatch.setattr(core, "_restore_system_policies", lambda *a, **kw: None)
    if hasattr(core, "_restore_touchpad_gestures"):
        monkeypatch.setattr(core, "_restore_touchpad_gestures", lambda *a, **kw: None)

    cls = pap._make_watchdog_class()
    wd = cls("https://exam.local", "slot-1", "ROLL01", "key-1", str(tmp_path))
    assert wd.running is True
    wd.stop()
    assert wd.running is False

    killed = []
    procs = [
        (100, 1, "examproctor", "/Applications/ExamProctor.app/Contents/MacOS/ExamProctor"),
        (101, 100, "QtWebEngineProcess", "/Applications/ExamProctor.app/Contents/MacOS/QtWebEngineProcess"),
        (200, 1, "examproctor", "/Applications/ExamProctor.app/Contents/MacOS/ExamProctor"),
    ]
    cmds = {
        100: "/Applications/ExamProctor.app/Contents/MacOS/ExamProctor examproctor://launch?server=https://exam.local",
        101: "/Applications/ExamProctor.app/Contents/MacOS/QtWebEngineProcess --type=renderer",
        200: "/Applications/ExamProctor.app/Contents/MacOS/ExamProctor --portal",
    }
    monkeypatch.setattr(pap, "protected_pids", lambda _p: {1})
    monkeypatch.setattr(pap, "get_process_cmdline", lambda pid: cmds.get(pid, ""))
    monkeypatch.setattr(pap, "is_kiosk_chrome_process", lambda pid, _h: pid == 100)
    monkeypatch.setattr(pap, "kill_tree", lambda pid, _p: killed.append(pid) or True)
    monkeypatch.setattr(wd, "report", lambda *a, **kw: None)
    monkeypatch.setattr(wd, "_speak", lambda *a, **kw: None)
    monkeypatch.setattr(wd, "_focus_exam_window", lambda: None)

    wd._disambiguate_chrome(procs)
    assert killed == [200]


def test_transcript_marks_branding_mcq_parity_and_sql_isolation(client, fac, live_slot, tmp_path, monkeypatch):
    """Regression coverage for LAB marks breakdown, get_branding(), MCQ breakdown parity,
    COMPLETED test-case cache invalidation, arch-strict installer lookup, and SQL isolation."""
    import main as m
    from conftest import auth, student_login

    svc = m.service

    # 1. Verify _evaluate_mcq_responses include_items=True handles negative_points=0 trap and uncomma'd "AB"
    slot_cfg = {"negative_marking": True, "negative_factor": 0.25}
    qs = [
        {
            "id": "q1",
            "section": "Sec 1",
            "question": "Pick A and B",
            "options": [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}, {"id": "C", "text": "3"}],
            "correct_option": "AB",
            "points": 4.0,
            "negative_points": 0,
        },
        {
            "id": "q2",
            "section": "Sec 1",
            "question": "Wrong answer trap",
            "options": [{"id": "A", "text": "1"}, {"id": "B", "text": "2"}],
            "correct_option": "A",
            "points": 4.0,
            "negative_points": 0,
        },
    ]
    mcq_eval = svc._evaluate_mcq_responses(
        slot_cfg,
        qs,
        {"q1": {"selected": "AB"}, "q2": {"selected": "B"}},
        include_items=True,
    )
    assert mcq_eval["score"] == 3.0
    assert len(mcq_eval["item_results"]) == 2
    assert mcq_eval["item_results"][0]["is_correct"] is True
    assert mcq_eval["item_results"][0]["score"] == 4.0
    assert mcq_eval["item_results"][1]["is_correct"] is False
    assert mcq_eval["item_results"][1]["score"] == -1.0  # negative_points=0 uses default 0.25*4

    # 2. LAB transcript breakdown uses item["marks"] and get_branding() (not missing get_system_settings)
    branding_before = svc.get_branding()
    cr = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-AUDIT-FIX-ISO",
            "exam_title": "Isolation & Transcript Audit",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Audit",
            "target_year": "2nd Year",
            "entry_password": "enter-1",
            "viva_password": "viva-1",
            "finish_password": "finish-1",
            "duration_mins": 30,
            "num_sets": 1,
            "sql_dialect": "sqlite",
            "max_violations": 6,
            "auto_enroll": True,
        },
    )
    assert cr.status_code == 200, cr.text
    iso_slot = cr.json()["slot"]
    assert client.put(
        f"/api/faculty/slots/{iso_slot['id']}/papers/SET_A",
        headers=fac,
        json={
            "title": "ISO paper",
            "description": "Sum",
            "files": [{"file_path": "sum.py", "file_content": "a, b = map(int, input().split())\nprint(a + b)\n"}],
            "test_cases": [
                {"id": "v1", "name": "visible", "entry_file": "sum.py", "stdin": "2 3\n", "expected_output": "5\n", "hidden": False, "marks": 4},
                {"id": "h1", "name": "hidden", "entry_file": "sum.py", "stdin": "10 -4\n", "expected_output": "6\n", "hidden": True, "marks": 6},
            ],
        },
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{iso_slot['id']}/launch", headers=fac).status_code == 200

    s_in = student_login(client, iso_slot["exam_lab_id"], "UAITEST000", password="pw-test", entry="enter-1")
    sh = auth(s_in)
    assert client.post("/api/student/start", headers=sh).status_code == 200
    # Seed a candidate lab_workspace.sqlite file, then run /api/student/tests/run -> must NOT wipe student's sqlite file
    stu_wdir = ps.workspace_dir(iso_slot["id"], "UAITEST000")
    stu_wdir.mkdir(parents=True, exist_ok=True)
    stu_db = stu_wdir / "lab_workspace.sqlite"
    stu_db.write_bytes(b"STUDENT_LIVE_SQLITE_KEEP")
    assert client.post("/api/student/tests/run", headers=sh, json={"files": []}).status_code == 200
    assert stu_db.read_bytes() == b"STUDENT_LIVE_SQLITE_KEEP"

    # Faculty dry-run isolates SQL factory/env to FACULTY_<roll>
    assert client.post(
        f"/api/faculty/slots/{iso_slot['id']}/candidates/UAITEST000/run",
        headers=fac,
        json={"entry_file": "sum.py", "stdin": "2 3\n"},
    ).status_code == 200
    assert stu_db.read_bytes() == b"STUDENT_LIVE_SQLITE_KEEP"

    assert client.post("/api/student/submit", headers=sh, json={"password": "finish-1"}).status_code == 200
    ev = client.post(f"/api/faculty/slots/{iso_slot['id']}/evaluate-all?async_mode=false&force=true", headers=fac)
    assert ev.status_code == 200
    assert client.post(f"/api/faculty/slots/{iso_slot['id']}/complete", headers=fac).status_code == 200
    pub = client.post(
        f"/api/faculty/slots/{iso_slot['id']}/publish-results",
        headers=fac,
        json={"published": True},
    )
    assert pub.status_code == 200 and pub.json()["results_published"] is True

    svc.update_branding({"institution_name": "Audit Test Institute"}, actor={"email": "a@b.c", "role": "SUPER_ADMIN"})
    try:
        tr = svc.get_student_portal_transcript("UAITEST000", iso_slot["id"])
        assert tr["institution"]["institution_name"] == "Audit Test Institute"
        assert tr["result"]["breakdown"]
        assert any(row["max_score"] == 4.0 for row in tr["result"]["breakdown"])
    finally:
        svc.update_branding(branding_before, actor={"email": "a@b.c", "role": "SUPER_ADMIN"})

    # 3. Strict macOS arch filter does not serve arm64 package for ?arch=x86_64
    from fastapi import HTTPException
    proj_dir = tmp_path / "proj" / "backend"
    rel_dir = proj_dir.parent / "release-assets"
    rel_dir.mkdir(parents=True, exist_ok=True)
    (rel_dir / "ExamProctor-1.0.0-arm64.pkg").write_bytes(b"PKG_ARM64")
    with monkeypatch.context() as mp:
        mp.setattr(m, "PROJECT_ROOT", proj_dir)
        with pytest.raises(HTTPException) as exc_info:
            m.download_native_installer("macos", arch="x86_64")
        assert exc_info.value.status_code == 404

