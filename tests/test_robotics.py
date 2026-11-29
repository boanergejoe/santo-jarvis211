"""Offline tests for declared-only robotics adapters. No hardware, Qt or network."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import access_policy, guardian, robotics  # noqa: E402
from plugins import robotics as plugin  # noqa: E402


class RoboticsTests(unittest.TestCase):
    def setUp(self):
        self.old = dict(robotics._TRANSPORTS)
        robotics._TRANSPORTS.clear()

    def tearDown(self):
        robotics._TRANSPORTS.clear()
        robotics._TRANSPORTS.update(self.old)

    def test_all_adapters_start_unavailable_and_unverified(self):
        data = robotics.status()
        self.assertEqual(len(data["adapters"]), 4)
        self.assertTrue(all(not row["available"] for row in data["adapters"]))
        self.assertTrue(all(not row["verified"] for row in data["adapters"]))
        self.assertTrue(all(not row["observed"] for row in data["adapters"]))
        self.assertEqual(data["transport"], "declared_only")

    def test_no_transport_means_no_call_and_no_fabricated_state(self):
        calls = []
        robotics.register_transport("ros2", lambda *a: calls.append(a))
        robotics._TRANSPORTS.clear()
        text = robotics.invoke("ros2", "read")
        self.assertIn("status=unverified", text)
        self.assertEqual(calls, [])

    def test_unknown_adapter_fails_closed(self):
        self.assertTrue(robotics.invoke("laser", "read").startswith("status=failed"))

    def test_registered_read_uses_the_guardian_once(self):
        calls = []
        robotics.register_transport("home_assistant",
                                    lambda name, action, params: calls.append((name, action)) or "ok")
        def run_gate(src, action, params, run=None, audit=False):
            return access_policy.GuardResult(True, run() if run else "")

        with patch.object(guardian, "guard", side_effect=run_gate) as guard:
            text = robotics.invoke("home_assistant", "read", source="voice")
        self.assertEqual(calls, [("home_assistant", "read")])
        self.assertEqual(guard.call_count, 1)
        self.assertEqual(text, "ok")

    def test_actuation_is_always_confirm_gated(self):
        calls = []
        robotics.register_transport("mqtt", lambda *a: calls.append(a) or "ok")
        with patch.object(guardian, "decide", return_value=guardian.Verdict(
                "allow", "ok", "voice", "robotics", "turn_on")), \
                patch("core.confirm.request", side_effect=lambda **kw: "[CONFIRMATION_PENDING]"):
            text = robotics.invoke("mqtt", "turn_on")
        self.assertIn("CONFIRMATION_PENDING", text)
        self.assertEqual(calls, [])

    def test_transport_registration_is_code_level(self):
        with self.assertRaises(ValueError):
            robotics.register_transport("unknown", lambda *a: "x")
        with self.assertRaises(ValueError):
            robotics.register_transport("ros2", "not callable")

    def test_plugin_status_never_claims_hardware_verified(self):
        text = plugin.run({"action": "status"})
        self.assertIn("action=robotics", text)
        self.assertIn("verified=false", text)
        self.assertNotIn("connected=true", text)


if __name__ == "__main__":
    unittest.main()
