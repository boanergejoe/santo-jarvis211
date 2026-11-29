"""Adaptive model selection: explicit feedback, router-owned decisions."""
from __future__ import annotations

from core import adaptive_models as adaptive, outcome

PLUGIN = {
    "name": "adaptive_models",
    "description": (
        "Show or record EXPLICIT feedback about which model worked. Use for 'model feedback "
        "status', 'suggest a model for coding' or 'that model worked well for [task]'. "
        "Suggestions only reorder router-capable candidates; the existing router still makes "
        "every routing decision and unknown capabilities are never treated as yes."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "suggest", "record"],
                       "description": "status (default), suggest, record"},
            "task": {"type": "STRING",
                     "description": "chat, reasoning, coding, vision, search, etc."},
            "provider": {"type": "STRING", "description": "Provider id for feedback"},
            "model": {"type": "STRING", "description": "Model name for feedback"},
            "worked": {"type": "BOOLEAN", "description": "True when the answer worked"},
        },
        "required": [],
    },
}


def _show(player, title, text):
    if player:
        try:
            player.show_content(title, str(text)[:4000])
        except Exception:
            pass


def _render(data: dict) -> str:
    lines = [f"task: {data['task']}"]
    suggestion = data.get("suggestion")
    if suggestion:
        lines.append(f"  {suggestion.get('provider')} / {suggestion.get('model')}")
        lines.append(f"  why: {data.get('reason', '')}")
        lines.append(f"  applied: {str(data.get('applied', False)).lower()}")
    else:
        lines.append("  No suggestion available.")
    lines.append("Routing stays with core.router.")
    return "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    task = str(params.get("task") or "general").strip()
    try:
        if action == "status":
            data = adaptive.status()
            _show(player, "Adaptive model feedback",
                  "\n".join(f"{t}: {n} candidates" for t, n in data["tasks"].items())
                  or "No explicit feedback recorded.")
            return adaptive.status_line()

        if action == "suggest":
            data = adaptive.suggest(task)
            _show(player, f"Model suggestion — {data['task']}", _render(data))
            return (f"action=adaptive_models_suggest task={data['task']} "
                    f"applied=false "
                    f"suggested={bool(data.get('suggestion'))}")

        if action == "record":
            provider = str(params.get("provider") or "").strip()
            model = str(params.get("model") or "").strip()
            if not provider or not model or params.get("worked") is None:
                return outcome.ask("adaptive_models",
                                   "Which provider, model and did it work?")
            result = adaptive.record(task, provider, model, bool(params["worked"]))
            if not result.get("ok"):
                return outcome.failed("adaptive_models", result.get("reason", "failed"))
            return outcome.done("adaptive_models_feedback", task=result["task"],
                                provider=provider, model=model, verdict=result["verdict"])

        return outcome.failed("adaptive_models", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("adaptive_models", f"{type(e).__name__}: {e}")
