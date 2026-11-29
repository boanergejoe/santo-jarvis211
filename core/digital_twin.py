"""core/digital_twin.py — a bounded parameter trace for a Project Lab model.

WHY THIS IS NOT A SIMULATION
    The web has trained people to hear "digital twin" and picture a live physics
    model driven by sensors. Nothing in this app can honestly claim that: the CAD
    in ``core.project_lab`` is deterministic faceted geometry, and
    ``production_ready`` is deliberately False. This module is the small, real
    thing that sits underneath that name: a model's declared parameters bound
    to observed values, with every sample carrying its source and timestamp.

    It never synthesizes a value, never changes geometry from a reading, and
    never calls itself a simulation. A missing source is reported as unknown.

REUSE
    Bindings point at a model saved through ``core.project_lab.save_model``; the
    baseline comes from that model's real ``spec``. Readers are injected by the
    caller (health/console snapshots on the desktop, explicit readings from the
    phone or voice). No Qt, no thread, no model call, no new dependency.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = BASE_DIR / "memory" / "digital_twin"
PATH = ROOT / "twins.json"
MAX_TWINS = 100
MAX_SAMPLES = 200
_LOCK = threading.RLock()
_READERS: dict[str, object] = {}


def set_root(root: Path | str) -> None:
    """Point persistence at another root. Intended for isolated tests."""
    global ROOT, PATH
    with _LOCK:
        ROOT = Path(root)
        PATH = ROOT / "twins.json"
        ROOT.mkdir(parents=True, exist_ok=True)


def register_reader(name: str, reader) -> None:
    """Register a local value reader. Code-level; a tool cannot inject one."""
    key = str(name or "").strip().lower()
    if not key or not callable(reader):
        raise ValueError("a reader needs a name and a callable")
    with _LOCK:
        _READERS[key] = reader


def _load() -> dict:
    data = read_json(PATH, None)
    if not isinstance(data, dict) or not isinstance(data.get("twins"), list):
        return {"version": 1, "updated": 0.0, "twins": []}
    return data


def _save(doc: dict) -> None:
    doc["updated"] = time.time()
    write_json(PATH, doc)


def _clean(value, cap: int = 120) -> str:
    return " ".join(str(value or "").split())[:cap]


def _tid(project_id: str, model: str) -> str:
    seed = f"{project_id}:{model}:{time.time_ns()}".encode("utf-8")
    import hashlib
    return "twin" + hashlib.sha1(seed).hexdigest()[:8]


def _get(doc: dict, tid: str) -> dict | None:
    return next((row for row in doc["twins"] if row.get("id") == tid), None)


def _number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _read_path(obj, field: str):
    """Walk a dotted path through dicts. No eval, no attribute access."""
    node = obj
    for part in str(field or "").split("."):
        part = part.strip()
        if not part:
            return None
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _baseline(project_id: str, model_name: str) -> dict:
    """Read the model's own saved spec. Never guessed from a parameter name."""
    try:
        from core import project_lab
        doc = project_lab.load_model(project_id, model_name)
        spec = doc.get("spec") if isinstance(doc, dict) else None
        return dict(spec) if isinstance(spec, dict) else {}
    except Exception:
        return {}


def create(project_id: str, model_name: str = "", bindings=None) -> dict:
    """Bind model parameters to named local sources. No value is invented.

    ``bindings`` is a list of ``{"param", "source", "field", "unit"}``. Only
    numeric readings are accepted. A source that has no registered reader is
    recorded as unknown at sample time, not filled with a default.
    """
    spec = _baseline(str(project_id or ""), str(model_name or ""))
    rows = []
    seen = set()
    for item in bindings if isinstance(bindings, (list, tuple)) else []:
        if not isinstance(item, dict):
            continue
        param = _clean(item.get("param"), 60)
        if not param or param in seen:
            continue
        seen.add(param)
        rows.append({"param": param, "source": _clean(item.get("source"), 40),
                     "field": _clean(item.get("field"), 80),
                     "unit": _clean(item.get("unit"), 20)})
    record = {
        "id": _tid(str(project_id or ""), str(model_name or "")),
        "project_id": _clean(project_id, 80),
        "model": _clean(model_name, 80),
        "created": time.time(), "updated": time.time(),
        "baseline": {k: v for k, v in spec.items() if _number(v) is not None},
        "bindings": rows, "samples": [], "kind": "parameter_trace",
        "production_ready": False,
        "note": "Observed parameters only. Geometry is not recomputed from samples.",
    }
    with _LOCK:
        doc = _load()
        doc["twins"] = [record] + doc["twins"][:MAX_TWINS - 1]
        _save(doc)
    return dict(record)


def get(tid: str) -> dict | None:
    with _LOCK:
        row = _get(_load(), str(tid or ""))
    return dict(row) if row else None


def list_twins(limit: int = 20) -> list[dict]:
    with _LOCK:
        rows = _load()["twins"]
    rows = sorted(rows, key=lambda r: r.get("created", 0), reverse=True)[:limit]
    return [dict(row) for row in rows]


def record(tid: str, param: str, value, source: str = "manual") -> dict:
    """Record one explicit reading for a bound parameter."""
    with _LOCK:
        doc = _load()
        row = _get(doc, str(tid or ""))
        if row is None:
            return {"ok": False, "reason": "no such twin", "id": str(tid or "")}
        param = _clean(param, 60)
        bound = next((b for b in row["bindings"] if b["param"] == param), None)
        if bound is None:
            return {"ok": False, "reason": "parameter is not bound", "param": param}
        number = _number(value)
        sample = {"at": time.time(), "param": param,
                  "value": number, "source": _clean(source, 40),
                  "status": "observed" if number is not None else "unknown"}
        row["samples"] = (row.get("samples") or [])[-MAX_SAMPLES + 1:] + [sample]
        row["updated"] = sample["at"]
        _save(doc)
        return {"ok": number is not None, "id": row["id"], **sample}


def sample(tid: str) -> dict:
    """Read every bound parameter through its registered local reader."""
    with _LOCK:
        doc = _load()
        row = _get(doc, str(tid or ""))
        if row is None:
            return {"ok": False, "reason": "no such twin", "id": str(tid or "")}
        bindings = list(row.get("bindings") or [])
        readers = dict(_READERS)
    results = []
    for binding in bindings:
        reader = readers.get(binding["source"])
        raw, reason = None, "no reader registered for this source"
        if reader is not None:
            try:
                raw = _read_path(reader(), binding["field"])
                reason = "" if raw is not None else "field is absent from the local snapshot"
            except Exception as e:
                reason = f"{type(e).__name__}: {e}"[:120]
        number = _number(raw)
        results.append({"at": time.time(), "param": binding["param"],
                        "value": number,
                        "source": binding["source"], "field": binding["field"],
                        "status": "observed" if number is not None else "unknown",
                        "reason": "" if number is not None else reason})
    with _LOCK:
        doc = _load()
        row = _get(doc, str(tid or ""))
        if row is None:
            return {"ok": False, "reason": "twin disappeared", "id": str(tid or "")}
        row["samples"] = (row.get("samples") or [])[-MAX_SAMPLES - len(results) + 1:] + results
        row["updated"] = time.time()
        _save(doc)
    return {"ok": any(r["status"] == "observed" for r in results),
            "id": str(tid or ""), "results": results}


def trace(tid: str, limit: int = 20) -> list[dict]:
    row = get(tid)
    if not row:
        return []
    return list(row.get("samples") or [])[-max(1, min(int(limit), MAX_SAMPLES)):][::-1]


def status(tid: str) -> dict:
    row = get(tid)
    if row is None:
        return {"id": str(tid or ""), "status": "unknown",
                "reason": "no such parameter trace"}
    samples = row.get("samples") or []
    latest: dict[str, dict] = {}
    for item in samples:
        if isinstance(item, dict) and item.get("param"):
            latest[item["param"]] = dict(item)
    base = row.get("baseline") or {}
    deltas = []
    for param, reading in latest.items():
        start = _number(base.get(param))
        if start is None or reading.get("value") is None:
            continue
        deltas.append({"param": param, "baseline": start,
                       "latest": reading["value"],
                       "delta": round(reading["value"] - start, 6)})
    return {"id": row["id"], "project_id": row.get("project_id", ""),
            "model": row.get("model", ""), "kind": row.get("kind"),
            "production_ready": False, "bindings": len(row.get("bindings") or []),
            "samples": len(samples), "latest": latest, "deltas": deltas,
            "note": row.get("note", "")}


def status_summary() -> dict:
    rows = list_twins(MAX_TWINS)
    return {"twins": len(rows), "readers": sorted(_READERS),
            "kind": "parameter_trace", "production_ready": False,
            "note": "Readings are recorded, never simulated or fed back into geometry."}
