"""Live airspace radar near coordinates the caller supplies.

Reference: lib/services/airspace_radar_service.dart.  That service replaces a
failed OpenSky request with invented "realistic" aircraft, so a radar could
report traffic that was never there.  This plugin has no fallback of that kind:
it queries the public OpenSky Network states endpoint, reports only aircraft
present in that response, and says plainly when the feed is unavailable.  It
also does not guess the user's location — latitude and longitude are explicit
arguments, so nobody mistakes a default city for a fix on their position.
"""
import math
from datetime import datetime, timezone

from plugins._presentation import show_triage

_URL = "https://opensky-network.org/api/states/all"
_TIMEOUT = 4.0

PLUGIN = {
    "name": "airspace_radar",
    "description": (
        "Scan live ADS-B aircraft near explicit latitude and longitude using the "
        "public OpenSky Network feed. Use for 'what is flying above 28.6,77.2' or "
        "'scan airspace near these coordinates'. No coordinates means it asks for "
        "them; it never invents aircraft when the feed is unavailable."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "latitude": {"type": "NUMBER", "description": "Observer latitude in degrees."},
            "longitude": {"type": "NUMBER", "description": "Observer longitude in degrees."},
            "radius_km": {"type": "NUMBER", "description": "Search radius, default 60 km."},
            "max_contacts": {"type": "INTEGER", "description": "Most contacts to show, default 8."},
        },
        "required": ["latitude", "longitude"],
    },
}


def _number(value, default, lo, hi):
    try:
        return max(lo, min(hi, float(value)))
    except (TypeError, ValueError):
        return default


def _haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(a)))


def _bearing(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _time_text(epoch):
    try:
        return datetime.fromtimestamp(float(epoch), timezone.utc).strftime("%H:%M:%S UTC")
    except (TypeError, ValueError, OSError):
        return "time not reported"


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    try:
        lat, lon = float(params.get("latitude")), float(params.get("longitude"))
    except (TypeError, ValueError):
        return "Sir, give me the latitude and longitude to scan around."
    radius = _number(params.get("radius_km"), 60.0, 1.0, 400.0)
    limit = int(_number(params.get("max_contacts"), 8, 1, 30))

    # OpenSky's bounding box is in degrees; latitude is about 111 km per degree,
    # longitude is shorter away from the equator. cos() keeps the box from being
    # needlessly huge at high latitudes, and the haversine check below is the one
    # that decides whether a contact is actually inside the requested radius.
    dlat = radius / 111.0
    dlon = radius / max(1.0, 111.0 * math.cos(math.radians(lat)))
    box = {"lamin": lat - dlat, "lamax": lat + dlat,
           "lomin": lon - dlon, "lomax": lon + dlon}

    try:
        import requests
        response = requests.get(_URL, params=box, timeout=_TIMEOUT)
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        print(f"[airspace_radar] feed unavailable: {type(exc).__name__}: {exc}")
        show_triage(player, "Airspace radar",
                    "OpenSky Network did not answer; no aircraft are reported.",
                    [{"heading": "Feed unavailable",
                      "detail": "No live ADS-B data was received. No fallback contacts were invented.",
                      "severity": "caution"}])
        return "Sir, the live airspace feed is unavailable. I will not guess at traffic."

    states = payload.get("states") if isinstance(payload, dict) else None
    if not isinstance(states, list):
        states = []

    contacts = []
    for row in states:
        try:
            if not isinstance(row, list) or len(row) < 12 or row[8] is True:
                continue
            flat, flon = float(row[6]), float(row[5])
            dist = _haversine_km(lat, lon, flat, flon)
            if dist > radius:
                continue
            alt_m = float(row[7]) if row[7] is not None else None
            speed = float(row[9]) if row[9] is not None else None
            vert = float(row[11]) if row[11] is not None else 0.0
            climber = "climbing" if vert > 1 else ("descending" if vert < -1 else "level")
            contacts.append({
                "callsign": str(row[1] or "unknown").strip() or "unknown",
                "country": str(row[2] or "country not reported"),
                "altitude": None if alt_m is None else int(round(alt_m * 3.28084)),
                "kts": None if speed is None else int(round(speed * 1.94384)),
                "km": dist,
                "bearing": _bearing(lat, lon, flat, flon),
                "trend": climber,
            })
        except (TypeError, ValueError, IndexError):
            continue

    contacts.sort(key=lambda c: c["km"])
    contacts = contacts[:limit]
    stamp = _time_text(payload.get("time")) if isinstance(payload, dict) else "time not reported"
    summary = (f"{len(contacts)} live ADS-B contact(s) within {radius:.0f} km of "
               f"{lat:.3f},{lon:.3f}. OpenSky Network, {stamp}.")

    findings = [{
        "heading": "Data source",
        "detail": f"OpenSky Network states feed, received {stamp}. Only returned contacts are shown.",
        "severity": "note",
    }]
    for c in contacts:
        alt = f"{c['altitude']} ft" if c["altitude"] is not None else "altitude not reported"
        spd = f"{c['kts']} kt" if c["kts"] is not None else "speed not reported"
        findings.append({
            "heading": f"{c['callsign']} — {c['km']:.0f} km",
            "detail": (f"{c['country']}; {alt}; {spd}; {c['trend']}; "
                       f"bearing {c['bearing']:.0f}° from the observer."),
            "severity": "note",
        })
    if not contacts:
        findings.append({
            "heading": "No contacts",
            "detail": "The live feed answered, but no airborne contact was inside the radius.",
            "severity": "note",
        })

    show_triage(player, "Airspace radar", summary, findings)
    if not contacts:
        return f"Sir, no aircraft were reported within {radius:.0f} km. No contacts were invented."
    first = contacts[0]
    return (f"Sir, {len(contacts)} live contact(s) within {radius:.0f} km; "
            f"nearest {first['callsign']} at {first['km']:.0f} km. Details on the card.")[:220]
