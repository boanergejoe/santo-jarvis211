"""plugins/hand_gestures.py — voice control for the camera gesture scene."""
from __future__ import annotations

PLUGIN = {
    "name": "hand_gestures",
    "description": (
        "Arm, disarm, test or inspect HOLO-style webcam hand gestures. Pinch to "
        "grab, flick to throw, double-pinch to open, use two hands to zoom or "
        "rotate, peace to reset, two open palms swept down to tidy, and pinch-"
        "twist for 3D props. Scene controls are local and never control the PC."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": [
                    "start", "stop", "test", "status", "arm", "disarm",
                    "scene", "report", "demo", "reset", "tidy", "open",
                    "close", "summary", "explode", "assemble",
                ],
                "description": (
                    "start/arm, stop/disarm, test, status, scene/report, demo, "
                    "reset, tidy, open, close, summary, explode or assemble"
                ),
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
        elif action in ("demo", "reset", "tidy", "open", "close",
                        "summary", "explode", "assemble"):
            ok, message = controller.scene(action, player)
        elif action in ("scene", "report"):
            ok, message = controller.scene("scene", player)
            snapshot = controller.snapshot()
            counts = snapshot.get("counts") or {}
            notable = [f"{k.replace('_', ' ')} {v}" for k, v in
                       sorted(counts.items()) if v and k in (
                           "open_folder", "double_pinch", "fling", "zoom",
                           "rotate", "reset", "tidy", "summarize")]
            if notable:
                message += " Events: " + ", ".join(notable[:5]) + "."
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
        return message if ok else f"Gestures could not complete that: {message}"
    except Exception as e:
        return f"Hand gestures are unavailable: {type(e).__name__}: {e}"
