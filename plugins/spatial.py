"""Spatial: declared WebXR routes only. No session is ever claimed active here."""
from __future__ import annotations

from core import outcome, spatial

PLUGIN = {
    "name": "spatial",
    "description": (
        "Describe the declared spatial / WebXR routes and their real support state. Use for "
        "'spatial status', 'is AR available' or 'list XR routes'. No XR session or headset "
        "integration is implemented; the avatar and CAD preview are not reported as AR/VR."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "describe"],
                       "description": "status (default) or describe"},
            "route": {"type": "STRING",
                      "description": "immersive-ar, immersive-vr, inline or device-orientation"},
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
        lines.append(f"{row['name']}: route={row['route']} supported="
                     f"{str(row['supported']).lower()} active="
                     f"{str(row['session_active']).lower()}")
        lines.append(f"  {row['description']} — needs {row['requires']}")
    return "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    try:
        if action == "status":
            data = spatial.status()
            _show(player, "Spatial routes", _render(data["routes"]) + "\n" + data["note"])
            return spatial.status_line()

        if action == "describe":
            route = str(params.get("route") or "").strip()
            if not route:
                return outcome.ask("spatial", "Which route should I describe?")
            row = spatial.describe(route)
            if isinstance(row, str):
                return row
            _show(player, f"Spatial route — {row['name']}", _render([row]))
            return (f"action=spatial route={row['name']} supported="
                    f"{str(row['supported']).lower()} transport=not_implemented")

        return outcome.failed("spatial", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("spatial", f"{type(e).__name__}: {e}")
