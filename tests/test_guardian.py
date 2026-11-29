"""Offline tests for the independent Security Guardian. No Qt, config writes or network."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import access_policy, guardian, outcome  # noqa: E402
from memory import config_manager  # noqa: E402


class GuardianTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.old_stop, self.old_audit = guardian.STOP_PATH, guardian.AUDIT_PATH
        guardian.set_state_path(base / "guardian_state.json")
        guardian.set_audit_path(base / "guardian_audit.jsonl")
        guardian._stop, guardian._stop_reason = False, ""
        self.config_patch = patch.object(config_manager, "get_plugin_config", return_value={})
        self.config_patch.start()

    def tearDown(self):
        guardian._stop, guardian._stop_reason = False, ""
        guardian.set_state_path(self.old_stop)
        guardian.set_audit_path(self.old_audit)
        self.config_patch.stop()
        self.tmp.cleanup()

    def test_baseline_rules_cannot_be_relaxed_by_config(self):
        with patch.object(config_manager, "get_plugin_config", return_value={
                "rules": [{"tool": "guardian", "action": "disable", "decision": "allow"}],
                "sources": {"voice": "allow"}}):
            verdict = guardian.decide("voice", "guardian", {"action": "disable"})
        self.assertEqual(verdict.decision, "deny")
        self.assertEqual(verdict.authority, "baseline")
        self.assertIn("cannot be disabled", verdict.reason)

    def test_stored_allow_cannot_weaken_baseline_confirm(self):
        with patch.object(config_manager, "get_plugin_config", return_value={
                "rules": [{"tool": "mcp_tools", "action": "call", "decision": "allow"}]}):
            verdict = guardian.decide("voice", "mcp_tools", {"action": "call"})
        self.assertEqual(verdict.decision, "confirm")

    def test_policy_deny_is_still_enforced(self):
        with patch.object(config_manager, "get_plugin_config", return_value={"default": "deny"}):
            verdict = guardian.decide("voice", "routines", {"action": "list"})
        self.assertEqual(verdict.decision, "deny")
        self.assertEqual(verdict.authority, "policy")

    def test_emergency_stop_blocks_tools_but_keeps_status_reads(self):
        self.assertTrue(guardian.emergency_stop("test stop"))
        self.assertEqual(guardian.decide("voice", "computer_control", {}).decision, "deny")
        self.assertEqual(guardian.decide("phone", "guardian_status", {}).decision, "allow")
        self.assertIn("test stop", guardian.status()["reason"])
        self.assertFalse(guardian.emergency_stop("again"))

    def test_stop_survives_a_reload_and_resume_needs_a_reason(self):
        guardian.emergency_stop("persist me")
        guardian._load_stop()
        self.assertTrue(guardian.engaged())
        self.assertFalse(guardian.resume("x"))       # too short
        self.assertTrue(guardian.resume("operator approved"))
        self.assertFalse(guardian.engaged())

    def test_guard_denies_without_executing_and_confirm_parks_once(self):
        ran = []
        with patch.object(config_manager, "get_plugin_config", return_value={"default": "deny"}):
            result = guardian.guard("voice", "computer_control", {},
                                    run=lambda: ran.append(1), audit=False)
        self.assertFalse(result.allowed)
        self.assertTrue(result.response.startswith("status=failed"))
        self.assertEqual(ran, [])

        with patch.object(config_manager, "get_plugin_config", return_value={}), \
                patch("core.confirm.request", side_effect=lambda **kw: "[CONFIRMATION_PENDING] asked") as ask:
            result = guardian.guard("phone", "mcp_tools",
                                    {"action": "call", "confirmed": "yes"},
                                    run=lambda: ran.append(1), audit=False)
        self.assertFalse(result.allowed)
        self.assertEqual(ran, [])
        self.assertIn("CONFIRMATION_PENDING", result.response)
        self.assertTrue(ask.call_args.kwargs["key"].startswith("guardian:"))

    def test_guard_allow_runs_exactly_once(self):
        ran = []
        with patch.object(config_manager, "get_plugin_config", return_value={}):
            result = guardian.guard("voice", "routines", {"action": "list"},
                                    run=lambda: ran.append("ran") or "status=done", audit=False)
        self.assertTrue(result.allowed)
        self.assertEqual(ran, ["ran"])
        self.assertEqual(result.response, "status=done")

    def test_audit_never_records_argument_values(self):
        secret = "sk-guardian-secret-must-not-appear"
        with patch.object(config_manager, "get_plugin_config", return_value={}):
            guardian.guard("voice", "mcp_tools",
                           {"action": "call", "api_key": secret}, run=None, audit=True)
        line = Path(guardian.AUDIT_PATH).read_text(encoding="utf-8")
        self.assertIn("mcp_tools", line)
        self.assertNotIn(secret, line)

    def test_status_is_redacted(self):
        data = guardian.status()
        self.assertIn("engaged", data)
        self.assertIn("baseline_rules", data)
        self.assertNotIn("api_key", str(data))


if __name__ == "__main__":
    unittest.main()
