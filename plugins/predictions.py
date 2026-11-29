"""Predictive assistance: grounded, low-confidence suggestions from stored facts.

A suggestion is never an instruction and never an action. Dismissing or accepting
one only records a decision; acting still goes through the live tool path.
"""
from __future__ import annotations

from core import outcome, predictions

PLUGIN = {
    "name": "predictions",
    "description": (
        "Offer a small number of grounded suggestions based only on facts the user stored and "
        "monitors they created. Use for 'anything I should look at', 'any suggestions', "
        "'what might I be forgetting', 'hide that suggestion' or 'predictions status'. "
        "Always says when something is only a low-confidence guess."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["suggest", "list", "dismiss", "accept", "status"],
                       "description": "suggest (default), list, dismiss, accept, status"},
            "id": {"type": "STRING", "description": "Suggestion id from list/suggest"},
        },
        "required": [],
    },
}


def _render(rows: list[dict], note: str = "") -> str:
    lines = []
    for row in rows:
        lines.append(f"{row.get('id')} [{row.get('confidence', 'low')}/{row.get('status', 'new')}] "
                     f"{row.get('title', '')}")
        lines.append(f"   why: {row.get('reason', '')}")
    if not lines:
        lines.append("No grounded suggestions right now.")
    if note:
        lines.append(note)
    return "\n".join(lines)


def _show(player, title, rows, note=""):
    text = _render(rows, note)
    if player:
        try:
            show = getattr(player, "show_insights", None)
            if callable(show):
                show(title, rows)
            else:
                player.show_content(title, text[:4000])
        except Exception:
            pass
    return text


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "suggest").strip().lower()
    sid = str(params.get("id") or "").strip()
    try:
        if action in ("suggest", "list"):
            snap = predictions.evaluate()
            rows = snap["suggestions"]
            if action == "list":
                rows = [row for row in rows if row.get("status") == "new"]
            _show(player, "Predictions", rows, snap["note"])
            return predictions.status_line()

        if action == "status":
            snap = predictions.snapshot()
            _show(player, "Predictions status", snap["suggestions"],
                  "counts=" + str(snap["counts"]))
            return predictions.status_line()

        if action in ("dismiss", "accept"):
            if not sid:
                return outcome.ask("predictions", "Which suggestion id should I use?")
            changed = predictions.decide(sid, "dismissed" if action == "dismiss" else "accepted")
            if not changed:
                return outcome.failed("predictions", "no such suggestion", id=sid)
            return outcome.done("predictions_decision", id=sid, decision=action)

        return outcome.failed("predictions", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("predictions", f"{type(e).__name__}: {e}")
