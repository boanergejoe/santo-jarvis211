"""core/adaptive_models.py — feedback-ranked suggestions over the EXISTING router.

WHY THIS DOES NOT ROUTE ANYTHING
    ``core.router`` is the one router: it gates hard capabilities (unknown is
    never True) and decides the provider ladder. This module only records
    EXPLICIT user feedback and reorders candidates that the router already
    declared capable. It never flips ``capable``, never bypasses
    ``router.plan`` / ``config_for``, never changes a stored user default and
    never silently observes a conversation.

REUSE
    ``core.router.plan`` for the candidate list, ``core.tasks.store`` atomic
    JSON, ``core.outcome`` for speech. No Qt, no model call, no new dependency.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
PATH = BASE_DIR / "memory" / "adaptive_models.json"
MIN_SAMPLES = 2
_LOCK = threading.RLock()


def set_path(path: Path | str) -> None:
    global PATH
    with _LOCK:
        PATH = Path(path)


def _load() -> dict:
    data = read_json(PATH, None)
    if not isinstance(data, dict) or not isinstance(data.get("feedback"), dict):
        return {"version": 1, "updated": 0.0, "feedback": {}}
    return data


def _save(doc: dict) -> None:
    doc["updated"] = time.time()
    write_json(PATH, doc)


def _key(provider: str, model: str) -> str:
    return f"{str(provider or '').strip()}::{str(model or '').strip()}"[:200]


def record(task: str, provider: str, model: str, ok: bool) -> dict:
    """Record explicit feedback for one candidate. Telemetry is never automatic."""
    from core import router
    task = router.normalise_task(task)
    provider, model = str(provider or "").strip(), str(model or "").strip()
    if not provider or not model:
        return {"ok": False, "reason": "provider and model are required"}
    with _LOCK:
        doc = _load()
        tasks = doc["feedback"]
        bucket = tasks.setdefault(task, {})
        row = bucket.setdefault(_key(provider, model),
                                {"ok": 0, "failed": 0, "last": 0.0})
        row["ok" if ok else "failed"] = int(row.get("ok" if ok else "failed", 0)) + 1
        row["last"] = time.time()
        _save(doc)
    return {"ok": True, "task": task, "provider": provider, "model": model,
            "verdict": "worked" if ok else "did_not_work"}


def _score(row: dict) -> tuple:
    good, bad = int(row.get("ok", 0)), int(row.get("failed", 0))
    total = good + bad
    if total < MIN_SAMPLES:
        return (-1, 0.0, -row.get("last", 0))
    return (1, good / total, row.get("last", 0))


def preference(task: str, candidates=None) -> dict | None:
    """Rank ONLY router-capable candidates using explicit feedback.

    A candidate with fewer than ``MIN_SAMPLES`` reports cannot win. Ties keep
    the router's own order. The result is a suggestion, not a routing decision.
    """
    from core import router
    task = router.normalise_task(task)
    rows = candidates if candidates is not None else router.plan(task)
    usable = []
    with _LOCK:
        bucket = _load()["feedback"].get(task, {})
    for item in rows or []:
        data = item.as_dict() if hasattr(item, "as_dict") else dict(item)
        if not data.get("capable"):
            continue
        feedback = bucket.get(_key(data.get("provider"), data.get("model"))) or {}
        usable.append((_score(feedback), data, dict(feedback)))
    if not usable:
        return None
    usable.sort(key=lambda entry: entry[0], reverse=True)
    score, candidate, feedback = usable[0]
    if score[0] < 0:
        return None
    return {"task": task, "provider": candidate["provider"],
            "model": candidate["model"], "source": candidate.get("source", "router"),
            "ok": int(feedback.get("ok", 0)), "failed": int(feedback.get("failed", 0)),
            "reason": "ranked by explicit user feedback among router-capable candidates",
            "note": "Suggestion only. The router still makes the actual choice."}


def suggest(task: str) -> dict:
    from core import router
    task = router.normalise_task(task)
    plan = router.plan(task)
    ranked = preference(task, plan)
    if ranked is None:
        fallback = next((c.as_dict() for c in plan if c.capable), None)
        return {"task": task, "suggestion": fallback,
                "reason": ("no candidate has enough explicit feedback; "
                           "the router's own first capable candidate is shown"),
                "applied": False}
    return {"task": task, "suggestion": ranked, "reason": ranked["reason"],
            "applied": False}


def status() -> dict:
    doc = _load()
    tasks = doc["feedback"]
    counts = {task: len(bucket) for task, bucket in tasks.items() if isinstance(bucket, dict)}
    return {"tasks": counts, "min_samples": MIN_SAMPLES,
            "note": ("Explicit feedback only. Capability gating and provider choice "
                     "remain with core.router.")}


def status_line() -> str:
    data = status()
    return (f"action=adaptive_models tasks={len(data['tasks'])} "
            f"min_samples={data['min_samples']} routing=core.router applied=false")
