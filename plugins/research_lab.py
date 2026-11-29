"""Research Lab voice interface over the existing research task engine.

Starts a supervised research mission, reports saved evidence and never calls a
partial report finished. All work happens on the existing TaskEngine worker.
"""
from __future__ import annotations

from core import access_policy, outcome
from core.agents.orchestrator import Executive
from core.research_lab import ResearchLab

PLUGIN = {
    "name": "research_lab",
    "description": (
        "Run and report deep research missions with quoted, checked evidence. Use for "
        "'research this properly', 'start a research lab on X', 'how is the research going', "
        "'show the evidence' or 'stop that research'. Quotes are checked against pages that "
        "were actually opened, and a partial report is called partial."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["start", "status", "report", "list", "stop"],
                       "description": "start (default), status, report, list, stop"},
            "topic": {"type": "STRING", "description": "The research question for start"},
            "id": {"type": "STRING", "description": "Lab id returned by start"},
            "minutes": {"type": "INTEGER", "description": "Optional time budget"},
        },
        "required": [],
    },
}


def _lab(player=None):
    from core.tasks import desktop
    engine = desktop.ensure(player)
    return ResearchLab(engine, Executive(engine))


def _show(player, title, text):
    if player:
        try:
            player.show_content(title, text[:4000])
        except Exception:
            pass


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "start").strip().lower()
    rid = str(params.get("id") or "").strip()
    try:
        lab = _lab(player)

        if action in ("start", "research", "run"):
            topic = str(params.get("topic") or "").strip()
            if not topic:
                return outcome.ask("research_lab", "What question should I research?")
            minutes = params.get("minutes")
            record = lab.start(topic, source=access_policy.current_source(),
                               minutes=int(minutes) if minutes else None)
            if record.get("status") == "denied":
                return outcome.failed("research_lab", record.get("reason", "blocked"))
            _show(player, "Research Lab",
                  f"{record['id']}: {record['topic']}\nAgents started in the background.")
            return outcome.started("research_lab", id=record["id"],
                                   status=record.get("status", "queued"))

        if action == "list":
            rows = lab.list(12)
            text = "\n".join(f"{r['id']}  {r.get('status')}  {r.get('topic', '')[:100]}"
                             for r in rows) or "No research missions yet."
            _show(player, "Research Lab", text)
            return outcome.done("research_lab_list", count=len(rows))

        if not rid:
            return outcome.ask("research_lab", "Which research id should I use?")

        if action == "status":
            state = lab.status(rid)
            _show(player, f"Research {rid}", lab.status_line(rid))
            return lab.status_line(rid)

        if action == "report":
            state = lab.report(rid)
            _show(player, f"Research report — {rid}", state["report"][:4000] or "no report")
            if not state["complete"]:
                return outcome.unverified("research_lab", "the research is not complete",
                                          id=rid, status=state["status"])
            return outcome.done("research_lab_report", id=rid, chars=len(state["report"]))

        if action == "stop":
            changed = lab.stop(rid)
            return outcome.done("research_lab_stop", id=rid,
                                changed=str(bool(changed)).lower())

        return outcome.failed("research_lab", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("research_lab", f"{type(e).__name__}: {e}")
