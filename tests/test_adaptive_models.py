"""Offline tests for feedback ranking over the existing router. No model call or Qt."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import adaptive_models as adaptive, router  # noqa: E402
from plugins import adaptive_models as plugin  # noqa: E402

PLAN = [
    router.Candidate("openai_compat@ollama", "local-a", "default", True, "capable"),
    router.Candidate("prov:cloud", "cloud-b", "ladder", True, "capable"),
    router.Candidate("prov:cloud", "no-vision", "ladder", False, "not capable"),
]


class AdaptiveModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        adaptive.set_path(Path(self.tmp.name) / "feedback.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_explicit_feedback_is_validated_and_recorded(self):
        self.assertFalse(adaptive.record("coding", "", "m", True)["ok"])
        result = adaptive.record("coding", "local", "m", True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["verdict"], "worked")
        self.assertEqual(adaptive.status()["tasks"]["coding"], 1)

    def test_capability_is_never_flipped_by_feedback(self):
        for _ in range(3):
            adaptive.record("coding", "prov:cloud", "no-vision", True)
        for _ in range(3):
            adaptive.record("coding", "openai_compat@ollama", "local-a", True)
        with patch.object(router, "plan", return_value=PLAN):
            ranked = adaptive.preference("coding")
        self.assertIsNotNone(ranked)
        self.assertNotEqual(ranked["model"], "no-vision")
        self.assertIn(ranked["model"], ("local-a", "cloud-b"))

    def test_candidate_needs_two_samples_before_it_can_win(self):
        adaptive.record("coding", "openai_compat@ollama", "local-a", True)
        with patch.object(router, "plan", return_value=PLAN):
            self.assertIsNone(adaptive.preference("coding"))
        adaptive.record("coding", "openai_compat@ollama", "local-a", True)
        with patch.object(router, "plan", return_value=PLAN):
            ranked = adaptive.preference("coding")
        self.assertEqual(ranked["model"], "local-a")

    def test_without_feedback_the_router_order_is_kept(self):
        with patch.object(router, "plan", return_value=PLAN):
            data = adaptive.suggest("coding")
        self.assertEqual(data["suggestion"]["model"], "local-a")
        self.assertFalse(data["applied"])
        self.assertIn("router", data["reason"])

    def test_no_capable_candidate_means_no_suggestion(self):
        with patch.object(router, "plan", return_value=[PLAN[2]]):
            data = adaptive.suggest("coding")
        self.assertIsNone(data["suggestion"])

    def test_accepting_a_suggestion_performs_no_routing(self):
        with patch.object(router, "plan", return_value=PLAN), \
                patch.object(router, "config_for", side_effect=AssertionError("routed")):
            text = plugin.run({"action": "suggest", "task": "coding"})
        self.assertIn("applied=false", text)

    def test_plugin_records_only_explicit_feedback(self):
        text = plugin.run({"action": "record", "task": "coding",
                           "provider": "local", "model": "m", "worked": True})
        self.assertIn("verdict=worked", text)
        missing = plugin.run({"action": "record", "task": "coding"})
        self.assertIn("status=ask", missing)


if __name__ == "__main__":
    unittest.main()
