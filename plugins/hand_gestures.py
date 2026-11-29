"""plugins/hand_gestures.py — voice control for the camera gesture recogniser."""
from __future__ import annotations

PLUGIN = {
    "name": "hand_gestures",
    "description": (
        "Arm, disarm, test or inspect webcam hand gestures. Wave or swipe to skip "
        "a track, hold your palm to play or pause, double-wave for a screenshot."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["start", "stop", "test", "status", "arm", "disarm"],
                "description": "start/arm, stop/disarm, test, or status (default)",
            },
        },
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        from plugins._hand_gesture_core import controller

        action = str((parameters or {}).get("action") or "status").strip().lower()
        if action in ("start", "arm"):
            ok, message = controller.start(player)
        elif action in ("stop", "disarm"):
            ok, message = controller.stop()
        elif action == "test":
            ok, message = controller.test(player)
        else:
            state = controller.status()
            ok = True
            message = (f"Camera gestures are {state.get('camera', 'off')}. "
                       f"Last gesture: {state.get('last', 'none')}. "
                       f"Recognised {state.get('count', 0)} so far.")
        if player is not None:
            try:
                player.write_log(f"SYS: {message}")
            except Exception:
                pass
        return message if ok else f"Gestures could not start: {message}"
    except Exception as e:
        return f"Hand gestures are unavailable: {type(e).__name__}: {e}"
