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
- **Auth:** VoiceStudio clone always uses `confirm.request` with a fresh key.
- **Errors:** adapter status redacts live secrets; missing extras disable one
  provider rather than the app.
- **Tests:** `tests/test_voice_studio.py`, provider self-tests.

## 5. Gesture Recognition Engine

- **Files:** `core/gesture_vision.py`, `core/gesture_space.py`,
  `plugins/hand_gestures.py`, `gui/gesture_stage.py`.
- **Responsibilities:** optional MediaPipe landmarks with OpenCV fallback,
  gesture classification, confidence, debounce, cooldown, multi-hand state,
  interpolation, folder/note cards, synthetic test input.
- **Dependencies:** `SANTO_HAND_MODEL`; no footage leaves the machine; no new
  library is installed by this module.
- **I/O:** frames or synthetic landmarks → `SceneSnapshot` → Qt painting.
- **Auth/safety:** camera controls and indicator; destructive actions require
  ordinary confirmation and are never gesture-only.
- **Errors:** degraded/No-camera states are reported, not hidden.
- **Tests:** `tests/test_hand_gestures.py`, `tests/test_holo_gestures.py`.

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

- **Files:** `core/second_brain.py`, `plugins/second_brain.py`.
- **Responsibilities:** index a user folder, rank local text by tokens, answer
  from indexed snippets.
- **I/O:** folder path → `memory/second_brain_index.json`; `index_folder`,
  `search`, `ask`, `status`.
- **Auth:** local filesystem only; no network/Qt.
- **Errors:** corrupt index is treated as empty; no embeddings are implied.
- **Tests:** `tests/test_second_brain.py`.

## 8. Computer Automation Agent

- **Files:** `plugins/screen_agent.py`, `plugins/_screen_agent_core.py`,
  `core/screenview.py`, `core/screenact.py`, `actions/computer_control.py`.
- **Responsibilities:** accessibility-first click/type/press/scroll and bounded
  goal loops. Element ids come from the tree, never from a model's pixel guess.
- **I/O:** action + element name/id → `Act` result → `outcome` line.
- **Auth:** central policy uses `access_policy.current_source()`, set by the
  orchestrator; sensitive actions use a fresh confirmation. Private messaging
  apps are deny-listed; personal WhatsApp has no blind typing path.
- **Errors:** protected fields, missing elements and app mismatches return
  `ask`/`failed` without acting.
- **Tests:** `tests/test_screen_agent.py`.

## 9. MCP Integration Gateway

- **Files:** `core/mcp.py`, `plugins/mcp_tools.py`.
- **Responsibilities:** config-owned stdio MCP servers, discovery and calls.
- **I/O:** server name, tool name, JSON args → JSON result.
- **Auth:** server definitions come from config, never from the model; every
  call is freshly confirm-gated; stderr is piped and drained, never `DEVNULL`.
- **Errors:** invalid names and dead servers fail closed with a short cause.
- **Tests:** `tests/test_mcp_tools.py`.

## 10. Memory Management Engine

- **Files:** `memory/memory_manager.py`.
- **Responsibilities:** long-term facts, bounded prompt formatting, session
  summaries, recall/forget tools.
- **I/O:** category/key/value → `memory/long_term.json`; search strings in,
  short snippets out.
- **Auth:** local process only; content leaving the machine happens only when
  the assistant is given a prompt and the user has chosen a cloud model.
- **Errors:** corrupt JSON is treated as empty; writes are bounded in size.
- **Tests:** `tests/test_reference_gaps.py` and session-summary checks.

## 11. Security and Permissions Engine

- **Files:** `core/access_policy.py`, `core/confirm.py`, `core/security.py`,
  `plugins/permission_policy.py`.
- **Responsibilities:** allow/confirm/deny authority, source roles, specificity
  rules, unforgeable confirmation, redacted audit.
- **I/O:** `decide(source, tool, params)` and `guard(...)`; policy config in
  `plugin_config["permission_policy"]`.
- **Auth:** default permissive so installation changes nothing; rules are
  opt-in. Trusted source is a `ContextVar`, never a tool argument.
- **Errors:** corrupt config falls back to allow; confirmation without UI
  refuses rather than acting headless.
- **Tests:** `tests/test_access_policy.py`, `tests/test_confirm_gate.py`.

## 12. Workflow Automation Engine

- **Files:** `core/event_bus.py`, `core/automation.py`,
  `core/routines/engine.py`, `core/tasks/engine.py`, `plugins/event_file.py`,
  `actions/routines.py`, `actions/background_tasks.py`.
- **Responsibilities:** publish/subscribe with dedupe/rate limits, `Path.stat()`
  file polling, event/time/startup/idle routines, long-running tasks with
  budgets and checkpoints.
- **I/O:** `Event(type, source, data)` → routine trigger → action/task.
- **State:** `plugin_config["event_triggers"]`, routine and task folders.
- **Auth:** callbacks are Qt-free; `automation.attach()` preserves the routines
  host when a plugin only starts the watcher.
- **Errors:** one bad subscriber cannot break the publisher; file contents are
  never logged or sent anywhere.
- **Tests:** `tests/test_event_automation.py`.

## Duplicate / dormant surfaces — purpose and consequence

| Item | Purpose today | Consequence of removal |
|---|---|---|
| `core/llm_client.py` | Early native Ollama client, now superseded by the OpenAI-compatible provider | Removes a dead `DEVNULL` subprocess path; no live caller. Document before deleting. |
| `core/stt.py`, `core/tts.py` | Legacy hearing/speaking implementations | No live caller; keep as reference until provider parity is signed off. |
| `gui/reactor.py` `_paint_core()` | Experimental 3-D reactor, stepped but not painted | Removing it stops wasted per-frame stepping and drops an unrendered renderer. |
| `core/avatar.py` | Old measured-head renderer | `core/avatar_mesh.py` and `core/face_model.obj` must stay: they generate the PWA/APK mesh. |
| `plugins/telegram_bridge.py` | Second, config-stored Telegram surface | Use `gateway/` as the supported text-only bridge; removing it leaves one auth model. |
