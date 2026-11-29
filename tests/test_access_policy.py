"""Offline tests for the central permission authority and Security Engine.

No Qt, no network, no writes to the user's config. Config and confirmation are
patched at their module boundaries. Run: python tests/test_access_policy.py
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import access_policy, confirm, outcome, security  # noqa: E402
from memory import config_manager  # noqa: E402
from plugins import permission_policy  # noqa: E402


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.store = {}

    def patched(self):
        return (
            patch.object(config_manager, "get_plugin_config",
                         side_effect=lambda ns: dict(self.store.get(ns) or {})),
            patch.object(config_manager, "save_plugin_config",
                         side_effect=lambda ns, vals: self.store.setdefault(ns, {}).update(vals)),
        )

    def test_defaults_change_nothing(self):
        a, b = self.patched()
        with a, b:
            for source in access_policy.SOURCES:
                d = access_policy.decide(source, "computer_control", {"action": "click"})
                self.assertEqual(d.decision, "allow")

    def test_exact_rule_beats_wildcard(self):
        self.store[access_policy.NAMESPACE] = {"rules": [
            {"source": "*", "tool": "*", "action": "*", "decision": "deny"},
            {"source": "voice", "tool": "computer_control", "action": "click",
             "decision": "allow"},
        ]}
        a, b = self.patched()
        with a, b:
            self.assertEqual(access_policy.decide(
                "voice", "computer_control", {"action": "click"}).decision, "allow")
            self.assertEqual(access_policy.decide(
                "phone", "computer_control", {"action": "click"}).decision, "deny")

    def test_deny_beats_confirm_at_equal_specificity(self):
        self.store[access_policy.NAMESPACE] = {"rules": [
            {"tool": "file_controller", "action": "*", "decision": "confirm"},
            {"tool": "file_controller", "action": "delete", "decision": "deny"},
            {"tool": "file_controller", "action": "delete", "decision": "allow"},
        ]}
        a, b = self.patched()
        with a, b:
            d = access_policy.decide("voice", "file_controller", {"action": "delete"})
            self.assertEqual(d.decision, "deny")

    def test_unknown_source_is_conservative(self):
        a, b = self.patched()
        with a, b:
            self.assertEqual(access_policy.normalise_source("from a toaster"), "gateway")
            self.assertEqual(access_policy.decide("toaster", "x").source, "gateway")

    def test_corrupt_config_is_safe(self):
        with patch.object(config_manager, "get_plugin_config", side_effect=ValueError("broken")):
            self.assertEqual(access_policy.decide("voice", "x").decision, "allow")
            self.assertTrue(access_policy.status()["enabled"])

    def test_rules_snapshot_reflects_live_config_without_values(self):
        self.store[access_policy.NAMESPACE] = {"rules": [
            {"source": "phone", "tool": "mcp_tools", "action": "call",
             "decision": "deny"},
            "not a rule",
        ]}
        a, b = self.patched()
        with a, b:
            rules = access_policy.rules_snapshot()
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0], {"index": 0, "source": "phone",
                                    "tool": "mcp_tools", "action": "call",
                                    "decision": "deny"})

    def test_guard_allow_does_not_call_confirm(self):
        a, b = self.patched()
        with a, b, patch.object(confirm, "request") as ask:
            result = access_policy.guard("voice", "routines", {"action": "list"},
                                         run=lambda: "ran", audit=False)
            self.assertTrue(result.allowed)
            ask.assert_not_called()

    def test_guard_deny_does_not_execute(self):
        self.store[access_policy.NAMESPACE] = {"default": "deny"}
        a, b = self.patched()
        ran = []
        with a, b, patch.object(confirm, "request") as ask:
            result = access_policy.guard("voice", "computer_control", {},
                                         run=lambda: ran.append(1), audit=False)
            self.assertFalse(result.allowed)
            self.assertTrue(result.response.startswith("status=failed"))
            self.assertEqual(ran, [])
            ask.assert_not_called()

    def test_guard_confirm_uses_fresh_key_and_ignores_model_confirmed(self):
        keys = []
        self.store[access_policy.NAMESPACE] = {"default": "confirm"}
        a, b = self.patched()

        def fake_request(**kw):
            keys.append(kw["key"])
            return "[CONFIRMATION_PENDING] ..."

        with a, b, patch.object(confirm, "request", side_effect=fake_request):
            first = access_policy.guard("phone", "mcp_tools",
                                        {"action": "call", "confirmed": "yes"}, audit=False)
            second = access_policy.guard("phone", "mcp_tools",
                                         {"action": "call", "confirmed": "yes"}, audit=False)
            self.assertFalse(first.allowed)
            self.assertIn("CONFIRMATION_PENDING", first.response)
            self.assertEqual(len(keys), 2)
            self.assertNotEqual(keys[0], keys[1])
            for key in keys:
                self.assertTrue(key.startswith("policy:"))

    def test_audit_never_records_argument_values(self):
        secret = "sk-this-must-not-appear-anywhere"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy_audit.jsonl"
            a, b = self.patched()
            with a, b, patch.object(access_policy, "_audit_path", return_value=path):
                access_policy.guard("voice", "mcp_tools",
                                    {"action": "call", "api_key": secret}, audit=True)
            line = path.read_text(encoding="utf-8")
            self.assertIn("mcp_tools", line)
            self.assertNotIn(secret, line)

    def test_action_of_reads_action_or_mode(self):
        self.assertEqual(access_policy.action_of("dev_agent", {"mode": "BUILD"}), "build")
        self.assertEqual(access_policy.action_of("x", {}), "*")

    def test_trusted_source_context_is_bound_and_restored(self):
        before = access_policy.current_source()
        with access_policy.source_context("phone"):
            self.assertEqual(access_policy.current_source(), "phone")
        self.assertEqual(access_policy.current_source(), before)

    def test_unknown_trusted_source_is_conservative(self):
        with access_policy.source_context("from a toaster"):
            self.assertEqual(access_policy.current_source(), "gateway")


class SecurityFacadeTests(unittest.TestCase):
    def test_facade_exposes_primitives_and_redacted_status(self):
        self.assertIs(security.request_confirmation, confirm.request)
        self.assertIs(security.unwrap, outcome.unwrap)
        status = security.status()
        self.assertIn("confirmation_bound", status)
        self.assertIn("policy", status)
        self.assertNotIn("api_key", str(status))

    def test_snapshot_has_live_rules_and_names_only_credentials(self):
        fake = {
            "gemini_api_key": "abc123-secret-value",
            "providers": {"creds": {"OpenAI": {"api_key": "sk-live-value"}}},
            "plugin_config": {
                "voice_studio": {"api_key_env": "MY_PRIVATE_ENV", "url": "http://127.0.0.1:3900"},
                "notes_knowledge": {"notes": []},
            },
        }
        rules = {"rules": [{"source": "phone", "tool": "mcp_tools",
                            "action": "call", "decision": "deny"}]}
        with patch.object(config_manager, "load_api_keys", return_value=fake), \
             patch.object(config_manager, "get_plugin_config",
                          side_effect=lambda ns: dict(rules if ns == access_policy.NAMESPACE else {})):
            snap = security.snapshot()

        self.assertNotIn("confirmation_pending", snap)
        policy = snap["policy"]
        self.assertNotIn("audit_path", policy)
        self.assertEqual(policy["rules_list"][0]["decision"], "deny")
        names = [item["name"] for item in snap["credentials"]["items"]]
        self.assertEqual(names, ["Gemini", "OpenAI", "voice_studio"])
        self.assertTrue(all(item["configured"] for item in snap["credentials"]["items"]))
        low = str(snap).lower()
        for banned in ("abc123", "sk-live", "my_private_env", "api_key",
                       "token", "secret"):
            self.assertNotIn(banned, low)


class PermissionPolicyPluginTests(unittest.TestCase):
    def setUp(self):
        self.store = {}

    def patched(self):
        return (
            patch.object(config_manager, "get_plugin_config",
                         side_effect=lambda ns: dict(self.store.get(ns) or {})),
            patch.object(config_manager, "save_plugin_config",
                         side_effect=lambda ns, vals: self.store.setdefault(ns, {}).update(vals)),
        )

    def test_status_list_and_test_need_no_player(self):
        a, b = self.patched()
        with a, b:
            self.assertIn("status=done", permission_policy.run({"action": "status"}))
            self.assertIn("status=done", permission_policy.run({"action": "list"}))
            answer = permission_policy.run({"action": "test", "source": "voice",
                                            "tool": "computer_control", "action_name": "click"})
            self.assertIn("decision=allow", answer)

    def test_writes_are_confirm_gated_and_model_cannot_approve(self):
        a, b = self.patched()
        with a, b, patch.object(confirm, "request", return_value="[CONFIRMATION_PENDING] ...") as ask:
            answer = permission_policy.run({
                "action": "add_rule", "source": "phone", "tool": "computer_control",
                "action_name": "close_app", "decision": "deny", "confirmed": "yes",
            })
            self.assertIn("CONFIRMATION_PENDING", answer)
            ask.assert_called_once()
            self.assertNotIn("rules", self.store.get(access_policy.NAMESPACE, {}))

    def test_invalid_rule_is_rejected(self):
        a, b = self.patched()
        with a, b:
            answer = permission_policy.run({"action": "add_rule", "source": "voice",
                                            "tool": "bad name!", "action_name": "*",
                                            "decision": "allow"})
            self.assertIn("status=failed", answer)


if __name__ == "__main__":
    unittest.main(verbosity=2)
