"""core/dev_studio.py — persistent, governed view over the existing dev agent.

WHY THIS EXISTS
    ``actions/dev_agent`` already does the hard work: it reads the project's own
    rules, plans bounded changes, protects secret and ignored files, backs up
    before writing, checks syntax, runs the project's real test suite with a
    baseline, and publishes live progress to the Qt panel through
    ``player.show_code_job``. What it does not have is a durable record: the job
    lives only in a module variable, so after a restart there is no answer to
    "what did the coding agent last change, and was it checked?".

    This module records bounded snapshots published by dev_agent, exposes a
    Guardian preflight and a test runner wrapper, and never changes a project
    file itself. It is a studio *surface*, not a second coding agent.

HONESTY
    ``run_tests`` returns ``checked=False`` when the runner could not run; it
    never turns a missing result into a pass. Recorded job states are exactly
    what dev_agent published, including "unverified" outcomes.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from core import guardian
from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = BASE_DIR / "memory" / "dev_studio"
INDEX_PATH = ROOT / "jobs.json"
NAMESPACE = "dev_studio"
MAX_JOBS = 100
_SECRET = re.compile(
    r"(?i)\b(token|secret|password|api[_-]?key|authorization)\s*[=:]\s*[^\s,;]+")
_TOKEN_LIKE = re.compile(r"\b(?:sk|pk|ghp|gho)_[A-Za-z0-9_-]{6,}\b")
_LOCK = threading.RLock()


def set_root(root: Path | str) -> None:
    global ROOT, INDEX_PATH
    with _LOCK:
        ROOT = Path(root)
        INDEX_PATH = ROOT / "jobs.json"
        ROOT.mkdir(parents=True, exist_ok=True)


def _clean(value, cap: int = 240) -> str:
    text = " ".join(str(value or "").split())
    text = _SECRET.sub(lambda m: m.group(1) + "=[redacted]", text)
    return _TOKEN_LIKE.sub("[redacted]", text)[:cap]


def _load() -> dict:
    data = read_json(INDEX_PATH, None)
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        return {"version": 1, "updated": time.time(), "jobs": []}
    return data


def _row(snapshot: dict) -> dict:
    snap = snapshot if isinstance(snapshot, dict) else {}
    started = snap.get("started") or time.time()
    return {
        "id": _clean(f"{snap.get('path') or snap.get('folder') or 'project'}:"
                     f"{snap.get('kind') or 'improve'}:{started}", 120),
        "folder": _clean(snap.get("folder"), 120),
        "path": _clean(snap.get("path"), 260),
        "kind": _clean(snap.get("kind") or "improve", 40),
        "status": _clean(snap.get("status") or "unknown", 40),
        "started": started,
        "finished": snap.get("finished"),
        "summary": _clean(snap.get("summary"), 400),
        "model": _clean(snap.get("model"), 80),
        "files_changed": len(snap.get("files") or {}) if isinstance(snap.get("files"), dict) else 0,
        "steps": len(snap.get("steps") or []) if isinstance(snap.get("steps"), list) else 0,
        "result": _clean(snap.get("result"), 2000),
        "recorded": time.time(),
    }


def record(snapshot: dict) -> bool:
    """Record a dev_agent job snapshot. Returns True when state changed.

    Called from dev_agent on each publish. It writes atomically and is safe to
    call from a worker thread. A duplicate progress update is ignored so a job
    with many steps does not rewrite the file on every log line.
    """
    row = _row(snapshot)
    signature = (row["id"], row["status"], row["finished"], row["steps"],
                 row["files_changed"], row["summary"], row["result"])
    with _LOCK:
        doc = _load()
        rows = doc["jobs"]
        existing = next((r for r in rows if r.get("id") == row["id"]), None)
        old_sig = (existing.get("id"), existing.get("status"), existing.get("finished"),
                   existing.get("steps"), existing.get("files_changed"),
                   existing.get("summary"), existing.get("result")) if existing else None
        if old_sig == signature:
            return False
        if existing is not None:
            existing.update(row)
        else:
            rows.insert(0, row)
        doc["jobs"] = rows[:MAX_JOBS]
        _save(doc)
    return True


def _save(doc: dict) -> None:
    doc["updated"] = time.time()
    write_json(INDEX_PATH, doc)


def jobs(limit: int = 20) -> list[dict]:
    with _LOCK:
        rows = _load()["jobs"]
    return [dict(row) for row in
            sorted(rows, key=lambda r: r.get("started") or 0, reverse=True)[:limit]]


def get(key: str) -> dict | None:
    key = str(key or "").lower().strip()
    for row in jobs(MAX_JOBS):
        if key in (str(row.get("id") or "").lower(), str(row.get("folder") or "").lower()):
            return dict(row)
    return None


def preflight(folder: Path | str) -> dict:
    """Guardian decision plus local facts before a coding job starts."""
    path = Path(str(folder or "")).expanduser()
    verdict = guardian.decide("voice", "dev_agent", {"action": "improve"})
    protected = ""
    try:
        from core import code_checks
        protected = code_checks.Protection(path).reason("config/api_keys.json")
    except Exception:
        pass
    return {"folder": str(path), "exists": bool(path.exists()),
            "decision": verdict.decision, "reason": verdict.reason,
            "allowed": verdict.decision != "deny",
            "protected_files_rule": protected or "secret and .gitignore files are excluded by dev_agent",
            "note": "This does not change a file. It reports the authority and local facts."}


def run_tests(folder: Path | str, stack: dict | None = None) -> dict:
    """Run the project's real tests through the existing code_checks helper."""
    path = Path(str(folder or "")).expanduser()
    if not path.exists() or not path.is_dir():
        return {"checked": False, "ok": False, "failed": 1,
                "output": "no such project folder", "folder": str(path)}
    try:
        from core import code_checks
        chosen = stack if isinstance(stack, dict) else code_checks.detect_stack(path)
        result = code_checks.run_tests(path, chosen)
    except Exception as e:
        return {"checked": False, "ok": False, "failed": 1,
                "output": f"{type(e).__name__}: {e}"[:2000], "folder": str(path)}
    if not isinstance(result, dict):
        return {"checked": False, "ok": False, "failed": 1,
                "output": "no test result was returned", "folder": str(path)}
    return {"checked": True, "ok": bool(result.get("ok")),
            "failed": int(result.get("failed") or 0),
            "output": _clean(result.get("output"), 2000), "folder": str(path)}


def status() -> dict:
    rows = jobs(MAX_JOBS)
    counts: dict[str, int] = {}
    for row in rows:
        key = str(row.get("status") or "unknown")
        counts[key] = counts.get(key, 0) + 1
    return {"jobs": len(rows), "by_status": counts, "path": str(INDEX_PATH),
            "emergency_stop": guardian.engaged(),
            "note": "Completed jobs are recorded only when dev_agent published them."}
