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

| Step | Module | Contract | State |
|---|---|---|---|
| 2.1 | `core/computer_control.py` | Capability registry with risk floor; Guardian decision on every act-on-PC invocation | done |
| 2.2 | `core/personal_cloud.py` | Local pairing record + bounded prepared outbox; no transport, no delivery claim | done |
| 2.3 | `core/research_lab.py` | Index and evidence view over the existing research runner; partial stays partial | done |
| 2.4 | `core/dev_studio.py` | Durable coding-job history, Guardian preflight, real test wrapper | done |
| 2.5 | `core/predictions.py` | Low-confidence suggestions derived only from stored facts and monitors | done |
| 2.6 | Plugins + UI + phone wiring | Five voice tools; thread-safe `show_insights`; phone `insights` message | done |
| 2.7 | Tests + security assessment + docs + local commit | `tests/run_all.py` printed `ALL_OK` before the local commit | done |

Contracts and security assessment: `docs/EXPANSION_INCREMENT2.md`.

Increment 2 boundary, stated plainly: the camera gesture scene now goes through the same
Guardian authority as a spoken tool call; a screenshot gesture needs a fresh on-screen yes/no.
Personal Cloud prepares records locally but implements **no** transport — it never claims a
device received anything. The missing `cloud_agent` plugin is deliberately NOT created, because
the reminder path would then claim Telegram delivery that does not exist. The research lab and
development studio are views over the existing engines; neither starts a second worker.
Predictions quote stored values and cannot act on their own.

## Increment 3 — Capability expansions

Digital Twin (`project_lab` extension), Finance (paper trading first, no real orders), Robotics
(declared adapters only), Spatial computing (WebXR routes/optional), Creative Studio, Device
ecosystem dashboard, Extension marketplace (signed, restricted), Adaptive model selection.

| Step | Module | Contract | State |
|---|---|---|---|
| 3.1 | `core/digital_twin.py` | Bounded parameter trace over saved `project_lab` models; observed values only, `production_ready=False` | done |
| 3.2 | `core/finance.py` | Paper-only ledger; no broker/transport, checked prices, confirm-gated orders | done |
| 3.3 | `core/robotics.py` | Declared adapters; unavailable until a code-level transport is injected, every actuation gated | done |
| 3.4 | `core/spatial.py` | Declared WebXR routes; support only from a real probe, never claims an active session | done |
| 3.5 | `core/creative_studio.py` | Bounded briefs; only text drafting available, other media declared unavailable | done |
| 3.6 | `core/devices.py` | Redacted view over real pairing state; Level 1 default, human-only trust | done |
| 3.7 | `core/extensions.py` | HMAC-signed manifests, per-file digests, staging only — no auto-load | done |
| 3.8 | `core/adaptive_models.py` | Explicit-feedback ranking over existing router; applies nothing | done |
| 3.9 | Plugins + console wiring | Eight voice tools; redacted `devices` in shared console snapshot | done |
| 3.10 | Tests + security assessment + docs + local commit | `tests/run_all.py` printed `ALL_OK` before the local commit | done |

Contracts and security assessment: `docs/EXPANSION_INCREMENT3.md`.

Increment 3 boundary, stated plainly: the digital twin records observations and never simulates
physics or rebuilds geometry. Finance is paper-only with no broker, exchange or live mode — every
order is a simulation behind a fresh yes/no. Robotics, spatial and extensions fail closed without
user-owned transports, probes or keys; none claims verified hardware, an active XR session or an
auto-loaded plugin. Device views omit every credential, and a device cannot raise its own
autonomy. Adaptive feedback only reorders router-capable candidates; the existing router still
makes every decision.

## Increment 4 — God's Eye View bridge

The external God's Eye View project (MIT, Vue + Cesium + many npm layers) is a
read-only reference, not a second application. S.A.N.T.O takes only the piece
that fits its contract: one bounded public-signal scan inside the existing
assistant.

| Step | Module | Contract | State |
|---|---|---|---|
| 4.1 | `core/gods_eye.py` | Four real keyless feeds (OpenSky, USGS, CelesTrak TLEs, Open-Meteo) at explicit coordinates; source attribution; no invented contacts | done |
| 4.2 | `plugins/gods_eye.py` | Voice tool with a structured review; short spoken answer; never raises | done |
| 4.3 | Phone UI | Compact, no-wrap header icons for speaker, console and settings on 320 px phones in both the PWA and the bundled APK shell | done |
| 4.4 | Docs | Email-only contact in `readme.md`; MIT attribution and capability boundary recorded | done |
| 4.5 | Tests + local commit | `tests/run_all.py` printed `ALL_OK` before the local commit | done |

Contracts and security assessment: `docs/EXPANSION_GODSEYE.md`.

Increment 4 boundary, stated plainly: no Cesium, Vue, npm dependency, globe
renderer, camera surface, cockpit, FLIR, vessel feed or person tracking is
added. Satellite passes are **not** computed from TLEs. A failed provider is
reported as unavailable rather than filled with plausible data. Coordinates
are supplied by the caller; the bridge never reads device geolocation.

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
