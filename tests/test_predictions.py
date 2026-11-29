"""Offline tests for grounded, local suggestions. No Qt, model or network."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import predictions  # noqa: E402
from plugins import predictions as plugin  # noqa: E402


class PredictionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        predictions.set_path(Path(self.tmp.name) / "predictions.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_memory_produces_no_invented_suggestions(self):
        snap = predictions.evaluate({"notes": {}, "projects": {}})
        self.assertEqual(snap["suggestions"], [])

    def test_a_stored_deadline_is_quoted_back_as_a_low_confidence_clue(self):
        memory = {"wishes": {"launch": {"value": "Launch the portfolio site by Friday"}}}
        rows = predictions.derive(memory, now=1000.0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "deadline")
        self.assertEqual(rows[0]["confidence"], "low")
        self.assertIn("Launch the portfolio site", rows[0]["reason"])

    def test_an_unchecked_monitor_is_suggested_without_fetching_anything(self):
        memory = {"monitors": {"insulin research": {"last_check": 0, "last_hash": "x"}}}
        rows = predictions.derive(memory, now=100_000)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "monitor")
        self.assertIn("insulin research", rows[0]["title"])

    def test_dismissal_survives_a_fresh_evaluation(self):
        memory = {"projects": {"site": {"value": "Submit the grant application"}}}
        snap = predictions.evaluate(memory)
        sid = snap["suggestions"][0]["id"]
        self.assertTrue(predictions.dismiss(sid))
        again = predictions.evaluate(memory)
        self.assertEqual(again["suggestions"][0]["status"], "dismissed")
        self.assertEqual(again["counts"].get("dismissed"), 1)

    def test_accepting_does_not_perform_an_action(self):
        memory = {"notes": {"x": {"value": "Review the motor design"}}}
        sid = predictions.evaluate(memory)["suggestions"][0]["id"]
        self.assertTrue(predictions.accept(sid))
        row = predictions.snapshot()["suggestions"][0]
        self.assertEqual(row["status"], "accepted")
        self.assertNotIn("performed", str(row).lower())

    def test_status_line_reports_counts_not_success(self):
        predictions.evaluate({"notes": {"x": {"value": "Finish the report"}}})
        text = predictions.status_line()
        self.assertIn("action=predictions", text)
        self.assertIn("suggestions=1", text)
        self.assertIn("transport=none", text)

    def test_plugin_shows_suggestions_through_the_thread_safe_bridge(self):
        memory = {"notes": {"x": {"value": "Finish the report"}}}
        predictions.evaluate(memory)
        shown = []

        class Player:
            def show_insights(self, title, rows):
                shown.append((title, rows))

            def show_content(self, title, text):
                shown.append((title, text))

        plugin.run({"action": "suggest"}, Player())
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0][0], "Predictions")
        self.assertIsInstance(shown[0][1], list)


if __name__ == "__main__":
    unittest.main()
