# Data and state schema

S.A.N.T.O. does not ship a relational database. State lives in a small number
of JSON files and in-memory registries. Configuration writes are locked and
atomic (`os.replace`) through `memory/config_manager.py`.

## `config/api_keys.json` (git-ignored)

Top-level shape (all keys optional):

```jsonc
{
  "gemini_key": "...",                 // or the key name in provider config
  "os_system": "windows",
  "hud_style": "face | core | dual",
  "ui_scale": 1.0,
  "plugins_enabled": { "plugin_name": true },
  "plugin_config": {
    "permission_policy": {
      "enabled": true, "version": 1, "default": "allow",
      "sources": { "voice": "allow", "phone": "allow", "gateway": "allow",
                   "routine": "allow", "background": "allow", "desktop_ui": "allow" },
      "rules": [
        { "source": "phone", "tool": "screen_agent", "action": "click",
          "decision": "confirm" }
      ],
      "audit": true
    },
    "event_triggers": {
      "enabled": true, "poll_seconds": 10, "max_events_per_minute": 30,
      "dedupe_window_seconds": 60,
      "file_watch": { "enabled": true, "folders": [],
                      "extensions": [".txt", ".md", ".pdf", ".docx"],
                      "max_file_kb": 2048 },
      "gateway_events": { "enabled": false }, "subscriptions": []
    },
    "ollama_manager": {
      "base_url": "http://127.0.0.1:11434",
      "timeout": 3.0,
      "local_only": true,
      "defaults": { "general": "qwen3:8b", "vision": "llava:7b" },
      "parameters": { "temperature": 0.7, "num_ctx": 4096 }
    },
    "voice_studio": { "base_url": "...", "voice": "..." }
  },
  "providers": {
    "mode": "gemini | pipeline",
    "creds": {
      "openai_compat@ollama": {
        "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:8b",
        "max_tools": "14", "max_tool_chars": "12000"
      }
    },
    "pipeline": { "stt": "", "llm": "", "tts": "" },
    "sidecar": "", "coding": ""
  },
  "devices": [ { "id": "...", "name": "...", "token_hash": "..." } ]
}
```

Rules are matched by exact `source`/`tool`/`action` over wildcards. At equal
specificity `deny` beats `confirm` beats `allow`. Never edit this file directly
for an app setting; use `memory.config_manager` or the settings UI.

## `memory/long_term.json`

```jsonc
{
  "notes": { "category": { "key": { "value": "...", "ts": 0 } } },
  "sessions": [ { "id": "...", "date": "...", "summary": "..." } ]
}
```

Used by `memory.memory_manager`. Prompt injection is bounded by character
budget; tools expose recall explicitly.

## `memory/second_brain_index.json`

Array of indexed records:

```jsonc
[
  { "path": "relative/path.md", "mtime": 0, "size": 0,
    "tokens": { "word": 3 }, "text": "bounded excerpt" }
]
```

Created by `core.second_brain.index_folder`. The hybrid default requires a
lexical hit and uses vectors only to reorder those hits; `keyword` and `semantic`
are explicit modes. Vectors come from configured local Ollama embeddings when
available, otherwise a deterministic lexical 384-dim feature hash — no hosted
embedding provider or vector DB. Re-indexing is local and atomic.

## Runtime-only state

- `core.event_bus`: subscribers, dedupe window, rate-limit counters.
- `core.automation`: routines host, player/log hooks, `FileWatcher` signatures.
- `core.access_policy._current_source`: `ContextVar`, default `voice`.
- `core.confirm._pending`: at most one unforgeable confirmation at a time.
- `core.tasks`: checkpoints and worker state under the task folder, including
  per-task `cancel`/`finish`/`halt` flags while a worker is live. Paused work
  remains on disk and is included in `STOPPABLE`, not in `ACTIVE`.
- `core.mcp`: config-owned server definitions, cached `tools/list` and stdio
  processes; per-tool enablement is config-owned under
  `plugin_config["mcp_tools"]["tool_policy"]`, not runtime-only state.

No webcam frames, message bodies, pairing keys or file contents are written to
these stores. `config/policy_audit.jsonl` records only source/tool/action/
decision/key, never argument values.
