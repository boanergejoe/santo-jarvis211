"""System health and safe recovery, all from real local signals.

Recovery callbacks are parked behind ``core.confirm``. A check that could not
observe a subsystem reports it as unknown, never as healthy.
"""
from __future__ import annotations

from core import confirm, event_bus, health, outcome

PLUGIN = {
    "name": "system_health",
    "description": (
        "Check the health of S.A.N.T.O and the machine, list safe recovery actions, or run one "
        "after confirmation. Use for 'system health', 'is everything okay', 'check the services', "
        "'recover the event bus' or 'what can you restart safely'. Never reports an unobserved "
        "service as working."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["check", "actions", "recover"],
                       "description": "check (default), actions or recover"},
            "name": {"type": "STRING", "description": "Recovery action name from 'actions'"},
        },
        "required": [],
    },
}


def _redeliver_dead() -> str:
    """Retry every dead letter once. Returns an honest count."""
    with event_bus._lock:
        ids = [d["id"] for d in event_bus._dead]
    ok = sum(1 for did in ids if event_bus.redeliver(did))
    return f"redelivered {ok} of {len(ids)}"


def _register() -> None:
    try:
        health.register_recovery("event_bus_redeliver", "Retry failed automation events once",
                                 _redeliver_dead)
    except Exception:
        pass


_register()


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "check").strip().lower()
    try:
        if action == "actions":
            rows = health.recovery_actions()
            text = "\n".join(f"{a['name']}: {a['label']}" for a in rows) or "No recovery actions registered."
            if player:
                try:
                    player.show_content("Safe recovery actions", text)
                except Exception:
                    pass
            return outcome.done("recovery_actions", count=len(rows))

        if action == "recover":
            name = str(params.get("name") or "").strip()
            if not name:
                return outcome.ask("recovery", "Which recovery action should I run?")
            actions = {a["name"]: a for a in health.recovery_actions()}
            if name not in actions:
                return outcome.failed("recovery", "no such registered recovery action")

            def work():
                return health.run_recovery(name)

            return confirm.request(
                key=f"recovery:{name}:{__import__('time').time_ns()}",
                title="Run this recovery action?",
                detail=actions[name]["label"] + ". This changes running state.",
                run=work)

        snap = health.snapshot()
        rows = [f"{c['name']}: {c['status']} — {c['detail']}"
                for c in snap.get("checks") or []]
        text = f"Overall: {snap['overall']}\n" + "\n".join(rows)
        if player:
            try:
                player.show_content("System health", text[:4000])
                player.write_log(f"S.A.N.T.O: health {snap['overall']}")
            except Exception:
                pass
        return health.status_line()
    except Exception as e:
        return outcome.failed("system_health", f"{type(e).__name__}: {e}")
