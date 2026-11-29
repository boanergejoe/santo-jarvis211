"""Offline tests for the parameter-trace digital twin. No Qt, model or network."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import digital_twin as twin  # noqa: E402
from plugins import digital_twin as plugin  # noqa: E402


class DigitalTwinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        twin.set_root(Path(self.tmp.name))
        self.old = dict(twin._READERS)
        twin._READERS.clear()

    def tearDown(self):
        twin._READERS.clear()
        twin._READERS.update(self.old)
        self.tmp.cleanup()

    def test_create_marks_a_parameter_trace_not_a_simulation(self):
        row = twin.create("proj-1", "motor", [
            {"param": "rpm", "source": "manual", "field": "rpm"},
            {"param": "rpm", "source": "manual", "field": "rpm"},
        ])
        self.assertEqual(row["id"][:4], "twin")
        self.assertEqual(len(row["bindings"]), 1)
        self.assertFalse(row["production_ready"])
        self.assertEqual(row["kind"], "parameter_trace")
        self.assertEqual(twin.status(row["id"])["samples"], 0)

    def test_record_only_accepts_bound_parameters_and_numbers(self):
        tid = twin.create("p", "m", [{"param": "rpm", "source": "manual"}])["id"]
        self.assertFalse(twin.record(tid, "temperature", 20)["ok"])
        self.assertFalse(twin.record(tid, "rpm", "fast")["ok"])
        self.assertTrue(twin.record(tid, "rpm", 4200)["ok"])
        state = twin.status(tid)
        self.assertEqual(state["latest"]["rpm"]["value"], 4200.0)
        self.assertEqual(state["latest"]["rpm"]["status"], "observed")

    def test_sample_reads_only_a_registered_local_reader(self):
        twin.register_reader("health", lambda: {"motor": {"rpm": 3100}})
        tid = twin.create("p", "m", [
            {"param": "rpm", "source": "health", "field": "motor.rpm"},
            {"param": "missing", "source": "other", "field": "x"},
        ])["id"]
        result = twin.sample(tid)
        self.assertTrue(result["ok"])
        by_param = {r["param"]: r for r in result["results"]}
        self.assertEqual(by_param["rpm"]["value"], 3100.0)
        self.assertEqual(by_param["missing"]["status"], "unknown")
        self.assertIn("no reader", by_param["missing"]["reason"])

    def test_baseline_delta_uses_the_saved_model_spec(self):
        with patch.object(twin, "_baseline", return_value={"rpm": 4000}):
            tid = twin.create("p", "m", [{"param": "rpm", "source": "manual"}])["id"]
        twin.record(tid, "rpm", 4250)
        state = twin.status(tid)
        self.assertEqual(state["deltas"][0]["baseline"], 4000.0)
        self.assertEqual(state["deltas"][0]["delta"], 250.0)

    def test_reader_registration_is_code_level(self):
        with self.assertRaises(ValueError):
            twin.register_reader("", lambda: {})
        with self.assertRaises(ValueError):
            twin.register_reader("health", "not callable")

    def test_plugin_create_and_record_never_claim_simulation(self):
        created = plugin.run({"action": "create", "project": "p", "model": "m",
                              "params": "rpm, voltage"})
        self.assertIn("status=done", created)
        tid = created.split("id=")[1].split()[0]
        text = plugin.run({"action": "record", "id": tid,
                           "param": "rpm", "value": 1000})
        self.assertIn("status=done", text)
        status = plugin.run({"action": "status", "id": tid})
        self.assertIn("action=digital_twin", status)

    def test_plugin_unknown_action_fails_honestly(self):
        self.assertTrue(plugin.run({"action": "teleport"}).startswith("status=failed"))


if __name__ == "__main__":
    unittest.main()
