# API surface

## Internal Python APIs

| Module | Public calls | Notes |
|---|---|---|
| `core.gemini` | `text()`, `as_json()`, `call()`, `parse_json()` | FAST/SMART/SEARCH tiers, cooldowns, fallback ladder. Optional `task` routes a call to an Ollama default. May return `None`. |
| `core.router` | `plan()`, `recommend()`, `config_for()`, `ollama_default()`, `status()` | Task → capability → model. Unknown hard capability is never yes. |
| `core.confirm` | `bind()`, `request()`, `resolve()` | One pending action, fresh key, ignores model arguments. |
| `core.access_policy` | `decide()`, `guard()`, `current_source()`, `set_source()`, `source_context()`, `rules_snapshot()`, `status()` | Trusted source is a `ContextVar`. `rules_snapshot()` returns live rule names/decisions only; `status()` embeds it as `rules_list`. |
| `core.gesture_vision` | `model_path()`, `detect_hands()`, `min_contour_area()`, `clamp_sensitivity()` | Optional local MediaPipe landmarks (0.6 detection/presence/tracking gates) or an OpenCV hull fallback. No footage leaves the machine; the fallback emits no numeric confidence. Higher sensitivity means easier triggering; 0 is a valid value. |
| `core.gesture_space` | `GestureSpace.ingest()`, `step()`, `snapshot()`, `demo()`, `reset(emit=True, now=None)`, `scene_action()` | Qt-free state machine. `reset()` accepts the frame clock so the peace cooldown uses one clock source; the hold counter re-arms after a cooldown refusal. Pointing is a reported pose, not a grab. |
| `core.event_bus` | `publish()`, `publish_simple()`, `subscribe()`, `unsubscribe()`, `load_config()`, `history()`, `dead_letters()`, `redeliver()`, `clear_dead()`, `status()` | Subscribers run on publisher thread. Bounded, redacted history (200) and dead letters (100); a failed callback is retried by id without dedupe/rate filtering. |
| `core.automation` | `attach()`, `publish()`, `subscribe()`, `watcher()`, `stop()`, `event_log()`, `status()` | Reattach never clears an existing routines host. File watcher emits `file.changed` and `file.removed`; event → routine results are logged without event data. |
| `core.mcp` | `status()`, `list_servers()`, `list_tools()`, `tool_catalog()`, `catalog()`, `call_tool()`, `close()`, `policy_tool()`, `tool_enabled()`, `set_tool_enabled()` | Config-owned stdio servers; strict names; stderr drained; no `DEVNULL`. `catalog()` may start servers — call it only from a worker thread. Per-tool enablement lives in `plugin_config.mcp_tools.tool_policy`; unknown tools default enabled. |
| `core.tasks.engine` | `TaskEngine.start()`, `get()`, `list()`, `pause()`, `resume()`, `cancel(finish=False)`, `steer()`, `clear_transcript()`, `shutdown()` | `ACTIVE` excludes paused work; `STOPPABLE = ACTIVE + ("paused",)`. Stop is cooperative at the next model/tool boundary; `finish=True` writes up saved rounds instead of discarding them. Console buttons and `/stop` use the same engine surface. |
| `core.google_calendar` | OAuth helper + `_gate()` writes | Writes confirm-gated every time. |
| `core.voice_studio` | `configure()`, `config()`, `status()`, `probe()`, `available()`, `voices()`, `synthesize()`, `transcribe()`, `clone()` | External adapter at `127.0.0.1:3900`; OpenAI speech/STT and ElevenLabs-compatible TTS/clone; secret is an env-var name; clone is confirm-gated. |
| `core.ollama` | `config()`, `save_config()`, `ping()`, `models()`, `show()`, `capabilities()`, `embed()`, `pull()`, `delete()`, `running()`, `resources()`, `set_active_model()`, `set_default()`, `status()` | Native Ollama API; stdlib only. `embed()` uses `/api/embed` with a 404-only fallback to `/api/embeddings`. |
| `core.embeddings` | `embed()`, `encode()`, `decode()`, `cosine()`, `hashing_vector()`, `status()` | Local Ollama embeddings when configured, otherwise a deterministic lexical 384-dim feature hash. No hosted provider. |
| `core.security` | `decide()`, `guard()`, `status()`, `snapshot()` | Facade over confirmation, policy, untrusted content and redaction. `snapshot()` is the read-only dashboard view: live rules plus names-only credentials, with no pending banner or local audit path. |
| `memory.config_manager` | locked getters/setters for config, providers, plugins, devices, `credentials_summary()`, `desktop_settings_summary()` | Atomic writes. `credentials_summary()` returns display names and configured booleans only — no values, field names or paths. |
| `memory.memory_manager` | `remember()`, `forget()`, `search_memory()`, `save_session_summary()`, `inspect_memory()`, `correct_memory()`, `delete_memory()`, `export_memory()`, `all_entries_for_ui()` | JSON persistence. Export refuses to overwrite; mutations are confirm-gated at the plugin surface. |
| `core.second_brain` | `configure()`, `index_folder()`, `search(query, limit, mode)`, `answer()`, `ask()`, `documents()`, `update_document()`, `remove_document()`, `graph()`, `status()` | Hybrid/keyword/semantic search over local files; cited answers; Ollama-or-hash vectors. `answer()` returns `{"answer", "citations", "sources", "confident", "mode", "question"}`. |
| `plugins._screen_agent_core` | `run_goal()`, `start_goal()`, `stop_goal()`, `goal_status()`, `new_goal()`, `finish_goal()` | Cooperative stop Event checked before each screen read and action; goal history is bounded to 20 and contains no widget or Event object. |
| `gui.neural` | `NeuralLayer.set_graph()`, `step()`, `paint()`, `hit_test()`, `info()` | Qt-thread view; module map or Second Brain graph. |
| `gui.panels` | `PanelManager.open()`, `toggle()`, `close()`, `close_all()`, `minimize_all()`, `restore_all()`, `organize()` | Floating widgets; Qt thread only. |
| `gui.mcp_panel` | `MCPPanel(payload)`, `toolToggled(server, tool, enabled)` | Qt-thread widget: structured read-only server/tool view with per-tool switches; no discovery or config write happens in the widget. |
| `JarvisUI` | `show_panel(key, title="")`, `show_mcp_tools(payload=None)` | Thread-safe signals: `launcher`/`explorer` key or an MCP catalogue payload; widget built in a Qt-thread slot. |

Tools and plugins expose either `TOOL` + `run(ctx)` (in `actions/`) or
`PLUGIN` + `run(parameters, player=None, session_memory=None)` (in `plugins/`).
A tool must return a short string and must never raise.

## Ollama native API used by the manager

Default base: `http://127.0.0.1:11434`. The conversation provider uses the
OpenAI-compatible `/v1` base separately.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/tags` | ping + installed models |
| POST | `/api/show` | model details and reported capabilities |
| POST | `/api/pull` | streamed model download (NDJSON) |
| DELETE | `/api/delete` | remove model |
| GET | `/api/ps` | loaded models and VRAM reported by Ollama |
| POST | `/api/embed` | batch embeddings; falls back to `/api/embeddings` only on 404 |

`pull` is reported successful only if a line with `status=success` arrives.
Capability lists are authoritative; if absent, capability is `None` (unknown),
never assumed `True`.

## Dashboard HTTP / WebSocket API

Serves the PWA and remote control on port 8000 (HTTP) or 8001 (HTTPS when
configured). Key routes in `dashboard/server.py`:

| Route | Purpose |
|---|---|
| `POST /login`, `/auto-login` | one-time pairing key / remembered device |
| `GET /api/ws-ticket` | 30-second single-use WebSocket ticket |
| `POST /api/device-login`, `GET /api/devices` | device token and device list; list has labels/count only, never keys |
| `POST /api/devices/{id}/rename`, `/revoke`, `POST /api/revoke-devices` | rename one device, revoke one or all paired devices |
| `GET /api/desktop-settings` | no-store desktop settings snapshot plus `security`: live policy rules and names-only credential inventory |
| `GET /api/console/*` | allow-listed console views |
| `POST /api/command` | authenticated command relay |
| `POST /api/upload`, `GET /uploads/{filename}` | bounded file transfer |
| `WS /ws`, `/ws/phone`, `/ws/phone-audio` | desktop state, phone audio, control |

Commands are AES-GCM encrypted only on a secure origin; plain LAN HTTP is
explicitly marked `NO ENC` and requires an explicit user choice.

## Telegram gateway

`python -m gateway` runs a polling, text-only bridge. It reads only
`SANTO_TG_BOT_TOKEN`, `SANTO_TG_ALLOWED_USER_IDS`, `SANTO_TG_READ_FOLDER` and
`SANTO_TG_AUDIT_LOG`. Tools are read-only and confined to the approved folder;
`/stop` cancels long drafted work. No personal messaging automation is exposed.

## External model APIs

Optional and separately configured: Gemini Live/REST, OpenAI-compatible
providers (Ollama, LM Studio, llama.cpp, vLLM, Groq, OpenAI, …), Google
Calendar OAuth, VoiceStudio HTTP/CLI. Local-first is the default; no private
data is sent externally unless the user selected a cloud provider.
