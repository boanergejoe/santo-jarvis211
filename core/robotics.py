"""core/robotics.py — declared adapters only, no invented hardware or state.

WHY THIS IS DECLARED-ONLY
    The app really can talk to Home Assistant through ``plugins/smart_home`` when
    the user supplies a URL and token. There is NO ROS 2, MQTT, serial, GPIO or
    actuator driver here, and no robot has ever been verified. This module is an
    honest adapter boundary: it lists what a robot integration WOULD require,
    reports every adapter unavailable until a user-owned transport is injected,
    and refuses to act without one. It never fabricates an entity or a state.

REUSE
    ``core.guardian`` / ``core.confirm`` for actuation, ``core.outcome`` for
    speech, ``core.health``'s "unknown means unknown" vocabulary. No Qt, no
    model call, no new dependency.
"""
from __future__ import annotations

import threading
import time

from core import guardian, outcome

_LOCK = threading.RLock()
_TRANSPORTS: dict[str, object] = {}

ADAPTERS: dict[str, dict] = {
    "home_assistant": {"description": "Home Assistant REST (user URL and token)",
                       "transport": "user_configured", "risk": "medium"},
    "ros2": {"description": "ROS 2 node / topic bridge (user-owned)",
             "transport": "not_implemented", "risk": "high"},
    "mqtt": {"description": "MQTT broker for sensors and actuators (user-owned)",
             "transport": "not_implemented", "risk": "medium"},
    "serial_gpio": {"description": "Serial / GPIO board (user-owned hardware)",
                    "transport": "not_implemented", "risk": "high"},
}


def register_transport(name: str, transport) -> None:
    """Inject a user-owned transport callable. Code-level, never from a tool."""
    key = str(name or "").strip().lower()
    if key not in ADAPTERS or not callable(transport):
        raise ValueError("unknown adapter or no transport callable")
    with _LOCK:
        _TRANSPORTS[key] = transport


def adapters() -> list[dict]:
    with _LOCK:
        registered = dict(_TRANSPORTS)
    return [{"name": name, **{k: v for k, v in spec.items()},
             "available": callable(registered.get(name)),
             "verified": bool(callable(registered.get(name))),
             "observed": False,
             "reason": ("a user-owned transport is registered; not exercised yet"
                        if callable(registered.get(name)) else
                        "no user-owned transport is registered")}
            for name, spec in sorted(ADAPTERS.items())]


def status(name: str = "") -> dict:
    rows = adapters()
    if str(name or "").strip():
        match = next((row for row in rows if row["name"] == str(name).strip().lower()), None)
        if match is None:
            return {"name": str(name), "available": False, "verified": False,
                    "reason": "unknown adapter"}
        return dict(match)
    return {"adapters": rows, "registered": sum(1 for r in rows if r["available"]),
            "transport": "declared_only",
            "note": ("No robot hardware is assumed. Adapters stay unavailable until a "
                     "user-owned transport is supplied; none has been verified.")}


def invoke(adapter: str, action: str, parameters: dict | None = None,
           source: str | None = None) -> str:
    """Authorize and run one adapter action. Never fabricates a result."""
    name = str(adapter or "").strip().lower()
    spec = ADAPTERS.get(name)
    with _LOCK:
        transport = _TRANSPORTS.get(name)
    if spec is None:
        return outcome.failed("robotics", "unknown adapter", adapter=name)
    if not callable(transport):
        return outcome.unverified("robotics", "no user-owned transport is registered",
                                  adapter=name, transport="not_implemented")

    from core import access_policy
    src = access_policy.normalise_source(source or access_policy.current_source())
    params = {"action": str(action or "read"), **(parameters or {})}
    verdict = guardian.decide(src, "robotics", params)
    if verdict.decision == "deny":
        return outcome.failed("robotics", "not allowed: " + verdict.reason,
                              source=src, authority=verdict.authority)
    if spec["risk"] == "high" or verdict.decision == "confirm" or params["action"] != "read":
        # An actuation is never silent: the risk floor and the non-read action
        # both force a fresh on-screen yes/no, exactly like a spoken tool call.
        from core import confirm
        return confirm.request(
            key=f"robotics:{name}:{params['action']}:{time.monotonic_ns()}",
            title=f"Allow {name} {params['action']}?",
            detail=(f"{spec['description']}. Source: {src}. "
                    "Nothing has been sent to the device yet.")[:400],
            run=lambda: _call(transport, name, params))
    response = guardian.guard(src, "robotics", params,
                              run=lambda: _call(transport, name, params), audit=True)
    return response.response if hasattr(response, "response") else str(response)


def _call(transport, name: str, params: dict) -> str:
    try:
        result = transport(name, params.get("action", "read"), params)
    except Exception as e:
        return outcome.failed("robotics", f"{type(e).__name__}: {e}"[:200], adapter=name)
    return str(result or outcome.done("robotics", adapter=name, action=params.get("action")))


def status_line() -> str:
    data = status()
    return (f"action=robotics adapters={len(data['adapters'])} "
            f"registered={data['registered']} transport=declared_only verified=false")
