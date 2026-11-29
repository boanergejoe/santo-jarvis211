"""plugins/_hand_gesture_core.py — camera hand gestures for the desktop console.

No Qt here. This module runs on a worker thread and only talks to the UI through
the thread-safe methods on `player` (write_log / show_content) and to the rest of
the app through core.console. If OpenCV or a camera is missing it says so and
stays offline; it never raises into the plugin loader.

Detection is deliberately simple and dependency-free: a skin-colour mask plus
frame difference gives the moving hand's position. Left/right motion becomes a
swipe, a reversal inside a short window becomes a double wave, and a large,
nearly still mask held in the middle becomes a palm hover. MediaPipe would be
more precise, but it is optional and this works on every install that already
has the webcam preview.
"""
from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np

from core import console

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


def _run_action(action: str) -> str:
    """Carry out an allow-listed gesture action on this worker thread."""
    if action == "none":
        return "mapped to nothing"
    try:
        if action == "next_track":
            from actions.computer_settings import media_next
            media_next()
        elif action == "previous_track":
            from actions.computer_settings import media_previous
            media_previous()
        elif action == "play_pause":
            from actions.computer_settings import media_play_pause
            media_play_pause()
        elif action == "screenshot":
            from actions.computer_control import TOOL
            TOOL["handler"]({"action": "screenshot"}, {})
        elif action == "stop":
            from core import outcome  # noqa: F401  (kept for parity with other actions)
            return "asked the assistant to stop"
        elif action == "new_chat":
            return "new chat requested"
        elif action == "wake":
            from actions.computer_settings import media_play_pause
            media_play_pause()
        else:
            return "unknown action"
        return action
    except Exception as e:
        return f"could not run {action}: {type(e).__name__}: {e}"


class GestureController:
    """One camera recogniser, shared by the console, voice tools and the PWA."""

    def __init__(self):
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._player = None
        self._say = None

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
            console.set_gesture_status(camera="starting", message="Starting camera gestures…")
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="hand-gestures")
            self._thread.start()
            return True, "Camera gestures armed. Wave at the webcam."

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

    # ── the recogniser ────────────────────────────────────────────────────────
    def _loop(self) -> None:
        import cv2

        cap = None
        try:
            cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                console.set_gesture_status(camera="error", message="No webcam is available")
                self._log("ERR: No webcam available for hand gestures.")
                return
            console.set_gesture_status(camera="running",
                                       message="Camera gestures armed — wave, hold or double-wave")
            self._log("SYS: Camera gestures armed.")
            prev = None
            trail: deque = deque(maxlen=14)
            still_since = 0.0
            last_fire = 0.0
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.1)
                    continue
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
                        settings = console.settings()
                        threshold = 90.0 - 55.0 * float(settings.get("gesture_sensitivity") or 0.5)
                        if area >= threshold:
                            cx = 80
                            moment = cv2.moments(contour)
                            if moment.get("m00"):
                                cx = int(moment["m10"] / moment["m00"])
                            trail.append((time.monotonic(), cx / 160.0))
                            still_since = 0.0
                        elif trail:
                            if not still_since:
                                still_since = time.monotonic()
                    gesture = self._classify(trail, still_since)
                    now = time.monotonic()
                    if gesture and now - last_fire > 1.4:
                        last_fire = now
                        self._fire(gesture)
                        trail.clear()
                        still_since = 0.0
                prev = mask
                time.sleep(0.03)
        except Exception as e:
            console.set_gesture_status(camera="error", message=f"Gesture camera stopped: {e}")
            self._log(f"ERR: Gesture recogniser stopped — {e}")
        finally:
            if cap is not None:
                try:
                    cap.release()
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

    def _log(self, text: str) -> None:
        player = self._player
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
