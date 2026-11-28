# Security notice

S.A.N.T.O is a desktop assistant with a network remote. Pairing a phone is closer
to granting access to the computer than to adding a chat account: a paired device
can drive the same tools the person at the keyboard can drive.

## What a paired device can do

A phone with a valid session can:

- send text and microphone audio into the desktop conversation;
- use the same desktop actions as spoken commands — apps, files, windows, volume,
  brightness, browser, reminders and any configured messaging plugin;
- approve or deny irreversible confirmations from the phone as well as the
  desktop: shutdown, restart, Wi-Fi changes, file deletion, app closing and
  message sending;
- upload files to the machine and download files the assistant produces;
- receive assistant replies, which are mirrored to every paired phone.

There is no per-command approval policy and no separate low-privilege phone
role: an approved device still acts with the desktop user's permissions. The
desktop now lists paired devices by name and can rename or revoke **one** of
them; that is device management, not a read-only role. Treat the device token
as a bearer credential.

## Credentials and storage

| Secret | Where it lives | Notes |
|---|---|---|
| Gemini / plugin API keys | `config/api_keys.json` on the desktop | Git-ignored. Never commit it. |
| Dashboard TLS key | `config/certs/` on the desktop | Generated locally; git-ignored. |
| Paired device tokens | `config/api_keys.json` via `memory/config_manager.py` | Survive a desktop restart until that device is revoked or **Revoke all devices** is pressed. |
| Session token + pairing key | Browser `sessionStorage` (`santo_token`, `santo_key`) | Lasts for the tab/session; the desktop token expires after 12 hours. |
| Device token, device id, mute preference | Browser `localStorage` (`santo_device_token`, `santo_device_id`, `santo_muted`) | Clearing site data removes them from the phone. |
| Offline shell | Service-worker cache | HTML/CSS/JS/icons only — never API replies, tokens, commands or files. |

The server sends `Cache-Control: no-store` on pairing pages, API replies and
downloads. Never paste a pairing key, bearer token or tunnel URL into a public
issue. If one leaks, revoke devices and regenerate the affected key.

## Transport protections

- **Use HTTPS for a real phone.** Secure origins are also what enable browser
  microphone permission and `crypto.subtle`. A self-signed certificate is
  generated for local testing, but a real certificate or HTTPS tunnel is the
  reliable choice for installation.
- **Plain LAN HTTP is visibly degraded.** AES-GCM needs a secure origin, so on
  `http://192.168.x.x` the app shows **NO ENC** and blocks commands and uploads
  until you explicitly choose **Allow unencrypted** for that page. Anyone on
  that network can then read or alter traffic. Do not use that mode on shared
  Wi-Fi.
- **Commands are authenticated and encrypted when possible.** On a secure
  origin, command text uses AES-256-GCM; the key is derived from the one-time
  pairing key with PBKDF2 (200,000 rounds), not a single hash.
- **Pairing is short-lived and rate limited.** The eight-character key is valid
  for ten minutes and single-use. Six failed attempts from one address trigger a
  five-minute lockout. Session tokens expire after twelve hours.
- **Socket tickets replace URL tokens.** `/api/ws-ticket` issues a 30-second,
  single-use ticket so the bearer token does not appear in WebSocket URLs,
  proxy logs or history. The legacy `?token=` form is accepted only for older
  desktops and is announced on screen; it is never used just because a current
  server had a transient ticket failure.
- **Revoke works both ways.** **Remote Control → DEVICES** names each paired
  phone, lets you rename it, and revokes just that one — its remembered token,
  live socket, pending tickets and sessions. **Revoke all devices** still does
  the same for every device. The device list and the API never return the
  session key or device token. Clear browser site data on a lost phone to
  remove its local copy of the token.

## Exposing the remote safely

Prefer a trusted LAN. If you use Cloudflare Tunnel, Tailscale or a reverse proxy:

1. keep the HTTPS URL private — it is an access URL, not authentication by
   itself;
2. pair only on a device you control, then revoke unknown devices;
3. add your own proxy-level authentication if the URL will be shared or used on
   an untrusted network;
4. stop the tunnel when you do not need remote access;
5. review plugins before use — dropping a `.py` file into `plugins/` enables it,
   and it runs with the desktop user's operating-system privileges.

Browser background microphone capture is best-effort and is not a security
boundary; the OS or browser may suspend it at any time.

## Standalone mode on Android

Standalone mode needs no desktop and no pairing key. It uses a Gemini key you
enter yourself, checks that key with a tiny live request before saving it, and
stores it wrapped by an Android Keystore key that cannot be exported. The page's
JavaScript never receives the key; the native side makes the HTTPS request and
redacts the key from error text.

The assistant can act on the phone through native tools: open, list and stop
apps, set volume, brightness, ringer mode and Wi-Fi, use the camera flashlight,
vibrate, send texts, start calls, read/write the clipboard, write/read/delete
files in the app's own `S.A.N.T.O` folder, post notifications, open the camera
and set a reminder. Each tool declares what it needs:

- **Android permissions are the gate.** A tool checks the OS permission at the
  moment it runs and returns a clear error while that permission is off. Nothing
  tries to bypass Android. The two system-only switches — modify system settings
  (brightness) and notification policy (silent / DND) — open the corresponding
  Android settings screen for you to enable them.
- **Irreversible actions ask again.** Texts, calls, stopping apps, Wi-Fi changes
  and file deletion wait for an on-screen **ALLOW / DENY**. A denial is reported
  back to the model and spoken as a denial, never as a success.
- **Files stay in the app's sandbox.** The tool refuses path-like names and
  confines reads, writes and deletes to one folder in the app's own storage.
  Standalone cannot read arbitrary phone storage or a computer's files.
- **Every result is evidence.** Gemini receives the real `{ok, text}` result of
  a tool call and is told never to claim success when `ok` is false; the shell
  shows the same result in the chat log.

Turning a permission off in Android settings immediately stops the matching
tools, and **REMOVE** in Settings deletes the saved Gemini key.

## Reporting a problem

Use a private GitHub security advisory for
`boanergejoe/santo-jarvis211` if possible. If you must open a public issue,
omit keys, tokens, file contents and personal data. Include the commit or release
tag, OS, browser, reproduction steps and impact. There is no guaranteed response
SLA for this community project.
