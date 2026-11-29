"""Real route briefing from OSRM and Nominatim — no canned travel times.

The reference app fabricated "24 minutes / 12.5 km" when routing failed. This
port only reports a live route it actually fetched. Addresses come from the
call or from Plugin Settings; if geocoding or routing is unavailable it says so.
"""
from __future__ import annotations

from urllib.parse import urlencode

from memory import config_manager
from plugins import _store

_NS = "commute"

PLUGIN_SETTINGS = {
    "namespace": _NS,
    "title": "COMMUTE — SAVED PLACES",
    "fields": [
        {"key": "home_address", "label": "Home address", "type": "text"},
        {"key": "work_address", "label": "Work address", "type": "text"},
    ],
}

PLUGIN = {
    "name": "commute_traffic",
    "description": (
        "Give a real driving route and travel time between addresses. Use for "
        "'how long is my commute', 'route from home to work', 'traffic to <place>'. "
        "Needs addresses from the request or saved in Plugin Settings. Uses live "
        "public Nominatim/OSRM lookups and reports failure honestly rather than "
        "inventing a travel time."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "from_address": {"type": "STRING", "description": "Starting address, or leave empty for saved home."},
            "to_address": {"type": "STRING", "description": "Destination address, or leave empty for saved work."},
            "preset": {"type": "STRING", "description": "home_work, to_home or to_work."},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Live driving route briefing between real addresses.",
}

_HEADERS = {"User-Agent": "S.A.N.T.O-route-briefing/1.0 (personal assistant)"}


def _addresses(preset: str) -> tuple[str, str]:
    cfg = config_manager.get_plugin_config(_NS)
    home = str(cfg.get("home_address") or "").strip()
    work = str(cfg.get("work_address") or "").strip()
    if preset == "to_home":
        return work, home
    if preset == "to_work":
        return home, work
    return home, work


def _geocode(address: str):
    import requests

    url = "https://nominatim.openstreetmap.org/search?" + urlencode(
        {"format": "json", "limit": 1, "q": address})
    reply = requests.get(url, headers=_HEADERS, timeout=10)
    reply.raise_for_status()
    rows = reply.json()
    if not isinstance(rows, list) or not rows:
        return None
    row = rows[0]
    lat, lon = float(row["lat"]), float(row["lon"])
    return lat, lon, str(row.get("display_name") or address)


def _route(a, b) -> dict:
    import requests

    url = (f"https://router.project-osrm.org/route/v1/driving/"
           f"{a[1]},{a[0]};{b[1]},{b[0]}?overview=false&steps=false")
    reply = requests.get(url, headers=_HEADERS, timeout=15)
    reply.raise_for_status()
    data = reply.json()
    routes = data.get("routes") if isinstance(data, dict) else None
    if not isinstance(routes, list) or not routes:
        return {}
    route = routes[0]
    return {"seconds": float(route.get("duration") or 0),
            "metres": float(route.get("distance") or 0)}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = dict(parameters or {})
        preset = str(p.get("preset") or "home_work").strip().lower()
        saved_from, saved_to = _addresses(preset)
        start = str(p.get("from_address") or "").strip() or saved_from
        end = str(p.get("to_address") or "").strip() or saved_to
        if not start or not end:
            return ("Sir, I need a start and destination. Set home/work addresses in Plugin "
                    "Settings or give both addresses in the request.")
        try:
            a, b = _geocode(start), _geocode(end)
        except Exception as exc:
            print(f"[commute_traffic] lookup failed: {type(exc).__name__}: {exc}")
            return "Sir, address lookup is unavailable; I will not guess a travel time."
        if not a or not b:
            return f"Sir, I could not locate '{start if not a else end}'; no route was invented."
        try:
            route = _route(a, b)
        except Exception as exc:
            print(f"[commute_traffic] routing failed: {type(exc).__name__}: {exc}")
            return "Sir, routing is unavailable right now; I will not guess a travel time."
        if not route.get("seconds"):
            return "Sir, the routing service returned no usable route."
        minutes = route["seconds"] / 60
        km = route["metres"] / 1000
        text = (f"Live driving route: {a[2]} → {b[2]}\n"
                f"{minutes:.0f} minutes, {km:.1f} km (OSRM estimate, no live traffic incidents).")
        _store.show_content(player, "COMMUTE — LIVE ROUTE", text)
        return f"Sir, {minutes:.0f} minutes and {km:.1f} km by the live route estimate."
    except Exception as exc:
        print(f"[commute_traffic] failed: {type(exc).__name__}: {exc}")
        return "Sir, the route briefing could not be produced."
