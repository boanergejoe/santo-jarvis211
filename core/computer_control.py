"""core/computer_control.py — one governed capability map for acting on the PC.

WHY THIS EXISTS
    Computer control is already real in this app: ``actions/computer_control``
    drives keyboard and mouse, ``actions/browser_control`` drives a browser,
    ``actions/computer_settings`` changes settings, and the camera gesture scene
    maps hand poses to a small set of those actions. The live tool path is
    governed (``main._execute_tool`` and ``main._run_tool_for_plugin`` both pass
    through the Guardian), but a plugin that calls an action handler *directly*
    — the gesture scene does — never sees that boundary.

    This module is that missing boundary. It is a small, testable registry of
    what acting on the computer means, with a risk level and a Guardian decision
    on every invocation. It owns no driver, thread, window or scheduler: the
    real action is always a callable supplied by the caller and run once.

RISK
    ``low`` media controls run when policy allows. ``medium`` input and
    screenshots need a fresh confirmation because they observe or move the
    user's environment. ``high`` capabilities are always confirmed, even when
    a stored policy says allow — a policy file cannot make a high-impact action
    silent.

PRIVACY
    A screenshot stays on this machine. Nothing here uploads, encodes or sends
    screen content anywhere. The audit records only tool, action, source and
    decision — never screen data or argument values.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from core import access_policy, confirm, guardian, outcome

_LOCK = threading.RLock()
_CAPABILITIES: dict[str, dict] = {}


def register(name: str, tool: str, action: str, risk: str = "medium",
             description: str = "") -> dict:
    """Register one act-on-PC capability. Code-level: not editable by a tool."""
    name = str(name or "").strip().lower()
    if not name:
        raise ValueError("a capability needs a name")
    if risk not in ("low", "medium", "high"):
        raise ValueError("risk must be low, medium or high")
    entry = {"name": name, "tool": str(tool or name).strip().lower(),
             "action": str(action or "*").strip().lower()[:64],
             "risk": risk, "description": str(description or "")[:240]}
    with _LOCK:
        _CAPABILITIES[name] = entry
    return dict(entry)


def get(name: str) -> dict | None:
    with _LOCK:
        entry = _CAPABILITIES.get(str(name or "").strip().lower())
    return dict(entry) if entry else None


def capabilities() -> list[dict]:
    with _LOCK:
        return [dict(entry) for _, entry in sorted(_CAPABILITIES.items())]


def authorize(capability: str, source: str | None = None,
              parameters: dict | None = None) -> guardian.Verdict:
    """Combine Guardian/policy with the capability's own risk floor.

    The risk floor can only make a decision MORE restrictive. It never turns
    a policy deny into a confirmation and never overrides the emergency stop.
    """
    cap = get(capability)
    if cap is None:
        src = access_policy.normalise_source(source or access_policy.current_source())
        return guardian.Verdict("deny", "unknown computer-control capability",
                                src, str(capability or "")[:64], "*", "registry")
    src = access_policy.normalise_source(source or access_policy.current_source())
    verdict = guardian.decide(src, cap["tool"], parameters or {"action": cap["action"]})
    if verdict.decision == "deny":
        return verdict
    if cap["risk"] == "high" or (cap["risk"] == "medium" and verdict.decision == "allow"):
        if verdict.decision != "confirm":
            return guardian.Verdict(
                "confirm",
                f"{cap['risk']}-risk capability {cap['name']} needs a fresh yes/no",
                src, cap["tool"], cap["action"], "capability_risk")
    return verdict


def invoke(capability: str, runner, parameters: dict | None = None,
           source: str | None = None):
    """Authorize and run one action. Returns an ``access_policy.GuardResult``.

    ``runner`` is called at most once, and only after authorization. On a
    confirmation the callable is parked behind ``core.confirm`` with a fresh
    key; a model-written ``confirmed=yes`` in ``parameters`` is ignored.
    """
    cap = get(capability)
    params = dict(parameters or {})
    src = access_policy.normalise_source(source or access_policy.current_source())
    if cap is None or not callable(runner):
        return access_policy.GuardResult(False, outcome.failed(
            "computer_control", "unknown capability or no action supplied"))
    verdict = authorize(capability, src, params)
    if verdict.decision == "deny":
        return access_policy.GuardResult(False, outcome.failed(
            cap["tool"], "not allowed: " + verdict.reason,
            source=src, authority=verdict.authority), verdict)
    if verdict.decision == "confirm":
        response = confirm.request(
            key=f"pc:{capability}:{time.monotonic_ns()}",
            title=f"Allow {cap['name']}?",
            detail=(f"{cap['description'] or cap['tool']} — {verdict.reason}. "
                    f"Source: {src}. Nothing has been done yet.")[:400],
            run=runner)
        return access_policy.GuardResult(False, response, verdict)
    # guardian.guard re-checks the editable policy and runs the callable once.
    return guardian.guard(src, cap["tool"], params, run=runner, audit=True)


def status() -> dict:
    with _LOCK:
        by_risk: dict[str, int] = {}
        for entry in _CAPABILITIES.values():
            by_risk[entry["risk"]] = by_risk.get(entry["risk"], 0) + 1
    return {
        "capabilities": len(_CAPABILITIES),
        "by_risk": by_risk,
        "emergency_stop": guardian.engaged(),
        "note": "A screenshot stays local; high-risk actions always need a human yes/no.",
    }


# Shipped capability map. These describe actions that already exist in the app;
# they do not add a new driver. The gesture scene uses this map directly, and
# the live tool path is governed by the same Guardian authority.
register("media_next", "computer_settings", "media_next", "low", "Next media track")
register("media_previous", "computer_settings", "media_previous", "low", "Previous media track")
register("play_pause", "computer_settings", "media_play_pause", "low", "Play or pause media")
register("wake_media", "computer_settings", "media_play_pause", "low", "Media cue from the gesture scene")
register("screenshot", "computer_control", "screenshot", "medium",
         "Capture this screen to a local file")
register("click", "computer_control", "click", "medium", "Click at a screen position")
register("type_text", "computer_control", "smart_type", "medium", "Type into the focused window")
register("hotkey", "computer_control", "hotkey", "medium", "Send a key combination")
register("browser_go", "browser_control", "go_to", "medium", "Open an address in the browser")
register("browser_click", "browser_control", "click", "medium", "Click in the browser")
register("close_app", "computer_control", "close_app", "high", "Ask an application to close")


__all__ = ["register", "get", "capabilities", "authorize", "invoke", "status"]
