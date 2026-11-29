"""Worker-thread tests for the desktop camera gesture recogniser.

No camera, Qt widget or model is used. The classifier is fed synthetic trails
and the plugin is driven through a fake player, which is the same contract the
voice tool sees. Run with:  python tests/test_hand_gestures.py
"""
import sys
import tempfile
import unittest
from collections import deque
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import console
from plugins import hand_gestures
from plugins import _hand_gesture_core as gestures

TMP = tempfile.TemporaryDirectory(prefix="santo-gesture-test-")
console.DATA_DIR = Path(TMP.name)
console.DOWNLOADS_DIR = console.DATA_DIR / "downloads"
console._STORE = None


class FakePlayer:
    def __init__(self):
        self.logs = []
        self.content = []

    def write_log(self, text):
        self.logs.append(text)

    def show_content(self, title, text):
        self.content.append((title, text))


class ClassifierTests(unittest.TestCase):
    @staticmethod
    def trail(*points):
        return deque(points, maxlen=14)

    def test_a_swipe_left_and_right_have_opposite_directions(self):
        right = self.trail(*[(0.05 * i, 0.2 + 0.08 * i) for i in range(5)])
        left = self.trail(*[(0.05 * i, 0.8 - 0.08 * i) for i in range(5)])
        self.assertEqual(gestures.GestureController._classify(right, 0), "swipe_right")
        self.assertEqual(gestures.GestureController._classify(left, 0), "swipe_left")

    def test_a_reversal_is_a_double_wave(self):
        trail = self.trail((0.0, 0.2), (0.1, 0.6), (0.2, 0.2), (0.3, 0.6))
        self.assertEqual(gestures.GestureController._classify(trail, 0), "double_wave")

    def test_a_held_palm_in_the_middle_hovers(self):
        trail = self.trail((0.0, 0.5), (0.1, 0.5), (0.2, 0.5), (1.2, 0.5))
        self.assertEqual(gestures.GestureController._classify(trail, 0.3), "palm_hover")

    def test_no_signal_is_not_a_gesture(self):
        self.assertEqual(gestures.GestureController._classify(self.trail(), 0), "")
        tiny = self.trail((0.0, 0.5), (0.1, 0.51), (0.2, 0.5))
        self.assertEqual(gestures.GestureController._classify(tiny, 0), "")


class PluginTests(unittest.TestCase):
    def test_test_action_reports_the_allow_listed_mapping(self):
        player = FakePlayer()
        with patch.object(gestures, "_run_action", return_value="stubbed"), \
             patch.object(console, "gesture_action", return_value="next_track"), \
             patch.object(console, "note_gesture", wraps=console.note_gesture) as note:
            answer = hand_gestures.run({"action": "test"}, player=player)
        self.assertIn("wave", answer)
        self.assertIn("next_track", answer)
        self.assertTrue(note.called)
        self.assertTrue(player.logs and "Gesture test" in player.logs[-1])
        self.assertTrue(player.content and player.content[-1][0] == "GESTURE TEST")

    def test_status_and_disarm_work_without_a_camera(self):
        controller = gestures.GestureController()
        with patch.object(console, "set_gesture_status",
                          wraps=console.set_gesture_status) as status:
            ok, message = controller.stop()
        self.assertTrue(ok)
        self.assertIn("disarmed", message.lower())
        self.assertTrue(status.called)
        state = controller.status()
        self.assertFalse(state["running"])
        self.assertEqual(state["camera"], "off")

    def test_plugin_never_raises(self):
        class BrokenController:
            def status(self):
                raise RuntimeError("boom")

        with patch.object(gestures, "controller", BrokenController()):
            answer = hand_gestures.run({"action": "status"})
        self.assertIn("unavailable", answer.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
