"""core/spatial.py — declared-only WebXR / spatial routes, no invented session.

WHY THIS IS DECLARED-ONLY
    No WebXR session, AR compositor, 6-DoF tracker or device-orientation bridge
    exists in this app today. The avatar projections (``suit``/``arc``/``hub``)
    and the Project Lab preview are real 2-D / software-3-D renderers, but they
    are not an XR session. This module states that plainly: every route is
    ``declared``, ``supported=False`` and ``transport=not_implemented`` until a
    user-owned probe actually reports support. Even then, a session is never
    claimed active by this module — it only describes the route.

REUSE
    ``core.outcome`` for speech and the existing avatar/mesh geometry as the
    thing an XR layer could one day draw. No Qt, no browser, no new dependency.
"""
from __future__ import annotations

import threading

from core import outcome

_LOCK = threading.RLock()
_PROBES: dict[str, object] = {}

ROUTES: dict[str, dict] = {
    "immersive-ar": {"description": "WebXR immersive AR session", "mode": "ar",
                     "requires": "WebXR-capable browser and device"},
    "immersive-vr": {"description": "WebXR immersive VR session", "mode": "vr",
                     "requires": "WebXR headset and browser"},
    "inline": {"description": "WebXR inline preview", "mode": "inline",
               "requires": "WebXR-capable browser"},
    "device-orientation": {"description": "Phone rotation as a view cue",
                           "mode": "sensor", "requires": "DeviceOrientation bridge"},
}


def register_probe(route: str, probe) -> None:
    """Register a real support probe (code-level, e.g. navigator.xr check)."""
    key = str(route or "").strip().lower()
    if key not in ROUTES or not callable(probe):
        raise ValueError("unknown route or no probe callable")
    with _LOCK:
        _PROBES[key] = probe


def supported(route: str) -> bool:
    """True only when a registered probe actually says yes. Never inferred."""
    key = str(route or "").strip().lower()
    with _LOCK:
        probe = _PROBES.get(key)
    if key not in ROUTES or not callable(probe):
        return False
    try:
        return bool(probe(key))
    except Exception:
        return False


def routes() -> list[dict]:
    with _LOCK:
        probes = dict(_PROBES)
    out = []
    for name, spec in sorted(ROUTES.items()):
        probed = callable(probes.get(name))
        out.append({"name": name, "description": spec["description"],
                    "requires": spec["requires"], "route": "declared",
                    "supported": supported(name) if probed else False,
                    "probe_registered": probed,
                    "transport": "not_implemented",
                    "session_active": False,
                    "verified": False})
    return out


def status() -> dict:
    rows = routes()
    return {"routes": rows, "any_supported": any(r["supported"] for r in rows),
            "session_active": False, "transport": "not_implemented",
            "note": ("No XR session is implemented. Avatar and CAD renderers are 2-D / "
                     "software-3-D and are not reported as AR or VR.")}


def describe(route: str) -> dict:
    name = str(route or "").strip().lower()
    row = next((r for r in routes() if r["name"] == name), None)
    if row is None:
        return outcome.failed("spatial", "unknown route", route=name)
    return row


def status_line() -> str:
    data = status()
    return (f"action=spatial routes={len(data['routes'])} "
            f"supported={str(data['any_supported']).lower()} "
            "session=none transport=not_implemented")
