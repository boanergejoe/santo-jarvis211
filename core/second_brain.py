"""A small, local, lexical "second brain" over a folder the user chooses.

No embeddings, no vector store, no network and no Qt: the index is a JSON list
of text chunks on disk, and search is a TF-IDF-ish score over regex tokens.
Only ``core.gemini`` is allowed to turn the best excerpts into prose, and even
that is optional — if it cannot answer, the excerpts are returned as they are.

Everything this module writes goes to ``INDEX_PATH`` (atomically, with
``os.replace``) or through ``memory.config_manager``. It is safe to import and
call from a worker thread.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from core import gemini
from memory import config_manager

# Kept at module level on purpose: tests point it at a temporary directory.
INDEX_PATH = Path("memory/second_brain_index.json")

NS = "second_brain"
DEFAULT_EXTENSIONS = ".txt,.md,.rst,.json,.py,.csv"
DEFAULTS = {
    "folder": "",
    "extensions": DEFAULT_EXTENSIONS,
    "max_file_kb": 512,
    "chunk_chars": 1200,
    "max_chunks": 4000,
    "include_hidden": False,
}

# Unicode-aware words; punctuation and underscores are separators, but an
# internal apostrophe or hyphen keeps a token together ("mother-in-law").
_TOKEN_RE = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*", re.UNICODE)
_PATH_RE = re.compile(r"[^\W_]+", re.UNICODE)

_EXCERPT_CHARS = 900
_PROMPT_CHARS = 6000
_ANSWER_CHARS = 600


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _index_path() -> Path:
    """The index file, with a relative INDEX_PATH anchored to the app root."""
    path = Path(INDEX_PATH)
    if not path.is_absolute():
        base = Path(getattr(config_manager, "BASE_DIR",
                            Path(__file__).resolve().parent.parent))
        path = base / path
    return path


def _int(value, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _flag(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _extensions(value) -> set[str]:
    if isinstance(value, (list, tuple, set)):
        value = ",".join(str(x) for x in value)
    parts = re.split(r"[,;\s]+", str(value or "").strip())
    found = set()
    for part in parts:
        part = part.strip().lower()
        if not part:
            continue
        if not part.startswith("."):
            part = "." + part
        found.add(part)
    return found or {x.strip().lower() for x in DEFAULT_EXTENSIONS.split(",")}


def _config() -> dict:
    """Stored settings, with working defaults for every missing or bad value."""
    try:
        raw = dict(config_manager.get_plugin_config(NS) or {})
    except Exception as exc:
        print(f"[second_brain] could not read config: {exc}")
        raw = {}
    for key, default in DEFAULTS.items():
        if raw.get(key) is None:
            try:
                raw[key] = config_manager.get_plugin_setting(NS, key, None)
            except Exception:
                raw[key] = None
    return {
        "folder": str(raw.get("folder") or ""),
        "extensions": _extensions(raw.get("extensions", DEFAULT_EXTENSIONS)),
        "max_file_kb": _int(raw.get("max_file_kb"), 512, 1, 100000),
        "chunk_chars": _int(raw.get("chunk_chars"), 1200, 64, 20000),
        "max_chunks": _int(raw.get("max_chunks"), 4000, 1, 100000),
        "include_hidden": _flag(raw.get("include_hidden", False)),
    }


def set_folder(path) -> str:
    """Validate and remember the knowledge folder. Raises on a bad path."""
    text = str(path or "").strip().strip('"').strip("'").strip()
    if not text:
        raise ValueError("no knowledge folder was given")
    folder = Path(text).expanduser().resolve()
    if not folder.is_dir():
        raise NotADirectoryError(f"not an existing folder: {folder}")
    config_manager.save_plugin_config(NS, {"folder": str(folder)})
    return str(folder)


def _folder(cfg: dict) -> Path | None:
    value = str(cfg.get("folder") or "").strip()
    if not value:
        return None
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(getattr(config_manager, "BASE_DIR",
                            Path(__file__).resolve().parent.parent)) / path
    try:
        path = path.resolve()
    except OSError:
        return None
    return path if path.is_dir() else None


def _chunks(text: str, size: int) -> list[str]:
    """Chunks of `size` characters, each overlapping the last by about 10%."""
    size = max(64, int(size))
    overlap = max(1, int(round(size * 0.1)))
    step = size - overlap
    out = []
    start = 0
    while start < len(text):
        piece = text[start:start + size]
        if piece.strip():
            out.append(piece)
        if start + size >= len(text):
            break
        start += step
    return out


def _title(path: Path, text: str) -> str:
    for line in text.splitlines()[:12]:
        line = line.strip().lstrip("#").strip(" -*\t")
        if len(line) > 2:
            return line[:100]
    return (path.stem or path.name)[:100]


def _write_index(records: list[dict]) -> None:
    target = _index_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".",
                               suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(records, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def index_folder() -> dict:
    """Rebuild the lexical index. Returns counts, never document content."""
    cfg = _config()
    folder = _folder(cfg)
    created = _now()
    stats = {
        "folder": str(folder) if folder else cfg["folder"],
        "files": 0,
        "indexed_files": 0,
        "chunks": 0,
        "indexed_chunks": 0,
        "skipped": 0,
        "capped": False,
        "ok": False,
        "indexed_at": created,
    }
    if folder is None:
        stats["error"] = "no valid knowledge folder is configured"
        return stats

    target = _index_path()
    extensions = cfg["extensions"]
    max_bytes = cfg["max_file_kb"] * 1024
    include_hidden = bool(cfg["include_hidden"])
    paths: list[Path] = []

    try:
        for root, dirs, names in os.walk(folder, topdown=True, followlinks=False):
            if not include_hidden:
                dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in names:
                if not include_hidden and name.startswith("."):
                    continue
                path = Path(root) / name
                if path.suffix.lower() not in extensions:
                    continue
                try:
                    if path.resolve() == target.resolve():
                        continue  # never index our own index
                except OSError:
                    pass
                paths.append(path)
    except Exception as exc:
        stats["error"] = f"could not walk the folder: {exc}"
        return stats

    paths.sort(key=lambda p: str(p).lower())
    records: list[dict] = []
    files: set[str] = set()
    maximum = cfg["max_chunks"]

    for path in paths:
        if len(records) >= maximum:
            stats["capped"] = True
            break
        try:
            if path.stat().st_size > max_bytes:
                stats["skipped"] += 1
                continue
            data = path.read_bytes()
            if not data or b"\x00" in data:
                stats["skipped"] += 1
                continue
            text = data.decode("utf-8", errors="replace")
            if not text.strip():
                stats["skipped"] += 1
                continue
            pieces = _chunks(text, cfg["chunk_chars"])
            if not pieces:
                stats["skipped"] += 1
                continue
            digest = hashlib.sha256(data).hexdigest()
            title = _title(path, text)
            for index, piece in enumerate(pieces):
                if len(records) >= maximum:
                    stats["capped"] = True
                    break
                records.append({
                    "path": str(path),
                    "title": title,
                    "chunk_index": index,
                    "text": piece,
                    "sha256": digest,
                    "indexed_at": created,
                })
            files.add(str(path))
        except Exception as exc:
            print(f"[second_brain] skipped {path.name}: {exc}")
            stats["skipped"] += 1

    try:
        _write_index(records)
    except Exception as exc:
        stats["error"] = f"could not write the index: {exc}"
        return stats

    stats.update(ok=True, files=len(files), indexed_files=len(files),
                 chunks=len(records), indexed_chunks=len(records))
    return stats


def _load_index() -> list[dict]:
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("records")
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, dict)]


def search(query: str, limit: int = 6) -> list[dict]:
    """Rank indexed chunks lexically. Title and path hits count for more."""
    tokens = list(dict.fromkeys(_TOKEN_RE.findall(str(query or "").lower())))
    if not tokens:
        return []
    rows = _load_index()
    if not rows:
        return []

    fields = []
    document_frequency: Counter = Counter()
    for row in rows:
        body = Counter(_TOKEN_RE.findall(str(row.get("text") or "").lower()))
        title = Counter(_TOKEN_RE.findall(str(row.get("title") or "").lower()))
        path = Counter(_PATH_RE.findall(str(row.get("path") or "").lower()))
        fields.append((body, title, path))
        for token in set(body) | set(title) | set(path):
            document_frequency[token] += 1

    total = len(rows)
    idf = {t: math.log(1.0 + total / (1.0 + document_frequency.get(t, 0)))
           for t in tokens}
    scored = []
    for row, (body, title, path) in zip(rows, fields):
        score = 0.0
        for token in tokens:
            parts = 0.0
            if body.get(token):
                parts += 1.0 + math.log(body[token])
            if title.get(token):
                parts += 5.0 * (1.0 + math.log(title[token]))
            if path.get(token):
                parts += 2.0 * (1.0 + math.log(path[token]))
            score += idf[token] * parts
        if score > 0:
            scored.append((score, row))
    scored.sort(key=lambda pair: -pair[0])

    try:
        amount = max(1, min(50, int(limit)))
    except (TypeError, ValueError):
        amount = 6

    results = []
    for score, row in scored[:amount]:
        text = " ".join(str(row.get("text") or "").split())
        if len(text) > _EXCERPT_CHARS:
            text = text[:_EXCERPT_CHARS - 1].rstrip() + "…"
        results.append({
            "score": round(score, 4),
            "path": str(row.get("path") or ""),
            "title": str(row.get("title") or ""),
            "text": text,
        })
    return results


def _excerpts_only(hits: list[dict]) -> str:
    """The honest fallback: the source text, with no invented conclusion."""
    parts = []
    budget = 450
    for hit in hits[:3]:
        snippet = f"{Path(hit['path']).name}: {hit['text'][:200]}"
        parts.append(snippet)
        budget -= len(snippet)
        if budget <= 0:
            break
    return "Sir, I could not get a model answer. Excerpts only: " + " | ".join(parts)[:450]


def ask(query: str) -> str:
    """Answer from local excerpts only, falling back to the excerpts themselves."""
    question = " ".join(str(query or "").split())[:400]
    hits = search(question, limit=6)
    if not hits:
        return "Sir, I do not know — my second brain has no indexed excerpt for that."

    header = (
        "Answer the question using ONLY the excerpts below.\n"
        "Use only these excerpts and say you do not know if they do not answer.\n"
        "Do not use any other knowledge. Keep the answer under 120 words "
        "and name the file when you can.\n\n"
        f"Question: {question}\n\nExcerpts:\n"
    )
    blocks = []
    for number, hit in enumerate(hits, 1):
        block = (f"[{number}] {hit['path']} — {hit['title']}\n"
                 f"{hit['text'][:600]}\n")
        if len(header) + sum(len(b) for b in blocks) + len(block) > _PROMPT_CHARS:
            break
        blocks.append(block)
    prompt = (header + "\n".join(blocks))[:_PROMPT_CHARS]

    answer = None
    try:
        answer = gemini.text(prompt, tier=gemini.FAST)
    except Exception as exc:
        print(f"[second_brain] model answer failed: {type(exc).__name__}: {exc}")

    if isinstance(answer, str) and answer.strip():
        return " ".join(answer.split())[:_ANSWER_CHARS]
    return _excerpts_only(hits)


def status() -> dict:
    """Counts, size and timestamp only — never any document text."""
    cfg = _config()
    folder = _folder(cfg)
    target = _index_path()
    rows = _load_index()
    paths = {str(row.get("path") or "") for row in rows}
    result = {
        "folder": str(folder) if folder else cfg["folder"],
        "index_path": str(target),
        "configured": folder is not None,
        "exists": target.exists(),
        "indexed_files": len(paths),
        "indexed_chunks": len(rows),
        "files": len(paths),
        "chunks": len(rows),
        "index_size": 0,
        "index_timestamp": "",
        "timestamp": "",
    }
    try:
        stat = target.stat()
        result["index_size"] = stat.st_size
        stamp = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")
        result["index_timestamp"] = stamp
        result["timestamp"] = stamp
    except OSError:
        pass
    if rows:
        result["indexed_at"] = str(rows[-1].get("indexed_at") or "")
    return result
