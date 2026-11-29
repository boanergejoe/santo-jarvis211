"""Security Guardian controls: emergency stop, resume and a redacted status.

The stop and resume actions are parked behind ``core.confirm`` EVERY time. A
model-written ``confirmed=yes`` is data and cannot clear a stop.
"""
from __future__ import annotations

from core import confirm, guardian, outcome

PLUGIN = {
    "name": "guardian",
    "description": (
        "Read the Security Guardian's status or engage/release the global emergency stop. "
        "Use when the user says 'emergency stop', 'stop all agents', 'lock everything down', "
        "'release the stop' or 'security status'. Never use it to weaken a permission rule: "
        "that is refused. Each stop or release needs a fresh on-screen yes/no."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "stop", "resume", "rules"],
                       "description": "status (default), stop, resume or rules"},
            "reason": {"type": "STRING", "description": "Why the stop is engaged or released"},
        },
        "required": [],
    },
}


def _summary(player=None) -> str:
    data = guardian.status()
    lines = [
        f"emergency_stop={'ENGAGED' if data['engaged'] else 'off'}",
        f"baseline_rules={data['baseline_rules']}",
        f"reason={data['reason'] or 'none'}",
    ]
    text = "\n".join(lines)
    if player:
        try:
            player.show_content("Security Guardian", text)
            player.write_log("S.A.N.T.O: Guardian status checked")
        except Exception:
            pass
    return outcome.done("guardian_status", engaged=data["engaged"],
                        rules=data["baseline_rules"])


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        action = str((parameters or {}).get("action") or "status").strip().lower()
        reason = str((parameters or {}).get("reason") or "").strip()[:240]

        if action in ("status", "rules"):
            if action == "rules":
                data = guardian.status()
                if player:
                    try:
                        player.show_content("Guardian rules", "\n".join(data["rule_names"]))
                    except Exception:
                        pass
                return outcome.done("guardian_rules", count=data["baseline_rules"])
            return _summary(player)

        # No agent may grant itself the right to clear a stop. Both directions
        # go through the human gate, with a fresh key on every call.
        if action == "stop":
            reason = reason or "user asked for an emergency stop"

            def work():
                changed = guardian.emergency_stop(reason)
                try:
                    from core.agents.orchestrator import Executive
                    from core.tasks import desktop
                    Executive(desktop.ensure(player)).stop_all(reason)
                except Exception:
                    pass
                return outcome.done("guardian_stop", changed=changed)

            return confirm.request(
                key=f"guardian:stop:{guardian.engaged()}",
                title="Engage the emergency stop?",
                detail=f"{reason}. All agents and tools except status reads will be blocked.",
                run=work)

        if action == "resume":
            reason = reason or "user asked to release the emergency stop"

            def work():
                changed = guardian.resume(reason)
                return outcome.done("guardian_resume", changed=changed)

            return confirm.request(
                key=f"guardian:resume:{int(__import__('time').time())}",
                title="Release the emergency stop?",
                detail=f"{reason}. Tools will become available again.",
                run=work)

        return outcome.failed("guardian", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("guardian", f"{type(e).__name__}: {e}")
