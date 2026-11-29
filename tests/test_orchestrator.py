"""Offline tests for the Executive orchestrator over the existing task engine."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import guardian  # noqa: E402
from core.agents import orchestrator  # noqa: E402
from core.tasks import agents as agent_profiles  # noqa: E402


class FakeEngine:
    def __init__(self):
        self.rows = {}
        self.started = []

    def agents(self):
        return {name: agent_profiles.FALLBACK
                for name in ("researcher", "general", "developer", "engineer",
                             "security", "finance", "productivity", "trading",
                             "creative", "personal", "design", "qa")}

    def start(self, task, agent="general", **kwargs):
        tid = f"t{len(self.started) + 1}"
        extra = kwargs.get("extra") or {}
        doc = {"id": tid, "agent": agent, "task": task, "status": "queued",
               "result": "", "report": "", "error": "",
               "mission_id": extra.get("mission_id", ""), "role": extra.get("role", "")}
        self.rows[tid] = doc
        self.started.append(doc)
        return dict(doc)

    def get(self, tid):
        return dict(self.rows[tid]) if tid in self.rows else None

    def list(self, limit=20):
        return list(self.rows.values())[:limit]

    def cancel(self, tid, finish=False):
        row = self.rows.get(tid)
        if not row:
            return False
        row["status"] = "cancelled"
        return True

    def steer(self, tid, note):
        return tid in self.rows


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        orchestrator.set_root(Path(self.tmp.name))
        self.engine = FakeEngine()
        self.events = []
        self.exec = orchestrator.Executive(
            self.engine, self.engine.agents(),
            emit=lambda kind, data: self.events.append((kind, data)))

    def tearDown(self):
        self.tmp.cleanup()

    def test_roles_come_from_deterministic_routes_and_are_known(self):
        plan = self.exec.plan("build me a complete online shopping application")
        self.assertIn("developer", plan["roles"])
        self.assertIn("security", plan["roles"])
        self.assertTrue(all(role in orchestrator.ROLE_AGENTS for role in plan["roles"]))
        self.assertEqual(plan["source"], "deterministic")
        self.assertEqual(orchestrator.roles_for("something unrecognised"), ["general"])

    def test_unknown_model_roles_are_dropped_not_invented(self):
        with patch("core.gemini.as_json", return_value={"roles": ["developer", "wizard"]}):
            plan = self.exec.plan("build an app", use_model=True)
        self.assertEqual(plan["roles"], ["developer"])
        self.assertEqual(plan["source"], "model")

    def test_delegate_starts_one_task_per_role_and_persists_the_mission(self):
        mission = self.exec.delegate("build me an app", roles=["research", "developer", "qa"])
        self.assertEqual(mission["status"], "running")
        self.assertEqual(len(mission["tasks"]), 3)
        self.assertEqual([t["role"] for t in mission["tasks"]],
                         ["research", "developer", "qa"])
        self.assertEqual([t["agent"] for t in mission["tasks"]],
                         ["researcher", "developer", "qa"])
        self.assertEqual(len(self.engine.started), 3)
        self.assertTrue(self.exec.get(mission["id"]))
        self.assertTrue(any(kind == "mission_started" for kind, _ in self.events))

    def test_result_never_calls_partial_work_complete(self):
        mission = self.exec.delegate("design a motor", roles=["engineering", "qa"])
        result = self.exec.result(mission["id"])
        self.assertFalse(result["complete"])
        self.assertIn("not finished", result["result"])
        self.engine.rows[mission["tasks"][0]["task_id"]].update(
            status="done", report="Specification written.")
        result = self.exec.result(mission["id"])
        self.assertIn("Specification written.", result["result"])
        self.assertFalse(result["complete"])

    def test_all_done_is_completed_with_reports(self):
        mission = self.exec.delegate("research this", roles=["research", "qa"])
        for entry in mission["tasks"]:
            self.engine.rows[entry["task_id"]].update(status="done", report="Evidence recorded.")
        result = self.exec.result(mission["id"])
        self.assertTrue(result["complete"])
        self.assertEqual(self.exec.status(mission["id"])["status"], "done")
        self.assertIn("status=done", self.exec.status_line(mission["id"]))

    def test_cancel_and_steer_reach_every_task(self):
        mission = self.exec.delegate("work on this", roles=["research", "developer"])
        self.assertTrue(self.exec.steer(mission["id"], "Focus on cost"))
        self.assertTrue(self.exec.cancel(mission["id"]))
        self.assertTrue(all(row["status"] == "cancelled"
                            for row in self.engine.rows.values()))

    def test_new_mission_is_refused_during_emergency_stop(self):
        with patch.object(guardian, "engaged", return_value=True):
            mission = self.exec.delegate("build me an app")
        self.assertEqual(mission["status"], "denied")
        self.assertEqual(mission["tasks"], [])
        self.assertEqual(self.engine.started, [])

    def test_stop_all_cancels_running_missions(self):
        mission = self.exec.delegate("work", roles=["general"])
        self.assertEqual(self.exec.stop_all("test stop"), 1)
        self.assertEqual(self.exec.get(mission["id"])["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
