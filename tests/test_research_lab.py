"""Offline tests for the research lab view and the existing quote checks."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import guardian  # noqa: E402
from core.research_lab import ResearchLab, set_root  # noqa: E402
from core.tasks import research  # noqa: E402
from core.tasks.store import write_json  # noqa: E402


class FakeStore:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def workdir(self, tid):
        path = self.root / tid
        path.mkdir(parents=True, exist_ok=True)
        return path


class FakeEngine:
    def __init__(self, root):
        self.store = FakeStore(root)
        self.rows = {}

    def start(self, task, agent="general", **kwargs):
        tid = f"t{len(self.rows) + 1}"
        extra = kwargs.get("extra") or {}
        row = {"id": tid, "task": task, "agent": agent, "status": "queued",
               "report": "", "result": "", "error": "",
               "mission_id": extra.get("mission_id", ""), "research": {"phase": "PLAN"}}
        self.rows[tid] = row
        return dict(row)

    def get(self, tid):
        return dict(self.rows[tid]) if tid in self.rows else None

    def cancel(self, tid, finish=False):
        if tid in self.rows:
            self.rows[tid]["status"] = "cancelled"
            return True
        return False


class FakeExecutive:
    """Mirrors the real Executive's delegation onto the same fake engine."""

    def __init__(self, engine):
        self.engine = engine
        self.mission = {"id": "m1", "status": "running"}

    def delegate(self, request, roles=None, **kwargs):
        tasks = []
        for role in roles or []:
            task = self.engine.start(request, agent=role, origin="executive")
            tasks.append({"role": role, "task_id": task["id"]})
        return {**self.mission, "roles": roles or [], "tasks": tasks}

    def status(self, mid):
        return dict(self.mission)

    def cancel(self, mid, finish=False):
        self.mission["status"] = "cancelled"
        return True


class ResearchLabTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        set_root(base / "lab")
        self.engine = FakeEngine(base / "tasks")
        self.executive = FakeExecutive(self.engine)
        self.lab = ResearchLab(self.engine, self.executive)

    def tearDown(self):
        self.tmp.cleanup()

    def _artifacts(self, tid):
        wd = self.engine.store.workdir(tid)
        write_json(wd / "plan.json", {"subqs": [
            {"status": "done"}, {"status": "open"}]})
        write_json(wd / "sources.json", {"1": {}, "2": {}, "3": {}})
        (wd / "findings.jsonl").write_text("\n".join(json.dumps(row) for row in [
            {"support": "exact", "claim": "a"}, {"support": "missing", "claim": "b"},
            {"support": "partial", "claim": "c"}]), encoding="utf-8")

    def test_start_uses_the_existing_engine_and_persists_an_index(self):
        record = self.lab.start("How reliable is needle-free insulin?")
        self.assertEqual(record["status"], "running")
        self.assertEqual(len(self.engine.rows), 2)
        self.assertEqual(record["roles"], ["research", "qa"])
        self.assertEqual([row["agent"] for row in self.engine.rows.values()],
                         ["research", "qa"])
        self.assertEqual(self.lab.get(record["id"])["topic"], record["topic"])
        self.assertEqual(len(self.lab.list()), 1)

    def test_start_is_refused_during_the_global_stop(self):
        with patch.object(guardian, "engaged", return_value=True):
            record = self.lab.start("anything")
        self.assertEqual(record["status"], "denied")
        self.assertEqual(self.engine.rows, {})

    def test_status_reads_saved_evidence_not_a_guess(self):
        record = self.lab.start("a question", source="phone")
        for tid in self.engine.rows:
            self._artifacts(tid)
        state = self.lab.status(record["id"])
        self.assertEqual(state["status"], "running")
        self.assertTrue(state["evidence"])
        first = state["evidence"][0]
        self.assertEqual(first["sources"], 3)
        self.assertEqual(first["verified"], 1)
        self.assertEqual(first["unverified"], 1)
        self.assertEqual(first["plan"]["subquestions"], 2)

    def test_partial_report_is_never_complete(self):
        record = self.lab.start("a question")
        result = self.lab.report(record["id"])
        self.assertFalse(result["complete"])
        self.assertIn("no report was written", result["report"])
        self.engine.rows["t1"].update(status="done", report="Evidence recorded.")
        self.assertFalse(self.lab.report(record["id"])["complete"])

    def test_stop_cancels_every_task_and_marks_the_record(self):
        record = self.lab.start("a question")
        self.assertTrue(self.lab.stop(record["id"]))
        self.assertEqual(self.lab.get(record["id"])["status"], "cancelled")
        self.assertTrue(all(row["status"] == "cancelled" for row in self.engine.rows.values()))

    def test_quote_support_rejects_an_invented_quote(self):
        page = "The motor uses a 12 volt supply and a brushless propeller."
        self.assertEqual(research.quote_support("12 volt supply", page), "exact")
        self.assertEqual(research.quote_support("a 48 volt battery", page), "missing")
        self.assertEqual(research.quote_support("", page), "missing")

    def test_fix_citations_rewrites_a_source_that_was_not_read(self):
        body = "A claim [1] and two claims [1, 4] with a bad one [9]."
        fixed = research.fix_citations(body, {1, 2, 3})
        self.assertIn("[1]", fixed)
        self.assertIn("[1, ?]", fixed)
        self.assertIn("[?]", fixed)


if __name__ == "__main__":
    unittest.main()
