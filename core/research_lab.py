"""core/research_lab.py — a governed front door to the EXISTING research engine.

WHY THIS IS NOT A SECOND RESEARCHER
    ``core.tasks.research.ResearchRunner`` already enforces the method: plan,
    investigate one sub-question at a time, review gaps, write from recorded
    findings, then verify quotes and citations in code. ``core.agents.orchestrator``
    already delegates roles. This module adds only what neither owns:

      * a stable, human-readable lab index of research missions;
      * a bounded evidence summary read from the task's own artifacts
        (``plan.json``, ``sources.json``, ``findings.jsonl``);
      * an honest status line that calls a partial or unverified report partial.

It starts tasks on the injected ``TaskEngine`` and nothing else. No model call,
no thread, no Qt, no web client of its own.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

from core import guardian
from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = BASE_DIR / "memory" / "research_lab"
INDEX_PATH = ROOT / "index.json"
MAX_RECORDS = 200
_LOCK = threading.RLock()


def set_root(root: Path | str) -> None:
    global ROOT, INDEX_PATH
    with _LOCK:
        ROOT = Path(root)
        INDEX_PATH = ROOT / "index.json"
        ROOT.mkdir(parents=True, exist_ok=True)


def _load() -> dict:
    data = read_json(INDEX_PATH, None)
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        return {"version": 1, "updated": time.time(), "records": []}
    return data


def _save(doc: dict) -> None:
    doc["updated"] = time.time()
    write_json(INDEX_PATH, doc)


def _rid(topic: str) -> str:
    seed = f"{time.strftime('%m%d')}:{topic}:{time.time_ns()}".encode("utf-8")
    return "lab" + time.strftime("%m%d") + hashlib.sha1(seed).hexdigest()[:6]


class ResearchLab:
    """Starts and reports research missions on one existing task engine."""

    def __init__(self, engine, executive=None):
        self.engine = engine
        self.executive = executive
        ROOT.mkdir(parents=True, exist_ok=True)

    def start(self, topic: str, source: str = "voice", minutes: int | None = None) -> dict:
        """Delegate one research question, tracked in the lab index."""
        if guardian.engaged():
            return {"id": "", "status": "denied",
                    "reason": "global emergency stop is engaged"}
        topic = " ".join(str(topic or "").split())[:2000]
        if not topic:
            return {"id": "", "status": "denied", "reason": "no research question was given"}

        record = {"id": _rid(topic), "topic": topic, "created": time.time(),
                  "updated": time.time(), "status": "starting", "source": source,
                  "mission_id": "", "task_ids": [], "roles": [], "error": ""}
        if self.executive is not None:
            mission = self.executive.delegate(
                f"Research question: {topic}", roles=["research", "qa"],
                source=source, minutes=minutes)
            record["mission_id"] = str(mission.get("id") or "")
            record["roles"] = list(mission.get("roles") or [])
            record["status"] = mission.get("status", "unknown")
            record["task_ids"] = [str(t.get("task_id") or "")
                                  for t in mission.get("tasks") or []]
            record["error"] = str(mission.get("reason") or "")
        else:
            task = self.engine.start(
                f"Research question: {topic}", agent="researcher", minutes=minutes,
                origin="research_lab", deliver="silent", extra={"lab_topic": topic})
            record["task_ids"] = [str(task.get("id") or "")]
            record["roles"] = ["research"]
            record["status"] = str(task.get("status") or "queued")
        with _LOCK:
            doc = _load()
            doc["records"] = [record] + doc["records"][:MAX_RECORDS - 1]
            _save(doc)
        return dict(record)

    def get(self, rid: str) -> dict | None:
        for row in _load()["records"]:
            if row.get("id") == str(rid or ""):
                return dict(row)
        return None

    def list(self, limit: int = 20) -> list[dict]:
        rows = _load()["records"]
        return [dict(row) for row in
                sorted(rows, key=lambda r: r.get("created", 0), reverse=True)[:limit]]

    def _evidence(self, tid: str) -> dict:
        """Read the runner's own artifacts. Missing files are unknown, not zero."""
        result = {"plan": None, "sources": None, "findings": None,
                  "verified": None, "unverified": None}
        wd = None
        try:
            wd = Path(self.engine.store.workdir(tid))
        except Exception:
            return result
        try:
            plan = read_json(wd / "plan.json", None)
            if isinstance(plan, dict):
                subqs = plan.get("subqs") or []
                result["plan"] = {"subquestions": len(subqs),
                                  "done": sum(1 for q in subqs if q.get("status") == "done")}
        except Exception:
            pass
        try:
            sources = read_json(wd / "sources.json", None)
            if isinstance(sources, dict):
                result["sources"] = len(sources)
        except Exception:
            pass
        try:
            rows = [json.loads(line) for line in
                    (wd / "findings.jsonl").read_text(encoding="utf-8").splitlines()
                    if line.strip()]
            result["findings"] = len(rows)
            result["verified"] = sum(1 for row in rows if row.get("support") == "exact")
            result["unverified"] = sum(1 for row in rows if row.get("support") == "missing")
        except Exception:
            pass
        return result

    def status(self, rid: str) -> dict:
        record = self.get(rid)
        if record is None:
            return {"id": str(rid or ""), "status": "unknown",
                    "reason": "no such research record", "evidence": []}
        evidence = []
        for tid in record.get("task_ids") or []:
            if not tid:
                continue
            task = self.engine.get(tid) or {}
            ev = self._evidence(tid)
            evidence.append({"task_id": tid, "task_status": str(task.get("status") or "unknown"),
                             "phase": str((task.get("research") or {}).get("phase") or "unknown"),
                             "report_chars": len(str(task.get("report") or "")), **ev})
        mission = None
        if self.executive is not None and record.get("mission_id"):
            try:
                mission = self.executive.status(record["mission_id"])
            except Exception:
                mission = None
        states = [row["task_status"] for row in evidence]
        if mission and mission.get("status") in ("partial_or_failed", "done", "running"):
            status = mission["status"]
        elif any(s in ("failed", "cancelled") for s in states):
            status = "partial_or_failed"
        elif states and all(s == "done" for s in states):
            status = "done"
        elif any(s in ("queued", "running", "waiting_quota", "paused", "scheduled")
                 for s in states):
            status = "running"
        else:
            status = str(record.get("status") or "unknown")
        return {"id": rid, "topic": record.get("topic", ""), "status": status,
                "evidence": evidence, "mission": mission,
                "note": "A report is only as strong as its exact-quote findings."}

    def report(self, rid: str) -> dict:
        state = self.status(rid)
        parts = []
        for row in state["evidence"]:
            task = self.engine.get(row["task_id"]) or {}
            text = str(task.get("report") or task.get("result") or "").strip()
            verified = row.get("verified")
            if verified is not None:
                parts.append(f"[evidence] exact-quote findings={verified} "
                             f"missing={row.get('unverified')} sources={row.get('sources')}")
            parts.append(text[:6000] or f"[{row['task_id']}] no report was written")
        return {**state, "report": "\n\n".join(parts),
                "complete": state["status"] == "done"}

    def stop(self, rid: str, finish: bool = False) -> bool:
        record = self.get(rid)
        if record is None:
            return False
        ok = False
        if self.executive is not None and record.get("mission_id"):
            try:
                ok = bool(self.executive.cancel(record["mission_id"], finish=finish))
            except Exception:
                ok = False
        for tid in record.get("task_ids") or []:
            if tid:
                try:
                    ok = bool(self.engine.cancel(tid, finish=finish)) or ok
                except Exception:
                    pass
        with _LOCK:
            doc = _load()
            for row in doc["records"]:
                if row.get("id") == rid:
                    row["status"] = "cancelled"
                    row["updated"] = time.time()
            _save(doc)
        return ok

    def status_line(self, rid: str) -> str:
        state = self.status(rid)
        bits = []
        for row in state["evidence"]:
            bits.append(f"{row['task_id']}={row['task_status']}")
        return (f"action=research_lab status={state['status']} id={rid} "
                + " ".join(bits))


def status() -> dict:
    """Lab-level summary for the health/dashboard surface."""
    rows = _load()["records"]
    counts: dict[str, int] = {}
    for row in rows:
        key = str(row.get("status") or "unknown")
        counts[key] = counts.get(key, 0) + 1
    return {"research_records": len(rows), "by_status": counts,
            "path": str(INDEX_PATH),
            "note": "Evidence counts come from the runner's saved artifacts."}
