"""Executive agent team: delegate a request to specialist roles and report back.

The engine is the existing ``core.tasks.desktop`` engine. This plugin never
starts a second scheduler and never touches a widget from this thread.
"""
from __future__ import annotations

from core import access_policy, outcome
from core.agents.orchestrator import ROLE_AGENTS, Executive
from core.health import bind_orchestrator, bind_task_engine
from core.tasks import desktop

PLUGIN = {
    "name": "agent_team",
    "description": (
        "Coordinate a team of specialist agents on a longer request. Use when the user says "
        "'build me an app', 'have your agents research and design this', 'set a team on it', "
        "'what is the team doing', 'what did the agents conclude', or asks to steer or stop a "
        "mission. This produces analysis and hand-offs; it does not run code or act on the "
        "computer by itself."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["delegate", "status", "result", "list",
                                                  "cancel", "steer"],
                       "description": "delegate (default), status, result, list, cancel, steer"},
            "request": {"type": "STRING", "description": "The request to hand to the team"},
            "roles": {"type": "STRING", "description": "Optional comma-separated roles: "
                      + ", ".join(ROLE_AGENTS)},
            "mission_id": {"type": "STRING", "description": "Mission returned by delegate"},
            "note": {"type": "STRING", "description": "New instruction for steer"},
        },
        "required": [],
    },
}


def _executive(player=None):
    engine = desktop.ensure(player)
    executive = Executive(engine)
    bind_task_engine(engine)
    bind_orchestrator(executive)
    return executive


def _roles(value) -> list[str] | None:
    text = str(value or "").strip()
    if not text:
        return None
    return [part.strip().lower() for part in text.replace(";", ",").split(",")
            if part.strip()]


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "delegate").strip().lower()
    mid = str(params.get("mission_id") or "").strip()
    try:
        executive = _executive(player)

        if action in ("delegate", "start", "build"):
            request = str(params.get("request") or "").strip()
            if not request:
                return outcome.ask("agent_team", "What should the team work on?")
            mission = executive.delegate(
                request, _roles(params.get("roles")),
                source=access_policy.current_source())
            if mission.get("status") == "denied":
                return outcome.failed("agent_team", mission.get("reason", "blocked"))
            if not mission.get("tasks"):
                return outcome.failed("agent_team", "no agent task could be started")
            text = (f"Mission {mission['id']}\nRoles: {', '.join(mission['roles'])}\n"
                    "Agents are working in the background. Ask for the result later.")
            if player:
                try:
                    player.show_content("Agent team", text)
                    player.write_log(f"S.A.N.T.O: mission {mission['id']} started")
                except Exception:
                    pass
            return outcome.started("agent_team", mission_id=mission["id"],
                                   roles=",".join(mission["roles"]))

        if action == "list":
            rows = executive.list(10)
            text = "\n".join(f"{m['id']}  {m.get('status')}  {m.get('request', '')[:90]}"
                             for m in rows) or "No missions yet."
            if player:
                try:
                    player.show_content("Agent missions", text)
                except Exception:
                    pass
            return outcome.done("agent_team_list", count=len(rows))

        if not mid:
            return outcome.ask("agent_team", "Which mission id should I use?")

        if action == "status":
            state = executive.status(mid)
            if player:
                try:
                    player.show_content("Mission status", executive.status_line(mid))
                except Exception:
                    pass
            return executive.status_line(mid)

        if action == "result":
            state = executive.result(mid)
            if player:
                try:
                    player.show_content(f"Team result — {mid}", state["result"][:4000] or "no report")
                except Exception:
                    pass
            if not state.get("complete"):
                return outcome.unverified("agent_team", "the mission is not complete",
                                          mission_id=mid, status=state["status"])
            return outcome.done("agent_team", mission_id=mid, chars=len(state["result"]))

        if action == "cancel":
            ok = executive.cancel(mid)
            return outcome.done("agent_team_cancel", mission_id=mid,
                                changed=str(bool(ok)).lower())

        if action == "steer":
            note = str(params.get("note") or "").strip()
            if not note:
                return outcome.ask("agent_team", "What new instruction should I give the team?")
            ok = executive.steer(mid, note)
            return outcome.done("agent_team_steer", mission_id=mid,
                                changed=str(bool(ok)).lower())

        return outcome.failed("agent_team", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("agent_team", f"{type(e).__name__}: {e}")
