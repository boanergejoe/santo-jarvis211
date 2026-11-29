# Deployment strategy

For the end-to-end status of what is implemented, what is pending and what was
verified, see `docs/ACCEPTANCE.md`.

## Local desktop (primary)

1. Python 3.11+ on Windows/macOS/Linux.
2. `python setup.py` installs OS-filtered dependencies from `requirements.txt`
   and optional browsers. `python setup.py --check` validates without install.
3. Put API keys and settings only in `config/api_keys.json` through the app's
   settings UI or `memory/config_manager.py`. The file is git-ignored.
4. Start with `python main.py`. `ui.py` creates the single `QApplication`; the
   voice loop runs on a worker thread.
5. Optional local stack: install Ollama, choose **ENGINE & PROVIDERS → Ollama**,
   then use `ollama_manager` ("list models", "pull model", "switch model"). The
   provider uses `http://127.0.0.1:11434/v1`; management uses
   `http://127.0.0.1:11434`.

## Phone dashboard

- Start/receive the dashboard from the app; HTTP listens on 8000, HTTPS on 8001
  when configured.
- Pair with the one-time 8-character key. Enable HTTPS before real use: it is
  required for browser microphone and `crypto.subtle` command encryption.
- Review paired devices regularly and revoke any that are unknown.
- PWA caches only the shell. Model replies require the desktop or a configured
  local server; standalone APK does **not** bundle a model.

## Telegram gateway (optional, text-only)

Environment variables only — no secrets in the repo:

```text
SANTO_TG_BOT_TOKEN=<token from BotFather>
SANTO_TG_ALLOWED_USER_IDS=<numeric Telegram user ids, comma separated>
SANTO_TG_READ_FOLDER=<absolute folder allowed for read-only tools>
SANTO_TG_AUDIT_LOG=<optional audit log path>
```

Run `python -m gateway`. It polls, allows only listed numeric ids, exposes
read-only tools inside the approved folder, supports `/stop`, and never drives
personal WhatsApp/Telegram/Messenger automation.

## VoiceStudio and gestures

- VoiceStudio is an external engine configured in the app; no weights or
  service code are bundled. Start it separately and point the provider at its
  origin (default `http://127.0.0.1:3900`); set `mode=http` and, if the service
  needs one, name the key's environment variable in `api_key_env`. Clone
  always needs a fresh on-screen Yes.
- `api=openai` uses `/v1/audio/speech` (raw 24 kHz 16-bit LE mono PCM when
  `response_format=pcm`) and multipart `/v1/audio/transcriptions`.
  `api=elevenlabs` uses `/elevenlabs/v1/text-to-speech/{voice}` and multipart
  `/elevenlabs/v1/voices/add`. Voice listing is optional: a 404 is reported as
  "set the voice explicitly", not as a broken service. Volume is unsupported.
- Hand tracking needs `SANTO_HAND_MODEL` for MediaPipe landmarks; without it the
  OpenCV fallback and synthetic test input remain available. Camera frames are
  processed locally.

## Tests before any commit

```powershell
.\.venv\Scripts\python.exe tests\run_all.py
```

Require `ALL_OK`, including `py_compile`. Browser suites can be skipped with
`SANTO_SKIP_BROWSER=1` only when explicitly stated; they are not a substitute
for physical-device QA.

## Release policy

- Commit locally after a green suite.
- Do **not** push, tag or release without explicit user approval.
- Never retag `v1.1.13`–`v1.1.16`.
- Latest known release at audit time was `v1.1.17`; older CI/release records
  are unchanged by this work.

## Environment template

```text
# Optional; never commit real values
SANTO_TG_BOT_TOKEN=
SANTO_TG_ALLOWED_USER_IDS=
SANTO_TG_READ_FOLDER=
SANTO_TG_AUDIT_LOG=
SANTO_HAND_MODEL=
SANTO_WAKE_MODEL=
SANTO_SKIP_BROWSER=1
```

Google OAuth files, MCP server definitions and VoiceStudio connection details
are user-owned and intentionally absent from the repository.
