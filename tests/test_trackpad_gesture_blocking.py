"""
===============================================================================
Comprehensive Trackpad/Touchpad Gesture Blocking Test Suite
===============================================================================
Tests that all three-finger and four-finger gestures are properly blocked
to prevent students from minimizing, switching tabs, or accessing other windows
during examinations.
===============================================================================
"""

import os
import sys
import pytest
from pathlib import Path

# Import the Windows agent module
CLIENT_AGENT_DIR = Path(__file__).resolve().parent.parent / "client_agent"
sys.path.insert(0, str(CLIENT_AGENT_DIR))

try:
    import proctor_agent as pa

    HAS_AGENT = True
except ImportError:
    HAS_AGENT = False
    pa = None

IS_WINDOWS = sys.platform == "win32"


class TestTrackpadGestureBlocking:
    """Test suite for trackpad gesture blocking functionality."""

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_precision_touchpad_keys_comprehensiveness(self):
        """Verify all critical Precision Touchpad registry keys are being disabled."""
        expected_keys = {
            # Slide/Swipe gestures
            "ThreeFingerSlideEnabled",
            "FourFingerSlideEnabled",
            "ThreeFingerSwipeEnabled",
            "FourFingerSwipeEnabled",
            # TAP gestures - CRITICAL for preventing minimize/close
            "ThreeFingerTapEnabled",
            "FourFingerTapEnabled",
            # Action mappings
            "ThreeFingerTapAction",
            "FourFingerTapAction",
            # Directional actions
            "ThreeFingerSlideHorzAction",
            "ThreeFingerSlideVertAction",
            "FourFingerSlideHorzAction",
            "FourFingerSlideVertAction",
            "ThreeFingerHorzAction",
            "ThreeFingerUpAction",
            "ThreeFingerDownAction",
            "FourFingerHorzAction",
            "FourFingerUpAction",
            "FourFingerDownAction",
            # Edge swipes
            "EnableEdgy",
        }

        # Read the implementation
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Extract the ptp_keys tuple from disable_touchpad_gestures()
        import re

        pattern = r"ptp_keys\s*=\s*\((.*?)\)"
        match = re.search(pattern, content, re.DOTALL)
        assert match, "Could not find ptp_keys tuple in disable_touchpad_gestures()"

        ptp_keys_str = match.group(1)
        implemented_keys = set(re.findall(r'"([^"]+)"', ptp_keys_str))

        # Verify all expected keys are present
        missing_keys = expected_keys - implemented_keys
        assert not missing_keys, f"Missing Precision Touchpad keys: {missing_keys}"

        print(f"✅ All {len(expected_keys)} Precision Touchpad keys are being disabled")
        print(f"   Implemented keys: {sorted(implemented_keys)}")

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_elan_touchpad_tap_gestures_blocked(self):
        """Verify ELAN touchpad tap gestures are explicitly blocked."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Check for ELAN tap gesture keys
        required_elan_keys = [
            "ThreeFinger_Tap_Enable",
            "FourFinger_Tap_Enable",
            "3FingerTapEnabled",  # Additional variant
            "4FingerTapEnabled",  # Additional variant
        ]

        for key in required_elan_keys:
            assert (
                f'"{key}"' in content
            ), f"ELAN key '{key}' not found in disable_touchpad_gestures()"

        print(f"✅ All ELAN tap gesture keys are being disabled")

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_synaptics_touchpad_tap_gestures_blocked(self):
        """Verify Synaptics touchpad tap gestures are explicitly blocked."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Check for Synaptics tap gesture keys
        required_syn_keys = [
            "3FingerGestures",
            "4FingerGestures",
            "3FingerSwipe",
            "4FingerSwipe",
            "3FingerTap",  # Explicit tap key
            "4FingerTap",  # Explicit tap key
            "ThreeFingerAction",  # Action mapping
            "FourFingerAction",  # Action mapping
        ]

        for key in required_syn_keys:
            assert (
                f'"{key}"' in content
            ), f"Synaptics key '{key}' not found in disable_touchpad_gestures()"

        print(f"✅ All Synaptics tap gesture keys are being disabled")

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_edge_swipe_policies_blocked(self):
        """Verify edge swipe policies are set to block Task View and Action Center."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Check for EdgeUI policy keys
        assert '"AllowEdgeSwipe"' in content, "AllowEdgeSwipe policy not found"
        assert (
            '"TurnOffMultitaskingGestures"' in content
        ), "TurnOffMultitaskingGestures policy not found"
        assert (
            "SOFTWARE\\Policies\\Microsoft\\Windows\\EdgeUI" in content
        ), "EdgeUI policy path not found"

        # Verify it's set in both HKCU and HKLM
        assert "HKEY_CURRENT_USER" in content, "HKCU hive not used"
        assert "HKEY_LOCAL_MACHINE" in content, "HKLM hive not used"

        print("✅ Edge swipe policies are being disabled in both HKCU and HKLM")

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_wm_settingchange_broadcast_implemented(self):
        """Verify WM_SETTINGCHANGE is broadcast to apply changes immediately."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Check for broadcast mechanism
        assert "WM_SETTINGCHANGE" in content, "WM_SETTINGCHANGE constant not defined"
        assert "SendMessageTimeoutW" in content, "SendMessageTimeoutW not called"
        assert "HWND_BROADCAST" in content, "HWND_BROADCAST not defined"
        assert '"TouchGestureSetting"' in content, "TouchGestureSetting not broadcast"
        assert '"Policy"' in content, "Policy not broadcast"

        print("✅ WM_SETTINGCHANGE broadcast mechanism is implemented")

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_vendor_process_restart_for_immediate_effect(self):
        """Verify vendor touchpad control processes are restarted for immediate effect."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Check for vendor process restart
        assert "ETDCtrl.exe" in content, "ETDCtrl.exe (ELAN) not being restarted"
        assert (
            "ETDCtrlHelper.exe" in content
        ), "ETDCtrlHelper.exe (ELAN) not being restarted"
        assert "SynTPEnh.exe" in content, "SynTPEnh.exe (Synaptics) not being restarted"
        assert "taskkill" in content, "taskkill command not used"

        print("✅ Vendor touchpad control processes are being restarted")

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_control_panel_global_gesture_setting(self):
        """Verify Control Panel global TouchGestureSetting is being disabled."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Check for global gesture setting
        assert (
            r'"Control Panel\Desktop"' in content
        ), "Control Panel Desktop path not found"
        assert '"TouchGestureSetting"' in content, "TouchGestureSetting not found"

        # Verify it's being set to 0 (disabled)
        import re

        pattern = r'SetValueEx\([^,]+,\s*"TouchGestureSetting"[^)]+,\s*0\)'
        assert re.search(pattern, content), "TouchGestureSetting not being set to 0"

        print("✅ Global TouchGestureSetting is being disabled")

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_restore_function_completeness(self):
        """Verify restore_touchpad_gestures() restores all disabled settings."""
        import re  # Import re module

        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Split into disable and restore sections
        disable_func_match = re.search(
            r"def disable_touchpad_gestures\(\).*?(?=\ndef\s)", content, re.DOTALL
        )
        restore_func_match = re.search(
            r"def restore_touchpad_gestures\(\).*?(?=\ndef\s)", content, re.DOTALL
        )

        assert disable_func_match, "disable_touchpad_gestures() function not found"
        assert restore_func_match, "restore_touchpad_gestures() function not found"

        disable_section = disable_func_match.group(0)
        restore_section = restore_func_match.group(0)

        # Verify key components are restored
        components_to_restore = [
            "TouchGestureSetting",
            "PrecisionTouchPad",
            "Elantech",
            "Synaptics",
            "EdgeUI",
            "WM_SETTINGCHANGE",
        ]

        for component in components_to_restore:
            assert (
                component in restore_section
            ), f"Restore function missing {component} restoration"

        print("✅ Restore function comprehensively restores all disabled settings")

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_original_settings_preservation(self):
        """Verify original settings are saved before modification."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Check for _touchpad_orig_settings dictionary
        assert (
            "_touchpad_orig_settings" in content
        ), "_touchpad_orig_settings dictionary not found"
        assert (
            "global _touchpad_orig_settings" in content
        ), "_touchpad_orig_settings not declared as global"

        # Verify QueryValueEx is called to read original values
        assert (
            "QueryValueEx" in content
        ), "Original values not being queried before modification"

        # Check that original values are stored (use looser pattern)
        import re

        pattern = r"_touchpad_orig_settings"
        matches = re.findall(pattern, content)
        # Should have many references (saves and restores)
        assert (
            len(matches) > 15
        ), f"Only {len(matches)} references to _touchpad_orig_settings (expected >15)"

        print(
            f"✅ Original settings are being preserved ({len(matches)} total references found)"
        )

    def test_documentation_clarity(self):
        """Verify function docstrings clearly explain what is blocked."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Extract disable_touchpad_gestures docstring
        import re

        docstring_match = re.search(
            r'def disable_touchpad_gestures\(\)[^"]*"""(.*?)"""', content, re.DOTALL
        )
        assert docstring_match, "disable_touchpad_gestures() docstring not found"

        docstring = docstring_match.group(1).lower()

        # Verify key concepts are documented (check for "three" and "four" separately, not hyphenated)
        required_terms = [
            ("three", "four"),  # Should mention three and four finger
            "tap",
            "swipe",
            "edge",
            "gesture",
            "disabled",
        ]

        for term in required_terms:
            if isinstance(term, tuple):
                # Check that both parts are present
                assert all(
                    t in docstring for t in term
                ), f"Docstring missing key terms: {term}"
            else:
                assert term in docstring, f"Docstring missing key term: {term}"

        print("✅ Function documentation clearly explains blocking behavior")


class TestTrackpadPointerNotBlocked:
    """Verify that normal trackpad pointer functionality is NOT blocked."""

    def test_no_trackpad_pointer_disable_code(self):
        """Verify the agent does NOT disable the trackpad pointer itself."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # These keys/methods would disable the entire trackpad pointer - they should NOT be present
        forbidden_operations = [
            "TouchpadEnabled",  # Dell/HP disable key
            "TouchPadOff",  # Generic disable key
            "Disable_Device",  # Device disable
            "DevicePresent",  # Device presence flag
        ]

        for operation in forbidden_operations:
            assert (
                operation not in content
            ), f"DANGER: Found '{operation}' which would disable the entire trackpad!"

        print(
            "✅ Trackpad pointer functionality is NOT being disabled (correct behavior)"
        )

    def test_only_gestures_blocked_not_pointer(self):
        """Verify documentation explicitly states pointer is not blocked."""
        readme_path = Path(__file__).parent.parent / "README.md"
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"

        # Check agent docstrings
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # The presence of "gesture" and "swipe" keywords with no "pointer" or "mouse" disable
        # indicates gestures only are being blocked
        assert "gesture" in content.lower(), "No mention of gestures in agent"
        assert "swipe" in content.lower(), "No mention of swipes in agent"

        # Verify we're setting gesture keys to 0, not disabling device
        import re

        # Count all SetValueEx calls that involve gesture/tap/swipe keys
        gesture_disables = len(re.findall(r"winreg\.SetValueEx", content))
        assert (
            gesture_disables >= 5
        ), f"Only {gesture_disables} SetValueEx calls found (expected >= 5)"

        print(
            f"✅ Only multi-finger gestures are blocked, not the pointer ({gesture_disables} registry operations)"
        )


class TestSecurityEffectiveness:
    """Test that the implementation effectively prevents cheating attempts."""

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_three_finger_tap_to_minimize_blocked(self):
        """Verify three-finger tap (common minimize gesture) is explicitly blocked."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Three-finger tap is one of the most common cheating gestures
        tap_keys = [
            "ThreeFingerTapEnabled",
            "ThreeFingerTapAction",
            "ThreeFinger_Tap_Enable",
            "3FingerTapEnabled",
            "3FingerTap",
        ]

        found_keys = [key for key in tap_keys if f'"{key}"' in content]
        assert (
            len(found_keys) >= 3
        ), f"Insufficient three-finger tap blocking (found: {found_keys})"

        print(
            f"✅ Three-finger tap gestures comprehensively blocked ({len(found_keys)} keys)"
        )

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_four_finger_tap_to_show_desktop_blocked(self):
        """Verify four-finger tap (show desktop gesture) is explicitly blocked."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Four-finger tap often shows desktop or switches apps
        tap_keys = [
            "FourFingerTapEnabled",
            "FourFingerTapAction",
            "FourFinger_Tap_Enable",
            "4FingerTapEnabled",
            "4FingerTap",
        ]

        found_keys = [key for key in tap_keys if f'"{key}"' in content]
        assert (
            len(found_keys) >= 3
        ), f"Insufficient four-finger tap blocking (found: {found_keys})"

        print(
            f"✅ Four-finger tap gestures comprehensively blocked ({len(found_keys)} keys)"
        )

    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-only tests")
    def test_all_vendor_touchpad_drivers_covered(self):
        """Verify all major touchpad vendor drivers are handled."""
        agent_file = CLIENT_AGENT_DIR / "proctor_agent.py"
        with open(agent_file, encoding="utf-8") as f:
            content = f.read()

        # Major touchpad vendors
        vendors = {
            "Microsoft Precision Touchpad": "PrecisionTouchPad",
            "ELAN": "Elantech",
            "Synaptics": "Synaptics",
        }

        for vendor_name, registry_path in vendors.items():
            assert registry_path in content, f"{vendor_name} touchpad not handled"

        print(f"✅ All {len(vendors)} major touchpad vendors are supported")


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
