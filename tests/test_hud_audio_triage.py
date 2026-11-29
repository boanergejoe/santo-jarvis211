"""Tests for the Stark-hub HUD choice, mic input gain and triage card payload.

No Qt window is created and no audio stream is opened: only pure helpers and
config accessors are exercised. Run with: python tests/test_hud_audio_triage.py
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import audio_devices
from gui.triage_html import render as render_triage_html
from memory import config_manager


class HudStyleTests(unittest.TestCase):
    def test_dual_is_a_saved_style(self):
        self.assertIn("dual", config_manager.HUD_STYLES)
        with patch.object(config_manager, "load_api_keys",
                          return_value={"hud_style": "DUAL"}):
            self.assertEqual(config_manager.get_hud_style(), "dual")
        with patch.object(config_manager, "load_api_keys",
                          return_value={"hud_style": "nonsense"}):
            self.assertEqual(config_manager.get_hud_style(), "face")

    def test_saving_an_unknown_style_returns_to_the_face(self):
        with patch.object(config_manager, "_save_flag") as save:
            config_manager.save_hud_style("dual")
            save.assert_called_once_with("hud_style", "dual")
        with patch.object(config_manager, "_save_flag") as save:
            config_manager.save_hud_style("broken")
            save.assert_called_once_with("hud_style", "face")


class MicGainTests(unittest.TestCase):
    def test_gain_is_clamped_and_bad_values_are_ignored(self):
        for value, expected in ((None, 1.5), ("bad", 1.5), (0.2, 1.0), (9.0, 3.0),
                                (1.7, 1.7)):
            with self.subTest(value=value):
                with patch.object(config_manager, "load_api_keys",
                                  return_value={"mic_gain": value}):
                    self.assertEqual(config_manager.get_mic_gain(), expected)

    def test_saving_gain_uses_the_config_helper(self):
        with patch.object(config_manager, "_patch_config") as patch_config:
            config_manager.save_mic_gain(2.4)
            patch_config.assert_called_once_with(mic_gain=2.4)
        with patch.object(config_manager, "_patch_config") as patch_config:
            config_manager.save_mic_gain("bad")
            patch_config.assert_not_called()

    def test_quiet_pcm_is_boosted_and_loud_pcm_is_limited(self):
        import numpy as np
        quiet = np.array([1000, -1000], dtype="int16")
        boosted = audio_devices.apply_input_gain(quiet, 2.0)
        self.assertEqual(int(boosted[0]), 2000)
        self.assertEqual(int(boosted[1]), -2000)

        loud = np.array([32767, -32768], dtype="int16")
        limited = audio_devices.apply_input_gain(loud, 3.0)
        self.assertLess(int(np.abs(limited).max()), 32768)
        self.assertGreater(int(limited[0]), 30000)
        self.assertLess(int(limited[1]), -30000)

        self.assertIs(audio_devices.apply_input_gain(quiet, 1.0), quiet)


class TriagePayloadTests(unittest.TestCase):
    def test_tool_supplied_html_is_escaped(self):
        rendered = render_triage_html(
            "TRIAGE", "<b>summary</b>",
            [{"heading": "<script>", "detail": "a & b", "severity": "caution",
              "suggestion": "try <this>"}],
            ["<unknown>"],
        )
        self.assertNotIn("<script>", rendered)
        self.assertNotIn("<b>summary</b>", rendered)
        self.assertIn("&lt;b&gt;summary&lt;/b&gt;", rendered)
        self.assertIn("&lt;SCRIPT&gt;", rendered)  # escaped, then uppercased
        self.assertIn("a &amp; b", rendered)

    def test_empty_payload_says_so_instead_of_looking_broken(self):
        rendered = render_triage_html("EMPTY", "", [], [])
        self.assertIn("no findings were supplied", rendered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
