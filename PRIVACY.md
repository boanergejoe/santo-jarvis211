# Privacy notice

## Short version

S.A.N.T.O runs on your computer; there is no S.A.N.T.O cloud service and no
built-in analytics endpoint. Voice, text and files leave the machine only to the
AI provider or plugins you choose. Your browser stays in the loop only as the
remote control.

## What stays on your machine

- API keys, plugin credentials and paired-device tokens: `config/api_keys.json`
  (git-ignored).
- Dashboard TLS key and certificate: `config/certs/` (git-ignored).
- Memory, routines, task checkpoints and reports: `memory/` and `reports/`.
- Phone uploads: `~/Downloads/S.A.N.T.O Uploads` when writable, otherwise
  `~/Documents/S.A.N.T.O Uploads`, then the repository's `uploads/` folder.
- Browser-side remote state: `sessionStorage` for the session token and pairing
  key, `localStorage` for the remembered device token, device id and mute
  preference.
- The service-worker cache stores only the installable interface — HTML, CSS,
  JavaScript, manifest and icons. It never caches API replies, commands,
  messages, tokens or files.

A fresh clone contains none of these files. `config/api_keys.json` and the other
runtime data are listed in `.gitignore`.

## What can leave the device

| Data | Destination | When |
|---|---|---|
| Microphone audio | Google Gemini Live by default | While a voice session is open. Mute or close the app to stop it. |
| Microphone audio, text, attached files | A different configured provider (local or hosted) | When you select that engine/provider. A local engine keeps this data on the machine. |
| Commands and conversation context | The active AI provider | Text commands from the phone enter the same conversation as spoken ones. |
| Uploaded files | Your desktop; then possibly the active provider or a plugin | When the assistant reads or acts on them. |
| Search queries, e-mail/calendar requests, smart-home commands | Only the plugins you configure and enable | Plugin-dependent; each plugin uses credentials you supply. |
| Tool names and arguments sent to an MCP server | Only a server you configured yourself | Every call waits for a fresh Yes/No confirmation; the model cannot approve it. |
| Calendar event details | Google Calendar, after you complete OAuth yourself | Listing is read-only; create and delete wait for a fresh confirmation. |
| Text sent to a VoiceStudio/OmniVoice service | The local endpoint or CLI you configured | No key is stored in the app; an env-var name is stored instead. |
| Knowledge-folder excerpts | The active model, only when you ask | The lexical index stays on this device; excerpts are bounded before they enter a prompt. |

Third-party providers process data under their own terms and retention rules.
S.A.N.T.O does not operate those services and cannot promise their deletion
behaviour. If you need no audio or text to leave the building, choose a local
engine (for example Whisper plus a model served by Ollama or LM Studio) and leave
hosted providers unconfigured.

## What the phone remote sends

The PWA does not talk to a S.A.N.T.O server on the internet. It talks to the
desktop app's dashboard on the same origin as the page you installed:

- microphone audio, text commands and attachments go to the desktop;
- assistant audio replies are mirrored to every paired phone;
- files the assistant produces can be downloaded by any paired phone;
- either the phone or the desktop can approve an irreversible action.

Use HTTPS and pair only devices you trust. See [SECURITY.md](SECURITY.md) for
transport details, token lifetimes and revocation.

## What standalone mode does

Standalone mode on Android has no desktop and no pairing token:

- Your Gemini API key is encrypted with a non-exportable Android Keystore key and
  is sent only as an HTTPS header to `generativelanguage.googleapis.com`. It is
  never shown to the page's JavaScript, written to logs or bundled in the APK.
  From `v1.1.9` a complete key is saved as soon as you paste it, without waiting
  for a network check. **SAVE KEY** still performs a live check and reports what
  Gemini said; if it fails or is inconclusive the key and the reason stay on
  screen instead of the field being cleared. From `v1.1.10`, phones whose
  Keystore has no RSA use a Keystore AES key or, as a last resort, a device-local
  AES key stored beside the ciphertext; the app says so on screen. The plaintext
  key is never stored at any tier.
- Chat text and history stay on the phone. Assistant replies come directly from
  Gemini; there is no S.A.N.T.O server in the path.
- **YouTube playback** is opt-in by command. A named song or video is searched on
  `youtube.com` from the phone, and the first real non-Shorts result is opened in
  the phone's YouTube app or browser. If auto-pick fails, only the filtered search
  page opens and the assistant says so. The search phrase leaves the phone only to
  YouTube; S.A.N.T.O does not run a playback service.
- **Shared files** stay private until you enable **All files on this phone** in
  Settings → Phone access. With it on, the assistant can list, find, read, write,
  delete or open files in Android shared storage such as Downloads, Documents,
  DCIM and Music. A file's text or file name is included in the tool result sent to
  Gemini when you ask about it; opening a file uses an installed app through a
  short-lived Android content permission. Other apps' private data and Android
  system partitions remain blocked by the OS. With the switch off, file tools stay
  inside the app's own `S.A.N.T.O` folder.
- **Screen access** is off until you enable it in Android's Accessibility
  settings. Only when you ask about your screen can a tool read one in-memory
  snapshot of the current window's text (labels and content descriptions).
  Password fields and S.A.N.T.O's own settings are excluded, so a typed key is
  not captured. There are no screenshots, pixels, keystrokes, recordings,
  screen-history files or continuous uploads. Turning the Android setting off
  stops the tool at once.
- A task that continues behind other apps runs as a foreground service with the
  persistent notification "S.A.N.T.O is working". It is scoped to your request
  and stops when the task ends; Notifications must be enabled to see it. No
  extra permission is granted by running in the background, and an Allow/Deny
  approval is refused if the app is not visible.

See [SECURITY.md](SECURITY.md) for the boundaries and how to revoke them.

## What S.A.N.T.O does not do

- It does not require an account or send telemetry to the project maintainer.
- It does not intentionally record phone microphone audio to disk. Conversation
  text may still appear in the desktop history, and background tasks can save
  their reports under `reports/`.
- It does not put bearer tokens in WebSocket URLs for current desktops; the
  legacy fallback is only for explicitly old servers and is announced on screen.
- It does not cache secrets in the offline PWA shell.

Your browser, operating system, tunnel provider or AI provider may keep their
own logs or caches. Those are outside this application's control.

## Your controls

- Choose a local engine instead of a hosted provider in **⚙ → ENGINE &
  PROVIDERS**.
- Mute the microphone, stop voice capture explicitly, or close the desktop app.
- Revoke paired devices from the desktop when a phone is lost or no longer
  trusted.
- Clear site data in the phone browser to remove locally stored remote tokens.
- Delete uploaded files from the upload folder, and delete task/report files in
  `memory/` and `reports/` when you no longer need them.
- Do not dictate passwords, medical or other sensitive information near an
  active microphone or into a hosted provider.

## Questions

For privacy-relevant bugs, use a private GitHub security advisory on
`boanergejoe/santo-jarvis211`. Please do not post keys, transcripts or personal
data in a public issue.
