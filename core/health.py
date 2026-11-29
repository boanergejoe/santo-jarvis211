"""core/health.py — one honest health snapshot for the whole environment.

WHY THIS EXISTS
    Real signals already existed in separate places: psutil readings, task
    states, event-bus dead letters, Ollama reachability, the guardian's stop
    flag. Nothing assembled them, so "the assistant is connected" was read as
    "the machine and every service are healthy", and a failed subsystem stayed
    invisible until a tool failed.

    This module assembles those signals WITHOUT starting a thread, a widget or a
    network call of its own. Every check is bounded and fails to ``unknown`` —
    an unavailable sensor is never reported as a good value, and a check that
    raises is never reported as a pass.

RECOVERY
    ``run_recovery`` only calls callbacks that a trusted caller registered in
    this process. It is a direct API, not a tool parameter. The voice plugin
    parks each call behind ``core.confirm`` so no model can restart a service
    or clear a stop by writing a word into an argument.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from core import event_bus, guardian, outcome

BASE_DIR = Path(__file__).resolve().parents[1]
STATUS = ("healthy", "degraded", "failed", "unknown", "stopped")

_LOCK = threading.RLock()
_task_engine = None
_orchestrator = None
_ollama_status = None
_recoveries: dict[str, dict] = {}


def bind_task_engine(engine) -> None:
    """Inject the existing engine; no import, no second instance."""
    global _task_engine
    with _LOCK:
        _task_engine = engine


def bind_orchestrator(executive) -> None:
    global _orchestrator
    with _LOCK:
        _orchestrator = executive


def bind_ollama_status(fn: Callable[[], dict]) -> None:
    """Inject a status function, so tests never need a local service."""
    global _ollama_status
    with _LOCK:
        _ollama_status = fn


def register_recovery(name: str, label: str, fn: Callable[[], str]) -> None:
    """Register a safe, user-triggerable recovery action."""
    with _LOCK:
        _recoveries[str(name)[:40]] = {"label": str(label)[:120], "run": fn}


def recovery_actions() -> list[dict]:
    with _LOCK:
        return [{"name": name, "label": entry["label"],
                 "requires_confirmation": True}
                for name, entry in sorted(_recoveries.items())]


def run_recovery(name: str) -> str:
    """Run one registered recovery. Never raises; truthful about the result."""
    with _LOCK:
        entry = _recoveries.get(str(name or "")[:40])
    if entry is None:
        return outcome.failed("recovery", "no such registered recovery action")
    try:
        text = str(entry["run"]() or "").strip()
    except Exception as e:
        return outcome.failed("recovery", f"{type(e).__name__}: {e}", action=name)
    # A callback that returns a confirmation sentence did NOT perform anything.
    if "CONFIRMATION_PENDING" in text:
        return text
    return outcome.done("recovery", action=name, result=text[:200] or "completed")


def _check(name: str, status: str, detail: str, **facts) -> dict:
    return {"name": name, "status": status if status in STATUS else "unknown",
            "detail": " ".join(str(detail or "").split())[:240],
            "facts": facts, "observed": status not in ("unknown",)}


def _system_check() -> dict:
    try:
        import psutil
        cpu = round(float(psutil.cpu_percent(interval=None)), 1)
        ram = round(float(psutil.virtual_memory().percent), 1)
        disk = round(float(psutil.disk_usage(str(BASE_DIR)).percent), 1)
    except Exception as e:
        return _check("system", "unknown", f"metrics unavailable: {type(e).__name__}")
    worst = max(cpu, ram, disk)
    status = "degraded" if worst >= 90 else "healthy"
    return _check("system", status,
                  f"cpu {cpu}% ram {ram}% disk {disk}%",
                  cpu_percent=cpu, ram_percent=ram, disk_percent=disk)


def _model_check() -> dict:
    fn = _ollama_status
    if fn is None:
        try:
            from core import ollama
            fn = ollama.status
        except Exception as e:
            return _check("local_model", "unknown", f"cannot load Ollama status: {e}")
    try:
        data = dict(fn() or {})
    except Exception as e:
        return _check("local_model", "unknown", f"status call failed: {type(e).__name__}")
    reachable = data.get("reachable")
    if not isinstance(reachable, bool):
        return _check("local_model", "unknown", "reachability was not observed")
    status = "healthy" if reachable else "degraded"
    return _check("local_model", status,
                  "local model service reachable" if reachable
                  else str(data.get("error") or "local model service not reachable"),
                  reachable=reachable, local_only=bool(data.get("local_only", True)),
                  models=data.get("models"), loaded=data.get("loaded"))


def _task_check() -> dict:
    engine = _task_engine
    if engine is None:
        return _check("tasks", "unknown", "no task engine bound to this process")
    try:
        rows = engine.list(100)
    except Exception as e:
        return _check("tasks", "unknown", f"task store failed: {type(e).__name__}")
    counts: dict[str, int] = {}
    for row in rows:
        key = str(row.get("status") or "unknown")
        counts[key] = counts.get(key, 0) + 1
    active = sum(counts.get(k, 0) for k in ("queued", "scheduled", "running", "waiting_quota"))
    failed = counts.get("failed", 0)
    status = "degraded" if failed else "healthy"
    return _check("tasks", status, f"{active} active, {failed} failed",
                  active=active, failed=failed, total=len(rows))


def _agent_check() -> dict:
    executive = _orchestrator
    if executive is None:
        return _check("agents", "unknown", "no orchestrator bound to this process")
    try:
        missions = executive.list(100)
    except Exception as e:
        return _check("agents", "unknown", f"mission store failed: {type(e).__name__}")
    running = sum(1 for m in missions if m.get("status") == "running")
    return _check("agents", "healthy", f"{running} mission(s) running",
                  running=running, total=len(missions))


def _events_check() -> dict:
    try:
        data = dict(event_bus.status() or {})
    except Exception as e:
        return _check("events", "unknown", f"event bus failed: {type(e).__name__}")
    dead = int(data.get("dead_letters") or 0)
    status = "degraded" if dead else ("healthy" if data.get("enabled") else "stopped")
    return _check("events", status, f"{dead} undelivered event(s)",
                  enabled=bool(data.get("enabled")), dead_letters=dead)


def _guardian_check() -> dict:
    try:
        data = dict(guardian.status() or {})
    except Exception as e:
        return _check("guardian", "unknown", f"guardian status failed: {type(e).__name__}")
    engaged = bool(data.get("engaged"))
    return _check("guardian", "stopped" if engaged else "healthy",
                  data.get("reason") if engaged else "baseline rules active",
                  engaged=engaged, rules=int(data.get("baseline_rules") or 0))


def _memory_check() -> dict:
    try:
        from core import memory_graph
        data = dict(memory_graph.stats() or {})
    except Exception as e:
        return _check("memory", "unknown", f"memory graph failed: {type(e).__name__}")
    return _check("memory", "healthy", "personal memory store readable",
                  entities=int(data.get("entities") or 0),
                  relations=int(data.get("relations") or 0))


def _storage_check() -> dict:
    path = BASE_DIR / "memory"
    try:
        path.mkdir(parents=True, exist_ok=True)
        ok = os.access(str(path), os.W_OK)
    except Exception as e:
        return _check("storage", "unknown", f"storage check failed: {type(e).__name__}")
    return _check("storage", "healthy" if ok else "degraded",
                  "local data directory writable" if ok else "local data directory is read-only",
                  writable=bool(ok))


def snapshot() -> dict:
    """One bounded snapshot. Every unknown stays visible as unknown."""
    checks = [_system_check(), _model_check(), _task_check(), _agent_check(),
              _events_check(), _guardian_check(), _memory_check(), _storage_check()]
    statuses = [c["status"] for c in checks]
    if "stopped" in statuses and guardian.engaged():
        overall = "stopped"
    elif "failed" in statuses:
        overall = "unhealthy"
    elif "degraded" in statuses:
        overall = "degraded"
    elif "unknown" in statuses:
        overall = "partial"
    else:
        overall = "healthy"
    return {
        "ts": time.time(),
        "overall": overall,
        "checks": checks,
        "recovery_actions": [a["name"] for a in recovery_actions()],
        "note": "Unknown capabilities are never reported as true.",
    }


def summary(snap: dict | None = None) -> str:
    """One sentence of facts, safe to hand to a model or show on a panel."""
    snap = snap or snapshot()
    rows = []
    for check in snap.get("checks") or []:
        if check.get("status") != "healthy":
            rows.append(f"{check.get('name')}={check.get('status')}")
    detail = " ".join(rows) or "all observed checks healthy"
    return (f"overall={snap.get('overall')} action=system_health "
            f"{detail} checked={len(snap.get('checks') or [])}")


def status_line() -> str:
    """Outcome vocabulary: no 'done' when anything is unknown or degraded."""
    snap = snapshot()
    if snap["overall"] == "healthy":
        return outcome.done("system_health", checks=len(snap["checks"]))
    return outcome.unverified("system_health", summary(snap), overall=snap["overall"])
