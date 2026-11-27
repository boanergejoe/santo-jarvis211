# Install S.A.N.T.O on any device

S.A.N.T.O is a desktop voice assistant. The **remote** is a small installable web
app (a PWA) that runs on Android, iPhone/iPad, macOS, Windows and Linux from one
set of files. It uses the phone's microphone and keyboard, and sends the commands
to the S.A.N.T.O app running on your computer.

Nothing is compiled per platform and no app store is involved: a browser installs
it with **Add to Home Screen** / **Install app**, after which it opens full-screen
like a normal app.

The source is at **https://github.com/boanergejoe/santo.git**:

```bash
git clone https://github.com/boanergejoe/santo.git
cd santo
python setup.py
python main.py
```

---

## 1. Start the remote

1. Launch S.A.N.T.O on the computer (`python main.py`).
2. Open **Remote Control** in the app and scan the QR code with the device, or
   type the address it shows into that device's browser.
3. Enter the one-time pairing key.

The pairing key expires after ten minutes. A paired device stays paired until you
press **Revoke all devices** in the desktop app.

## 2. Install it

| Device | Steps |
|---|---|
| **Android (Chrome)** | Open the address → menu `⋮` → **Install app** / **Add to Home screen**. |
| **iPhone / iPad (Safari)** | Open the address → **Share** → **Add to Home Screen**. Chrome/Firefox on iOS cannot install PWAs; use Safari once. |
| **Windows / macOS / Linux (Chrome or Edge)** | Open the address → click the install icon in the address bar, or menu → **Save and share** → **Install page as app**. |

The app then opens without browser bars, has its own icon, and keeps the last
screen available offline (the service worker caches only the interface — never a
pairing key, token, message or command).

## 3. About HTTPS (important on phones)

Browsers only allow a web app to be installed — and only allow a service worker
to run — on a **secure origin**. `localhost` counts as secure, but a plain
`http://192.168.x.x:PORT` address on a phone does **not**.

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

S.A.N.T.O also has a built-in self-signed HTTPS mode
(`"dashboard_https": true` in the settings). It is enough for local testing once
you accept the certificate on the device, but a real certificate is what makes
installation reliable across every phone and browser.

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
  backoff, a heartbeat, online/offline status and automatic token renewal from
  the remembered device token. A stale token no longer means "refresh to fix".
- **Same desktop actions.** Commands enter the same conversation as spoken ones,
  so every Windows/macOS/Linux control is available: apps, files, volume,
  brightness, windows, browser, reminders, messaging and more. For the three
  irreversible ones (shutdown, restart, Wi-Fi), the confirmation banner appears
  on the phone as well as the desktop — either device can approve it.
- **Files both ways.** Attachments upload to the computer; files the assistant
  receives appear as download cards on every paired device.
- **Discovery without a native app.** `GET /api/discovery` publishes the protocol
  version and audio format with no secrets, so a future native client can use the
  same `/api/*` and `/ws/*` endpoints instead of inventing a new protocol.

## 4. Updating

The interface version is cached under `santo-shell-v3` in `mobile/sw.js`.
When you change the HTML/CSS/JS, bump that name so devices pick up the new shell
on their next visit. API calls, tokens and commands are never cached.

## The mobile core

The installable app lives in `mobile/` as its own module, not as a page buried
in the desktop dashboard:

- `mobile/index.html` — the mobile-first shell (safe-area padding, 44px touch targets).
- `mobile/core.js` — the phone client: pairing, AES-GCM, WebSocket, voice, files,
  install prompt, and Android **Share to S.A.N.T.O** handling.
- `mobile/login.html` — pairing screen, also installable.
- `mobile/manifest.webmanifest` — install metadata, app shortcuts and share target.
- `mobile/sw.js` — offline shell cache; deliberately excludes `/api/`.
- `mobile/icon-*.png` — standard and maskable icons for Android/iOS.
- `dashboard/server.py` — the desktop-side bridge that serves `mobile/` on the
  same origin as the API, so no CORS exception or URL token is needed.

On Android you can share a link or a snippet from any app into S.A.N.T.O: the
share target opens the shell with the text pre-filled, ready to send. App
shortcuts offer **New message**, **Voice command** and **Pair a device**.
