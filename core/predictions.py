"""core/predictions.py — grounded, local suggestions from facts the user stored.

WHY THIS IS NOT A FORTUNE TELLER
    ``actions/proactive.py`` already asks a model whether to speak a check-in,
    and ``actions/background_monitor.py`` already checks one topic a day. Neither
    keeps a structured, inspectable suggestion, and neither can say WHY it
    suggested something. This module derives a small number of suggestions from
    values the user actually stored, with the source text quoted back.

    There is no learned schedule, no silent observation, no model call and no
    network. A suggestion is ``low`` confidence by default, can be dismissed,
    and is never treated as a fact or an instruction to act. High-impact steps
    remain in the live assistant's confirmation-gated tool path.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from pathlib import Path

from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
PATH = BASE_DIR / "memory" / "predictions.json"
MAX_SUGGESTIONS = 30
_DEADLINE_WORDS = ("deadline", "due", "finish", "launch", "ship", "submit",
                   "review", "complete", "hand in")
_MONITOR_AGE = 24 * 3600
_LOCK = threading.RLock()
_CATEGORIES = ("wishes", "projects", "notes", "preferences")


def set_path(path: Path | str) -> None:
    global PATH
    with _LOCK:
        PATH = Path(path)


def _load() -> dict:
    data = read_json(PATH, None)
    if not isinstance(data, dict) or not isinstance(data.get("suggestions"), list):
        return {"version": 1, "updated": 0.0, "suggestions": []}
    return data


def _save(doc: dict) -> None:
    doc["updated"] = time.time()
    write_json(PATH, doc)


def _clean(value, cap: int = 240) -> str:
    return " ".join(str(value or "").split())[:cap]


def _sid(kind: str, subject: str) -> str:
    digest = hashlib.sha1(f"{kind}:{subject}".encode("utf-8")).hexdigest()[:10]
    return f"p{digest}"


def _memory_rows(memory: dict) -> list[tuple[str, str]]:
    """Return (category, value) for facts that were really stored."""
    out = []
    if not isinstance(memory, dict):
        return out
    for category in _CATEGORIES:
        bucket = memory.get(category)
        if not isinstance(bucket, dict):
            continue
        for key, entry in bucket.items():
            value = entry.get("value") if isinstance(entry, dict) else entry
            text = _clean(value, 320)
            if text:
                out.append((category, text))
    return out


def derive(memory: dict | None = None, now: float | None = None) -> list[dict]:
    """Derive grounded suggestions. Never fabricates a date, task or intent."""
    if memory is None:
        try:
            from memory import memory_manager
            memory = memory_manager.load_memory()
        except Exception:
            memory = {}
    now = float(now or time.time())
    out: list[dict] = []

    for category, text in _memory_rows(memory):
        lower = text.lower()
        if any(word in lower for word in _DEADLINE_WORDS):
            out.append({
                "id": _sid("deadline", text), "kind": "deadline",
                "title": "A stored item mentions a time commitment",
                "reason": f"{category}: {text[:240]}",
                "confidence": "low", "created": now, "status": "new",
                "action_hint": "Ask the user whether they want a check-in; do not schedule anything silently.",
            })

    monitors = memory.get("monitors") if isinstance(memory, dict) else None
    if isinstance(monitors, dict):
        for topic, entry in monitors.items():
            last = entry.get("last_check") if isinstance(entry, dict) else None
            age = None
            if isinstance(last, (int, float)):
                age = now - float(last)
            if age is None or age >= _MONITOR_AGE:
                out.append({
                    "id": _sid("monitor", str(topic)), "kind": "monitor",
                    "title": f"Check the '{_clean(topic, 60)}' topic",
                    "reason": "A stored monitor has no recent check recorded.",
                    "confidence": "low", "created": now, "status": "new",
                    "action_hint": "Offer to run the existing monitor; do not fetch anything unasked.",
                })
    return out[:MAX_SUGGESTIONS]


def evaluate(memory: dict | None = None) -> dict:
    """Merge newly derived suggestions with decisions the user already made."""
    with _LOCK:
        doc = _load()
        existing = {row.get("id"): row for row in doc["suggestions"] if isinstance(row, dict)}
        fresh = derive(memory)
        merged = []
        seen = set()
        for row in fresh:
            sid = row.get("id")
            if sid in seen:
                continue
            seen.add(sid)
            old = existing.get(sid) or {}
            if old.get("status") in ("dismissed", "accepted"):
                row = {**row, "status": old["status"],
                       "decided_at": old.get("decided_at", 0)}
            merged.append(row)
        doc["suggestions"] = merged[:MAX_SUGGESTIONS]
        _save(doc)
        return snapshot(doc)


def snapshot(doc: dict | None = None) -> dict:
    doc = doc or _load()
    rows = [dict(row) for row in doc.get("suggestions") or [] if isinstance(row, dict)]
    counts: dict[str, int] = {}
    for row in rows:
        key = str(row.get("status") or "new")
        counts[key] = counts.get(key, 0) + 1
    return {"suggestions": rows, "counts": counts, "updated": doc.get("updated", 0),
            "note": "Suggestions are grounded in stored values and are never facts or commands."}


def decide(sid: str, status: str) -> bool:
    """Mark one suggestion dismissed or accepted. Performs no action."""
    if status not in ("dismissed", "accepted"):
        return False
    with _LOCK:
        doc = _load()
        found = False
        for row in doc["suggestions"]:
            if isinstance(row, dict) and row.get("id") == str(sid or ""):
                row["status"] = status
                row["decided_at"] = time.time()
                found = True
        if found:
            _save(doc)
    return found


def dismiss(sid: str) -> bool:
    return decide(sid, "dismissed")


def accept(sid: str) -> bool:
    return decide(sid, "accepted")


def status_line() -> str:
    data = snapshot()
    return ("action=predictions suggestions=" + str(len(data["suggestions"]))
            + " new=" + str(data["counts"].get("new", 0))
            + " source=stored_facts transport=none")
