"""Regression tests for macOS AppKit kiosk lockdown, menu-bar/traffic-light/minimize suppression, TCC lock-not-expel, and Qt shell transitions."""

import importlib
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "client_agent"))

import proctor_agent_posix as px  # noqa: E402


def test_macos_top_bar_pointer_and_layer_visibility():
    # Menu-bar / Quit / Window area up to x=259 is blocked during locked exam
    assert px.mac_top_bar_pointer_action(1, 200.0, 20.0, 0.0, 0.0, browser_fg=True)[0] == "block_click"
    # Exam IDE Run/Submit buttons remain clickable outside menu trigger strip
    assert px.mac_top_bar_pointer_action(1, 800.0, 22.0, 0.0, 0.0, browser_fg=True)[0] == "allow"

    src_px = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    assert "layer_val.value not in (0, 3, 24, 25, 1000)" in src_px
    assert "effective_fg = fg_now or bool(self.is_enforcing())" in src_px
    assert "killall WindowManager" not in src_px.split("def _mac_reload_trackpad_and_dock")[1].split("def _apply_posix_dock_restore")[0]


def test_macos_tcc_revoke_locks_without_expelling_or_terminating(client, fac, tmp_path):
    # 1. Watchdog must lock in-app via telemetry (`force_lock=True`) instead of calling `_terminate_kiosk_browser`
    src_px = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    tcc_block = src_px.split("def watchdog_loop")[1].split("detect_virtual_camera_status")[0]
    assert "_terminate_kiosk_browser" not in tcc_block
    assert '"ACCESSIBILITY_REVOKED"' in tcc_block
    assert '"INPUT_MONITORING_REVOKED"' in tcc_block
    assert "force_lock=True" in tcc_block

    # 2. Backend heartbeat on ACCESSIBILITY_REVOKED / MAC_SWITCH_LIMIT_LOCK sets command='locked' & finished=False (keeps session ACTIVE)
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAIMACTCC01",
            "exam_title": "Mac Lock Not Expel Test",
            "subject_code": "CS301",
            "subject_name": "OS Lab",
            "faculty_in_charge": "Dr. Mac",
            "duration_mins": 60,
            "num_sets": 1,
            "require_agent": True,
            "auto_lock": True,
            "max_violations": 10,
            "entry_password": "enter-mactcc",
            "viva_password": "viva-mactcc",
            "finish_password": "finish-mactcc",
        },
    )
    assert r_slot.status_code == 200
    sid = r_slot.json()["slot"]["id"]
    roll = "UAIMACTCC_S1"
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": roll, "full_name": "Mac Student", "year": "2nd Year", "password": "pw-mac"},
    ).status_code == 200
    assert client.post(
        f"/api/faculty/slots/{sid}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "Mac Student"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200

    ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
    from security import agent_key as make_agent_key

    a_key = make_agent_key(sid, roll)

    slog = client.post(
        "/api/student/login",
        json={"roll_number": roll, "password": "pw-mac", "exam_lab_id": "UAIMACTCC01", "entry_password": "enter-mactcc"},
        headers={"User-Agent": ua},
    )
    assert slog.status_code == 200
    assert client.post(
        "/api/agent/heartbeat",
        json={"slot_id": sid, "roll_number": roll, "agent_key": a_key, "info": {"hostname": "MacBook", "platform": "macos"}, "events": []},
    ).status_code == 200
    shdr = {"Authorization": f"Bearer {slog.json()['token']}", "User-Agent": ua}
    assert client.post("/api/student/start", headers=shdr, json={"vm_hint": ""}).status_code == 200

    hb = client.post(
        "/api/agent/heartbeat",
        json={
            "slot_id": sid,
            "roll_number": roll,
            "agent_key": a_key,
            "info": {"hostname": "MacBook", "platform": "macos"},
            "events": [
                {
                    "event_type": "INPUT_MONITORING_REVOKED",
                    "details": {"detail": "Revoked", "force_lock": True, "lock_reason": "Input monitoring revoked"},
                }
            ],
        },
    )
    assert hb.status_code == 200, hb.text
    hb_json = hb.json()
    assert hb_json["command"] == "locked"
    assert hb_json["is_locked"] is True
    assert hb_json["finished"] is False
    assert hb_json["status"] == "ACTIVE"


def test_web_shell_macos_kiosk_flags_appkit_and_transition(tmp_path):
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert "--overscroll-history-navigation=0" in ws_src
    assert "setPresentationOptions:" in ws_src
    assert "(1 << 1) | (1 << 3) | (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7) | (1 << 8)" in ws_src
    assert "NavigationTypeBackForward" in ws_src
    assert "_sync_mac_menubar" in ws_src
    assert "set_quit_guard" in ws_src

    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
        import PySide6.QtWidgets  # noqa: F401
    except Exception:
        pytest.skip("PySide6 / QtWebEngine not installed in this Python environment")

    script = f"""
import os, sys, threading, http.server, socketserver, faulthandler
sys.path.insert(0, {repr(str(ROOT / "client_agent"))})
os.environ["EXAMPROCTOR_DEV_NO_DAEMON"] = "1"
from PySide6.QtCore import QEvent, QTimer, QUrl
import web_shell

class _Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<html><body>Exam</body></html>")
    def log_message(self, *a):
        pass

class _Srv(http.server.HTTPServer):
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name = "127.0.0.1"
        self.server_port = self.server_address[1]

def _abort():
    os._exit(99)

wd = threading.Timer(15.0, _abort)
wd.daemon = True
wd.start()

srv = _Srv(("127.0.0.1", 0), _Ok)
threading.Thread(target=srv.serve_forever, daemon=True).start()
results = {{}}

try:
    app, _ = web_shell._ensure_qapp("ExamProctor")
    flags_env = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if sys.platform == "darwin":
        assert "--overscroll-history-navigation=0" in flags_env

    t = QTimer()
    step = {{"n": 0}}
    def _tick():
        wins = app.topLevelWidgets()
        win = next((w for w in wins if hasattr(w, "set_kiosk_locked")), None)
        if not win:
            return
        step["n"] += 1
        if step["n"] == 1:
            win.set_kiosk_locked(True)
            results["locked"] = win.is_kiosk_locked()
            results["titlebar_hidden_when_locked"] = not win._titlebar.isVisible()
            win.request_minimize()
            results["not_minimized_when_locked"] = not win.isMinimized()
            win.close()
            results["still_alive_after_close_when_locked"] = win.is_kiosk_locked()
            qev = QEvent(QEvent.Type.Quit)
            app.event(qev)
            results["quit_blocked"] = not qev.isAccepted()
            win.set_kiosk_locked(False)
            results["unlocked"] = not win.is_kiosk_locked()
            results["titlebar_restored"] = win._titlebar.isVisible()
        elif step["n"] >= 2:
            t.stop()
            win._allow_exit = True
            win.close()
            app.quit()
            QTimer.singleShot(150, lambda: app.exit(0))

    t.timeout.connect(_tick)
    t.start(200)
    QTimer.singleShot(8000, lambda: app.exit(0))
    rc = web_shell.launch_kiosk_shell(
        f"http://127.0.0.1:{{srv.server_address[1]}}/",
        kiosk_locked=False,
        app_role="student",
    )
    assert rc == 0, f"rc={{rc}}"
    assert results.get("locked") is True
    assert results.get("titlebar_hidden_when_locked") is True
    assert results.get("not_minimized_when_locked") is True
    assert results.get("still_alive_after_close_when_locked") is True
    assert results.get("quit_blocked") is True
    assert results.get("unlocked") is True
    assert results.get("titlebar_restored") is True
finally:
    wd.cancel()
    try:
        srv.shutdown()
        srv.server_close()
    except Exception:
        pass
sys.stdout.flush()
sys.stderr.flush()
os._exit(0)
"""
    env = dict(os.environ)
    for var in ("QTWEBENGINEPROCESS_PATH", "QTWEBENGINE_RESOURCES_PATH", "QTWEBENGINE_LOCALES_PATH"):
        env.pop(var, None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["EXAMPROCTOR_SOFTWARE_GPU"] = "1"
    env["PYTHONFAULTHANDLER"] = "1"
    out_file = tmp_path / "kiosk_out.txt"
    err_file = tmp_path / "kiosk_err.txt"
    with out_file.open("w", encoding="utf-8") as fout, err_file.open("w", encoding="utf-8") as ferr:
        proc = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=fout,
            stderr=ferr,
            timeout=30,
        )
    assert proc.returncode == 0, (
        f"macOS/Qt kiosk transition failed rc={proc.returncode}:\n"
        f"STDOUT:{out_file.read_text(encoding='utf-8', errors='replace')[-800:]}\n"
        f"STDERR:{err_file.read_text(encoding='utf-8', errors='replace')[-800:]}"
    )
