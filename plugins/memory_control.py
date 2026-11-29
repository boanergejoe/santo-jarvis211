"""Inspect, correct, delete and export what S.A.N.T.O remembers.

Everything here is local: `memory/memory_manager.py` reads and atomically
rewrites memory/long_term.json. Nothing is sent to a model or a network.

The three mutating actions go through `core.confirm`: the on-screen Yes is
issued by the interface, never by a `confirmed` argument the model writes. A
headless call with no UI bound refuses instead of changing memory silently.
"""
from __future__ import annotations

from core import confirm
from memory import memory_manager
from plugins import _store

PLUGIN = {
    "name": "memory_control",
    "description": (
        "Inspect, correct, forget and export the facts S.A.N.T.O has stored "
        "about the user. Use for 'what do you remember about me', 'show my "
        "memories', 'correct what you know about X', 'forget X' and 'export my "
        "memory'. Deleting, correcting and exporting always ask for an on-screen "
        "Yes. For a short note in the knowledge folder use notes_knowledge; "
        "for indexed documents use second_brain."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "inspect, correct, delete or export"},
            "category": {"type": "STRING",
                         "description": "identity, preferences, projects, relationships, wishes or notes."},
            "key": {"type": "STRING", "description": "The fact's key, as shown by 'inspect'."},
            "value": {"type": "STRING", "description": "New value for 'correct'."},
            "query": {"type": "STRING", "description": "Optional filter for 'inspect'."},
            "path": {"type": "STRING", "description": "Local destination for 'export'; must not exist."},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Inspect, correct, forget or export saved memory.",
}


def _short(text, limit: int = 300) -> str:
    value = " ".join(str(text or "").split())
    return value[:limit].rstrip() + ("…" if len(value) > limit else "")


def _panel(player, title: str, text: str) -> None:
    _store.show_content(player, title, str(text or "")[:4000])


def _log(player, text: str) -> None:
    if player is not None:
        try:
            player.write_log(f"S.A.N.T.O: {text}")
        except Exception:
            pass


def _run(params: dict, player=None) -> str:
    action = str(params.get("action") or "inspect").strip().lower()

    if action in ("inspect", "list", "show", "what", "recall"):
        result = memory_manager.inspect_memory(
            params.get("category", ""), params.get("query", ""),
            limit=params.get("limit", 20))
        if not result["ok"]:
            return f"Sir, {_short(result['error'], 160)}"
        rows = result["rows"]
        if not rows:
            return "Sir, I have nothing stored that matches that."
        lines = [f"{r['category']}/{r['key']}: {r['value']} "
                 f"(updated {r['updated'] or '—'})" for r in rows]
        _panel(player, "MEMORY — INSPECT", "\n".join(lines))
        suffix = f" (+{result['total'] - result['shown']} more)" \
            if result["total"] > result["shown"] else ""
        return f"Sir, {result['total']} stored fact(s) matched{suffix}."

    if action in ("correct", "edit", "update", "fix"):
        category = str(params.get("category") or "").strip()
        key = str(params.get("key") or "").strip()
        value = str(params.get("value") or "").strip()
        if not value:
            return "Sir, what should the corrected fact say?"
        before = memory_manager.inspect_memory(category, key, limit=1)
        if not before["ok"] or not before["rows"]:
            return "Sir, I could not find that fact; nothing was changed."

        def do_correct() -> str:
            result = memory_manager.correct_memory(category, key, value)
            if not result["ok"]:
                return f"Sir, {_short(result.get('error'), 160)}"
            _log(player, f"Corrected memory {category}/{key}.")
            return f"Sir, corrected {key}: {_short(result['after'], 120)}."

        return confirm.request(
            key="memory_correct",
            title="Correct a stored fact?",
            detail=(f"Change {category}/{key} to: {_short(value, 160)}. "
                    "The old value will be replaced."),
            run=do_correct,
        )

    if action in ("delete", "forget", "remove", "erase"):
        category = str(params.get("category") or "").strip()
        key = str(params.get("key") or "").strip()

        def do_delete() -> str:
            result = memory_manager.delete_memory(category, key)
            if not result["ok"]:
                return f"Sir, {_short(result.get('error'), 160)}"
            _log(player, f"Forgot memory {category}/{key}.")
            return f"Sir, forgotten: {category}/{key}."

        return confirm.request(
            key="memory_delete",
            title="Forget a stored fact?",
            detail=f"Remove {category}/{key} from memory. This cannot be undone.",
            run=do_delete,
        )

    if action in ("export", "backup", "download"):
        path = str(params.get("path") or "").strip()
        if not path:
            return ("Sir, I need a local destination file for the export. "
                    "Nothing has been written.")

        def do_export() -> str:
            result = memory_manager.export_memory(path)
            if not result["ok"]:
                return f"Sir, {_short(result.get('error'), 160)}"
            _log(player, f"Exported {result['entries']} memory entries.")
            return (f"Sir, exported {result['entries']} fact(s) "
                    f"({result['bytes']} bytes) to {_short(result['path'], 120)}.")

        return confirm.request(
            key="memory_export",
            title="Export your memory?",
            detail=(f"Write a JSON copy of your stored facts to {_short(path, 160)}. "
                    "The file stays on this machine."),
            run=do_export,
        )

    return f"Sir, memory actions are inspect, correct, delete and export — not '{_short(action, 30)}'."


def run(parameters: dict, player=None, session_memory=None) -> str:
    """Never raise; return a short sentence for the assistant to speak."""
    try:
        return _short(_run(dict(parameters or {}), player))
    except Exception as exc:
        print(f"[memory_control] failed: {type(exc).__name__}: {exc}")
        return "Sir, I could not complete that memory action; nothing was changed."
