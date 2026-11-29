# Final acceptance report

Status at the end of Phase 12: **implementation and offline verification complete;
external setup and physical-device QA still pending.** This report describes the
tree that exists here. It is not a claim that a real camera, phone, physical
microphone or external service was tested. The final full suite
(`.\.venv\Scripts\python.exe tests\run_all.py`) ended with `ALL_OK` and exit `0`
before the final local documentation commit. All Phase 12 commits are local; no
push, tag or release was made.

## 1. Completed features

| Area | Commit | What is actually implemented |
|---|---|---|
| Foundations | `6ba8808` | Architecture/status docs, central confirm gate with unforgeable keys, allow/confirm/deny access policy with a trusted `ContextVar` source, redacted work log, stdlib event bus, element-only screen agent, local-first boundaries. |
| Stage 1 | `4f0032a` | Task router maps a task to a capable model; stored Ollama defaults are consumed by both one-shot calls and the STT→LLM→TTS pipeline. Unknown hard capability is never treated as yes. |
| Stage 2 | `4464e9e` | Interactive hologram module network and floating, movable workspace panels on the Qt thread. |
| Stage 3 | `4dbf6d5` | Local Second Brain folder index; hybrid/keyword/semantic search, Ollama-or-hash vectors and cited answers; memory correct/delete/export behind fresh on-screen confirmations. Indexed text is wrapped as untrusted. |
| Stage 4 | `e821beb` | VoiceStudio adapter uses the real service routes and shapes (`/v1/audio/speech`, `/v1/audio/transcriptions`, ElevenLabs-compatible TTS/clone), STT, interruption and text fallback. No bundled weights; language is not sent to OpenAI speech; volume is reported as unsupported. |
| Phase 5 | `7585fc5` | Automation observability (bounded redacted history, dead letters, retry), `file.removed` events, and cooperative screen-goal stop controls. |
| Phase 6 | `35d39f3` | MCP tool discovery from config-owned stdio servers, bounded per-tool policy identity, per-tool enable switches, HUD panel; every call gets a fresh confirmation and a central `deny` is checked first. |
| Phase 7 | `8dff364` | Read-only security snapshot for the phone: live policy rule names plus names-only credential flags; pending text and local audit path are stripped; authenticated `no-store` settings route. |
| Phase 8 | `45a24b1` | Cooperative `pause`/`resume`/`finish`/`cancel` for long tasks. Paused work is stoppable too; desktop console buttons, the voice tool and text-only `/stop` share the engine surface. Qt row-button signal wiring was fixed (a latent native crash). |
| Phase 9 | `b273dad` | Synthetic-frame verification of pinch, drag, double-pinch, flick, two-hand zoom and rotation, peace, tidy grid, palm-to-fist, pointing and prop twist/explode; explicit confidence gates, false-activation and cooldown tests, clock-based latency, sensitivity clamping; desktop camera indicator and disable controls asserted offscreen. |
| Phase 10 | `3f32633` | Keep-all decision recorded for duplicate/dead surfaces; stale reactor note corrected. No file was deleted. |
| Phase 11 | `713c10a` | Final Phase 11 acceptance report, local commit gate and release boundary recorded. |
| Phase 12 stage 1 | `aaaac57` | Project Lab foundation and local CAD core: versioned project JSON under `memory/project_lab/`, deterministic parametric meshes, validation/BOM, STL/3MF/SVG/STEP exporters, natural-language brief/plan fallback and auto-discovered action. |
| Phase 12 stage 2 | `34591ad` | Shared holographic state vocabulary, HUD/reactor/chip/overlay and phone mappings, interactive desktop engineering panel, Project Lab preview snapshots and background-task states. |
| Phase 12 stage 3 | `242b127` | One identity master plus deterministic offline generation of 21 desktop/PWA/APK assets, shared manifests/routes/cache (`santo-shell-v12`) and setup checks. |
| Phase 12 acceptance | this final local docs commit | Phase 12 architecture/module/API/deployment/dependency/install documentation and this end-to-end report. The exact hash is the commit that contains this file; it cannot be embedded in itself. |

### Phase 12 end-to-end chain

| Step | Offline evidence | Boundary |
|---|---|---|
| Request → understanding | `tests/test_project_lab.py` patches `core.gemini.as_json` to fail and confirms the deterministic brief/plan/spec fallback; a real provider may replace it with a bounded JSON brief. | Request text is wrapped as untrusted data; no part number, rating or physical result is invented. |
| Project → technical plan | The action creates a versioned document with overview, brief, five-phase plan, parts list, notes and history. | Stored under `memory/project_lab/` with the existing atomic JSON helpers. |
| 3D model → interactive display | `cad.build()` makes faceted parts; `_preview_snapshot()` sends plain mesh data to `JarvisUI.show_engineering()`; offscreen Qt tests exercise orbit, zoom, pan, reset, exploded view and version comparison. | Desktop Qt panel only. The phone receives a short summary, not a mesh or a second 3-D framework. |
| Modify → validate | `modify` rebuilds from explicit millimetre changes and adds a version; `validate` checks manifold edges, winding, enclosed volume, thin features and coarse AABB collisions. | `production_ready=false` is always reported; validation is not manufacturability sign-off. |
| Export | `export` refuses existing targets, opens a fresh on-screen Yes/No and writes STL, STEP, 3MF and SVG to `memory/project_lab/exports/<project_id>/` only after that Yes. | STEP is a faceted AP203-style writer, not CAD-kernel parity. |
| States and branding | State/bridge tests cover all eight new states, held tool states, phone `status` names and WAKE visibility; brand tests cover 21 deterministic assets and the shared `santo-shell-v12` routes. | Browser checks are Chromium only; no physical device or real camera is claimed. |

## 2. Incomplete features (honest gaps)

- **External/user-owned configuration is absent.** No Google OAuth files or
  calendar credentials, no MCP server definitions, no configured Second Brain
  folder, no running VoiceStudio instance/key value, no real Telegram bot token
  or numeric allowed-user IDs. These are templates, not invented values.
- **Placeholders remain unresolved:** bot username `[fill in later]`, country
  `[fill in your country]`, spending cap `[fill in amount later]`.
- **Physical QA not performed:** Android remote and standalone device sign-off,
  and iPhone/iPad Safari sign-off. Browser suites use Playwright Chromium only.
- **Local barge-in stays disabled** until real-hardware echo testing can be done.
- **Central `confirm` asymmetry is open.** Middleware `confirm` is not enforced
  on the voice tool path; sensitive tools keep their own inline gates. Changing
  this needs async-result design work and is deliberately not claimed as fixed.
- **One global pending confirmation remains** by design, not one per source.
- **OCR limits:** image OCR needs a real `tesseract` binary; scanned-PDF OCR is
  unavailable with the declared libraries.
- **Mobile gaps:** the Canvas2D avatar twin is partial and live model-load
  telemetry is still a gap. The new engineering preview is desktop-first: the
  phone mirrors holographic states and receives a short preview summary, not an
  interactive 3-D canvas.
- **CAD parity is intentionally bounded:** no Build123D, OpenCascade/OCP or
  Three.js kernel is bundled. Meshes are faceted, STEP is AP203-style but not a
  NURBS/CSG exchange file, and `validate_assembly()` always reports
  `production_ready=false`. No slicer, tolerance stack-up or physical test is
  claimed.
- **Duplicate/dead surfaces kept by decision:** `core/llm_client.py`,
  `core/stt.py`, `core/tts.py`, unused `gui/hud.py` `_paint_core()`, legacy
  `core/avatar.py`, and `plugins/telegram_bridge.py`. `gateway/` is the supported
  Telegram path; the plugin remains tested and documented as a duplicate.

## 3. Known limitations

- No new libraries were added; `requirements.txt` is unchanged. The stack stays
  PyQt6 desktop + vanilla-JS PWA/APK.
- VoiceStudio is a separate external service; HTTP/CLI use adds no dependency,
  but vendoring its code would change licensing (AGPL-3.0 boundary).
- "Hybrid" search requires a lexical hit; vectors only reorder those hits. The
  fallback embeddings are a deterministic lexical 384-dim feature hash, **not**
  semantic embeddings.
- Gesture latency figures are state-machine latency from a synthetic clock
  (e.g. pinch grab at ~165 ms, peace at ~264 ms with a 33 ms frame step). They
  are **not** real webcam latency, accuracy or false-activation rates.
- Camera frames, landmarks and gestures never leave the machine; the OpenCV
  fallback produces no numeric confidence score and none is fabricated.
- Stop controls are cooperative: a running task ends at its next model/tool
  boundary. No process is force-killed and no in-flight click is claimed undone.
- Project Lab validation cannot certify fit, strength, material choice or print
  settings. A model may only be called locally valid from the checks it ran;
  exact part numbers, ratings and load cases remain open questions.
- The full suite is offline-first; it cannot certify a physical camera, a real
  Ollama deployment, a paired phone, a real spoken turn on hardware or a cloud
  service.

## 4. Security considerations

- **Thread isolation:** one `QApplication` on the Qt thread; tools/plugins never
  touch Qt; worker-to-UI changes go through `JarvisUI` signals.
- **Unforgeable confirmation:** `core.confirm` issues a fresh UI key; a model
  writing `confirmed=yes` cannot bypass MCP calls, calendar writes, VoiceStudio
  clone, policy writes or Ollama writes.
- **Central authority:** `core.access_policy` decides allow/confirm/deny with
  exact-over-wildcard specificity and `deny > confirm > allow`; audit lines are
  redacted and contain no argument values.
- **Trusted source:** `current_source()`/`source_context()` come from ingress,
  not from model-written tool arguments.
- **Remote auth:** one-time pairing key, PBKDF2 200k, throttled login, 12-hour
  token TTL, one-time WS tickets and device revoke. `/api/desktop-settings` is
  authenticated and `no-store`.
- **Read-only security view:** `core.security.snapshot()` emits live rule names
  and names-only credential flags, with no values, field names, paths, pending
  prompt text or local audit path.
- **Local-first data:** Ollama loopback by default, remote opt-in only; no
  webcam footage leaves the machine; no model weights are bundled.
- **MCP:** config-owned stdio servers, strict names, drained stderr; disabled
  tools are refused before process start and every call is confirm-gated.
- **Engineering write boundary:** project documents and models are local JSON;
  export and report writes require a fresh on-screen Yes, refuse existing export
  targets and ignore a model-written `confirmed`. No mesh or project file is
  sent to a model or phone by the preview path.
- **Task/gesture safety:** paused drafts are stoppable; no force-kill. Gestures
  need earned frames and cooldowns, pointing has no action mapping, and
  destructive computer actions are never gesture-only.
- **Brand assets:** generated entirely offline by Pillow from a local SVG
  master; no CDN, Qt widget or new dependency enters asset generation.
- **Duplicate Telegram surfaces** remain documented; use `gateway/` (env-token,
  allow-list, read-only tools, `/stop`). No personal WhatsApp/Telegram/Messenger
  automation is performed.

## 5. Installation instructions

1. Python 3.11+ on Windows/macOS/Linux.
2. `python setup.py` installs OS-filtered dependencies from `requirements.txt`
   and optional browsers; `python setup.py --check` validates without install.
   `python setup.py --generate-assets` (or `python -m core.brand_assets`)
   regenerates the 21 shared brand targets offline from
   `assets/branding/santo.svg`.
3. Keep keys/settings only in `config/api_keys.json` through the app's settings
   UI or `memory/config_manager.py`; that file is git-ignored.
4. Start with `python main.py`. `ui.py` creates the single `QApplication`; the
   voice session runs on a worker thread.
5. Optional local inference: install Ollama, choose **ENGINE & PROVIDERS →
   Ollama**, then use `ollama_manager` to list/pull/switch models. Management
   uses `http://127.0.0.1:11434`; the provider uses
   `http://127.0.0.1:11434/v1`.
6. Optional voice: run VoiceStudio separately and point the provider at its
   origin (default `http://127.0.0.1:3900`). Clone needs a fresh on-screen Yes.
7. Optional gestures: set `SANTO_HAND_MODEL` to a local `.task` model to use
   MediaPipe landmarks; without it the OpenCV fallback and synthetic tests work.
8. Optional gateway: set the `SANTO_TG_*` environment variables from
   `docs/DEPLOYMENT.md` and run `python -m gateway`. Fill placeholders yourself.

## 6. Deployment instructions

- Start/receive the phone dashboard from the app (HTTP 8000, HTTPS 8001 when
  configured). Pair with the one-time 8-character key; enable HTTPS before real
  use so browser microphone and encrypted commands work. Revoke unknown devices.
- PWA caches only the shell (`santo-shell-v12`); the standalone APK bundles no
  model. Model replies need the desktop or a configured local server. The iOS
  touch icon and SVG icon are served from the same shared brand set.
- Run `.\.venv\Scripts\python.exe tests\run_all.py` and require `ALL_OK` before
  every local commit. Browser suites may be skipped with `SANTO_SKIP_BROWSER=1`
  only when explicitly stated; they are not physical-device QA.
- Commit locally only. **Do not push, tag or release without explicit user
  approval. Never retag `v1.1.13`–`v1.1.16`.** Latest known release at audit time
  was `v1.1.17`; older CI/release records are unchanged by this work.
- Full environment template and service notes are in `docs/DEPLOYMENT.md`;
  module maps are in `docs/ARCHITECTURE.md` and `docs/MODULES.md`; phase history
  is in `docs/ROADMAP.md`.
