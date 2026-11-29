# Module technical design

This is the Phase 3 contract for each module in `docs/ARCHITECTURE.md`. All APIs
are Python functions unless an HTTP path is named. Error outputs use
`core.outcome` vocabulary: `status=done`, `started`, `unverified`, `failed`,
`ask`. A `failed` result says what did not happen and why.

## 1. SANTO Core

- **Responsibilities:** session lifecycle, tool dispatch, thread boundaries,
  speech state, shutdown summary.
- **Dependencies:** `ui.py`, `gui/`, `main.py`, asyncio loop, Gemini Live or
  pipeline engine.
- **APIs:** `_execute_tool(fc)`, `_run_tool_for_plugin(name, params)`,
  `speak()`, `wake()`, `run()`.
- **I/O:** model `FunctionCall` in; `FunctionResponse` / spoken text out.
- **State:** in-memory `_tool_source`, session log, undo stack; persisted via
  `memory/config_manager.py`.
- **Auth:** central `access_policy` deny gate; confirmation remains with each
  sensitive tool so async results can still return to this conversation.
- **Errors:** exceptions are caught, printed and turned into tool responses;
  never propagated into the Qt thread.
- **Tests:** `tests/test_confirm_gate.py`, `tests/test_desktop_console.py`,
  `tests/test_hud_audio_triage.py`.

## 2. AI Model Manager

- **Files:** `core/ollama.py`, `plugins/ollama_manager.py`.
- **Responsibilities:** connection test, native Ollama API client, installed
  model list, `show`, streaming `pull`, `delete`, active-model switch, per-job
  defaults, parameter whitelist, capability and resource reporting.
- **Dependencies:** stdlib `urllib`, existing `memory.config_manager`;
  `psutil` only for optional host RAM/CPU. No Qt, no new dependency.
- **APIs:** `config()`, `save_config()`, `endpoint()`, `ping()`, `models()`,
  `show()`, `capabilities()`, `pull()`, `delete()`, `running()`, `resources()`,
  `set_active_model()`, `set_default()`, `status()`.
- **Wire formats:** Ollama `/api/tags`, `/api/show`, `/api/pull` (NDJSON),
  `/api/delete`, `/api/ps`; JSON objects in, normalised dicts out.
- **State:** `plugin_config["ollama_manager"]` and
  `providers.creds["openai_compat@ollama"].model`.
- **Auth/security:** loopback by default; remote host requires explicit
  `local_only=false` and a valid http(s) URL without embedded credentials;
  no prompts, files or keys are sent to Ollama.
- **Errors:** `OllamaError` with a bounded human-readable cause; a streamed
  pull must end in `status=success` before it reports success.
- **Confirmation:** `pull`, `delete`, `switch`, `set_default`, `configure` each
  call `core.confirm.request` with a fresh key; model `confirmed` is ignored.
- **Tests:** `tests/test_ollama_manager.py` (11 offline tests).

### Task router

- **Files:** `core/router.py`, `plugins/model_router.py`.
- **Responsibilities:** map a task to a ranked provider/model, using the
  user's job-specific provider preference first and the Ollama category
  default second; explain why a candidate was skipped.
- **APIs:** `plan(task)`, `recommend(task)`, `config_for(provider, task, cfg)`,
  `ollama_default(task)`, `status()`, `clear_cache()`.
- **I/O:** task name in; ordered `Candidate(provider, model, source, capable,
  reason)` out. No prompt, file or key is sent anywhere by routing itself.
- **Auth/safety:** hard gates (`vision`, `tools`, `embeddings`,
  `grounded_search`) require an explicit True from a declaration or the model;
  unknown is never yes. Capability answers are cached for 60 seconds and a
  check is bounded. The plugin is read-only; changing a default stays in
  `ollama_manager` behind a fresh confirmation.
- **Wiring:** `core.gemini.call()` passes the tier's task to `_provider_call`,
  which builds provider settings through `config_for()`; the pipeline engine's
  LLM slot does the same with `conversation`.
- **Tests:** `tests/test_model_router.py` (12 offline tests).

## 3. Local Inference Engine

- **Files:** `providers/engine_pipeline.py`, `providers/llm_openai.py`,
  `core/gemini.py`, `providers/registry.py`.
- **Responsibilities:** one-shot fallback ladder and the Live-shaped
  STT→LLM→TTS conversation engine.
- **APIs:** `gemini.text/as_json/call`, `registry.discover/build`,
  `PipelineEngine` session interface.
- **I/O:** text/audio frames in, streamed text/audio and tool calls out.
- **State:** provider config under `providers.creds`, pipeline slot map,
  sidecar and coding provider ids.
- **Auth:** provider keys from `config/api_keys.json` only; Ollama needs none.
- **Errors:** cooldowns and fallback rungs; provider failures are reported,
  not assumed successful.
- **Tests:** `python -m providers._tests`, `tests/test_stark_plugins.py`.

## 4. Voice Processing Engine

- **Files:** `providers/stt_whisper.py`, `providers/tts_piper.py`,
  `providers/tts_system.py`, `providers/tts_elevenlabs.py`,
  `providers/tts_voicestudio.py`, `core/voice_studio.py`.
- **Responsibilities:** hearing and speaking, 16 kHz PCM in / 24 kHz out,
  VoiceStudio as an external adapter only.
- **I/O:** PCM frames, voice ids, synthesis status; secrets stored as an
  environment-variable *name*, never a value.
- **VoiceStudio routes:** default origin `http://127.0.0.1:3900`. OpenAI
  family: `POST /v1/audio/speech` (`input`, `voice`, `response_format=pcm`,
  optional `model`, documented `speed`, optional `instruct` for pitch/style)
  and `POST /v1/audio/transcriptions` (multipart file, optional `model` and
  `language`). ElevenLabs family: `POST /elevenlabs/v1/text-to-speech/{voice}`
  (`text`, optional `model_id`) and multipart `POST
  /elevenlabs/v1/voices/add` (`name`, `files`). CLI mode uses a user-supplied
  `voicestudio speak` / `voicestudio voices clone --name --audio` template.
  Language is not sent to the OpenAI speech route; volume has no documented
  field and is not offered. A missing voice-listing route is reported
  honestly, not treated as a broken service.
- **Auth/security:** clone always uses `confirm.request` with a fresh key; a
  model-written `confirmed` is ignored. Sample files are bounded in count and
  size; CLI cloning accepts one sample. Secrets live in an environment
  variable named in config, and all error text passes through redaction. No
  weights or service code are vendored (the service is AGPL-3.0).
- **Interruption/fallback:** `VoiceStudioTTS.interrupt()` sets a stop Event
  checked between ~50 ms PCM chunks. The plugin's `speak` action falls back to
  a text panel when synthesis fails. Local barge-in inside `main.py` remains
  off until real-hardware echo QA; do not claim it as verified.
- **Errors:** adapter status redacts live secrets; missing extras disable one
  provider rather than the app.
- **Tests:** `tests/test_voice_studio.py` (26 offline tests with patched
  HTTP/CLI, including STT, route shapes, clone gate and interruption),
  provider self-tests.

## 5. Gesture Recognition Engine

- **Files:** `core/gesture_vision.py`, `core/gesture_space.py`,
  `plugins/hand_gestures.py`, `gui/gesture_stage.py`.
- **Responsibilities:** optional MediaPipe landmarks with OpenCV fallback,
  gesture classification, explicit confidence gates, debounce, cooldown,
  multi-hand state, interpolation, folder/note cards, synthetic test input, and
  a clamp/sensitivity helper shared by the scene and one-contour paths.
- **Dependencies:** `SANTO_HAND_MODEL`; no footage leaves the machine; no new
  library is installed by this module.
- **I/O:** frames or synthetic landmarks → `SceneSnapshot` → Qt painting.
- **Auth/safety:** camera controls and indicator; destructive actions require
  ordinary confirmation and are never gesture-only. Pointing is reported as a
  pose only — it does not grab, and there is no gesture-only action mapping.
- **Errors:** degraded/No-camera states are reported, not hidden.
- **Tests:** `tests/test_hand_gestures.py` (7 tests) and
  `tests/test_holo_gestures.py` (19 tests) cover individual gestures and
  combinations, false activation, peace/tidy cooldowns, synthetic-clock latency
  and sensitivity clamping; `tests/test_desktop_console.py` asserts the camera
  indicator, disable buttons and sensitivity slider. Real-camera calibration
  and latency remain physical QA.

## 6. Holographic Visualization Engine

- **Files:** `core/hologram.py`, `gui/hud.py`, `gui/reactor.py`,
  `gui/neural.py`, `gui/panels.py`, `gui/workspace_panels.py`,
  `gui/gesture_stage.py`, `mobile/avatar.js`.
- **Responsibilities:** audio-reactive Arc Reactor / head / hub projections,
  glow, scanlines, orbiting nodes, mobile Canvas2D twin; clickable twelve-module
  network; general floating panels with launcher and read-only file explorer.
- **Dependencies:** PyQt6 + numpy; no WebGL/GPU requirement, no new library.
- **I/O:** one smoothed audio level and state → QPainter commands. Panel requests
  from worker threads arrive through `MainWindow._panel_sig`.
- **State:** `hud_style` (`face`, `core`, `dual`, `neural`), `reduced_motion`
  and `launcher_apps` in config; UI scale. Panel geometry is session-scoped.
- **Errors:** painting skips cleanly on a zero-size device; hidden/minimised
  windows throttle or skip repaint; unknown panel keys are logged, not built.
- **Safety:** the file view is read-only and the launcher uses
  `QProcess.startDetached` with no shell; a click is the explicit approval. No
  file content or app list is sent anywhere.
- **Gaps:** mobile Canvas2D twin of the network, model-load/latency telemetry,
  and a dedicated Second Brain network panel.
- **Tests:** `tests/test_hologram_portrait.py`, `tests/test_pwa_browser.py`,
  `tests/test_hologram_ui.py` (10 offscreen Qt tests).

## 7. AI Second Brain

- **Files:** `core/second_brain.py`, `core/embeddings.py`,
  `plugins/second_brain.py`.
- **Responsibilities:** index a user-authorised folder, extract text from
  PDF/DOCX/XLSX/CSV/images with already-declared libraries, add compact vectors,
  retrieve with hybrid/keyword/semantic search, answer from cited excerpts and
  expose a document graph.
- **APIs:** `index_folder()`, `search(query, limit, mode)`, `answer()`,
  `ask()`, `documents()`, `update_document()`, `remove_document()`, `graph()`,
  `status()`; `embeddings.embed()`, `encode()`, `decode()`, `cosine()`, `status()`.
- **I/O:** folder path → `memory/second_brain_index.json`; atomic writes via
  `os.replace`. The index keeps the old JSON shape and adds `embedding`,
  `embedding_backend` and `kind` fields — no migration is needed and an old
  index stays lexical-searchable.
- **Auth/security:** local filesystem only; no Qt and no hosted embedding
  provider. Vectors come from the configured local Ollama `/api/embed` endpoint
  when an embedding model is set, otherwise from a deterministic 384-dimension
  feature hash. The hash is lexical, not semantic, and `status()` says which
  backend ran. Tesseract is required for image text; scanned-PDF OCR is not
  available with the declared libraries. Document text is wrapped with
  `core.outcome.untrusted("file", ...)` before it reaches a model, and citations
  are built locally from the exact numbered excerpts supplied to it.
- **Search contract:** `hybrid` (default) requires a lexical hit and uses the
  vector only to reorder those hits; if nothing matched lexically it falls back
  to vector ranking. `keyword` and `semantic` are explicit alternatives. An
  unknown mode is treated as `hybrid`.
- **Errors:** corrupt index is treated as empty; a failed embedding batch is
  left without vectors; a missing model answer returns the excerpts themselves.
- **Tests:** `tests/test_second_brain.py` (11 offline tests),
  `tests/test_ollama_manager.py` (embedding-route tests).

## 8. Computer Automation Agent

- **Files:** `plugins/screen_agent.py`, `plugins/_screen_agent_core.py`,
  `core/screenview.py`, `core/screenact.py`, `actions/computer_control.py`.
- **Responsibilities:** accessibility-first click/type/press/scroll and bounded
  goal loops. Element ids come from the tree, never from a model's pixel guess.
- **APIs:** `perform()`, `inspect()`, `run_goal()` (synchronous), `start_goal()`
  (worker thread), `stop_goal(gid="")`, `goal_status(gid="")`; plugin actions
  `status | inspect | click | type | press | scroll | run_goal | goal_status | stop`.
- **I/O:** action + element name/id → `Act` result → `outcome` line.
- **Auth:** central policy uses `access_policy.current_source()`, set by the
  orchestrator; sensitive actions use a fresh confirmation. Private messaging
  apps are deny-listed; personal WhatsApp has no blind typing path.
- **Agent controls:** `start_goal()` returns `status=started` with an id at
  once. `stop_goal()` sets a thread-safe Event checked before the next screen
  read and the next action; it reports "before the next action", never a claim
  that an in-flight click was undone. `goal_status()` returns bounded, read-only
  state (running/stopping/stopped/finished, steps, short result) for the voice
  and panel surfaces. No Qt is created or touched on the worker thread. A
  confirmation already on screen is not silently retracted by `stop`.
- **Errors:** protected fields, missing elements and app mismatches return
  `ask`/`failed` without acting.
- **Tests:** `tests/test_screen_agent.py` (19 offline tests including stop,
  status and immediate-start behaviour).

## 9. MCP Integration Gateway

- **Files:** `core/mcp.py`, `plugins/mcp_tools.py`, `gui/mcp_panel.py`,
  `gui/window.py`, `ui.py`.
- **Responsibilities:** config-owned stdio MCP servers, structured discovery,
  per-tool enablement and calls. No server is invented by the app.
- **APIs:** `mcp.catalog()`, `mcp.tool_catalog()`, `mcp.policy_tool()`,
  `mcp.tool_enabled()`, `mcp.set_tool_enabled()`; plugin actions
  `status | servers | tools | discover | enable | disable | call`.
- **I/O:** server/tool name + JSON args → result; `catalog()` returns
  `{"servers": [{"name", "command", "connected", "tools": [{"name",
  "description", "enabled", "reason"}], "error"}], "error"}`.
- **Auth:** server definitions come from config, never from the model.
  Discovery runs on a worker thread; `JarvisUI.show_mcp_tools()` only emits a
  signal and `MCPPanel` is built on the Qt thread. A checkbox click is direct
  human consent for a policy write; voice/plugin `enable`/`disable` goes
  through `core.confirm`. Every call still gets a fresh on-screen Yes. Central
  `deny` is checked for the specific `mcp:<server>:<tool>` identity before the
  confirmation is shown; the source is the orchestrator's `ContextVar`, never
  a model-written argument. A `confirm` decision adds no second banner.
- **State:** `plugin_config["mcp_tools"]["tool_policy"]` maps `server.tool` to
  `{"enabled": bool}`. Unknown tools are enabled; a disabled tool is refused
  before its server process is started. `tools/list` is cached per process.
- **Errors:** invalid names and dead servers fail closed with a short cause;
  environment values are redacted from status, logs and error strings.
- **Tests:** `tests/test_mcp_tools.py` (16 offline tests covering discovery,
  policy identity, disable-before-start and the confirm gate) plus three
  offscreen Qt tests for the panel and signal wiring in
  `tests/test_hologram_ui.py`.

## 10. Memory Management Engine

- **Files:** `memory/memory_manager.py`, `plugins/memory_control.py`.
- **Responsibilities:** long-term facts, bounded prompt formatting, session
  summaries, recall/forget tools, and the inspect/correct/delete/export
  workflows exposed to voice and the panel.
- **APIs:** `remember()`, `forget()`, `search_memory()`, `save_session_summary()`,
  `inspect_memory()`, `correct_memory()`, `delete_memory()`, `export_memory()`,
  `all_entries_for_ui()`.
- **I/O:** category/key/value → `memory/long_term.json`; search strings in,
  short snippets out. `export_memory()` writes JSON atomically to a local path
  chosen at request time and refuses to overwrite an existing file.
- **Auth/security:** local process only; content leaving the machine happens
  only when the assistant is given a prompt and the user has chosen a cloud
  model. Correction, deletion and export go through `core.confirm.request` with
  a fresh key; a model-written `confirmed` argument cannot bypass the on-screen
  Yes and a headless call with no UI bound refuses rather than writing silently.
- **Errors:** corrupt JSON is treated as empty; writes are atomic and bounded in
  size; a missing or unknown category/key reports an error and changes nothing.
- **Tests:** `tests/test_memory_workflows.py` (7 offline tests),
  `tests/test_reference_gaps.py` and session-summary checks.

## 11. Security and Permissions Engine

- **Files:** `core/access_policy.py`, `core/confirm.py`, `core/security.py`,
  `plugins/permission_policy.py`, `memory/config_manager.py`,
  `dashboard/server.py`, `mobile/index.html`, `mobile/core.js`.
- **Responsibilities:** allow/confirm/deny authority, source roles, specificity
  rules, unforgeable confirmation, redacted audit, and a read-only security
  view for the phone.
- **APIs:** `access_policy.decide()`, `guard()`, `rules_snapshot()`, `status()`;
  `security.status()`, `security.snapshot()`;
  `config_manager.credentials_summary()`, `desktop_settings_summary()`.
- **I/O:** `decide(source, tool, params)` and `guard(...)`; policy config in
  `plugin_config["permission_policy"]`. `rules_snapshot()` returns live rules
  as bounded names and decisions, never argument values.
- **Auth:** default permissive so installation changes nothing; rules are
  opt-in. Trusted source is a `ContextVar`, never a tool argument. Every policy
  write goes through `core.confirm` with a fresh key; the dashboard view is
  read-only.
- **Phone wiring:** `GET /api/desktop-settings` returns `no-store` and merges
  `security.snapshot()` into the existing desktop settings payload. The phone
  settings drawer shows policy state, the live rule list and a names-only
  credential inventory. `snapshot()` omits pending-banner text and the local
  audit path; `credentials_summary()` emits display names and configured
  booleans only — never values, field names or file paths.
- **Errors:** corrupt config falls back to allow; confirmation without UI
  refuses rather than acting headless. A missing security snapshot degrades to
  an empty object, never a failed settings request.
- **Tests:** `tests/test_access_policy.py` (18 tests including live rules and
  names-only credentials), `tests/test_confirm_gate.py`,
  `tests/test_shell_routes.py` and `tests/test_pwa_browser.py`.

## 12. Workflow Automation Engine

- **Files:** `core/event_bus.py`, `core/automation.py`,
  `core/routines/engine.py`, `core/tasks/engine.py`, `plugins/event_file.py`,
  `actions/routines.py`, `actions/background_tasks.py`, `gui/console.py`,
  `gateway/assistant/tasks.py`, `gateway/telegram/bot.py`.
- **Responsibilities:** publish/subscribe with dedupe/rate limits, `Path.stat()`
  file polling, event/time/startup/idle routines, long-running tasks with
  budgets and checkpoints, and observable delivery results.
- **APIs:** `event_bus.publish()`, `history()`, `dead_letters()`,
  `redeliver(dead_id)`, `clear_dead()`; `automation.event_log()`,
  `automation.status()`; `TaskEngine.pause()`, `resume()`, `cancel(finish=)`,
  `steer()`, `clear_transcript()`. `core.tasks.STOPPABLE` is
  `ACTIVE + ("paused",)` so held drafts can be stopped too.
- **I/O:** `Event(type, source, data)` → routine trigger → action/task →
  bounded result line in the log. The file watcher publishes `file.changed`
  for writes/additions and `file.removed` for deletions, coalesced after a
  quiet poll. A folder that disappears is not reported as a mass deletion.
- **State:** `plugin_config["event_triggers"]`, routine and task folders. In
  memory: 200 redacted accepted events, 100 redacted dead letters, 50
  event-result lines. Nothing is persisted with private file names or secrets.
- **Auth:** callbacks are Qt-free; `automation.attach()` preserves the routines
  host when a plugin only starts the watcher. Task controls are human actions:
  console PAUSE/RESUME/FINISH/CANCEL are direct clicks on the Qt thread, the
  `background_tasks` voice tool uses the engine surface, and the text-only
  gateway `/stop` cancels active and paused work plus waiting approvals. None
  of these force-kills a process or claims to undo an in-flight tool call.
- **Controls:** the Stark Console job rows offer PAUSE/RESUME, FINISH (write up
  saved rounds) and CANCEL (stop without a report). Row buttons accept Qt's
  `clicked(bool)` argument before their captured item, so the button cannot
  receive `False` in place of the task; the row is rebuilt on the next event
  loop turn rather than deleted inside its own click handler.
- **Errors/recovery:** one bad subscriber cannot break the publisher. A failed
  delivery is stored with a redacted error and its original redacted event;
  `redeliver()` retries that one subscriber and keeps the dead letter if it
  fails again. Event data and callback errors are redacted for tokens/secrets.
- **Tests:** `tests/test_event_automation.py` (18 offline tests covering
  retries, redaction, removals and result logging), `tests/test_reference_gaps.py`
  (pause/resume/clear plus cancel and finish on a paused task),
  `tests/test_desktop_console.py` (offscreen Qt click-through of the job
  controls) and `tests/test_gateway_phase2.py` (`/stop` coverage for paused
  drafts and pending approvals).

## 13. Project Lab and CAD core

- **Files:** `actions/project_lab.py`, `core/project_lab.py`, `core/cad/__init__.py`,
  `core/cad/mesh.py`, `core/cad/primitives.py`, `core/cad/validation.py`,
  `core/cad/exporters.py`, `memory/project_lab/`.
- **Responsibilities:** turn an engineering request into a project document, a
  brief, a phased plan, deterministic parametric parts, a BOM, validation
  results, version history and local exports. It is a tool action, not a second
  assistant, memory store or orchestrator.
- **APIs:** `project_lab(parameters, player=None, session_memory=None)` via the
  auto-discovered `TOOL`; `project_lab.create()`, `get()`, `require()`,
  `all_projects()`, `summary()`, `update()`, `append()`, `set_note()`,
  `save_model()`, `load_model()`, `export_path()`, `write_report()`, `set_root()`;
  `cad.build()`, `validate_mesh()`, `validate_assembly()`, `bom()`, `export_all()`
  and the four individual exporters.
- **I/O:** natural-language request plus explicit millimetre `spec`/`changes` in;
  short `core.outcome` result out. Documents live under
  `memory/project_lab/projects/`; meshes under `models/`; reports under
  `reports/`; exports under `exports/<project_id>/`. Writes use the task store's
  atomic JSON helpers and bounded 24-entry version snapshots.
- **Auth:** reports and exports call `core.confirm.request()` with a fresh key,
  check for an existing pending prompt and refuse to overwrite existing files.
  A model-written `confirmed` argument is never consulted. Requests are wrapped
  with `core.outcome.untrusted()` before entering a model prompt.
- **State:** `ENGINEERING` is emitted for create/model/modify/preview; export
  returns to `IDLE` only after the human gate completes. Unknown or missing
  dimensions become explicit assumptions/open questions, never invented ratings.
- **Errors:** a failed `core.gemini.as_json` call falls back to a deterministic
  brief, plan and small built-in spec; model or build exceptions become
  `outcome.failed(...)` lines. Export targets that already exist fail rather
  than overwrite.
- **Limits:** validation checks topology, bounds, signed volume and coarse AABB
  collisions only. `production_ready` is always `False`; STEP is a faceted
  AP203-style writer, not Build123D/OpenCascade parity or a slicer sign-off.
- **Tests:** `tests/test_project_lab.py` (7 offline tests: persistence, mesh
  volume, invalid meshes, BOM, all four exports, create fallback and
  modify/validate/export flow).

## 14. Holographic state vocabulary

- **Files:** `core/states.py`, `gui/window.py`, `ui.py`, `core/hologram.py`,
  `gui/reactor.py`, `gui/widgets.py`, `gui/hud.py`, `mobile/avatar.js`,
  `dashboard/protocol.py`.
- **Responsibilities:** one Qt-free vocabulary for what the hologram is doing,
  with visual/telemetry profiles and phone state names. It does not dispatch
  work; existing Qt signals and the phone socket remain the transports.
- **APIs:** `normalize_state()`, `profile()`, `is_active()`, `phone_state()`,
  `hold_ms()`, `HolographicStateMachine.transition()` / `snapshot()`;
  `JarvisUI.set_state()`.
- **I/O:** canonical states are `IDLE`, `LISTENING`, `THINKING`, `SPEAKING`,
  `RESEARCHING`, `ENGINEERING`, `EXECUTING`, `ERROR`; `SLEEPING`, `OFFLINE` and
  `MUTED` remain for quiet modes and WAKE. Legacy names such as `PROCESSING`
  normalize instead of disappearing.
- **State:** tool states hold for 2.2–4 s; a runner's immediate
  `LISTENING`/`THINKING`/`IDLE` reset is ignored during that hold. Speech,
  sleep and a newer tool state still take precedence. WAKE is shown only for
  `sleeping`/`offline`.
- **Errors:** an unknown state behaves as `IDLE` rather than raising; the
  state machine is lock-protected because worker tools call it off the Qt thread.
- **Tests:** `tests/test_engineering_ui.py` (state normalization, holds,
  reactor/state-chip/HUD rendering and the desktop-to-phone bridge) plus
  browser assertions for every new state and WAKE visibility.

## 15. Engineering preview panel

- **Files:** `gui/engineering_panel.py`, `gui/window.py`, `ui.py`.
- **Responsibilities:** render a Project Lab mesh snapshot on the Qt thread with
  orbit, zoom, pan, reset, exploded view and recorded-version comparison.
- **APIs:** `EngineeringPanel(snapshot)`, `load_snapshot()`, `snapshot()`,
  `set_reduced_motion()`; `EngineeringPreview.set_model()`, `set_compare()`,
  `set_exploded()`, `set_reduced_motion()`, `reset_view()`, `snapshot()` and the
  mouse/wheel handlers; `JarvisUI.show_engineering(snapshot)` and
  `MainWindow._show_engineering()`.
- **I/O:** plain dict/list/number mesh data from a worker tool; no Qt object ever
  crosses the thread boundary. The panel is opened or refreshed through
  `_engineering_sig`. The phone receives only a title/version/parts/triangles
  summary via `_to_phone("content", ...)`.
- **Auth:** none beyond the tool that opened it; the panel never starts a
  process or confirms an export.
- **Errors/recovery:** a missing or stale `engineering` panel is replaced by a
  fresh body; reduced motion freezes decorative animation; malformed snapshots
  are coerced to primitive values before the signal is emitted.
- **Tests:** `tests/test_engineering_ui.py` (offscreen orbit/pan/zoom/reset,
  version compare, exploded toggle, reduced motion, signal-to-panel path and
  phone summary).

## 16. Brand asset generator

- **Files:** `assets/branding/santo.svg`, `core/brand_assets.py`, `setup.py`,
  `config/santo.*`, `mobile/*icon*`, `mobile/santo.svg`,
  `android/app/src/main/res/mipmap-*`, `dashboard/server.py`.
- **Responsibilities:** keep one S.A.N.T.O identity for desktop, PWA and APK.
  The SVG is the design master; the Python module mirrors its geometry because
  Pillow does not render SVG.
- **APIs:** `render(size, maskable=False)`, `asset_paths(root)`,
  `generate_all(root)`, `missing(root)`; `python -m core.brand_assets`,
  `setup.py --generate-assets`, `setup.py --check`.
- **I/O:** 21 deterministic offline targets: 1024/512 PNG masters, PWA
  192/512/180 icons, maskable icons, the SVG copy, desktop ICO/ICNS/PNG and
  Android mipmap densities including round launcher art.
- **Auth/errors:** no network call, Qt widget or new dependency. Missing or
  truncated targets are reported by `setup.py --check`; generation never
  contacts a CDN and is idempotent.
- **Wiring:** manifest icons, iOS touch icon, service worker shell
  `santo-shell-v12`, dashboard `/santo.svg` and `/icon-180.png` routes, desktop
  shortcut and Gradle copy task all use this one set.
- **Tests:** `tests/test_brand_assets.py` (5 offline tests: master SVG, complete
  deterministic generation, byte equality with shipped icons, manifest/route/
  shell agreement and desktop/Android/setup wiring).

## Duplicate / dormant surfaces — purpose and consequence

| Item | Purpose today | Consequence of removal |
|---|---|---|
| `core/llm_client.py` | Early native Ollama client, now superseded by the OpenAI-compatible provider | Removes a dead `DEVNULL` subprocess path; no live caller. Document before deleting. |
| `core/stt.py`, `core/tts.py` | Legacy hearing/speaking implementations | No live caller; keep as reference until provider parity is signed off. |
| `gui/hud.py` `_paint_core()` | Defined but never called; `_paint_core_classic()` is the live flat-core fallback | Removing the unused method changes no rendered frame. `gui/reactor.py` `Reactor3D` is **not** dormant: `hud.py` constructs it, steps it and paints it; keep it. |
| `core/avatar.py` | Old measured-head renderer | `core/avatar_mesh.py` and `core/face_model.obj` must stay: they generate the PWA/APK mesh. |
| `plugins/telegram_bridge.py` | Second, config-stored Telegram surface, auto-enabled like every plugin; has its own allow-list tests | Use `gateway/` as the supported text-only bridge; removing it leaves one auth model but would also remove its tested safety path. |

**Decision recorded (Phase 10):** keep every item above. No file was deleted.
This is an explicit choice to preserve reference implementations and the
existing plugin/test surface; the two Telegram surfaces remain documented as
duplicates with `gateway/` as the supported path.
