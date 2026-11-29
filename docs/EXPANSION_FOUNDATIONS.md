# Expansion foundations — module contracts (Increment 1)

Local-only, offline testable, no new dependency. See `docs/EXPANSION_PLAN.md` for the program.

## `core.guardian` — independent security authority

- `BASELINE`: frozen rules in code. Config, tool arguments and model text cannot edit them.
  Stored `access_policy` rules may only make a decision more restrictive.
- `decide(source, tool, parameters) -> Verdict`: most restrictive wins, with `authority`
  naming `baseline`, `policy`, `stop` or `default`.
- `guard(source, tool, parameters, run)`: `allow` runs once, `confirm` parks the real
  callable behind `core.confirm` with a fresh key, `deny` never executes.
- `emergency_stop(reason)` / `resume(reason)` / `engaged()` / `stop_reason()`. The stop is
  persisted to `memory/guardian_state.json`; only status reads survive it.
- `_audit` writes redacted JSONL to `memory/guardian_audit.jsonl`; argument values are never
  recorded.

Wiring: `main._execute_tool` applies hard denies from both authorities;
`main._run_tool_for_plugin` uses `guardian.guard` so a confirm can park the whole callable.
A model-written `confirmed=yes` has no effect on either path.

## `core.agents.orchestrator` — the Executive

- `roles_for(request)` / `plan(request, roles)` choose from a fixed `ROLE_AGENTS` map. An
  optional model suggestion (through `core.gemini`) is validated against that map; unknown
  roles are dropped, never invented.
- `delegate()` starts one task per role on the **existing** `TaskEngine`, with a bounded brief
  and `mission_id` bookkeeping in `memory/missions/`.
- `status()`, `result()`, `list()`, `cancel()`, `steer()`, `stop_all()`, `status_line()`.
  A partial mission is reported as partial; a task that did not finish is named, not hidden.
- Activity is published to `core.event_bus` as `agent_activity`; no Qt object is created.

Shipped role profiles: `agents/developer.md`, `engineer.md`, `security.md`, `finance.md`,
`productivity.md`, `trading.md`, `creative.md`, `personal.md`, `design.md`, `qa.md`, plus the
existing `general.md` and `researcher.md`.

## `core.memory_graph` — typed personal memory

- `add_entity`, `get_entity`, `update_entity`, `remove_entity`, `entities`.
- `add_relation`, `remove_relation`, `relations`, `neighbors`.
- `search`, `snapshot`, `stats`, `set_path`.
- Atomic JSON at `memory/knowledge_graph.json`, bounded properties and provenance, secret
  patterns redacted before storage. `snapshot()` emits plain `nodes`/`edges` for a Qt renderer
  and a bounded phone message. Deletion is confirm-gated in the plugin.

This does **not** replace `memory/memory_manager.py` or `core.second_brain.py`; both keep their
existing files and behaviour.

## `core.health` — one health snapshot

- `snapshot()` assembles system, local model, task, agent, event, guardian, memory and storage
  checks. An unobserved subsystem is `unknown`, never `healthy`.
- `overall` is one of `healthy`, `degraded`, `unhealthy`, `partial`, `stopped`.
- `status_line()` uses `core.outcome`: `status=done` only when every observed check passed.
- `register_recovery`, `recovery_actions`, `run_recovery` call only callbacks registered in
  this process. The voice plugin parks each recovery behind a fresh confirmation.

## Plugins

| Plugin | Actions | Gate |
|---|---|---|
| `guardian` | `status`, `rules`, `stop`, `resume` | stop/resume always confirm |
| `agent_team` | `delegate`, `status`, `result`, `list`, `cancel`, `steer` | guardian on every delegated tool call |
| `memory_graph` | `remember`, `relate`, `find`, `neighbors`, `graph`, `stats`, `forget` | `forget` always confirm |
| `system_health` | `check`, `actions`, `recover` | `recover` always confirm |

`JarvisUI.show_graph(snapshot)` emits `_graph_sig` to a Qt-thread slot and mirrors a short text
summary to phones as message kind `graph`. No plugin creates a widget.

## Tests

`tests/test_guardian.py`, `test_orchestrator.py`, `test_memory_graph.py`, `test_health.py`,
all registered in `tests/run_all.py`. Full suite: `ALL_OK`.
