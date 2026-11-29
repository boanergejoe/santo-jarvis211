"""Robotics: declared adapters only. No hardware is assumed or invented."""
from __future__ import annotations

from core import robotics, outcome

PLUGIN = {
    "name": "robotics",
    "description": (
        "Show which robot and device adapters are declared and whether a user-owned transport "
        "is registered. Use for 'robotics status', 'list robot adapters' or 'call [adapter] "
        "[action]'. No ROS 2, MQTT or GPIO driver exists here; nothing is claimed as verified "
        "hardware, and every actuation asks for a fresh yes/no."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "list", "call"],
                       "description": "status (default), list, call"},
            "adapter": {"type": "STRING",
                        "description": "home_assistant, ros2, mqtt or serial_gpio"},
            "command": {"type": "STRING", "description": "Action for the adapter"},
        },
        "required": [],
    },
}


def _show(player, title, text):
    if player:
        try:
            player.show_content(title, str(text)[:4000])
        except Exception:
            pass


def _render(rows: list[dict]) -> str:
    lines = []
    for row in rows:
        lines.append(f"{row['name']}: available={str(row['available']).lower()} "
                     f"verified={str(row['verified']).lower()} "
                     f"observed={str(row['observed']).lower()}")
        lines.append(f"  {row['description']} — {row['reason']}")
    return "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    try:
        if action in ("status", "list"):
            data = robotics.status()
            rows = data["adapters"]
            _show(player, "Robotics adapters", _render(rows) + "\n" + data["note"])
            return robotics.status_line()

        if action == "call":
            adapter = str(params.get("adapter") or "").strip()
            command = str(params.get("command") or "read").strip()
            if not adapter:
                return outcome.ask("robotics", "Which adapter should I call?")
            text = robotics.invoke(adapter, command, source="voice")
            if text.startswith("status=") and "unverified" in text:
                return text
            return text

        return outcome.failed("robotics", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("robotics", f"{type(e).__name__}: {e}")
