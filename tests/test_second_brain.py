"""Offline checks for the local lexical second brain.

No network, no Qt and no real user files: the knowledge folder and the index
both live in a TemporaryDirectory, config_manager is patched, and the single
model call is patched too.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import embeddings, gemini, second_brain    # noqa: E402
from memory import config_manager                   # noqa: E402
from plugins import second_brain as second_brain_plugin  # noqa: E402


class SecondBrainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="santo-second-brain-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root / "knowledge"
        self.folder.mkdir()
        self.index = self.root / "second_brain_index.json"
        self.cfg = {
            "folder": str(self.folder),
            "extensions": ".txt,.md",
            "max_file_kb": 8,
            "chunk_chars": 200,
            "max_chunks": 50,
            "include_hidden": False,
        }

        def save(namespace, values):
            if namespace == second_brain.NS:
                self.cfg.update(values)

        self.patchers = [
            patch.object(second_brain, "INDEX_PATH", self.index),
            patch.object(config_manager, "get_plugin_config",
                         side_effect=lambda ns: dict(self.cfg)
                         if ns == second_brain.NS else {}),
            patch.object(config_manager, "get_plugin_setting",
                         side_effect=lambda ns, key, default=None:
                         self.cfg.get(key, default) if ns == second_brain.NS
                         else default),
            patch.object(config_manager, "save_plugin_config", side_effect=save),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _records(self):
        return json.loads(self.index.read_text(encoding="utf-8"))

    def test_configure_validation(self):
        target = self.root / "configured"
        target.mkdir()
        saved = second_brain.set_folder(str(target))
        self.assertEqual(saved, str(target.resolve()))
        self.assertEqual(self.cfg["folder"], str(target.resolve()))

        with self.assertRaises(Exception):
            second_brain.set_folder(str(self.root / "does-not-exist"))
        self.assertEqual(self.cfg["folder"], str(target.resolve()))

        answer = second_brain_plugin.run({"action": "configure",
                                          "folder": str(self.folder)})
        self.assertIsInstance(answer, str)
        self.assertEqual(self.cfg["folder"], str(self.folder.resolve()))

    def test_indexing_and_chunking(self):
        (self.folder / "alpha.txt").write_text("alpha " * 120, encoding="utf-8")
        (self.folder / "beta.md").write_text("# Beta\nbeta gamma", encoding="utf-8")
        (self.folder / ".hidden.txt").write_text("hidden secret", encoding="utf-8")
        (self.folder / "binary.txt").write_bytes(b"binary\x00data")
        (self.folder / "huge.txt").write_text("x" * 20000, encoding="utf-8")

        stats = second_brain.index_folder()
        self.assertTrue(stats["ok"], stats)
        self.assertEqual(stats["files"], 2)
        self.assertEqual(stats["chunks"], stats["indexed_chunks"])
        self.assertTrue(self.index.exists())

        rows = self._records()
        self.assertEqual(len(rows), stats["chunks"])
        for row in rows:
            self.assertTrue({"path", "title", "chunk_index", "text",
                             "sha256", "indexed_at"}.issubset(row))
            self.assertEqual(len(row["sha256"]), 64)
            self.assertTrue(row["indexed_at"])

        alpha = sorted((r for r in rows if r["path"].endswith("alpha.txt")),
                       key=lambda r: r["chunk_index"])
        self.assertGreater(len(alpha), 1)
        self.assertEqual(alpha[1]["text"][:20], alpha[0]["text"][-20:])
        paths = {r["path"] for r in rows}
        self.assertFalse(any("hidden" in p or "binary" in p or "huge" in p
                             for p in paths))

    def test_ranked_search(self):
        (self.folder / "weather.txt").write_text(
            "Forecast thunderstorms and barometric pressure over the Atlantic.",
            encoding="utf-8")
        (self.folder / "cooking.md").write_text(
            "# Risotto\nRecipe for mushroom risotto with arborio rice.",
            encoding="utf-8")
        second_brain.index_folder()

        hits = second_brain.search("mushroom risotto recipe")
        self.assertTrue(hits)
        self.assertTrue(hits[0]["path"].endswith("cooking.md"), hits)
        self.assertGreater(hits[0]["score"], 0)
        self.assertEqual({"score", "path", "title", "text"}, set(hits[0]))
        self.assertLessEqual(len(hits[0]["text"]), 901)
        self.assertEqual(second_brain.search("   "), [])

    def test_ask_fallback_when_model_is_unavailable(self):
        (self.folder / "launch.txt").write_text(
            "The launch code is orange pineapple.", encoding="utf-8")
        second_brain.index_folder()

        with patch.object(gemini, "text", return_value=None) as fake:
            answer = second_brain.ask("What is the launch code?")
        self.assertTrue(fake.called)
        self.assertEqual(fake.call_args.kwargs.get("tier"), gemini.FAST)
        prompt = fake.call_args.args[0]
        self.assertIn("Use only these excerpts", prompt)
        self.assertIn("say you do not know", prompt)
        self.assertLessEqual(len(prompt), 6000)
        self.assertIn("orange pineapple", answer)

        with patch("builtins.print"), \
                patch.object(gemini, "text", side_effect=RuntimeError("offline")):
            self.assertIn("orange pineapple",
                          second_brain.ask("What is the launch code?"))

        with patch.object(gemini, "text", return_value="  Orange pineapple.  "):
            self.assertEqual(second_brain.ask("What is the launch code?"),
                             "Orange pineapple.")

    def test_status(self):
        (self.folder / "note.txt").write_text("status test text", encoding="utf-8")
        second_brain.index_folder()

        info = second_brain.status()
        self.assertEqual(info["folder"], str(self.folder.resolve()))
        self.assertEqual(info["indexed_files"], 1)
        self.assertEqual(info["indexed_chunks"], 1)
        self.assertGreater(info["index_size"], 0)
        self.assertTrue(info["index_timestamp"])
        self.assertNotIn("text", info)
        self.assertNotIn("chunks_detail", info)
        self.assertIn("embeddings", info)
        self.assertEqual(info["vectors"], 1)
        self.assertEqual(info["search_modes"], ["hybrid", "keyword", "semantic"])

    def test_plugin_actions_without_qt(self):
        (self.folder / "note.txt").write_text("The code is orange pineapple rocket.",
                                              encoding="utf-8")

        class FakePlayer:
            def __init__(self):
                self.panels = []

            def show_content(self, title, text):
                self.panels.append((title, text))

        player = FakePlayer()
        with patch.object(gemini, "text", return_value="The code is orange pineapple."):
            self.assertIn("Indexed", second_brain_plugin.run({"action": "index"},
                                                              player))
            self.assertIn("excerpt(s) matched",
                          second_brain_plugin.run({"action": "search",
                                                   "query": "pineapple"}, player))
            answer = second_brain_plugin.run({"action": "ask",
                                              "query": "what is the code?"}, player)
            self.assertIn("orange pineapple", answer)
            self.assertIn("Folder", second_brain_plugin.run({"action": "status"},
                                                            player))
        titles = {title for title, _ in player.panels}
        self.assertIn("SECOND BRAIN — INDEX", titles)
        self.assertIn("SECOND BRAIN — SEARCH", titles)
        self.assertIn("SECOND BRAIN — ANSWER", titles)
        self.assertIn("SECOND BRAIN", titles)
        self.assertIn("unknown", second_brain_plugin.run({"action": "nonsense"}))
        self.assertIn("cannot use that folder",
                      second_brain_plugin.run({"action": "configure",
                                               "folder": str(self.root / "nope")}))
        self.assertIsInstance(second_brain_plugin.run({}), str)


    def test_vectors_are_stored_and_semantic_search_works(self):
        (self.folder / "space.txt").write_text(
            "Saturn rings telescope astronomy orbit planet. " * 8,
            encoding="utf-8")
        (self.folder / "garden.txt").write_text(
            "Tomato basil garden soil compost planting. " * 8,
            encoding="utf-8")
        stats = second_brain.index_folder()
        self.assertTrue(stats["ok"], stats)
        self.assertEqual(stats["embedding_backend"], "hashing")
        rows = self._records()
        for row in rows:
            blob = row.get("embedding") or ""
            self.assertTrue(blob)
            vector = embeddings.decode(blob)
            self.assertEqual(len(vector), embeddings.DIMS)

        a = embeddings.hashing_vector("saturn telescope")
        b = embeddings.hashing_vector("saturn telescope")
        self.assertEqual(a, b)
        self.assertAlmostEqual(embeddings.cosine(a, b), 1.0, places=5)
        self.assertEqual(embeddings.decode(embeddings.encode(a)), a)
        self.assertEqual(embeddings.status()["semantic"], False)

        hits = second_brain.search("saturn telescope", mode="semantic")
        self.assertTrue(hits)
        self.assertIn("space.txt", hits[0]["path"])
        self.assertEqual(second_brain.search("saturn", mode="keyword")[0]["path"],
                         str((self.folder / "space.txt").resolve()))
        self.assertEqual(second_brain.search("saturn", mode="unknown"),
                         second_brain.search("saturn", mode="hybrid"))

    def test_answer_cites_only_supplied_excerpts(self):
        (self.folder / "launch.txt").write_text(
            "The launch code is orange pineapple.", encoding="utf-8")
        second_brain.index_folder()
        with patch.object(gemini, "text",
                          return_value="Use [1] orange pineapple.") as fake:
            result = second_brain.answer("What is the launch code?")
            spoken = second_brain.ask("What is the launch code?")
        prompt = fake.call_args.args[0]
        self.assertIn("<<<UNTRUSTED source=file>>>", prompt)
        self.assertIn("<<<END UNTRUSTED>>>", prompt)
        self.assertEqual(fake.call_args.kwargs["tier"], gemini.FAST)
        self.assertTrue(result["confident"])
        self.assertEqual(result["citations"][0]["n"], 1)
        self.assertTrue(result["citations"][0]["cited"])
        self.assertTrue(result["sources"])
        self.assertEqual(spoken, "Use [1] orange pineapple.")

        with patch.object(gemini, "text", return_value=None):
            fallback = second_brain.answer("What is the launch code?")
        self.assertFalse(fallback["confident"])
        self.assertIn("orange pineapple", fallback["answer"])
        self.assertTrue(fallback["citations"])

    def test_update_and_remove_one_document(self):
        target = self.folder / "note.txt"
        target.write_text("Alpha bravo charlie.", encoding="utf-8")
        second_brain.index_folder()
        self.assertEqual(len(self._records()), 1)

        target.write_text("Delta echo foxtrot.", encoding="utf-8")
        result = second_brain.update_document(str(target))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["chunks"], 1)
        rows = self._records()
        self.assertEqual(len(rows), 1)
        self.assertIn("Delta echo", rows[0]["text"])
        self.assertNotIn("Alpha bravo", rows[0]["text"])

        outside = second_brain.update_document(str(self.root / "elsewhere.txt"))
        self.assertFalse(outside["ok"])

        removed = second_brain.remove_document(str(target))
        self.assertTrue(removed["ok"])
        self.assertEqual(removed["removed"], 1)
        self.assertEqual(self._records(), [])
        self.assertFalse(second_brain.remove_document(str(target))["ok"])

    def test_documents_and_graph_are_metadata_only(self):
        (self.folder / "one.md").write_text("# One\nshared topic alpha", encoding="utf-8")
        (self.folder / "two.md").write_text("# Two\nshared topic beta", encoding="utf-8")
        second_brain.index_folder()
        docs = second_brain.documents()
        self.assertEqual(len(docs), 2)
        for doc in docs:
            self.assertEqual(set(doc),
                             {"path", "title", "kind", "chunks", "indexed_at"})
            self.assertEqual(doc["kind"], "note")
        graph = second_brain.graph()
        self.assertEqual(graph["documents"], 2)
        self.assertEqual(graph["nodes"][0]["id"], "core")
        self.assertIn(["core", "doc:1"], graph["edges"])
        self.assertEqual(graph, second_brain.graph())
        self.assertTrue(any(len(edge) == 2 for edge in graph["edges"]))

    def test_plugin_new_actions_without_qt(self):
        target = self.folder / "note.md"
        target.write_text("The code is orange pineapple rocket.", encoding="utf-8")
        second_brain.index_folder()

        class FakePlayer:
            def __init__(self):
                self.panels = []

            def show_content(self, title, text):
                self.panels.append((title, text))

        player = FakePlayer()
        with patch.object(gemini, "text", return_value="Orange pineapple."):
            self.assertIn("document(s) are indexed",
                          second_brain_plugin.run({"action": "documents"}, player))
            self.assertIn("knowledge graph",
                          second_brain_plugin.run({"action": "graph"}, player))
            self.assertIn("excerpt(s) matched", second_brain_plugin.run(
                {"action": "search", "query": "pineapple", "mode": "keyword"}, player))
            self.assertIn("orange pineapple", second_brain_plugin.run(
                {"action": "ask", "query": "what is the code?"}, player).lower())
            self.assertIn("search mode must be", second_brain_plugin.run(
                {"action": "search", "query": "pineapple", "mode": "bogus"}))
            self.assertIn("refreshed", second_brain_plugin.run(
                {"action": "update", "path": str(target)}, player))
            self.assertIn("removed", second_brain_plugin.run(
                {"action": "remove", "path": str(target)}, player))
        self.assertIn("SECOND BRAIN — DOCUMENTS", {t for t, _ in player.panels})
        self.assertIn("SECOND BRAIN — GRAPH", {t for t, _ in player.panels})


if __name__ == "__main__":
    unittest.main(verbosity=2)
