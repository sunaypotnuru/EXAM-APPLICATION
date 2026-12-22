import os
import re
import sys
from pathlib import Path
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent

def test_assistant_modal_no_completion_summary():
    """Verify that AssistantModal.jsx in the student portal does not show the Exam Completion Summary box."""
    modal_src = (PROJECT_ROOT / "frontend" / "src" / "components" / "Student" / "AssistantModal.jsx").read_text(encoding="utf-8")
    assert "Exam Completion Summary" not in modal_src
    assert "Unattempted" not in modal_src
    assert "unanswered question(s)" not in modal_src
    assert "Marked Review" not in modal_src

def test_student_app_auto_close_kiosk():
    """Verify that StudentApp.jsx includes an automated window close timer upon submission/conclusion."""
    app_src = (PROJECT_ROOT / "frontend" / "src" / "components" / "Student" / "StudentApp.jsx").read_text(encoding="utf-8")
    assert "window.open('', '_self', '')" in app_src
    assert "window.close()" in app_src
    assert "isSubmitted" in app_src

def test_proctor_agent_finishing_and_browser_teardown():
    """Verify that proctor_agent.py tears down ExamProctor cleanly and notifies UI bridge on exam completion."""
    agent_src = (PROJECT_ROOT / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    assert "_terminate_kiosk_browser" in agent_src
    assert "_emit_ui_finish" in agent_src
    assert "set_ui_bridge" in agent_src
    assert "SPI_SETGESTUREVISUALIZATION" in agent_src or "0x201B" in agent_src


def test_launch_kiosk_bat_watchdog_and_restoration():
    """Verify v2 native Windows recovery coordinator persists checkpoint & invokes RESTORE_ALL on crash."""
    win_svc_src = (PROJECT_ROOT / "client_agent" / "windows_service.py").read_text(encoding="utf-8")
    assert "recovery_checkpoint.json" in win_svc_src
    assert "RESTORE_ALL" in win_svc_src
    assert "recover_stale_checkpoint_if_needed" in win_svc_src
    assert "start_orphan_watchdog" in win_svc_src


def test_release_packaging_includes_restore_student_laptop():
    """Verify v2 native architecture uses /api/kiosk/installer/{os} and examproctor://restore (no .bat bundle)."""
    unlock_src = (PROJECT_ROOT / "frontend" / "src" / "components" / "Student" / "UnlockPortal.jsx").read_text(encoding="utf-8")
    assert "examproctor://restore" in unlock_src
    assert "ExamProctor --restore" in unlock_src
    assert "RESTORE_STUDENT_LAPTOP.bat" not in unlock_src


def test_launch_kiosk_cleans_stale_finished_flags_before_start():
    """Verify v2 agents and daemons do not rely on v1 finished*.flag files and use clean checkpoints."""
    win_agent = (PROJECT_ROOT / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    posix_daemon_src = (PROJECT_ROOT / "client_agent" / "posix_daemon.py").read_text(encoding="utf-8")
    assert "_write_flag" not in win_agent
    assert "recovery_checkpoint.json" in posix_daemon_src
    assert "recover_stale_checkpoint_if_needed" in posix_daemon_src


def test_students_directory_uses_inportal_reset_pw_modal():
    """Verify Faculty Student Directory resets passwords via an in-portal Modal (no window.prompt)."""
    students_src = (PROJECT_ROOT / "frontend" / "src" / "components" / "Faculty" / "pages" / "StudentsPage.jsx").read_text(encoding="utf-8")
    assert "window.prompt" not in students_src
    assert "dialog === 'reset-pw'" in students_src
    assert 'f-input-icon' in students_src
    assert 'f-pw-toggle' in students_src
    assert 'f-btn f-btn-primary' in students_src
    assert 'autoComplete="new-password"' in students_src
    assert 'data-lpignore="true"' in students_src


def test_restore_student_laptop_bat_complete_parity():
    """Verify Windows & POSIX v2 recovery daemons + proctor_agent retain complete OS restoration hooks."""
    win_agent = (PROJECT_ROOT / "client_agent" / "proctor_agent.py").read_text(encoding="utf-8")
    posix_agent = (PROJECT_ROOT / "client_agent" / "proctor_agent_posix.py").read_text(encoding="utf-8")
    win_svc = (PROJECT_ROOT / "client_agent" / "windows_service.py").read_text(encoding="utf-8")
    assert "DisableTaskMgr" in win_agent and "_restore_system_policies" in win_agent
    assert "orig_touchpad_hklm.reg" in win_agent or "SPI_SETGESTUREVISUALIZATION" in win_agent
    assert "restore_workstation_full" in win_svc or "restore_all" in win_svc
    assert "restore_posix_dock_state" in posix_agent or "run_policy" in posix_agent


def test_standalone_emergency_restore_scripts_and_server_script_cleanup():
    """Verify stop_server.sh is removed, standalone .bat/.sh recovery scripts are complete, and UI exposes downloads."""
    assert not (PROJECT_ROOT / "stop_server.sh").exists()

    win_bat = (PROJECT_ROOT / "scripts" / "ExamProctor_Restore_Windows.bat").read_bytes()
    assert b"\r\n" in win_bat
    win_txt = win_bat.decode("utf-8")
    for tok in (
        "ExamProctor.exe",
        "--restore",
        "DisableTaskMgr",
        "NoWinKeys",
        "PrecisionTouchPad",
        "ThreeFingerSlideEnabled",
        "FourFingerSlideEnabled",
        "StickyKeys",
        "cbdhsvc",
        "bthserv",
        "Audiosrv",
        "Windows.Devices.Radios.Radio",
        "0x201B",
        "explorer.exe",
    ):
        assert tok in win_txt, f"Missing '{tok}' in ExamProctor_Restore_Windows.bat"

    mac_sh = (PROJECT_ROOT / "scripts" / "ExamProctor_Restore_macOS.sh").read_bytes()
    assert b"\r" not in mac_sh
    mac_txt = mac_sh.decode("utf-8")
    for tok in (
        "#!/usr/bin/env bash",
        "/Applications/ExamProctor.app/Contents/MacOS/ExamProctor",
        "--restore",
        "com.apple.dock",
        "com.apple.symbolichotkeys",
        "TrackpadThreeFingerHorizSwipeGesture",
        "TrackpadFourFingerHorizSwipeGesture",
        "IOBluetoothPreferenceSetControllerPowerState",
        "output muted",
        "killall cfprefsd",
        "killall Dock",
        "activateSettings",
    ):
        assert tok in mac_txt, f"Missing '{tok}' in ExamProctor_Restore_macOS.sh"

    api_src = (PROJECT_ROOT / "frontend" / "src" / "services" / "api.js").read_text(encoding="utf-8")
    assert "restoreScriptUrl" in api_src
    assert "downloadRestoreScript" in api_src
    unlock_src = (PROJECT_ROOT / "frontend" / "src" / "components" / "Student" / "UnlockPortal.jsx").read_text(encoding="utf-8")
    assert "ExamProctor_Restore_Windows.bat" in unlock_src
    assert "ExamProctor_Restore_macOS.sh" in unlock_src
    dash_src = (PROJECT_ROOT / "frontend" / "src" / "components" / "Student" / "StudentPortalDashboard.jsx").read_text(encoding="utf-8")
    assert "handleRestoreScriptDownload" in dash_src
    assert "ExamProctor_Restore_Windows.bat" in dash_src
    assert "ExamProctor_Restore_macOS.sh" in dash_src


def test_windows_service_backup_and_uninstall_restore_hardening():
    """Verify services_backup.json snapshot/restore, safe *Action fallback, and unconditional --uninstall-restore."""
    win_svc = (PROJECT_ROOT / "client_agent" / "windows_service.py").read_text(encoding="utf-8")
    assert "services_backup.json" in win_svc
    assert 'if "--uninstall-restore" in args:' in win_svc
    uninstall_block = win_svc.split('if "--uninstall-restore" in args:')[1].split('if "--recover-boot" in args:')[0]
    assert 'coord._run_op("restore_all", ckpt)' in uninstall_block
    assert 'if ckpt.get("exam_active"):' not in uninstall_block
    # Multi-choice ThreeFingerTapAction/FourFingerTapAction must NOT be blindly overwritten to 1 when backup is missing
    assert '"ThreeFingerTapAction", "FourFingerTapAction"' not in win_svc.split('if kname.endswith("Enabled")')[1].split('except OSError:')[0]

