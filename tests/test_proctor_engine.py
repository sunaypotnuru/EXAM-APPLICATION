import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# Add project roots
sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
)
sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "client_agent"))
)

import proctor_agent
import proctor_agent_posix
from exam_service import EVENT_RULES, service


class TestClientAgentProctoring(unittest.TestCase):
    def test_blacklisted_processes(self):
        # AI assistants
        self.assertTrue(proctor_agent.is_blacklisted_process("chatgpt.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("claude.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("copilot.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("deepseek.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("opendevin.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("devin.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("claude-code.exe"))

        # Communication
        self.assertTrue(proctor_agent.is_blacklisted_process("discord.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("telegram.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("whatsapp.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("teams.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("slack.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("zoom.exe"))

        # Remote tools
        self.assertTrue(proctor_agent.is_blacklisted_process("anydesk.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("teamviewer.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("rustdesk.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("parsec.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("vncviewer.exe"))

        # Screen recorders
        self.assertTrue(proctor_agent.is_blacklisted_process("obs64.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("bandicam.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("camtasia.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("sharex.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("snippingtool.exe"))

        # Auto-clickers & automation
        self.assertTrue(proctor_agent.is_blacklisted_process("autoclicker.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("opautoclicker.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("speedautoclicker.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("gsautoclicker.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("tinytask.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("tgmacro.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("macrorecorder.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("cheatengine-x86_64.exe"))

        # Browsers
        self.assertTrue(proctor_agent.is_blacklisted_process("firefox.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("msedge.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("brave.exe"))
        self.assertTrue(proctor_agent.is_blacklisted_process("tor.exe"))

    def test_posix_blacklist(self):
        self.assertTrue(
            proctor_agent_posix.is_blacklisted_posix(
                "autoclicker", "/usr/bin/autoclicker"
            )
        )
        self.assertTrue(
            proctor_agent_posix.is_blacklisted_posix("tinytask", "/usr/bin/tinytask")
        )
        self.assertTrue(
            proctor_agent_posix.is_blacklisted_posix(
                "chatgpt", "/Applications/ChatGPT.app/Contents/MacOS/ChatGPT"
            )
        )
        self.assertTrue(
            proctor_agent_posix.is_blacklisted_posix("discord", "/usr/bin/discord")
        )
        self.assertTrue(proctor_agent_posix.is_blacklisted_posix("obs", "/usr/bin/obs"))


class TestBackendThreatEngine(unittest.TestCase):
    def test_event_rules_anomalies(self):
        new_anomalies = [
            "NO_FACE",
            "MULTIPLE_FACES",
            "LOOKING_AWAY",
            "AUDIO_ANOMALY",
            "VOICE_DETECTED",
            "DEVTOOLS_OPENED",
            "MULTI_MONITOR",
            "CLIPBOARD_BURST",
            "CAMERA_BLOCKED",
            "FACULTY_WARNING",
            "INVIGILATOR_WARNING",
            "LOCKDOWN_THRESHOLD_EXCEEDED",
        ]
        for anomaly in new_anomalies:
            self.assertIn(
                anomaly, EVENT_RULES, f"{anomaly} should be classified in EVENT_RULES"
            )
            sev, pts, label = EVENT_RULES[anomaly]
            self.assertIn(sev, ["LOW", "MEDIUM", "HIGH", "CRITICAL"])
            self.assertIsInstance(pts, int)
            self.assertIsInstance(label, str)

        # Check severity requirements specifically
        self.assertEqual(EVENT_RULES["NO_FACE"][0], "HIGH")
        self.assertEqual(EVENT_RULES["MULTIPLE_FACES"][0], "CRITICAL")
        self.assertEqual(EVENT_RULES["LOOKING_AWAY"][0], "MEDIUM")
        self.assertEqual(EVENT_RULES["AUDIO_ANOMALY"][0], "MEDIUM")
        self.assertEqual(EVENT_RULES["DEVTOOLS_OPENED"][0], "CRITICAL")
        self.assertEqual(EVENT_RULES["MULTI_MONITOR"][0], "CRITICAL")
        self.assertEqual(EVENT_RULES["CLIPBOARD_BURST"][0], "HIGH")

    def test_risk_score_calculation(self):
        # 1. Base clean candidate test
        risk = service.calculate_risk_score("test_slot_123", "ROLL_CLEAN")
        self.assertEqual(risk["score"], 0)
        self.assertEqual(risk["level"], "LOW")

        # 2. Simulated high-threat candidate
        mock_telemetry = [
            {"severity": "CRITICAL", "timestamp": "2026-11-18T16:00:00Z"},
            {"severity": "CRITICAL", "timestamp": "2026-11-18T16:01:00Z"},
            {"severity": "HIGH", "timestamp": "2026-11-18T16:02:00Z"},
            {"severity": "HIGH", "timestamp": "2026-11-18T16:03:00Z"},
            {"severity": "MEDIUM", "timestamp": "2026-11-18T16:04:00Z"},
        ]
        with patch("database.repo.select", return_value=mock_telemetry):
            risk_high = service.calculate_risk_score("test_slot_123", "ROLL_SUSPICIOUS")
            self.assertGreaterEqual(risk_high["score"], 70)
            self.assertIn(risk_high["level"], ["HIGH", "CRITICAL"])
            self.assertEqual(risk_high["breakdown"]["critical"], 2)
            self.assertEqual(risk_high["breakdown"]["high"], 2)
            self.assertEqual(risk_high["breakdown"]["medium"], 1)

    def test_send_warning_broadcast(self):
        slot = {"id": "s_100", "faculty_in_charge": "Prof. Smith"}
        cand = {"roll_number": "ROLL_42", "full_name": "Test Student"}
        actor = {
            "email": "prof@univ.edu",
            "full_name": "Prof. Smith",
            "role": "FACULTY",
        }

        with patch.object(service, "require_slot", return_value=slot), patch.object(
            service, "_assert_actor_slot_access"
        ), patch.object(service, "get_candidate", return_value=cand), patch.object(
            service, "log_event"
        ), patch.object(
            service, "audit"
        ), patch(
            "database.repo.insert"
        ), patch(
            "events.hub.send_student"
        ) as mock_send_student:

            res = service.send_warning(
                "s_100", "ROLL_42", "Cease looking away from screen.", actor
            )
            self.assertTrue(res["success"])
            self.assertEqual(res["roll_number"], "ROLL_42")
            mock_send_student.assert_called_once()
            args, kwargs = mock_send_student.call_args
            self.assertEqual(args[0], "s_100")
            self.assertEqual(args[1], "ROLL_42")
            self.assertEqual(args[2], "warning")
            self.assertEqual(kwargs["message"], "Cease looking away from screen.")


if __name__ == "__main__":
    unittest.main()
