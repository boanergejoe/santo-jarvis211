"""Local todo list with priorities — portable equivalent of todo_service.dart.

State lives in config_manager's plugin namespace, so it survives restarts and
is backed up with the rest of the user's settings. No fabricated data: the
spoken list is built only from entries the user actually added.
"""
from __future__ import annotations

from plugins import _store

_NS = "todo_list"
_PRIORITIES = ("high", "medium", "low")

PLUGIN = {
    "name": "todo_list",
    "description": (
        "Keep a real local to-do list. Use for 'add ... to my todos', 'what's on my "
        "to-do list', 'mark that todo done', 'remove that todo'. Priorities are "
        "high, medium or low. Do not use the task engine for short personal to-dos."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "add, list, done, remove or clear_done"},
            "text": {"type": "STRING", "description": "The todo, or text to match for done/remove."},
            "priority": {"type": "STRING", "description": "high, medium or low (default medium)."},
            "id": {"type": "STRING", "description": "Short id from list, when text is ambiguous."},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Local to-do list: add, list, complete, remove.",
}


def _items() -> list[dict]:
    data = _store.load(_NS, "items", [])
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def _save(items: list[dict]) -> None:
    _store.save(_NS, "items", items)


def _priority(value, text: str) -> str:
    p = str(value or "").strip().lower()
    if p.startswith("h"):
        return "high"
    if p.startswith("l"):
        return "low"
    if p.startswith("m"):
        return "medium"
    words = _store.words(text)
    if "urgent" in words or "high" in words:
        return "high"
    if "low" in words:
        return "low"
    return "medium"


def _find(items: list[dict], params: dict) -> dict | None:
    tid = str(params.get("id") or "").strip().lower()
    if tid:
        for item in items:
            if str(item.get("id") or "").lower() == tid:
                return item
    needle = " ".join(_store.words(params.get("text")))
    if not needle:
        return None
    for item in items:
        hay = " ".join(_store.words(item.get("text")))
        if needle in hay or hay in needle:
            return item
    return None


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = dict(parameters or {})
        action = str(p.get("action") or "list").strip().lower()
        items = _items()

        if action == "add":
            text = " ".join(str(p.get("text") or "").split()).strip()
            if not text:
                return "Sir, tell me what to add to the to-do list."
            item = {"id": _store.new_id(), "text": text[:400],
                    "priority": _priority(p.get("priority"), text),
                    "done": False, "created": _store.now()}
            items.append(item)
            _save(items)
            return (f"Sir, added: {item['text']} ({item['priority']} priority, "
                    f"id {item['id']}).")

        if action == "list":
            pending = [x for x in items if not x.get("done")]
            if not pending:
                return "Sir, there are no pending to-dos."
            order = {"high": 0, "medium": 1, "low": 2}
            pending.sort(key=lambda x: (order.get(str(x.get("priority")), 1),
                                        str(x.get("created") or "")))
            lines = [f"{i + 1}. [{x['priority']}] {x['text']} (id {x['id']})"
                     for i, x in enumerate(pending)]
            _store.show_content(player, "TO-DO LIST", "\n".join(lines))
            spoken = "; ".join(x["text"] for x in pending[:3])
            if len(pending) > 3:
                spoken += f", and {len(pending) - 3} more"
            return f"Sir, {len(pending)} pending to-do{'s' if len(pending) != 1 else ''}: {spoken}."

        if action in ("done", "remove", "delete"):
            item = _find(items, p)
            if item is None:
                return "Sir, I could not match that to a to-do. Ask for the list first."
            if action == "done":
                item["done"] = True
                _save(items)
                return f"Sir, marked done: {item['text']}."
            items = [x for x in items if x is not item]
            _save(items)
            return f"Sir, removed: {item['text']}."

        if action == "clear_done":
            kept = [x for x in items if not x.get("done")]
            removed = len(items) - len(kept)
            _save(kept)
            return f"Sir, cleared {removed} completed to-do{'s' if removed != 1 else ''}."

        return f"Sir, unknown to-do action '{action}'."
    except Exception as exc:
        print(f"[todo_list] failed: {type(exc).__name__}: {exc}")
        return "Sir, the to-do list could not be updated; the change was not saved."
