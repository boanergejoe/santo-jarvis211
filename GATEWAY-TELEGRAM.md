# Telegram gateway — Phases 1 to 3

A headless, polling-only Telegram front end. It does **not** start Qt, a
microphone, a speaker or the desktop automation tools. `main.py` is unchanged:
the desktop assistant still starts with `python main.py`, and this gateway
starts separately with `python -m gateway`.

It supports:

- text answers through `core.gemini`;
- read-only checks: local time, battery, system status, and a name-only listing
  of one approved folder;
- long research/draft tasks through the existing task engine, with `Working on
  it` and a result sent back here;
- `/start`, `/status`, `/stop`;
- Phase 2: an inline Yes/No approval layer, so far connected only to a harmless
  dry run (`/approvaltest`);
- Phase 3: private contacts on this computer, with names listed openly but any
  saved detail revealed only after an inline Yes/No approval.

Outbound messages, calls, file changes, shell commands and computer control
are **not** available. No real action is wired to the approval buttons yet.

---

## BotFather setup

1. In Telegram, message [@BotFather](https://t.me/BotFather).
2. Send `/newbot`.
3. Choose a display name, for example `S.A.N.T.O Private Gateway`.
4. Choose a unique username ending in `bot`. This is the bot's public username;
   the gateway itself does not need it in code.
5. BotFather gives you a token. Put it **only** in the environment variable
   below. Never paste it into a file, chat, issue, screenshot or commit.
6. Send `/start` to your new bot once so it has a chat with you.
7. Find your numeric Telegram user ID (for example by messaging
   `@userinfobot`). Do not give that bot your S.A.N.T.O token.

Use a separate bot for this gateway. Never connect your personal Telegram
account.

---

## Environment variables

| Variable | Required | Meaning |
|---|---|---|
| `SANTO_TG_BOT_TOKEN` | yes | BotFather token. Secret. Never logged. |
| `SANTO_TG_ALLOWED_USER_IDS` | yes | Comma-separated numeric Telegram user IDs. Everyone else is ignored and logged. |
| `SANTO_TG_READ_FOLDER` | no | The one folder the listing tool may name. Defaults to the project folder. |
| `SANTO_TG_AUDIT_LOG` | no | Audit JSONL path. Defaults to `%USERPROFILE%\.santo\gateway\audit.jsonl`. |

PowerShell example for one terminal session:

```powershell
$env:SANTO_TG_BOT_TOKEN = "PASTE_BOTFATHER_TOKEN_HERE"
$env:SANTO_TG_ALLOWED_USER_IDS = "123456789,987654321"
$env:SANTO_TG_READ_FOLDER = "D:\Santo-Jarvis"

.\.venv\Scripts\python.exe -m gateway
```

Do not save that command in a committed `.ps1` file. Phase 8 will cover a
proper background launcher with secret handling.

`python-telegram-bot==22.8` is the only new dependency. It requires
`httpx<0.29`, which is inside the project's existing `httpx>=0.27,<1` range.

---

## Commands and examples

| Send | What happens |
|---|---|
| `/start` | Short AI disclosure and safety summary. |
| `/status` | Online state, allow-list count, active task count, tool boundaries. |
| `/stop` | Cancels current/queued tasks **and denies any waiting approval**; lists what was cancelled. |
| `/approvaltest` | Phase 2: sends a Yes/No inline button pair for a harmless dry run. |
| `/contacts` | Phase 3: lists saved contact names only — never a number or username. |
| `who is <name>` | Phase 3: Yes/No prompt before the saved detail is shown to you. |
| `what time is it` | Read-only local time. |
| `battery` | Read-only battery level. |
| `system status` | Read-only CPU/RAM/temperature/uptime snapshot. |
| `list approved folder` | Names only; file contents are never opened or sent. |
| `research <topic>` | Starts a long task, sends `Working on it`, then the result. |
| `send a message to X` | Refused: no outbound tool is enabled. |
| `call X` | Refused: no outbound tool is enabled. |

Read-only folder listings skip hidden names, API-key files, tokens, secrets,
credentials, `.env`, keystores, certificates and private files. The approved
folder itself never leaves the machine.

---

## Phase 2 — inline Yes/No approval layer

The gateway now uses the same confirmation gate as the desktop app
(`core.confirm`), with Telegram inline buttons instead of a HUD banner.

- Only an allow-listed user who **requested** an action can approve it. A tap
  by another allowed user, a forwarded message, or the model itself cannot.
- Each prompt gets a fresh random token in `callback_data`. The token is never
  in a text reply, never sent to the model, and never written in full to the
  audit log. A wrong or stale token does nothing.
- Approval is **one-shot**: after Yes or No the buttons stop working. `/stop`
  denies every waiting prompt, and prompts older than 90 seconds are inert and
  retracted on the next message.
- The approved callable runs cooperatively on a worker thread; its result is
  posted back to the same chat. No process is force-killed.
- **No real outbound tool is connected yet.** `/approvaltest` is a dry run: it
  proves the Yes/No loop works, sends no message, places no call and writes no
  file. Messaging and calls stay disabled until a separate assistant identity,
  a spending cap and the later provider phases are in place.

To try it: send `/approvaltest`, tap **No** (nothing runs), send it again and
tap **Yes**. The reply should say that no message was sent and no call was
placed. Send `/stop` while a prompt is waiting to see it denied.

---

## Phase 3 — private contacts and gated lookup

Contacts live in `config/contacts.private.json`, which is git-ignored, written
atomically and best-effort restricted to the current user. They are managed
**only on this computer**, never from Telegram chat text:

```powershell
.\.venv\Scripts\python.exe -m gateway.contacts add john --name "John Stark" --phone "+1 555 0100"
.\.venv\Scripts\python.exe -m gateway.contacts list
.\.venv\Scripts\python.exe -m gateway.contacts remove john
```

`list` prints names only. No phone number or username is ever put in a commit,
a text reply, a model prompt or the audit log.

From Telegram:

- `/contacts` lists saved names only.
- `who is john` (or `lookup john`, `find contact john`, `contact john`) puts a
  Yes/No prompt on screen. Only after you tap **Yes** is the saved detail sent
  back to you, in that same chat. Tapping **No**, another user tapping, an
  expired prompt, or `/stop` all reveal nothing.
- The audit records the contact key and that approval was given, but stores a
  placeholder (`[private detail withheld]`) instead of the value.

This is a lookup, not an action: no message is sent and no call is placed.
Future messaging tools will resolve a recipient from these contacts and then
require a **fresh** Yes/No tap before sending.

---

## Screen sizes and readability

- Every message starts with `S.A.N.T.O (AI)` so the account identity and AI
  disclosure are visible on a small phone lock screen.
- Lines wrap at about 68 characters; no wide tables, Markdown or HTML.
- Long replies are split into bounded messages, capped at 8 parts.
- Link previews are disabled, so a link cannot turn a short reply into a large
  card that hides the rest of the answer.
- The same formatting is used on Telegram desktop, web, tablet and phone.
- Approval buttons are two short labels (`Yes` / `No`) on one row, so they fit a
  320 px phone and a desktop client alike. No wide tables or Markdown.

---

## Tests

Offline checks, no token or network needed:

```powershell
.\.venv\Scripts\python.exe tests\test_gateway_phase1.py
.\.venv\Scripts\python.exe tests\test_gateway_phase2.py
.\.venv\Scripts\python.exe tests\test_gateway_phase3.py
.\.venv\Scripts\python.exe tests\run_all.py
```

Live bot checklist:

1. Start the gateway with the environment variables above.
2. From an allowed Telegram account, send `/start`, `/status`, `what time is
   it`, `battery`, `system status` and `list approved folder`.
3. Ask `send a message to John` and `call John`. Both must be refused.
4. Ask `research the history of the Arc Reactor` and confirm you receive
   `Working on it` followed by one result message.
5. Start another long task, then `/stop`; the reply must name what was
   cancelled.
6. From a different Telegram account, send anything. There must be no reply,
   but a new `ignored` line must appear in the audit file.
7. Send `/approvaltest`; tap **No**. Confirm nothing ran. Send it again and tap
   **Yes**. Confirm the result says no message was sent and no call was placed.
8. Start `/approvaltest`, then send `/stop` before tapping. The prompt must be
   denied and the buttons removed.
9. Add a local contact with `python -m gateway.contacts add test --phone "+1 555 0100"`,
   then send `/contacts`: only the name `test` appears. Send `who is test`, tap
   **No** (nothing is revealed), then again and tap **Yes** (only you see the
   number). Open the audit file and confirm the number and full approval token
   are not present.
10. Open the audit file and confirm your bot token and the full approval token
    are not present.
11. Repeat the checks on the smallest phone screen you have and on Telegram
    Desktop; no line should require horizontal scrolling.

No phone call, message send, file write outside the task store, or computer
control happens in either phase. Every future outbound tool must be approved
by an inline Yes/No tap each time — there are no standing pre-approved rules.
