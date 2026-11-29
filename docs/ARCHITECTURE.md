# S.A.N.T.O. architecture

This document is the authoritative map after the repository audit. It describes
the app that exists in this tree, not a replacement starter project. The twelve
dashboard links and the supplied connection sketch were used as the outline;
every box below names the module that actually implements it.

Status legend: **working** = code path exists and is wired; **partial** = real
but bounded; **gap** = not implemented; **duplicate/dead** = present but not on
the live path.

## 1. Connection map

```mermaid
flowchart TD
    U[User: voice, keyboard, touch, phone, gesture] --> CORE[1 · SANTO Core<br/>main.py + ui.py + gui/]
    CORE -->|QApplication on Qt thread| GUI[Window, HUD, console,<br/>providers panel, overlays]
    CORE -->|asyncio loop on worker thread| SESS[Gemini Live session or<br/>providers/engine_pipeline.py]

    SESS --> ROUTE[Task router<br/>core/router.py + plugins/model_router.py]
    ROUTE --> AI[3 · Local Inference Engine<br/>core/gemini.py + providers/]
    ROUTE --> OLL[2 · AI Model Manager<br/>core/ollama.py + plugins/ollama_manager.py]
    AI --> OLL
    AI --> VS[4 · Voice Processing Engine<br/>providers/stt_whisper.py, tts_piper.py,<br/>tts_voicestudio.py + core/voice_studio.py]

    SESS --> MEM[10 · Memory Management<br/>memory/memory_manager.py + core/second_brain.py]
    CORE --> POL[11 · Security & Permissions<br/>core/access_policy.py + core/confirm.py]
    POL --> GATE[Unforgeable Yes/No gate<br/>MCP, Calendar, VoiceStudio clone,<br/>policy writes, Ollama writes]

    SESS --> AGENT[Agent Engine<br/>tool dispatcher in main.py]
    AGENT --> SCREEN[8 · Computer Automation Agent<br/>plugins/screen_agent.py + core/screenview.py + core/screenact.py]
    AGENT --> MCP[9 · MCP Gateway<br/>core/mcp.py + plugins/mcp_tools.py]
    AGENT --> FLOW[12 · Workflow Automation<br/>core/event_bus.py + core/automation.py + core/routines/ + core/tasks/]

    FLOW --> CAL[Google Calendar writes<br/>core/google_calendar.py]
    AGENT --> LAB[Engineering workspace<br/>actions/project_lab.py + core/project_lab.py<br/>+ core/cad/]
    AGENT --> BRIDGE[Phone dashboard + Telegram gateway<br/>dashboard/server.py + gateway/]
    LAB -->|plain mesh snapshot, no Qt objects| PREVIEW[gui/engineering_panel.py<br/>Qt-thread orbit / zoom / pan preview]
    LAB -->|local STL / STEP / 3MF / SVG| FILES[memory/project_lab/]
    PREVIEW --> GUI

    GEST[5 · Gesture Recognition<br/>core/gesture_vision.py + core/gesture_space.py + plugins/hand_gestures.py] --> STAGE[7 · Holographic Visualization<br/>core/hologram.py + gui/hud.py + gui/gesture_stage.py]
    STATE[core/states.py<br/>shared state vocabulary] --> STAGE
    STATE -->|status via /ws/phone| PHONE[Phone Canvas2D avatar]
    STAGE --> GUI
    GEST -->|camera frames stay local| CAM[Webcam / synthetic test input]
    GUI -->|thread-safe player methods| TOOLS[actions/*.py + plugins/*.py on worker threads]
    TOOLS --> POL
```

The user's original shape maps as follows:

| Supplied box | Actual implementation |
|---|---|
| Central Intelligence | `main.py` session orchestrator + `ui.py` thread-safe bridge |
| AI Brain → Ollama | `core/gemini.py`, `providers/llm_openai.py`, new `core/ollama.py` |
| Memory → Second Brain | `memory/memory_manager.py`, `core/second_brain.py` |
| Voice → VoiceStudio | `core/voice_studio.py`, `providers/tts_voicestudio.py`, plugin adapter |
| Agent Engine | Tool dispatcher in `main.py`, plugins and actions |
| Computer Control | `core/screenview.py`, `core/screenact.py`, `plugins/screen_agent.py` |
| MCP Connectors | `core/mcp.py`, `plugins/mcp_tools.py` |
| Automation Engine | `core/event_bus.py`, `core/automation.py`, `core/routines/`, `core/tasks/` |
| Engineering / Project Lab | `actions/project_lab.py`, `core/project_lab.py`, `core/cad/`, `gui/engineering_panel.py` |
| Calendar / workflows / notifications | `core/google_calendar.py`, routines, system notifications |
| H.O.L.O. Hands | `core/gesture_vision.py`, `core/gesture_space.py` |
| Webcam / gestures | Optional MediaPipe path with OpenCV/synthetic fallback |
| Holographic UI | `core/hologram.py`, `gui/hud.py`, `gui/gesture_stage.py`, mobile Canvas2D twin |

## 2. Threading rules

- There is exactly one `QApplication`, created in `ui.py`. All widgets live on
  the Qt main thread.
- `main.py` owns the asyncio voice loop on a daemon worker thread.
- `actions/`, `plugins/` and `core/tasks/` run on worker threads and never import
  or create Qt widgets. They reach the window through `JarvisUI`'s thread-safe
  methods (`write_log`, `show_content`, `show_quiz`, `show_review`, `show_video`,
  `set_state`, `show_engineering`). `show_engineering` copies a plain mesh
  snapshot before emitting `_engineering_sig`; the panel is built in a
  `MainWindow` slot.
- `core.event_bus` calls subscribers on the publisher's thread and keeps a
  bounded, redacted history plus dead letters for failed deliveries
  (`redeliver()` retries one). Callbacks must
  be Qt-free.
- `core.confirm.request` parks irreversible work; `resolve()` runs the stored
  callable on its own worker thread.
- `core.access_policy` binds the trusted source with a `ContextVar`, so a phone
  command cannot be re-labelled as voice by a model-written argument.

## 3. Twelve-module status

| # | Module | Status | Evidence / boundary |
|---|---|---|---|
| 1 | SANTO Core | working | `main.py`, `ui.py`, `gui/window.py`; Qt thread and asyncio loop separated. |
| 2 | AI Model Manager | working | `core/ollama.py` + `plugins/ollama_manager.py`: discover, show, pull, delete, switch, defaults, parameters, capability checks, `/api/ps` memory. |
| 3 | Local Inference Engine | working | `providers/engine_pipeline.py` (STT→LLM→TTS), `providers/llm_openai.py` (Ollama at `127.0.0.1:11434/v1`), `core/gemini.py` fallback ladder. `core/router.py` maps a task to a capable provider/model; the stored Ollama defaults are consumed by both one-shot calls and the pipeline LLM slot. |
| 4 | Voice Processing Engine | working / external-bound | Whisper and Piper providers; VoiceStudio adapter uses the real local service routes (`/v1/audio/speech`, `/v1/audio/transcriptions`, ElevenLabs-compatible TTS/clone) or the native CLI. No bundled weights; a running external engine is still required. |
| 5 | Gesture Recognition Engine | working / physical-QA-pending | Optional MediaPipe landmarks or OpenCV fallback; pinch, drag, double-pinch, flick, two-hand zoom/rotation, peace, tidy, palm-to-fist and pointing are covered by synthetic-frame tests with explicit confidence gates, cooldowns and clock-based latency. Real-camera calibration and hardware latency remain pending. |
| 6 | Holographic Visualization Engine | working / partial | Audio-reactive Arc/head/hub projections, drawers and gesture cards work. `gui/neural.py` adds a clickable animated module network as a fourth HUD style; `gui/panels.py` adds general move/resize/organise/minimise panels with launcher and read-only explorer content. Mobile Canvas2D twin and live model-load telemetry are still gaps. |
| 7 | AI Second Brain | working | Local folder index with PDF/DOCX/XLSX/CSV/image extraction, Ollama-or-hash vectors, hybrid/keyword/semantic search, cited answers, document list/update/remove and a graph snapshot. Hash vectors are lexical, not semantic; `status()` names the backend. |
| 8 | Computer Automation Agent | working | Element-only accessibility tree via `screenview`/`screenact`; no model-invented pixel coordinates. Personal messaging by blind typing is now refused. |
| 9 | MCP Integration Gateway | working | Config-owned stdio servers, strict tool names, drained stderr; structured discovery with per-tool switches, a bounded policy identity and a fresh confirm gate for every call. |
| 10 | Memory Management Engine | working | JSON long-term memory, session summaries, bounded prompt injection, plus inspect/correct/delete/export workflows; every mutation is on-screen confirm-gated. |
| 11 | Security & Permissions Engine | working | `access_policy` allow/confirm/deny with specificity rules, trusted source context, fresh keys; `confirm` ignores model `confirmed`. Phone view is read-only: live rules plus names-only credentials, no values or audit paths. |
| 12 | Workflow Automation Engine | working | Event bus with bounded redacted history, dead letters and retry, `Path.stat()` polling for changed/removed files, event routines, background task engine with budgets/checkpoints, and cooperative pause/resume/finish/cancel controls on desktop, voice and the text-only gateway. |

Duplicate/dead surfaces found in the audit, kept after the explicit Phase 10
decision to remove nothing: `core/llm_client.py` (native Ollama, no callers),
`core/stt.py`, `core/tts.py`, the never-called `gui/hud.py` `_paint_core()`
method, legacy `core/avatar.py`, and `plugins/telegram_bridge.py` beside
`gateway/`. `gui/reactor.py` `Reactor3D` is live — `hud.py` constructs, steps
and paints it — so it is not on this list. Purpose and removal consequences are
recorded in `docs/MODULES.md`.

### Phase 12 additions

| Area | Status | Evidence / boundary |
|---|---|---|
| Project Lab + CAD core | working / partial | `actions/project_lab.py` is auto-discovered; `core/project_lab.py` writes versioned project JSON under `memory/project_lab/` with the task store's atomic helpers; `core/cad/` builds deterministic faceted meshes and local STL/STEP/3MF/SVG exports. `production_ready=false` is always reported: no CAD kernel, slicer or physical inspection is claimed. |
| Holographic states | working | `core/states.py` is Qt-free and shared by the Qt HUD, reactor, state chip, Arc Bubble and phone `status` message. Tool states hold for 2.2–4 s; `WAKE` remains reserved for `sleeping`/`offline`. |
| Engineering preview | working / desktop-first | `gui/engineering_panel.py` renders orbit/zoom/pan, exploded view and recorded-version comparison on the Qt thread. The phone receives a short text summary, not a multi-megabyte mesh or an interactive 3-D canvas. |
| Branding | working | `assets/branding/santo.svg` is the identity master; `core/brand_assets.py` regenerates 21 shipped targets offline with Pillow. Desktop, PWA, APK, manifests and the `santo-shell-v12` cache use that set. |

## 4. Main data flows

### Voice turn

1. Microphone PCM → Live session (or `providers/engine_pipeline.py`).
2. Input transcription sets `self._tool_source = "voice"` in `main.py`.
3. Model emits a function call → `_execute_tool`.
4. `core.access_policy.decide(source, tool, args)` denies early if a rule says so.
5. Executor branch runs on a worker thread with the source context bound.
6. Tool/plugin returns an `core.outcome` status line; assistant speaks or acts.

### Phone turn

1. Dashboard relay accepts an authenticated command and publishes a redacted
   `phone.command` event.
2. The same text enters the conversation with `self._tool_source = "phone"`.
3. Tool calls are judged with the `phone` role, so a user-authored strict phone
   policy applies to screen actions and plugins too.
4. Approval prompts are mirrored to the phone and only a human tap resolves them.

### Gesture interaction

1. `core/gesture_vision.py` reads camera frames locally (or synthetic input in
   tests) and yields landmarks. MediaPipe thresholds are explicit 0.6 gates;
   the OpenCV fallback emits no numeric confidence, and none is invented. The
   sensitivity slider maps through `clamp_sensitivity()` so 0 is a real value.
2. `core/gesture_space.py` earns a pinch over two frames after three tracked
   frames, then applies debounce and cooldown (peace 2500 ms, tidy 1400 ms) on a
   single frame clock. It updates a scene of folder orbs, note cards and props.
   Pointing is reported as a pose only; it cannot grab a card.
3. `gui/gesture_stage.py` paints the snapshot on the Qt thread. The desktop
   console and phone console both show the camera state and expose
   arm/disarm/test plus a sensitivity slider. Destructive computer actions are
   never triggered by a gesture alone. Tests measure state-machine latency from
   a synthetic clock only — real webcam calibration and latency are still
   physical QA.

### MCP call

1. Model calls `mcp_tools`.
2. Main's plugin orchestration path consults `access_policy.guard`.
3. For `discover`, the plugin starts configured servers on a worker thread and
   calls `mcp.catalog()`. `JarvisUI.show_mcp_tools()` emits the payload; a
   `MainWindow` slot builds `gui.mcp_panel.MCPPanel` on the Qt thread. A
   checkbox click there is direct human consent for a policy write; the panel
   never starts a server or writes config itself.
4. For `enable`/`disable` from voice/plugin, `core.confirm.request` issues a
   fresh key. For `call`, the plugin validates a config-owned server/tool name,
   checks central policy for `mcp:<server>:<tool>` using the trusted source
   context, refuses a disabled tool before starting any process, then calls
   `confirm.request` with a new key. A model-supplied `confirmed` field is
   ignored, and stderr is always drained — never `DEVNULL`.

### Background task control

1. A task is queued with a time/round budget and a checkpoint transcript; a
   worker runs one round at a time and saves after each round.
2. `pause()` sets `paused` and signals a running worker's `halt` flag; `resume()`
   re-queues it. `cancel(finish=False)` stops without a report;
   `cancel(finish=True)` runs one tool-less round to write up saved work.
   `STOPPABLE` includes paused tasks so a held draft is never unstoppable.
3. The Stark Console job row calls the same engine methods from direct human
   clicks. The buttons accept Qt's `clicked(bool)` signal argument before their
   captured task, and the row rebuild is deferred so a clicked button is not
   deleted inside its own handler.
4. The `background_tasks` voice tool exposes the same actions; the Telegram
   gateway's `/stop` cancels active and paused tasks and denies waiting
   approvals. All stops are cooperative — no process is force-killed and no
   in-flight click is claimed to be undone.

### Security view

1. `GET /api/desktop-settings` is authenticated and returns `no-store`. It
   merges `core.security.snapshot()` into the existing desktop settings payload.
2. `snapshot()` exposes policy state and live rules through
   `access_policy.rules_snapshot()`, but drops the pending-confirmation banner
   and the local audit path before crossing the phone boundary.
3. `config_manager.credentials_summary()` lists display names and configured
   booleans only. No credential value, field name, file path or pending prompt
   text is present in the response; the settings drawer marks every item as
   desktop-managed and read-only.

### Engineering request

1. A spoken or typed turn reaches the auto-discovered `project_lab` action. The
   request is wrapped as untrusted data; `core.gemini.as_json` is deadline-bound
   and the deterministic local brief/plan/spec is used if no provider answers.
2. The action sets `ENGINEERING`, creates a versioned project document, builds
   parts with `core.cad`, records the BOM and validation result, and emits a
   plain mesh snapshot through `JarvisUI.show_engineering`.
3. `MainWindow._show_engineering` opens or refreshes `EngineeringPanel` on the
   Qt thread. The phone gets only a short summary; no mesh crosses the socket.
4. `modify`/`model` rebuilds from the stored explicit millimetre spec and
   records another version; `validate` checks topology, bounds, volume and
   coarse AABB collisions but always reports `production_ready=false`.
5. `export` refuses an existing destination, requires a fresh on-screen Yes and
   writes only to `memory/project_lab/exports/<project_id>/`. A model-written
   `confirmed` field cannot bypass that gate.

### State and branding flows

1. `JarvisUI.set_state()` normalizes every state through `core.states`, emits a
   Qt signal for the desktop renderer and sends the lowercase phone state with
   `_to_phone("state", ...)`. The existing Qt and socket paths remain the only
   delivery mechanisms; `core.states` is not an orchestration engine.
2. During a 2.2–4 s tool-state hold, the runner's immediate `LISTENING`,
   `THINKING` or `IDLE` reset is ignored; speech, sleep and a newer tool state
   still win. WAKE appears only for `sleeping`/`offline`.
3. Brand art is generated from `assets/branding/santo.svg` plus the mirrored
   arithmetic in `core/brand_assets.py`. `setup.py --generate-assets` runs
   entirely offline; `setup.py --check` reports missing targets. No Qt widget or
   network call is used to build artwork.

## 5. Design requirements — honest status

| Requirement | Now |
|---|---|
| Ollama primary, cloud optional | yes; cloud providers are separately configured |
| Discover/download/delete/switch/configure models | yes, via `ollama_manager` (writes need a human Yes) |
| Model categories and capability verification | `core/router.py` ranks providers by task; hard capabilities come from the provider declaration or Ollama's `/api/show`, and unknown never means yes |
| Task defaults reach real calls | yes: `core.gemini` one-shot calls and the pipeline LLM slot apply the stored Ollama category default |
| Resource consumption | loaded model bytes + reported VRAM via `/api/ps`, optional host RAM/CPU |
| Neural-network centrepiece | yes: `gui/neural.py` draws the twelve-module map as the fourth HUD style; clicking a node explains it |
| Floating folders/files and info nodes | scene objects plus a dedicated read-only `FileExplorerPanel` with open/copy-path |
| General panel move/resize/organize/minimise | yes: `gui/panels.py` `FloatingPanel` + `PanelManager`, opened from the Controls drawer or `player.show_panel()` |
| Engineering request to project | yes: `project_lab` action, local-first brief/plan fallback, versioned project JSON and confirm-gated reports/exports |
| Parametric model, validation and export | partial: deterministic faceted meshes with STL, STEP, 3MF and SVG writers; `production_ready=false`, STEP is faceted AP203-style, not kernel parity |
| Interactive 3-D preview | yes on desktop using Qt/Canvas2D-style drawing; phone receives a state and summary only, not a second 3-D framework |
| Explicit holographic states | yes: eight canonical states plus quiet/legacy mappings shared by desktop and phone; short holds for tool states |
| One brand identity | yes: SVG master + deterministic Pillow generator for desktop, PWA and APK; shell cache bumped to `santo-shell-v12` |
| Desktop/tablet/mobile responsive | yes; separate PWA/APK shells, no desktop Qt forced onto phones |
| Reduced motion | yes: desktop switch in Controls freezes decorative motion; mobile CSS honours `prefers-reduced-motion` |
| Offline | shell and local tools work; model replies need local Ollama or a configured service |

See `docs/MODULES.md`, `docs/DB_SCHEMA.md`, `docs/APIS.md`,
`docs/DEPENDENCIES.md`, `docs/SECURITY-ASSESSMENT.md`, `docs/ROADMAP.md` and
`docs/DEPLOYMENT.md` for the rest of the technical design package.
