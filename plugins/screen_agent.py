"""Operate the desktop by naming controls in the accessibility tree.

This is the element-based computer agent the rest of the app already refers to.
It never asks a model for pixel coordinates: ``core.screenview`` supplies the
controls and ``core.screenact`` checks the target before acting. Multi-step
goals run on a worker thread and report through the thread-safe ``player``
methods; this module imports no Qt.
"""
from __future__ import annotations

from core import outcome

PLUGIN = {
    "name": "screen_agent",
    "description": (
        "Operate the desktop through the accessibility tree, naming controls instead "
        "of guessing pixel coordinates. Use for multi-step screen tasks such as 'find "
        "the report in Downloads and open it', 'click the Send button', or 'fill this "
        "form and save it'; also 'inspect the screen' to list named controls, "
        "'goal_status' to check running/recent goals and 'stop' to halt one. Prefer "
        "this over coordinate clicks. Do not use it to read passwords or secrets, or "
        "to automate WhatsApp, Telegram or Messenger. Irreversible steps ask for "
        "confirmation on screen."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": ("status | inspect | click | type | press | scroll | "
                                "run_goal | goal_status | stop"),
            },
            "goal": {"type": "STRING", "description": "What to accomplish, for run_goal."},
            "goal_id": {"type": "STRING",
                        "description": "Goal id from run_goal, for goal_status or stop."},
            "name": {"type": "STRING", "description": "Name of the control on screen."},
            "role": {"type": "STRING", "description": "Optional accessibility role of the control."},
            "text": {"type": "STRING", "description": "Text to type."},
            "keys": {"type": "STRING", "description": "Key or chord to press."},
            "direction": {"type": "STRING", "description": "Scroll direction: up, down, left, right."},
            "amount": {"type": "INTEGER", "description": "Number of scroll notches."},
            "dry_run": {"type": "BOOLEAN", "description": "Plan and name the target without changing anything."},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from plugins import _screen_agent_core as core_agent

    try:
        a = dict(parameters or {})
        action = str(a.get("action") or "status").strip().lower()
        cfg = core_agent.load_config()
        if a.get("dry_run") is not None:
            cfg["dry_run"] = bool(a["dry_run"])

        if action == "status":
            running = sum(1 for g in core_agent.goal_status()
                          if g["state"] in ("running", "stopping"))
            return outcome.done(
                "screen_agent", enabled=cfg["enabled"], dry_run=cfg["dry_run"],
                max_steps=cfg["max_steps"], allow_apps=len(cfg["allow_apps"]),
                deny_apps=len(cfg["deny_apps"]), goals_running=running)
        if action == "inspect":
            return core_agent.inspect(player=player, cfg=cfg)
        if action in ("click", "type", "press", "scroll"):
            return core_agent.perform(action, a, player=player, cfg=cfg)
        if action == "run_goal":
            return core_agent.start_goal(str(a.get("goal") or "").strip(),
                                         player, cfg)
        if action in ("goal_status", "status_goal"):
            goals = core_agent.goal_status(str(a.get("goal_id") or ""))
            if not goals:
                return outcome.failed("screen_agent_goal_status", "no such goal")
            return outcome.done(
                "screen_agent_goal_status", count=len(goals),
                goals="; ".join(f"{g['id']}:{g['state']}:{g['steps']} steps"
                                for g in goals[-5:]))
        if action in ("stop", "cancel", "stop_goal"):
            return core_agent.stop_goal(str(a.get("goal_id") or ""))
        return outcome.failed("screen_agent", f"unknown action '{action}'")
    except Exception as e:
        return outcome.failed("screen_agent", f"screen agent failed: {e}")
