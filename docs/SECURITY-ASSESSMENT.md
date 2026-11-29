# Security assessment

Scope: read-only audit plus the foundation fixes in this branch. No live
desktop, phone or Ollama service was used; network boundaries were patched in
tests. This is an engineering assessment, not a certification.

## Controls that are working

| Control | Evidence |
|---|---|
| Thread isolation | One `QApplication`; tools/plugins never import Qt; UI updates go through `JarvisUI` signals/thread-safe methods. |
| Unforgeable confirmation | `core.confirm.request` issues a UI key; model-written `confirmed=yes` is ignored. MCP, Calendar writes, VoiceStudio clone, policy writes and Ollama writes all use fresh keys. |
| Central authority | `core.access_policy` decides allow/confirm/deny with exact-over-wildcard rules and `deny > confirm > allow`. Redacted audit lines never contain argument values. |
| Trusted source | `access_policy.current_source()` is a `ContextVar` set at ingress; screen-agent decisions no longer hardcode `voice` and cannot be changed by tool arguments. |
| Remote auth | One-time pairing key, PBKDF2 200k, throttled login, 12-hour token TTL, one-time WS tickets, device revoke. |
| Transport | HTTPS option with local cert generation; AES-GCM commands on secure origins; plain HTTP visibly degraded. |
| Local-first data | Ollama loopback by default, remote opt-in; no webcam footage leaves the machine; no model weights bundled. |
| Personal messaging | Blind WhatsApp typing removed. With no verified driver, the send reports `status=failed` and nothing is typed. |
| Automation safety | Event routines use an event bus + `Path.stat()` polling; file contents are never logged. Reattach no longer clears the routines host. |
| Screen agent | Element-only actions from the accessibility tree; deny-list for WhatsApp/Telegram/Messenger; protected fields refused. |
| MCP tools | Server commands/args/env come only from config; strict names; stderr drained. A disabled tool is refused before its process starts; central `deny` is checked for `mcp:<server>:<tool>` using the trusted source; every call gets a fresh on-screen Yes. Discovery runs on a worker thread and the panel is built only on the Qt thread. |
| Read-only security view | `GET /api/desktop-settings` is authenticated and `no-store`; `core.security.snapshot()` omits pending-banner text and the local audit path. Credentials are display names plus configured booleans only, so a paired phone cannot turn a settings view into an export. |
| Task control | Pause/resume/finish/cancel are cooperative engine calls from direct human clicks, the voice tool, or the text-only `/stop`. Paused work is stoppable too. No process is force-killed, no in-flight tool call is claimed undone, and the console rebuild is deferred so clicking a control cannot delete its own button mid-event. |
| Gesture safety | Gesture recognition is Qt-free and local; the camera can be disarmed from both desktop and phone. A single pinch frame cannot grab, still hands emit no scene events, peace/tidy have cooldowns on one clock, and pointing has no action mapping. No frame, landmark or confidence value leaves the machine. |

## Findings and disposition

| Finding | Severity | Disposition |
|---|---|---|
| `plugins/event_file.py` reattached automation without the routines host | high (silent feature loss) | fixed: `attach()` preserves existing host/player/log when callers pass `None`; regression test added. |
| Missing `plugins/_whatsapp_core.py` + blind typing fallback | high (false delivery / wrong conversation) | fixed: helper refuses when no verified in-process driver exists; no fallback; offline tests added. |
| Screen agent hardcoded `access_policy.decide("voice", ...)` | medium-high (policy bypass by role) | fixed: trusted `ContextVar` source propagated from main to executor and screen agent; tests added. |
| Voice tool path enforced deny but not central confirm | medium (opt-in policy asymmetry) | deliberately unchanged: an approved callable cannot return its async result to the conversation. Tool-level gates still enforce sensitive actions; plugin orchestration applies `guard` centrally. Documented here as a known boundary, not claimed as implemented. |
| Duplicate Telegram surfaces (`gateway/` and `plugins/telegram_bridge.py`) | medium (two auth models) | documented; supported path is `gateway/` (env-token, allow-list, read-only). Removal needs explicit approval. |
| Default HTTP dashboard | medium | documented in `SECURITY.md`; enable HTTPS for real phones. |
| One pending confirmation globally | low-medium | known limitation; keys prevent late approvals hitting a newer prompt, but two simultaneous sensitive requests overwrite each other. |
| Dead native Ollama client with `DEVNULL` subprocess | low (not reachable) | documented; no live caller. Remove only with explicit decision. |
| Physical Android/iOS QA pending | medium (delivery risk) | recorded in `TESTING-MOBILE.md`; browser and emulator tests pass, physical sign-off does not exist yet. |
| Placeholder values in docs/config (bot username, country, spending cap) | low | unresolved; must be filled by the user, never invented. |
| Settings surface could leak credential values or local audit paths | high if exposed | fixed: the dashboard merges a dedicated `snapshot()` that emits live rule names and names-only credential flags; argument values, field names, pending text and `audit_path` are stripped. Tests assert no secret-shaped strings in the authenticated response. |

## Threat notes

- **Prompt injection from tools or web pages** cannot grant policy permission.
  It can still ask the assistant to call a permitted tool; use source rules for
  strict roles.
- **A paired phone is a privileged controller**, not a read-only chat client.
  Revoke lost devices and keep the HTTPS URL private.
- **A dropped plugin file runs with the user's OS privileges.** Review plugins
  before adding them.
- **Local model capability claims are not trusted.** `core.ollama.capabilities()`
  returns `None` when Ollama does not report a capability.
- **Gesture detection is not authority.** No destructive computer action is
  performed on a gesture alone.

## Test evidence

Focused suites after these fixes: event automation 18 tests, WhatsApp safety
4 tests, access policy/security 18 tests, screen agent 19 tests, Ollama manager
11 tests, MCP tools 16 tests plus 3 offscreen Qt panel tests, reference-gap
controls 21 tests, desktop console 8 offscreen tests, hand gestures 7 tests,
HOLO gestures 19 tests, Telegram phase 2 39 checks, confirm gate all OK. The
phone settings route and read-only security
fields are covered by `tests/test_shell_routes.py` and
`tests/test_pwa_browser.py`. The full suite must be re-run before commit; see
`docs/DEPLOYMENT.md`.
