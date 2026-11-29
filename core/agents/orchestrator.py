"""core/agents/orchestrator.py — the Executive that coordinates specialist agents.

WHAT THIS IS
    A thin, deterministic layer over ``core.tasks.engine``. The engine already
    owns workers, checkpoints, budgets, pause/resume/steer/cancel and recovery;
    duplicating any of that here would create a second, weaker scheduler. This
    module owns only the things the engine deliberately does not:

      * deciding which roles a request needs (role profiles are Markdown files
        in ``agents/``, loaded by ``core.tasks.agents``);
      * starting one task per role with a bounded, role-specific brief;
      * keeping a mission document so a user can ask "what is it doing?" later;
      * combining finished reports WITHOUT calling a partial result complete.

    A background agent cannot act on the computer. ``core.tasks.tools`` gives it
    notes, files in its own folder, and either the web or private memory — never
    both. Work that needs a real tool is surfaced in the report as a hand-off;
    the live assistant executes it through the guardian-approved tool path.

NO QT, NO OWN THREADS
    Every public method is called from a worker or an event-loop callback and
    only touches JSON and the injected engine. Activity is published to the
    existing ``core.event_bus``; a consumer marshals it onto the UI.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from core import event_bus, guardian, outcome
from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[2]
MISSIONS_DIR = BASE_DIR / "memory" / "missions"

# A role is a name the assistant can say and a shipped Markdown agent profile.
# Unknown roles are never invented: they fall back to ``general``.
ROLE_AGENTS = {
    "research": "researcher",
    "developer": "developer",
    "engineering": "engineer",
    "security": "security",
    "finance": "finance",
    "productivity": "productivity",
    "trading": "trading",
    "creative": "creative",
    "personal": "personal",
    "design": "design",
    "qa": "qa",
    "general": "general",
}

# Deterministic routing. It is deliberately boring: a local, testable rule is
# better than a model guess that silently picks a role with no profile.
_ROUTES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("app", "application", "website", "software", "build me", "code", "api"),
     ("research", "design", "developer", "security", "qa")),
    (("mechanic", "engineering", "cad", "3d model", "part", "assembly", "prototype"),
     ("research", "engineering", "qa")),
    (("invest", "portfolio", "market", "trading", "crypto", "stock"),
     ("research", "finance", "security")),
    (("research", "investigate", "compare", "literature", "scientific", "patent"),
     ("research", "qa")),
    (("schedule", "plan my day", "tasks", "reminder", "calendar", "briefing"),
     ("productivity", "personal")),
    (("story", "video", "image", "music", "creative", "campaign", "logo"),
     ("creative", "design")),
)

_LOCK = threading.RLock()


def set_root(root: Path | str) -> None:
    """Point mission persistence at another root. Intended for isolated tests."""
    global MISSIONS_DIR
    with _LOCK:
        MISSIONS_DIR = Path(root)
        MISSIONS_DIR.mkdir(parents=True, exist_ok=True)


def new_id() -> str:
    return f"m{time.strftime('%m%d')}{int(time.time() * 1000) % 100000:05d}"


def _mission_path(mid: str) -> Path:
    if not re.match(r"^[A-Za-z0-9_-]{1,64}$", str(mid or "")):
        raise ValueError("invalid mission id")
    return MISSIONS_DIR / f"{mid}.json"


def roles_for(request: str) -> list[str]:
    """Pick roles from the request. Always returns at least one known role."""
    text = " ".join(str(request or "").lower().split())
    for needles, roles in _ROUTES:
        if any(word in text for word in needles):
            return list(roles)
    return ["general"]


def brief_for(role: str, request: str) -> str:
    """A bounded brief that tells a specialist what to produce and what not to do."""
    return (
        f"[EXECUTIVE BRIEF — role {role}]\n"
        f"User request: {str(request or '').strip()[:2000]}\n\n"
        f"Work only within your role. Do NOT claim that code was run, a file was "
        f"changed outside this task, a message was sent, or a real action happened. "
        f"If the work needs an action on the user's computer or accounts, write a "
        f"short HAND-OFF section describing exactly what a person should approve. "
        f"End with a clear result in the language of the request."
    )[:6000]


class Executive:
    """Plans a mission and delegates it to role profiles on the task engine."""

    def __init__(self, engine, profiles=None, emit=None):
        self.engine = engine
        self.profiles = profiles if profiles is not None else engine.agents()
        self.emit = emit or (lambda kind, data: event_bus.publish(
            event_bus.Event("agent_activity", "orchestrator", dict(data))))
        MISSIONS_DIR.mkdir(parents=True, exist_ok=True)

    # ── planning ──────────────────────────────────────────────────────────────
    def plan(self, request: str, roles=None, *, use_model: bool = False) -> dict:
        """Return a bounded, inspectable plan. No task is started here."""
        chosen = [str(r).strip().lower() for r in roles] if roles else roles_for(request)
        chosen = [r for r in dict.fromkeys(chosen) if r in ROLE_AGENTS]
        if not chosen:
            chosen = ["general"]
        plan = {
            "request": str(request or "").strip()[:2000],
            "roles": chosen[:8],
            "steps": [{"role": r, "agent": ROLE_AGENTS[r],
                       "brief": brief_for(r, request)} for r in chosen[:8]],
            "source": "deterministic",
        }
        if use_model:
            # Optional richer decomposition. Any failure keeps the deterministic
            # plan; an unrecognised role from a model is dropped, never created.
            try:
                from core import gemini
                data = gemini.as_json(
                    "Choose 2-5 specialist roles from " + ", ".join(ROLE_AGENTS)
                    + f" for this request. Return JSON {{\"roles\": [...]}}. Request: "
                    + str(request or "")[:1500], tier=gemini.FAST)
                suggested = [str(r).strip().lower() for r in
                             ((data or {}).get("roles") or [])]
                valid = [r for r in dict.fromkeys(suggested) if r in ROLE_AGENTS]
                if valid:
                    plan["roles"] = valid[:8]
                    plan["steps"] = [{"role": r, "agent": ROLE_AGENTS[r],
                                      "brief": brief_for(r, request)}
                                     for r in plan["roles"]]
                    plan["source"] = "model"
            except Exception:
                pass
        return plan

    # ── delegation ────────────────────────────────────────────────────────────
    def delegate(self, request: str, roles=None, *, source: str = "voice",
                 minutes: int | None = None, use_model: bool = False) -> dict:
        """Start one supervised task per role and persist the mission.

        Refuses a new mission while the global emergency stop is engaged.
        """
        if guardian.engaged():
            return {"mission_id": "", "status": "denied",
                    "reason": "global emergency stop is engaged",
                    "tasks": [], "roles": []}
        plan = self.plan(request, roles, use_model=use_model)
        mid = new_id()
        doc = {
            "id": mid, "request": plan["request"], "created": time.time(),
            "updated": time.time(), "status": "running", "source": source,
            "roles": plan["roles"], "plan_source": plan["source"],
            "tasks": [], "result": "", "error": "",
        }
        with _LOCK:
            write_json(_mission_path(mid), doc)
        for step in plan["steps"]:
            try:
                task = self.engine.start(
                    step["brief"], agent=step["agent"], minutes=minutes,
                    origin="executive", deliver="silent",
                    extra={"mission_id": mid, "role": step["role"]})
                doc["tasks"].append({"role": step["role"], "task_id": task["id"],
                                     "agent": step["agent"]})
            except Exception as e:
                doc["tasks"].append({"role": step["role"], "task_id": "",
                                     "agent": step["agent"], "error": str(e)[:240]})
        with _LOCK:
            write_json(_mission_path(mid), doc)
        try:
            self.emit("mission_started", {"mission_id": mid,
                                          "roles": doc["roles"], "source": source})
        except Exception:
            pass
        return dict(doc)

    def get(self, mid: str) -> dict | None:
        data = read_json(_mission_path(mid), None)
        return data if isinstance(data, dict) and data.get("id") else None

    def list(self, limit: int = 20) -> list[dict]:
        MISSIONS_DIR.mkdir(parents=True, exist_ok=True)
        out = []
        for path in MISSIONS_DIR.glob("*.json"):
            data = read_json(path, None)
            if isinstance(data, dict) and data.get("id"):
                out.append(data)
        return sorted(out, key=lambda d: d.get("created", 0), reverse=True)[:limit]

    def status(self, mid: str) -> dict:
        """Live aggregate. Unknown means unknown — never a guessed success."""
        doc = self.get(mid)
        if doc is None:
            return {"mission_id": mid, "status": "unknown", "tasks": [],
                    "reason": "no such mission"}
        rows = []
        for entry in doc.get("tasks") or []:
            tid = entry.get("task_id") or ""
            task = self.engine.get(tid) if tid else None
            rows.append({**entry,
                         "status": (task or {}).get("status", "unknown"),
                         "error": (task or {}).get("error", "")})
        states = [row["status"] for row in rows]
        if any(s in ("failed", "cancelled") for s in states):
            status = "partial_or_failed"
        elif states and all(s == "done" for s in states):
            status = "done"
        elif any(s in ("queued", "scheduled", "running", "waiting_quota", "paused")
                 for s in states):
            status = "running"
        else:
            status = "unknown"
        return {"mission_id": mid, "status": status, "roles": doc.get("roles") or [],
                "tasks": rows, "request": doc.get("request", "")}

    def result(self, mid: str) -> dict:
        """Collect finished reports. Partial work is named as partial."""
        state = self.status(mid)
        sections = []
        for row in state["tasks"]:
            if row["status"] != "done":
                sections.append(f"[{row['role']}] not finished ({row['status']})")
                continue
            task = self.engine.get(row["task_id"]) or {}
            text = str(task.get("report") or task.get("result") or "").strip()
            sections.append(f"[{row['role']}] {text[:4000] or 'no report was written'}")
        combined = "\n\n".join(sections)
        return {**state, "result": combined,
                "complete": state["status"] == "done"}

    def cancel(self, mid: str, *, finish: bool = False) -> bool:
        doc = self.get(mid)
        if doc is None:
            return False
        ok = False
        for entry in doc.get("tasks") or []:
            if entry.get("task_id") and self.engine.cancel(entry["task_id"], finish=finish):
                ok = True
        with _LOCK:
            current = self.get(mid) or {}
            current["status"] = "cancelled"
            current["updated"] = time.time()
            write_json(_mission_path(mid), current)
        return ok

    def steer(self, mid: str, note: str) -> bool:
        doc = self.get(mid)
        if doc is None:
            return False
        ok = False
        for entry in doc.get("tasks") or []:
            if entry.get("task_id") and self.engine.steer(entry["task_id"], note):
                ok = True
        return ok

    def stop_all(self, reason: str = "emergency stop") -> int:
        """Cancel every active mission. Called when the global stop is engaged."""
        count = 0
        for doc in self.list(200):
            if doc.get("status") not in ("running", "queued", "scheduled"):
                continue
            if self.cancel(doc["id"]):
                count += 1
        try:
            self.emit("mission_stopped", {"reason": reason[:240], "count": count})
        except Exception:
            pass
        return count

    def status_line(self, mid: str) -> str:
        """A short fact line for the assistant to speak, never a false success."""
        state = self.status(mid)
        counts: dict[str, int] = {}
        for row in state["tasks"]:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        detail = " ".join(f"{k}={v}" for k, v in sorted(counts.items()))
        return f"status={state['status']} action=agent_mission mission_id={mid} {detail}"
