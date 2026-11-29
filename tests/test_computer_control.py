"""Offline tests for the governed computer-control capability boundary.

No real driver, Qt, camera or network is touched.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import access_policy, computer_control as pc, guardian, outcome  # noqa: E402
from memory import config_manager  # noqa: E402
from plugins import _hand_gesture_core as gestures  # noqa: E402


class ComputerControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_stop, self.old_audit = guardian.STOP_PATH, guardian.AUDIT_PATH
        guardian.set_state_path(Path(self.tmp.name) / "state.json")
        guardian.set_audit_path(Path(self.tmp.name) / "audit.jsonl")
        guardian._stop, guardian._stop_reason = False, ""
        self.cfg = patch.object(config_manager, "get_plugin_config", return_value={})
        self.cfg.start()

    def tearDown(self):
        guardian._stop, guardian._stop_reason = False, ""
        guardian.set_state_path(self.old_stop)
        guardian.set_audit_path(self.old_audit)
        self.cfg.stop()
        self.tmp.cleanup()

    def test_shipped_capabilities_are_registered_with_a_risk(self):
        caps = {row["name"]: row for row in pc.capabilities()}
        self.assertEqual(caps["media_next"]["risk"], "low")
        self.assertEqual(caps["screenshot"]["risk"], "medium")
        self.assertEqual(caps["close_app"]["risk"], "high")
        self.assertEqual(caps["screenshot"]["tool"], "computer_control")
        self.assertGreaterEqual(len(caps), 10)

    def test_low_risk_runs_once_when_policy_allows(self):
        ran = []
        result = pc.invoke("media_next", lambda: ran.append(1) or "played",
                           source="background")
        self.assertTrue(result.allowed)
        self.assertEqual(ran, [1])

    def test_medium_risk_is_confirm_gated_and_never_runs_inline(self):
        ran = []
        with patch("core.confirm.request", side_effect=lambda **kw: "[CONFIRMATION_PENDING]") as ask:
            result = pc.invoke("screenshot", lambda: ran.append(1), source="background")
        self.assertFalse(result.allowed)
        self.assertEqual(ran, [])
        self.assertIn("CONFIRMATION_PENDING", result.response)
        self.assertTrue(ask.call_args.kwargs["key"].startswith("pc:screenshot:"))
        self.assertIn("background", ask.call_args.kwargs["detail"])

    def test_high_risk_stays_confirm_even_when_stored_policy_allows(self):
        with patch.object(config_manager, "get_plugin_config", return_value={
                "rules": [{"tool": "computer_control", "action": "close_app",
                           "decision": "allow"}]}):
            verdict = pc.authorize("close_app", "voice")
        self.assertEqual(verdict.decision, "confirm")
        self.assertEqual(verdict.authority, "capability_risk")

    def test_policy_deny_and_emergency_stop_are_enforced(self):
        with patch.object(config_manager, "get_plugin_config", return_value={"default": "deny"}):
            self.assertEqual(pc.authorize("media_next", "voice").decision, "deny")
        with patch.object(guardian, "engaged", return_value=True):
            self.assertEqual(pc.authorize("media_next", "voice").decision, "deny")

    def test_model_written_confirmed_cannot_open_the_gate(self):
        ran = []
        with patch("core.confirm.request", side_effect=lambda **kw: "[CONFIRMATION_PENDING]"):
            result = pc.invoke("screenshot", lambda: ran.append(1),
                               {"confirmed": "yes"}, source="background")
        self.assertEqual(ran, [])
        self.assertFalse(result.allowed)

    def test_unknown_capability_fails_closed(self):
        ran = []
        result = pc.invoke("format_disk", lambda: ran.append(1))
        self.assertFalse(result.allowed)
        self.assertTrue(result.response.startswith("status=failed"))
        self.assertEqual(ran, [])

    def test_gesture_scene_uses_the_governed_boundary(self):
        with patch.object(pc, "invoke", return_value=access_policy.GuardResult(
                True, "next_track")) as invoke:
            self.assertEqual(gestures._run_action("next_track"), "next_track")
        self.assertEqual(invoke.call_args.args[0], "media_next")
        self.assertEqual(invoke.call_args.kwargs["source"], "background")

        with patch.object(pc, "invoke", return_value=access_policy.GuardResult(
                False, "status=failed not allowed")):
            self.assertIn("not allowed", gestures._run_action("screenshot"))
        self.assertEqual(gestures._run_action("stop"), "asked the assistant to stop")

    def test_status_is_bounded_and_redacted(self):
        data = pc.status()
        self.assertIn("capabilities", data)
        self.assertIn("emergency_stop", data)
        self.assertNotIn("api_key", str(data))


if __name__ == "__main__":
    unittest.main()
