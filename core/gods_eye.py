"""core/gods_eye.py — bounded God's Eye View bridge, not a second globe app.

WHY THIS SHAPE
    The external project ``bilawalsidhu/gods-eye-view`` (MIT) is a large Vue +
    Cesium browser application: a 3-D globe with flights, vessels, satellites,
    weather, public cameras, cockpit views and scene direction. Copying it into
    S.A.N.T.O would add npm dependencies, a second GUI process and a camera/video
    surface — all of which this project deliberately does not have.

    This module implements the part that fits the existing contract: a small,
    local-first scan of **real, keyless public signals**, with explicit
    coordinates, source attribution and no fallback data. It reuses the same
    pattern as ``plugins/airspace_radar.py`` and runs inside the existing
    assistant. It is inspired by God's Eye View; no source code was copied.

HONEST BOUNDARY
    * Flights use the public OpenSky states feed. Earthquakes use USGS. Satellite
      records use CelesTrak TLEs; no SGP4 pass times are computed, so the module
      reports record counts only. Weather uses Open-Meteo's keyless current
      values.
    * Vessels, public cameras, cockpit, FLIR and person tracking are declared,
      never implemented and never reported as available. Public camera/video
      feeds are excluded on purpose: no camera surface is added to S.A.N.T.O.
    * Every feed can fail. A failure is shown as unavailable; no contact is ever
      invented to make a scan look useful.
    * Latitude and longitude are arguments, never guessed from the machine or a
      paired phone. Nothing here reads a camera, a screen, a person's location or
      a private document, and nothing is written back to a provider.

No Qt, no new dependency, no global state beyond the read-only feed catalogue.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from core import outcome

_TIMEOUT = 3.5
_TOTAL_TIMEOUT = _TIMEOUT + 1.0
_EARTH_KM = 6371.0

# Read-only catalogue. `format` is how `_fetch` decodes the answer; it is not a
# promise that a provider is reachable from this machine.
FEEDS: dict[str, dict] = {
    "flights": {
        "name": "Live flights",
        "url": "https://opensky-network.org/api/states/all",
        "format": "json",
        "implemented": True,
        "note": "OpenSky Network keyless ADS-B states. Anonymous access is rate-limited.",
    },
    "earthquakes": {
        "name": "Earthquakes",
        "url": "https://earthquake.usgs.gov/fdsnws/event/1/query",
        "format": "json",
        "implemented": True,
        "note": "USGS significant-event feed. Magnitudes are reporter values, not estimates.",
    },
    "satellites": {
        "name": "Satellite records",
        "url": "https://celestrak.org/NORAD/elements/gp.php",
        "format": "text",
        "implemented": True,
        "note": "CelesTrak active TLE records. Rise/set passes are NOT computed here.",
    },
    "weather": {
        "name": "Current weather",
        "url": "https://api.open-meteo.com/v1/forecast",
        "format": "json",
        "implemented": True,
        "note": "Open-Meteo current values at the supplied coordinates. No key.",
    },
}

# These are the God's Eye View surfaces that do not fit S.A.N.T.O's contract.
# They stay visible as declared-only so nobody mistakes a missing feature for a
# working one.
DECLARED: dict[str, dict] = {
    "vessels": {
        "name": "Live vessels",
        "implemented": False,
        "status": "declared",
        "reason": "Global AIS needs a user-owned AISStream key; no transport is configured.",
    },
    "public_cameras": {
        "name": "Public cameras",
        "implemented": False,
        "status": "declared",
        "reason": "Deliberately excluded. S.A.N.T.O adds no camera or video surface here.",
    },
    "cockpit": {
        "name": "Cockpit view",
        "implemented": False,
        "status": "declared",
        "reason": "No 3-D terrain renderer or telemetry replay exists in this app.",
    },
    "flir": {
        "name": "FLIR / night vision",
        "implemented": False,
        "status": "declared",
        "reason": "No sensor feed is available; this bridge does not synthesize imagery.",
    },
    "person_tracking": {
        "name": "Named-person tracking",
        "implemented": False,
        "status": "declared",
        "reason": "People are not a query type. This bridge tracks public signals only.",
    },
}


def _number(value, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(value)))
    except (TypeError, ValueError):
        return default


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return _EARTH_KM * 2 * math.asin(min(1.0, math.sqrt(a)))


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(math.radians(lat2))
    x = (math.cos(math.radians(lat1)) * math.sin(math.radians(lat2))
         - math.sin(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.cos(dl))
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _bbox(lat: float, lon: float, radius: float) -> dict[str, float]:
    dlat = radius / 111.0
    dlon = radius / max(1.0, 111.0 * math.cos(math.radians(lat)))
    return {"lamin": max(-90.0, lat - dlat), "lamax": min(90.0, lat + dlat),
            "lomin": max(-180.0, lon - dlon), "lomax": min(180.0, lon + dlon)}


def _params(name: str, lat: float, lon: float, radius: float,
            since_days: int, stamp: datetime) -> dict:
    if name == "flights":
        return _bbox(lat, lon, radius)
    if name == "earthquakes":
        box = _bbox(lat, lon, radius)
        return {
            "format": "geojson", "orderby": "time", "limit": "200",
            "starttime": (stamp - timedelta(days=since_days)).isoformat(),
            "minlatitude": box["lamin"], "maxlatitude": box["lamax"],
            "minlongitude": box["lomin"], "maxlongitude": box["lomax"],
        }
    if name == "satellites":
        return {"GROUP": "active", "FORMAT": "tle"}
    if name == "weather":
        return {"latitude": lat, "longitude": lon, "timezone": "auto",
                "current": "temperature_2m,wind_speed_10m,weather_code"}
    return {}


def _fetch(url: str, params: dict, timeout: float, fmt: str):
    """Default transport. Injected as ``fetch`` in offline tests."""
    import requests

    response = requests.get(url, params=params, timeout=timeout)
    response.raise_for_status()
    return response.text if fmt == "text" else response.json()


def _finding(heading: str, detail: str, severity: str = "note") -> dict:
    return {"heading": heading, "detail": detail, "severity": severity}


def _parse_flights(payload, lat: float, lon: float, radius: float, limit: int) -> dict:
    if not isinstance(payload, dict) or not isinstance(payload.get("states"), list):
        return {"status": "invalid", "summary": "OpenSky returned an unexpected response.",
                "findings": [], "count": 0}
    contacts = []
    for row in payload["states"]:
        try:
            if not isinstance(row, list) or len(row) < 12 or row[8] is True:
                continue
            flat, flon = float(row[6]), float(row[5])
            dist = _haversine_km(lat, lon, flat, flon)
            if dist > radius:
                continue
            alt = float(row[7]) if row[7] is not None else None
            speed = float(row[9]) if row[9] is not None else None
            contacts.append({
                "callsign": str(row[1] or "unknown").strip() or "unknown",
                "km": dist,
                "bearing": _bearing(lat, lon, flat, flon),
                "altitude_ft": None if alt is None else int(round(alt * 3.28084)),
                "knots": None if speed is None else int(round(speed * 1.94384)),
            })
        except (TypeError, ValueError, IndexError):
            continue
    contacts.sort(key=lambda c: c["km"])
    contacts = contacts[:limit]
    findings = []
    for c in contacts:
        alt = f"{c['altitude_ft']} ft" if c["altitude_ft"] is not None else "altitude not reported"
        spd = f"{c['knots']} kt" if c["knots"] is not None else "speed not reported"
        findings.append(_finding(
            f"{c['callsign']} — {c['km']:.0f} km",
            f"Bearing {c['bearing']:.0f}°, {alt}, {spd}. OpenSky Network."))
    return {
        "status": "ok", "count": len(contacts), "contacts": contacts, "findings": findings,
        "summary": (f"{len(contacts)} live ADS-B contact(s) inside {radius:.0f} km. "
                    "Source: OpenSky Network."),
    }


def _parse_quakes(payload, lat: float, lon: float, radius: float, limit: int) -> dict:
    if not isinstance(payload, dict) or not isinstance(payload.get("features"), list):
        return {"status": "invalid", "summary": "USGS returned an unexpected response.",
                "findings": [], "count": 0}
    contacts = []
    for feature in payload["features"]:
        try:
            coords = (feature.get("geometry") or {}).get("coordinates") or []
            if len(coords) < 2:
                continue
            qlon, qlat = float(coords[0]), float(coords[1])
            dist = _haversine_km(lat, lon, qlat, qlon)
            if dist > radius:
                continue
            props = feature.get("properties") or {}
            contacts.append({
                "place": str(props.get("place") or "location not reported"),
                "mag": props.get("mag"),
                "km": dist,
            })
        except (TypeError, ValueError, AttributeError, IndexError):
            continue
    contacts.sort(key=lambda c: c["km"])
    contacts = contacts[:limit]
    findings = []
    for q in contacts:
        mag = "magnitude not reported" if q["mag"] is None else f"magnitude {q['mag']}"
        findings.append(_finding(
            f"{q['place']} — {q['km']:.0f} km",
            f"{mag}. Source: USGS. Reported value, not a local estimate."))
    return {
        "status": "ok", "count": len(contacts), "contacts": contacts, "findings": findings,
        "summary": (f"{len(contacts)} reported earthquake(s) inside {radius:.0f} km. "
                    "Source: USGS."),
    }


def _parse_satellites(payload) -> dict:
    if not isinstance(payload, str) or "1 " not in payload:
        return {"status": "invalid", "summary": "CelesTrak returned an unexpected response.",
                "findings": [], "count": 0}
    count = sum(1 for line in payload.splitlines() if line.startswith("1 "))
    return {
        "status": "ok", "count": count, "contacts": [], "findings": [],
        "summary": (f"{count} active TLE record(s) received from CelesTrak. "
                    "Pass times are not computed; no satellite is reported as overhead."),
    }


def _parse_weather(payload) -> dict:
    current = payload.get("current") if isinstance(payload, dict) else None
    if not isinstance(current, dict):
        return {"status": "invalid", "summary": "Open-Meteo returned an unexpected response.",
                "findings": [], "count": 0}
    temp, wind = current.get("temperature_2m"), current.get("wind_speed_10m")
    code = current.get("weather_code")
    bits = []
    if temp is not None:
        bits.append(f"{temp}°C")
    if wind is not None:
        bits.append(f"{wind} km/h wind")
    if code is not None:
        bits.append(f"WMO code {code}")
    reading = ", ".join(bits) if bits else "no current values reported"
    return {
        "status": "ok", "count": 0, "contacts": [],
        "findings": [_finding("Current conditions", f"{reading}. Source: Open-Meteo.")],
        "summary": f"Current weather at the given coordinates: {reading}. Source: Open-Meteo.",
    }


_PARSERS = {
    "flights": _parse_flights,
    "earthquakes": _parse_quakes,
    "satellites": lambda payload, *_: _parse_satellites(payload),
    "weather": lambda payload, *_: _parse_weather(payload),
}


def scan(latitude, longitude, radius_km=100.0, max_contacts=6, feeds=None,
         since_days=7, fetch=None, now=None) -> dict:
    """Scan explicit public signals. Never guesses a location or invents data.

    ``fetch`` is injectable for offline tests and has the signature
    ``fetch(url, params, timeout, fmt)``. Real calls use ``requests`` with a
    short timeout, in parallel, and are cut off at ``_TOTAL_TIMEOUT``.
    """
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return outcome.failed("gods_eye", "explicit latitude and longitude are required")
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return outcome.failed("gods_eye", "coordinates out of range",
                              latitude=lat, longitude=lon)

    radius = _number(radius_km, 100.0, 1.0, 500.0)
    limit = int(_number(max_contacts, 6, 1, 20))
    since = int(_number(since_days, 7, 1, 30))
    if feeds is None:
        requested = list(FEEDS)
    elif isinstance(feeds, str):
        requested = [x.strip().lower() for x in feeds.split(",") if x.strip()]
    else:
        requested = [str(x).strip().lower() for x in feeds if str(x).strip()]
    if not requested or any(name not in FEEDS for name in requested):
        return outcome.failed("gods_eye", "unknown or empty feed list", feeds=requested)

    stamp = now or datetime.now(timezone.utc)
    if not isinstance(stamp, datetime):
        stamp = datetime.now(timezone.utc)
    transport = fetch or _fetch
    raw: dict[str, dict] = {}

    with ThreadPoolExecutor(max_workers=len(requested)) as pool:
        futures = {
            name: pool.submit(transport, FEEDS[name]["url"],
                              _params(name, lat, lon, radius, since, stamp),
                              _TIMEOUT, FEEDS[name]["format"])
            for name in requested
        }
        try:
            for future in as_completed(futures.values(), timeout=_TOTAL_TIMEOUT):
                name = next(n for n, f in futures.items() if f is future)
                try:
                    raw[name] = {"status": "ok", "payload": future.result()}
                except Exception as exc:
                    raw[name] = {"status": "unavailable",
                                 "detail": f"{type(exc).__name__}: feed did not answer"}
        except TimeoutError:
            pass
        for name, future in futures.items():
            if name not in raw:
                future.cancel()
                raw[name] = {"status": "unavailable", "detail": "feed timed out"}

    layers = []
    for name in requested:
        spec = FEEDS[name]
        if raw[name]["status"] != "ok":
            layers.append({
                "name": spec["name"], "feed": name, "status": raw[name]["status"],
                "summary": f"{spec['name']} unavailable: {raw[name]['detail']}. Nothing was invented.",
                "findings": [], "count": 0, "source": spec["url"], "note": spec["note"],
            })
            continue
        parsed = _PARSERS[name](raw[name]["payload"], lat, lon, radius, limit)
        layers.append({
            "name": spec["name"], "feed": name, "status": parsed["status"],
            "summary": parsed["summary"], "findings": parsed["findings"],
            "count": parsed.get("count", 0), "source": spec["url"], "note": spec["note"],
        })

    available = sum(1 for row in layers if row["status"] == "ok")
    return {
        "status": "ok", "action": "gods_eye",
        "query": {"latitude": lat, "longitude": lon, "radius_km": radius,
                  "feeds": requested, "time_utc": stamp.isoformat()},
        "layers": layers,
        "declared": [dict(v) for v in DECLARED.values()],
        "counts": {"available": available, "unavailable": len(layers) - available,
                   "contacts": sum(row.get("count", 0) for row in layers)},
        "privacy": {
            "geolocation": "none", "camera": "none", "screen": "none",
            "writes_to_providers": False, "person_tracking": False,
        },
    }


def status() -> dict:
    return {
        "implemented": [{"feed": name, "name": spec["name"], "url": spec["url"],
                         "implemented": True, "note": spec["note"]}
                        for name, spec in sorted(FEEDS.items())],
        "declared": [dict(v) for v in DECLARED.values()],
        "note": ("Bounded public-signal bridge inspired by God's Eye View (MIT). "
                 "No camera, globe renderer, vessel feed or person tracking."),
    }


def describe(name: str) -> dict:
    key = str(name or "").strip().lower()
    if key in FEEDS:
        return dict(FEEDS[key], feed=key)
    if key in DECLARED:
        return dict(DECLARED[key], name=key)
    return outcome.failed("gods_eye", "unknown feed", feed=key)


def status_line() -> str:
    data = status()
    return (f"action=gods_eye implemented={len(data['implemented'])} "
            f"declared={len(data['declared'])} camera=none person_tracking=false")
