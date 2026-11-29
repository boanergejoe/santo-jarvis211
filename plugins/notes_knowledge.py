"""Personal notes / small knowledge base — portable note_service equivalent.

Notes are stored through config_manager and searched locally. Search results
come only from notes that were actually saved; no model is asked to invent an
answer when nothing matches.
"""
from __future__ import annotations

from plugins import _store

_NS = "notes_knowledge"

PLUGIN = {
    "name": "notes_knowledge",
    "description": (
        "Save and retrieve personal notes. Use for 'note that ...', 'remember this "
        "note', 'find my notes about ...', 'list my notes', 'delete that note'. "
        "For a fact the assistant should remember in every conversation, use the "
        "existing memory tool instead."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "add, find, list or delete"},
            "title": {"type": "STRING", "description": "Short title for a new note."},
            "text": {"type": "STRING", "description": "Note body, or text to search/match."},
            "tags": {"type": "STRING", "description": "Optional comma-separated tags."},
            "id": {"type": "STRING", "description": "Short id from list/find, for delete."},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Save, search and delete local notes.",
}


def _notes() -> list[dict]:
    data = _store.load(_NS, "notes", [])
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def _save(notes: list[dict]) -> None:
    _store.save(_NS, "notes", notes)


def _render(note: dict) -> str:
    tags = ", ".join(note.get("tags") or [])
    head = f"[{note.get('id')}] {note.get('title') or '(untitled)'}"
    return head + (f"  — {tags}" if tags else "") + "\n" + str(note.get("text") or "")


def _score(note: dict, query: str) -> int:
    words = _store.words(query)
    if not words:
        return 1
    hay_title = " ".join(_store.words(note.get("title")))
    hay_body = " ".join(_store.words(note.get("text")))
    hay_tags = " ".join(_store.words(" ".join(note.get("tags") or [])))
    score = 0
    for w in words:
        if w in hay_title:
            score += 4
        if w in hay_tags:
            score += 3
        if w in hay_body:
            score += 1
    return score


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = dict(parameters or {})
        action = str(p.get("action") or "list").strip().lower()
        notes = _notes()

        if action in ("add", "save"):
            text = " ".join(str(p.get("text") or "").split()).strip()
            if not text:
                return "Sir, there is no note text to save."
            tags = [t.strip() for t in str(p.get("tags") or "").split(",") if t.strip()]
            note = {"id": _store.new_id(),
                    "title": " ".join(str(p.get("title") or "").split())[:120] or text[:60],
                    "text": text[:8000], "tags": tags[:12], "created": _store.now()}
            notes.append(note)
            _save(notes)
            return f"Sir, saved note {note['id']}: {note['title']}."

        if action in ("find", "search"):
            query = str(p.get("text") or p.get("query") or "")
            hits = [(s, n) for n in notes if (s := _score(n, query)) > 0]
            hits.sort(key=lambda pair: -pair[0])
            if not hits:
                return f"Sir, I found no saved note matching '{query[:80]}'."
            shown = [n for _s, n in hits[:8]]
            _store.show_content(player, "NOTES — SEARCH", "\n\n".join(_render(n) for n in shown))
            return (f"Sir, {len(hits)} note{'s' if len(hits) != 1 else ''} matched. "
                    f"Top: {shown[0]['title']} ({shown[0]['id']}).")

        if action == "list":
            if not notes:
                return "Sir, there are no saved notes."
            _store.show_content(player, "NOTES", "\n\n".join(_render(n) for n in notes[-20:]))
            return f"Sir, {len(notes)} saved note{'s' if len(notes) != 1 else ''}."

        if action in ("delete", "remove"):
            tid = str(p.get("id") or "").strip().lower()
            target = next((n for n in notes
                           if str(n.get("id") or "").lower() == tid), None)
            if target is None:
                needle = " ".join(_store.words(p.get("text")))
                target = next((n for n in notes
                               if needle and needle in " ".join(_store.words(n.get("title")))), None)
            if target is None:
                return "Sir, I could not match that note. Ask for the list first."
            _save([n for n in notes if n is not target])
            return f"Sir, deleted note {target['id']}: {target['title']}."

        return f"Sir, unknown notes action '{action}'."
    except Exception as exc:
        print(f"[notes_knowledge] failed: {type(exc).__name__}: {exc}")
        return "Sir, the note could not be changed; nothing was saved."
