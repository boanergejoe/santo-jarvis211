"""Offline tests for memory inspection, correction, deletion and export.

The memory file and every export destination live in a TemporaryDirectory. No
model, network, Qt widget or real user memory is touched. Run with:

    python tests/test_memory_workflows.py
"""
import json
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

from memory import memory_manager                 # noqa: E402
from plugins import memory_control                # noqa: E402


class MemoryWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="santo-memory-workflow-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "long_term.json"
        self.patchers = [patch.object(memory_manager, "MEMORY_PATH", self.path)]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        memory_manager.save_memory({
            "identity": {"name": {"value": "Santo", "updated": "2026-01-01"}},
            "preferences": {"tea": {"value": "green", "updated": "2026-01-02"}},
            "notes": {"sister": {"value": "Ayse", "updated": "2026-01-03"}},
        })

    def test_inspect_filters_by_category_and_text(self):
        all_rows = memory_manager.inspect_memory()
        self.assertTrue(all_rows["ok"])
        self.assertEqual(all_rows["total"], 3)
        self.assertEqual(all_rows["rows"][0]["key"], "sister")   # newest first
        cats = memory_manager.inspect_memory(category="identity")
        self.assertEqual([r["key"] for r in cats["rows"]], ["name"])
        self.assertEqual(memory_manager.inspect_memory(query="ayse")["total"], 1)
        self.assertEqual(memory_manager.inspect_memory(limit=1)["shown"], 1)
        bad = memory_manager.inspect_memory(category="sessions")
        self.assertFalse(bad["ok"])
        self.assertIn("unknown category", bad["error"])

    def test_correct_replaces_an_existing_fact_only(self):
        result = memory_manager.correct_memory("notes", "sister", "Ayşe")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["before"], "Ayse")
        self.assertEqual(result["after"], "Ayşe")
        self.assertEqual(
            memory_manager.load_memory()["notes"]["sister"]["value"], "Ayşe")
        self.assertFalse(memory_manager.correct_memory(
            "notes", "sister", "")["ok"])
        self.assertFalse(memory_manager.correct_memory(
            "notes", "brother", "Nobody")["ok"])
        self.assertFalse(memory_manager.correct_memory(
            "sessions", "sister", "Nobody")["ok"])

    def test_delete_removes_one_fact(self):
        self.assertTrue(memory_manager.delete_memory("preferences", "tea")["ok"])
        self.assertNotIn("tea", str(memory_manager.load_memory()["preferences"]))
        self.assertTrue(memory_manager.delete_memory("notes", "sister")["ok"])
        self.assertFalse(memory_manager.delete_memory("notes", "sister")["ok"])

    def test_export_is_local_atomic_and_never_overwrites(self):
        destination = self.root / "exports" / "memory.json"
        result = memory_manager.export_memory(str(destination))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["entries"], 3)
        self.assertTrue(destination.exists())
        payload = json.loads(destination.read_text(encoding="utf-8"))
        self.assertEqual(payload["version"], 1)
        self.assertEqual(set(payload["memory"]),
                         set(memory_manager.MEMORY_CATEGORIES))
        self.assertEqual(payload["memory"]["notes"]["sister"]["value"], "Ayse")

        again = memory_manager.export_memory(str(destination))
        self.assertFalse(again["ok"])
        self.assertIn("already exists", again["error"])

        selected = memory_manager.export_memory(categories="identity")
        self.assertEqual(selected["entries"], 1)
        self.assertEqual(json.loads(selected["json"])["categories"], ["identity"])

    def test_plugin_inspect_is_immediate(self):
        class FakePlayer:
            def __init__(self):
                self.panels = []

            def show_content(self, title, text):
                self.panels.append((title, text))

        player = FakePlayer()
        result = memory_control.run({"action": "inspect", "query": "Ayse"}, player)
        self.assertIn("stored fact(s) matched", result)
        self.assertEqual(len(player.panels), 1)
        self.assertEqual(player.panels[0][0], "MEMORY — INSPECT")

    def test_mutations_require_the_on_screen_gate(self):
        """A model-written 'confirmed' value can never reach the write."""
        for action, params in (
            ("correct", {"category": "notes", "key": "sister", "value": "Ayşe"}),
            ("delete", {"category": "notes", "key": "sister"}),
            ("export", {"path": str(self.root / "export.json")}),
        ):
            with self.subTest(action=action):
                memory_manager.save_memory({
                    "identity": {"name": {"value": "Santo", "updated": "2026-01-01"}},
                    "notes": {"sister": {"value": "Ayse", "updated": "2026-01-03"}},
                })
                captured = []

                def fake_request(**kwargs):
                    captured.append(kwargs)
                    return "[CONFIRMATION_PENDING] ask on screen"

                with patch.object(memory_control.confirm, "request",
                                  side_effect=fake_request):
                    response = memory_control.run(
                        dict(params, action=action, confirmed="yes"))
                self.assertIn("CONFIRMATION_PENDING", response)
                self.assertEqual(len(captured), 1)
                self.assertFalse((self.root / "export.json").exists())
                self.assertEqual(
                    memory_manager.load_memory()["notes"]["sister"]["value"],
                    "Ayse")
                spoken = captured[0]["run"]()
                self.assertIsInstance(spoken, str)
                if action == "delete":
                    self.assertFalse(memory_manager.load_memory()["notes"])
                if action == "export":
                    self.assertTrue((self.root / "export.json").exists())

    def test_unknown_action_and_missing_destination_are_safe(self):
        self.assertIn("memory actions are", memory_control.run({"action": "wipe"}))
        self.assertIn("local destination", memory_control.run({"action": "export"}))
        self.assertFalse((self.root / "export.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
