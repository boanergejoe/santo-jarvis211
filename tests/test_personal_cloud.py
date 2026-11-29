"""Offline tests for local pairing and the prepared outbox. No network, no Qt."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import personal_cloud as cloud  # noqa: E402
from memory import config_manager  # noqa: E402
from plugins import personal_cloud as plugin  # noqa: E402


class PersonalCloudTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cloud.set_root(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_pair_creates_a_local_record_and_masks_it_in_status(self):
        data = cloud.pair("my desk")
        self.assertTrue(data["paired"])
        self.assertEqual(len(data["code"]), 6)
        status = cloud.status()
        self.assertTrue(status["paired"])
        self.assertEqual(status["label"], "my desk")
        self.assertNotEqual(status["code_masked"], data["code"])
        self.assertEqual(status["delivery"], "declared_only")
        self.assertEqual(status["transport"], "not_implemented")

    def test_unpair_forgets_the_code_but_keeps_prepared_records(self):
        cloud.pair()
        cloud.enqueue("note", "a prepared note")
        self.assertTrue(cloud.unpair())
        self.assertFalse(cloud.status()["paired"])
        self.assertEqual(cloud.status()["queued"], 1)
        self.assertFalse(cloud.unpair())

    def test_enqueue_redacts_secrets_and_marks_nothing_delivered(self):
        row = cloud.enqueue("note", "api_key=sk-live-secret Bearer abc123")
        self.assertNotIn("sk-live-secret", row["payload"])
        self.assertNotIn("abc123", row["payload"])
        self.assertFalse(row["delivered"])
        self.assertTrue(row["prepared"])
        self.assertEqual(row["transport"], "not_implemented")
        self.assertNotIn("sk-live-secret", Path(cloud.OUTBOX_PATH).read_text(encoding="utf-8"))

    def test_outbox_is_bounded_and_batch_never_claims_delivery(self):
        for i in range(6):
            cloud.enqueue("note", f"record {i}")
        rows = cloud.outbox(3)
        self.assertEqual(len(rows), 3)
        batch = cloud.prepare_batch(2)
        self.assertEqual(len(batch), 2)
        self.assertTrue(all(not row["delivered"] for row in batch))

    def test_endpoint_is_only_what_the_user_configured(self):
        with patch.object(config_manager, "get_plugin_setting", return_value=""):
            self.assertFalse(cloud.status()["endpoint_configured"])
        with patch.object(config_manager, "get_plugin_setting",
                          return_value="https://user-owned.example.invalid"):
            self.assertTrue(cloud.status()["endpoint_configured"])
        # Even a configured endpoint does not invent a working transport.
        self.assertEqual(cloud.status()["delivery"], "declared_only")

    def test_plugin_unpair_is_always_confirm_gated(self):
        cloud.pair()
        with patch("core.confirm.request", side_effect=lambda **kw: "[CONFIRMATION_PENDING]") as ask:
            text = plugin.run({"action": "unpair"})
        self.assertIn("CONFIRMATION_PENDING", text)
        self.assertTrue(cloud.status()["paired"])
        self.assertEqual(ask.call_args.kwargs["key"], "personal_cloud:unpair")

    def test_plugin_status_line_never_reports_synced(self):
        text = plugin.run({"action": "status"})
        self.assertIn("transport=not_implemented", text)
        self.assertNotIn("synced", text)


if __name__ == "__main__":
    unittest.main()
