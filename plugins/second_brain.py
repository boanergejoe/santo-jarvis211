"""Search and question-answer over the user's local knowledge folder.

Everything except ``ask`` is local: configuring the folder, rebuilding the
lexical index and searching it touch only core.second_brain and config_manager.
No Qt objects are created here — the panel is shown through player's
thread-safe method, and player may be None.
"""
from __future__ import annotations

from core import second_brain
from plugins import _store

PLUGIN = {
    "name": "second_brain",
    "description": (
        "Search and ask questions about the user's personal knowledge folder "
        "(the 'second brain'). Use for 'search my knowledge', 'what do my "
        "notes/documents say about ...', 'ask my second brain', 'index my "
        "knowledge folder' and 'where is my second brain pointed'. For a short "
        "saved note, use notes_knowledge instead."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "status, configure, index, search or ask"},
            "folder": {"type": "STRING",
                       "description": "Knowledge folder for 'configure' (must exist)."},
            "query": {"type": "STRING",
                      "description": "Question or search terms for 'search'/'ask'."},
            "limit": {"type": "STRING", "description": "Maximum excerpts to show."},
            "extensions": {"type": "STRING",
                           "description": "Optional comma-separated file types to index."},
            "max_file_kb": {"type": "STRING",
                            "description": "Optional per-file size limit in KB."},
            "chunk_chars": {"type": "STRING",
                            "description": "Optional chunk size in characters."},
            "max_chunks": {"type": "STRING",
                           "description": "Optional maximum number of chunks."},
            "include_hidden": {"type": "STRING",
                               "description": "Optional true/false for hidden files."},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Search and query the local knowledge folder.",
}


def _panel(player, title: str, text: str) -> None:
    _store.show_content(player, title, str(text or "")[:4000])


def _brief(text, limit: int = 300) -> str:
    value = " ".join(str(text or "").split())
    return value[:limit].rstrip() + ("…" if len(value) > limit else "")


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        params = dict(parameters or {})
        action = str(params.get("action") or "status").strip().lower()

        if action in ("configure", "config", "set_folder", "set"):
            folder = params.get("folder") or params.get("path") or ""
            try:
                saved = second_brain.set_folder(folder)
            except (ValueError, OSError) as exc:
                return f"Sir, I cannot use that folder: {exc}"

            # Optional tuning is local too; only the keys actually supplied are
            # merged, so an ordinary 'point it here' call changes nothing else.
            updates = {}
            if params.get("extensions"):
                updates["extensions"] = str(params["extensions"])
            for key in ("max_file_kb", "chunk_chars", "max_chunks"):
                if params.get(key) not in (None, ""):
                    try:
                        updates[key] = int(params[key])
                    except (TypeError, ValueError):
                        return f"Sir, {key} must be a whole number."
            if params.get("include_hidden") not in (None, ""):
                flag = str(params["include_hidden"]).strip().lower()
                if flag not in ("true", "false", "yes", "no", "1", "0", "on", "off"):
                    return "Sir, include_hidden must be true or false."
                updates["include_hidden"] = flag in ("true", "yes", "1", "on")
            if updates:
                from memory import config_manager
                config_manager.save_plugin_config(second_brain.NS, updates)
            return f"Sir, my second brain will read {saved}. Ask me to index it."

        if action in ("index", "reindex", "refresh"):
            stats = second_brain.index_folder()
            if not stats.get("ok"):
                return (f"Sir, I could not index the knowledge folder: "
                        f"{_brief(stats.get('error') or 'no folder configured', 160)}")
            line = (f"Indexed {stats['files']} file(s) into "
                    f"{stats['chunks']} chunk(s)")
            if stats.get("capped"):
                line += " — stopped at the chunk limit"
            _panel(player, "SECOND BRAIN — INDEX",
                   f"{line}. Folder: {stats['folder']}")
            return f"Sir, {line}."

        if action in ("search", "find", "lookup"):
            query = params.get("query") or params.get("text") or ""
            query = " ".join(str(query).split())
            if not query:
                return "Sir, what should I search my knowledge folder for?"
            try:
                limit = max(1, min(20, int(params.get("limit") or 6)))
            except (TypeError, ValueError):
                limit = 6
            hits = second_brain.search(query, limit=limit)
            if not hits:
                return f"Sir, nothing in my second brain matched '{_brief(query, 80)}'."
            lines = [f"[{i}] {h['path']} — {h['title']}\n{h['text']}"
                     for i, h in enumerate(hits, 1)]
            _panel(player, "SECOND BRAIN — SEARCH", "\n\n".join(lines))
            return (f"Sir, {len(hits)} excerpt(s) matched. "
                    f"Top: {_brief(hits[0]['title'], 80)}.")

        if action in ("ask", "question", "answer"):
            query = (params.get("query") or params.get("question")
                     or params.get("text") or "")
            query = " ".join(str(query).split())
            if not query:
                return "Sir, what should I ask my second brain?"
            answer = second_brain.ask(query)
            _panel(player, "SECOND BRAIN — ANSWER", answer)
            return f"Sir, from my second brain: {_brief(answer, 300)}"

        if action in ("status", "info", "where"):
            info = second_brain.status()
            line = (f"Folder: {info['folder'] or '(not set)'}. "
                    f"{info['indexed_files']} file(s), "
                    f"{info['indexed_chunks']} chunk(s) indexed")
            if info["index_size"]:
                line += f", index {info['index_size']} bytes"
            if info["index_timestamp"]:
                line += f" at {info['index_timestamp']}"
            _panel(player, "SECOND BRAIN", line + ".")
            return f"Sir, {line}."

        return f"Sir, unknown second-brain action '{_brief(action, 40)}'."
    except Exception as exc:
        print(f"[second_brain] failed: {type(exc).__name__}: {exc}")
        return "Sir, my second brain could not complete that; nothing was changed."
