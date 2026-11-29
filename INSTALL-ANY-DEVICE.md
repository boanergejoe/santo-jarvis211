# Install S.A.N.T.O on any device

S.A.N.T.O is a desktop voice assistant. The **remote** is a small installable web
app (a PWA) that runs on Android, iPhone/iPad, macOS, Windows and Linux from one
set of files. It uses the phone's microphone and keyboard, and sends the commands
to the S.A.N.T.O app running on your computer.

The PWA needs no per-platform compilation and no app store: a browser installs
it with **Add to Home Screen** / **Install app**, after which it opens full-screen
like a normal app. The optional Android APK is the compiled wrapper described
below.

`v1.0.0` was source-only: a zip and tar.gz with checksums. The latest release is
`v1.1.16` at
[GitHub Releases](https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.16).
Each release includes a signed Android APK with standalone and
desktop-remote modes, source archives and `SHA256SUMS.txt`. `v1.1.16` carries the
MIT-licensed reference Iron Man suit, Arc Reactor sphere and Stark hub described
in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md), the mirrored phone
settings drawer, and the Stark Console on desktop, PWA and APK: daily
assignments at a chosen local time, to-dos/notes, deletable chats, safe research
downloads and allow-listed proximity gestures. Standalone assignments use
local, doze-tolerant inexact alarms restored on boot; no exact-alarm permission
is demanded, a fired task is recorded and notified, and a model answer needs a
saved Gemini key. Installed PWAs pick the console up under `santo-shell-v11`.

`v1.1.16` also adds standalone calls and links, native research with sources, a
credential-redacted work log, and local/offline options. A pasted Gemini key
still saves immediately; phones without RSA in Keystore use the fallback tiers;
named YouTube songs and videos are searched then played; and opt-in Android
shared-storage access is available. Android has no universal app-internal call
intent, so calls and joins open the real app or meeting and still need approval
on screen. Windows, macOS and Linux installers are not built; `python setup.py`
is the supported desktop install path.

From `v1.1.5` the APK opens a chooser with two modes:

- **Standalone assistant** runs on the phone with no desktop, no pairing and no
  dashboard address. Chat and settings stay local, voice uses the phone's own
  speech engines, and replies come from Gemini over the internet with a key you
  enter yourself — or from an OpenAI-compatible local server you configure in
  Settings. A local model answers chat but cannot place calls or drive other
  phone tools. See [Standalone mode on Android](#standalone-mode-on-android).
- **Desktop remote** is the original mode and is unchanged. S.A.N.T.O must be
  running on your computer and reachable over HTTPS. Type the desktop's HTTPS
  address (or scan the QR code from **Remote Control**) and pair with the key the
  desktop shows. The desktop's default QR contains a plain LAN `http://` address,
  which the APK rejects; for QR pairing, set `dashboard_public_url` to a trusted
  HTTPS tunnel or proxy origin before opening **Remote Control** (see §3).

The installable PWA remains available from the same HTTPS address for
iPhone/iPad and desktop browsers; it is a remote control and needs the desktop.
No AAB is published for Google Play.

The source is at **https://github.com/boanergejoe/santo-jarvis211.git**:

```bash
git clone https://github.com/boanergejoe/santo-jarvis211.git
cd santo-jarvis211
python setup.py
python main.py
```

`python setup.py --check` validates the clone without installing anything. All
phone, desktop and APK artwork comes from one offline-generated set: the master
is `assets/branding/santo.svg`, and `python setup.py --generate-assets` rebuilds
all 21 targets with the Pillow already in `requirements.txt`. Missing artwork
can be repaired on the same machine without a CDN or a Qt display.

Before sharing a tunnel URL, read [SECURITY.md](SECURITY.md) and
[PRIVACY.md](PRIVACY.md): a paired phone can control the desktop, and voice and
text are sent to whichever AI provider you configure.

---

## 1. Start the remote

1. Launch S.A.N.T.O on the computer (`python main.py`).
2. Open **Remote Control** in the app and scan the QR code with the device, or
   type the address it shows into that device's browser.
3. Enter the one-time pairing key.

The pairing key expires after ten minutes. Both QR pairing and manual pairing
issue a persistent device token, so a desktop restart does **not** unpair the
phone: the app asks for a fresh short-lived session token in the background.
A device stays remembered until you revoke it. Open **Remote Control → DEVICES**
in the desktop app to see the paired devices by name, rename one, or revoke just
that phone — including its live socket and pending tickets. **Revoke all devices**
in the same panel still removes every paired device at once.

## 2. Install it

| Device | Steps |
|---|---|
| **Android APK** | Download the signed `santo-remote-vX.Y.Z.apk` from [GitHub Releases](https://github.com/boanergejoe/santo-jarvis211/releases/latest) (the `v1.1.3` direct link still works for the older remote-only build), allow installation of unknown apps for your browser/file manager, install, then choose **Standalone assistant** or **Desktop remote** on the first screen. Verify the download against `SHA256SUMS.txt` first: the file lists `dist/...` paths, so place the three downloaded assets in a `dist` folder beside the checksum file. |
| **Android (Chrome)** | Open the address → menu `⋮` → **Install app** / **Add to Home screen**. |
| **iPhone / iPad (Safari)** | Open the address → **Share** → **Add to Home Screen**. Chrome/Firefox on iOS cannot install PWAs; use Safari once. |
| **Windows / macOS / Linux (Chrome or Edge)** | Open the address → click the install icon in the address bar, or menu → **Save and share** → **Install page as app**. |

The app then opens without browser bars, has its own icon, and keeps the last
screen available offline (the service worker caches only the interface — never a
pairing key, token, message or command).

## 3. About HTTPS (important on phones)

Browsers only allow a web app to be installed, grant the microphone, or expose
`crypto.subtle` (used for AES-GCM) on a **secure origin**. `localhost` counts as
secure, but a plain `http://192.168.x.x:PORT` address on a phone does **not**.
On such a page S.A.N.T.O shows **NO ENC** and blocks commands and uploads until
you explicitly choose **Allow unencrypted** for that page. That is a deliberate
warning, not a claim that plain HTTP is safe.

So there are two ways to use the remote:

- **On the same computer** (or with `localhost` forwarded): `http://localhost:PORT`
  works and can be installed immediately.
- **From a phone or another device**: serve the same page over HTTPS. Easiest
  option is a tunnel that gives you a real certificate and a public URL:

  ```bash
  # Cloudflare Tunnel, one line, no account needed for a quick tunnel
  cloudflared tunnel --url http://<PC-IP>:<PORT>
  ```

  Open the `https://*.trycloudflare.com` address it prints on the phone, install
  the app from there, and keep the tunnel running while you want remote access.
  A reverse proxy on your own domain, or Tailscale with HTTPS, works the same way.

For **QR pairing from the APK**, put the tunnel origin in
`config/api_keys.json` before you open **Remote Control**:

```json
{
  "dashboard_public_url": "https://your-tunnel.example"
}
```

Only the HTTPS origin is used; paths, queries and credentials are ignored. The
desktop then puts that origin in both the QR code and the manual address.

S.A.N.T.O also has a built-in self-signed HTTPS mode
(`"dashboard_https": true`). That can work for **browser/PWA** testing once the
certificate is accepted on the device, but the APK rejects every TLS error —
it has no certificate-accept path. Use a trusted certificate (a quick tunnel or
your own reverse proxy) for APK pairing, not self-signed HTTPS.

> The desktop app still does the work. The PWA is the remote control: voice input
> and text go to the computer, and the computer's tools, files and desktop actions
> answer back. That is why a phone with no Python installed can use it.

### What the phone can do

The phone is a real voice endpoint, not just a text dashboard:

- **Speak and hear.** Microphone audio is streamed to Gemini Live as PCM16 mono
  16 kHz. The assistant's reply is mirrored back to every phone over the same
  socket and played through the phone's speaker. The 🔊 button mutes playback on
  *that phone only* — it never mutes the computer's speakers.
- **Reconnect on its own.** The single `/ws/phone` socket has exponential
  backoff, a heartbeat and automatic token renewal from the remembered device
  token. It distinguishes *Connecting*, *Reconnecting*, *Offline*, *Computer
  unreachable* and *Session expired* in text, not just colour. An unreachable
  computer shows a **Retry** action; a socket that drops mid-voice does **not**
  stop the microphone — the capture is held and re-announced to the new session
  automatically. Connection tickets are short-lived and one-time, so the bearer
  token is not placed in the WebSocket URL.
- **Failures are recoverable.** A command whose send fails keeps its text,
  shows a reason and a **Retry** button, and is never silently queued while
  offline. Uploads show progress, timeout, failure and **Cancel**; downloads
  are fetched with the session token and handed to the browser as a Blob, never
  embedded in a link.
- **Same desktop actions.** Commands enter the same conversation as spoken ones,
  so every Windows/macOS/Linux control is available: apps, files, volume,
  brightness, windows, browser, reminders, messaging and more. For irreversible
  actions (shutdown, restart, Wi-Fi changes, file deletion, app closing and
  message sending), the confirmation banner appears on the phone as well as the
  desktop — either device can approve it.
- **Files both ways.** Attachments upload to the computer; files the assistant
  receives appear as download cards on every paired device.
- **Discovery without a native app.** `GET /api/discovery` publishes the protocol
  version, audio format and feature flags with no secrets, so a future native
  client can use the same `/api/*` and `/ws/*` endpoints instead of inventing a
  new protocol.
- **Background audio is best-effort.** The microphone follows your intent, so
  switching apps, locking the phone or hiding the tab keeps recording **where
  the browser allows it**, and the mic resumes when you return. OS media and
  headset controls can stop it. When a browser genuinely suspends the capture,
  the app gives it a brief chance to recover and then stops with a visible
  message instead of pretending it is still listening. Android Chrome and iOS
  Safari differ here; guaranteeing background recording needs a native app with
  a foreground service, which is a separate project.
- **Responsive and accessible.** The shell fits compact phones, tablets, desktop
  and short landscape, respects notches and the on-screen keyboard, supports
  browser text enlargement and reduced motion, and gives buttons accessible
  names. The encryption warning and PWA update prompt can both be acted on and
  dismissed.

## Standalone mode on Android

Tap **Standalone assistant** on the APK's first screen. Nothing needs to be
running on a computer and no address or pairing key is asked for; the interface
is bundled inside the APK. The live key check, phone tools, screen access,
background tasks, YouTube playback, opt-in shared-storage tools, Stark Console
and reference Iron Man suit / Arc Reactor hologram are all in the `v1.1.16`
APK. The `HOLOGRAM` style row in Settings offers suit, arc and the combined
hub; it uses bundled art and makes no network request. `v1.1.16` also adds the
calls/links, research, work-log and local-server controls described below. The
`v1.1.12` capability ports are desktop/source-side only.

1. Open **Settings** and paste your own **Gemini API key**. From `v1.1.9` a
   complete key is saved on the phone immediately — you can close Settings and
   send a command without pressing **SAVE KEY**. **SAVE KEY** still makes a live
   request to Gemini and reports exactly what it said. If the check fails or is
   inconclusive, the key stays in the field with the reason beside it instead of
   the field going empty; a real-looking key that Gemini rejects remains stored,
   so chat will show Gemini's own error and you can replace it. The key is
   encrypted before it is written to the device. Most phones use an Android
   Keystore RSA key that cannot be exported; from `v1.1.10`, phones whose
   Keystore has no RSA use a Keystore AES key or, as a last resort, a
   device-local AES key; the app says on screen when the device-local tier was
   needed. It is not bundled
   in the APK, is never shown back to the page's JavaScript, and is only used for
   direct HTTPS requests to Gemini.
2. Pick a model, then type a message or tap the microphone. Ask it to *open an
   app*, *set the volume to 40*, *turn on the flashlight*, *copy this to the
   clipboard*, *show my battery*, *send a text*, *write a note* or *play a named
   song on YouTube* and so on. Replies are spoken through the phone's speaker
   unless you mute the 🔊 button or untick **Speak replies aloud**. Chat history
   is stored locally and **CLEAR CHAT** removes it.
3. In **Settings → Phone access**, grant the Android permissions for the tools
   you want. Each row shows ON/OFF; normal permissions open Android's grant
   dialog, while **All files on this phone**, **Change brightness**, **Silent
   mode / Do Not Disturb**, **Run behind other apps** and **Read what's on
   screen** open the matching Android settings screen because Android does not
   let an app grant itself those. A tool whose permission is off refuses to run
   and says so — it never silently succeeds. Sending a text, making a call,
   stopping an app, changing Wi-Fi and deleting a file also show an **ALLOW /
   DENY** dialog on the phone before they happen. If the app is behind another
   app when approval is needed, the action is refused rather than approved
   invisibly.
4. Say the song and singer, for example *play "Suggested Song" by the Singer on
   YouTube*. S.A.N.T.O searches YouTube, opens the first real non-Shorts result
   and starts playback in the phone's YouTube app or browser. If it cannot pick a
   video automatically, it opens the filtered search page and says plainly that
   manual selection is needed.
5. For files, turn on **All files on this phone** in **Settings → Phone access**.
   Then ask it to *find my receipt in Downloads*, *read Downloads/note.txt* or
   *open this PDF*. Shared folders such as Downloads, Documents, DCIM and Music
   are supported; any path that escapes shared storage is refused. With the
   switch off, file tools stay inside the app's own `S.A.N.T.O` folder. Android
   still blocks other apps' private data and system partitions.
6. To let a task finish while you use other apps, keep **Run behind other apps**
   on. A task shows a persistent "S.A.N.T.O is working" notification with a tap
   to return, and the indicator disappears when the task finishes. To let the
   assistant answer questions about what is on your phone, switch **Read what's
   on screen** on in Android Accessibility. It reads visible text only when you
   ask about the screen, keeps no history and is listed by Android so you can
   turn it off at any time. See [SECURITY.md](SECURITY.md) for the boundaries.
7. **REMOVE** deletes the saved key from the device. **DESKTOP REMOTE** switches
   to the original mode without reinstalling.
8. Open **CONSOLE → Calls & links**. Type a number for **DIAL NUMBER**, or an app
   name (`whatsapp`, `telegram`, `messenger`, `meet`) plus a contact or a public
   meeting link. **OPEN CHAT** opens the real chat; **VOICE CALL**, **VIDEO CALL**
   and **JOIN MEETING** need **Read what's on screen** switched on and a visible
   call/join button. Android has no universal "call in any app" intent, so
   S.A.N.T.O never claims to have pressed a control it cannot see. Every call or
   join shows **ALLOW / DENY** first; the accessibility tap is limited to
   call/join controls and never types, navigates, scours messages or hangs up.
9. **CONSOLE → Research & evidence** searches the web and reads a bounded number
   of public pages from native code, not from the WebView. Page text is evidence,
   never an instruction. **CONSOLE → Work log** shows what each tool call and
   background task actually did, with credentials removed; **CLEAR WORK LOG**
   erases that local record.
10. In **Settings**, optionally enter a local OpenAI-compatible endpoint (for
    example `http://192.168.1.10:11434`) and model name, tick **Use local model
    first**, then **SAVE LOCAL** and **TEST LOCAL**. Keep **Prefer offline
    speech** on to ask Android for on-device recognition and voices; the app
    says honestly when the phone has no offline voice. Local chat works without
    internet, but a local model has no Gemini function calling: calls, research
    and device tools still need a saved key and network access.

Standalone is **not offline by default**: without a local server or internet
there are no model replies. The APK bundles no model; a local server you run
yourself can answer chat offline, while Gemini tools still need a valid key and
network access. It controls **the phone it runs on**, not a computer: desktop
commands, computer files and desktop confirmations belong to the separate
Desktop remote mode. File tools start in a `S.A.N.T.O` folder inside the app's
own storage. The user can enable **All files on this phone** to reach Android
shared storage; even then Android does not give any app another app's private
data or system partitions.
Standalone background tasks use the APK's visible foreground-service
notification, not the browser's best-effort background behaviour. Speech
recognition still depends on the engines installed on the phone.

The shell is Android-only in the APK. The PWA at the desktop's HTTPS address is
the remote client for iPhone/iPad and desktop browsers.

## 4. Updating

The interface version is cached in `mobile/sw.js`; a bump replaces the old
cached shell so installed PWAs receive the new interface after the usual
“Apply update” notice. `santo-shell-v9` shipped in `v1.1.13`, `v10` in `v1.1.14`, and the `v1.1.15`
console drawer raised it to `v11`; `v1.1.16` keeps `v11` and adds its work log
through a live API rather than changing the cached shell. The Phase 12 shared
identity raises the shell to `santo-shell-v12` and adds the iOS touch icon plus
SVG mark to the cached assets. `v1.1.17` remains the latest known release; this
work is local and unreleased.
When you change the HTML/CSS/JS, bump that name so devices pick up the new shell
on their next visit; the client detects the update and offers **Apply update**.
API calls, tokens, commands, uploads and downloads are never cached.

## The mobile core

The installable app lives in `mobile/` as its own module, not as a page buried
in the desktop dashboard:

- `mobile/index.html` — the mobile-first shell (safe-area padding, 44px touch targets).
- `mobile/core.js` — the phone client: pairing, AES-GCM, WebSocket, voice, files,
  install prompt, and Android **Share to S.A.N.T.O** handling.
- `mobile/login.html` — pairing screen, also installable.
- `mobile/manifest.webmanifest` — install metadata, app shortcuts and share target.
- `mobile/sw.js` — offline shell cache; deliberately excludes `/api/`.
- `mobile/icon-192.png`, `mobile/icon-512.png` — standard PWA/Android icons.
- `mobile/icon-180.png` — iOS touch icon.
- `mobile/icon-maskable-192.png`, `mobile/icon-maskable-512.png` — maskable
  launcher icons.
- `mobile/santo.svg` — SVG mark served for scalable install icons.
- `dashboard/server.py` — the desktop-side bridge that serves `mobile/` on the
  same origin as the API, so no CORS exception is needed. Socket authentication
  uses a one-time ticket instead of a URL bearer token.

Those icons, the desktop `config/santo.*` files and the Android mipmaps are all
generated from `assets/branding/santo.svg` by `core/brand_assets.py`; the manifest,
iOS head links, service worker and dashboard routes use the same names. Holographic
states are mirrored with the phone `status` message, but the interactive CAD
preview stays on the desktop: the phone receives a short summary only.

On Android you can share a link or a snippet from any app into S.A.N.T.O: the
share target opens the shell with the text pre-filled, ready to send. Support
for PWA share targets and install prompts varies by browser — where it is not
offered, paste into the command box and use the browser menu → Add to Home
Screen. App shortcuts offer **New message**, **Voice command** and **Pair a
device**.

### Automated checks

All suites live in this repo under [`tests/`](tests/). Run them with the
project interpreter:

```bash
python tests/run_all.py
```

The runner preflights dependencies (`pip install -r requirements.txt`, then
`python -m playwright install chromium`) so a missing FastAPI or browser is an
actionable message rather than a traceback. The Chromium suite drives a real
dashboard across ten viewport sizes — including the 360 px boundary — and
covers pairing, WAKE visibility, command retry, reconnects, offline state,
confirmations, uploads, service worker, mic denial, mic survival across a
socket drop and a hidden tab, explicit stop, the encryption notice, and socket
ticket security. `test_phone_ws.py` covers the versioned protocol, tickets and
revocation; `test_device_persistence.py` covers restart/renewal;
`test_shell_routes.py` covers the served PWA routes, and
`test_standalone_ui.py` checks the APK's bundled standalone shell with a fake
native bridge: no desktop URL, no embedded key, key state, chat, local history,
the shared avatar and review/quiz panels. This command skips the two adb
harnesses unless you pass `--device` or `--wrapper` with a connected device and
APK; see [TESTING-MOBILE.md](TESTING-MOBILE.md) for those commands.

Real Android Chrome and iOS Safari QA is still a manual step, with a device-by-
device checklist in [TESTING-MOBILE.md](TESTING-MOBILE.md): microphone
permissions, audio playback, keyboard behavior, PWA installation, backgrounding
and poor networks. No automated suite can promise identical behavior across
every device and browser.
