"""Offline tests for the HOLO-style gesture scene.

No camera, Qt widget, model or network is used. Synthetic 21-point hands are
fed straight into the worker-thread state machine with an explicit clock, so the
same thresholds the browser reference uses can be checked on every install.
Run with:  python tests/test_holo_gestures.py
"""
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import console, gesture_vision
from core.gesture_space import (
    PINCH_EARN, PINCH_IN, GestureSpace, HandFeatures, metrics_from_landmarks,
    synthetic_hand,
)
from plugins import _hand_gesture_core as gesture_core
from plugins import hand_gestures

W, H = 1280, 720
TMP = tempfile.TemporaryDirectory(prefix="santo-holo-gesture-test-")
console.DATA_DIR = Path(TMP.name)
console.DOWNLOADS_DIR = console.DATA_DIR / "downloads"
console._STORE = None


class FakePlayer:
    def __init__(self):
        self.logs = []
        self.content = []
        self.stages = []

    def write_log(self, text):
        self.logs.append(text)

    def show_content(self, title, text):
        self.content.append((title, text))

    def show_gesture_stage(self, snapshot):
        self.stages.append(dict(snapshot))


def feed(space, clock, pose, x, y, pose_b=None, xb=0.5, yb=0.5, step=33):
    """Feed one deterministic frame; clock is a one-item list of milliseconds."""
    clock[0] += step
    a = metrics_from_landmarks(synthetic_hand(x, y, pose), W, H)
    b = (metrics_from_landmarks(synthetic_hand(xb, yb, pose_b), W, H)
         if pose_b else None)
    space.ingest([a, b], clock[0])


def aim(card):
    """Screen point to normalised camera point (the reference mirrors x)."""
    return 1.0 - float(card.x) / W, float(card.y) / H


class VisionTests(unittest.TestCase):
    def test_landmark_gates_match_the_reference(self):
        opened = metrics_from_landmarks(synthetic_hand(.5, .5, "open"), W, H)
        closed = metrics_from_landmarks(synthetic_hand(.5, .5, "fist"), W, H)
        pinch = metrics_from_landmarks(synthetic_hand(.5, .5, "pinch"), W, H)
        peace = metrics_from_landmarks(synthetic_hand(.5, .5, "peace"), W, H)
        self.assertTrue(opened.open and all(t > 1.45 for t in opened.tips))
        self.assertTrue(closed.fist and all(t < 1.05 for t in closed.tips))
        self.assertLess(pinch.pinch, PINCH_IN)
        self.assertTrue(peace.peace)
        self.assertEqual(peace.pose, "peace")

    def test_opencv_fallback_runs_without_a_model_or_a_hand(self):
        with patch.object(gesture_vision, "model_path", return_value=None):
            hands = gesture_vision.detect_hands(
                np.zeros((240, 320, 3), dtype=np.uint8), W, H)
        self.assertEqual(hands, [])


class SceneTests(unittest.TestCase):
    def test_pinch_selects_grabs_and_drags_a_card(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        card = next(c for c in space.cards if c.kind == "folder")
        x, y = aim(card)
        start_x = card.x
        for _ in range(3):
            feed(space, clock, "open", x, y)
        for _ in range(2):
            feed(space, clock, "pinch", x, y)
        self.assertEqual(space.drag["card"], card.id)
        self.assertEqual(space.counts.get("grab"), 1)
        for step in range(1, 7):
            feed(space, clock, "pinch", x - step * 0.02, y)
        self.assertGreater(abs(card.x - start_x), 80)

    def test_double_pinch_opens_a_folder(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        folder = next(c for c in space.cards if c.kind == "folder")
        x, y = aim(folder)
        before = len(space.cards)
        for _ in range(3):
            feed(space, clock, "open", x, y)
        for _ in range(2):
            feed(space, clock, "pinch", x, y)
        for _ in range(4):
            feed(space, clock, "open", x, y)
        for _ in range(2):
            feed(space, clock, "pinch", x, y)
        for _ in range(2):
            feed(space, clock, "open", x, y)
        self.assertTrue(folder.open)
        self.assertGreater(len(space.cards), before)
        self.assertEqual(space.counts.get("double_pinch"), 1)
        self.assertEqual(space.counts.get("open_folder"), 1)

    def test_flick_release_throws_with_momentum(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        card = next(c for c in space.cards if c.kind == "folder")
        x, y = aim(card)
        for _ in range(3):
            feed(space, clock, "open", x, y)
        for _ in range(2):
            feed(space, clock, "pinch", x, y)
        for step in range(1, 9):
            feed(space, clock, "pinch", x - step * 0.025, y)
        feed(space, clock, "open", x - 0.2, y)
        self.assertGreater(math.hypot(card.vx, card.vy), 4.0)
        self.assertEqual(space.counts.get("fling"), 1)
        self.assertIsNone(space.drag["card"])

    def test_two_hands_zoom_and_rotate_the_world(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        for _ in range(3):
            feed(space, clock, "pinch", .40, .12, "pinch", .60, .12)
        for step in range(1, 9):
            feed(space, clock, "pinch", .5 - (.10 + step * .01), .12 - step * .005,
                 "pinch", .5 + (.10 + step * .01), .12 + step * .005)
        self.assertGreater(space.counts.get("zoom", 0), 0)
        self.assertGreater(space.counts.get("rotate", 0), 0)
        self.assertEqual((space.world or {}).get("mode"), "world")

    def test_peace_sign_resets_the_board(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        original = [(c.title, c.x) for c in space.cards]
        for step in range(5):
            feed(space, clock, "pinch", .35 + step * .06, .3,
                 "pinch", .70 + step * .02, .3)
        for step in range(8):
            feed(space, clock, "peace", .5, .45)
        self.assertEqual(space.counts.get("reset"), 1)
        self.assertEqual([(c.title, c.x) for c in space.cards], original)

    def test_two_open_palms_swept_down_tidy_into_a_grid(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        for step in range(10):
            feed(space, clock, "open", .35, .28 + step * .04,
                 "open", .65, .28 + step * .04)
        self.assertEqual(space.counts.get("tidy"), 1)
        targets = [c.tx for c in space.cards if c.tx is not None]
        self.assertGreaterEqual(len(targets), 3)
        self.assertGreaterEqual(len(set(round(t) for t in targets)), 2)

    def test_3d_prop_twists_and_explodes(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        prop = next(c for c in space.cards if c.kind == "obj")
        x, y = aim(prop)
        for _ in range(3):
            feed(space, clock, "open", x, y)
        for _ in range(2):
            feed(space, clock, "pinch", x, y)
        self.assertEqual(space.drag["card"], prop.id)
        for step in range(4):
            palm = space.hands[0].features.palm
            angle = step * .25
            hand = HandFeatures(
                palm=palm,
                tip=(palm[0] + 40 * math.cos(angle), palm[1] + 40 * math.sin(angle)),
                span=.1, span_px=50, pinch=.1, tips=(1.5, 1.5, 1.5, 1.5))
            clock[0] += 33
            space.ingest([hand], clock[0])
        self.assertGreater(abs(prop.ry), .1)
        self.assertNotEqual(prop.spin_y, 0.0)
        prop.s = prop.s_t = 1.9
        for _ in range(30):
            space.step(1.0 / 60.0)
        self.assertGreater(prop.explode, .3)
        self.assertEqual(space.counts.get("explode_open"), 1)

    def test_scene_events_reach_the_assistant_and_the_stage(self):
        player = FakePlayer()
        controller = gesture_core.GestureController()
        ok, message = controller.scene("demo", player)
        self.assertTrue(ok)
        self.assertIn("demo", message.lower())
        snapshot = controller.snapshot()
        self.assertTrue(player.stages)
        self.assertEqual(player.stages[-1]["cards"], snapshot["cards"])
        counts = snapshot.get("counts") or {}
        self.assertGreater(counts.get("open_folder", 0), 0)
        self.assertGreater(counts.get("double_pinch", 0), 0)
        self.assertGreater(counts.get("fling", 0), 0)
        self.assertTrue(player.logs)
        published = console.gesture_scene()
        self.assertEqual(published.get("counts", {}).get("fling"), counts["fling"])
        self.assertIn("scene", hand_gestures.run({"action": "report"}).lower())

    def test_scene_event_actions_stay_allow_listed(self):
        from memory import config_manager
        config = {}

        def save_config(name, data):
            config.clear()
            config.update(data)

        with patch.object(config_manager, "get_plugin_config",
                          side_effect=lambda name: dict(config)), \
             patch.object(config_manager, "save_plugin_config",
                          side_effect=save_config), \
             patch.object(config_manager, "get_hud_style", return_value="face"), \
             patch.object(config_manager, "save_hud_style"):
            console.update_settings(gesture_actions={"double_pinch": "run_shell_command"})
            self.assertIn(console.gesture_action("double_pinch"), console._SAFE_ACTIONS)
            self.assertEqual(console.gesture_action("double_pinch"), "none")


class GestureCoverageTests(unittest.TestCase):
    """Individual gestures, gates and timing from synthetic input.

    Every time below comes from the explicit synthetic clock, so the latency
    figures are state-machine latency (milliseconds to an event), not real
    webcam latency. No camera, model or Qt widget is involved.
    """

    @staticmethod
    def pinch_pair(space, clock, angle=0.0, radius=170.0, step=33):
        """Two pinched hands at a fixed screen separation, rotated by ``angle``."""
        cx, cy = W * 0.5, H * 0.12
        ax, ay = cx - radius * math.cos(angle), cy - radius * math.sin(angle)
        bx, by = cx + radius * math.cos(angle), cy + radius * math.sin(angle)
        feed(space, clock, "pinch", 1.0 - ax / W, ay / H,
             "pinch", 1.0 - bx / W, by / H, step=step)

    def test_rotation_alone_turns_the_world_without_separation_change(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        for _ in range(4):
            self.pinch_pair(space, clock)
        start = (space.world or {}).get("a0")
        self.assertIsNotNone(start)
        for index in range(1, 9):
            self.pinch_pair(space, clock, angle=index * 0.06)
        self.assertEqual((space.world or {}).get("mode"), "world")
        self.assertGreater(space.counts.get("rotate", 0), 0)
        self.assertGreater(abs((space.world or {}).get("a0", start) - start), 0.1)
        # The radius never changed; any zoom seen is filter settling, not a new
        # two-hand zoom gesture.
        self.assertLessEqual(space.counts.get("zoom", 0),
                             space.counts.get("rotate", 0))

    def test_a_still_pair_does_not_fire_zoom_or_rotate(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        for _ in range(10):
            self.pinch_pair(space, clock)
        self.assertEqual(space.counts.get("zoom", 0), 0)
        self.assertEqual(space.counts.get("rotate", 0), 0)

    def test_palm_to_fist_force_pull_is_recognised(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        for _ in range(3):
            feed(space, clock, "open", .5, .5)
        self.assertTrue(space.hands[0].open)
        feed(space, clock, "fist", .5, .5)
        self.assertEqual(space.counts.get("pull", 0), 1)
        self.assertFalse(space.hands[0].open)
        self.assertEqual(space.counts.get("grab", 0), 0)

    def test_pointing_is_detected_but_does_not_grab(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        for _ in range(4):
            feed(space, clock, "point", .5, .5)
        hand = space.hands[0].features
        self.assertTrue(hand.point)
        self.assertEqual(hand.pose, "point")
        self.assertEqual(space.snapshot()["hands"][0]["pose"], "point")
        self.assertIsNone(space.drag["card"])
        self.assertEqual(space.counts.get("grab", 0), 0)

    def test_a_single_pinch_frame_cannot_grab(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        for _ in range(3):
            feed(space, clock, "open", .5, .4)
        feed(space, clock, "pinch", .5, .4)
        feed(space, clock, "open", .5, .4)
        self.assertGreaterEqual(PINCH_EARN, 2)
        self.assertFalse(space.hands[0].pinch)
        self.assertEqual(space.counts.get("grab", 0), 0)

    def test_peace_and_tidy_have_a_cooldown(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        for _ in range(8):
            feed(space, clock, "peace", .5, .45)
        self.assertEqual(space.counts.get("reset", 0), 1)
        for _ in range(8):
            feed(space, clock, "peace", .5, .45)
        self.assertEqual(space.counts.get("reset", 0), 1)   # 2500 ms gate
        clock[0] += 2600
        for _ in range(8):
            feed(space, clock, "peace", .5, .45)
        self.assertEqual(space.counts.get("reset", 0), 2)

        sweep = GestureSpace(W, H)
        sweep_clock = [0.0]

        def sweep_down():
            for index in range(10):
                feed(sweep, sweep_clock, "open", .35, .28 + index * .04,
                     "open", .65, .28 + index * .04)

        sweep_down()
        self.assertEqual(sweep.counts.get("tidy", 0), 1)
        sweep_down()
        self.assertEqual(sweep.counts.get("tidy", 0), 1)   # 1400 ms gate
        sweep_clock[0] += 1500
        sweep_down()
        self.assertEqual(sweep.counts.get("tidy", 0), 2)

    def test_synthetic_latency_is_measured_from_the_clock(self):
        space = GestureSpace(W, H)
        clock = [0.0]
        card = next(c for c in space.cards if c.kind == "folder")
        x, y = aim(card)
        frames = 0
        for _ in range(3):
            feed(space, clock, "open", x, y)
            frames += 1
        while space.counts.get("grab", 0) == 0 and frames < 12:
            feed(space, clock, "pinch", x, y)
            frames += 1
        self.assertGreater(space.counts.get("grab", 0), 0)
        self.assertEqual(frames, 3 + PINCH_EARN)
        self.assertEqual(clock[0], frames * 33)

        peace_space = GestureSpace(W, H)
        peace_clock = [0.0]
        for index in range(8):
            feed(peace_space, peace_clock, "peace", .5, .45)
            if peace_space.counts.get("reset", 0):
                self.assertEqual(peace_clock[0], (index + 1) * 33)
                break
        else:
            self.fail("peace never fired within eight held frames")

    def test_confidence_gates_and_sensitivity_are_explicit(self):
        for name in ("MIN_DETECTION_CONFIDENCE", "MIN_PRESENCE_CONFIDENCE",
                     "MIN_TRACKING_CONFIDENCE"):
            value = getattr(gesture_vision, name)
            self.assertGreater(value, 0.0)
            self.assertLessEqual(value, 1.0)
        self.assertGreater(gesture_vision.min_contour_area(0.0),
                           gesture_vision.min_contour_area(1.0))
        self.assertEqual(gesture_vision.min_contour_area(-3),
                         gesture_vision.min_contour_area(0.0))
        self.assertEqual(gesture_vision.min_contour_area(9),
                         gesture_vision.min_contour_area(1.0))
        self.assertEqual(gesture_vision.clamp_sensitivity(0), 0.0)
        self.assertEqual(gesture_vision.clamp_sensitivity(None), 0.5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
