"""
Unit tests for Phase 1 headless logging (`logging_setup.py`), hardened embedded
QtWebEngine shell (`web_shell.py`), and process-kill safety upgrades.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIENT_AGENT_DIR = ROOT / "client_agent"
if str(CLIENT_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(CLIENT_AGENT_DIR))

import logging_setup  # noqa: E402
import web_shell  # noqa: E402
import proctor_agent  # noqa: E402
import proctor_agent_posix  # noqa: E402


def test_tee_stream_handles_none_stdio_safely(tmp_path):
    logger = logging.getLogger("examproctor.test_none_stdio")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    log_file = tmp_path / "headless.log"
    handler = logging.FileHandler(log_file, encoding="utf-8")
    logger.addHandler(handler)
    try:
        stream = logging_setup._TeeStream(None, logger, logging.INFO)
        assert stream.isatty() is False
        assert stream.writable() is True
        stream.write("First line without console\nSecond ")
        stream.writelines(["line\n", "no newline"])
        stream.flush()
    finally:
        handler.close()
        logger.removeHandler(handler)

    text = log_file.read_text(encoding="utf-8")
    assert "First line without console" in text
    assert "Second line" in text
    assert "no newline" in text


def test_resolve_log_dir_and_env_scrubbing(monkeypatch):
    monkeypatch.setenv("QTWEBENGINE_REMOTE_DEBUGGING", "9222")
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-web-security")
    logging_setup.scrub_runtime_env()
    assert "QTWEBENGINE_REMOTE_DEBUGGING" not in os.environ
    assert "QTWEBENGINE_CHROMIUM_FLAGS" not in os.environ

    resolved = logging_setup.resolve_log_dir("ExamProctor")
    assert resolved.exists() and resolved.is_dir()


def test_web_shell_argv_filtering_and_url_allowlist():
    cleaned = web_shell.filter_chromium_argv(
        [
            "ExamProctor.exe",
            "--remote-debugging-port=9222",
            "--remote-debugging-port",
            "9223",
            "--load-extension=/tmp/evil",
            "--disable-web-security",
            "--server",
            "https://exam.example.edu",
        ]
    )
    assert cleaned == ["ExamProctor.exe", "--server", "https://exam.example.edu"]

    origin = "https://exam.example.edu:8443"
    assert web_shell.is_url_allowed("https://exam.example.edu:8443/student", origin) is True
    assert web_shell.is_url_allowed("wss://exam.example.edu:8443/ws/student", origin) is True
    assert web_shell.is_url_allowed("blob:https://exam.example.edu:8443/1234", origin) is True
    assert web_shell.is_url_allowed("data:image/png;base64,AAAA", origin) is True
    assert web_shell.is_url_allowed("about:blank", origin) is True

    # Loopback aliases match cleanly
    assert web_shell.is_url_allowed("http://127.0.0.1:8080/api/health", "http://localhost:8080") is True
    assert web_shell.is_url_allowed("http://localhost:8080/", "http://127.0.0.1:8080") is True

    # External internet & dangerous schemes must be blocked
    assert web_shell.is_url_allowed("https://chatgpt.com/", origin) is False
    assert web_shell.is_url_allowed("https://google.com/search?q=bst", origin) is False
    assert web_shell.is_url_allowed("file:///etc/passwd", origin) is False
    assert web_shell.is_url_allowed("chrome://settings", origin) is False
    assert web_shell.is_url_allowed("devtools://devtools/bundled/inspector.html", origin) is False
    assert web_shell.is_url_allowed("javascript:alert(1)", origin) is False


def test_verify_webengine_resources_checks_subprocess_and_pak(tmp_path, monkeypatch):
    for var in ("QTWEBENGINEPROCESS_PATH", "QTWEBENGINE_RESOURCES_PATH", "QTWEBENGINE_LOCALES_PATH"):
        monkeypatch.delenv(var, raising=False)
    ok_missing, missing = web_shell.verify_webengine_resources([tmp_path])
    assert ok_missing is False
    assert len(missing) == 3

    proc_name = (
        "QtWebEngineProcess.exe"
        if os.name == "nt"
        else "QtWebEngineProcess.app"
        if sys.platform == "darwin"
        else "QtWebEngineProcess"
    )
    (tmp_path / proc_name).write_text("", encoding="utf-8")
    (tmp_path / "icudtl.dat").write_text("", encoding="utf-8")
    (tmp_path / "qtwebengine_resources.pak").write_text("", encoding="utf-8")
    ok_present, missing_after = web_shell.verify_webengine_resources([tmp_path])
    assert ok_present is True
    assert missing_after == []


def test_web_shell_source_enforces_three_mandatory_upgrades():
    src = (CLIENT_AGENT_DIR / "web_shell.py").read_text(encoding="utf-8")
    assert "class AgentHookBridge(QObject)" in src
    assert "threading.Thread" in src and "_start_detached_watchdog" in src
    assert "class MultiMonitorCurtainManager(QObject)" in src
    assert "screenAdded.connect" in src and "screenRemoved.connect" in src
    assert "NoPersistentCookies" in src and "NoCache" in src
    assert "class HardenedExamPage(QWebEnginePage)" in src
    assert "def createWindow" in src and "return None" in src


def test_process_kill_safety_and_mac_input_monitoring():
    for critical in ("csrss.exe", "lsass.exe", "winlogon.exe", "services.exe", "svchost.exe", "examproctor.exe"):
        assert critical in proctor_agent.SYSTEM_PROTECTED_PROCESSES
        assert proctor_agent.is_blacklisted_process(critical) is False

    # Never invoke blanket `taskkill /F /IM` inside _kill_tree
    kill_tree_src = (CLIENT_AGENT_DIR / "proctor_agent.py").read_text(encoding="utf-8")
    assert '_ancestor_pids' in kill_tree_src
    fn_start = kill_tree_src.index("def _kill_tree(")
    fn_end = kill_tree_src.index("def _stop_remote_services(", fn_start)
    kill_tree_body = kill_tree_src[fn_start:fn_end]
    assert '"/IM"' not in kill_tree_body

    # Ancestor PIDs cannot be killed via _kill_tree
    fake_procs = [(10, 1, "init.exe"), (os.getpid(), 10, "python.exe")]
    assert proctor_agent.Watchdog._kill_tree(10, fake_procs) is False
    assert proctor_agent.Watchdog._kill_tree(os.getpid(), fake_procs) is False

    # POSIX compositor & ExamProctor bundle protection
    for p_crit in ("xorg", "xwayland", "gnome-shell", "mutter", "kwin_x11", "kwin_wayland", "polkitd", "examproctor"):
        assert p_crit in proctor_agent_posix.PROTECTED
    assert "in.universalai.examproctor" in proctor_agent_posix._MAC_ALLOWED_REGULAR_BUNDLES
    assert callable(getattr(proctor_agent_posix.MacEventTap, "input_monitoring_trusted", None))


def test_lan_bridge_detection_and_url_normalization():
    import app_main
    import socket, socketserver, threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class _FastHTTPServer(HTTPServer):
        def server_bind(self):
            socketserver.TCPServer.server_bind(self)
            self.server_name = "127.0.0.1"
            self.server_port = self.server_address[1]

    assert app_main._normalize_server_url("192.168.137.1:8080") == "http://192.168.137.1:8080"
    assert app_main._normalize_server_url("localhost:8080/") == "http://localhost:8080"
    assert app_main._normalize_server_url("exam.university.edu") == "https://exam.university.edu"

    assert web_shell._should_bridge_lan_http("http://localhost:8080") is None
    assert web_shell._should_bridge_lan_http("http://127.0.0.1:8080") is None
    assert web_shell._should_bridge_lan_http("https://192.168.137.1:8443") is None
    assert web_shell._should_bridge_lan_http("http://192.168.137.1:8080") == ("192.168.137.1", 8080)

    class _OkHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"BRIDGE_OK")

        def log_message(self, *args):
            pass

    srv = _FastHTTPServer(("127.0.0.1", 0), _OkHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    bridge = web_shell._LocalhostTcpBridge("127.0.0.1", srv.server_address[1])
    try:
        import urllib.request

        with urllib.request.urlopen(f"http://127.0.0.1:{bridge.port}/", timeout=5) as r:
            assert r.status == 200
            assert r.read() == b"BRIDGE_OK"
    finally:
        bridge.stop()
        srv.shutdown()
        srv.server_close()


def test_offline_html_and_prefs_pytest_isolation():
    import app_main

    ws_src = (CLIENT_AGENT_DIR / "web_shell.py").read_text(encoding="utf-8")
    assert "_expecting_offline_html_load" in ws_src
    assert 'parsed_nav.scheme.lower() == "data"' in ws_src
    assert "Change Server" not in ws_src
    assert "changeServerUrl" not in ws_src
    assert "prompt_server_url_dialog" not in ws_src

    p_stu = app_main._default_prefs_path("student")
    p_fac = app_main._default_prefs_path("faculty")
    assert "examproctor_pytest_prefs" in str(p_stu)
    assert "examproctor_pytest_prefs" in str(p_fac)
    assert p_stu != p_fac


def test_web_shell_avoids_global_app_event_filter_and_survives_hover_dynamic_props(tmp_path):
    """Regression test for macOS EXC_BAD_ACCESS (PySide::getWrapperForQObject during Hover/DynamicPropertyChange)."""
    ws_src = (CLIENT_AGENT_DIR / "web_shell.py").read_text(encoding="utf-8")
    assert "app.installEventFilter" not in ws_src
    assert "class _ExamQApplication(QApplication)" in ws_src
    assert "def _configure_shortcut_guards(" in ws_src
    assert "def _sync_page_actions(" in ws_src
    assert "class _HardenedWebView(QWebEngineView)" in ws_src
    assert 'platformName() or "").lower() == "cocoa"' in ws_src

    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except Exception:
        return  # PySide6-WebEngine not installed in minimal backend-only venv

    import subprocess

    script = f"""
import faulthandler, http.server, os, socketserver, sys, threading
sys.path.insert(0, {repr(str(CLIENT_AGENT_DIR))})
import web_shell
from PySide6.QtCore import QDynamicPropertyChangeEvent, QEvent, QPointF, QTimer
from PySide6.QtGui import QHoverEvent

class _Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<html><body><h1>Portal OK</h1></body></html>")
    def log_message(self, *args):
        pass

class _FastHTTPServer(http.server.HTTPServer):
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name = "127.0.0.1"
        self.server_port = self.server_address[1]

def _watchdog_abort():
    sys.stderr.write("SMOKE_WATCHDOG_TIMEOUT: Qt event loop did not exit cleanly\\n")
    sys.stderr.flush()
    faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
    os._exit(99)

wd = threading.Timer(18.0, _watchdog_abort)
wd.daemon = True
wd.start()

srv = _FastHTTPServer(("127.0.0.1", 0), _Ok)
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    app, _ = web_shell._ensure_qapp("ExamProctor")
    probe_state = {{"ticks": 0}}
    probe_timer = QTimer()

    def _drive_probe():
        wins = app.topLevelWidgets()
        if not wins:
            return
        probe_state["ticks"] += 1
        if probe_state["ticks"] == 1:
            for w in wins:
                app.sendEvent(
                    w,
                    QHoverEvent(QEvent.Type.HoverMove, QPointF(10, 10), QPointF(10, 10), QPointF(5, 5)),
                )
        elif probe_state["ticks"] == 2:
            for w in wins:
                app.sendEvent(w, QDynamicPropertyChangeEvent(b"_probe_prop"))
        else:
            probe_timer.stop()
            for w in list(app.topLevelWidgets()):
                try:
                    w.close()
                except Exception:
                    pass
            app.quit()
            QTimer.singleShot(250, lambda: app.exit(0))

    probe_timer.timeout.connect(_drive_probe)
    probe_timer.start(200)
    QTimer.singleShot(8000, lambda: app.exit(0))
    rc = web_shell.launch_kiosk_shell(
        f"http://127.0.0.1:{{srv.server_address[1]}}/",
        kiosk_locked=False,
        app_role="student",
    )
    assert rc == 0, f"Unexpected rc={{rc}}"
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
    out_file = tmp_path / "smoke_out.txt"
    err_file = tmp_path / "smoke_err.txt"
    with out_file.open("w", encoding="utf-8") as fout, err_file.open("w", encoding="utf-8") as ferr:
        proc = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=fout,
            stderr=ferr,
            timeout=30,
        )
    stdout_txt = out_file.read_text(encoding="utf-8", errors="replace")
    stderr_txt = err_file.read_text(encoding="utf-8", errors="replace")
    assert proc.returncode == 0, f"QtWebEngine smoke subprocess failed rc={proc.returncode}:\nSTDOUT:{stdout_txt[-800:]}\nSTDERR:{stderr_txt[-800:]}"


def test_nvidia_gpu_hardening_and_portal_safety(tmp_path, monkeypatch):
    """Verify QtWebEngine GPU init ordering, TTL software_gpu.flag, NVIDIA service protection, and frontend safety."""
    ws_src = (CLIENT_AGENT_DIR / "web_shell.py").read_text(encoding="utf-8")
    qapp_idx = ws_src.index("_ensure_qapp(app_display_name)")
    we_idx = ws_src.index("from PySide6.QtWebEngineCore import")
    assert qapp_idx < we_idx, "_ensure_qapp() must set QTWEBENGINE_CHROMIUM_FLAGS before importing QtWebEngineCore"
    assert '"--disable-features=CalculateNativeWinOcclusion,Vulkan"' in ws_src
    assert 'os.environ.setdefault("QT_OPENGL", "software")' in ws_src
    assert 'os.environ.setdefault("QSG_RHI_BACKEND", "software")' in ws_src
    assert "Qt.Modifier.ALT | Qt.Key.Key_Z" in ws_src
    assert "Qt.Modifier.ALT | Qt.Key.Key_R" in ws_src

    app_src = (CLIENT_AGENT_DIR / "app_main.py").read_text(encoding="utf-8")
    assert "--hardware-gpu" in app_src
    assert "build_ico_from_image_bytes(img_bytes, icon_dest, app_title=title)" in app_src

    # TTL expiration on software_gpu.flag
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("EXAMPROCTOR_SOFTWARE_GPU", raising=False)
    monkeypatch.delenv("EXAMPROCTOR_HARDWARE_GPU", raising=False)
    flag_path = web_shell._software_gpu_flag_path("ExamProctor Faculty")
    assert "examproctorfaculty" in str(flag_path).lower()
    web_shell._write_software_gpu_flag("ExamProctor Faculty", "test_gpu_crash", ["nvspcap64.dll"])
    assert web_shell._is_software_gpu_active("ExamProctor Faculty") is True
    # Expired flag auto-clears
    flag_path.write_text('{"ts": 1000, "reason": "stale"}', encoding="utf-8")
    assert web_shell._is_software_gpu_active("ExamProctor Faculty") is False
    assert not flag_path.exists()

    # NVIDIA display driver containers stay protected on Windows agent & service
    ws_svc_src = (CLIENT_AGENT_DIR / "windows_service.py").read_text(encoding="utf-8")
    for nv_exe in ("nvcontainer.exe", "nvdisplay.container.exe"):
        assert nv_exe in proctor_agent.SYSTEM_PROTECTED_PROCESSES
        assert f'"{nv_exe}"' in ws_svc_src
        assert proctor_agent.is_blacklisted_process(nv_exe) is False
    if os.name == "nt":
        import windows_service

        assert "nvcontainer.exe" in windows_service._PROTECTED_SYSTEM_EXES
        assert "nvdisplay.container.exe" in windows_service._PROTECTED_SYSTEM_EXES
    assert "nvidia share.exe" in proctor_agent.Watchdog._BACKGROUND_HELPER_SKIP_IF_INVISIBLE
    assert "nvidia broadcast.exe" in proctor_agent.BLACKLIST_PROCESSES

    # Frontend GPU/PDF/Overlay safety checks
    fe = ROOT / "frontend" / "src"
    if fe.is_dir():
        webcam_src = (fe / "components" / "Student" / "WebcamCapture.jsx").read_text(encoding="utf-8")
        assert "ImageCapture" in webcam_src
        assert "zIndex: -100" not in webcam_src
        drawer_src = (fe / "components" / "Faculty" / "CandidateDrawer.jsx").read_text(encoding="utf-8")
        assert "Base64PdfFrame" in drawer_src
        assert 'sandbox=""' not in drawer_src
        fac_view = (fe / "components" / "Faculty" / "FacultyView.jsx").read_text(encoding="utf-8")
        assert "<ErrorBoundary>" in fac_view
        api_js = (fe / "services" / "api.js").read_text(encoding="utf-8")
        assert "WEBGL_lose_context" in api_js



