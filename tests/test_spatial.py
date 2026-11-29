"""Offline tests for declared-only spatial routes. No browser, device or Qt."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import spatial  # noqa: E402
from plugins import spatial as plugin  # noqa: E402


class SpatialTests(unittest.TestCase):
    def setUp(self):
        self.old = dict(spatial._PROBES)
        spatial._PROBES.clear()

    def tearDown(self):
        spatial._PROBES.clear()
        spatial._PROBES.update(self.old)

    def test_every_route_is_declared_unsupported_and_inactive(self):
        data = spatial.status()
        self.assertEqual(len(data["routes"]), 4)
        self.assertTrue(all(row["route"] == "declared" for row in data["routes"]))
        self.assertTrue(all(not row["supported"] for row in data["routes"]))
        self.assertTrue(all(not row["session_active"] for row in data["routes"]))
        self.assertFalse(data["any_supported"])

    def test_support_is_true_only_when_a_real_probe_says_yes(self):
        self.assertFalse(spatial.supported("immersive-ar"))
        spatial.register_probe("immersive-ar", lambda route: True)
        self.assertTrue(spatial.supported("immersive-ar"))
        self.assertFalse(spatial.supported("immersive-vr"))
        row = spatial.describe("immersive-ar")
        self.assertTrue(row["supported"])
        self.assertFalse(row["session_active"])

    def test_failing_probe_is_not_support(self):
        spatial.register_probe("inline", lambda route: (_ for _ in ()).throw(RuntimeError()))
        self.assertFalse(spatial.supported("inline"))

    def test_probe_registration_is_code_level(self):
        with self.assertRaises(ValueError):
            spatial.register_probe("unknown", lambda r: True)
        with self.assertRaises(ValueError):
            spatial.register_probe("inline", "not callable")

    def test_unknown_route_fails_honestly(self):
        self.assertTrue(spatial.describe("teleport").startswith("status=failed"))

    def test_plugin_never_claims_an_active_session(self):
        text = plugin.run({"action": "status"})
        self.assertIn("action=spatial", text)
        self.assertIn("session=none", text)
        self.assertNotIn("session_active=true", text)


if __name__ == "__main__":
    unittest.main()
