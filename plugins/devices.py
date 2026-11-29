"""Device ecosystem: a redacted view of real paired devices, no credential leaks."""
from __future__ import annotations

import time

from core import confirm, devices, outcome

PLUGIN = {
    "name": "devices",
    "description": (
        "Show paired devices, their autonomy level and connection state. Use for 'what devices "
        "are paired', 'device ecosystem' or 'grant this device level 2'. Tokens and session "
        "keys are never shown. A device cannot raise its own level: raising always asks on "
        "screen."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "list", "trust"],
                       "description": "status (default), list, trust"},
            "id": {"type": "STRING", "description": "Public device id from list"},
            "level": {"type": "INTEGER", "description": "Autonomy level 1..4"},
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
        lines.append(f"{row['id']} — {row['name']} ({row['method']})")
        lines.append(f"  level {row['autonomy_level']} / {row['trust']} "
                     f"capabilities={', '.join(row['capabilities'])}")
    if not lines:
        lines.append("No paired devices recorded.")
    lines.append("Credentials: omitted. Level changes require a human.")
    return "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    try:
        if action in ("status", "list"):
            rows = devices.snapshot()
            _show(player, "Device ecosystem", _render(rows))
            return devices.status_line()

        if action == "trust":
            device_id = str(params.get("id") or "").strip()
            if not device_id or params.get("level") is None:
                return outcome.ask("devices", "Which device id and what level (1 to 4)?")
            level = int(params["level"])
            if level not in (1, 2, 3, 4):
                return outcome.failed("devices", "level must be 1..4")
            if level == 1:
                return outcome.done("devices_trust", id=device_id, level=1,
                                    note="already the default for a paired device")

            def work():
                result = devices.set_trust(device_id, level)
                if not result.get("ok"):
                    return outcome.failed("devices_trust", result.get("reason", "failed"))
                return outcome.done("devices_trust", id=result["id"], level=level)

            return confirm.request(
                key=f"devices:trust:{device_id}:{level}:{time.time_ns()}",
                title=f"Grant this device autonomy level {level}?",
                detail=("This is a human-only trust decision. The device cannot grant "
                        "itself this level. No token is shown or changed.")[:400],
                run=work)

        return outcome.failed("devices", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("devices", f"{type(e).__name__}: {e}")
