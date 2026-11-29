"""Offline tests for the creative studio. No model call, Qt or network."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import creative_studio as studio  # noqa: E402
from plugins import creative_studio as plugin  # noqa: E402


class InlineThread:
    """Run plugin background work synchronously so the test stays offline."""

    def __init__(self, target=None, **kwargs):
        self.target = target

    def start(self):
        if self.target:
            self.target()


class CreativeStudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        studio.set_root(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_only_text_is_available(self):
        caps = studio.capabilities()
        self.assertTrue(caps["text"]["available"])
        for medium in ("image", "video", "music", "audio"):
            self.assertFalse(caps[medium]["available"])

    def test_unsupported_medium_brief_is_not_ready_to_draft(self):
        row = studio.create("poster", "image", "make a poster")
        self.assertFalse(row["available"])
        self.assertEqual(row["status"], "unavailable")
        self.assertFalse(studio.draft(row["id"], "some text")["ok"])

    def test_draft_requires_real_text_and_is_bounded(self):
        bid = studio.create("story", "text", "a short story")["id"]
        self.assertFalse(studio.draft(bid, "   ")["ok"])
        result = studio.draft(bid, "x" * 5000, source="core.gemini")
        self.assertTrue(result["ok"])
        self.assertEqual(result["chars"], 2000)
        self.assertEqual(studio.get(bid)["status"], "drafted")

    def test_review_is_recorded_without_changing_the_draft(self):
        bid = studio.create("story", "text", "a story")["id"]
        studio.draft(bid, "Once upon a time.")
        self.assertTrue(studio.review(bid, "Needs a stronger ending."))
        row = studio.get(bid)
        self.assertEqual(row["drafts"][0]["text"], "Once upon a time.")
        self.assertEqual(row["reviews"][0]["note"], "Needs a stronger ending.")

    def test_plugin_draft_uses_gemini_and_handles_none_honestly(self):
        bid = studio.create("story", "text", "a story")["id"]
        with patch.object(plugin.threading, "Thread", InlineThread), \
                patch.object(plugin.gemini, "text", return_value="A real draft."):
            text = plugin.run({"action": "draft", "id": bid, "prompt": "write it"})
        self.assertIn("status=started", text)
        self.assertEqual(studio.get(bid)["drafts"][0]["text"], "A real draft.")
        before = len(studio.get(bid)["drafts"])
        with patch.object(plugin.threading, "Thread", InlineThread), \
                patch.object(plugin.gemini, "text", return_value=None):
            plugin.run({"action": "draft", "id": bid, "prompt": "write it"})
        self.assertEqual(len(studio.get(bid)["drafts"]), before)
        self.assertNotIn("None", str(studio.get(bid)["drafts"]))

    def test_plugin_status_does_not_imply_a_generator(self):
        text = plugin.run({"action": "status"})
        self.assertIn("action=creative_studio", text)
        self.assertIn("image=unavailable", text)


if __name__ == "__main__":
    unittest.main()
