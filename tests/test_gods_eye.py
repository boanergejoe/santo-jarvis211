"""Offline tests for the bounded God's Eye View public-signal bridge."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import gods_eye  # noqa: E402
from plugins import gods_eye as plugin  # noqa: E402


def fake_fetch(url, params, timeout, fmt):
    """Deterministic public-feed answers. No network, no real key."""
    if "opensky" in url:
        return {"time": 1, "states": [
            [None, "TEST1", "India", 0, 0, 77.21, 28.61, 10000, False, 250, 90, 0],
            [None, "FAR1", "India", 0, 0, 100.0, 28.61, 10000, False, 250, 90, 0],
        ]}
    if "usgs" in url:
        return {"features": [{
            "geometry": {"coordinates": [77.25, 28.65, 10]},
            "properties": {"mag": 4.2, "place": "20 km NE of Testpur"},
        }]}
    if "celestrak" in url:
        return "ISS (ZARYA)\n1 25544U 98067A   26001.00000000  .00000000  00000-0  0-0  0  0\n" \
               "2 25544  51.6400 000.0000 0000000 000.0000 000.0000 15.50000000000000\n"
    if "open-meteo" in url:
        return {"current": {"temperature_2m": 26.4, "wind_speed_10m": 12.1,
                            "weather_code": 3}}
    raise AssertionError(f"unexpected URL: {url}")


class GodsEyeTests(unittest.TestCase):
    def test_catalogue_never_claims_unimplemented_surfaces(self):
        data = gods_eye.status()
        self.assertEqual(len(data["implemented"]), 4)
        self.assertTrue(all(row["implemented"] for row in data["implemented"]))
        self.assertEqual(len(data["declared"]), 5)
        self.assertTrue(all(not row["implemented"] for row in data["declared"]))
        self.assertTrue(all(row["status"] == "declared" for row in data["declared"]))
        self.assertIn("person_tracking=false", gods_eye.status_line())

    def test_scan_reports_only_real_contacts_inside_the_radius(self):
        data = gods_eye.scan(28.6, 77.2, radius_km=50, fetch=fake_fetch)
        self.assertEqual(data["status"], "ok")
        layers = {row["feed"]: row for row in data["layers"]}
        self.assertEqual(layers["flights"]["status"], "ok")
        self.assertEqual(layers["flights"]["count"], 1)
        self.assertIn("TEST1 —", layers["flights"]["findings"][0]["heading"])
        self.assertEqual(layers["earthquakes"]["count"], 1)
        self.assertEqual(layers["satellites"]["count"], 1)
        self.assertIn("Pass times are not computed", layers["satellites"]["summary"])
        self.assertIn("26.4°C", layers["weather"]["summary"])
        self.assertEqual(data["privacy"]["camera"], "none")
        self.assertFalse(data["privacy"]["person_tracking"])

    def test_failed_feed_is_unavailable_without_invented_contacts(self):
        def broken(url, params, timeout, fmt):
            if "opensky" in url:
                raise RuntimeError("offline")
            return fake_fetch(url, params, timeout, fmt)

        data = gods_eye.scan(28.6, 77.2, radius_km=50, feeds="flights,weather",
                             fetch=broken)
        layers = {row["feed"]: row for row in data["layers"]}
        self.assertEqual(layers["flights"]["status"], "unavailable")
        self.assertEqual(layers["flights"]["count"], 0)
        self.assertIn("Nothing was invented", layers["flights"]["summary"])
        self.assertEqual(layers["weather"]["status"], "ok")
        self.assertEqual(data["counts"]["unavailable"], 1)

    def test_coordinates_are_explicit_and_validated(self):
        failed = gods_eye.scan(None, None, fetch=fake_fetch)
        self.assertTrue(failed.startswith("status=failed"))
        self.assertIn("explicit latitude and longitude", failed)
        failed = gods_eye.scan(200, 77.2, fetch=fake_fetch)
        self.assertTrue(failed.startswith("status=failed"))
        failed = gods_eye.scan(28.6, 77.2, feeds="spies", fetch=fake_fetch)
        self.assertTrue(failed.startswith("status=failed"))

    def test_plugin_shows_a_review_and_returns_a_short_truthful_line(self):
        old = gods_eye._fetch
        gods_eye._fetch = fake_fetch

        class Player:
            def __init__(self):
                self.calls = []

            def show_review(self, title, summary, findings):
                self.calls.append((title, summary, findings))

        player = Player()
        try:
            text = plugin.run({"latitude": 28.6, "longitude": 77.2, "radius_km": 50},
                              player=player)
        finally:
            gods_eye._fetch = old

        self.assertLessEqual(len(text), 220)
        self.assertIn("live aircraft", text)
        self.assertEqual(len(player.calls), 1)
        title, summary, findings = player.calls[0]
        self.assertEqual(title, "God's Eye View")
        self.assertIn("no camera or location access", summary)
        headings = [row["heading"] for row in findings]
        self.assertTrue(any("not implemented" in h for h in headings))
        self.assertTrue(any("OpenSky" in row["detail"] for row in findings))

    def test_plugin_without_player_never_raises(self):
        old = gods_eye._fetch
        gods_eye._fetch = fake_fetch
        try:
            text = plugin.run({"latitude": 28.6, "longitude": 77.2})
        finally:
            gods_eye._fetch = old
        self.assertTrue(text)
        self.assertLessEqual(len(text), 220)


if __name__ == "__main__":
    unittest.main()
