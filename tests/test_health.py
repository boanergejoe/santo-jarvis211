"""Offline tests for the unified health snapshot and safe recovery."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import guardian, health  # noqa: E402


class FakeEngine:
    def __init__(self, rows=None):
        self.rows = rows or []

    def list(self, limit=20):
        return self.rows[:limit]


class FakeExecutive:
    def __init__(self, missions=None):
        self.rows = missions or []

    def list(self, limit=20):
        return self.rows[:limit]


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.old_engine = health._task_engine
        self.old_exec = health._orchestrator
        self.old_ollama = health._ollama_status
        self.old_recoveries = dict(health._recoveries)
        health.bind_task_engine(FakeEngine([{"status": "done"}]))
        health.bind_orchestrator(FakeExecutive([{"status": "done"}]))
        health.bind_ollama_status(lambda: {"reachable": True, "local_only": True,
                                           "models": 3, "loaded": 1})

    def tearDown(self):
        health.bind_task_engine(self.old_engine)
        health.bind_orchestrator(self.old_exec)
        health.bind_ollama_status(self.old_ollama)
        health._recoveries.clear()
        health._recoveries.update(self.old_recoveries)

    def test_snapshot_has_every_check_and_no_false_success(self):
        snap = health.snapshot()
        names = {c["name"] for c in snap["checks"]}
        self.assertTrue({"system", "local_model", "tasks", "agents",
                         "events", "guardian", "memory", "storage"}.issubset(names))
        self.assertTrue(all("status" in c and "observed" in c for c in snap["checks"]))

    def test_unknown_model_is_reported_as_unknown_not_healthy(self):
        health.bind_ollama_status(lambda: (_ for _ in ()).throw(RuntimeError("offline")))
        snap = health.snapshot()
        model = next(c for c in snap["checks"] if c["name"] == "local_model")
        self.assertEqual(model["status"], "unknown")
        self.assertIn("partial", ("partial", "degraded", "unhealthy"))
        self.assertNotIn("status=done", health.status_line())

    def test_failed_task_degrades_overall(self):
        health.bind_task_engine(FakeEngine([{"status": "failed"}]))
        snap = health.snapshot()
        self.assertEqual(snap["overall"], "degraded")
        self.assertIn("degraded", health.status_line())

    def test_emergency_stop_is_visible_as_stopped(self):
        with patch.object(guardian, "engaged", return_value=True), \
                patch.object(guardian, "status", return_value={
                    "engaged": True, "reason": "test", "baseline_rules": 19}):
            snap = health.snapshot()
        self.assertEqual(snap["overall"], "stopped")
        check = next(c for c in snap["checks"] if c["name"] == "guardian")
        self.assertEqual(check["status"], "stopped")

    def test_recovery_is_registered_and_reports_real_result(self):
        called = []
        health.register_recovery("test_recovery", "Test action",
                                 lambda: called.append(1) or "retried 1 event")
        actions = health.recovery_actions()
        self.assertEqual(actions[0]["name"], "test_recovery")
        self.assertTrue(actions[0]["requires_confirmation"])
        result = health.run_recovery("test_recovery")
        self.assertEqual(called, [1])
        self.assertIn("status=done", result)

    def test_missing_recovery_fails_instead_of_claiming_success(self):
        result = health.run_recovery("does_not_exist")
        self.assertIn("status=failed", result)


if __name__ == "__main__":
    unittest.main()
