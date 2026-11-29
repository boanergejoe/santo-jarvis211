"""Stdlib tests for the five Stark-derived plugins.

No model, screen or network requests are made: gemini calls and the OS-specific
helpers are monkeypatched. Run with: python tests/test_stark_plugins.py
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import gemini
from plugins import (airspace_radar, brain_dump, network_audit, optical_solver,
                     polyglot_diplomat, system_triage)

MODULES = (polyglot_diplomat, network_audit, brain_dump, system_triage,
           optical_solver, airspace_radar)


class FakePlayer:
    def __init__(self):
        self.content = []
        self.reviews = []
        self.triages = []
        self.logs = []

    def show_content(self, title, text):
        self.content.append((title, text))

    def show_review(self, title, summary, findings, unclear=None):
        self.reviews.append((title, summary, findings, unclear))

    def show_triage(self, title, summary, findings, unclear=None):
        # Record in both places: older assertions still read `reviews`, while
        # the new routing test checks that the Arc Bubble was actually used.
        self.triages.append((title, summary, findings, unclear))
        self.reviews.append((title, summary, findings, unclear))

    def write_log(self, text):
        self.logs.append(text)


class MetadataTests(unittest.TestCase):
    def test_metadata_and_run_signature(self):
        for module in MODULES:
            with self.subTest(module=module.__name__):
                meta = module.PLUGIN
                self.assertEqual(meta["name"], module.__name__.rsplit(".", 1)[-1])
                self.assertTrue(meta["description"].strip())
                self.assertEqual(meta["parameters"]["type"], "OBJECT")
                self.assertTrue(callable(module.run))


class TriageRoutingTests(unittest.TestCase):
    def test_triage_plugins_prefer_the_arc_bubble(self):
        player = FakePlayer()
        with patch.object(gemini, "as_json", return_value=BrainDumpTests.MODEL_DATA):
            brain_dump.run({"notes": "ship Friday"}, player=player)
        self.assertEqual(len(player.triages), 1)
        self.assertEqual(player.triages[0][0], "Brain dump triage")

    def test_panel_helper_falls_back_to_show_review(self):
        from plugins._presentation import show_triage

        class ReviewOnlyPlayer(FakePlayer):
            show_triage = None       # e.g. an older phone dashboard

        player = ReviewOnlyPlayer()
        show_triage(player, "Card", "summary", [])
        self.assertEqual(len(player.reviews), 1)
        self.assertEqual(player.reviews[0][0], "Card")
        self.assertEqual(player.triages, [])


class PolyglotTests(unittest.TestCase):
    def test_translation_shows_panel_and_speaks_short_string(self):
        player = FakePlayer()
        with patch.object(gemini, "text", return_value="Hola, señor.") as fake:
            result = polyglot_diplomat.run(
                {"text": "Hello, sir.", "target_language": "Spanish", "tone": "soften"},
                player=player)
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(player.content[0][1], "Hola, señor.")
        self.assertIn("Hola, señor.", result)
        self.assertLess(len(result), 250)

    def test_model_failure_is_honest_with_no_player(self):
        with patch.object(gemini, "text", return_value=""):
            result = polyglot_diplomat.run(
                {"text": "Hello", "target_language": "French"}, player=None)
        self.assertIsInstance(result, str)
        self.assertIn("did not answer", result)


class NetworkAuditTests(unittest.TestCase):
    def test_real_facts_report_without_unrequested_connection(self):
        player = FakePlayer()
        with patch.object(network_audit, "_gateway", return_value="192.0.2.1"), \
             patch.object(network_audit, "_ssid", return_value="LabNet"), \
             patch.object(network_audit.socket, "create_connection",
                          side_effect=AssertionError("unrequested network call")):
            result = network_audit.run({}, player=player)
        self.assertEqual(len(player.reviews), 1)
        title, summary, findings, _ = player.reviews[0]
        self.assertEqual(title, "Network audit")
        self.assertIn("192.0.2.1", summary)
        self.assertIn("LabNet", summary)
        self.assertIn("not requested", summary)
        self.assertTrue(all(set(("heading", "detail", "severity", "quote", "suggestion"))
                            <= set(f) for f in findings))
        self.assertIn("LabNet", result)

    def test_requested_reachability_uses_only_measured_results(self):
        player = FakePlayer()
        probe = {"host": "dns.google", "reachable": True, "ms": 12.3}
        with patch.object(network_audit, "_gateway", return_value=""), \
             patch.object(network_audit, "_ssid", return_value=""), \
             patch.object(network_audit, "_probe", return_value=probe) as fake_probe:
            result = network_audit.run({"check_reachability": True}, player=player)
        self.assertGreaterEqual(fake_probe.call_count, 1)
        findings = player.reviews[0][2]
        self.assertTrue(any("dns.google" in f["heading"] for f in findings))
        self.assertIsInstance(result, str)

    def test_no_player_does_not_raise(self):
        with patch.object(network_audit, "_gateway", return_value=""), \
             patch.object(network_audit, "_ssid", return_value=""):
            self.assertIsInstance(network_audit.run({}, player=None), str)


class BrainDumpTests(unittest.TestCase):
    MODEL_DATA = {
        "decisions": [{"text": "Ship on Friday", "quote": "we ship Friday"}],
        "action_items": [{"task": "Email Ana", "owner": "me", "due": "Tuesday",
                          "quote": "email Ana by Tuesday"}],
        "open_questions": [{"question": "Who has the keys?", "quote": "keys?"}],
        "summary": "One decision, one owned action, one open question.",
    }

    def test_model_triage_becomes_review_findings(self):
        player = FakePlayer()
        with patch.object(gemini, "as_json", return_value=self.MODEL_DATA):
            result = brain_dump.run({"notes": "we ship Friday. email Ana by Tuesday. keys?"},
                                    player=player)
        self.assertEqual(len(player.reviews), 1)
        _, summary, findings, _ = player.reviews[0]
        self.assertIn("1 action(s)", summary)
        self.assertTrue(any(f["heading"] == "Decision" for f in findings))
        self.assertTrue(any(f["heading"].startswith("Action:") for f in findings))
        self.assertTrue(any(f["heading"] == "Open question" for f in findings))
        self.assertIn("1 action(s)", result)

    def test_missing_model_uses_clearly_labelled_local_fallback(self):
        player = FakePlayer()
        with patch.object(gemini, "as_json", return_value=None):
            result = brain_dump.run({"notes": "Call Sam\nWhere is the report?\nDecided: stay home"},
                                    player=player)
        _, summary, findings, _ = player.reviews[0]
        self.assertIn("Local fallback", summary)
        self.assertTrue(any(f["heading"] == "Fallback notice" for f in findings))
        self.assertIn("local fallback", result)
        self.assertIsInstance(brain_dump.run({"notes": ""}, player=None), str)

    def test_model_exception_is_handled(self):
        with patch.object(gemini, "as_json", side_effect=RuntimeError("offline")):
            result = brain_dump.run({"notes": "buy milk"}, player=None)
        self.assertIsInstance(result, str)
        self.assertIn("local fallback", result)


class SystemTriageTests(unittest.TestCase):
    def test_severity_comes_from_actual_readings(self):
        player = FakePlayer()
        status = {"cpu_percent": 97.0, "ram_percent": 41.0, "cpu_temp_c": None,
                  "gpu_percent": None, "uptime": "2h 3m", "process_count": 180}
        battery = SimpleNamespace(percent=8, power_plugged=False, secsleft=600)
        with patch.object(system_triage, "_system_status", return_value=status), \
             patch.object(system_triage, "_battery", return_value=battery), \
             patch.object(system_triage, "_net_facts", return_value="3 interfaces, 1 up"):
            result = system_triage.run({}, player=player)
        _, summary, findings, _ = player.reviews[0]
        severe = [f["heading"] for f in findings if f["severity"] == "serious"]
        self.assertIn("CPU", severe)
        self.assertIn("Battery", severe)
        self.assertTrue(any("not available" in f["detail"] for f in findings))
        self.assertIn("limit", summary)
        self.assertIsInstance(result, str)

    def test_missing_sensors_are_reported_not_invented(self):
        player = FakePlayer()
        with patch.object(system_triage, "_system_status", return_value=None), \
             patch.object(system_triage, "_battery", return_value=None), \
             patch.object(system_triage, "_net_facts", return_value="not available"):
            result = system_triage.run({}, player=player)
        findings = player.reviews[0][2]
        self.assertTrue(any(f["heading"] == "Battery" and "not available" in f["detail"]
                            for f in findings))
        self.assertNotIn("score", result.lower())


class AirspaceRadarTests(unittest.TestCase):
    @staticmethod
    def _row(callsign, lat, lon, on_ground=False):
        return ["abc123", callsign, "Testland", None, None, lon, lat,
                10000, on_ground, 220, 90, 0]

    def test_only_returned_contacts_inside_radius_are_reported(self):
        player = FakePlayer()
        payload = {"time": 1730000000, "states": [
            self._row("BAW123", 28.60, 77.20),
            self._row("GROUND", 28.61, 77.21, on_ground=True),
            self._row("FARAWAY", 40.00, -70.00),
        ]}
        reply = SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)
        with patch("requests.get", return_value=reply) as get:
            result = airspace_radar.run(
                {"latitude": 28.6, "longitude": 77.2, "radius_km": 60},
                player=player)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(len(player.triages), 1)
        self.assertIn("1 live ADS-B contact", player.triages[0][1])
        findings = player.triages[0][2]
        self.assertTrue(any("BAW123" in f["heading"] for f in findings))
        self.assertFalse(any("FARAWAY" in f["heading"] for f in findings))
        self.assertIn("BAW123", result)

    def test_failed_feed_says_no_aircraft_instead_of_inventing_any(self):
        player = FakePlayer()
        with patch("requests.get", side_effect=RuntimeError("offline")):
            result = airspace_radar.run(
                {"latitude": 28.6, "longitude": 77.2}, player=player)
        self.assertIn("unavailable", result)
        self.assertEqual(len(player.triages), 1)
        self.assertIn("No fallback contacts were invented",
                      player.triages[0][2][0]["detail"])
        self.assertIsInstance(airspace_radar.run({}, player=None), str)


class OpticalSolverTests(unittest.TestCase):
    def test_typed_problem_does_not_touch_the_screen(self):
        player = FakePlayer()
        answer = "ANSWER: x = 3.\nWork:\n2x = 6\nx = 3"
        with patch.object(gemini, "text", return_value=answer) as fake, \
             patch.object(optical_solver, "_screenshot_contents",
                          side_effect=AssertionError("screenshot not requested")):
            result = optical_solver.run({"text": "Solve 2x = 6"}, player=player)
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(player.content[0][1], answer)
        self.assertIn("x = 3", result)
        self.assertLess(len(result), 250)

    def test_unavailable_screenshot_says_so_instead_of_guessing(self):
        player = FakePlayer()
        with patch.object(optical_solver, "_screenshot_contents",
                          side_effect=RuntimeError("no display")):
            result = optical_solver.run({}, player=player)
        self.assertEqual(player.content, [])
        self.assertIn("cannot read the screen", result)
        self.assertIsInstance(optical_solver.run({}, player=None), str)


if __name__ == "__main__":
    unittest.main(verbosity=2)
