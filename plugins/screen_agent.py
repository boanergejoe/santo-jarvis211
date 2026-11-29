"""Operate the desktop by naming controls in the accessibility tree.

This is the element-based computer agent the rest of the app already refers to.
It never asks a model for pixel coordinates: ``core.screenview`` supplies the
controls and ``core.screenact`` checks the target before acting. Multi-step
goals run on a worker thread and report through the thread-safe ``player``
methods; this module imports no Qt.
"""
from __future__ import annotations

import threading

from core import outcome

PLUGIN = {
    "name": "screen_agent",
    "description": (
        "Operate the desktop through the accessibility tree, naming controls instead "
        "of guessing pixel coordinates. Use for multi-step screen tasks such as 'find "
        "the report in Downloads and open it', 'click the Send button', or 'fill this "
        "form and save it'; also 'inspect the screen' to list named controls. Prefer "
        "this over coordinate clicks. Do not use it to read passwords or secrets, or "
        "to automate WhatsApp, Telegram or Messenger. Irreversible steps ask for "
        "confirmation on screen."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "status | inspect | click | type | press | scroll | run_goal",
            },
            "goal": {"type": "STRING", "description": "What to accomplish, for run_goal."},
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
            return outcome.done(
                "screen_agent", enabled=cfg["enabled"], dry_run=cfg["dry_run"],
                max_steps=cfg["max_steps"], allow_apps=len(cfg["allow_apps"]),
                deny_apps=len(cfg["deny_apps"]))
        if action == "inspect":
            return core_agent.inspect(player=player, cfg=cfg)
        if action in ("click", "type", "press", "scroll"):
            return core_agent.perform(action, a, player=player, cfg=cfg)
        if action == "run_goal":
            goal = str(a.get("goal") or "").strip()
            if not goal:
                return outcome.failed("screen_agent_goal", "no goal was given")
            def _worker():
                try:
                    result = core_agent.run_goal(goal, player, cfg)
                    core_agent._log(player, result)
                    if player is not None:
                        try:
                            player.show_content("Screen agent", result[:600])
                        except Exception:
                            pass
                except Exception as e:
                    core_agent._log(player, f"screen agent crashed: {e}")

            threading.Thread(target=_worker, daemon=True,
                             name="screen-agent-goal").start()
            return outcome.started("screen_agent_goal", steps=cfg["max_steps"],
                                   dry_run=cfg["dry_run"])
        return outcome.failed("screen_agent", f"unknown action '{action}'")
    except Exception as e:
        return outcome.failed("screen_agent", f"screen agent failed: {e}")
