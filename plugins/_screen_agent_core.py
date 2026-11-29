"""Worker-side brain for the screen_agent plugin.

Every click here lands on an ELEMENT from the accessibility tree, never on a
coordinate a model invented. ``core.screenview`` reads the tree,
``core.screenact`` refuses protected controls and checks what process is under
the pointer, and this module is the thin planner in between. It is deliberately
Qt-free: it runs on a worker thread and reaches the screen only through the
thread-safe methods on ``player``.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any

from core import access_policy, confirm, gemini, outcome, screenact, screenview, worklog
from memory import config_manager

NAMESPACE = "screen_agent"

DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "max_steps": 6,
    "tier": "SMART",
    "allow_apps": [],          # empty = every app except the deny list
    "deny_apps": ["whatsapp", "telegram", "messenger"],
    "require_confirm_for_clicks": False,
    "require_confirm_for_destructive": True,
    "allow_ocr_fallback": True,
    "view_budget_s": 2.0,
    "max_elements": 80,
    "dry_run": False,
}

# Names a human would want to be asked about before they happen. A model cannot
# quietly slip one of these through by calling it something else: the check is
# against the element's own label as read from the tree.
DESTRUCTIVE = re.compile(
    r"\b(delete|remove|erase|format|send|submit|place order|pay|purchase|buy|"
    r"close|quit|exit|shutdown|restart|log ?out|sign ?out|reset|wipe|uninstall)\b",
    re.I,
)
DESTRUCTIVE_KEYS = re.compile(r"\b(delete|del|esc|alt\+f4|ctrl\+w|ctrl\+q|shutdown|power)\b", re.I)
ACTS = ("click", "type", "press", "scroll")

# Multi-step goals run on worker threads, so the user needs a way to stop one
# without closing the app. A goal is never a widget: this is plain thread-safe
# state that `plugins/screen_agent.py` reports through the voice/panel surface.
MAX_GOALS = 20
_goals_lock = threading.RLock()
_goals: dict[str, dict] = {}
_goal_seq = 0


def new_goal(text: str) -> tuple[str, threading.Event]:
    """Register a running goal and return its id plus a stop Event."""
    global _goal_seq
    with _goals_lock:
        _goal_seq += 1
        gid = f"g{_goal_seq}"
        stop = threading.Event()
        _goals[gid] = {"id": gid, "goal": " ".join(str(text or "").split())[:200],
                       "state": "running", "steps": 0, "started": time.time(),
                       "stopped": False, "result": "", "stop": stop}
        if len(_goals) > MAX_GOALS:
            old = next((key for key, rec in _goals.items()
                        if rec["state"] != "running"), None)
            if old is None:
                old = next(iter(_goals))
                _goals[old]["stop"].set()
            _goals.pop(old, None)
        return gid, stop


def _goal_view(rec: dict) -> dict:
    return {key: value for key, value in rec.items() if key != "stop"}


def finish_goal(gid: str, result: str, stopped: bool = False) -> None:
    with _goals_lock:
        rec = _goals.get(str(gid or ""))
        if rec is None:
            return
        rec["state"] = "stopped" if stopped else "finished"
        rec["stopped"] = bool(stopped)
        rec["result"] = str(result or "").split(" -- ")[0].strip()[:240]


def goal_status(gid: str = "") -> list[dict]:
    """Read-only snapshot of current and recent goals, newest last."""
    with _goals_lock:
        if gid:
            rec = _goals.get(str(gid or ""))
            return [_goal_view(rec)] if rec is not None else []
        return [_goal_view(rec) for rec in _goals.values()]


def stop_goal(gid: str = "") -> str:
    """Signal a goal to stop before its next screen read or action.

    With no id, the most recently started running goal is stopped. Stopping is
    cooperative: a click already in flight cannot be un-clicked, and this never
    claims that it can cancel a confirmation the user has already been shown.
    """
    with _goals_lock:
        if gid:
            rec = _goals.get(str(gid or ""))
            if rec is None:
                return outcome.failed("screen_agent_stop",
                                      f"unknown goal id '{str(gid)[:20]}'")
        else:
            rec = next((r for r in reversed(list(_goals.values()))
                        if r["state"] in ("running", "stopping")), None)
            if rec is None:
                return outcome.failed("screen_agent_stop", "no goal is running")
        rec["stop"].set()
        if rec["state"] == "running":
            rec["state"] = "stopping"
        rec["stopped"] = True
        return outcome.done("screen_agent_stop", id=rec["id"],
                            goal=worklog.excerpt(rec["goal"], 80),
                            timing="before the next action")


def load_config() -> dict:
    try:
        stored = config_manager.get_plugin_config(NAMESPACE)
    except Exception:
        stored = {}
    cfg = dict(DEFAULTS)
    cfg["deny_apps"] = list(DEFAULTS["deny_apps"])
    cfg["allow_apps"] = []
    if isinstance(stored, dict):
        for key, value in stored.items():
            if key in ("allow_apps", "deny_apps") and isinstance(value, list):
                cfg[key] = [str(v) for v in value]
            elif key in cfg:
                cfg[key] = value
    cfg["max_steps"] = max(1, min(12, int(cfg.get("max_steps") or 6)))
    cfg["max_elements"] = max(10, min(200, int(cfg.get("max_elements") or 80)))
    cfg["view_budget_s"] = max(0.2, min(10.0, float(cfg.get("view_budget_s") or 2.0)))
    cfg["enabled"] = bool(cfg.get("enabled", True))
    cfg["dry_run"] = bool(cfg.get("dry_run", False))
    tier = str(cfg.get("tier") or "SMART").strip().lower()
    cfg["tier"] = gemini.SMART if tier in ("smart", "high") else gemini.FAST
    return cfg


def _log(player, text: str) -> None:
    if player is not None:
        try:
            player.write_log(f"S.A.N.T.O: {text}")
        except Exception:
            pass


def _show(player, title: str, text: str) -> None:
    if player is not None:
        try:
            player.show_content(title, text)
        except Exception:
            pass


def look(cfg: dict | None = None):
    settings = cfg or load_config()
    return screenview.look(budget_s=float(settings.get("view_budget_s") or 2.0),
                           allow_ocr=bool(settings.get("allow_ocr_fallback", True)))


def snapshot(view, cfg: dict | None = None) -> dict:
    """The model-facing reading of the screen. Protected values never appear."""
    settings = cfg or load_config()
    elements: list[dict] = []
    for el in view.elements:
        item = el.to_dict()
        if item.get("protected") or not item.get("name"):
            if not item.get("name") and not item.get("value"):
                continue
        elements.append(item)
        if len(elements) >= int(settings.get("max_elements") or 80):
            break
    return {
        "app": view.app,
        "title": view.title[:200],
        "source": view.source,
        "degraded": bool(view.degraded),
        "reason": (view.reason or "")[:240],
        "windows": [list(w)[:2] for w in view.windows[:12]],
        "elements": elements,
    }


def _render_snapshot(snap: dict) -> str:
    lines = [f"app={snap['app'] or '?'} title={snap['title'] or '?'} source={snap['source']}",
             f"degraded={snap['degraded']}" + (f" ({snap['reason']})" if snap["reason"] else "")]
    for el in snap["elements"][:60]:
        label = el.get("name") or el.get("value") or ""
        lines.append(f"  {el['id']}: {el['role']} {label[:60]!r}")
    return "\n".join(lines)


def find_element(view, name: str = "", role: str = "") -> Any | None:
    if not name:
        return None
    hits = view.find(str(name), role=str(role or ""), interactable_only=True, limit=1)
    return hits[0] if hits else None


def _app_refusal(view, cfg: dict) -> str:
    app = str(getattr(view, "app", "") or "").lower()
    if not app:
        return ""
    deny = [str(d).lower() for d in cfg.get("deny_apps") or []]
    if any(d and d in app for d in deny):
        return f"{app} is on the private-app deny list"
    allow = [str(a).lower() for a in cfg.get("allow_apps") or []]
    if allow and not any(a and a in app for a in allow):
        return f"{app} is not on the allowed-app list"
    return ""


def _needs_confirm(action: str, params: dict, cfg: dict) -> tuple[bool, str]:
    if action == "click":
        name = str(params.get("name") or "")
        if cfg.get("require_confirm_for_clicks"):
            return True, f"click {name[:60] or 'the selected control'}"
        if cfg.get("require_confirm_for_destructive", True) and DESTRUCTIVE.search(name):
            return True, f"click {name[:60]}"
    if action == "press":
        keys = str(params.get("keys") or "")
        if cfg.get("require_confirm_for_destructive", True) and DESTRUCTIVE_KEYS.search(keys):
            return True, f"press {keys[:40]}"
    return False, ""


def _key() -> str:
    return f"screen-agent:{time.monotonic_ns()}"


def _execute(action: str, params: dict, view, cfg: dict) -> str:
    """Act through screenact only, and describe the result honestly."""
    if cfg.get("dry_run"):
        return outcome.unverified(f"screen_agent_{action}", "dry run; nothing was changed",
                                  target=worklog.excerpt(params.get("name") or params.get("keys") or "", 80))

    if action == "click":
        name = str(params.get("name") or "").strip()
        el = find_element(view, name, params.get("role"))
        if el is None:
            return outcome.ask("screen_agent_click",
                               "which control should I click? No named control on screen matched.")
        act = screenact.click(el, expect_process=view.app)
    elif action == "type":
        name = str(params.get("name") or "").strip()
        el = find_element(view, name, params.get("role")) if name else None
        act = screenact.type_text(str(params.get("text") or ""), target=el, clear_first=False)
    elif action == "press":
        act = screenact.press(str(params.get("keys") or ""))
    elif action == "scroll":
        name = str(params.get("name") or "").strip()
        el = None
        if name:
            hits = view.find(name, interactable_only=False, limit=8)
            el = next((h for h in hits if h.scrollable), None)
        try:
            amount = int(params.get("amount") or 3)
        except (TypeError, ValueError):
            amount = 3
        act = screenact.scroll(str(params.get("direction") or "down"), amount, target=el)
    else:
        return outcome.failed("screen_agent", f"unknown action '{action}'")

    if act.ok:
        return outcome.done(f"screen_agent_{action}", target=act.target[:80] or None,
                            origin=act.origin or None, detail=act.detail[:80] or None,
                            warnings=act.warnings[:2] or None)
    return outcome.failed(f"screen_agent_{action}", act.error[:200] or "the action could not be delivered",
                          target=act.target[:80] or None)


def perform(action: str, params: dict | None = None, player=None,
            cfg: dict | None = None) -> str:
    """One screen action, checked against the central policy first."""
    settings = cfg or load_config()
    p = dict(params or {})
    action = str(action or "").strip().lower()
    if not settings.get("enabled", True):
        return outcome.failed("screen_agent", "the screen agent is switched off")
    if action not in ACTS:
        return outcome.failed("screen_agent", f"unknown action '{action}'")

    decision = access_policy.decide(access_policy.current_source(), "screen_agent",
                                    {"action": action})
    if decision.decision == "deny":
        return outcome.failed("screen_agent", "not allowed: " + decision.reason)

    confirm_it, reason = _needs_confirm(action, p, settings)
    if decision.decision == "confirm" or confirm_it:
        detail = reason or f"{action} on the screen"
        return confirm.request(
            key=_key(), title=f"Allow screen action: {action}?",
            detail=detail[:400],
            run=lambda: _perform_unchecked(action, p, settings, player),
        )
    return _perform_unchecked(action, p, settings, player)


def _perform_unchecked(action: str, p: dict, settings: dict, player) -> str:
    try:
        view = look(settings)
        refusal = _app_refusal(view, settings)
        if refusal:
            return outcome.failed(f"screen_agent_{action}", refusal)
        result = _execute(action, p, view, settings)
        _log(player, f"Screen agent {action}: {result.split('--')[0].strip()[:120]}")
        return result
    except Exception as e:
        return outcome.failed(f"screen_agent_{action}", f"screen action failed: {e}")


def inspect(player=None, cfg: dict | None = None) -> str:
    settings = cfg or load_config()
    try:
        view = look(settings)
        snap = snapshot(view, settings)
        _show(player, "Screen", _render_snapshot(snap)[:4000])
        return outcome.done("screen_agent_inspect", app=snap["app"] or None,
                            elements=len(snap["elements"]), source=snap["source"],
                            degraded=snap["degraded"])
    except Exception as e:
        return outcome.failed("screen_agent_inspect", f"the screen could not be read: {e}")


_PLAN_PROMPT = """[SCREEN_AGENT STEP]
Goal: {goal}
Foreground app: {app}
Window title: {title}
View source: {source}
Degraded: {degraded}{reason}
Controls (id is from the accessibility tree, not a pixel guess):
{elements}
Choose exactly ONE next action. Return JSON only:
{{"action":"click|type|press|scroll|done|fail","element_id":12|null,"name":"",
  "text":"","keys":"","direction":"down","amount":3,"reason":""}}
Use `name` as well as `element_id` when clicking or typing. Never choose a
protected control. Say `done` only when the screen shows the goal is met."""


def _run_goal_inner(goal: str, player=None, cfg: dict | None = None,
                    stop_event: threading.Event | None = None) -> str:
    """A bounded observe/plan/act loop with cooperative stop checks."""
    settings = cfg or load_config()
    text = " ".join(str(goal or "").split())[:600]
    if not text:
        return outcome.failed("screen_agent_goal", "no goal was given")
    if not settings.get("enabled", True):
        return outcome.failed("screen_agent_goal", "the screen agent is switched off")

    steps: list[str] = []
    try:
        for step in range(int(settings["max_steps"])):
            if stop_event is not None and stop_event.is_set():
                return outcome.failed("screen_agent_goal",
                                      "stopped by the user; nothing further was changed",
                                      step=step + 1, steps=len(steps))
            view = look(settings)
            snap = snapshot(view, settings)
            prompt = _PLAN_PROMPT.format(
                goal=worklog.excerpt(text, 400), app=snap["app"] or "?",
                title=snap["title"] or "?", source=snap["source"],
                degraded=snap["degraded"],
                reason=(" · " + snap["reason"]) if snap["reason"] else "",
                elements=_render_snapshot(snap)[:6000])
            choice = gemini.as_json(prompt, tier=settings["tier"])
            if not isinstance(choice, dict):
                return outcome.failed("screen_agent_goal",
                                      "the planner returned no usable step; nothing further was changed",
                                      step=step + 1, steps=len(steps))
            action = str(choice.get("action") or "").strip().lower()
            if action == "done":
                return outcome.done("screen_agent_goal", steps=len(steps),
                                    final="the planner reports the goal is met",
                                    step=step + 1, dry_run=settings["dry_run"])
            if action == "fail":
                return outcome.failed("screen_agent_goal",
                                      worklog.excerpt(choice.get("reason") or "the planner gave up", 180),
                                      step=step + 1, steps=len(steps))
            if action not in ACTS:
                return outcome.failed("screen_agent_goal", f"unknown planner action '{action[:30]}'",
                                      step=step + 1)

            el = None
            try:
                eid = int(choice.get("element_id"))
            except (TypeError, ValueError):
                eid = None
            if eid is not None:
                el = view.by_id(eid)
                if el is not None and not el.interactable:
                    el = None
            name = str(choice.get("name") or (el.label if el is not None else "") or "")
            if action in ("click", "type") and el is None and not name:
                return outcome.failed("screen_agent_goal",
                                      "the planner named no control to act on", step=step + 1)
            if el is not None:
                name = el.label or name

            refusal = _app_refusal(view, settings)
            if refusal:
                return outcome.failed("screen_agent_goal", refusal, step=step + 1)
            decision = access_policy.decide(access_policy.current_source(), "screen_agent",
                                            {"action": action})
            if decision.decision == "deny":
                return outcome.failed("screen_agent_goal", "not allowed: " + decision.reason,
                                      step=step + 1)
            confirm_it, reason = _needs_confirm(action, choice, settings)
            if decision.decision == "confirm" or confirm_it:
                return confirm.request(
                    key=_key(), title=f"Allow screen action: {action}?",
                    detail=(reason or worklog.excerpt(choice.get("reason") or "", 120))[:400],
                    run=lambda a=action, c=dict(choice), v=view: _execute(a, c, v, settings),
                )

            if stop_event is not None and stop_event.is_set():
                return outcome.failed("screen_agent_goal",
                                      "stopped before the next action; nothing further was changed",
                                      step=step + 1, steps=len(steps))
            act = _execute(action, {**choice, "name": name}, view, settings)
            steps.append(f"{step + 1}. {action}: {worklog.excerpt(act, 140)}")
            _log(player, f"Screen agent step {step + 1}: {worklog.excerpt(act, 120)}")
            if not act.startswith("status=done"):
                if step == 0:
                    steps.append("retry after the failed step")
                    continue
                return outcome.failed("screen_agent_goal",
                                      worklog.excerpt(act.split("--")[0], 200),
                                      step=step + 1, steps=len(steps))
        _show(player, "Screen agent", "\n".join(steps)[:2000])
        return outcome.failed("screen_agent_goal",
                              f"did not finish within {settings['max_steps']} steps; "
                              "the last screen was checked before giving up",
                              steps=len(steps))
    except Exception as e:
        return outcome.failed("screen_agent_goal", f"screen agent failed: {e}", steps=len(steps))


def run_goal(goal: str, player=None, cfg: dict | None = None) -> str:
    """Synchronous goal for callers/tests that want the final result here."""
    settings = cfg or load_config()
    gid, stop = new_goal(goal)
    try:
        result = _run_goal_inner(goal, player, settings, stop)
    except Exception as e:
        result = outcome.failed("screen_agent_goal", f"screen agent failed: {e}")
    finish_goal(gid, result, stopped=stop.is_set())
    return result


def start_goal(goal: str, player=None, cfg: dict | None = None) -> str:
    """Start a bounded goal on a worker thread and return immediately."""
    settings = cfg or load_config()
    text = " ".join(str(goal or "").split())[:600]
    if not text:
        return outcome.failed("screen_agent_goal", "no goal was given")
    if not settings.get("enabled", True):
        return outcome.failed("screen_agent_goal", "the screen agent is switched off")
    gid, stop = new_goal(text)

    def _worker():
        try:
            result = _run_goal_inner(text, player, settings, stop)
        except Exception as e:
            result = outcome.failed("screen_agent_goal", f"screen agent failed: {e}")
        finish_goal(gid, result, stopped=stop.is_set())
        _log(player, result)
        if player is not None:
            try:
                player.show_content("Screen agent", result[:600])
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True,
                     name=f"screen-agent-{gid}").start()
    return outcome.started("screen_agent_goal", id=gid,
                           steps=int(settings["max_steps"]),
                           dry_run=bool(settings["dry_run"]))
