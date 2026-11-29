"""Digital Twin: trace a Project Lab model's parameters against observed values.

A parameter trace, not a physics simulation. No value is invented and no
geometry is changed by a reading.
"""
from __future__ import annotations

from core import digital_twin as twin, outcome

PLUGIN = {
    "name": "digital_twin",
    "description": (
        "Bind a Project Lab model's parameters to observed values and trace them. Use for "
        "'trace the motor model', 'record a reading for the propeller', 'sample the twin' or "
        "'show the parameter trace'. This records observations only — it does not simulate "
        "physics, invent readings or change the CAD model."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["status", "create", "record", "sample", "trace", "list"],
                       "description": "status (default), create, record, sample, trace, list"},
            "id": {"type": "STRING", "description": "Twin id returned by create"},
            "project": {"type": "STRING", "description": "Project Lab project id"},
            "model": {"type": "STRING", "description": "Saved model name"},
            "params": {"type": "STRING",
                       "description": "Comma-separated parameter names to bind"},
            "param": {"type": "STRING", "description": "Bound parameter to record"},
            "value": {"type": "NUMBER", "description": "Observed numeric value"},
        },
        "required": [],
    },
}


def _show(player, title, text):
    if player:
        try:
            player.show_content(title, str(text)[:4000])
        except Exception:
            pass


def _render(state: dict) -> str:
    lines = [f"id: {state.get('id')}", f"model: {state.get('model')}",
             f"kind: {state.get('kind')}  samples: {state.get('samples')}",
             "production_ready: false"]
    for param, row in (state.get("latest") or {}).items():
        lines.append(f"  {param}: {row.get('value')} [{row.get('status')}] "
                     f"from {row.get('source')}")
    for delta in state.get("deltas") or []:
        lines.append(f"  delta {delta['param']}: {delta['delta']} "
                     f"({delta['baseline']} -> {delta['latest']})")
    if not state.get("latest"):
        lines.append("  No readings recorded yet.")
    lines.append(state.get("note", ""))
    return "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    if action not in ("status", "list", "create", "record", "sample", "trace"):
        return outcome.failed("digital_twin", "unknown action", action=action)
    tid = str(params.get("id") or "").strip()
    try:
        if action in ("status", "list"):
            if tid:
                state = twin.status(tid)
                _show(player, f"Parameter trace — {tid}", _render(state))
                return f"action=digital_twin status={state['status']} id={tid}"
            summary = twin.status_summary()
            rows = twin.list_twins(12)
            text = "\n".join(f"{r['id']} {r.get('project_id')}/{r.get('model')} "
                             f"bindings={len(r.get('bindings') or [])}" for r in rows) \
                or "No parameter traces yet."
            _show(player, "Digital Twin", text + "\n" + summary["note"])
            return f"action=digital_twin twins={summary['twins']} kind=parameter_trace"

        if action == "create":
            project = str(params.get("project") or "").strip()
            if not project:
                return outcome.ask("digital_twin", "Which Project Lab project should I trace?")
            names = [x.strip() for x in str(params.get("params") or "").split(",") if x.strip()]
            bindings = [{"param": name, "source": "manual", "field": name,
                         "unit": ""} for name in names[:20]]
            row = twin.create(project, str(params.get("model") or ""), bindings)
            return outcome.done("digital_twin_create", id=row["id"],
                                bindings=len(row["bindings"]), production_ready="false")

        tid = tid or (twin.list_twins(1)[0]["id"] if twin.list_twins(1) else "")
        if not tid:
            return outcome.ask("digital_twin", "Which trace id should I use?")

        if action == "record":
            param = str(params.get("param") or "").strip()
            if not param or params.get("value") is None:
                return outcome.ask("digital_twin", "Which parameter and observed value?")
            result = twin.record(tid, param, params["value"])
            if not result.get("ok"):
                return outcome.failed("digital_twin_record", result.get("reason", "failed"))
            return outcome.done("digital_twin_record", id=tid, param=param,
                                value=result["value"])

        if action == "sample":
            result = twin.sample(tid)
            if not result.get("ok"):
                return outcome.unverified("digital_twin",
                                          result.get("reason", "no readings available"),
                                          id=tid)
            state = twin.status(tid)
            _show(player, f"Parameter trace — {tid}", _render(state))
            return f"action=digital_twin_sample id={tid} readings={len(result['results'])}"

        if action == "trace":
            rows = twin.trace(tid, 20)
            text = "\n".join(f"{r['at']:.0f} {r['param']}={r.get('value')} "
                             f"[{r['status']}]" for r in rows) or "No readings yet."
            _show(player, f"Trace — {tid}", text)
            return f"action=digital_twin_trace id={tid} samples={len(rows)}"

        return outcome.failed("digital_twin", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("digital_twin", f"{type(e).__name__}: {e}")
