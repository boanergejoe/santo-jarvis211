# Dependency-aware roadmap

Status is based on this branch. "Done" means code exists and has an offline
test; it does not mean physical-device sign-off.

## Phase 0 — Audit and foundation (done in this branch)

1. Read-only audit of repository, UI, backend/AI and 12-module wiring.
2. Fix `automation.attach()` preserving the routines host + regression test.
3. Add safe `plugins/_whatsapp_core.py`; remove blind WhatsApp fallback + tests.
4. Add trusted source context; propagate it from ingress to screen agent + tests.
5. Add `core/ollama.py` and `plugins/ollama_manager.py` + offline tests.
6. Produce this documentation package.
7. Run the full suite and commit locally (no push/tag/release).

## Phase 1 — Local intelligence router (done)

**Depends on:** Phase 0, existing provider registry.

- `core/router.py` ranks providers by task and hard capability; a model that
  does not report a capability is skipped, never assumed capable.
- Stored Ollama category defaults are consumed by `core.gemini` one-shot calls
  and by the pipeline LLM slot; the panel's stored config is not mutated.
- `plugins/model_router.py` exposes a read-only `status/plan/recommend` surface.
- Tests: 12 offline tests in `tests/test_model_router.py`, including a provider
  without vision being skipped and defaults reaching both call sites.
- Still open: HUD model-load status and latency display (Phase 2 UI work).

## Phase 2 — Holographic workspace

**Depends on:** Phase 1 for live model/status panels.

- Animated neural-network layer in `core/hologram.py` and the mobile Canvas2D
  twin, with a reduced-motion switch.
- General floating-panel manager: move, resize, organise, minimise, restore.
- Dedicated Second Brain, app launcher and file explorer panels using existing
  local tools; no webcam or filesystem contents leave the machine.
- Tests: Qt-thread signal tests, reduced-motion rendering, responsive layouts.

## Phase 3 — Gesture completeness

**Depends on:** Phase 2 scene objects.

- Individual tests for pinch, double pinch, drag, flick, two-hand zoom,
  rotation, peace sign, grid, palm-to-fist and pointing.
- Confidence, false-activation and latency measurements from synthetic input.
- Calibration and sensitivity controls; camera indicator and disable button.
- Tests: each gesture alone, in combination and under cooldown.

## Phase 4 — Cleanup and hardening

**Depends on:** explicit user approval for removals.

- Decide on dead/duplicate surfaces: `core/llm_client.py`, `core/stt.py`,
  `core/tts.py`, dormant `Reactor3D`, legacy `core/avatar.py`,
  `plugins/telegram_bridge.py`.
- Resolve central `confirm` asymmetry without losing async tool results.
- Consider single pending confirmation per source instead of globally.
- Fill user-owned placeholders (bot username, country, spending cap).

## Phase 5 — Device QA and deployment

**Depends on:** Phases 1–4.

- Physical Android remote and standalone sign-off; iPhone/iPad Safari sign-off.
- Deployment docs and environment templates in `docs/DEPLOYMENT.md`.
- Local commit only. Push, tag and release require explicit approval. Never
  retag `v1.1.13`–`v1.1.16`.
