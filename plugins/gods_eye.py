"""Voice bridge for the bounded God's Eye View public-signal scan.

This is a tool for the existing assistant, not a second app. It asks
``core.gods_eye`` for real keyless feeds at coordinates the caller supplies and
shows the result as a structured review. It never guesses the user's position,
never invents contacts and never claims a camera, cockpit, FLIR, vessel feed or
person-tracking capability that this app does not have.
"""
from __future__ import annotations

from core import gods_eye

PLUGIN = {
    "name": "gods_eye",
    "description": (
        "Scan real public signals at explicit coordinates: live flights (OpenSky), "
        "reported earthquakes (USGS), active satellite records (CelesTrak) and current "
        "weather (Open-Meteo). Use for 'god's eye view over 28.6,77.2' or 'what signals "
        "are near these coordinates'. Coordinates are required. No camera, video, "
        "person tracking or invented contacts."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "latitude": {"type": "NUMBER", "description": "Observer latitude in degrees."},
            "longitude": {"type": "NUMBER", "description": "Observer longitude in degrees."},
            "radius_km": {"type": "NUMBER", "description": "Search radius, default 100 km."},
            "max_contacts": {"type": "INTEGER", "description": "Contacts per feed, default 6."},
            "feeds": {"type": "STRING",
                      "description": "Optional comma list: flights,earthquakes,satellites,weather."},
        },
        "required": ["latitude", "longitude"],
    },
}


def _show(player, title: str, summary: str, findings) -> None:
    """Use the Qt thread-safe panel method; a missing panel is not an error."""
    if player is None:
        return
    show = getattr(player, "show_review", None)
    if callable(show):
        try:
            show(title, summary, findings)
            return
        except Exception as exc:
            print(f"[gods_eye] review panel failed: {exc}")
    fallback = getattr(player, "show_content", None)
    if callable(fallback):
        try:
            fallback(title, summary)
        except Exception as exc:
            print(f"[gods_eye] content panel failed: {exc}")


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    try:
        data = gods_eye.scan(
            params.get("latitude"), params.get("longitude"),
            radius_km=params.get("radius_km", 100.0),
            max_contacts=params.get("max_contacts", 6),
            feeds=params.get("feeds"),
        )
    except Exception as exc:
        print(f"[gods_eye] scan failed: {type(exc).__name__}: {exc}")
        return "Sir, the God's Eye scan failed; I will not guess at public signals."

    if data.get("status") != "ok":
        return ("Sir, give me explicit latitude and longitude for a God's Eye scan; "
                "I do not guess a location.")[:220]

    layers = data.get("layers") or []
    findings = []
    for layer in layers:
        severity = "note" if layer["status"] == "ok" else "caution"
        findings.append({
            "heading": f"{layer['name']} — {layer['status']}",
            "detail": layer["summary"], "severity": severity,
        })
        findings.extend(layer.get("findings") or [])
    for declared in data.get("declared") or []:
        findings.append({
            "heading": f"{declared['name']} — not implemented",
            "detail": declared["reason"], "severity": "note",
        })

    counts = data.get("counts") or {}
    summary = (f"{counts.get('available', 0)}/{len(layers)} public feeds available; "
               f"{counts.get('contacts', 0)} contact record(s) near "
               f"{data['query']['latitude']:.3f},{data['query']['longitude']:.3f}. "
               "Coordinates were supplied by the caller; no camera or location access.")
    _show(player, "God's Eye View", summary, findings)

    ok = [row for row in layers if row["status"] == "ok"]
    if not ok:
        return ("Sir, every public feed was unavailable; no contacts were invented. "
                "Details are on the card.")[:220]
    flights = next((row for row in ok if row["feed"] == "flights"), None)
    if flights and flights.get("count"):
        return (f"Sir, {flights['count']} live aircraft near the supplied coordinates. "
                f"Full signal board on the card.")[:220]
    return (f"Sir, {counts.get('available', 0)} public feed(s) answered; "
            f"{counts.get('contacts', 0)} contact record(s). Details on the card.")[:220]
