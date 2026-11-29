"""Offline tests for the redacted device view. No server, socket or credential leak."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import console, devices  # noqa: E402
from memory import config_manager  # noqa: E402
from plugins import devices as plugin  # noqa: E402

PAIRED = {
    "tok-secret": {"public_id": "dev-abc123", "device_id": "phone-xyz",
                   "label": "My phone", "name": "qr", "last_seen": 1700000000.0,
                   "session_key": "SUPER-SECRET", "device_token": "tok-secret"},
}


class DevicesTests(unittest.TestCase):
    def test_snapshot_masks_every_identifier_and_omits_credentials(self):
        with patch.object(config_manager, "get_paired_devices", return_value=PAIRED):
            rows = devices.snapshot()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["name"], "My phone")
        self.assertEqual(row["id"], devices._mask("dev-abc123"))
        self.assertNotEqual(row["device_id"], "phone-xyz")
        self.assertNotIn("session_key", str(row))
        self.assertNotIn("SUPER-SECRET", str(row))
        self.assertNotIn("tok-secret", str(row))
        self.assertEqual(row["credentials"], "omitted")

    def test_paired_device_starts_at_level_one(self):
        with patch.object(config_manager, "get_paired_devices", return_value=PAIRED), \
                patch.object(config_manager, "get_plugin_config", return_value={}):
            row = devices.snapshot()[0]
        self.assertEqual(row["autonomy_level"], 1)
        self.assertEqual(row["trust"], "paired_unverified")
        self.assertEqual(row["capabilities"], ["chat", "console_read"])

    def test_trust_is_written_through_config_manager_and_validated(self):
        saved = {}

        def save(namespace, data):
            saved["namespace"], saved["data"] = namespace, data

        with patch.object(config_manager, "get_plugin_config", return_value={}), \
                patch.object(config_manager, "save_plugin_config", side_effect=save):
            self.assertFalse(devices.set_trust("dev-abc123", 9)["ok"])
            result = devices.set_trust("dev-abc123", 3)
        self.assertTrue(result["ok"])
        self.assertEqual(saved["namespace"], "devices")
        self.assertEqual(saved["data"]["trust"][result["id"]]["level"], 3)

    def test_summary_has_no_secrets(self):
        with patch.object(config_manager, "get_paired_devices", return_value=PAIRED), \
                patch.object(config_manager, "get_plugin_config", return_value={}):
            data = devices.summary()
        self.assertEqual(data["devices"], 1)
        self.assertNotIn("SUPER-SECRET", str(data))

    def test_console_snapshot_exposes_a_redacted_device_section(self):
        with patch.object(config_manager, "get_paired_devices", return_value=PAIRED), \
                patch.object(config_manager, "get_plugin_config", return_value={}):
            snap = console.snapshot()
        self.assertIn("devices", snap)
        self.assertEqual(snap["devices"]["credentials"], "omitted")
        self.assertNotIn("SUPER-SECRET", str(snap["devices"]))

    def test_plugin_trust_is_confirm_gated(self):
        with patch("core.confirm.request", side_effect=lambda **kw: "[CONFIRMATION_PENDING]"):
            text = plugin.run({"action": "trust", "id": "dev-abc123", "level": 3})
        self.assertIn("CONFIRMATION_PENDING", text)
        with patch.object(config_manager, "get_paired_devices", return_value=PAIRED), \
                patch.object(config_manager, "get_plugin_config", return_value={}):
            self.assertIn("action=devices", plugin.run({"action": "status"}))


if __name__ == "__main__":
    unittest.main()
