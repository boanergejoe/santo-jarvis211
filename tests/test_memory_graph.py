"""Offline tests for the typed personal memory graph. No Qt, model or network."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import memory_graph as graph  # noqa: E402


class MemoryGraphTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_path = graph.GRAPH_PATH
        graph.set_path(Path(self.tmp.name) / "knowledge_graph.json")

    def tearDown(self):
        graph.set_path(self.old_path)
        self.tmp.cleanup()

    def test_entity_has_type_properties_and_provenance(self):
        entity = graph.add_entity("Motor project", "project",
                                  {"voltage": "12V"}, source="voice")
        self.assertEqual(entity["type"], "project")
        self.assertEqual(entity["properties"]["voltage"], "12V")
        self.assertEqual(entity["provenance"][0]["kind"], "voice")
        self.assertTrue(graph.get_entity(entity["id"]))

    def test_secrets_are_redacted_before_storage(self):
        entity = graph.add_entity("Server", "device",
                                  {"note": "api_key=sk-live-secret-value Bearer abc123"})
        self.assertNotIn("sk-live-secret-value", str(entity))
        self.assertNotIn("abc123", str(entity))
        raw = Path(graph.GRAPH_PATH).read_text(encoding="utf-8")
        self.assertNotIn("sk-live-secret-value", raw)

    def test_relations_are_deduplicated_and_bidirectional_lookup_works(self):
        a = graph.add_entity("Motor project", "project")
        b = graph.add_entity("12V supply", "decision")
        first = graph.add_relation(a["id"], b["id"], "uses", source="voice")
        again = graph.add_relation(a["id"], b["id"], "uses", source="voice")
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(len(graph.relations()), 1)
        self.assertEqual(len(graph.neighbors(a["id"])), 1)
        self.assertEqual(len(graph.neighbors(b["id"])), 1)

    def test_relation_requires_existing_entities(self):
        with self.assertRaises(ValueError):
            graph.add_relation("missing", "also_missing")

    def test_search_is_lexical_and_bounded(self):
        graph.add_entity("Motor project", "project", {"note": "brushless propeller"})
        graph.add_entity("Finance report", "document")
        rows = graph.search("motor", limit=10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Motor project")
        self.assertEqual(graph.search(""), [])

    def test_removing_an_entity_cascades_to_its_relations(self):
        a = graph.add_entity("A", "note")
        b = graph.add_entity("B", "note")
        graph.add_relation(a["id"], b["id"], "related_to")
        self.assertTrue(graph.remove_entity(a["id"]))
        self.assertEqual(graph.relations(), [])
        self.assertIsNone(graph.get_entity(a["id"]))
        self.assertEqual(graph.stats()["entities"], 1)

    def test_snapshot_is_plain_bounded_nodes_and_edges(self):
        for i in range(5):
            graph.add_entity(f"Fact {i}", "note")
        first = graph.entities(limit=5)
        for row in first[1:]:
            graph.add_relation(first[0]["id"], row["id"], "related_to")
        snap = graph.snapshot(max_nodes=3, max_edges=10)
        self.assertEqual(len(snap["nodes"]), 3)
        self.assertLessEqual(len(snap["edges"]), 3)
        self.assertTrue(all(set(n) == {"id", "label", "type"} for n in snap["nodes"]))

    def test_update_appends_provenance_without_losing_bounds(self):
        entity = graph.add_entity("Plan", "task", {"step": "one"}, source="voice")
        graph.update_entity(entity["id"], {"step": "two"}, source="desktop_ui")
        again = graph.get_entity(entity["id"])
        self.assertEqual(again["properties"]["step"], "two")
        self.assertEqual([p["kind"] for p in again["provenance"]], ["voice", "desktop_ui"])


if __name__ == "__main__":
    unittest.main()
