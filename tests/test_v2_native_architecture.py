"""
Tests for v2 native architecture:
- Privileged Recovery Daemons (WindowsRecoveryCoordinator & PosixRecoveryCoordinator)
- Unified entrypoint (client_agent/app_main.py)
- Backend Student Portal, ticket handoff, bootstrap login, installer routes, and v1 deprecation (410)
"""

import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
CLIENT_AGENT = ROOT / "client_agent"
if str(CLIENT_AGENT) not in sys.path:
    sys.path.insert(0, str(CLIENT_AGENT))

from conftest import auth, student_login  # noqa: E402
import app_main  # noqa: E402
import posix_daemon  # noqa: E402
import windows_service  # noqa: E402


CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
EXAMPROCTOR_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
)
SAFARI_MAC_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Safari/605.1.15"
)
ANDROID_MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
)


# ---------------------------------------------------------------------------
# Privileged Recovery Coordinators (Windows & POSIX)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "coord_cls",
    [windows_service.WindowsRecoveryCoordinator, posix_daemon.PosixRecoveryCoordinator],
)
def test_recovery_coordinator_checkpoint_and_restore(tmp_path, coord_cls):
    calls = []

    def fake_exec(action, payload):
        calls.append((action, dict(payload or {})))
        return {"ok": True, "action": action}

    coord = coord_cls(state_dir=tmp_path, system_executor=fake_exec)
    res1 = coord.handle_request(
        {
            "verb": "ENTER_EXAM_LOCK",
            "ticket_proof": "proof-token-1234",
            "session_id": "s1",
            "server_url": "https://exam.example.edu",
        },
        caller_pid=os.getpid(),
    )
    assert res1["ok"] is True
    cp_path = tmp_path / "recovery_checkpoint.json"
    assert cp_path.exists()
    cp = json.loads(cp_path.read_text(encoding="utf-8"))
    assert cp["exam_active"] is True
    assert cp["agent_pid"] == os.getpid()

    # Heartbeat accepted from owning PID, rejected from another PID
    hb_ok = coord.handle_request({"verb": "HEARTBEAT_PING"}, caller_pid=os.getpid())
    assert hb_ok["ok"] is True
    hb_bad = coord.handle_request({"verb": "HEARTBEAT_PING"}, caller_pid=os.getpid() + 99999)
    assert hb_bad["ok"] is False

    # Disallowed verb rejected cleanly
    bad_verb = coord.handle_request({"verb": "EXEC_SHELL"}, caller_pid=os.getpid())
    assert bad_verb["ok"] is False

    # Missing/short ticket_proof rejected
    bad_proof = coord.handle_request({"verb": "ENTER_EXAM_LOCK", "ticket_proof": "short"}, caller_pid=os.getpid())
    assert bad_proof["ok"] is False

    # Restore clears checkpoint and invokes executor
    res2 = coord.handle_request({"verb": "RESTORE_ALL"}, caller_pid=os.getpid())
    assert res2["ok"] is True
    assert not cp_path.exists()
    assert [c[0] for c in calls] == ["enter_exam_lock", "restore_all"]


@pytest.mark.parametrize(
    "coord_cls,alive_fn_name",
    [
        (windows_service.WindowsRecoveryCoordinator, "_is_process_alive"),
        (posix_daemon.PosixRecoveryCoordinator, "_is_pid_alive"),
    ],
)
def test_recovery_coordinator_auto_rollback_on_stale_crash(tmp_path, coord_cls, alive_fn_name):
    calls = []

    def fake_exec(action, payload):
        calls.append((action, dict(payload or {})))
        return {"ok": True, "action": action}

    cp_path = tmp_path / "recovery_checkpoint.json"
    cp_path.write_text(
        json.dumps(
            {
                "exam_active": True,
                "agent_pid": 99999999,
                "session_id": "crashed-session",
            }
        ),
        encoding="utf-8",
    )

    coord = coord_cls(state_dir=tmp_path, system_executor=fake_exec)
    with patch.object(sys.modules[coord_cls.__module__], alive_fn_name, return_value=False):
        recovered = coord.recover_stale_checkpoint_if_needed()

    assert recovered is True
    assert not cp_path.exists()
    assert calls and calls[0][0] == "restore_all"


# ---------------------------------------------------------------------------
# app_main.py URI / Launch Intent Parsing & Ticket Exchange
# ---------------------------------------------------------------------------
def test_app_main_parse_examproctor_uri_and_intents(tmp_path):
    uri = "examproctor://launch?ticket=tok-123&server=https%3A%2F%2Fexam.example.edu"
    parsed = app_main.parse_examproctor_uri(uri)
    assert parsed.action == "launch"
    assert parsed.ticket == "tok-123"
    assert parsed.server_url == "https://exam.example.edu"

    intent_launch = app_main.parse_launch_intent([uri])
    assert intent_launch.action == "launch"
    assert intent_launch.ticket == "tok-123"
    assert intent_launch.server_url == "https://exam.example.edu"

    intent_restore = app_main.parse_launch_intent(["examproctor://restore"])
    assert intent_restore.action == "restore"

    intent_flag = app_main.parse_launch_intent(["--restore"])
    assert intent_flag.action == "restore"

    lf = tmp_path / "session.examproctor"
    lf.write_text(json.dumps({"ticket": "file-tok", "server_url": "http://127.0.0.1:8080"}), encoding="utf-8")
    intent_file = app_main.parse_launch_intent(["--launch-file", str(lf)])
    assert intent_file.action == "launch"
    assert intent_file.ticket == "file-tok"
    assert intent_file.server_url == "http://127.0.0.1:8080"

    intent_portal = app_main.parse_launch_intent([])
    assert intent_portal.action == "portal"


def test_app_main_server_url_resolution_and_webengine_qt_paths(tmp_path, monkeypatch):
    # Without env/prefs/registry, load_saved_server_url resolves to predefined DEFAULT_SERVER_URL (no user prompt)
    monkeypatch.delenv("EXAMPROCTOR_DEFAULT_SERVER", raising=False)
    monkeypatch.setattr(app_main, "_default_prefs_path", lambda: tmp_path / "missing_prefs.json")
    monkeypatch.setattr(app_main, "_load_installed_system_server_url", lambda: "")
    assert app_main.load_saved_server_url() == app_main.DEFAULT_SERVER_URL
    assert app_main.DEFAULT_SERVER_URL == "http://10.0.11.155:8473"

    # Prefs JSON works without secrets when no system/build URL is installed
    prefs = tmp_path / "prefs.json"
    prefs.write_text(json.dumps({"server_url": "https://exam.uni.edu/"}), encoding="utf-8")
    monkeypatch.setattr(app_main, "_default_prefs_path", lambda: prefs)
    assert app_main.load_saved_server_url() == "https://exam.uni.edu"

    # Installed build/system URL takes precedence over stale prefs.json from earlier installs
    monkeypatch.setattr(app_main, "_load_installed_system_server_url", lambda *a: "http://10.0.11.155:8473")
    assert app_main.load_saved_server_url() == "http://10.0.11.155:8473"

    # verify_webengine_resources configures QTWEBENGINEPROCESS_PATH & QTWEBENGINE_RESOURCES_PATH
    import web_shell

    stage = tmp_path / "stage"
    res_dir = stage / "PySide6" / "resources"
    res_dir.mkdir(parents=True)
    proc_name = "QtWebEngineProcess.exe" if os.name == "nt" else "QtWebEngineProcess"
    (stage / "PySide6" / proc_name).write_bytes(b"stub")
    (res_dir / "icudtl.dat").write_bytes(b"icu")
    (res_dir / "qtwebengine_resources.pak").write_bytes(b"pak")
    monkeypatch.delenv("QTWEBENGINEPROCESS_PATH", raising=False)
    monkeypatch.delenv("QTWEBENGINE_RESOURCES_PATH", raising=False)
    ok, missing = web_shell.verify_webengine_resources([stage / "PySide6"])
    assert ok is True and missing == []
    assert os.environ.get("QTWEBENGINEPROCESS_PATH", "").endswith(proc_name)
    assert os.environ.get("QTWEBENGINE_RESOURCES_PATH", "").endswith("resources")


def test_windows_service_uninstall_restore_cleans_checkpoint(tmp_path, monkeypatch):
    cp_dir = tmp_path / "win_state"
    cp_dir.mkdir()
    cp = cp_dir / "recovery_checkpoint.json"
    cp.write_text(json.dumps({"exam_active": True, "agent_pid": 999999}), encoding="utf-8")
    monkeypatch.setattr(windows_service, "default_state_dir", lambda: cp_dir)
    rc = windows_service.main(["--uninstall-restore"])
    assert rc == 0
    assert not cp.exists()

    # When NO active exam checkpoint exists, --uninstall-restore must NOT run heavy OS restore_all (prevents Explorer/taskbar freeze)
    called_ops = []
    monkeypatch.setattr(windows_service.WindowsRecoveryCoordinator, "_run_op", lambda self, op, payload: called_ops.append(op))
    rc2 = windows_service.main(["--uninstall-restore"])
    assert rc2 == 0
    assert called_ops == []


def test_app_main_exchange_launch_ticket(tmp_path, monkeypatch):
    monkeypatch.setattr(app_main, "_default_prefs_path", lambda *_a, **_kw: tmp_path / "prefs.json")
    fake_resp = MagicMock()
    fake_resp.read.return_value = json.dumps(
        {
            "ok": True,
            "slot_id": "slot-1",
            "exam_lab_id": "UAI-CS101",
            "roll_number": "2026CS001",
            "agent_key": "ram-only-agent-key",
            "kiosk_bootstrap_token": "ram-only-bootstrap-tok",
            "exam_url": "https://exam.example.edu/?kiosk=1&bootstrap_token=ram-only-bootstrap-tok",
        }
    ).encode("utf-8")
    fake_resp.__enter__.return_value = fake_resp
    fake_resp.__exit__.return_value = False

    with patch("urllib.request.urlopen", return_value=fake_resp) as m_open:
        res = app_main.exchange_launch_ticket("https://exam.example.edu", "tick-xyz", vm_hint="Bare Metal")
    assert res["agent_key"] == "ram-only-agent-key"
    assert res["kiosk_bootstrap_token"] == "ram-only-bootstrap-tok"
    req_sent = m_open.call_args[0][0]
    assert req_sent.full_url == "https://exam.example.edu/api/agent/exchange-ticket"
    body = json.loads(req_sent.data.decode("utf-8"))
    assert body["ticket"] == "tick-xyz"


# ---------------------------------------------------------------------------
# Backend Student Portal, Single-Use Tickets, Bootstrap, Installer & 410s
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def v2_live_slot(client, fac):
    """Dedicated live slot isolated from earlier suite mutations of `live_slot`."""
    for i in range(3):
        client.post(
            "/api/faculty/students",
            headers=fac,
            json={
                "roll_number": f"UAIV2STU{i:03d}",
                "full_name": f"V2 Student {i}",
                "year": "4th Year",
                "password": "pw-test",
            },
        )
    r = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-V2-NATIVE",
            "exam_title": "V2 Native Kiosk Exam",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Native",
            "target_year": "4th Year",
            "entry_password": "enter-v2",
            "viva_password": "viva-v2",
            "finish_password": "finish-v2",
            "duration_mins": 30,
            "num_sets": 2,
            "sql_dialect": "sqlite",
            "max_violations": 6,
            "auto_enroll": True,
        },
    )
    assert r.status_code == 200, r.text
    slot = r.json()["slot"]
    r2 = client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac)
    assert r2.status_code == 200, r2.text
    return r2.json()


def test_student_portal_login_exams_and_secret_filtering(client, fac, v2_live_slot):
    # Create an upcoming slot that the same year student can see without password leakage
    up = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIEXAM-UPCOMING-V2",
            "exam_title": "Upcoming V2 Slot",
            "subject_id": "sub-002",
            "faculty_in_charge": "Dr. Future",
            "target_year": "4th Year",
            "entry_password": "secret-entry-upcoming",
            "viva_password": "secret-viva-upcoming",
            "finish_password": "secret-finish-upcoming",
            "duration_mins": 45,
            "num_sets": 2,
            "sql_dialect": "sqlite",
            "max_violations": 5,
            "auto_enroll": True,
        },
    )
    assert up.status_code == 200, up.text

    # Mobile blocked on portal-login
    mob = client.post(
        "/api/student/portal-login",
        json={"identifier": "UAIV2STU000", "password": "pw-test"},
        headers={"User-Agent": ANDROID_MOBILE_UA},
    )
    assert mob.status_code == 403

    # Non-Chrome desktop Safari allowed on portal-login
    login = client.post(
        "/api/student/portal-login",
        json={"identifier": "UAIV2STU000", "password": "pw-test"},
        headers={"User-Agent": SAFARI_MAC_UA},
    )
    assert login.status_code == 200, login.text
    ptok = login.json()["token"]
    pheaders = {"Authorization": f"Bearer {ptok}", "User-Agent": SAFARI_MAC_UA}

    exams = client.get("/api/student/portal/exams", headers=pheaders)
    assert exams.status_code == 200, exams.text
    data = exams.json()
    assert data["student"]["roll_number"] == "UAIV2STU000"
    assert len(data["live"]) >= 1
    assert any(s["exam_lab_id"] == "UAIEXAM-UPCOMING-V2" for s in data["upcoming"])

    # Verify secret/anti-cheat fields NEVER leak
    raw_dump = json.dumps(data)
    for forbidden in (
        "secret-entry-upcoming",
        "secret-viva-upcoming",
        "secret-finish-upcoming",
        "entry_password",
        "viva_password",
        "finish_password",
        "question_sets",
    ):
        assert forbidden not in raw_dump

    detail = client.get(
        f"/api/student/portal/exams/{v2_live_slot['id']}", headers=pheaders
    )
    assert detail.status_code == 200, detail.text
    detail_json = detail.json()
    assert detail_json["exam_lab_id"] == v2_live_slot["exam_lab_id"]
    assert "entry_password" not in detail_json
    assert detail_json.get("assigned_set") is None


def test_portal_launch_ticket_exchange_and_single_use_bootstrap(client, v2_live_slot):
    plogin = client.post(
        "/api/student/portal-login",
        json={"identifier": "UAIV2STU001", "password": "pw-test"},
        headers={"User-Agent": SAFARI_MAC_UA},
    )
    assert plogin.status_code == 200, plogin.text
    pheaders = {"Authorization": f"Bearer {plogin.json()['token']}", "User-Agent": SAFARI_MAC_UA}

    # Wrong entry password fails; external browser (Safari/Chrome) is blocked from launching exams
    safari_blocked = client.post(
        "/api/student/portal/launch-exam",
        json={"slot_id": v2_live_slot["id"], "entry_password": "enter-v2"},
        headers=pheaders,
    )
    assert safari_blocked.status_code == 403

    native_headers = {"Authorization": f"Bearer {plogin.json()['token']}", "User-Agent": EXAMPROCTOR_UA}
    bad = client.post(
        "/api/student/portal/launch-exam",
        json={"slot_id": v2_live_slot["id"], "entry_password": "wrong-password"},
        headers=native_headers,
    )
    assert bad.status_code == 403
    assert "Invalid Exam Entry Password" in bad.json().get("detail", "")
    # Portal session remains valid to retry without kicking the student out
    assert client.get("/api/student/portal/exams", headers=native_headers).status_code == 200

    # Correct entry password inside ExamProctor desktop issues launch URI
    good = client.post(
        "/api/student/portal/launch-exam",
        json={"slot_id": v2_live_slot["id"], "entry_password": "enter-v2"},
        headers=native_headers,
    )
    assert good.status_code == 200, good.text
    gdata = good.json()
    assert gdata["launch_uri"].startswith("examproctor://launch?")
    parsed = app_main.parse_examproctor_uri(gdata["launch_uri"])
    ticket = parsed.ticket
    assert ticket

    # Exchange ticket (first attempt succeeds, second replay fails with 401)
    ex1 = client.post(
        "/api/agent/exchange-ticket",
        json={"ticket": ticket, "vm_hint": ""},
        headers={"User-Agent": "ExamProctor-Agent/2.0"},
    )
    assert ex1.status_code == 200, ex1.text
    ex1_data = ex1.json()
    assert ex1_data["agent_key"]
    assert ex1_data["kiosk_bootstrap_token"]

    ex2 = client.post(
        "/api/agent/exchange-ticket",
        json={"ticket": ticket, "vm_hint": ""},
    )
    assert ex2.status_code == 401

    # Mobile bootstrap fails; ExamProctor Chrome-WebEngine UA succeeds once, replay fails
    boot_mob = client.post(
        "/api/student/bootstrap-login",
        json={"bootstrap_token": ex1_data["kiosk_bootstrap_token"], "fingerprint": "fp-boot"},
        headers={"User-Agent": ANDROID_MOBILE_UA},
    )
    assert boot_mob.status_code == 403

    boot1 = client.post(
        "/api/student/bootstrap-login",
        json={"bootstrap_token": ex1_data["kiosk_bootstrap_token"], "fingerprint": "fp-boot"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert boot1.status_code == 200, boot1.text
    bjson = boot1.json()
    assert bjson["token"]
    assert bjson["state"]["roll_number"] == "UAIV2STU001"
    st_res = client.get("/api/student/state", headers={"Authorization": f"Bearer {bjson['token']}"})
    assert st_res.status_code == 200

    boot2 = client.post(
        "/api/student/bootstrap-login",
        json={"bootstrap_token": ex1_data["kiosk_bootstrap_token"], "fingerprint": "fp-boot"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert boot2.status_code == 401


def test_authenticated_launch_ticket_launchfile_installer_and_legacy_410(client, v2_live_slot):
    slogin = student_login(client, v2_live_slot["exam_lab_id"], "UAIV2STU002", password="pw-test", entry="enter-v2")
    assert slogin.status_code == 200, slogin.text
    sheaders = {**auth(slogin), "User-Agent": EXAMPROCTOR_UA}

    tk = client.post("/api/student/launch-ticket", headers=sheaders)
    assert tk.status_code == 200, tk.text
    assert tk.json()["launch_uri"].startswith("examproctor://launch?")

    lf = client.get("/api/student/kiosk-launchfile", headers=sheaders)
    assert lf.status_code == 200, lf.text
    assert ".examproctor" in lf.headers.get("content-disposition", "")
    lf_json = json.loads(lf.text)
    assert lf_json["ticket"]

    # Invalid OS rejected on installer route
    bad_os = client.get("/api/kiosk/installer/beos")
    assert bad_os.status_code == 400

    # Legacy scripts return 410 Gone
    for legacy_ep in (
        "/api/kiosk/launcher.sh",
        "/api/kiosk/launcher.bat",
        "/api/kiosk/RESTORE_STUDENT_LAPTOP.bat",
        "/api/kiosk/restore_workstation.sh",
        "/unlock.ps1",
    ):
        r = client.get(legacy_ep)
        assert r.status_code == 410, f"{legacy_ep} returned {r.status_code}: {r.text}"


def test_windows_pipe_caller_verification_handles_unsigned_program_files(tmp_path, monkeypatch):
    pf_dir = tmp_path / "Program Files"
    app_dir = pf_dir / "ExamProctor"
    app_dir.mkdir(parents=True)
    exe_file = app_dir / "ExamProctor.exe"
    exe_file.write_bytes(b"MZ")
    evil_file = tmp_path / "Downloads" / "ExamProctor.exe"
    evil_file.parent.mkdir(parents=True)
    evil_file.write_bytes(b"MZ")

    monkeypatch.setenv("ProgramFiles", str(pf_dir))
    monkeypatch.delenv("EXAMPROCTOR_ALLOW_UNSIGNED_DEV", raising=False)
    monkeypatch.delenv("EXAMPROCTOR_REQUIRE_AUTHENTICODE", raising=False)

    # Path outside Program Files\ExamProctor must ALWAYS be rejected
    assert windows_service._verify_authenticode_or_trusted_path(str(evil_file)) is False

    # Simulated WinVerifyTrust checks on Windows
    if os.name == "nt":
        # TRUST_E_NOSIGNATURE (0x800B0100 as signed int32 = -2146762496) -> allowed in Program Files
        with patch.object(windows_service.ctypes.windll.wintrust, "WinVerifyTrust", return_value=-2146762496):
            assert windows_service._verify_authenticode_or_trusted_path(str(exe_file)) is True
            monkeypatch.setenv("EXAMPROCTOR_REQUIRE_AUTHENTICODE", "1")
            assert windows_service._verify_authenticode_or_trusted_path(str(exe_file)) is False
            monkeypatch.delenv("EXAMPROCTOR_REQUIRE_AUTHENTICODE", raising=False)

        # Tampered/revoked signature (TRUST_E_BAD_DIGEST = -2146869232) -> rejected even inside Program Files
        with patch.object(windows_service.ctypes.windll.wintrust, "WinVerifyTrust", return_value=-2146869232):
            assert windows_service._verify_authenticode_or_trusted_path(str(exe_file)) is False


def test_app_main_uses_predefined_server_url_without_prompting(monkeypatch):
    monkeypatch.setattr(app_main, "load_saved_server_url", lambda *a, **kw: "")
    assert not hasattr(app_main.web_shell, "prompt_server_url_dialog")
    launched = []
    monkeypatch.setattr(
        app_main.web_shell,
        "launch_kiosk_shell",
        lambda url, **kw: launched.append((url, kw.get("kiosk_locked"))) or 0,
    )

    rc = app_main.main([])
    assert rc == 0
    assert launched == [(f"{app_main.DEFAULT_SERVER_URL}/", False)]


def test_student_portal_first_login_recorded_and_single_window_in_app_exam(client, fac, v2_live_slot, monkeypatch):
    slot = v2_live_slot
    roll = "UAIV2FIRST001"
    stu_pw = "pw-first-test"
    cr = client.post(
        "/api/faculty/students",
        headers=fac,
        json={
            "roll_number": roll,
            "full_name": "First Login Student",
            "year": "4th Year",
            "department": "AI",
            "section": "A",
            "email": "first_login_v2@uni.edu",
            "password": stu_pw,
        },
    )
    assert cr.status_code in (200, 201), cr.text

    # First login records first_login_recorded=True, subsequent login increments login_count
    first_login = client.post("/api/student/portal-login", json={"identifier": roll, "password": stu_pw})
    assert first_login.status_code == 200
    f_stu = first_login.json()["student"]
    assert f_stu["first_login_recorded"] is True
    assert f_stu["first_login_at"]
    assert f_stu["login_count"] == 1

    second_login = client.post("/api/student/portal-login", json={"identifier": roll, "password": stu_pw})
    assert second_login.status_code == 200
    s_stu = second_login.json()["student"]
    assert s_stu["first_login_recorded"] is False
    assert s_stu["first_login_at"] == f_stu["first_login_at"]
    assert s_stu["login_count"] == 2

    # In-app exam controller executes single-window transition + watchdog + restore cleanly
    monkeypatch.setenv("EXAMPROCTOR_DEV_NO_DAEMON", "1")
    calls = []
    monkeypatch.setattr(app_main, "send_daemon_command", lambda req: calls.append(req.get("verb")) or {"ok": True})
    monkeypatch.setattr(
        app_main,
        "exchange_launch_ticket",
        lambda srv, ticket, vm_hint="": {
            "slot_id": slot["id"],
            "roll_number": roll,
            "agent_key": "ram-key-1",
            "exam_lab_id": slot["exam_lab_id"],
            "kiosk_bootstrap_token": "boot-tok-123",
            "server_url": srv,
        },
    )

    class _DummyWatchdog:
        stopped = False
        _exam_started = True
        _exam_status = "ACTIVE"

        def __init__(self, *a, **kw):
            pass

        @staticmethod
        def _detect_vm():
            return ""

        def set_ui_bridge(self, b):
            pass

        def start(self):
            pass

        def stop(self):
            self.stopped = True

    import proctor_agent
    import proctor_agent_posix

    monkeypatch.setattr(proctor_agent, "Watchdog", _DummyWatchdog)
    monkeypatch.setattr(proctor_agent_posix, "make_watchdog", lambda *a, **kw: _DummyWatchdog(*a, **kw))
    enter_cb, exit_cb, _, can_exit_cb = app_main.create_in_app_exam_controller("http://192.168.137.1:8473")
    res = enter_cb("ticket-abc-123456")
    assert res["ok"] is True
    assert "bootstrap_token=boot-tok-123" in res["query"]
    assert calls == ["PRECLEAN_SERVICES", "ENTER_EXAM_LOCK"]
    monkeypatch.delenv("EXAMPROCTOR_DEV_NO_DAEMON", raising=False)
    assert can_exit_cb("arbitrary_js_escape") is False
    assert can_exit_cb("__agent_finish__") is False
    assert can_exit_cb("submitted") is False
    _DummyWatchdog._exam_status = "SUBMITTED"
    assert can_exit_cb("submitted") is True
    monkeypatch.setenv("EXAMPROCTOR_DEV_NO_DAEMON", "1")

    exit_cb("submitted")
    assert calls == ["PRECLEAN_SERVICES", "ENTER_EXAM_LOCK", "RESTORE_ALL"]


def test_direct_lab_login_removed_and_single_window_frontend_wiring():
    stu_dash = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
    stu_app = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentApp.jsx").read_text(encoding="utf-8")
    api_js = (ROOT / "frontend" / "src" / "services" / "api.js").read_text(encoding="utf-8")

    # Direct Exam Lab ID + Password login removed from UI
    assert "onEnterDirectLab" not in stu_dash
    assert "Direct Exam Lab ID + Entry Password Login" not in stu_dash
    assert "Direct Lab Entry" not in stu_dash
    assert "StudentLoginModal" not in stu_app

    # Single-window in-app ExamProctorShell bridge + ephemeral student portal session (re-auth on close) + 3 dashboard KPIs only
    assert "ExamProctorShell?.startExamSession" in stu_dash
    assert "ExamProctorShell?.finishExamSession" in stu_app
    assert "localStorage.removeItem('uai_portal_token')" in api_js
    assert "localStorage.setItem('uai_portal_token'" not in api_js
    assert "localStorage.removeItem('uai_faculty_token')" in api_js
    assert "localStorage.setItem('uai_faculty_token'" not in api_js
    assert "_isNativeAppRuntime" not in api_js
    assert "lockControls: Boolean(launchModal || launchBusy)" in stu_dash
    ws_src = (CLIENT_AGENT / "web_shell.py").read_text(encoding="utf-8")
    assert "set_window_controls_locked" in ws_src
    assert "ExamProctorStudent" not in ws_src
    assert "Proctor Runtime" not in stu_dash

    # WiX MSI shortcuts & upfront MSI multi-page setup UI (License/Privacy -> Permissions -> Folder)
    if (ROOT / "installer").is_dir():
        wxs_stu = (ROOT / "installer" / "windows" / "Product.wxs").read_text(encoding="utf-8")
        wxs_fac = (ROOT / "installer" / "windows" / "FacultyProduct.wxs").read_text(encoding="utf-8")
        bnd_stu = (ROOT / "installer" / "windows" / "Bundle.wxs").read_text(encoding="utf-8")
        bnd_fac = (ROOT / "installer" / "windows" / "FacultyBundle.wxs").read_text(encoding="utf-8")
        ui_wxs = (ROOT / "installer" / "windows" / "ExamProctorUI.wxs").read_text(encoding="utf-8")
        lic_rtf = (ROOT / "installer" / "windows" / "License.rtf").read_text(encoding="utf-8")
        assert 'Advertise="no"' in wxs_stu
        assert 'Advertise="no"' in wxs_fac
        assert 'CREATE_DESKTOP_SHORTCUT = 1' in wxs_stu
        assert 'CREATE_DESKTOP_SHORTCUT = 1' in wxs_fac
        assert 'LogoFile="$(var.LogoPngPath)"' in bnd_stu
        assert 'LogoFile="$(var.LogoPngPath)"' in bnd_fac
        assert 'WixInternalUIBootstrapperApplication' in bnd_stu
        assert 'WixInternalUIBootstrapperApplication' in bnd_fac
        assert 'CREATE_DESKTOP_SHORTCUT' in ui_wxs
        assert 'Privacy Policy' in lic_rtf
        assert (ROOT / "installer" / "assets" / "logo.jpeg").is_file()


def test_windows_pipe_dacl_grants_authenticated_users_and_blocks_remote():
    sddl = windows_service.PIPE_SDDL
    # Must explicitly allow LocalSystem (SY) and Administrators (BA) full access,
    # and Authenticated Users (AU) Generic Read/Write (GRGW) without GA/Everyone(WD)
    # so standard-user desktop sessions can connect while blocking pipe squatting.
    assert "(A;;GA;;;SY)" in sddl
    assert "(A;;GA;;;BA)" in sddl
    assert "(A;;GRGW;;;AU)" in sddl
    assert "WD" not in sddl

    src = (CLIENT_AGENT / "windows_service.py").read_text(encoding="utf-8")
    assert "PIPE_REJECT_REMOTE_CLIENTS" in src

    if os.name == "nt":
        with windows_service._PipeSecurityAttributes() as sa:
            assert sa.nLength == ctypes.sizeof(windows_service._SECURITY_ATTRIBUTES)
            assert sa.lpSecurityDescriptor
            assert bool(sa.bInheritHandle) is False


def test_windows_pipe_roundtrip_and_caller_enforcement(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows Named Pipe IPC requires Windows")

    ops = []
    coord = windows_service.WindowsRecoveryCoordinator(
        state_dir=tmp_path,
        system_executor=lambda op, payload: ops.append((op, dict(payload))),
    )
    pipe_name = rf"\\.\pipe\ExamProctorTest_{os.getpid()}_{int(time.time() * 1000)}"
    stop_ev = threading.Event()
    allow_caller = {"value": True}

    srv_thread = threading.Thread(
        target=windows_service.run_named_pipe_server,
        args=(coord, pipe_name, stop_ev, lambda pid, _exe: allow_caller["value"] and pid == os.getpid()),
        daemon=True,
    )
    srv_thread.start()
    try:
        status = windows_service.send_pipe_request({"verb": "GET_STATUS"}, pipe_name=pipe_name, timeout_sec=5.0)
        assert status["ok"] is True
        assert status["service"] == windows_service.SERVICE_NAME
        assert status["active_exam"] is False

        pre = windows_service.send_pipe_request({"verb": "PRECLEAN_SERVICES"}, pipe_name=pipe_name, timeout_sec=5.0)
        assert pre["ok"] is True

        lock_resp = windows_service.send_pipe_request(
            {
                "verb": "ENTER_EXAM_LOCK",
                "ticket_proof": "test-ticket-123456",
                "agent_pid": os.getpid(),
                "session_id": "slot1:UAI001",
                "server_url": "http://127.0.0.1:8473",
            },
            pipe_name=pipe_name,
            timeout_sec=5.0,
        )
        assert lock_resp["ok"] is True

        allow_caller["value"] = False
        denied = windows_service.send_pipe_request({"verb": "RESTORE_ALL"}, pipe_name=pipe_name, timeout_sec=5.0)
        assert denied["ok"] is False

        allow_caller["value"] = True
        restored = windows_service.send_pipe_request({"verb": "RESTORE_ALL"}, pipe_name=pipe_name, timeout_sec=5.0)
        assert restored["ok"] is True
        assert [op for op, _ in ops] == ["preclean_services", "enter_exam_lock", "restore_all"]

        # Handler exception must still return a JSON error frame instead of closing pipe with 0 bytes
        coord.handle_request = lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("simulated timeout"))
        err_resp = windows_service.send_pipe_request({"verb": "GET_STATUS"}, pipe_name=pipe_name, timeout_sec=5.0)
        assert err_resp["ok"] is False
        assert "simulated timeout" in err_resp["error"]

        # _safe_run must swallow TimeoutExpired / OSError instead of crashing the pipe handler
        import subprocess as _sp
        orig_run = _sp.run
        try:
            _sp.run = lambda *a, **kw: (_ for _ in ()).throw(_sp.TimeoutExpired(cmd="powershell", timeout=5))
            windows_service.WindowsRecoveryCoordinator._safe_run(["powershell", "-Command", "Start-Sleep 9"], timeout=1.0)
        finally:
            _sp.run = orig_run
    finally:
        stop_ev.set()
        try:
            with open(pipe_name, "r+b", buffering=0):
                pass
        except OSError:
            pass
        srv_thread.join(timeout=3.0)
        assert not srv_thread.is_alive()


def test_student_portal_auth_invalid_token_returns_401_not_500(client):
    bad = client.get("/api/student/portal/exams", headers={"Authorization": "Bearer invalid.jwt.token"})
    assert bad.status_code == 401
    missing = client.get("/api/student/portal/exams")
    assert missing.status_code == 401


def test_web_shell_fullscreen_chrome_sync_and_exit_guard():
    import web_shell

    ws_src = (CLIENT_AGENT / "web_shell.py").read_text(encoding="utf-8")
    assert "FullScreenSupportEnabled" in ws_src
    assert "fullScreenRequested.connect" in ws_src
    assert "on_can_exit_exam" in ws_src
    assert "syncTitleBar" in ws_src
    assert "WM_NCHITTEST" in ws_src
    assert "WM_GETMINMAXINFO" in ws_src
    assert "--proxy-server" in ws_src
    assert "class _ExamQApplication(QApplication)" in ws_src
    assert "set_file_open_handler(None)" in ws_src
    assert "app.installEventFilter" not in ws_src

    filtered = web_shell.filter_chromium_argv(
        ["ExamProctor", "--proxy-server=http://evil:8080", "--ignore-certificate-errors", "--kiosk"]
    )
    assert filtered == ["ExamProctor", "--kiosk"]


def test_windows_restore_all_blocked_while_other_exam_pid_alive(tmp_path):
    ops = []
    coord = windows_service.WindowsRecoveryCoordinator(
        state_dir=tmp_path,
        system_executor=lambda op, payload: ops.append(op),
    )
    # Lock as parent/current PID (alive)
    res_lock = coord.handle_request(
        {
            "verb": "ENTER_EXAM_LOCK",
            "ticket_proof": "test-ticket-123456",
            "agent_pid": os.getpid(),
            "session_id": "slot1:UAI009",
            "server_url": "http://127.0.0.1:8473",
        },
        caller_pid=os.getpid(),
    )
    assert res_lock["ok"] is True

    # A different caller PID while exam process is alive must be denied
    other_pid = os.getpid() + 999999
    with patch.object(windows_service, "_is_process_alive", return_value=True):
        res_evil = coord.handle_request({"verb": "RESTORE_ALL"}, caller_pid=other_pid)
        assert res_evil["ok"] is False
        assert "active" in (res_evil.get("error") or "").lower()

    # The active exam PID itself may restore cleanly
    res_self = coord.handle_request({"verb": "RESTORE_ALL"}, caller_pid=os.getpid())
    assert res_self["ok"] is True
    assert ops == ["enter_exam_lock", "restore_all"]


def test_wix_license_rtf_ascii_safe_and_hklm_keypaths():
    if not (ROOT / "installer" / "windows").is_dir():
        pytest.skip("installer/windows not present")
    for rtf_name in ("License.rtf", "FacultyLicense.rtf"):
        lic_raw = (ROOT / "installer" / "windows" / rtf_name).read_bytes()
        assert b"\xe2\x80\x94" not in lic_raw  # no raw UTF-8 em-dash; must use RTF \emdash
        assert b"\\emdash" in lic_raw
        assert b"Program Files" in lic_raw
    ui_txt = (ROOT / "installer" / "windows" / "ExamProctorUI.wxs").read_text(encoding="utf-8")
    assert 'Id="ExamLicenseDlg"' in ui_txt and 'Id="PermissionsDlg"' in ui_txt
    assert 'Property="PERM_PROGRAM_FILES"' in ui_txt and 'Id="ExamFolderDlg"' in ui_txt
    assert 'DisableCondition=' in ui_txt and 'EnableCondition=' in ui_txt
    assert 'StartMenu' not in ui_txt and 'CREATE_STARTMENU_SHORTCUT' not in ui_txt
    for wxs_name in ("Product.wxs", "FacultyProduct.wxs"):
        txt = (ROOT / "installer" / "windows" / wxs_name).read_text(encoding="utf-8")
        assert 'Root="HKLM"' in txt
        assert 'RegistrySearch' in txt
        assert 'ARPNOMODIFY' in txt
        assert 'WixUIBannerBmp' in txt and 'WixUIDialogBmp' in txt
        assert 'StartMenu' not in txt and 'ProgramMenuFolder' not in txt
        assert 'WixUI_ErrorProgressText' in txt or 'INSTALLFOLDER' in txt


def test_ws_origin_allowed_and_viva_pause_cannot_bypass_exit():
    import main as backend_main

    class _FakeWS:
        def __init__(self, headers):
            self.headers = headers

    assert backend_main._is_ws_origin_allowed(_FakeWS({"origin": "http://127.0.0.1:51234", "host": "127.0.0.1:51234"})) is True
    assert backend_main._is_ws_origin_allowed(_FakeWS({"origin": "http://192.168.137.1:8473", "host": "192.168.137.1:8473"})) is True
    assert backend_main._is_ws_origin_allowed(_FakeWS({"origin": "https://evil-phish.example", "host": "127.0.0.1:8473"})) is False

    ws_src = (CLIENT_AGENT / "web_shell.py").read_text(encoding="utf-8")
    assert "_showing_offline_page" in ws_src
    assert "_transition_busy" in ws_src
    svc_src = (CLIENT_AGENT / "windows_service.py").read_text(encoding="utf-8")
    assert "k32_err.ConnectNamedPipe.argtypes" in svc_src
    ap_src = (CLIENT_AGENT / "app_main.py").read_text(encoding="utf-8")
    assert 'getattr(wd, "_is_paused", False)' in ap_src

    # Deterministic _LocalhostTcpBridge port keeps Chromium localStorage portal login persistent across restarts
    import web_shell

    b1 = web_shell._LocalhostTcpBridge("192.168.137.1", 8473, namespace="ExamProctor")
    try:
        port1 = b1.port
        assert 18473 <= port1 < 28473 + 16
    finally:
        b1.stop()
    b2 = web_shell._LocalhostTcpBridge("192.168.137.1", 8473, namespace="ExamProctor")
    try:
        assert b2.port == port1
    finally:
        b2.stop()

    pa_src = (CLIENT_AGENT / "proctor_agent.py").read_text(encoding="utf-8")
    assert "GetAncestor" in pa_src
    assert 'cls != "#32770"' in pa_src
    assert "already_fs" in pa_src


def test_anomaly_reason_broadcast_and_zero_point_shortcuts(client, v2_live_slot):
    import exam_service as exam_svc_mod

    # Ensure active student candidate exists cleanly
    plogin = client.post(
        "/api/student/portal-login",
        json={"identifier": "UAIV2STU002", "password": "pw-test"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert plogin.status_code == 200, plogin.text
    launch = client.post(
        "/api/student/portal/launch-exam",
        json={"slot_id": v2_live_slot["id"], "entry_password": "enter-v2"},
        headers={"Authorization": f"Bearer {plogin.json()['token']}", "User-Agent": EXAMPROCTOR_UA},
    )
    assert launch.status_code == 200, launch.text
    ticket = app_main.parse_examproctor_uri(launch.json()["launch_uri"]).ticket
    ex = client.post(
        "/api/agent/exchange-ticket",
        json={"ticket": ticket, "vm_hint": ""},
        headers={"User-Agent": "ExamProctor-Agent/2.0"},
    )
    assert ex.status_code == 200, ex.text
    boot = client.post(
        "/api/student/bootstrap-login",
        json={"bootstrap_token": ex.json()["kiosk_bootstrap_token"], "fingerprint": "fp-anom-reason"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert boot.status_code == 200, boot.text
    stoken = boot.json()["token"]
    sheaders = {"Authorization": f"Bearer {stoken}", "User-Agent": EXAMPROCTOR_UA}
    start_res = client.post("/api/student/start", json={}, headers=sheaders)
    assert start_res.status_code == 200, start_res.text

    sent_ws = []
    orig_send_student = exam_svc_mod.hub.send_student

    def _capture_send(slot_id, roll, msg_type, **payload):
        sent_ws.append((msg_type, payload))
        return orig_send_student(slot_id, roll, msg_type, **payload)

    with patch.object(exam_svc_mod.hub, "send_student", side_effect=_capture_send):
        # 0-point blocked shortcuts must NOT add violation points
        for ev, det in (
            ("COPY_BLOCKED", "Copying question paper content is prohibited during the exam."),
            ("PASTE_BLOCKED", "Pasting external content is disabled."),
            ("KEYBOARD_TRAP_BLOCKED", "Windows key blocked"),
        ):
            r0 = client.post("/api/student/telemetry", json={"event_type": ev, "details": {"detail": det}}, headers=sheaders)
            assert r0.status_code == 200, r0.text
            assert r0.json()["points_added"] == 0
            assert r0.json()["violation_points"] == 0

        # Camera turned off / blocked must count +2 pts and send explicit reason in violation_update
        cam_detail = "Webcam video track ended or camera was disconnected during exam"
        r_cam = client.post(
            "/api/student/telemetry",
            json={"event_type": "CAMERA_BLOCKED", "details": {"detail": cam_detail}},
            headers=sheaders,
        )
        assert r_cam.status_code == 200, r_cam.text
        rj = r_cam.json()
        assert rj["points_added"] == 2
        assert rj["violation_points"] == 2
        assert rj["event_type"] == "CAMERA_BLOCKED"
        assert "disconnected" in rj["reason"].lower()

        updates = [p for m, p in sent_ws if m == "violation_update"]
        assert any(
            u.get("anomaly_type") == "CAMERA_BLOCKED"
            and u.get("points_added") == 2
            and "disconnected" in (u.get("reason") or "").lower()
            for u in updates
        )

    app_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentApp.jsx").read_text(encoding="utf-8")
    assert "anomalyAlerts" in app_src
    assert "top: 66" in app_src and "right: 20" in app_src
    assert "bottom: 42" in app_src and "left: 56" in app_src

    # Verify Faculty Portal chrome sync, Student Portal password token refresh, & desktop key filter
    fbp_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "FacultyBrowserPortal.jsx").read_text(encoding="utf-8")
    assert "bgCss: ''" in fbp_src
    ws_src = (CLIENT_AGENT / "web_shell.py").read_text(encoding="utf-8")
    assert '"Ctrl+S"' not in ws_src and "Qt.Key.Key_S," not in ws_src
    assert 'if sys.platform == "darwin":\n                exam_specs.extend(["Ctrl+H", "Ctrl+M"])' in ws_src
    assert "JavascriptCanAccessClipboard" in ws_src
    assert "SetCurrentProcessExplicitAppUserModelID" in ws_src
    sv_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    assert "keepCurrentModel={true}" in sv_src
    assert "question={activeQ}" in sv_src

    # Verify Student Portal password change issues fresh portal token
    cp_res = client.post(
        "/api/student/portal/change-password",
        json={"current_password": "pw-test", "new_password": "pw-updated-123"},
        headers={"Authorization": f"Bearer {plogin.json()['token']}", "User-Agent": EXAMPROCTOR_UA},
    )
    assert cp_res.status_code == 200, cp_res.text
    fresh_tok = cp_res.json().get("token")
    assert fresh_tok
    exams_after = client.get(
        "/api/student/portal/exams",
        headers={"Authorization": f"Bearer {fresh_tok}", "User-Agent": EXAMPROCTOR_UA},
    )
    assert exams_after.status_code == 200, exams_after.text
    # Restore test user password for idempotency
    cp_restore = client.post(
        "/api/student/portal/change-password",
        json={"current_password": "pw-updated-123", "new_password": "pw-test"},
        headers={"Authorization": f"Bearer {fresh_tok}", "User-Agent": EXAMPROCTOR_UA},
    )
    assert cp_restore.status_code == 200, cp_restore.text


def test_session_epoch_eviction_macos_pkg_priority_and_student_validation(client, fac, v2_live_slot, tmp_path):
    """Verify session_epoch instant eviction, empty full_name guard, macOS .pkg download priority, & Mac build parity."""
    # 1. Faculty directory empty full_name validation (HTTP 400)
    bad_stu = client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": "UAIEMPTY001", "full_name": "   ", "year": "4th Year"},
    )
    assert bad_stu.status_code == 400

    # 2. session_epoch increment & instant eviction via /api/agent/heartbeat
    slot_id = v2_live_slot["id"]
    roll = "UAIV2STU002"
    plog = client.post(
        "/api/student/portal-login",
        json={"identifier": roll, "password": "pw-test"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert plog.status_code == 200, plog.text
    ptok = plog.json()["token"]

    launch1 = client.post(
        "/api/student/portal/launch-exam",
        json={"slot_id": slot_id, "entry_password": "enter-v2"},
        headers={"Authorization": f"Bearer {ptok}", "User-Agent": EXAMPROCTOR_UA},
    )
    assert launch1.status_code == 200, launch1.text
    ex1 = client.post(
        "/api/agent/exchange-ticket",
        json={"ticket": launch1.json()["ticket"], "vm_hint": ""},
    )
    assert ex1.status_code == 200, ex1.text
    ex1j = ex1.json()
    epoch1 = int(ex1j.get("session_epoch") or 0)
    assert epoch1 >= 1

    # Second launch (e.g., reset-session or competing workstation takeover) increments epoch
    launch2 = client.post(
        "/api/student/portal/launch-exam",
        json={"slot_id": slot_id, "entry_password": "enter-v2"},
        headers={"Authorization": f"Bearer {ptok}", "User-Agent": EXAMPROCTOR_UA},
    )
    assert launch2.status_code == 200, launch2.text
    ex2 = client.post(
        "/api/agent/exchange-ticket",
        json={"ticket": launch2.json()["ticket"], "vm_hint": ""},
    )
    assert ex2.status_code == 200, ex2.text
    epoch2 = int(ex2.json().get("session_epoch") or 0)
    assert epoch2 > epoch1

    hb_stale = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": slot_id,
            "roll_number": roll,
            "agent_key": ex1j["agent_key"],
            "info": {"session_epoch": epoch1},
        },
    )
    assert hb_stale.status_code == 200, hb_stale.text
    assert hb_stale.json()["command"] == "exit"
    assert hb_stale.json()["finished"] is True

    # 3. Student & Faculty macOS download endpoints support ?arch=arm64 and ?arch=x86_64 and prefer .pkg for students
    import main as main_mod
    fake_release = tmp_path / "release-assets"
    fake_release.mkdir(parents=True, exist_ok=True)
    (fake_release / "ExamProctor-2.0.0-arm64.pkg").write_bytes(b"pkg-arm")
    (fake_release / "ExamProctor-2.0.0-x86_64.pkg").write_bytes(b"pkg-x64")
    (fake_release / "ExamProctor-2.0.0-arm64.dmg").write_bytes(b"dmg-arm")
    (fake_release / "ExamProctorFaculty-2.0.0-x86_64.dmg").write_bytes(b"fac-x64")
    with patch.object(main_mod, "PROJECT_ROOT", tmp_path / "app_root"):
        dl_mac = client.get("/api/kiosk/installer/macos")
        dl_mac_x64 = client.get("/api/kiosk/installer/macos?arch=x86_64")
        dl_fac_x64 = client.get("/api/kiosk/installer/faculty-macos?arch=x86_64")
    assert dl_mac.status_code == 200
    assert dl_mac.headers.get("content-disposition", "").endswith('.pkg"')
    assert dl_mac_x64.status_code == 200
    assert "x86_64.pkg" in dl_mac_x64.headers.get("content-disposition", "")
    assert dl_fac_x64.status_code == 200
    assert "x86_64.dmg" in dl_fac_x64.headers.get("content-disposition", "")

    # 4. Verify macOS Student + Faculty build, dual-arch CI matrix, & runtime parity files
    mac_script = (ROOT / "scripts" / "build_macos_installer.sh").read_text(encoding="utf-8")
    assert "ExamProctor Faculty.app" in mac_script
    assert "Contents/Helpers/daemon" in mac_script
    assert "component-student.plist" in mac_script and "component-faculty.plist" in mac_script
    assert "entitlements.plist" in mac_script
    assert "--noinclude-data-files" in mac_script
    ci_p = ROOT / ".github" / "workflows" / "ci.yml"
    if ci_p.is_file():
        ci_src = ci_p.read_text(encoding="utf-8")
        assert "macos-15-intel" in ci_src
    if (ROOT / "installer").is_dir():
        assert (ROOT / "installer" / "macos" / "entitlements.plist").is_file()
        assert (ROOT / "installer" / "macos" / "component-student.plist").is_file()
        assert (ROOT / "installer" / "macos" / "component-faculty.plist").is_file()
        assert (ROOT / "installer" / "macos" / "scripts" / "faculty-postinstall").is_file()

    ws_src = (CLIENT_AGENT / "web_shell.py").read_text(encoding="utf-8")
    assert "import ctypes" in ws_src
    assert "--use-mock-keychain" in ws_src
    assert "--disable-direct-composition" in ws_src and "--disable-direct-composition-video-overlays" in ws_src
    assert "--disable-background-timer-throttling" in ws_src
    assert "SetThreadExecutionState" in ws_src and "_has_only_basic_display_adapter" in ws_src
    assert "SetProcessMitigationPolicy" in ws_src and "_on_render_process_terminated" in ws_src
    assert "min(avail.height()," in ws_src
    assert "QEvent.Type.FileOpen" in ws_src
    assert "_enter_ephemeral_exam_profile" in ws_src
    assert "examproctor secondary display lock" in (CLIENT_AGENT / "proctor_agent_posix.py").read_text(encoding="utf-8").lower()
    assert "proc_pidpath" in (CLIENT_AGENT / "posix_daemon.py").read_text(encoding="utf-8")
    bld_ps = (ROOT / "scripts" / "build_windows_nuitka.ps1").read_text(encoding="utf-8")
    assert '$Version = "1.0.0"' in bld_ps
    if (ROOT / "installer").is_dir():
        pwxs = (ROOT / "installer" / "windows" / "Product.wxs").read_text(encoding="utf-8")
        assert "CloseQtWebEngineProc" in pwxs and 'AllowDowngrades="yes"' in pwxs
    spd = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
    assert "Edit Profile Photo / Password" not in spd
    assert "backdropDismissHandlers" in spd
    stu_app = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentApp.jsx").read_text(encoding="utf-8")
    assert "Return to Student Portal" not in stu_app
    up_src = (ROOT / "frontend" / "src" / "hooks" / "useProctoring.js").read_text(encoding="utf-8")
    assert "blurIncidentReported" in up_src
    pa_src = (CLIENT_AGENT / "proctor_agent.py").read_text(encoding="utf-8")
    assert "Chrome_RenderWidgetHostHWND" in pa_src
    assert "ActivationChange" in ws_src
    wsvc = (CLIENT_AGENT / "windows_service.py").read_text(encoding="utf-8")
    assert "PrecisionTouchPad" in wsvc and "touchpad_lock_backup.json" in wsvc
    assert "TurnOffMultitaskingGestures" in wsvc and "DisabledHotkeys" in wsvc
    assert "_close_open_explorer_windows" in pa_src and "LockSetForegroundWindow(1)" in pa_src


def test_false_positive_anomaly_safeguards(client, fac):
    """Verify server cooldowns, cross-source focus/monitor dedup, pause protection, and BYOD agent safeguards."""
    import exam_service as es
    import main as main_mod

    for ev_name in ("AUDIO_BLOCKED", "UNAUTHORIZED_APP_KILLED", "INPUT_MONITORING_REVOKED", "EXTENDED_MONITOR_ADDED", "EXTENDED_MONITOR_REMOVED"):
        assert ev_name in es.EVENT_RULES
        assert es.EVENT_RULES[ev_name][1] == 0

    svc = es.ExamService() if hasattr(es, "ExamService") else None
    assert svc is not None
    # Verify frontend + client agent safeguards exist cleanly
    kfs = (ROOT / "frontend" / "src" / "utils" / "kioskFullscreen.js").read_text(encoding="utf-8")
    assert "isNativeKioskFs" in kfs and "isKioskLocked" in kfs
    sv_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentView.jsx").read_text(encoding="utf-8")
    sm_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentMCQView.jsx").read_text(encoding="utf-8")
    assert "enabled: state.status === 'ACTIVE' && !state.is_locked && !state.is_paused" in sv_src
    assert "enabled: state.status === 'ACTIVE' && !state.is_locked && !state.is_paused" in sm_src
    wsvc = (CLIENT_AGENT / "windows_service.py").read_text(encoding="utf-8")
    assert "S-1-12-1-" in wsvc and "_oem_non_remote" in wsvc
    pa_src = (CLIENT_AGENT / "proctor_agent.py").read_text(encoding="utf-8")
    assert "DwmGetWindowAttribute" in pa_src and "QueryDisplayConfig" in pa_src and "_reported_bt_audio_devs" in pa_src

    # Verify runtime backend focus dedup + cooldown + is_paused zero-point protection
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": "2026FP01", "full_name": "FP Student", "year": "4th Year", "password": "fp-pw"},
    ).status_code in (200, 201)
    s_resp = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_title": "False Positive Safeguard Exam",
            "subject_name": "Systems",
            "subject_code": "CS301",
            "faculty_in_charge": "Dr. Audit",
            "duration_mins": 45,
            "exam_type": "CODING",
            "allowed_languages": ["python"],
            "entry_password": "fp-entry",
            "finish_password": "fp-finish",
            "viva_password": "fp-viva",
            "assistant_password": "fp-assist",
            "max_violations": 10,
            "auto_lock": False,
        },
    )
    assert s_resp.status_code in (200, 201), s_resp.text
    slot_id = s_resp.json()["slot"]["id"]
    enr = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/enroll",
        headers=fac,
        json={"candidates": [{"roll_number": "2026FP01", "full_name": "FP Student", "assigned_set": "SET-A"}]},
    )
    assert enr.status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200
    plog = client.post("/api/student/portal-login", json={"identifier": "2026FP01", "password": "fp-pw"}, headers={"User-Agent": EXAMPROCTOR_UA})
    assert plog.status_code == 200, plog.text
    launch = client.post(
        "/api/student/portal/launch-exam",
        json={"slot_id": slot_id, "entry_password": "fp-entry"},
        headers={"Authorization": f"Bearer {plog.json()['token']}", "User-Agent": EXAMPROCTOR_UA},
    )
    assert launch.status_code == 200, launch.text
    ticket = app_main.parse_examproctor_uri(launch.json()["launch_uri"]).ticket
    ex = client.post("/api/agent/exchange-ticket", json={"ticket": ticket, "vm_hint": ""}, headers={"User-Agent": "ExamProctor-Agent/2.0"})
    assert ex.status_code == 200, ex.text
    boot = client.post("/api/student/bootstrap-login", json={"bootstrap_token": ex.json()["kiosk_bootstrap_token"], "fingerprint": "fp-safeguard"}, headers={"User-Agent": EXAMPROCTOR_UA})
    assert boot.status_code == 200, boot.text
    hdr = {"Authorization": f"Bearer {boot.json()['token']}", "User-Agent": EXAMPROCTOR_UA}
    assert client.post("/api/student/start", json={}, headers=hdr).status_code == 200

    slot_obj = main_mod.service.get_slot(slot_id, use_cache=False)
    cand_obj = main_mod.service.get_candidate(slot_id, "2026FP01", fresh=True)
    # 1. Cross-source focus blur + foreground app changed within 8s charges ONCE (+1 or +2), never stacked
    r1 = main_mod.service.log_event(slot_obj, cand_obj, "WINDOW_BLUR", {"detail": "focus lost"}, source="BROWSER")
    assert r1["points_added"] == 1
    r2 = main_mod.service.log_event(slot_obj, cand_obj, "FOREGROUND_APP_CHANGED", {"detail": "overlay", "process": "custom.exe"}, source="AGENT")
    assert r2["points_added"] == 0
    # 2. Repeated CAMERA_BLOCKED within cooldown does not stack points
    c1 = main_mod.service.log_event(slot_obj, cand_obj, "CAMERA_BLOCKED", {"detail": "blocked 1"}, source="BROWSER")
    c2 = main_mod.service.log_event(slot_obj, cand_obj, "CAMERA_BLOCKED", {"detail": "blocked 2"}, source="BROWSER")
    assert c1["points_added"] == 2 and c2.get("throttled") is True
    # 3. auto_lock=False respects policy even when client sends force_lock=True below/at threshold
    fl = client.post("/api/student/telemetry", headers=hdr, json={"event_type": "LOCKDOWN_THRESHOLD_EXCEEDED", "details": {"detail": "test", "strikes": 5, "force_lock": True}})
    assert fl.status_code == 200 and fl.json()["is_locked"] is False
    # 4. Paused candidate never receives violation points or anomaly escalation
    main_mod.service._update_candidate(slot_id, "2026FP01", {"is_paused": True})
    paused_cand = main_mod.service.get_candidate(slot_id, "2026FP01", fresh=True)
    p1 = main_mod.service.log_event(slot_obj, paused_cand, "MULTIPLE_FACES", {"detail": "viva faculty beside student"}, source="BROWSER")
    assert p1["points_added"] == 0 and p1["severity"] == "INFO"


def test_daemon_kill_prohibited_pids_and_explorer_recovery(tmp_path, monkeypatch):
    import windows_service as ws_mod

    assert "KILL_PROHIBITED_PIDS" in ws_mod.ALLOWED_VERBS
    assert "explorer.exe" in ws_mod._PROTECTED_SYSTEM_EXES
    assert "examproctor.exe" in ws_mod._PROTECTED_SYSTEM_EXES

    coord = ws_mod.WindowsRecoveryCoordinator(
        state_dir=tmp_path,
        system_executor=lambda op, payload: None,
    )
    coord.handle_request(
        {"verb": "ENTER_EXAM_LOCK", "ticket_proof": "proof-kill-1234", "agent_pid": os.getpid()},
        caller_pid=os.getpid(),
    )
    bad = coord.handle_request({"verb": "KILL_PROHIBITED_PIDS", "pids": [12345]}, caller_pid=999999)
    assert bad["ok"] is False

    seen_pids = []
    monkeypatch.setattr(
        coord,
        "_kill_prohibited_pids",
        staticmethod(lambda raw, caller_pid=0: (seen_pids.extend(raw) or [12345], [])),
    )
    ok = coord.handle_request({"verb": "KILL_PROHIBITED_PIDS", "pids": [12345]}, caller_pid=os.getpid())
    assert ok["ok"] is True
    assert seen_pids == [12345]

    svc_src = (CLIENT_AGENT / "windows_service.py").read_text(encoding="utf-8")
    assert "_spawn_explorer_in_console_session" in svc_src
    ap_src = (CLIENT_AGENT / "app_main.py").read_text(encoding="utf-8")
    assert ap_src.count("_ensure_explorer_running(wait_before_spawn_s=1.8)") >= 3


def test_pre_exam_cleanup_kills_visible_apps_and_escalates(monkeypatch):
    import proctor_agent as pa

    wd = object.__new__(pa.Watchdog)
    wd._exam_pid = 0
    wd._svc_kill_times = {}
    wd._worker_threads = []
    wd._initial_cleanup_done = False
    wd._is_sanitized = False

    monkeypatch.setattr(wd, "_stop_remote_services", lambda *_a, **_k: None)
    monkeypatch.setattr(pa, "kill_task_manager", lambda: True)
    monkeypatch.setattr(pa, "hide_taskbar_global", lambda: None)
    monkeypatch.setattr(wd, "_close_open_explorer_windows", lambda: None)
    monkeypatch.setattr(wd, "_scan_window_titles", lambda: None)
    monkeypatch.setattr(wd, "_is_verified_system_exe", lambda pid, low: False)

    pass_num = {"n": 0}
    def _fake_snap():
        pass_num["n"] += 1
        if pass_num["n"] == 1:
            return [
                (501, 4, "chatgpt classic.exe"),
                (502, 4, "solvent.exe"),
                (503, 4, "explorer.exe"),
            ]
        return [(503, 4, "explorer.exe")]

    monkeypatch.setattr(wd, "_process_snapshot", _fake_snap)
    monkeypatch.setattr(wd, "_visible_window_pids", lambda: {502, 503})
    killed_user = []
    escalated = []
    monkeypatch.setattr(
        wd,
        "_kill_tree",
        lambda pid, procs, image_name="": (False if pid == 501 else (killed_user.append(pid) or True)),
    )
    monkeypatch.setattr(
        wd,
        "_daemon_kill_pids",
        lambda pids: (escalated.extend(pids) or set(pids)),
    )

    wd._initial_cleanup()
    assert 502 in killed_user
    assert 501 in escalated
    assert 503 not in killed_user and 503 not in escalated
    assert wd._initial_cleanup_done is True
    assert wd._is_sanitized is True


def test_touchpad_tap_keys_and_snapshot_ordering_and_explorer_session_restart():
    import proctor_agent as pa
    import windows_service as ws_mod

    for required in (
        "ThreeFingerTapEnabled",
        "FourFingerTapEnabled",
        "ThreeFingerTapAction",
        "FourFingerTapAction",
        "AllowEdgeSwipe",
    ):
        assert required in ws_mod._PRECISION_TOUCHPAD_KEYS

    pa_src = (CLIENT_AGENT / "proctor_agent.py").read_text(encoding="utf-8")
    init_section = pa_src.split("def __init__(", 1)[1].split("def _speak_text(", 1)[0]
    assert "snapshot_touchpad_gestures()" in init_section
    assert "disable_touchpad_gestures()" not in init_section

    start_section = pa_src.split("def start(self) -> None:", 1)[1].split("targets = [", 1)[0]
    assert "disable_touchpad_gestures()" in start_section

    svc_src = (CLIENT_AGENT / "windows_service.py").read_text(encoding="utf-8")
    assert "_enable_token_privileges" in svc_src
    assert "_candidate_console_sessions" in svc_src
    assert "_restart_explorer_in_console_session" in svc_src
    assert "SeAssignPrimaryTokenPrivilege" in svc_src

    ap_src = (CLIENT_AGENT / "app_main.py").read_text(encoding="utf-8")
    assert "ShellExecuteW" in ap_src
    assert "ProcessIdToSessionId" in ap_src


def test_publish_results_and_student_transcript_flow(client, fac):
    """Verify marks/transcripts remain redacted until Faculty publishes them, then serve transcript + HTML export."""
    # 1. Create a DRAFT MCQ slot (fast deterministic submission + auto-evaluation)
    create_res = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIRESULTSTEST01",
            "exam_title": "Data Structures Transcript Exam",
            "subject_code": "CS201",
            "subject_name": "Data Structures",
            "faculty_in_charge": "Dr. Test Faculty",
            "exam_type": "MCQ",
            "duration_mins": 60,
            "num_sets": 1,
            "require_agent": False,
            "entry_password": "enter-tr",
            "viva_password": "viva-tr",
            "finish_password": "finish-tr",
        },
    )
    assert create_res.status_code == 200, create_res.text
    slot_id = create_res.json().get("id") or create_res.json()["slot"]["id"]

    # Publishing a DRAFT slot must fail with 400
    draft_pub = client.post(
        f"/api/faculty/slots/{slot_id}/publish-results",
        headers=fac,
        json={"published": True},
    )
    assert draft_pub.status_code == 400

    # Add a question set with 1 MCQ question
    paper_res = client.put(
        f"/api/faculty/slots/{slot_id}/papers/SET_A",
        headers=fac,
        json={
            "title": "Set A",
            "sync_all_sets": False,
            "questions": [
                {
                    "id": "q1",
                    "prompt": "What is O(1) lookup structure?",
                    "options": [
                        {"id": "A", "text": "LinkedList"},
                        {"id": "B", "text": "HashMap"},
                        {"id": "C", "text": "BinaryTree"},
                        {"id": "D", "text": "Stack"},
                    ],
                    "correct_option": "B",
                    "marks": 10,
                }
            ],
        },
    )
    assert paper_res.status_code == 200, paper_res.text

    # Enroll student & launch slot
    roll = "UAITRANSCRIPT01"
    stu_reg = client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": roll, "full_name": "Aarav Transcript", "year": "2nd Year", "password": "pw-tr"},
    )
    assert stu_reg.status_code == 200, stu_reg.text
    enr = client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "Aarav Transcript"},
    )
    assert enr.status_code == 200, enr.text
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200

    # Student signs in to Portal, starts exam, submits MCQ, faculty grades
    plog = client.post(
        "/api/student/portal-login",
        json={"identifier": roll, "password": "pw-tr"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert plog.status_code == 200, plog.text
    pheaders = {"Authorization": f"Bearer {plog.json()['token']}", "User-Agent": EXAMPROCTOR_UA}

    # Student cannot publish results
    unauth_pub = client.post(
        f"/api/faculty/slots/{slot_id}/publish-results",
        headers=pheaders,
        json={"published": True},
    )
    assert unauth_pub.status_code in (401, 403)

    # Publishing while exam slot is still LAUNCHED (accessible to students) must fail with 400
    live_pub = client.post(
        f"/api/faculty/slots/{slot_id}/publish-results",
        headers=fac,
        json={"published": True},
    )
    assert live_pub.status_code == 400

    slog = client.post(
        "/api/student/login",
        json={"roll_number": roll, "password": "pw-tr", "exam_lab_id": "UAIRESULTSTEST01", "entry_password": "enter-tr"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert slog.status_code == 200, slog.text
    sheaders = {"Authorization": f"Bearer {slog.json()['token']}", "User-Agent": EXAMPROCTOR_UA}
    assert client.post("/api/student/start", headers=sheaders, json={"vm_hint": ""}).status_code == 200
    assert client.post(
        "/api/student/mcq/response",
        headers=sheaders,
        json={"question_id": "q1", "selected_option": "B", "marked_review": False},
    ).status_code == 200
    sub_res = client.post("/api/student/mcq/submit", headers=sheaders, json={"password": "finish-tr"})
    assert sub_res.status_code == 200, sub_res.text

    # Faculty enters marks & concludes exam
    grade_res = client.put(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/marks",
        headers=fac,
        json={"faculty_marks": 9.5, "faculty_remarks": "Strong algorithmic explanation."},
    )
    assert grade_res.status_code == 200, grade_res.text
    assert client.post(f"/api/faculty/slots/{slot_id}/complete", headers=fac).status_code == 200

    # BEFORE publishing: Portal must redact scores/marks and deny transcript endpoints (403)
    pre_exams = client.get("/api/student/portal/exams", headers=pheaders)
    assert pre_exams.status_code == 200
    pre_entry = next(e for e in pre_exams.json()["completed"] if e["slot_id"] == slot_id)
    assert pre_entry["results_published"] is False
    assert pre_entry["submission"]["score"] is None
    assert pre_entry["submission"]["faculty_marks"] is None
    assert pre_entry["submission"]["faculty_remarks"] == ""
    assert pre_entry["submission"]["transcript_available"] is False
    assert client.get(f"/api/student/portal/exams/{slot_id}/transcript", headers=pheaders).status_code == 403
    assert client.get(f"/api/student/portal/exams/{slot_id}/transcript/download", headers=pheaders).status_code == 403

    # AFTER publishing: Portal exposes marks and serves official JSON + downloadable HTML transcript
    pub_res = client.post(
        f"/api/faculty/slots/{slot_id}/publish-results",
        headers=fac,
        json={"published": True},
    )
    assert pub_res.status_code == 200, pub_res.text
    assert pub_res.json()["results_published"] is True

    post_exams = client.get("/api/student/portal/exams", headers=pheaders)
    assert post_exams.status_code == 200
    post_entry = next(e for e in post_exams.json()["completed"] if e["slot_id"] == slot_id)
    assert post_entry["results_published"] is True
    assert post_entry["submission"]["faculty_marks"] == 9.5
    assert post_entry["submission"]["faculty_remarks"] == "Strong algorithmic explanation."
    assert post_entry["submission"]["transcript_available"] is True

    tr_res = client.get(f"/api/student/portal/exams/{slot_id}/transcript", headers=pheaders)
    assert tr_res.status_code == 200, tr_res.text
    tr_json = tr_res.json()
    assert tr_json["student"]["roll_number"] == roll
    assert tr_json["examination"]["exam_lab_id"] == "UAIRESULTSTEST01"
    assert tr_json["result"]["final_marks"] == 9.5
    assert tr_json["result"]["auto_score"] == 10.0
    assert tr_json["result"]["faculty_remarks"] == "Strong algorithmic explanation."
    assert len(tr_json["result"]["mcq_breakdown"]) == 1
    assert tr_json["result"]["mcq_breakdown"][0]["selected_option"] == "B"
    assert tr_json["result"]["mcq_breakdown"][0]["is_correct"] is True
    assert "enter-tr" not in json.dumps(tr_json)
    assert "finish-tr" not in json.dumps(tr_json)

    dl_res = client.get(f"/api/student/portal/exams/{slot_id}/transcript/download", headers=pheaders)
    assert dl_res.status_code == 200
    assert "text/html" in (dl_res.headers.get("content-type") or "")
    assert "Transcript_" in (dl_res.headers.get("content-disposition") or "")
    assert "Data Structures Transcript Exam" in dl_res.text
    assert "Strong algorithmic explanation." in dl_res.text
    assert "Submitted MCQ Responses" in dl_res.text

    # Unpublishing hides marks and re-blocks transcript access
    unpub_res = client.post(
        f"/api/faculty/slots/{slot_id}/publish-results",
        headers=fac,
        json={"published": False},
    )
    assert unpub_res.status_code == 200
    assert unpub_res.json()["results_published"] is False
    recheck = client.get(f"/api/student/portal/exams/{slot_id}", headers=pheaders).json()
    assert recheck["results_published"] is False
    assert recheck["submission"]["faculty_marks"] is None
    assert client.get(f"/api/student/portal/exams/{slot_id}/transcript", headers=pheaders).status_code == 403

    # Re-opening a published completed exam automatically unpublishes results while live again
    assert client.post(
        f"/api/faculty/slots/{slot_id}/publish-results",
        headers=fac,
        json={"published": True},
    ).status_code == 200
    reopen_res = client.post(f"/api/faculty/slots/{slot_id}/reopen", headers=fac)
    assert reopen_res.status_code == 200, reopen_res.text
    assert reopen_res.json().get("results_published") is False
    assert client.get(f"/api/student/portal/exams/{slot_id}/transcript", headers=pheaders).status_code == 403
    assert client.post(
        f"/api/faculty/slots/{slot_id}/publish-results",
        headers=fac,
        json={"published": True},
    ).status_code == 400
    assert client.post(f"/api/faculty/slots/{slot_id}/complete", headers=fac).status_code == 200

    # Verify Frontend UI wiring & Chrome download auth fix
    rt_src = (ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "slot" / "ResultsTab.jsx").read_text(encoding="utf-8")
    assert "publishResults" in rt_src and "Publish Marks & Transcripts" in rt_src
    assert "slot.status !== 'COMPLETED'" in rt_src
    api_src = (ROOT / "frontend" / "src" / "services" / "api.js").read_text(encoding="utf-8")
    assert "kind === 'portal'" in api_src and "tokens.portal()" in api_src
    assert "downloadNativeInstallerUrl" in api_src
    spd_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
    assert "portalTranscript" in spd_src and "downloadPortalTranscript" in spd_src and "View Transcript" in spd_src
    assert "handleInstallerDownload" in spd_src
    assert "submitted_files" in spd_src and "mcq_breakdown" in spd_src


def test_lab_transcript_includes_submitted_code_and_manual_marks(client, fac):
    """LAB submissions without automated test cases must still expose submitted source files & manual faculty marks."""
    create_res = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAILABTR01",
            "exam_title": "C Lab Manual Marks Exam",
            "subject_code": "CS105",
            "subject_name": "C Programming Lab",
            "faculty_in_charge": "Dr. C Faculty",
            "exam_type": "LAB",
            "duration_mins": 60,
            "num_sets": 1,
            "require_agent": False,
            "entry_password": "enter-labtr",
            "viva_password": "viva-labtr",
            "finish_password": "finish-labtr",
        },
    )
    assert create_res.status_code == 200, create_res.text
    slot_id = create_res.json().get("id") or create_res.json()["slot"]["id"]
    assert client.put(
        f"/api/faculty/slots/{slot_id}/papers/SET_A",
        headers=fac,
        json={
            "title": "Set A",
            "description": "Write a program to compute factorial.",
            "files": [{"file_path": "main.c", "file_content": "#include <stdio.h>\nint main(){return 0;}"}],
            "test_cases": [],
        },
    ).status_code == 200
    roll = "UAILABCODE01"
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": roll, "full_name": "Lab Code Student", "year": "1st Year", "password": "pw-labtr"},
    ).status_code == 200
    assert client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "Lab Code Student"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200

    slog = client.post(
        "/api/student/login",
        json={"roll_number": roll, "password": "pw-labtr", "exam_lab_id": "UAILABTR01", "entry_password": "enter-labtr"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert slog.status_code == 200, slog.text
    sheaders = {"Authorization": f"Bearer {slog.json()['token']}", "User-Agent": EXAMPROCTOR_UA}
    assert client.post("/api/student/start", headers=sheaders, json={"vm_hint": ""}).status_code == 200
    student_c = '#include <stdio.h>\nint main(void) { printf("RESULT=120\\n"); return 0; }\n'
    assert client.post(
        "/api/student/submit",
        headers=sheaders,
        json={"password": "finish-labtr", "files": [{"file_path": "main.c", "file_content": student_c}]},
    ).status_code == 200

    assert client.put(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/marks",
        headers=fac,
        json={"faculty_marks": 34.0, "faculty_remarks": "Clean recursive solution."},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/complete", headers=fac).status_code == 200
    assert client.post(
        f"/api/faculty/slots/{slot_id}/publish-results",
        headers=fac,
        json={"published": True},
    ).status_code == 200

    plog = client.post(
        "/api/student/portal-login",
        json={"identifier": roll, "password": "pw-labtr"},
        headers={"User-Agent": EXAMPROCTOR_UA},
    )
    assert plog.status_code == 200, plog.text
    pheaders = {"Authorization": f"Bearer {plog.json()['token']}", "User-Agent": EXAMPROCTOR_UA}

    tr_res = client.get(f"/api/student/portal/exams/{slot_id}/transcript", headers=pheaders)
    assert tr_res.status_code == 200, tr_res.text
    tr_json = tr_res.json()
    assert tr_json["result"]["final_marks"] == 34.0
    assert tr_json["result"]["grade"] == "Manual"
    assert tr_json["result"]["result_status"] == "GRADED"
    assert any(
        f["file_path"] == "main.c" and "RESULT=120" in f["content"]
        for f in tr_json["result"]["submitted_files"]
    )

    dl_res = client.get(f"/api/student/portal/exams/{slot_id}/transcript/download", headers=pheaders)
    assert dl_res.status_code == 200
    assert "Submitted Student Code" in dl_res.text
    assert "main.c" in dl_res.text
    assert "RESULT=120" in dl_res.text
    assert "Manual Only / 34" in dl_res.text
    assert "Manual Scale" in dl_res.text


def test_watchdog_init_fields_and_loopback_bridge_save_guard(tmp_path, monkeypatch):
    """Verify Watchdog.__init__ initializes lock/touchpad flags and save_server_url skips ephemeral 127.0.0.1 bridge URLs."""
    import proctor_agent as pa

    wd = pa.Watchdog(app_main.DEFAULT_SERVER_URL, "slot-init", "UAI2026INIT", "key-1", state_dir=str(tmp_path))
    assert wd._has_announced_lock is False
    assert wd._touchpad_disabled is False
    assert wd._camera_proctoring_enabled is True

    prefs = tmp_path / "prefs.json"
    monkeypatch.setattr(app_main, "_default_prefs_path", lambda role="student": prefs)
    app_main.save_server_url("http://127.0.0.1:54321")
    assert not prefs.exists(), "Ephemeral _LocalhostTcpBridge 127.0.0.1 address must not overwrite prefs.json"
    app_main.save_server_url("http://10.0.11.155:8473/")
    assert json.loads(prefs.read_text(encoding="utf-8"))["server_url"] == "http://10.0.11.155:8473"


def test_kiosk_srcdoc_and_html_css_js_combined_workflow(client, fac):
    """Verify web_shell permits about:srcdoc for <iframe srcDoc> and backend supports combined HTML+CSS+JS slots & SVG artifact sync."""
    import web_shell
    from tests.conftest import auth, student_login

    # 1. Native desktop shell allows about:srcdoc and about:blank
    assert web_shell.is_url_allowed("about:srcdoc", "http://10.0.11.155:8473") is True
    assert web_shell.is_url_allowed("about:blank", "http://10.0.11.155:8473") is True
    assert web_shell.is_url_allowed("https://evil.example.com/", "http://10.0.11.155:8473") is False

    # 2. Combined HTML + CSS + JS slot + SVG artifact refresh
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "WEB-STACK-TEST",
            "exam_title": "HTML CSS JS Combined App",
            "faculty_in_charge": "Dr. Web",
            "target_year": "2nd Year",
            "entry_password": "web-enter",
            "viva_password": "web-viva",
            "finish_password": "web-finish",
            "duration_mins": 45,
            "allowed_languages": ["html", "css", "javascript"],
            "require_agent": False,
            "auto_enroll": False,
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    slot = r_slot.json()["slot"]
    assert set(slot["allowed_languages"]) == {"html", "css", "javascript"}

    assert client.post(
        f"/api/faculty/slots/{slot['id']}/candidates",
        headers=fac,
        json={"roll_number": "2026WEB01", "full_name": "Web Dev Student", "password": "pw1"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot['id']}/launch", headers=fac).status_code == 200

    hdr_stu = auth(student_login(client, slot["exam_lab_id"], "2026WEB01", "pw1", entry="web-enter"))
    assert client.post("/api/student/start", headers=hdr_stu).status_code == 200

    svg_v1 = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10" fill="red"/></svg>'
    assert client.put(
        "/api/student/files",
        headers=hdr_stu,
        json={"files": [
            {"file_path": "index.html", "file_content": '<!DOCTYPE html><html><head><link rel="stylesheet" href="css/style.css"><script defer src="js/app.js"></script></head><body><h1 id="t">Hi</h1><img src="assets/dot.svg"></body></html>'},
            {"file_path": "css/style.css", "file_content": "h1 { color: #2563eb; }"},
            {"file_path": "js/app.js", "file_content": "document.getElementById('t').textContent = 'Updated'; console.log('ready');"},
            {"file_path": "assets/dot.svg", "file_content": svg_v1},
        ]},
    ).status_code == 200

    art1 = client.get("/api/student/artifacts/assets/dot.svg", headers=hdr_stu)
    assert art1.status_code == 200
    assert b"red" in art1.content

    # Updating SVG in drafts must be reflected immediately in artifacts endpoint (no stale disk cache)
    svg_v2 = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10" fill="green"/></svg>'
    assert client.put(
        "/api/student/files",
        headers=hdr_stu,
        json={"files": [{"file_path": "assets/dot.svg", "file_content": svg_v2}]},
    ).status_code == 200
    art2 = client.get("/api/student/artifacts/assets/dot.svg", headers=hdr_stu)
    assert art2.status_code == 200
    assert b"green" in art2.content








