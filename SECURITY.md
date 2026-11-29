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

By default there is no per-command approval policy and no separate low-privilege
phone role: an approved device still acts with the desktop user's permissions.
A central access policy now exists (`core/access_policy.py`, managed by the
`permission_policy` plugin): it can decide **allow**, **confirm** or **deny** for
each source, tool and action, so a low-privilege phone or gateway role can be
configured. Its shipped rules are permissive — installing it changes nothing
until you add rules — and every policy change needs its own on-screen Yes. A
model-written `confirmed` argument never grants permission. The desktop lists
paired devices by name and can rename or revoke **one** of them; that is device
management, not a read-only role. Treat the device token as a bearer credential.

Redacted policy decisions are appended to `config/policy_audit.jsonl` when
auditing is enabled. Argument *values* are never written there.

## Credentials and storage

| Secret | Where it lives | Notes |
|---|---|---|
| Gemini / plugin API keys | `config/api_keys.json` on the desktop | Git-ignored. Never commit it. |
| Gemini key (standalone APK) | Encrypted preference via `SantoBridge.saveKeyNow` / `setKey` | From `v1.1.9` a complete key is saved as soon as it is entered; it is never returned to WebView JavaScript, written to logs, or copied into the desktop config file. Usually AES is wrapped by a non-exportable Keystore RSA key. From `v1.1.10`, phones without RSA use a Keystore AES key or a device-local AES key; the weaker tier is disclosed on screen and is not hardware-backed. Plaintext is never persisted. |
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
enter yourself and stores it wrapped by an Android Keystore key that cannot be
exported. The page's JavaScript never receives the key; the native side makes
the HTTPS request and redacts the key from error text. A live check runs before
the save, but a reachable key is **not** thrown away because of a model-name
mismatch or a dropped connection: in that case the key is stored and the app
says plainly that the check was inconclusive. Only a clear Gemini rejection of
the key itself (HTTP 401/403) prevents the save.

The assistant can act on the phone through native tools: open, list and stop
apps, set volume, brightness, ringer mode and Wi-Fi, use the camera flashlight,
vibrate, send texts, start calls, read/write the clipboard, write/read/delete
files, find and open files, search-and-play a named YouTube video, post
notifications, open the camera and set a reminder. Each tool declares what it
needs:

- **Android permissions are the gate.** A tool checks the OS permission at the
  moment it runs and returns a clear error while that permission is off. Nothing
  tries to bypass Android. The two system-only switches — modify system settings
  (brightness) and notification policy (silent / DND) — open the corresponding
  Android settings screen for you to enable them.
- **Irreversible actions ask again.** Texts, calls, stopping apps, Wi-Fi changes
  and file deletion wait for an on-screen **ALLOW / DENY**. A denial is reported
  back to the model and spoken as a denial, never as a success.
- **Files start in the app's sandbox.** Without All files access, the tool
  refuses path-like names and confines reads, writes and deletes to one folder in
  the app's own storage. From `v1.1.11`, the user can turn on **All files on this
  phone** in Settings, after which absolute and shared-storage-relative paths are
  accepted only after a canonical-path check keeps them inside external storage.
  `open_file` uses a `FileProvider` with a short-lived read grant. Other apps'
  private directories, Android system partitions and a computer's files remain
  outside this app's reach.
- **YouTube playback follows the user's words.** `play_youtube` resolves the
  first non-Shorts result from YouTube's own search page and opens the watch URL
  in an installed app. If that resolution fails, it opens the filtered search
  page and reports that manual selection is needed; it never claims playback it
  did not start.
- **Every result is evidence.** Gemini receives the real `{ok, text}` result of
  a tool call and is told never to claim success when `ok` is false; the shell
  shows the same result in the chat log.

### Screen access

`read_screen` is the only way the assistant can see what is on your phone. It
uses an Android Accessibility service that is **off until you switch it on**
in Android settings from the **Screen access** row. Android itself lists the
service under Accessibility, so it is visible and revocable in the OS.

- It reads the text of the current window (labels and content descriptions),
  not screenshots, pixels or keystrokes. Password fields and S.A.N.T.O's own
  settings are excluded, so a typed model key never enters a screen reading.
  It stores one in-memory snapshot and keeps no history of what it saw.
- It runs only when a model calls the tool in response to a request you made.
  There is no continuous upload and no screen recording.
- If the permission is switched off, the tool refuses to run and the assistant
  is told it failed rather than getting a stale snapshot.
- The app cannot grant itself this permission or hide the service; the row in
  Settings only opens Android's Accessibility screen.

Treat it like any other powerful Android accessibility service: enable it only
if you want the assistant to answer questions about what is on your screen,
and turn it off in Android settings when you no longer need it.

### Background operation

A task continues behind other apps through a **foreground service with a
persistent notification** — "S.A.N.T.O is working". The notification is the
visible, honest indicator; there is no silent background mode. It starts when
you send a command and stops when that command finishes, and you can dismiss
the app at any time. Android needs Notifications enabled for the indicator to
appear, so the **Run behind other apps** row opens Android's notification
settings for this app.

Irreversible actions keep the same **ALLOW / DENY** rule in the background. If
the app is behind another app when approval is needed, no invisible dialog is
treated as consent: the action is refused with "open S.A.N.T.O to allow or deny
it". Background operation does not grant extra permissions or bypass Android's
battery and notification rules.

Turning a permission off in Android settings immediately stops the matching
tools, and **REMOVE** in Settings deletes the saved Gemini key.

## Reporting a problem

Use a private GitHub security advisory for
`boanergejoe/santo-jarvis211` if possible. If you must open a public issue,
omit keys, tokens, file contents and personal data. Include the commit or release
tag, OS, browser, reproduction steps and impact. There is no guaranteed response
SLA for this community project.
