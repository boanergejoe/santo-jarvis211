"""core/creative_studio.py — supervised drafts, honest about what can be made.

WHY THIS IS A STUDIO, NOT A GENERATOR
    The app can write text through ``core.gemini`` and can delegate writing/design
    roles to the existing task engine. It CANNOT generate images, video or music:
    no image provider exists and the creative agent says so explicitly. TTS is
    only real when the user has configured a service. This module keeps a bounded
    record of briefs, drafts and reviews, and marks every medium with what is
    actually available instead of implying a generator that is not there.

REUSE
    ``core.gemini`` for text, ``core.agents.orchestrator`` for long drafting via
    the existing TaskEngine, ``core.tasks.store`` for atomic JSON. No Qt, no
    second model router, no new dependency.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = BASE_DIR / "memory" / "creative_studio"
PATH = ROOT / "briefs.json"
MAX_BRIEFS = 100
_LOCK = threading.RLock()

MEDIA: dict[str, dict] = {
    "text": {"available": True, "provider": "core.gemini",
             "note": "Text drafting through the configured provider ladder."},
    "image": {"available": False, "provider": "none",
              "note": "No image-generation provider is installed."},
    "audio": {"available": False, "provider": "user_service_required",
              "note": "TTS needs a user-owned VoiceStudio or configured provider."},
    "video": {"available": False, "provider": "none",
              "note": "No video-generation provider is installed."},
    "music": {"available": False, "provider": "none",
              "note": "No music-generation provider is installed."},
}


def set_root(root: Path | str) -> None:
    global ROOT, PATH
    with _LOCK:
        ROOT = Path(root)
        PATH = ROOT / "briefs.json"
        ROOT.mkdir(parents=True, exist_ok=True)


def _load() -> dict:
    data = read_json(PATH, None)
    if not isinstance(data, dict) or not isinstance(data.get("briefs"), list):
        return {"version": 1, "updated": 0.0, "briefs": []}
    return data


def _save(doc: dict) -> None:
    doc["updated"] = time.time()
    write_json(PATH, doc)


def _clean(value, cap: int = 2000) -> str:
    return " ".join(str(value or "").split())[:cap]


def capabilities() -> dict:
    return {name: dict(spec) for name, spec in MEDIA.items()}


def create(title: str, medium: str = "text", request: str = "", roles=None) -> dict:
    """Open a brief. An unsupported medium stays unavailable, not 'pending'."""
    medium = _clean(medium, 20).lower() or "text"
    spec = MEDIA.get(medium)
    row = {
        "id": "brief" + str(int(time.time() * 1000))[-10:],
        "created": time.time(), "updated": time.time(),
        "title": _clean(title, 120) or "Untitled brief",
        "medium": medium,
        "available": bool(spec and spec["available"]),
        "provider": (spec or {}).get("provider", "none"),
        "note": (spec or {}).get("note", "unknown medium"),
        "request": _clean(request),
        "roles": [str(r) for r in (roles or []) if str(r)][:4],
        "status": "open" if spec and spec["available"] else "unavailable",
        "drafts": [], "reviews": [],
    }
    with _LOCK:
        doc = _load()
        doc["briefs"] = [row] + doc["briefs"][:MAX_BRIEFS - 1]
        _save(doc)
    return dict(row)


def get(bid: str) -> dict | None:
    with _LOCK:
        row = next((b for b in _load()["briefs"] if b.get("id") == str(bid or "")), None)
    return dict(row) if row else None


def list_briefs(limit: int = 20) -> list[dict]:
    with _LOCK:
        rows = _load()["briefs"]
    return [dict(row) for row in
            sorted(rows, key=lambda r: r.get("created", 0), reverse=True)[:limit]]


def draft(bid: str, text: str, source: str = "core.gemini") -> dict:
    """Attach a real, bounded draft. An empty model result is not stored as done."""
    body = _clean(text)
    if not body:
        return {"ok": False, "reason": "no draft text was supplied"}
    with _LOCK:
        doc = _load()
        row = next((b for b in doc["briefs"] if b.get("id") == str(bid or "")), None)
        if row is None:
            return {"ok": False, "reason": "no such brief"}
        if not row.get("available"):
            return {"ok": False, "reason": "this medium has no generator",
                    "note": row.get("note", "")}
        row["drafts"].append({"at": time.time(), "text": body,
                              "source": _clean(source, 60), "chars": len(body)})
        row["drafts"] = row["drafts"][-10:]
        row["status"] = "drafted"
        row["updated"] = time.time()
        _save(doc)
        return {"ok": True, "id": row["id"], "drafts": len(row["drafts"]), "chars": len(body)}


def review(bid: str, note: str) -> bool:
    with _LOCK:
        doc = _load()
        row = next((b for b in doc["briefs"] if b.get("id") == str(bid or "")), None)
        if row is None:
            return False
        row["reviews"].append({"at": time.time(), "note": _clean(note, 600)})
        row["reviews"] = row["reviews"][-10:]
        row["updated"] = time.time()
        _save(doc)
    return True


def status() -> dict:
    rows = list_briefs(MAX_BRIEFS)
    counts: dict[str, int] = {}
    for row in rows:
        key = str(row.get("status") or "unknown")
        counts[key] = counts.get(key, 0) + 1
    return {"briefs": len(rows), "by_status": counts, "media": capabilities(),
            "note": ("Only text drafting is available. Image, video, music and "
                     "unconfigured audio are declared, not implemented.")}


def status_line() -> str:
    data = status()
    return (f"action=creative_studio briefs={data['briefs']} "
            f"text=available image=unavailable video=unavailable music=unavailable")
