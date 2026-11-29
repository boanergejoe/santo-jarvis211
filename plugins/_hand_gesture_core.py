"""plugins/_hand_gesture_core.py — camera hand gestures for the desktop console.

No Qt here. This module runs on a worker thread and only talks to the UI through
the thread-safe methods on `player` (write_log / show_content / show_gesture_stage)
and to the rest of the app through core.console. If OpenCV or a camera is missing
it says so and stays offline; it never raises into the plugin loader.

`core.gesture_vision` extracts up to two hands from each frame — real MediaPipe
landmarks when an optional local model is present, otherwise OpenCV hull features.
`core.gesture_space` turns those hands into a HOLO-style scene: pinch/grab, drag,
flick, double-pinch open, two-hand zoom/rotate, peace reset, tidy grid and 3D
props. The older skin/motion classifier still handles plain swipes when no hand
is recognised, so the existing media mappings keep working.
"""
from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np

from core import console, gesture_vision
from core.gesture_space import GestureSpace

_GESTURES = {
    "wave": "next_track",
    "swipe_left": "next_track",
    "swipe": "next_track",
    "swipe_right": "previous_track",
    "palm_hover": "play_pause",
    "hover": "play_pause",
    "double_wave": "screenshot",
    "double": "screenshot",
}

_SCENE_W, _SCENE_H = 1280, 720
_STAGE_INTERVAL = 0.08           # ~12 snapshots/sec is plenty for a HUD stage
_SCENE_NOTICE = (
    "open_folder", "close_folder", "open_note", "double_pinch", "fling",
    "summarize", "reset", "tidy", "dock", "dismiss", "explode", "assemble",
)


def _scene_notes() -> list[dict] | None:
    """Use the user's console notes as scene folders when they exist."""
    try:
        rows = console.notes()[:24]
        notes = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            tags = row.get("tags") or ["NOTES"]
            notes.append({
                "title": str(row.get("title") or "Untitled note")[:80],
                "text": str(row.get("text") or "")[:2000],
                "tags": tags if isinstance(tags, (list, tuple)) else ["NOTES"],
            })
        return notes or None
    except Exception:
        return None


def _run_action(action: str) -> str:
    """Carry out an allow-listed gesture action through the governed boundary.

    A camera gesture is an untrusted, non-conversation source. It now passes
    through the same Guardian authority as a spoken tool call: low-risk media
    cues run when policy allows, a screenshot needs a fresh on-screen yes/no,
    and an emergency stop blocks all of them. The real driver is still the
    existing action handler — this adds no second executor.
    """
    from core import computer_control

    name = str(action or "").strip().lower()
    if name == "none":
        return "mapped to nothing"
    if name == "stop":
        return "asked the assistant to stop"
    if name == "new_chat":
        return "new chat requested"

    route = {
        "next_track": ("media_next", "media_next"),
        "previous_track": ("media_previous", "media_previous"),
        "play_pause": ("play_pause", "media_play_pause"),
        "wake": ("wake_media", "media_play_pause"),
        "screenshot": ("screenshot", ""),
    }
    if name not in route:
        return "unknown action"
    capability, setting_fn = route[name]

    def runner():
        if name == "screenshot":
            from actions.computer_control import TOOL
            TOOL["handler"]({"action": "screenshot"}, {})
        else:
            from actions import computer_settings
            getattr(computer_settings, setting_fn)()
        return name

    try:
        result = computer_control.invoke(capability, runner, source="background")
    except Exception as e:
        return f"could not run {action}: {type(e).__name__}: {e}"
    return name if result.allowed else (result.response or "not allowed")


class GestureController:
    """One camera recogniser, shared by the console, voice tools and the PWA."""

    def __init__(self):
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._player = None
        self._say = None
        self._space: GestureSpace | None = None
        self._last_snapshot: dict = {}

    def space(self) -> GestureSpace:
        """The single worker-thread scene, created lazily for tests/offline use."""
        with self._lock:
            if self._space is None:
                self._space = GestureSpace(
                    _SCENE_W, _SCENE_H, notes=_scene_notes(),
                    clock=lambda: time.monotonic() * 1000.0)
            return self._space

    def snapshot(self) -> dict:
        """A plain-JSON copy of the last published scene state."""
        with self._lock:
            return dict(self._last_snapshot)

    def _publish(self, snapshot: dict | None, player=None) -> None:
        snapshot = dict(snapshot or {})
        with self._lock:
            self._last_snapshot = snapshot
        console.set_gesture_scene(snapshot)
        target = self._player if player is None else player
        if target is not None:
            try:
                stage = getattr(target, "show_gesture_stage", None)
                if callable(stage):
                    stage(snapshot)
            except Exception:
                pass

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, player=None, say=None) -> tuple[bool, str]:
        with self._lock:
            if self.running:
                return True, "Camera gestures are already running."
            try:
                import cv2  # noqa: F401
            except Exception as e:
                console.set_gesture_status(camera="error", message=f"OpenCV unavailable: {e}")
                return False, f"OpenCV is not installed ({e})."
            self._stop.clear()
            self._player, self._say = player, say
            try:
                self.space().reset(emit=False)
            except Exception:
                pass
            console.set_gesture_status(camera="starting", message="Starting camera gestures…")
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="hand-gestures")
            self._thread.start()
            return True, "Camera gestures armed. Wave, pinch, drag, flick or use two hands."

    def stop(self) -> tuple[bool, str]:
        with self._lock:
            self._stop.set()
            thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            try:
                thread.join(timeout=2.0)
            except Exception:
                pass
        console.set_gesture_status(camera="off", message="Camera gestures disarmed")
        return True, "Camera gestures disarmed."

    def test(self, player=None) -> tuple[bool, str]:
        """Fire a synthetic wave so the user can check the mapping without a camera."""
        action = console.gesture_action("wave")
        state = console.note_gesture("wave (test)", action)
        done = _run_action(action)
        message = f"Gesture test: wave → {action} ({done})."
        if player is not None:
            try:
                player.write_log(f"SYS: {message}")
                player.show_content("GESTURE TEST", f"Recognised: wave\nAction: {action}\n{done}")
            except Exception:
                pass
        return True, message

    def status(self) -> dict:
        state = console.gesture_status()
        state["running"] = self.running
        return state

    def scene(self, action: str = "scene", player=None) -> tuple[bool, str]:
        """Run an allow-listed scene control without touching Qt or the camera."""
        try:
            space = self.space()
            action = str(action or "scene").strip().lower()
            aliases = {"organise": "tidy", "organize": "tidy", "grid": "tidy",
                       "restore": "reset", "gist": "summary", "open_folder": "open",
                       "close_folder": "close"}
            action = aliases.get(action, action)
            if action in ("report", "snapshot"):
                message = space.scene_action("scene")
            else:
                message = space.scene_action(action)
            if action == "demo":
                # A demo returns its own summary; publish the full state below.
                for event in space.drain_events(limit=40):
                    self._log(f"SYS: Gesture demo {event.get('event', '')}: "
                              f"{event.get('detail', '')}", player)
            self._publish(space.snapshot(), player)
            return True, message
        except Exception as e:
            return False, f"Gesture scene failed: {type(e).__name__}: {e}"

    def _handle_scene_events(self, space: GestureSpace, now: float) -> None:
        """Turn scene events into console state, safe actions and AI feedback."""
        events = space.drain_events()
        if not events:
            return
        settings = console.settings()
        for event in events:
            name = str(event.get("event") or "")
            detail = str(event.get("detail") or "")
            action = console.gesture_action(name)
            done = _run_action(action) if action and action != "none" else ""
            console.note_gesture(name, action)
            self._log(f"SYS: Gesture scene {name}: {detail}")
            if name in _SCENE_NOTICE and self._player is not None:
                try:
                    text = str(event.get("text") or "").strip()
                    body = f"{name.replace('_', ' ').title()}: {detail}"
                    if text:
                        body += f"\n{text[:300]}"
                    self._player.show_content("GESTURE SCENE", body)
                except Exception:
                    pass
            if (name in _SCENE_NOTICE and settings.get("gesture_voice_feedback")
                    and callable(self._say)):
                try:
                    self._say(f"[GESTURE SCENE] The user made a "
                              f"{name.replace('_', ' ')} gesture in the gesture scene. "
                              f"Say in one short sentence what happened. "
                              f"Detail: {detail[:120]}. Do not call a tool.")
                except Exception:
                    pass

    # ── the recogniser ────────────────────────────────────────────────────────
    def _loop(self) -> None:
        import cv2

        cap = None
        space = self.space()
        try:
            cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                console.set_gesture_status(camera="error", message="No webcam is available")
                self._log("ERR: No webcam available for hand gestures.")
                return
            console.set_gesture_status(
                camera="running",
                message="HOLO gestures armed — pinch, drag, flick, two hands, peace")
            self._log("SYS: HOLO gesture scene armed.")
            prev = None
            trail: deque = deque(maxlen=14)
            still_since = 0.0
            last_fire = 0.0
            last_tick = time.monotonic()
            last_stage = 0.0
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.1)
                    continue
                now = time.monotonic()
                dt = max(0.0, min(0.1, now - last_tick))
                last_tick = now
                settings = console.settings()

                # Up to two hands: MediaPipe landmarks if a local model exists,
                # otherwise the OpenCV hull fallback. Always on this worker thread.
                hands = gesture_vision.detect_hands(
                    frame, _SCENE_W, _SCENE_H,
                    settings.get("gesture_sensitivity", 0.5))
                space.ingest(hands)
                space.step(dt)
                self._handle_scene_events(space, now)
                if now - last_stage >= _STAGE_INTERVAL:
                    self._publish(space.snapshot())
                    last_stage = now

                if hands:
                    prev = None
                    trail.clear()
                    still_since = 0.0
                else:
                    # The old one-contour media gestures still work when the
                    # hand finder has nothing to lock onto.
                    small = cv2.resize(frame, (160, 120))
                    small = cv2.flip(small, 1)
                    ycrcb = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
                    mask = cv2.inRange(ycrcb, (0, 133, 77), (255, 173, 127))
                    if prev is not None:
                        diff = cv2.absdiff(mask, prev)
                        diff = cv2.morphologyEx(diff, cv2.MORPH_OPEN,
                                                np.ones((3, 3), np.uint8))
                        diff = cv2.dilate(diff, np.ones((5, 5), np.uint8), iterations=1)
                        contours, _ = cv2.findContours(diff, cv2.RETR_EXTERNAL,
                                                       cv2.CHAIN_APPROX_SIMPLE)
                        if contours:
                            contour = max(contours, key=cv2.contourArea)
                            area = float(cv2.contourArea(contour))
                            threshold = 90.0 - 55.0 * gesture_vision.clamp_sensitivity(
                                settings.get("gesture_sensitivity", 0.5))
                            if area >= threshold:
                                cx = 80
                                moment = cv2.moments(contour)
                                if moment.get("m00"):
                                    cx = int(moment["m10"] / moment["m00"])
                                trail.append((now, cx / 160.0))
                                still_since = 0.0
                            elif trail:
                                if not still_since:
                                    still_since = now
                        gesture = self._classify(trail, still_since)
                        if gesture and now - last_fire > 1.4:
                            last_fire = now
                            self._fire(gesture)
                            trail.clear()
                            still_since = 0.0
                    prev = mask
                time.sleep(0.02)
        except Exception as e:
            console.set_gesture_status(camera="error", message=f"Gesture camera stopped: {e}")
            self._log(f"ERR: Gesture recogniser stopped — {e}")
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
            try:
                self._publish(space.snapshot())
            except Exception:
                pass
            if not self._stop.is_set():
                console.set_gesture_status(camera="off", message="Camera gestures stopped")

    @staticmethod
    def _classify(trail: deque, still_since: float) -> str:
        if len(trail) < 4:
            return ""
        now, latest = trail[-1]
        if still_since and now - still_since > 0.8 and 0.25 < latest < 0.75:
            return "palm_hover"
        moves = []
        points = list(trail)[-8:]
        for (t0, x0), (t1, x1) in zip(points, points[1:]):
            if t1 - t0 > 0.45:
                continue
            dx = x1 - x0
            if abs(dx) > 0.035:
                moves.append(1 if dx > 0 else -1)
        if len(moves) < 2:
            return ""
        # A back-and-forth inside the window is the reference double wave.
        if len(moves) >= 3 and moves[-1] != moves[-2] and moves[-2] != moves[-3]:
            return "double_wave"
        direction = moves[-1]
        return "swipe_right" if direction > 0 else "swipe_left"

    def _log(self, text: str, player=None) -> None:
        player = self._player if player is None else player
        if player is not None:
            try:
                player.write_log(text)
                return
            except Exception:
                pass
        print(f"[Gestures] {text}")

    def _fire(self, gesture: str) -> None:
        action = console.gesture_action(gesture)
        state = console.note_gesture(gesture, action)
        done = _run_action(action)
        settings = console.settings()
        message = f"{gesture.replace('_', ' ')} → {action}: {done}"
        self._log(f"SYS: Gesture {message}")
        if settings.get("gesture_voice_feedback") and callable(self._say):
            try:
                self._say(f"[GESTURE] The user made a {gesture.replace('_', ' ')} gesture. "
                          f"Say in one short sentence that it was recognised and what happened: "
                          f"{done}. Do not call a tool.")
            except Exception:
                pass


controller = GestureController()
