# S.A.N.T.O. — Advanced Intelligence & Autonomous Operating Environment plan

Status: **in progress, local commits only**. No push, tag or release without explicit approval.

This document is the governing plan for the 17 expansions requested after Phase 12. It is an
increment plan for the **existing** application, not a second application and not a rewrite.
Every rule in `AGENTS.md` remains in force: one `QApplication`, Qt widgets only on the Qt
thread, tools on worker threads, all model calls through `core.gemini`, no new dependency in
`requirements.txt`, settings only through `memory.config_manager`.

## Architecture decision

One intelligence, governed services, no duplicate engines:

```
                voice / desktop / phone / gateway  (ingress -> trusted source)
                                  |
                        Security Guardian  (immutable baseline + global stop)
                                  |
                        Executive orchestrator (core/agents/)
                                  |
        +-------------+------------+-------------+-------------+
        |             |            |             |             |
   task engine    memory graph   health       project lab    existing tools
   (roles)        (provenance)   snapshot     (CAD / twin)    (unchanged)
        |             |            |             |             |
        +-------------+------------+-------------+-------------+
                                  |
                 thread-safe JarvisUI signals / phone messages
                                  |
                   desktop HUD / phone PWA / dashboard
```

The guardian is a **policy authority**, not a new executor. It never runs a tool itself. The
orchestrator is a **planner/delegator** over `core.tasks.engine`, not a second task engine.
The memory graph, health monitor and device/finance/etc. modules are local services with
documented, testable behaviour; integrations that need user-owned services (exchange APIs,
ROS 2, Home Assistant, OAuth, WebXR devices) stay declared and unverified until configured,
and are never reported as working when they are not.

## Autonomy levels

Level 1 observe/recommend, Level 2 execute after approval, Level 3 predefined low-risk tasks,
Level 4 supervised workflows. Stored per namespace in `config/api_keys.json` through
`config_manager`. Defaults are Level 2 for anything outside the workspace and Level 1 for
observation. High-impact actions always require a fresh inline Yes/No; model-written
`confirmed=yes` has never counted and still does not.

## Increment 1 — Foundations (essential)

| Step | Module | Contract | State |
|---|---|---|---|
| 1.1 | `core/guardian.py` | Immutable baseline rules, most-restrictive combination with `access_policy`, global emergency stop, redacted audit | done |
| 1.2 | `core/agents/orchestrator.py` | Executive delegates role profiles to `TaskEngine`, collects results, publishes activity | done |
| 1.3 | `core/memory_graph.py` | Typed entities + relationships + provenance, atomic JSON, bounded graph view | done |
| 1.4 | `core/health.py` | One health snapshot from real local signals; unknown means unknown | done |
| 1.5 | Plugins + UI + phone wiring | Voice tools, thread-safe `JarvisUI.show_graph`, phone `graph` message | done |
| 1.6 | Tests + docs + local commit | `tests/run_all.py` printed `ALL_OK` before the local commit | done |

Increment 1 boundary, stated plainly: background agents still get only the existing
`core.tasks.tools` set (notes, files in their own folder, web **or** private memory). They
produce analysis and hand-offs; they do not run code, move files on the desktop, send messages
or trade. Those actions stay in the live assistant's tool path, which now passes through the
Guardian on both the conversation and plugin-orchestration routes.

## Increment 2 — Core expansions

Computer control integration, Personal Cloud pairing/sync, autonomous research lab, development
studio, predictive assistance. All reuse Increment 1: guardian for permissions, orchestrator for
delegation, memory graph for context, health for recovery. No new executor, no silent monitoring.

## Increment 3 — Capability expansions

Digital Twin (`project_lab` extension), Finance (paper trading first, no real orders), Robotics
(declared adapters only), Spatial computing (WebXR routes/optional), Creative Studio, Device
ecosystem dashboard, Extension marketplace (signed, restricted), Adaptive model selection.

## Quality gates

For every increment: audit existing code, identify reusable components, define interfaces,
implement incrementally, write automated tests, run a security assessment, update docs, run
`.\.venv\Scripts\python.exe tests\run_all.py` (expect `ALL_OK`, exit 0), then make a **local**
commit. Never claim success without a checked result. Never invent credentials, device
endpoints or physical-device sign-off.

## Known limits that remain after the program

Kernel-grade CAD parity, real exchange execution, ROS 2 / Isaac Sim / WebXR hardware, real
credential stores, and physical QA need user-owned services and real devices. These are reported
as unavailable, not as features that quietly claim to work.
