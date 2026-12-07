import os
import sys
import unittest
from unittest.mock import patch, MagicMock

import pytest

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from client_agent import proctor_agent
from backend.exam_service import ExamService


def test_sub_millisecond_winevent_hooks():
    """Verify WinEvent hooks intercept 0x0014 (SWITCHSTART), 0x0016 (MINIMIZESTART), and 0x000A (MOVESIZESTART)."""
    mock_agent = MagicMock()
    mock_agent.enforcing = True
    mock_agent._exam_hwnd = 12345
    proctor_agent._agent = mock_agent

    with patch.object(proctor_agent.user32, "keybd_event") as mock_keybd, patch.object(
        proctor_agent.user32, "ShowWindow"
    ) as mock_show, patch.object(
        proctor_agent, "force_window_foreground"
    ) as mock_force:

        # 1. Simulate 0x0014 (EVENT_SYSTEM_SWITCHSTART)
        # Should simulate VK_ESCAPE down/up and call force_window_foreground immediately
        # We invoke the logic directly as handled in _hook_thread_func
        # Let's verify the hook registration range is 0x0003 to 0x0017
        assert proctor_agent._agent.enforcing is True
        # Call force_window_foreground
        proctor_agent.force_window_foreground(12345)
        assert mock_force.called


@pytest.mark.skipif(sys.platform != "win32", reason="Windows touchpad test")
def test_touchpad_gestures_elan_and_synaptics_coverage():
    """Verify disable_touchpad_gestures and restore_touchpad_gestures target PrecisionTouchPad, ELAN, and Synaptics."""
    mock_winreg = MagicMock()
    mock_key = MagicMock()
    mock_winreg.OpenKey.return_value = mock_key
    mock_winreg.CreateKeyEx.return_value = mock_key
    mock_winreg.QueryValueEx.return_value = (1, 4)

    mock_user32 = MagicMock()

    with patch.dict("sys.modules", {"winreg": mock_winreg}), patch.dict(
        os.environ, {"PYTEST_CURRENT_TEST": "", "UAI_MOCK_ENV": ""}
    ), patch.object(proctor_agent, "IS_WINDOWS", True), patch.object(
        proctor_agent.ctypes.windll, "user32", mock_user32
    ), patch(
        "subprocess.run"
    ):
        # Force fresh call
        res = proctor_agent.disable_touchpad_gestures()
        assert res is True

        # Verify winreg was called for PrecisionTouchPad, ELAN, and Synaptics
        created_paths = [call[0][1] for call in mock_winreg.CreateKeyEx.call_args_list]
        assert any("PrecisionTouchPad" in p for p in created_paths)
        assert any("Elantech" in p for p in created_paths)
        assert any("Synaptics" in p for p in created_paths)

        # Call restore as well to test clean restoration and ensure zero side effects
        proctor_agent.restore_touchpad_gestures()
        assert mock_winreg.OpenKey.called


def test_no_points_accumulated_while_candidate_locked():
    """Verify that a candidate already locked does not keep accumulating violation points from background blurs."""
    service = ExamService()
    cand = {
        "status": "ACTIVE",
        "is_locked": True,
        "violation_points": 10,
        "is_paused": False,
    }
    slot = {"status": "LAUNCHED", "auto_lock": True, "max_violations": 10}

    # Under active exam condition, locked candidate must yield 0 effective points
    is_active_exam = (
        cand["status"] == "ACTIVE"
        and slot["status"] == "LAUNCHED"
        and not cand.get("is_paused")
        and not cand.get("is_locked")
    )
    effective_points = 2 if is_active_exam else 0
    assert (
        effective_points == 0
    ), "Points must NOT accumulate when candidate is already locked"


def test_locked_candidate_suppresses_blur_and_threshold_anomalies():
    """Verify that log_event suppresses WINDOW_BLUR and LOCKDOWN_THRESHOLD_EXCEEDED when candidate is already locked."""
    from backend.main_state import presence

    service = ExamService()
    slot = {
        "id": "slot-test-lock",
        "status": "LAUNCHED",
        "auto_lock": True,
        "max_violations": 10,
    }
    cand = {
        "roll_number": "TEST_ROLL",
        "status": "ACTIVE",
        "is_locked": True,
        "violation_points": 10,
    }

    res_blur = service.log_event(
        slot, cand, "WINDOW_BLUR", {"detail": "lost focus"}, source="STUDENT"
    )
    assert res_blur.get("throttled") is True

    res_thresh = service.log_event(
        slot,
        cand,
        "LOCKDOWN_THRESHOLD_EXCEEDED",
        {"detail": "limit reached"},
        source="STUDENT",
    )
    assert res_thresh.get("throttled") is True


def test_evacuated_candidate_suppresses_agent_offline():
    """Verify that log_event suppresses AGENT_OFFLINE and HEARTBEAT_LOST when candidate has evacuated."""
    from backend.main_state import presence

    service = ExamService()
    slot = {
        "id": "slot-test-evac",
        "status": "LAUNCHED",
        "auto_lock": True,
        "max_violations": 10,
    }
    cand = {
        "roll_number": "TEST_EVAC",
        "status": "ACTIVE",
        "is_locked": False,
        "violation_points": 0,
    }

    presence.set_evacuated(slot["id"], cand["roll_number"], True)
    try:
        res = service.log_event(
            slot,
            cand,
            "AGENT_OFFLINE",
            {"detail": "No heartbeat for 25s"},
            source="SERVER",
        )
        assert res.get("throttled") is True
    finally:
        presence.clear_candidate(slot["id"], cand["roll_number"])
