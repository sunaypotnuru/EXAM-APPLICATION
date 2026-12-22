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
            results["initial_native_unlocked"] = not bool(win.windowFlags() & win.windowFlags().FramelessWindowHint)
            results["initial_titlebar_hidden"] = not win._titlebar.isVisible()
            results["initial_min_w_halfscreen"] = win.minimumWidth() <= 480
            results["initial_view_visible"] = win._view.isVisible()
            win.set_kiosk_locked(True)
            results["locked"] = win.is_kiosk_locked()
            results["titlebar_hidden_when_locked"] = not win._titlebar.isVisible()
            results["view_visible_when_locked"] = win._view.isVisible()
            win.request_minimize()
            results["not_minimized_when_locked"] = not win.isMinimized()
            win.close()
            results["still_alive_after_close_when_locked"] = win.is_kiosk_locked()
            qev = QEvent(QEvent.Type.Quit)
            app.event(qev)
            results["quit_blocked"] = not qev.isAccepted()
            win.set_kiosk_locked(False)
            results["unlocked"] = not win.is_kiosk_locked()
            results["native_chrome_restored"] = not bool(win.windowFlags() & win.windowFlags().FramelessWindowHint)
            results["titlebar_stays_hidden_native"] = not win._titlebar.isVisible()
            results["unlocked_min_w_halfscreen"] = win.minimumWidth() <= 480
            results["view_visible_after_unlock"] = win._view.isVisible()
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
    assert results.get("initial_native_unlocked") is True
    assert results.get("initial_titlebar_hidden") is True
    assert results.get("initial_min_w_halfscreen") is True
    assert results.get("initial_view_visible") is True
    assert results.get("locked") is True
    assert results.get("titlebar_hidden_when_locked") is True
    assert results.get("view_visible_when_locked") is True
    assert results.get("not_minimized_when_locked") is True
    assert results.get("still_alive_after_close_when_locked") is True
    assert results.get("quit_blocked") is True
    assert results.get("unlocked") is True
    assert results.get("native_chrome_restored") is True
    assert results.get("titlebar_stays_hidden_native") is True
    assert results.get("unlocked_min_w_halfscreen") is True
    assert results.get("view_visible_after_unlock") is True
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


def test_macos_style_mask_borderless_and_no_spaces_fullscreen():
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    appkit_fn = ws_src.split("def _apply_macos_kiosk_appkit")[1].split("def _ensure_mac_kiosk_timer")[0]
    assert 'objc.sel_registerName(b"setLevel:"), 1000' in appkit_fn
    assert 'objc.sel_registerName(b"setHasShadow:"), False' in appkit_fn
    assert 'objc.sel_registerName(b"setStyleMask:"), 0' in appkit_fn
    assert "self._mac_saved_style_mask & ~0xE" not in appkit_fn

    win_mode_fn = ws_src.split("def _apply_window_mode")[1].split("def _handle_exam_finished")[0]
    else_part = win_mode_fn.split("\n                else:\n")[1]
    assert else_part.index("self.setWindowFlags(") < else_part.index("self._apply_macos_kiosk_appkit()")

    fs_req_fn = ws_src.split("def _on_fullscreen_requested")[1].split("def _on_page_title_changed")[0]
    assert 'if sys.platform == "darwin":' in fs_req_fn

    for combo in ('"Ctrl+Alt+I"', '"Ctrl+Alt+J"', '"Ctrl+Alt+C"'):
        assert combo in ws_src

    brief_src = (ROOT / "frontend" / "src" / "components" / "Student" / "PreExamBriefing.jsx").read_text(encoding="utf-8")
    assert "isMacNativeShell" in brief_src
    assert "!isMacNativeShell && !document.fullscreenElement" in brief_src


def test_macos_agent_dock_backup_order_bt_mirror_mounts_hosts_daemon(tmp_path, monkeypatch):
    # 1. Verify _dock_lock_impl writes dock_state.json BEFORE writing lock defaults
    monkeypatch.setattr(px, "IS_MAC", True)
    monkeypatch.setattr(px, "IS_LINUX", False)
    calls = []
    state_dir = tmp_path / "uai_state"
    dock_json_seen_at_first_write = {"exists": None}

    def fake_run(cmd, timeout=5.0, as_user=False):
        calls.append(list(cmd))
        if cmd[:2] == ["defaults", "read"] or cmd[:3] == ["defaults", "-currentHost", "read"]:
            return (0, "1")
        if cmd[:3] == ["defaults", "export", "com.apple.symbolichotkeys"]:
            return (0, "<plist><dict><key>AppleSymbolicHotKeys</key><dict/></dict></plist>")
        if cmd[:2] == ["defaults", "write"] or cmd[:3] == ["defaults", "-currentHost", "write"]:
            if dock_json_seen_at_first_write["exists"] is None:
                dock_json_seen_at_first_write["exists"] = (state_dir / "dock_state.json").is_file()
            return (0, "")
        return (0, "")

    monkeypatch.setattr(px, "_run", fake_run)
    monkeypatch.setattr(px, "_mac_reload_trackpad_and_dock", lambda: None)
    wd = px.make_watchdog("http://127.0.0.1:8000", "slot-1", "ROLL1", "key1", str(state_dir))
    try:
        wd._dock_lock_impl()
        assert dock_json_seen_at_first_write["exists"] is True
        assert (state_dir / "dock_state.json").is_file()
    finally:
        wd.stop()

    # 2. restore_posix_dock_state must NOT discard vol/bt errors when dock_state.json is absent
    state_dir2 = tmp_path / "uai_state2"
    state_dir2.mkdir()
    (state_dir2 / "volume_state.json").write_text("{bad json", encoding="utf-8")
    assert px.restore_posix_dock_state(str(state_dir2)) is False

    # 3. _mac_bluetooth_power_set falls back to blueutil cleanly
    monkeypatch.setattr(px.ctypes, "CDLL", lambda *_a, **_kw: (_ for _ in ()).throw(OSError("no iobt")))
    monkeypatch.setattr(px, "_have", lambda t: t == "blueutil")
    monkeypatch.setattr(px, "_run", lambda cmd, **_kw: (0, "") if cmd[0] == "blueutil" else (1, ""))
    assert px._mac_bluetooth_power_set(1) is True

    # 4. Mirror display detection via CGDisplayIsInMirrorSet
    class _FakeCG:
        @staticmethod
        def CGGetActiveDisplayList(max_d, buf_ptr, n_ptr):
            n_val = px.ctypes.cast(n_ptr, px.ctypes.POINTER(px.ctypes.c_uint32))
            n_val[0] = 1
            return 0

        @staticmethod
        def CGDisplayIsInMirrorSet(did):
            return 1

    monkeypatch.setattr(px.ctypes, "CDLL", lambda *_a, **_kw: _FakeCG())
    assert px.count_displays() == 2

    # 5. removable_mounts ignores dot-prefixed entries in /Volumes
    monkeypatch.setattr(px.os, "listdir", lambda _p: [".timemachine", ".Spotlight-V100", "USBDRIVE"])
    monkeypatch.setattr(px.os.path, "islink", lambda p: False)
    mounts = px.removable_mounts()
    assert not any(".timemachine" in m or ".Spotlight-V100" in m for m in mounts)
    assert any("USBDRIVE" in m for m in mounts)

    # 6. detect_hosts_tampering catches examproctor / supabase overrides even on loopback
    with mock.patch("builtins.open", mock.mock_open(read_data="127.0.0.1 xyz.supabase.co\n")):
        hit = px.detect_hosts_tampering("192.168.1.10")
        assert "supabase" in hit.lower()

    # 7. posix_daemon.py preclean_services & get_peer_pid_uid cleanup
    pd_src = (ROOT / "client_agent" / "posix_daemon.py").read_text(encoding="utf-8")
    assert "hasattr(os, \"getpeereid\")" not in pd_src
    assert "com.apple.screensharing" in pd_src
    assert "TeamViewer" in pd_src


def test_offline_failsafe_2min_auto_restore_and_sleep_guard(tmp_path, monkeypatch):
    import proctor_agent as pa
    import app_main

    # Default offline failsafe reconnect window is 5 minutes (300s)
    monkeypatch.delenv("UAI_OFFLINE_RESTORE_SECONDS", raising=False)
    wd_default = pa.Watchdog("http://127.0.0.1:8000", "slot-def", "ROLL_DEF", "agentkey", str(tmp_path))
    try:
        assert wd_default._offline_restore_timeout == 300.0
    finally:
        wd_default.stop()

    monkeypatch.setenv("UAI_OFFLINE_RESTORE_SECONDS", "300")
    wd = pa.Watchdog("http://127.0.0.1:8000", "slot-off", "ROLL_OFF", "agentkey", str(tmp_path))
    try:
        # Probe 1..3 under 300s do NOT trigger failsafe
        assert wd._handle_offline_heartbeat_failure(1000.0, "Conn refused") is False
        assert wd._handle_offline_heartbeat_failure(1008.0, "Conn refused") is False
        assert wd._handle_offline_heartbeat_failure(1016.0, "Conn refused") is False
        assert wd._offline_probe_count == 3

        # Laptop lid closed / sleep gap (> 25s): 200s sleep gap must NOT falsely satisfy 300s active wait
        assert wd._handle_offline_heartbeat_failure(1250.0, "Wake timeout") is False
        # Elapsed active outage was shifted by the sleep gap (still only 16s active)
        assert (1250.0 - wd._offline_since) < 25.0

        # Active probing continues cleanly up to >= 300s active elapsed
        wd._offline_last_probe_ts = 1545.0
        assert wd._handle_offline_heartbeat_failure(1555.0, "HTTP 503") is True

        # Reset restores baseline on any recovered probe
        wd._reset_offline_failsafe()
        assert wd._offline_since is None
        assert wd._offline_probe_count == 0

        # Execute full failsafe teardown without hitting slow network flush
        flushed = {"called": False}
        stopped = {"called": False}
        term_reasons = []
        monkeypatch.setattr(wd, "_flush_final", lambda: flushed.__setitem__("called", True))
        monkeypatch.setattr(wd, "stop", lambda: stopped.__setitem__("called", True))
        monkeypatch.setattr(wd, "_terminate_kiosk_browser", lambda r="finished": term_reasons.append(r))
        wd._offline_probe_count = 14
        wd._execute_offline_restore_failsafe(124.2, "HTTP 503")
        assert flushed["called"] is False
        assert stopped["called"] is True
        assert wd._offline_restored is True
        assert wd._clean_exit is True
        assert term_reasons == ["server_offline_timeout"]
        audit_text = (tmp_path / "offline_restore_audit.log").read_text(encoding="utf-8")
        assert "AUTO-RESTORE" in audit_text
        assert "ROLL_OFF" in audit_text
    finally:
        wd.stop()

    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert 'reason == "server_offline_timeout"' in ws_src
    assert "OFFLINE FAILSAFE ACTIVATED" in ws_src
    app_src = (ROOT / "client_agent" / "app_main.py").read_text(encoding="utf-8")
    assert "_offline_restored" in app_src


def test_supabase_and_gateway_hardening(tmp_path, client, fac, monkeypatch):
    import database as db_mod
    import exam_service as es_mod

    # 1. _enrich_rows applies explicit None stored in _fallback_cache and decodes v_candidate_summary JSON
    sb = db_mod.SupabaseBackend.__new__(db_mod.SupabaseBackend)
    sb._lock = __import__("threading").RLock()
    sb._fallback_cache = {
        "candidates": {"slot1:ROLL1": {"locked_reason": None}},
        "v_candidate_summary": {},
    }
    enriched = sb._enrich_rows(
        "candidates",
        [{"slot_id": "slot1", "roll_number": "ROLL1", "locked_reason": "Stale", "mcq_responses": '{"q1": 2}'}],
    )
    assert enriched[0]["locked_reason"] is None
    assert enriched[0]["mcq_responses"] == {"q1": 2}

    view_rows = sb._enrich_rows(
        "v_candidate_summary",
        [{"slot_id": "slot1", "roll_number": "ROLL2", "mcq_responses": '{"q2": 1}'}],
    )
    assert view_rows[0]["mcq_responses"] == {"q2": 1}
    assert view_rows[0]["first_snapshot_b64"] == ""

    # 2. delete() raises DatabaseError on HTTP >= 400 instead of silently returning 0
    sb._missing_tables = set()
    monkeypatch.setattr(sb, "_params", lambda _w: [("id", "eq.1")])
    monkeypatch.setattr(
        sb,
        "_request",
        lambda *_a, **_kw: mock.Mock(status_code=403, text="RLS denied"),
    )
    with pytest.raises(db_mod.DatabaseError):
        sb.delete("exam_slots", {"id": "1"})

    # 3. 25 PGRST204 retries are wired in SupabaseBackend
    db_src = (ROOT / "backend" / "database.py").read_text(encoding="utf-8")
    assert "for _attempt in range(25):" in db_src
    assert db_src.count("for attempt in range(25):") >= 3

    # 4. update_branding uses a single batch repo.upsert call
    upserts = []
    orig_upsert = es_mod.repo.upsert
    monkeypatch.setattr(
        es_mod.repo,
        "upsert",
        lambda tbl, rows, on_conflict="": (upserts.append((tbl, rows, on_conflict)) or orig_upsert(tbl, rows, on_conflict=on_conflict)),
    )
    es_mod.service.update_branding({"short_name": "UAI"}, {"email": "admin@test", "role": "SUPER_ADMIN"}, "127.0.0.1")
    brand_upserts = [u for u in upserts if u[0] == "system_settings"]
    assert len(brand_upserts) == 1
    assert isinstance(brand_upserts[0][1], list) and len(brand_upserts[0][1]) == 4

    # 5. Locked candidate cannot delete or rename files via API
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "UAISUPAGW1",
            "exam_title": "Gateway Hardening Test",
            "subject_code": "CS302",
            "subject_name": "Networks",
            "faculty_in_charge": "Dr. Net",
            "duration_mins": 60,
            "num_sets": 1,
            "require_agent": False,
            "entry_password": "enter-gw1",
            "viva_password": "viva-gw1",
            "finish_password": "finish-gw1",
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    sid = r_slot.json()["slot"]["id"]
    roll = "UAIGW_S1"
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": roll, "full_name": "GW Student", "year": "2nd Year", "password": "pw"},
    ).status_code == 200
    assert client.post(
        f"/api/faculty/slots/{sid}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "GW Student"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/launch", headers=fac).status_code == 200
    slog = client.post(
        "/api/student/login",
        json={"roll_number": roll, "password": "pw", "exam_lab_id": "UAISUPAGW1", "entry_password": "enter-gw1"},
    )
    assert slog.status_code == 200
    shdr = {"Authorization": f"Bearer {slog.json()['token']}"}
    assert client.post("/api/student/start", headers=shdr, json={"vm_hint": ""}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/candidates/{roll}/lock", headers=fac, json={"reason": "test"}).status_code == 200

    assert client.post("/api/student/files/delete", headers=shdr, json={"file_path": "main.py"}).status_code == 423
    assert client.post("/api/student/files/rename", headers=shdr, json={"old_path": "main.py", "new_path": "x.py"}).status_code == 423


def test_apple_silicon_m1_m4_entitlements_signing_and_permission_preflight():
    # 1. Apple Silicon Hardened Runtime entitlements & separate WebEngine entitlement plist
    if (ROOT / "installer").is_dir():
        for rel in (
            "installer/macos/entitlements.plist",
            "installer/macos/entitlements-faculty.plist",
            "installer/macos/entitlements-webengine.plist",
        ):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            assert "com.apple.security.cs.allow-jit" in txt
            assert "com.apple.security.cs.disable-executable-page-protection" in txt

    # 2. build_macos_installer.sh compliance checks
    sh_src = (ROOT / "scripts" / "build_macos_installer.sh").read_text(encoding="utf-8")
    assert "NSScreenCaptureUsageDescription" in sh_src
    assert "NSSupportsAutomaticGraphicsSwitching" in sh_src
    assert "LSArchitecturePriority" in sh_src
    assert "entitlements-webengine.plist" in sh_src
    assert "PY_ARCH=" in sh_src
    # Signature verification runs AFTER --self-check
    assert sh_src.index("--self-check") < sh_src.index('verify_signed_app "$APP_STAGE"')

    if (ROOT / "installer").is_dir():
        pre_src = (ROOT / "installer" / "macos" / "scripts" / "preinstall").read_text(encoding="utf-8")
        assert "launchctl list com.examproctor.daemon" in pre_src
        post_src = (ROOT / "installer" / "macos" / "scripts" / "postinstall").read_text(encoding="utf-8")
        assert "launchctl asuser" in post_src

    # 3. web_shell.py M1-M4 & Permission Preflight bridge
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert "if not ns_view.value:" in ws_src
    assert "ns_view.value else None" in ws_src
    assert "_sync_mac_notch_margin" in ws_src
    assert "_sync_mac_notch_backdrop" in ws_src
    assert "_fit_mac_kiosk_to_visible_bounds" in ws_src
    assert "_force_mac_widget_top_left" in ws_src
    assert "_mac_win_flags_set" in ws_src
    assert "--disable-gpu-rasterization" in ws_src
    assert "def checkPermissions" in ws_src
    assert "def requestPermission" in ws_src
    assert "checkPermissions: async function" in ws_src
    assert "requestPermission: async function" in ws_src

    # 4. proctor_agent_posix.py M1-M4 safety & TCC prompts
    px_src = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    assert "AXIsProcessTrustedWithOptions" in px_src
    assert "CGPreflightScreenCaptureAccess" in px_src
    assert "CGRequestScreenCaptureAccess" in px_src
    assert "CGSetLocalEventsSuppressionInterval" not in px_src
    assert "update_mac_notch_cache" in px_src
    assert "_event_char(event) if (flags & (MAC_CMD | MAC_CTRL | MAC_OPT | MAC_FN))" in px_src

    # 5. Windows ConsentStore helper & Frontend permission preflight gating
    import proctor_agent as pa
    assert callable(getattr(pa.Watchdog, "get_windows_media_consent", None))
    assert pa.Watchdog.get_windows_media_consent("webcam") in ("granted", "denied", "undetermined")

    preflight_js = (ROOT / "frontend" / "src" / "utils" / "permissionPreflight.js").read_text(encoding="utf-8")
    assert "checkDesktopPermissions" in preflight_js
    assert "warmMediaStreams" in preflight_js
    dash_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
    assert "OS &amp; Hardware Permissions Pre-Flight" in dash_src
    assert "checkDesktopPermissions" in dash_src
    brief_src = (ROOT / "frontend" / "src" / "components" / "Student" / "PreExamBriefing.jsx").read_text(encoding="utf-8")
    assert "checkDesktopPermissions" in brief_src


def test_macos_notched_kiosk_bounds_never_clip_bottom_on_async_shift():
    """Verify notched MacBooks shrink below notch cleanly when AppKit shifts NSWindow down asynchronously."""
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    fit_fn = ws_src.split("def _fit_mac_kiosk_to_visible_bounds")[1].split("def _apply_mac_kiosk_bounds")[0]
    assert "actual_top = max(int(geom.y()), int(cur.y()), int(fcur.y()))" in fit_fn
    assert "fit_h = max(320, int(geom.bottom()) - actual_top + 1)" in fit_fn
    assert "self.setMinimumSize(fit_w, min(fit_h, 320))" in fit_fn
    bounds_fn = ws_src.split("def _apply_mac_kiosk_bounds")[1].split("def _is_macos_in_fullscreen_space")[0]
    assert "_mac_below_notch" in bounds_fn
    assert "0 < (int(cur.y()) - int(geom.y())) <= 96" in bounds_fn

    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except Exception:
        return

    script = """
import http.server, os, socketserver, sys, threading
sys.path.insert(0, r"%s")
from PySide6.QtCore import QRect, QTimer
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

class _FakePrimary:
    def __init__(self, r):
        self._r = QRect(r)
    def geometry(self):
        return QRect(self._r)

full_geom = QRect(0, 0, 1470, 956)
primary = _FakePrimary(full_geom)
results = {}
t = QTimer()

def _run():
    win = next((w for w in app.topLevelWidgets() if hasattr(w, "_fit_mac_kiosk_to_visible_bounds")), None)
    if not win:
        return
    t.stop()
    orig_plat = sys.platform
    orig_primary = app.primaryScreen
    state = {"geom": QRect(full_geom), "min": (0, 0), "max": (16777215, 16777215)}
    sys.platform = "darwin"
    app.primaryScreen = lambda: primary
    win._kiosk_locked = True
    win._mac_below_notch = False
    win.isFullScreen = lambda: False
    win.geometry = lambda: QRect(state["geom"])
    win.frameGeometry = lambda: QRect(state["geom"])
    win.setMinimumSize = lambda w_or_sz, h=None: state.update(min=(w_or_sz.width(), w_or_sz.height()) if h is None else (w_or_sz, h))
    win.setMaximumSize = lambda w_or_sz, h=None: state.update(max=(w_or_sz.width(), w_or_sz.height()) if h is None else (w_or_sz, h))
    win.setGeometry = lambda r: state.update(geom=QRect(r))
    win.move = lambda pt: None
    win.raise_ = lambda: None
    win._force_mac_widget_top_left = lambda *a, **kw: None
    win._sync_mac_notch_margin = lambda: None
    try:
        # Step 1: initial snap before Cocoa shifts window down (y == 0)
        win._apply_mac_kiosk_bounds(primary)
        results["step1_min_h"] = state["min"][1]
        results["step1_max_h"] = state["max"][1]
        results["backdrop_visible"] = bool(getattr(win, "_mac_notch_backdrop", None) and win._mac_notch_backdrop.isVisible())

        # Step 2: simulate Cocoa pushing window down 37px below notch asynchronously
        state["geom"] = QRect(0, 37, 1470, 956)
        win._fit_mac_kiosk_to_visible_bounds(primary)
        results["step2_below"] = bool(win._mac_below_notch)
        results["step2_geom"] = (state["geom"].y(), state["geom"].height(), state["geom"].bottom())
        results["step2_max_h"] = state["max"][1]
        results["step2_min_h"] = state["min"][1]

        # Step 3: periodic reassert must preserve [37 .. bottom] without resetting to y=0 / h=956
        win._apply_mac_kiosk_bounds(primary)
        results["step3_geom"] = (state["geom"].y(), state["geom"].height(), state["geom"].bottom())
    finally:
        win._sync_mac_notch_backdrop(active=False)
        sys.platform = orig_plat
        app.primaryScreen = orig_primary
        win._kiosk_locked = False
        win._controls_locked = False
        win._allow_exit = True
        win.close()
        app.quit()
        QTimer.singleShot(80, lambda: app.exit(0))

t.timeout.connect(_run)
t.start(150)
QTimer.singleShot(8000, lambda: app.exit(0))
web_shell.launch_kiosk_shell(f"http://127.0.0.1:{srv.server_address[1]}/", kiosk_locked=False, app_role="student")
try:
    srv.shutdown()
    srv.server_close()
except Exception:
    pass
assert results.get("step1_min_h", 9999) <= 320, results
assert results.get("step1_max_h") == 956, results
assert results.get("backdrop_visible") is True, results
assert results.get("step2_below") is True, results
assert results.get("step2_geom") == (37, 919, 955), results
assert results.get("step2_max_h") == 919 and results.get("step2_min_h", 9999) <= 320, results
assert results.get("step3_geom") == (37, 919, 955), results
print("NOTCH_BOUNDS_OK")
sys.stdout.flush()
os._exit(0)
""" % str(ROOT / "client_agent")
    env = dict(os.environ)
    for var in ("QTWEBENGINEPROCESS_PATH", "QTWEBENGINE_RESOURCES_PATH", "QTWEBENGINE_LOCALES_PATH"):
        env.pop(var, None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["EXAMPROCTOR_SOFTWARE_GPU"] = "1"
    proc = subprocess.run([sys.executable, "-c", script], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"stdout={proc.stdout} stderr={proc.stderr}"
    assert "NOTCH_BOUNDS_OK" in proc.stdout


def test_macos_worker_threads_never_call_appkit_and_protect_children():
    """Verify macOS helper functions avoid off-main-thread NSWorkspace/NSRunningApplication and protect child PIDs."""
    src_px = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    for fn_name in (
        "_mac_instant_activate",
        "_mac_frontmost_app_details",
        "_mac_running_regular_apps",
        "_mac_chrome_window_visible",
        "_mac_chrome_pids",
    ):
        fn_src = src_px.split(f"def {fn_name}(")[1].split("\n    def ")[0]
        assert "NSWorkspace" not in fn_src, f"{fn_name} must not call AppKit NSWorkspace on worker threads"
        assert "NSRunningApplication" not in fn_src, f"{fn_name} must not call AppKit NSRunningApplication on worker threads"

    my_pid = os.getpid()
    procs = [
        (1, 0, "launchd", "/sbin/launchd"),
        (my_pid, 1, "ExamProctor", "/Applications/ExamProctor.app/Contents/MacOS/ExamProctor"),
        (my_pid + 100, my_pid, "QtWebEngineProcess", "/Applications/ExamProctor.app/Contents/Helpers/QtWebEngineProcess"),
        (my_pid + 101, my_pid + 100, "python3", "/usr/bin/python3"),
        (my_pid + 200, 1, "Safari", "/Applications/Safari.app/Contents/MacOS/Safari"),
    ]
    keep = px.protected_pids(procs)
    assert my_pid in keep
    assert (my_pid + 100) in keep
    assert (my_pid + 101) in keep
    assert (my_pid + 200) not in keep


def test_macos_live_info_and_main_thread_excepthook_and_tcc_hysteresis():
    """Verify _live_info survives display/remote errors and TCC revoke uses 3-strike hysteresis."""
    src_pa = (ROOT / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    src_px = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    assert "threading.current_thread() is threading.main_thread()" in src_pa
    assert "self._mac_ax_revoked_strikes" in src_px
    assert "self._mac_im_revoked_strikes" in src_px

    # Verify _live_info does not raise even if count_displays / detect_remote_session raise
    posix_wd_cls = px._make_watchdog_class()
    fake_wd = posix_wd_cls.__new__(posix_wd_cls)
    fake_wd._fg_name = "ExamProctor"
    fake_wd._vm = ""
    fake_wd._kbd_ok = True
    fake_wd._fg_supported = True
    with mock.patch.object(px, "count_displays", side_effect=RuntimeError("cg failure")), \
         mock.patch.object(px, "detect_remote_session", side_effect=RuntimeError("io failure")):
        info = fake_wd._live_info()
    assert info["foreground"] == "ExamProctor"
    assert info["monitors"] == 1


def test_macos_evacuate_release_backend_agent_and_webshell(client, fac):
    """Verify evacuation emits release before slow teardown, resolves 401 as SESSION_EVACUATED, and restores web_shell."""
    src_pa = (ROOT / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    evac_block = src_pa.split("if is_finished:")[1].split("if self._command_poll_counter")[0]
    assert evac_block.index('self._terminate_kiosk_browser("evacuate")') < evac_block.index("self.stop()")

    src_ws = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    exit_block = src_ws.split("def _apply_exit_result")[1].split("def _draw_chrome_icon")[0]
    assert 'reason != "evacuate"' not in exit_block

    src_pd = (ROOT / "client_agent" / "posix_daemon.py").read_text(encoding="utf-8")
    assert "os.path.realpath(exe_path)" in src_pd
    assert "timeout_sec: float = 60.0" in src_pd

    # Backend: evacuated student whose active_session_id was cleared receives SESSION_EVACUATED instead of generic SESSION_REVOKED
    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "MACREL01",
            "exam_title": "macOS Release Verification",
            "subject_code": "CS401",
            "subject_name": "Systems Lab",
            "faculty_in_charge": "Dr. Release",
            "duration_mins": 60,
            "num_sets": 1,
            "require_agent": False,
            "entry_password": "enter-macrel",
            "viva_password": "viva-macrel",
            "finish_password": "finish-macrel",
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    slot_id = r_slot.json()["slot"]["id"]
    roll = "MAC2026001"
    assert client.post(
        "/api/faculty/students",
        headers=fac,
        json={"roll_number": roll, "full_name": "Mac Test Student", "year": "2nd Year", "password": "pw-mac"},
    ).status_code == 200
    assert client.post(
        f"/api/faculty/slots/{slot_id}/candidates",
        headers=fac,
        json={"roll_number": roll, "full_name": "Mac Test Student"},
    ).status_code == 200
    assert client.post(f"/api/faculty/slots/{slot_id}/launch", headers=fac).status_code == 200
    ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
    r_login = client.post(
        "/api/student/login",
        json={"roll_number": roll, "password": "pw-mac", "exam_lab_id": "MACREL01", "entry_password": "enter-macrel"},
        headers={"User-Agent": ua},
    )
    assert r_login.status_code == 200, r_login.text
    stu_token = r_login.json()["token"]
    assert client.post(
        "/api/student/start",
        headers={"Authorization": f"Bearer {stu_token}", "User-Agent": ua},
        json={"vm_hint": ""},
    ).status_code == 200
    r_evac = client.post(
        f"/api/faculty/slots/{slot_id}/candidates/{roll}/evacuate",
        headers=fac,
        json={"reason": "Laptop replacement"},
    )
    assert r_evac.status_code == 200, r_evac.text
    r_state = client.get("/api/student/state", headers={"Authorization": f"Bearer {stu_token}"})
    assert r_state.status_code == 401
    assert "SESSION_EVACUATED" in r_state.text


def test_macos_warmup_grace_strike_does_not_deadlock_and_spotlight_preserved(tmp_path):
    """Verify _record_mac_switch_strike in warmup grace never deadlocks self._lock, kill_tree spares protected PIDs, and Spotlight keys 64/65 aren't mutated."""
    import threading
    import time as _time
    import proctor_agent as pa

    # 1. Watchdog._lock must be re-entrant (RLock) and warmup grace must call report() without deadlocking even under plain Lock
    posix_wd_cls = px._make_watchdog_class()
    wd = posix_wd_cls("http://127.0.0.1:8473", "slot-1", "ROLL1", "key1", str(tmp_path))
    assert type(wd._lock) is type(threading.RLock())
    wd._lock = threading.Lock()  # strict non-reentrant test proves report() runs outside with self._lock
    wd._exam_started = True
    wd._is_paused = False
    wd._exam_start_grace_s = 240.0
    wd._exam_started_mono = _time.monotonic()
    with mock.patch.object(px, "IS_MAC", True):
        wd._record_mac_switch_strike(
            "app_switch",
            "'Finder' came to the foreground",
            process="com.apple.finder",
            app_name="Finder",
        )
    assert any(ev.get("event_type") == "FOREGROUND_APP_CHANGED" for ev in wd.events)

    # 2. kill_tree refuses to terminate self/ancestor PIDs
    my_pid = os.getpid()
    procs = [(1, 0, "launchd", "/sbin/launchd"), (my_pid, 1, "ExamProctor", "/Applications/ExamProctor.app/Contents/MacOS/ExamProctor")]
    with mock.patch.object(px.os, "kill") as mkill:
        assert px.kill_tree(my_pid, procs) is False
        mkill.assert_not_called()

    # 3. Spotlight symbolic hotkey IDs 64/65 are not mutated on disk; _mac_reload_trackpad_and_dock restarts Spotlight cleanly
    assert "64" not in posix_wd_cls._MAC_SPACES_SYMBOLIC_HOTKEY_IDS
    assert "65" not in posix_wd_cls._MAC_SPACES_SYMBOLIC_HOTKEY_IDS
    src_px = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    reload_fn = src_px.split("def _mac_reload_trackpad_and_dock")[1].split("def _apply_posix_dock_restore")[0]
    assert '["killall", "Spotlight"]' in reload_fn
    assert "killall WindowManager" not in reload_fn


def test_macos_subagent_audit_fixes_regression(tmp_path, client, fac):
    """Regression coverage for all macOS subagent audit findings (permissions plugin, evacuate+pause, offline failsafe HTML, notify_os_shutdown, TeeStream, restore_ok)."""
    import logging_setup
    import proctor_agent as pa

    # 1. Qt plugins & conditional permissions plugin copy in macOS Student build script + native AVFoundation fallback
    sh_src = (ROOT / "scripts" / "build_macos_installer.sh").read_text(encoding="utf-8")
    assert "--include-qt-plugins=sensible,multimedia" in sh_src
    assert "--include-qt-plugins=sensible,multimedia,permissions" not in sh_src
    assert "Qt/plugins/permissions" in sh_src or "*permission*" in sh_src
    posix_src = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    assert "authorizationStatusForMediaType:" in posix_src
    assert "requestAccessForMediaType:completionHandler:" in posix_src
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert "media_authorization_status" in ws_src
    post_src = (ROOT / "installer" / "macos" / "scripts" / "postinstall").read_text(encoding="utf-8")
    assert "launchctl print system/com.examproctor.daemon" in post_src

    # 2. poll_status_now has no nested notify_os_shutdown; notify_os_shutdown works without unsupported retries=1
    pa_src = (ROOT / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    assert pa_src.count("def notify_os_shutdown(") == 1
    assert "daemon_ipc" not in pa_src
    wd_base = pa.Watchdog("http://127.0.0.1:8473", "s1", "R1", "k1", str(tmp_path))
    wd_base._exam_status = "ACTIVE"
    wd_base._exam_started = True
    with mock.patch.object(pa, "post_json", return_value={"ok": True}) as mpost:
        assert wd_base.notify_os_shutdown("restart") is True
        assert mpost.call_count == 1
        assert "retries" not in mpost.call_args.kwargs

    # 3. _mac_ax_cleanup_chrome_windows skips backdrop & MacEventTap.run does not leak thread on tap failure
    px_src = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    ax_fn = px_src.split("def _mac_ax_cleanup_chrome_windows")[1].split("def _mac_bluetooth_power_get")[0]
    assert "examproctor primary backdrop" in ax_fn
    assert "_MAC_FRONT_CACHE_LOCK" in px_src
    assert "dock_restored = _apply_posix_dock_restore(saved)" in px_src
    assert "ok = dock_restored and ok" in px_src
    tap_run = px_src.split("    def run(self, running, on_ready=None)")[1].split("    def close(")[0]
    assert tap_run.index("self._tap = cg.CGEventTapCreate") < tap_run.index("mac-tap-reporter")

    # 4. _apply_exit_result enables offline HTML load, notch backdrop uses Window flag & setSharingType
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    exit_fn = ws_src.split("def _apply_exit_result")[1].split("def _draw_chrome_icon")[0]
    assert "self._owner._expecting_offline_html_load = True" in exit_fn
    notch_fn = ws_src.split("def _force_mac_widget_top_left")[1].split("def _sync_mac_notch_margin")[0]
    assert 'b"setSharingType:"' in notch_fn
    assert "Qt.WindowType.Tool" not in notch_fn

    # 5. _TeeStream.write flushes logger outside _lock
    ts_fn = (ROOT / "client_agent" / "logging_setup.py").read_text(encoding="utf-8")
    assert "_tls" in ts_fn
    assert hasattr(logging_setup._TeeStream, "write")

    # 6. Evacuating a Viva-Paused candidate clears pause/lock in DB & heartbeat & allows _can_exit_exam
    app_src = (ROOT / "client_agent" / "app_main.py").read_text(encoding="utf-8")
    can_exit = app_src.split("def _can_exit_exam")[1].split("def _exit_exam")[0]
    assert can_exit.index('"EVACUATED"') < can_exit.index("_is_paused")

    r_slot = client.post(
        "/api/faculty/slots",
        headers=fac,
        json={
            "exam_lab_id": "MACEVACP1",
            "exam_title": "Evacuate While Paused Test",
            "subject_code": "CS402",
            "subject_name": "Networks",
            "faculty_in_charge": "Dr. Pause",
            "duration_mins": 60,
            "num_sets": 1,
            "require_agent": False,
            "allow_viva_pause": True,
            "entry_password": "enter-p1",
            "viva_password": "viva-p1",
            "finish_password": "finish-p1",
        },
    )
    assert r_slot.status_code == 200, r_slot.text
    sid = r_slot.json()["slot"]["id"]
    roll = "MACPAU01"
    client.post("/api/faculty/students", headers=fac, json={"roll_number": roll, "full_name": "Pause Stu", "year": "2nd Year", "password": "pw1"})
    client.post(f"/api/faculty/slots/{sid}/candidates", headers=fac, json={"roll_number": roll, "full_name": "Pause Stu"})
    client.post(f"/api/faculty/slots/{sid}/launch", headers=fac)
    ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36 ExamProctor/2.0"
    r_log = client.post("/api/student/login", json={"roll_number": roll, "password": "pw1", "exam_lab_id": "MACEVACP1", "entry_password": "enter-p1"}, headers={"User-Agent": ua})
    assert r_log.status_code == 200
    tok = r_log.json()["token"]
    sh = {"Authorization": f"Bearer {tok}", "User-Agent": ua}
    assert client.post("/api/student/start", headers=sh, json={"vm_hint": ""}).status_code == 200
    assert client.post("/api/student/viva", headers=sh, json={"action": "PAUSE", "password": "viva-p1"}).status_code == 200
    assert client.post(f"/api/faculty/slots/{sid}/candidates/{roll}/evacuate", headers=fac, json={"reason": "Mac relief"}).status_code == 200
    from security import agent_key as _ak
    hb = client.post("/api/agent/heartbeat", json={"slot_id": sid, "roll_number": roll, "agent_key": _ak(sid, roll), "info": {"platform": "macos"}, "events": []})
    assert hb.status_code == 200, hb.text
    assert hb.json()["command"] == "evacuate"
    assert hb.json()["is_paused"] is False
    assert hb.json()["is_locked"] is False


def test_macos_no_dock_false_strikes_no_daemon_flicker_loop_and_instant_notice(tmp_path):
    """Verify Dock wallpaper filtering, non-looping daemon restore, restore.sh order, and instant Cmd+Tab notice signal."""
    import types
    import posix_daemon as pd

    px_src = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    mc_block = px_src.split("def _mac_mission_control_active")[1].split("def _mac_running_regular_apps")[0]
    assert "kCGWindowLayer" in mc_block
    assert "kCGWindowAlpha" in mc_block
    assert "desktop picture" in mc_block
    assert "first_exam_idx" in mc_block
    assert "layer in (0, 3, 24, 25, 999, 1000)" in mc_block
    assert "layer < 0 or layer > 1000" in mc_block
    assert "d_idx < first_exam_idx" in mc_block

    # 1. Mission control strike debounce allows >=2.5s settle time so snapback never bursts 4 strikes
    strike_block = px_src.split("def _record_mac_switch_strike")[1].split("def _on_block")[0]
    assert '2.5 if reason_key == "mission_control" else 1.2' in strike_block

    # 2. Root daemon restore with BT state never enters an infinite killall Dock loop on transient BT/defaults check
    rest_block = px_src.split("def restore_posix_dock_state")[1].split("def make_watchdog")[0]
    root_bt_code = "\n".join(
        ln for ln in rest_block.split("if _euid() == 0:")[1].split("else:")[0].splitlines()
        if not ln.lstrip().startswith("#")
    )
    assert "_mac_bluetooth_power_get()" not in root_bt_code
    assert "dock_file" in rest_block
    assert "macOS dock/defaults restore reported partial return code" in rest_block

    # 3. PosixRecoveryCoordinator caps restore_all retries so checkpoint cannot loop forever
    calls = []
    coord = pd.PosixRecoveryCoordinator(
        state_dir=tmp_path,
        system_executor=lambda op, _p: calls.append(op) or (False if op == "restore_all" else True),
    )
    ckpt = {"exam_active": True, "agent_pid": 999999}
    coord._ckpt_file.write_text('{"exam_active": true, "agent_pid": 999999}', encoding="utf-8")
    max_attempts = 60 if pd.IS_MAC else 3
    coord._restore_attempts = max_attempts - 1
    coord._restore_unlocked(ckpt)
    assert not coord._ckpt_file.exists(), "Stale checkpoint must clear once retry cap is hit"

    # 4. ExamProctor_Restore_macOS.sh runs ExamProctor --restore while backups exist, then clears snapshots & reloads Dock/Spotlight ONCE
    sh_src = (ROOT / "scripts" / "ExamProctor_Restore_macOS.sh").read_text(encoding="utf-8")
    assert sh_src.index('"$APP_BIN" --restore') < sh_src.index('rm -f "$STATE_DIR/dock_state.json"')
    assert "PYTHON3_BIN=" in sh_src and "xcode-select -p" in sh_src
    assert "TMP_RESTORE_PY=" in sh_src
    assert "killall Dock" in sh_src and "killall Spotlight" in sh_src

    # 5. PosixWatchdog._on_block emits instant bridge notice_signal on Cmd+Tab so student toast is immediate
    posix_wd_cls = px._make_watchdog_class()
    wd = posix_wd_cls("http://127.0.0.1:8473", "s1", "R1", "k1", str(tmp_path))
    wd._exam_started = True
    wd._is_paused = False
    emitted = []
    wd._ui_bridge = types.SimpleNamespace(notice_signal=types.SimpleNamespace(emit=lambda t, k: emitted.append((t, k))))
    with mock.patch.object(px, "IS_MAC", True):
        wd._on_block(("KEYBOARD_TRAP_BLOCKED", "Cmd+Tab blocked", "Window switching is not allowed."))
    assert emitted == [("Window switching is not allowed.", "warn")]

    # 6. StudentApp deduplicates pushProctorToast across bridge + WS
    stu_src = (ROOT / "frontend" / "src" / "components" / "Student" / "StudentApp.jsx").read_text(encoding="utf-8")
    assert "lastToastRef" in stu_src
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    assert "notice_signal = Signal(str, str)" in ws_src
    assert "uai:proctor-notice" in ws_src


def test_macos_cross_spec_reliability_hardening():
    """Guard all macOS 12-15+/26 Intel & Apple Silicon spec hardening fixes against regression."""
    px_src = (ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    ws_src = (ROOT / "client_agent" / "web_shell.py").read_text(encoding="utf-8")
    pd_src = (ROOT / "client_agent" / "posix_daemon.py").read_text(encoding="utf-8")
    sh_src = (ROOT / "scripts" / "ExamProctor_Restore_macOS.sh").read_text(encoding="utf-8")
    build_sh = (ROOT / "scripts" / "build_macos_installer.sh").read_text(encoding="utf-8")

    # 1. Media permission completion block pinned against >8s UAF/EXC_BAD_ACCESS (never self-popped inside callback)
    assert "_PINNED_MEDIA_BLOCKS" in px_src
    assert "_PINNED_MEDIA_BLOCKS[pin_key]" in px_src
    assert "stale_keys = [k for k, v in _PINNED_MEDIA_BLOCKS.items() if v[3].is_set()]" in px_src
    on_done_block = px_src.split("def _on_done")[1].split("global_isa")[0]
    assert ".pop(" not in on_done_block

    # 1b. restore_posix_dock_state returns ok (not unconditional True) after clearing dock_file so failed vol/BT still retry
    rest_tail = px_src.split("macOS dock/defaults restore reported partial return code")[1].split("ok = dock_restored and ok")[0]
    assert "return ok" in rest_tail and "return True" not in rest_tail

    # 2. CursorUIViewService excluded from overlay strikes; system UI agents protected
    assert '"cursoruiviewservice"' in px_src
    assert '"com.apple.controlcenter"' in px_src
    assert '"com.apple.notificationcenterui"' in px_src
    assert '"com.apple.windowmanager"' in px_src
    assert '"com.apple.spotlight"' in px_src
    assert '"com.apple.textinputmenuagent"' in px_src
    assert "CFNumberGetTypeID" in px_src

    # 3. _check_foreground allows macOS TCC/auth prompts without FOREGROUND_OK dead branch
    fg_block = px_src.split("def _check_foreground")[1].split("def _mac_force_activate_async")[0]
    assert 'IS_MAC and (name in _mac_ok_fg or name in EXAM_BROWSERS)' in fg_block
    assert '"securityagent"' in fg_block
    assert '"localauthentication.uiagent"' in fg_block

    # 4. _fast_foreground_loop exempts Dock/TextInputMenuAgent & debounces WINDOW_MINIMIZED
    ff_block = px_src.split("def _fast_foreground_loop")[1].split("def _scan_processes")[0]
    assert '"com.apple.dock"' in ff_block
    assert "min_streak >= 3" in ff_block

    # 5. Notched MacBook top-left click block never eats top webpage header clicks
    assert px.mac_top_bar_pointer_action(1, 100.0, 50.0, 0.0, 0.0, browser_fg=True, trigger_h=38.0, clamp_y=42.0)[0] == "allow"
    assert px.mac_top_bar_pointer_action(1, 100.0, 20.0, 0.0, 0.0, browser_fg=True, trigger_h=38.0, clamp_y=42.0)[0] == "block_click"

    # 6. Symhotkeys export failure never wipes user's custom shortcuts
    sym_block = px_src.split('defaults", "export", "com.apple.symbolichotkeys"')[1].split("_persist_lock_backups")[0]
    assert '{"AppleSymbolicHotKeys": {}}' not in sym_block

    # 7. Daemon defers at loginwindow (console uid=0) without exhausting retry budget & uses 60s IPC timeout
    assert "console uid=0" in pd_src
    assert "timeout_sec: float = 60.0" in pd_src
    assert "conn.settimeout(60.0)" in pd_src

    # 8. Restore script avoids spaces-in-HOME truncation & Xcode CLT stub traps
    assert "sed 's/^NFSHomeDirectory:[[:space:]]*//'" in sh_src
    assert "RESTORED_FROM_SNAPSHOT=1" in sh_src and "if run_as_user \"$PYTHON3_BIN\"" in sh_src

    # 9. build_macos_installer.sh avoids find | grep -q . SIGPIPE under set -euo pipefail
    assert "grep -q ." not in build_sh

    # 10. web_shell.py macOS window flags mode, guarded AppKit setters, top_clip cap, Space-exit guard, secondary curtains
    assert 'self._mac_win_flags_mode = "locked"' in ws_src
    assert 'self._mac_win_flags_mode = "unlocked"' in ws_src
    assert "0 < top_clip <= 96" in ws_src
    assert "skip_mac_space_toggle" in ws_src
    assert "presentationOptions" in ws_src
    assert "sharingType" in ws_src
    assert "_CurtainNSPoint" in ws_src

    # 11. WebEngine permissions, AVFoundation snapshot, BT Privacy pane fallback, async signal wakeup, Cmd+D/K passthrough, LSUIElement blacklist scan
    we_ent = (ROOT / "installer" / "macos" / "entitlements-webengine.plist").read_text(encoding="utf-8")
    assert "com.apple.security.device.camera" in we_ent
    assert "com.apple.security.device.audio-input" in we_ent
    assert "plugins/permissions" in build_sh and "@executable_path/../Frameworks" in build_sh
    assert "QSocketNotifier" in ws_src and "socketpair" in ws_src
    assert "if qt_initiated_exit:" in ws_src
    assert "Privacy_Bluetooth" in ws_src and "_sync_mac_menubar()" in ws_src
    assert "_retained_cb_managers" in px_src
    assert "def _mac_running_ui_element_apps" in px_src
    # Cmd+D and Cmd+K allowed through CGEventTap for Monaco shortcuts (Fn+D dictation remains blocked)
    assert px.mac_key_policy(px.MAC["D"], px.MAC_CMD, True) is None
    assert px.mac_key_policy(px.MAC["K"], px.MAC_CMD, True) is None









