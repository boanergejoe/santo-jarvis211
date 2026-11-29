"""Search and question-answer over the user's local knowledge folder.

Everything except ``ask`` is local: configuring the folder, rebuilding the
index, searching it, listing/removing/updating documents and building the graph
touch only core.second_brain and config_manager. Embeddings use the configured
local Ollama endpoint or the built-in feature hash — no hosted service.

No Qt objects are created here — panels are shown through player's thread-safe
method, and player may be None.
"""
from __future__ import annotations

from pathlib import Path

from core import second_brain
from plugins import _store

PLUGIN = {
    "name": "second_brain",
    "description": (
        "Search and ask questions about the user's personal knowledge folder "
        "(the 'second brain'). Use for 'search my knowledge', 'what do my "
        "notes/documents say about ...', 'ask my second brain', 'index my "
        "knowledge folder', 'which documents are indexed', 'forget a document "
        "from the index', 'refresh one document' and 'show my knowledge graph'. "
        "For a short saved note, use notes_knowledge instead."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": ("status, configure, index, search, ask, "
                                       "documents, remove, update or graph")},
            "folder": {"type": "STRING",
                       "description": "Knowledge folder for 'configure' (must exist)."},
            "query": {"type": "STRING",
                      "description": "Question or search terms for 'search'/'ask'."},
            "limit": {"type": "STRING", "description": "Maximum excerpts to show."},
            "mode": {"type": "STRING",
                     "description": "Search mode: hybrid (default), keyword or semantic."},
            "path": {"type": "STRING",
                     "description": "Indexed document path for 'remove'/'update'."},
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
            mode = str(params.get("mode") or "hybrid").strip().lower()
            if mode not in second_brain.SEARCH_MODES:
                return f"Sir, search mode must be hybrid, keyword or semantic, not '{_brief(mode, 20)}'."
            hits = second_brain.search(query, limit=limit, mode=mode)
            if not hits:
                return f"Sir, nothing in my second brain matched '{_brief(query, 80)}'."
            lines = [f"[{i}] {h['path']} — {h['title']}  ({h['score']})\n{h['text']}"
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
            result = second_brain.answer(query)
            body = result["answer"]
            if result["citations"]:
                sources = "\n\nSources:\n" + "\n".join(
                    f"[{c['n']}] {c['path']}" +
                    (" (used in the answer)" if c["cited"] else " (related)")
                    for c in result["citations"])
                body += sources
            if not result["confident"]:
                body += "\n\nNo model answer was available — excerpts only."
            _panel(player, "SECOND BRAIN — ANSWER", body)
            return f"Sir, from my second brain: {_brief(result['answer'], 300)}"

        if action in ("documents", "files", "list"):
            rows = second_brain.documents()
            if not rows:
                return "Sir, my second brain has no indexed documents yet."
            lines = [f"{d['kind']} · {d['chunks']} chunk(s) · "
                     f"{_brief(d['title'], 70)} — {d['path']}" for d in rows[:50]]
            _panel(player, "SECOND BRAIN — DOCUMENTS", "\n".join(lines))
            return f"Sir, {len(rows)} document(s) are indexed."

        if action in ("remove", "forget_document", "delete_document"):
            path = params.get("path") or params.get("file") or ""
            result = second_brain.remove_document(str(path))
            if not result["ok"]:
                return (f"Sir, I could not remove that document: "
                        f"{_brief(result.get('error'), 160)}")
            return (f"Sir, removed {result['removed']} indexed chunk(s) for "
                    f"{_brief(Path(path).name, 80)}. The file itself was not deleted.")

        if action in ("update", "refresh_document", "reindex_one"):
            path = params.get("path") or params.get("file") or ""
            result = second_brain.update_document(str(path))
            if not result["ok"]:
                return (f"Sir, I could not refresh that document: "
                        f"{_brief(result.get('error'), 160)}")
            note = result.get("note") or ""
            return (f"Sir, refreshed {_brief(Path(path).name, 80)} into "
                    f"{result['chunks']} chunk(s)" +
                    (f"; {_brief(note, 90)}" if note else "") + ".")

        if action in ("graph", "network", "map"):
            data = second_brain.graph()
            lines = [f"[{n['kind']}] {n['label']}" for n in data["nodes"]]
            _panel(player, "SECOND BRAIN — GRAPH", "\n".join(lines))
            suffix = " (showing the first 24)" if data["truncated"] else ""
            return (f"Sir, the knowledge graph has {data['documents']} document "
                    f"node(s) and {len(data['edges'])} link(s){suffix}.")

        if action in ("status", "info", "where"):
            info = second_brain.status()
            line = (f"Folder: {info['folder'] or '(not set)'}. "
                    f"{info['indexed_files']} file(s), "
                    f"{info['indexed_chunks']} chunk(s) indexed")
            if info["index_size"]:
                line += f", index {info['index_size']} bytes"
            if info["index_timestamp"]:
                line += f" at {info['index_timestamp']}"
            emb = info.get("embeddings") or {}
            detail = (line + f"\nEmbeddings: {emb.get('backend', 'unknown')} "
                             f"({info.get('vectors', 0)} vector(s)).\n"
                             f"Search modes: {', '.join(info.get('search_modes', []))}.\n"
                             f"{emb.get('note', '')}")
            _panel(player, "SECOND BRAIN", detail)
            return f"Sir, {line}."

        return f"Sir, unknown second-brain action '{_brief(action, 40)}'."
    except Exception as exc:
        print(f"[second_brain] failed: {type(exc).__name__}: {exc}")
        return "Sir, my second brain could not complete that; nothing was changed."
