"""Offline tests for the durable development-studio view. No Qt, no model, no test subprocess."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import dev_studio, guardian  # noqa: E402
from plugins import dev_studio as plugin  # noqa: E402


class DevStudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        dev_studio.set_root(Path(self.tmp.name))
        self.folder = Path(self.tmp.name) / "project"
        self.folder.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_is_bounded_redacted_and_deduplicated(self):
        snap = {"folder": "project", "path": str(self.folder), "kind": "improve",
                "status": "done", "started": 100.0, "finished": 101.0,
                "summary": "api_key=sk-secret was not stored", "model": "local",
                "files": {"a.py": {}}, "steps": [["1", "x"]], "result": "status=done"}
        self.assertTrue(dev_studio.record(snap))
        self.assertFalse(dev_studio.record(snap))
        row = dev_studio.get("project")
        self.assertEqual(row["files_changed"], 1)
        self.assertNotIn("sk-secret", str(row))
        self.assertEqual(len(dev_studio.jobs()), 1)

    def test_record_changes_when_status_changes(self):
        base = {"folder": "project", "path": str(self.folder), "started": 1.0,
                "status": "writing", "files": {}, "steps": []}
        self.assertTrue(dev_studio.record(base))
        self.assertTrue(dev_studio.record({**base, "status": "done"}))
        self.assertEqual(dev_studio.get("project")["status"], "done")

    def test_preflight_reports_the_guardian_decision(self):
        with patch.object(guardian, "decide", return_value=guardian.Verdict(
                "deny", "blocked by policy", "voice", "dev_agent", "improve")):
            data = dev_studio.preflight(self.folder)
        self.assertFalse(data["allowed"])
        self.assertEqual(data["decision"], "deny")
        self.assertTrue(data["exists"])
        with patch.object(guardian, "decide", return_value=guardian.Verdict(
                "allow", "no rule applies", "voice", "dev_agent", "improve")):
            self.assertTrue(dev_studio.preflight(self.folder)["allowed"])

    def test_run_tests_never_turns_a_missing_result_into_a_pass(self):
        with patch("core.code_checks.detect_stack", return_value={"name": "python"}), \
                patch("core.code_checks.run_tests", return_value={"ok": True,
                                                                   "failed": 0,
                                                                   "output": "OK"}):
            result = dev_studio.run_tests(self.folder)
        self.assertTrue(result["checked"])
        self.assertTrue(result["ok"])
        with patch("core.code_checks.run_tests", return_value=None):
            result = dev_studio.run_tests(self.folder)
        self.assertFalse(result["checked"])
        self.assertFalse(result["ok"])
        result = dev_studio.run_tests(self.folder / "missing")
        self.assertFalse(result["checked"])

    def test_plugin_test_action_is_always_confirm_gated(self):
        with patch.object(guardian, "decide", return_value=guardian.Verdict(
                "allow", "ok", "voice", "dev_studio", "test")), \
                patch("core.confirm.request", side_effect=lambda **kw: "[CONFIRMATION_PENDING]") as ask:
            text = plugin.run({"action": "test", "folder": str(self.folder)})
        self.assertIn("CONFIRMATION_PENDING", text)
        self.assertIn("Run this project's tests?", ask.call_args.kwargs["title"])

    def test_plugin_jobs_action_does_not_claim_a_check(self):
        text = plugin.run({"action": "status"})
        self.assertTrue(text.startswith("action=dev_studio"))
        self.assertNotIn("status=done", text)


if __name__ == "__main__":
    unittest.main()
