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


def test_default_maximized_startup_and_password_eye_toggles():
    """Verify unlocked desktop portals open maximized by default and all password change fields have Eye/EyeOff toggles."""
    ws_src = (CLIENT_AGENT_DIR / "web_shell.py").read_text(encoding="utf-8")
    win_mode_fn = ws_src.split("def _apply_window_mode")[1].split("def _handle_exam_finished")[0]
    else_part = win_mode_fn.split("\n                else:\n")[1]
    assert "self.showMaximized()" in else_part
    assert "is_startup = not getattr(self, \"_initial_window_shown\", False)" in else_part
    assert "want_maximized = True if (is_startup or restored_max is None) else bool(restored_max)" in else_part
    assert "self._titlebar.set_maximized(self.isMaximized())" in else_part
    assert else_part.index("self._apply_macos_kiosk_appkit()") < else_part.index("self.showMaximized()")

    fe = ROOT / "frontend" / "src"
    if fe.is_dir():
        stu_portal = (fe / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
        assert "setPwVis" in stu_portal
        assert "stu-portal-pw-toggle" in stu_portal
        pw_change_block = stu_portal.split("Change Account Password")[1].split("Update Password")[0]
        assert "pwVis[key]" in pw_change_block
        assert "<EyeOff" in pw_change_block and "<Eye " in pw_change_block

        fac_portal = (fe / "components" / "Faculty" / "FacultyBrowserPortal.jsx").read_text(encoding="utf-8")
        assert "setPwVis" in fac_portal
        fac_pw_block = fac_portal.split("onSubmit={handlePasswordChange}")[1].split("Update Faculty Password")[0]
        assert "pwVis[key]" in fac_pw_block
        assert "<EyeOff" in fac_pw_block and "<Eye " in fac_pw_block

        settings_src = (fe / "components" / "Faculty" / "pages" / "SettingsPage.jsx").read_text(encoding="utf-8")
        sec_block = settings_src.split("function Security")[1].split("function Preferences")[0]
        assert "pwVis[key]" in sec_block
        assert "f-pw-toggle" in sec_block
        assert "<EyeOff" in sec_block and "<Eye " in sec_block


def test_native_os_windowing_bounds_macos_space_guard_and_responsive_ui():
    """Verify Option A native OS window frame, 480px min bounds, macOS Space exit guard, and half-screen CSS/JSX."""
    ws_src = (CLIENT_AGENT_DIR / "web_shell.py").read_text(encoding="utf-8")
    win_mode_fn = ws_src.split("def _apply_window_mode")[1].split("def _handle_exam_finished")[0]
    locked_part = win_mode_fn.split("\n                else:\n")[0]
    else_part = win_mode_fn.split("\n                else:\n")[1]

    # Option A: unlocked portals use native OS window chrome (no FramelessWindowHint) & half-screen-friendly min width <= 480
    assert "FramelessWindowHint" not in else_part
    assert "Qt.WindowType.WindowTitleHint" in else_part
    assert "min(480, avail.width() - 40)" in else_part
    assert "min_w, min_h = 480, 420" in else_part and "self.setMinimumSize(min_w, min_h)" in else_part
    assert "self._titlebar.setVisible(False)" in else_part
    assert "self._refresh_webengine_surface_and_focus()" in locked_part
    assert "self._refresh_webengine_surface_and_focus()" in else_part

    # macOS Space exit guard defers AppKit lock until Space exit completes & enables FullScreenPrimary in unlocked mode
    assert "self._is_macos_in_fullscreen_space()" in locked_part
    assert "self._pending_mac_space_kiosk = True" in locked_part
    assert "self._finish_macos_kiosk_lock_after_space_exit" in ws_src
    appkit_fn = ws_src.split("def _apply_macos_kiosk_appkit")[1].split("def _ensure_mac_kiosk_timer")[0]
    assert "(saved_coll | (1 << 7)) & ~(1 << 9)" in appkit_fn
    assert "| 0xF" in appkit_fn

    # nativeEvent yields to native Windows Aero Snap when window is not frameless
    native_fn = ws_src.split("def nativeEvent")[1].split("def _hex_to_colorref")[0]
    assert "Qt.WindowType.FramelessWindowHint" in native_fn

    # Stage 2 responsive half-screen UI + moved React status badges
    fe = ROOT / "frontend" / "src"
    if fe.is_dir():
        fac_css = (fe / "styles" / "faculty.css").read_text(encoding="utf-8")
        assert "@media (max-width: 900px)" in fac_css
        assert "@media (max-width: 780px)" in fac_css
        assert "@media (max-width: 660px)" in fac_css
        assert ".f-topbar" in fac_css
        assert ".f-menu-btn" in fac_css

        stu_css = (fe / "styles" / "student.css").read_text(encoding="utf-8")
        assert "@media (max-width: 900px)" in stu_css
        assert "@media (max-width: 760px)" in stu_css
        assert ".stu-conn-pill" in stu_css

        fac_view = (fe / "components" / "Faculty" / "FacultyView.jsx").read_text(encoding="utf-8")
        assert "f-topbar" in fac_view and "f-conn-pill" in fac_view
        sim_src = (fe / "components" / "Faculty" / "pages" / "slot" / "SimilarityTab.jsx").read_text(encoding="utf-8")
        assert "renderSideBySide: wideDiff" in sim_src
        stu_portal = (fe / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
        assert "stu-conn-pill" in stu_portal
        fac_portal = (fe / "components" / "Faculty" / "FacultyBrowserPortal.jsx").read_text(encoding="utf-8")
        assert "stu-conn-pill" in fac_portal


def test_macos_space_guard_defers_kiosk_until_fullscreen_exits(tmp_path):
    """Verify the async macOS Space-transition guard both via logic contract and optional live Qt runtime."""
    import pytest
    import subprocess

    ws_src = (CLIENT_AGENT_DIR / "web_shell.py").read_text(encoding="utf-8")
    space_guard_fn = ws_src.split("def _finish_macos_kiosk_lock_after_space_exit")[1].split("def _refresh_webengine_surface_and_focus")[0]
    assert "if sys.platform != \"darwin\" or not self._kiosk_locked:" in space_guard_fn
    assert "self._pending_mac_space_kiosk = False" in space_guard_fn
    assert "if self._is_macos_in_fullscreen_space() and attempt < 60:" in space_guard_fn
    assert "QTimer.singleShot(80," in space_guard_fn
    assert "self._apply_window_mode(skip_mac_space_toggle=True)" in space_guard_fn

    change_fn = ws_src.split("def changeEvent")[1].split("def nativeEvent")[0]
    assert 'getattr(self, "_pending_mac_space_kiosk", False)' in change_fn
    assert "self._finish_macos_kiosk_lock_after_space_exit(0)" in change_fn

    reassert_fn = ws_src.split("def _reassert_mac_kiosk_now")[1].split("def _ensure_mac_kiosk_timer")[0]
    assert 'if getattr(self, "_pending_mac_space_kiosk", False):' in reassert_fn

    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except Exception:
        return

    script = f"""
import os, sys, threading, http.server, socketserver
sys.path.insert(0, {repr(str(CLIENT_AGENT_DIR))})
os.environ["EXAMPROCTOR_DEV_NO_DAEMON"] = "1"
from PySide6.QtCore import QTimer
import web_shell

class _Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<html><body>Portal</body></html>")
    def log_message(self, *a):
        pass

class _Srv(http.server.HTTPServer):
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name = "127.0.0.1"
        self.server_port = self.server_address[1]

srv = _Srv(("127.0.0.1", 0), _Ok)
threading.Thread(target=srv.serve_forever, daemon=True).start()
app, _ = web_shell._ensure_qapp("ExamProctor")

# Simulate darwin runtime behavior on Windows/Linux CI so _apply_window_mode exercises the guard path
orig_platform = sys.platform
results = {{}}
t = QTimer()
state = {{"step": 0, "in_space": True, "exit_calls": 0}}

def _tick():
    wins = app.topLevelWidgets()
    win = next((w for w in wins if hasattr(w, "set_kiosk_locked")), None)
    if not win:
        return
    state["step"] += 1
    if state["step"] == 1:
        results["faculty_like_min_w"] = win.minimumWidth()
        sys.platform = "darwin"
        win._is_macos_in_fullscreen_space = lambda: state["in_space"]
        def _fake_exit():
            state["exit_calls"] += 1
        win._exit_macos_native_fullscreen = _fake_exit
        win._apply_macos_kiosk_appkit = lambda: None
        win._sync_mac_notch_margin = lambda: None
        win.set_kiosk_locked(True)
        results["deferred_pending"] = bool(getattr(win, "_pending_mac_space_kiosk", False))
        results["exit_called"] = state["exit_calls"]
        results["not_frameless_while_animating"] = not bool(win.windowFlags() & win.windowFlags().FramelessWindowHint)
        # Clear simulated macOS fullscreen Space on next cycle
        state["in_space"] = False
        win._finish_macos_kiosk_lock_after_space_exit(1)
        results["cleared_after_exit"] = not bool(getattr(win, "_pending_mac_space_kiosk", False))
        results["locked_after_exit"] = win.is_kiosk_locked()
    elif state["step"] >= 2:
        t.stop()
        sys.platform = orig_platform
        win._kiosk_locked = False
        win._controls_locked = False
        win._allow_exit = True
        win.close()
        app.quit()
        QTimer.singleShot(100, lambda: app.exit(0))

t.timeout.connect(_tick)
t.start(150)
QTimer.singleShot(8000, lambda: app.exit(0))
web_shell.launch_kiosk_shell(f"http://127.0.0.1:{{srv.server_address[1]}}/", kiosk_locked=False, app_role="student")
sys.platform = orig_platform
try:
    srv.shutdown()
    srv.server_close()
except Exception:
    pass
assert results.get("faculty_like_min_w", 9999) <= 480, results
assert results.get("deferred_pending") is True, results
assert results.get("exit_called") == 1, results
assert results.get("not_frameless_while_animating") is True, results
assert results.get("cleared_after_exit") is True, results
assert results.get("locked_after_exit") is True, results
sys.stdout.flush()
os._exit(0)
"""
    env = dict(os.environ)
    for var in ("QTWEBENGINEPROCESS_PATH", "QTWEBENGINE_RESOURCES_PATH", "QTWEBENGINE_LOCALES_PATH"):
        env.pop(var, None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["EXAMPROCTOR_SOFTWARE_GPU"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"rc={proc.returncode}\nSTDOUT:{proc.stdout[-800:]}\nSTDERR:{proc.stderr[-800:]}"


def test_window_geometry_clamping_persistence_shortcuts_and_clean_teardown():
    """Verify QSettings geometry persistence, off-screen monitor clamping, shortcut pass-through, and clean teardown."""
    # 1. Pure off-screen clamping when an external monitor is unplugged
    clamped = web_shell.clamp_window_rect((2560, 140, 1100, 720), [(0, 0, 1920, 1040)], min_w=480, min_h=420)
    assert clamped == (820, 140, 1100, 720)

    # Oversized saved geometry clamps cleanly onto smaller laptop screen
    clamped_small = web_shell.clamp_window_rect((100, 50, 1800, 1000), [(0, 0, 1280, 720)], min_w=480, min_h=420)
    assert clamped_small == (0, 0, 1280, 720)

    # Multi-monitor negative-origin left display preserves position on that connected screen
    clamped_left = web_shell.clamp_window_rect((-1600, 40, 800, 600), [(-1920, 0, 1920, 1040), (0, 0, 1920, 1040)])
    assert clamped_left == (-1600, 40, 800, 600)

    # 2. Verify web_shell source contracts for persistence, shortcuts, icon/DPI, round-trip & teardown
    ws_src = (CLIENT_AGENT_DIR / "web_shell.py").read_text(encoding="utf-8")
    assert "SetProcessDpiAwarenessContext" in ws_src
    assert "_resolve_app_icon" in ws_src
    assert "_connect_screen_changed_signal" in ws_src
    assert "QSettings(\"Universal Ai University\", log_app_name)" in ws_src
    assert "_restore_unlocked_geometry" in ws_src and "_save_unlocked_geometry" in ws_src

    # Unlocked -> Locked -> Unlocked clears both FramelessWindowHint & WindowStaysOnTopHint + resets _controls_locked
    set_kiosk_fn = ws_src.split("def set_kiosk_locked")[1].split("def _apply_macos_kiosk_appkit")[0]
    assert "self._controls_locked = False" in set_kiosk_fn
    assert "self._save_unlocked_geometry()" in set_kiosk_fn

    # Shortcuts stay disabled in unlocked mode and enabled only when locked / transitioning
    sync_sc_fn = ws_src.split("def _sync_shortcut_guards")[1].split("def keyPressEvent")[0]
    assert "trans_on = bool(self._kiosk_locked or self._controls_locked)" in sync_sc_fn
    assert "exam_on = bool(self._kiosk_locked)" in sync_sc_fn

    # macOS File/View/Window menu actions exist cleanly in unlocked mode and clear on lock
    mb_fn = ws_src.split("def _sync_mac_menubar")[1].split("def set_kiosk_locked")[0]
    assert "Close Window" in mb_fn and "Reload" in mb_fn and "Minimize" in mb_fn

    # Clean teardown detaches pages BEFORE deleting profiles and shuts down popups, IPC, curtains & bridge
    close_fn = ws_src.split("def closeEvent")[1].split("hook_bridge = AgentHookBridge")[0]
    assert close_fn.index("self._view.setPage(None)") < close_fn.index("for prof_attr in")
    assert "_faculty_popups" in close_fn
    assert "self._curtains.set_active(False)" in close_fn
    assert "ipc_server.close()" in ws_src

    # High-DPI exam IDE & MCQ responsive rules present in student.css / StudentMCQView.jsx
    fe = ROOT / "frontend" / "src"
    if fe.is_dir():
        stu_css = (fe / "styles" / "student.css").read_text(encoding="utf-8")
        assert "@media (max-width: 1180px)" in stu_css
        assert ".mcq-header" in stu_css and ".mcq-palette" in stu_css
        fac_view = (fe / "components" / "Faculty" / "FacultyView.jsx").read_text(encoding="utf-8")
        assert "Escape" in fac_view






