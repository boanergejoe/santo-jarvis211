# Dependency-aware roadmap

Status is based on this branch. "Done" means code exists and has an offline
test; it does not mean physical-device sign-off or user-owned configuration.
Each done phase has one local commit. No push, tag or release without explicit
approval; never retag `v1.1.13`–`v1.1.16`.

## Phase 0 — Audit and foundation (done, commit `6ba8808`)

1. Read-only audit of repository, UI, backend/AI and 12-module wiring.
2. Fix `automation.attach()` preserving the routines host + regression test.
3. Add safe `plugins/_whatsapp_core.py`; remove blind WhatsApp fallback + tests.
4. Add trusted source context; propagate it from ingress to screen agent + tests.
5. Add `core/ollama.py` and `plugins/ollama_manager.py` + offline tests.
6. Produce the documentation package.
7. Run the full suite and commit locally (no push/tag/release).

## Phase 1 — Local intelligence router (done, commit `4f0032a`)

**Depends on:** Phase 0, existing provider registry.

- `core/router.py` ranks providers by task and hard capability; a model that
  does not report a capability is skipped, never assumed capable.
- Stored Ollama category defaults are consumed by `core.gemini` one-shot calls
  and by the pipeline LLM slot; the panel's stored config is not mutated.
- `plugins/model_router.py` exposes a read-only `status/plan/recommend` surface.
- Tests: 12 offline tests in `tests/test_model_router.py`, including a provider
  without vision being skipped and defaults reaching both call sites.

## Phase 2 — Holographic workspace (done, commit `4464e9e`)

**Depends on:** Phase 1 for live model/status panels.

- `gui/neural.py` draws the twelve-module map as a fourth HUD style. Nodes are
  clickable and explain their module; motion freezes under the desktop
  reduced-motion switch (mobile CSS already honours `prefers-reduced-motion`).
- `gui/panels.py` provides `FloatingPanel` and `PanelManager`: move, resize,
  organise, minimise, restore and close. Tools call `player.show_panel()` and
  the widget is built in a Qt-thread slot.
- `gui/workspace_panels.py` adds an app launcher (explicit click, no shell) and
  a read-only file explorer with open/copy-path. No file content leaves the
  machine.
- Tests: 10 offscreen Qt tests in `tests/test_hologram_ui.py` plus the existing
  `test_desktop_console.py` smoke test.
- Still open: the mobile Canvas2D twin of the network and HUD model-load/latency
  telemetry.

## Phase 3 — Second Brain vectors and memory control (done in this branch)

**Depends on:** Phase 0 config manager, Phase 1 Ollama routing, existing panel
thread-safe signals.

- `core/embeddings.py` uses the configured local Ollama `/api/embed` model when
  available, otherwise a deterministic 384-dim feature hash. The hash is
  explicitly lexical, not semantic; `status()` reports which backend ran.
- `core/second_brain.py` extracts text from PDF/DOCX/XLSX/CSV/images with
  already-declared libraries, stores compact base64 float32 vectors alongside
  the old index shape, and offers `hybrid` (default), `keyword` and `semantic`
  search. Hybrid requires a lexical hit and lets the vector only reorder those
  hits. `answer()` returns locally built citations from the exact untrusted
  excerpts given to the model; a missing model answer returns excerpts.
- Document APIs: `documents()`, `update_document()`, `remove_document()` and a
  deterministic `graph()` snapshot for `gui.neural.NeuralLayer.set_graph()`.
- `memory/memory_manager.py` gains inspect/correct/delete/export workflows;
  `plugins/memory_control.py` gate every mutation through `core.confirm`, so a
  model-written `confirmed=yes` cannot replace or delete a fact.
- Tests: 11 Second Brain tests, Ollama embedding-route tests and 7 memory
  workflow tests, all offline.
- Still open: scanned-PDF OCR (needs a declared library or an external tool),
  user-owned Second Brain folder, and a wired Second Brain graph panel.

## Phase 4 — VoiceStudio real integration (done in this branch)

**Depends on:** Phase 3 memory/consent patterns and the real external service.

- `core/voice_studio.py` now defaults to `http://127.0.0.1:3900` and uses the
  real shapes: OpenAI `POST /v1/audio/speech` (`input`, `voice`,
  `response_format=pcm`, optional `model`, documented `speed`, optional
  `instruct`) and multipart `POST /v1/audio/transcriptions`; ElevenLabs
  `POST /elevenlabs/v1/text-to-speech/{voice}` and multipart
  `POST /elevenlabs/v1/voices/add`. CLI mode keeps user-supplied
  `voicestudio speak` / `voicestudio voices clone` templates.
- Raw PCM is 24 kHz 16-bit LE mono. Language is not sent to the OpenAI speech
  route; volume is not sent at all. A missing voice-listing route reports
  "set the voice explicitly" rather than a broken service.
- The service stays external: no bundled weights, no code vendoring (AGPL-3.0),
  no secrets in the repo. Cloning keeps its own fresh on-screen Yes every call;
  a model-written `confirmed` is ignored.
- `VoiceStudioTTS.interrupt()` cuts chunks between ~50 ms buffers; the plugin's
  `speak` action shows text when synthesis fails, and `transcribe` reads only a
  local file. 26 offline tests patch HTTP/CLI. Local barge-in in `main.py`
  remains disabled until real-hardware echo QA — reported as pending, not done.

## Phase 5 — Automation observe-plan-act-verify (done in this branch)

**Depends on:** Phase 0 event bus and task engine.

- The research task engine already enforces PLAN → INVESTIGATE → REVIEW →
  WRITE → VERIFY; the screen goal loop observes, plans one element action, acts
  through `screenact` and checks the next screen. `tick()` still does not poll
  event triggers.
- `core.event_bus` keeps a bounded (200) redacted history and a bounded (100)
  dead-letter queue. A failed callback is recorded with its original redacted
  event; `redeliver(dead_id)` retries only that subscriber and keeps the letter
  on failure. Secrets in data/errors are redacted before either is stored.
- The file watcher now emits `file.removed` as well as `file.changed`, and a
  vanished folder is not misreported as a mass deletion. Event → routine
  results go through `automation.event_log()` (50 lines, no event data).
- Screen goals gained `start_goal()` / `stop_goal()` / `goal_status()`: a
  thread-safe stop Event is checked before each screen read and action; the
  plugin returns a goal id immediately and reports bounded progress. Stopping
  never claims to undo an in-flight click or retract a shown confirmation.
- Tests: 18 event/automation tests and 19 screen-agent tests, all offline.

## Phase 6 — MCP discovery and dashboard (done in this branch)

**Depends on:** Phase 0 confirm gate and existing `core.mcp`.

- `core.mcp` now exposes `tool_catalog()` and `catalog()` with structured tool
  names/descriptions, cached `tools/list` per process, and a bounded
  `mcp:<server>:<tool>` identity for central policy. `status()` still redacts
  environment values; no server command, args or env is accepted from a call.
- Per-tool enablement lives under `plugin_config["mcp_tools"]["tool_policy"]`.
  Unknown tools default to enabled; a disabled tool is refused before a server
  process starts. Voice/plugin policy writes use `core.confirm`; a direct
  checkbox click in the HUD panel is its own human consent.
- `plugins/mcp_tools.py` gained `discover`, `enable` and `disable`. Every
  `call` still uses a fresh unforgeable Yes, ignores model `confirmed`, and now
  enforces central `deny` for the specific MCP tool before showing the banner.
  A central `confirm` decision adds no second banner.
- `gui/mcp_panel.py` is a Qt-thread-only structured view. Discovery can start
  local servers, so it runs on a worker thread; `JarvisUI.show_mcp_tools()`
  only emits a signal and the `MainWindow` slot builds the widget.
- Tests: 16 offline MCP tests plus three offscreen Qt tests for the panel and
  signal wiring. No real MCP server, network or widget is created by them.

## Phase 7 — Security dashboard and credentials (done in this branch)

**Depends on:** Phase 0 access policy and device pairing.

- `core.access_policy.rules_snapshot()` returns live rules as bounded names and
  decisions; `status()` embeds it as `rules_list`. No argument values or audit
  payloads are exposed.
- `core.security.snapshot()` is the read-only dashboard view. It drops the
  pending-confirmation banner and local audit path that `status()` keeps for
  desktop diagnostics.
- `memory.config_manager.credentials_summary()` returns provider/plugin display
  names and configured booleans only — never values, field names or paths.
- `GET /api/desktop-settings` remains authenticated and `no-store` and now
  merges the security snapshot. The phone settings drawer renders the live rule
  list and names-only credentials as desktop-managed, read-only information.
- Device rename/revoke routes and the paired-device view were verified and
  documented in `docs/APIS.md`; no secret value is written to the repo.
- Tests: 18 offline policy/security tests, the authenticated shell-route check
  and browser assertions for the new phone settings fields.

## Phase 8 — Agent autonomy controls (done in this branch)

**Depends on:** Phase 5 task engine.

- `core.tasks` now exports `STOPPABLE = ACTIVE + ("paused",)`. `cancel()` and
  `cancel(finish=True)` accept paused tasks, so a held draft can be stopped or
  written up. The engine still stops cooperatively at the next model/tool
  boundary and never force-kills a process.
- The `background_tasks` tool includes paused work when no id is given for
  `finish`/`cancel`, and its description says both actions work on paused tasks.
- The Stark Console job rows now expose PAUSE/RESUME, FINISH and CANCEL beside
  OPEN. The click handlers accept Qt's `clicked(bool)` argument before their
  captured task — fixing a latent crash across the console's row buttons — and
  defer the row rebuild to the next event-loop turn.
- The text-only gateway keeps `/stop` as its cancellation path; it now covers
  paused drafts as well as running/queued work and waiting approvals.
- Tests: paused cancel/finish in `test_reference_gaps.py`, real offscreen button
  clicks in `test_desktop_console.py`, and `/stop` coverage in
  `test_gateway_phase2.py`.

## Phase 9 — Gesture completeness (done in this branch)

**Depends on:** Phase 2 scene objects.

- Individual synthetic-frame tests now cover pinch/grab, drag, double-pinch,
  flick/throw, two-hand zoom **and** rotation separately, peace reset, two-palm
  tidy into a grid, palm-to-fist force `pull`, pointing, and 3D-prop twist and
  explode. Existing tests cover combinations and the allow-listed scene actions.
- False activation: a single pinch frame cannot earn a grab (`PINCH_EARN = 2`
  after three tracked frames), and a still two-hand pair emits no zoom/rotate.
  Peace and tidy cooldowns are asserted with repeat sweeps; the peace hold
  counter now re-arms after a cooldown refusal instead of sticking at eight.
- Timing is measured from the explicit synthetic clock, so the reported latency
  is state-machine latency (pinch grab on frame 5 ≈ 165 ms, peace on frame 8
  ≈ 264 ms at the test's 33 ms step). **This is not real webcam latency.**
- Confidence is stated honestly: MediaPipe detection/presence/tracking gates are
  explicit constants at 0.6; the OpenCV fallback emits no numeric confidence
  score and none is invented. `clamp_sensitivity()` and `min_contour_area()`
  make the sensitivity mapping testable, including the 0 value that the old
  `or 0.5` idiom silently replaced with the default.
- Camera indicator and disable controls are present on both surfaces: the
  desktop console shows Camera: running/error/off and has ARM/DISARM/TEST WAVE,
  a webcam checkbox and a sensitivity slider; the phone console has the same
  status line, arm/disarm/test buttons, checkbox and slider. An offscreen Qt
  test asserts the desktop controls and indicator text.
- **Still pending:** real-camera calibration, false-activation rates and
  end-to-end latency on physical hardware. Synthetic tests cannot certify a
  webcam, lighting, or a particular MediaPipe model file.

## Phase 10 — Cleanup and hardening (documentation only)

**Depends on:** explicit user approval for removals.

- **Decision:** keep all duplicate/dead surfaces; delete nothing. The stale
  note about a dormant `Reactor3D._paint_core()` was corrected:
  `gui/reactor.py` `Reactor3D` is live in `gui/hud.py`, while the unused method
  is `gui/hud.py` `_paint_core()`. `core/llm_client.py`, `core/stt.py`,
  `core/tts.py`, `core/avatar.py` and `plugins/telegram_bridge.py` stay as
  documented reference/tested surfaces; `gateway/` remains the supported
  Telegram path.
- Resolve central `confirm` asymmetry without losing async tool results.
  **Open:** central `confirm` is still not enforced on the voice tool path;
  sensitive tools keep their own gates. Changing this needs async-result design
  work and is deliberately deferred, not claimed as fixed.
- Consider a single pending confirmation per source instead of globally.
  **Open:** one global pending key remains by design.
- Fill user-owned placeholders (bot username, country, spending cap).
  **Open:** these are user-supplied values and must never be invented.

## Phase 11 — Production testing, device QA and deployment (report done)

**Depends on:** Phases 1–10.

- Full suite green before every local commit (`ALL_OK`, exit `0`).
- Deployment docs and environment templates are in `docs/DEPLOYMENT.md`.
- The final acceptance report is `docs/ACCEPTANCE.md`: completed features,
  incomplete features, known limitations, security considerations, installation
  and deployment.
- Physical Android remote/standalone sign-off and iPhone/iPad Safari sign-off
  remain **pending** and are recorded as such in the report.
- Local commit only; push/tag/release need explicit approval. No new tag was
  created and `v1.1.13`–`v1.1.16` were not touched.

## Phase 12 — Engineering and holographic expansion (done locally)

**Depends on:** Phases 1–11, explicit user decisions for this expansion.

Dependency decision: **existing libraries only**. `requirements.txt` stays
unchanged. Build123D, OpenCascade/OCP and Three.js are not installed or bundled.
The equivalent local implementation is:

- deterministic parametric primitives and assemblies in pure Python/numpy;
- STL, 3MF and SVG writers using the standard library plus already-declared
  Pillow/numpy where useful;
- a bounded STEP AP203 faceted B-rep writer for generated models. It is a real
  faceted STEP artifact, not a full NURBS/kernel export and not OpenCascade
  parity; the limitation is documented in the acceptance report;
- dependency-free Canvas2D interactive previews on desktop and mobile, with a
  Three.js-style orbit/pan/zoom interaction model implemented locally.

Stages, in dependency order. Each green stage gets one local commit; nothing is
pushed, tagged or released without explicit approval.

1. **Project Lab foundation and CAD core (done, commit `aaaac57`)** — persistent
   project documents with brief, plan, parts, files, ideas, models, code, notes,
   tests and version history; deterministic parametric primitives; validation;
   BOM; STL/3MF/SVG/STEP exporters; seven offline tests. No new memory store or
   orchestrator: project artifacts live under `memory/project_lab` using the
   atomic task-store helpers, and long work stays on `core.tasks`. The action
   is auto-discovered, so no central registry edit is needed.
2. **Voice/natural-language integration (done in Stage 1, commit `aaaac57`)** —
   the auto-discovered `project_lab` action creates and modifies projects through
   `core.gemini` with a deterministic local fallback, keeps report/export writes
   behind a fresh on-screen Yes, ignores model-written `confirmed`, and returns
   short spoken results.
3. **Holographic state machine and engineering surface (done, commit `34591ad`)** —
   `core/states.py` is the shared Qt-free vocabulary; the Qt HUD, reactor, state
   chip and system overlay plus the phone Canvas2D twin all read its profiles.
   Tool states get a short on-screen hold, and desktop state changes mirror to
   the phone as `status`. `gui/engineering_panel.py` is a thread-safe preview
   with orbit/zoom/pan, exploded view and version comparison; `JarvisUI` exposes
   `show_engineering(snapshot)` and Project Lab emits plain mesh data. Tests:
   nine offscreen state/panel/bridge tests plus browser assertions for every new
   state and WAKE visibility.
4. **Branding and responsive assets (done, commit `242b127`)** —
   `assets/branding/santo.svg` is the single identity master;
   `core/brand_assets.py` mirrors its geometry with Pillow (already declared)
   and deterministically regenerates 21 shipped targets: 1024/512 PNG masters,
   PWA 192/512/180 icons, maskable icons, the SVG itself, desktop ICO/ICNS/PNG,
   and Android mipmap densities including round launcher art. The PWA manifest,
   iOS touch icon, service-worker shell (`santo-shell-v12`), dashboard routes,
   desktop shortcut and Gradle copy task all use that one set. `setup.py
   --check` reports missing assets and `setup.py --generate-assets` rebuilds
   them offline; no new dependency, Qt or network call. Five offline tests
   prove determinism, byte equality with the shipped icons and cross-shell
   agreement.
5. **Acceptance package (done in this local commit)** — the offline action
   test exercises request → project → brief/plan → model → preview snapshot →
   modify → validate → export; the Qt test exercises the preview and state
   bridge; `docs/ACCEPTANCE.md` records the chain, commit hashes and gaps; the
   architecture, module, API, deployment, dependency and install documents were
   updated. Final full suite: `ALL_OK`, exit `0`.

All implementation is local-only. Physical-device sign-off, real spoken-input
QA on those devices, real webcam latency, external service credentials and full
kernel-grade CAD parity remain honest gaps, not claimed by offline tests. No
push, tag or release was made; `v1.1.13`–`v1.1.16` were not touched.
