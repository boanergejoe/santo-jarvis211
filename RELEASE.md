# Release decisions

`v1.0.0` was the source-only release. The Android APK is built from a tag only
after the full CI matrix passes. From `v1.1.5` the APK offers two modes:
a standalone phone-local assistant and the original desktop remote. There is no
Google Play AAB in these GitHub releases; the APK is the direct-install file.

## Current status — 2026-11-30

### Published — `v1.1.19` Bounded God's Eye View bridge

`v1.1.19` is tagged at `00f6df5` and published at
<https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.19>.
The first attempt failed: CI run `46328840210` and Release run `46328867846`
failed on Ubuntu and macOS at the 360px PWA header assertion; the Windows and
Android jobs passed. GitHub API confirmed that no `v1.1.19` release or asset
existed, so the unpublished tag was moved to the corrected commit. The final
CI run `46329763784` passed all seven jobs on Windows, macOS and Linux with
Python 3.11 and 3.14, including both real-browser suites and Android
`assembleDebug`. Release run `46329779234` passed all eight jobs, including the
reusable CI matrix and the signed `package` job.

Four assets were published: the signed APK, source ZIP, source tarball and
`SHA256SUMS.txt`. All three downloaded hashes matched after redownloading the
assets:

| Asset | SHA-256 |
|---|---|
| `santo-remote-v1.1.19.apk` | `62672bcc990d86d360e8f8a33fdaf6b1dde79fb03d99c92a191f52f430b0b4cd` |
| `santo-jarvis-v1.1.19-source.zip` | `0cea4d0a59323e44081538346cbe79015b68eb3a1f4f733364f36337c46b9d5e` |
| `santo-jarvis-v1.1.19-source.tar.gz` | `991ed7bd089d7ab4d0fc90de08534594ff05045c30e4ccfc4a92157bb7475da3` |

The release job's `apksigner` output pinned the signer SHA-256
`0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`, and
`aapt` reported `versionCode='10119' versionName='1.1.19'`. The published notes
were checked: they describe Increment 4, the compact phone header and the
email-only contact route, with no stale `v1.1.18` title or `v1.1.17` APK claim.
`v1.1.18` still points at `d102f68`, keeps its four assets and was not
rewritten.

This release adds the bounded God's Eye bridge in `core/gods_eye.py` and
`plugins/gods_eye.py`: four real keyless public feeds at caller-supplied
coordinates, with source attribution, no invented contacts, no camera or
second GUI, and vessels/cameras/cockpit/FLIR/person tracking declared-only.
It also makes the speaker, console and settings icons one compact header row
from 320px upward in both phone shells and changes `readme.md` to email-only
contact. No Kotlin/native source changed; the bundled standalone shell did, so
the signed APK reports `1.1.19` with the new compact icons. Physical-device QA
remains pending; an emulator and a signed artifact are not device sign-off.

### Published — `v1.1.18` Governed expansion foundations

`v1.1.18` is tagged at `d102f68` and published at
<https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.18>.
The full CI matrix passed in run `46325574341` at `d102f68` (all seven jobs
green); Release run `46325589251` succeeded and published four assets: the
signed APK, source ZIP, source tarball and `SHA256SUMS.txt`. The APK reports
version `1.1.18` (`versionCode` `10118`) and was verified against the pinned
signer SHA-256
`0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`.
The `v1.1.13`–`v1.1.17` tags and their assets remain untouched. The new
`v1.1.18` tag was moved before any release or asset existed, while CI failures
were corrected; no published release was overwritten.

This release adds three increments of governed capability without a second
task engine, router, GUI program or pip dependency:

- **Increment 1** — an independent Security Guardian owns the immutable policy
  baseline, combines it most-restrictively with the existing access policy,
  holds a global emergency stop and writes a redacted audit. An Executive
  orchestrator delegates role profiles to the existing task engine; a memory
  graph records typed entities, relationships and provenance; one health
  snapshot reports unknown as unknown.
- **Increment 2** — governed computer control re-checks the Guardian on every
  act-on-PC call. Personal Cloud prepares records locally with no transport;
  the research lab and development studio are views over existing runners;
  predictions quote stored facts at low confidence. Camera gestures use the
  same authority and a screenshot needs a fresh Yes/No.
- **Increment 3** — the digital twin is a bounded parameter trace, not a
  physics simulation. Finance is paper-only with no broker or live orders;
  each simulated order needs fresh inline approval. Robotics, spatial and
  extensions fail closed without a user-owned transport, probe or publisher
  key. Paired devices are redacted, start at autonomy Level 1 and cannot raise
  their own level. Adaptive feedback only reorders candidates the existing
  router already marked capable.

The local gate stayed green (`ALL_OK`) after the cross-platform CI fixes in
this tag: a Python 3.11-incompatible f-string in the CAD SVG exporter,
macOS `/var` versus `/private/var` and Windows 8.3 path comparisons, exact PNG
byte comparison in the brand-asset test, an lxml release without a Windows
Python 3.14 wheel (pinned through the new `constraints.txt` without changing
`requirements.txt`), a millisecond-collision in policy confirmation keys, and
transient Maven Central HTTP 429 responses in the Android build. The signed
APK changes no Android source: it behaves exactly like `v1.1.17` and is
published so the tagged source has a matching artifact. Physical-device QA
remains pending; an emulator is not device sign-off.

### Published — `v1.1.17` Private Telegram gateway

`v1.1.17` is tagged at `fbe5be3` and published at
<https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.17>.
The full CI matrix passed in run `46275801975` at `fbe5be3` (all seven jobs
green); Release run `46276146783` succeeded. The `v1.1.13`, `v1.1.14`,
`v1.1.15` and `v1.1.16` tags still point at their original commits and were not
retagged. This release adds a headless Telegram gateway for the computer and
changes no Android source: the signed APK reports version `1.1.17` but behaves
exactly like `v1.1.16`. It is published so the tagged source has a matching
signed artifact, not because the phone app gained a feature.

- **Phase 1** — polling bot with the token only in `SANTO_TG_BOT_TOKEN` and the
  numeric allow-list only in `SANTO_TG_ALLOWED_USER_IDS`; everyone else is
  logged and ignored. Text answers go through `core.gemini`, with read-only
  time, battery, system status and name-only folder listing, a headless long
  task queue with cooperative `/stop`, a redacted audit log and short wrapped
  replies for small screens.
- **Phase 2** — inline Yes/No approval built on the desktop app's own
  `core.confirm` gate: one-shot random tokens, wrong-user and stale-token
  rejection, 90-second expiry and cooperative execution. The only connected
  action is the harmless `/approvaltest` dry run. No real message, call, file
  write or computer control is available, and there are no standing
  pre-approved rules.
- **Phase 3** — private contacts in the git-ignored
  `config/contacts.private.json`, managed locally with
  `python -m gateway.contacts`. `/contacts` lists names only and `who is <name>`
  needs a fresh Yes/No tap before the saved detail is shown. Approved private
  values are audited as `[private detail withheld]`.

The full automated suite stayed green, including 30 Phase 1, 35 Phase 2 and 39
Phase 3 offline gateway checks, and a local `assembleDebug` build succeeded.
Live Telegram testing still needs the owner's BotFather token and numeric ID
in environment variables; neither is stored in the repo. Physical-device QA
remains pending.

### Published — `v1.1.16` Calls, research, work log and local/offline speech

`v1.1.16` is tagged at `b1c3fbd` and published at
<https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.16>.
The full CI matrix passed in run `46264598146` at `b1c3fbd` (all seven jobs
green); Release run `46267413752` succeeded. `v1.1.13`, `v1.1.14` and `v1.1.15`
tags and assets were verified unchanged. It keeps the `v1.1.15` Stark Console
and adds:

- **Phone calls and links** — standalone Android now exposes 34 native tools.
  `dial_number` opens the dialler with a reviewed number; `open_chat` opens a
  WhatsApp, Telegram, Messenger or public meeting chat; `call_in_app` and
  `click_call_button` use the user-enabled Accessibility service to tap only a
  visible, allow-listed call/join button. Android has no universal app-internal
  call intent, so S.A.N.T.O opens the real chat or meeting and asks for on-screen
  approval before a call/join is placed. The tapping path never types, scrolls,
  navigates, reads a password field or taps end/hang-up/decline.
- **Research on the phone** — `web_search`, `fetch_page` and `research_topic`
  fetch bounded public HTTP(S) text from native Kotlin. The standalone WebView
  stays network-free, page text is treated as untrusted evidence rather than
  instructions, and every redirect is checked against the public-address rule.
- **Visible work** — `core/worklog.py` records what was done with credentials
  redacted. Plugin and action loaders log every tool call; desktop tasks mirror
  their started/progress/tool/done/failed events into the same store. The work
  log appears in the desktop console, the PWA drawer and the APK console, and it
  can be cleared from any of them.
- **Local/offline answers** — APK Settings accepts an OpenAI-compatible local
  server (Ollama, LM Studio, llama.cpp, vLLM, or one running on the phone) and
  can prefer it for chat. It does not get Gemini function calling, so calls,
  research and device control still need Gemini; the UI says so instead of
  pretending an offline model can tap Android APIs. Speech prefers on-device
  recognition and voices and reports honestly when the phone has no offline
  voice. The network security config allows cleartext for those native local
  tools only; the remote WebView still requires HTTPS in release via `UrlRules`.
- The PWA service worker cache stays at `santo-shell-v11`; its work log comes
  from authenticated `/api/console/work-log`, never from the offline shell cache.

Coverage was extended by `test_worklog.py`, expanded `test_standalone_ui.py`
source/browser checks (34 tools, call/research controls, local model settings,
offline speech and the cleartext boundary), and a successful
`compileDebugKotlin compileDebugJavaWithJavac` build with JDK 21 and SDK 34.
The release gate was run `46264598146`; no release notes, tag or asset from an
earlier version were rewritten.

### Published — `v1.1.15` Stark Console, gestures and safe research downloads

`v1.1.15` is tagged at `ed1f3f7` and published at
<https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.15>.
`v1.1.13` and `v1.1.14` remain previous releases; their tags and assets were
not rewritten. The full CI matrix passed in run `46257702870` at `ed1f3f7` (all
seven jobs green); Release run `46257968610` succeeded. That release added one
Stark Console data store (`core/console.py`) shared by all three surfaces:

- **Desktop Qt window** — a `◈ CONSOLE` header button opens a nine-page overlay
  (`gui/console.py`) for daily assignments, to-dos, notes, reminders, research
  downloads, past chats, settings, gestures and an overview. Widgets live only
  on the Qt thread; live actions reach `main.py` through signals.
- **Phone PWA** — a console drawer drives the same dashboard API, so tasks,
  notes, reminders, gesture settings and chat deletion made on the phone are
  the ones the desktop sees. `console_state` broadcasts repaint an open drawer.
- **Android APK** — the standalone WebView gets a local console backed by
  `StandaloneRepository.kt` and `SantoBridge.kt`, and a proximity-sensor
  `AirGestureService.kt` for the same allow-listed media actions the webcam
  recogniser uses on the desktop. Gesture arming survives a restart and is
  reported from the live sensor.
- **Daily assignments** are weekly rules at a chosen local time on the desktop,
  stored in the routine file the scheduler already runs; there is no second
  desktop timer. Standalone Android has no desktop to schedule for, so its own
  assignments use local, doze-tolerant inexact alarms restored on boot. A fired
  task is counted, written into local history and notified; it asks Gemini only
  when the user has saved a key, and it reports failure instead of inventing an
  answer.
- **Safe research downloads** — `download_file` rechecks every redirect against
  the public-address rule, sanitises filenames, confines writes to the task's
  `files/downloads` folder and caps files at 50 MB.
- **Stored chats can be deleted** singly or with the whole history; the long-term
  summary goes with a deleted session.
- The PWA service worker cache moved to `santo-shell-v11` so installed clients
  received the console drawer offline. API calls, uploads and downloads stay
  uncached.

Coverage was extended with `test_console.py`, `test_hand_gestures.py`,
`test_desktop_console.py`, console sections in `test_pwa_browser.py` and
standalone console/alarm/gesture checks in `test_standalone_ui.py`.

### Published — `v1.1.14` reference hologram and phone settings parity

`v1.1.14` is tagged at `e5ae723` and published at
<https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.14>.
`v1.1.13` remains the previous release; its tag and assets were not rewritten.
The full CI matrix passed in run `46247501736` at `e5ae723` (all seven jobs
green).
The earlier `da29399` run `46243447443` failed only on Ubuntu because the saved
HUD-style aliases imported Qt, which needs `libEGL.so.1` there; those aliases now
live in Qt-free `core/hologram_style.py`, so settings checks run headlessly.
A later docs-only run `46246106429` hit a Windows-only `WinError 10053` while
posting the idempotent socket-drop control; the browser harness now retries that
transport race once so it cannot fail a release gate.

- The HUD centrepiece is now the exact hologram design from
  [AbuZar-Ansarii/Jarvis](https://github.com/AbuZar-Ansarii/Jarvis) (MIT, commit
  `c1f5fb5`; full notice in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)):
  the translucent Iron Man suit over an emitter pedestal, the levitating Arc
  Reactor sphere, and the two combined as the Stark hub. `core/hologram.py`
  paints it on the desktop with QPainter; `mobile/avatar.js` paints the same
  layers with Canvas2D in both the PWA and the APK's standalone WebView. The five
  original PNG layers ship in `assets/hologram/`, `mobile/hologram/` and the
  APK's bundled `standalone/hologram/`. Saved `hud_style` values keep their
  meaning (`face → suit`, `core → arc`, `dual → hub`). No WebGL, Flutter or new
  pip dependency is added, and no fake telemetry or stock imagery is introduced.
- The phone shows the same settings surface as the desktop. A gear button opens
  a drawer covering hologram, assistant, controls, audio, engine, plugins,
  memory, devices and tasks. Authenticated `GET /api/desktop-settings` returns a
  read-only, `no-store` snapshot of real desktop values built by
  `memory.config_manager.desktop_settings_summary()`; desktop-owned values are
  labelled "Desktop-managed" instead of pretending to be editable. The phone
  persists only `santo_hologram_style` locally. API keys, tokens, pairing IDs
  and provider credentials are never sent to or cached by the PWA.
- The PWA shell cache moves to `santo-shell-v10` and pre-caches the five
  hologram layers, so installed clients get the new design offline. API calls,
  uploads, downloads and settings snapshots are still never cached.
- Coverage: `test_hologram_portrait.py`, `test_shell_routes.py`,
  `test_pwa_browser.py` and `test_standalone_ui.py` exercise both renderers, the
  authenticated settings route and all three style controls. The tag was created
  only after run `46247501736` was green at `e5ae723`. Android debug QA on
  `emulator-5554`
  exercised the launcher, standalone mode and the remote WebView: no
  `com.santo.remote` fatal exception was observed, and suit/arc/hub selections
  persisted in the standalone WebView. Physical-device QA remains pending: the
  attached Infinix X669 stayed ADB unauthorized/offline.

### Published releases

- `v1.1.17` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.17>. It was
  tagged at `fbe5be3`; the full CI matrix passed in run `46275801975` (all seven
  jobs green) and Release run `46276146783` succeeded. The four published assets
  are exactly `santo-remote-v1.1.17.apk`,
  `santo-jarvis-v1.1.17-source.zip`, `santo-jarvis-v1.1.17-source.tar.gz` and
  `SHA256SUMS.txt`. All three downloaded assets matched the checksum file: APK
  `889e8bc2deede4e50a5565b48ac75f816926ac5022771a02ee4974df6ec5c28f`, source
  zip `aee98359fa6221005c5fdebc3bb3b5116b4115a03c1aa44be3c64c3a572980eb`,
  source tar.gz
  `63f99f0075a0664233a4a4235ea0f670809076df5b076fbed4203db7df3954a4`;
  `SHA256SUMS.txt` itself hashes to
  `7ccf557b210f0b38f289410dda394712a0d573bad0482cc6921b942bd3a55484`.
  `aapt dump badging` reported `versionCode='10117'` and
  `versionName='1.1.17'`; the APK Signature Block signer certificate SHA-256 is
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`. No
  earlier tag or asset was rewritten. Physical-device QA remains pending.
- `v1.1.16` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.16>. It was
  tagged at `b1c3fbd`; the full CI matrix passed in run `46264598146` (all seven
  jobs green) and Release run `46267413752` succeeded. The four published assets
  are exactly `santo-remote-v1.1.16.apk`,
  `santo-jarvis-v1.1.16-source.zip`, `santo-jarvis-v1.1.16-source.tar.gz` and
  `SHA256SUMS.txt`. All three downloaded assets matched the checksum file: APK
  `a22b6fe6e5233414f0def3090b7f5cb5b281f12eb536626d41a7f1275fcacffc`, source
  zip `aece5f5856eae396e6f82f4c44fd364057e666393951cad1b01ae6bfbc6bd280`,
  source tar.gz
  `da1d20e375fc2ed9c7a5e0bdc5b5af249680313ff83c24c80e60023f8fdf3ed6`;
  `SHA256SUMS.txt` itself hashes to
  `dbcb20dba31f91bc4ee289d59af3d36a648228dc433438b8f6d6863166e2b6cb`.
  `aapt dump badging` reported `versionCode='10116'` and
  `versionName='1.1.16'`; the APK Signature Block signer certificate SHA-256 is
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`. The
  `v1.1.13`, `v1.1.14` and `v1.1.15` assets were redownloaded and matched their
  recorded hashes. Physical-device QA remains pending.
- `v1.1.15` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.15>. It was
  tagged at `ed1f3f7`; the full CI matrix passed in run `46257702870` (all seven
  jobs green) and Release run `46257968610` succeeded. The four published assets
  are exactly `santo-remote-v1.1.15.apk`,
  `santo-jarvis-v1.1.15-source.zip`, `santo-jarvis-v1.1.15-source.tar.gz` and
  `SHA256SUMS.txt`. All three downloaded assets matched the checksum file: APK
  `e6f4ebceca1546370dbc971ecc74038f7b4863ddddeaef61e1d45261863928e7`, source
  zip `2e9223c087b6b783abc47141ce14bccc7b2f2eadb81e02a5c7c40646d9cfe94e`,
  source tar.gz
  `77c349e874ecf7c776ed98b0663be025d7ebd07c370700ce55e112306ec021f0`;
  `SHA256SUMS.txt` itself hashes to
  `b04a419e2555a09190af734bd4ac9d29633da0c67eef574f27de75a8dd7c7d2b`.
  `aapt dump badging` reported `versionCode='10115'` and
  `versionName='1.1.15'`; the APK Signature Block signer certificate SHA-256 is
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`. The
  release notes carry the Stark Console, gesture and safe-download work with no
  stale pending text. Physical-device QA remains pending.
- `v1.1.14` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.14>. It was
  tagged at `e5ae723`; the full CI matrix passed in run `46247501736` (all seven
  jobs green) and Release run `46247674699` succeeded. The four published assets
  are exactly `santo-remote-v1.1.14.apk`,
  `santo-jarvis-v1.1.14-source.zip`, `santo-jarvis-v1.1.14-source.tar.gz` and
  `SHA256SUMS.txt`. All three downloaded assets matched the checksum file: APK
  `bbdc0e9b1b739ed40d9544f14b00febb48227b182de448951067a39635a71ace`, source zip
  `c2b6ac2c5abeccfc4ce7b86eb57bf0979b0fd38c3be6483db7a261f40408a995`, source
  tar.gz `9129b9bc7d95248dc2a0abf13674d7dea6ce59eb0633ea0859e4b07214fc4d3a`;
  `SHA256SUMS.txt` itself hashes to
  `f7c1d0f5e64d8dc987170e221239b8b8a68cde9a684c39c8340f4c03988e77df`.
  `aapt dump badging` reported `versionCode='10114'` and
  `versionName='1.1.14'`; the APK Signature Block signer certificate SHA-256 is
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`. The APK
  bundles `assets/standalone/shared/avatar.js` and all five hologram PNGs, the
  source archives contain the QPainter/Canvas2D renderers and `santo-shell-v10`,
  and the release notes have no stale `v1.1.13` portrait paragraph. Emulator
  checks found no app crash in launcher, standalone or remote flows; physical
  device QA remains pending.
- `v1.1.13` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.13>. It was
  tagged at `826ec28`; the full CI matrix passed in run `46238348740` (all seven
  jobs green) and Release run `46238550457` succeeded. It replaces the wireframe
  head with a lit human hologram on desktop and phone: warm accent-tinted skin,
  a cranium-following hairline, sclera/iris/catchlight eyes, a nose highlight and
  articulated lips over a quieter projection lattice. The measured MediaPipe
  geometry, real-audio lip-sync, `v1.1.12` capability ports and all `v1.1.11`
  phone tools are unchanged; the PWA shell cache moves to `santo-shell-v9` so
  installed clients receive the new renderer. No fake telemetry or stock imagery
  is introduced. The four published assets are exactly
  `santo-remote-v1.1.13.apk`, `santo-jarvis-v1.1.13-source.zip`,
  `santo-jarvis-v1.1.13-source.tar.gz` and `SHA256SUMS.txt`. The checksum file has
  exactly three `dist/...` lines and all three downloaded assets matched it: APK
  `e9aa196605b5ef7ea870012a28ea2b14b6cb60133796a6d8f6ce6dbec8e98014`, source zip
  `e7e49d68435b6b2781e453cf52e3c608364bf9b996f9f9462f5dbf1dfaab3329`, source
  tar.gz `df12b983de842112b4cbceff96740d34623f374237353e8ea6ce1e061565863c`;
  `SHA256SUMS.txt` itself hashes to
  `7d15405ad9f8c0638d121d2c1d5e9a1f3c02a43149f19ad06d25c7308183521a`.
  `aapt dump badging` reported `versionCode='10113'`,
  `versionName='1.1.13'`; the APK Signature Block signer certificate SHA-256 is
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`. The
  source archives and the APK's bundled `avatar.js` were checked for the
  hologram renderer, and the release notes contain the `v1.1.13` hologram text
  with no stale `v1.1.12` paragraph. Physical-device QA remains pending.
- `v1.1.12` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.12>. It was
  tagged at `d1bf6f9`, whose full CI matrix passed in run
  `46215349500`; Release run `46215587765` succeeded. It keeps the official
  signing identity and the `santo-remote-vX.Y.Z.apk` filename. The signed APK
  hash is `eb2d2965f7dee842aa59d2586ee1a2b031a455f309737f299568a4d76bc6c752`.
  Its signer certificate SHA-256 was independently read from the APK Signature
  Block as `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`,
  and `aapt dump badging` reported `versionCode='10112'`,
  `versionName='1.1.12'`. All four downloaded assets matched
  `SHA256SUMS.txt`: APK `eb2d2965…c752`, source zip `41a4f2a0…3824`, source
  tar.gz `4a3f9658…8582`; the checksum file itself hashes to
  `51737dd2…1a9`. This release ports the remaining portable reference
  capabilities: 19 auto-discovered desktop plugins, real task pause/resume/
  clear-transcript controls, and a Qt-free triage renderer that fixes the
  headless Ubuntu CI failure. Fake reference telemetry remains excluded. No
  native Android tools changed; the Gemini key auto-save/Keystore fallback and
  the `v1.1.11` YouTube, shared-storage and icon work are carried forward
  unchanged. Physical-device QA remains pending.
- `v1.1.11` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.11>. It was
  tagged at `d76792c`, whose full CI matrix passed, and Release run
  `46209093868` succeeded. It keeps the official signing identity and the
  `santo-remote-vX.Y.Z.apk` filename. The signed APK hash is
  `2af9fd0c886af5a752fb7da801185872d3397c8d0b2e1e86d4cc7ef44096ac3a`; it was
  independently checked with `apksigner verify --print-certs` (signer digest
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`) and
  `aapt dump badging` (`versionCode='10111'`, `versionName='1.1.11'`). It adds a
  native search-then-play `play_youtube` tool for named songs and videos, opt-in
  All files access to Android shared storage (Downloads, Documents, DCIM, Music
  and similar folders), `find_files` and `open_file`, and a refined cyan
  legacy/adaptive/round launcher icon. The Gemini key auto-save, visible rejection
  reason and redaction behavior from `v1.1.9`–`v1.1.10` are unchanged. All four
  downloaded assets matched `SHA256SUMS.txt`. Physical-device QA for the new
  YouTube and file flows remains pending.
- `v1.1.10` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.10>. It was
  tagged at `c603876`, whose full CI matrix passed, and Release run
  `46205895229` succeeded. It keeps the official signing identity and the
  `santo-remote-vX.Y.Z.apk` filename. The signed APK hash is
  `1f9fdbaf1babb9310ed08d52dce27c5af05a239bf3b409f016d1349de7088c5e`; it was
  independently checked with `apksigner verify --print-certs` (signer digest
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`) and
  `aapt dump badging` (`versionCode='10110'`, `versionName='1.1.10'`). It fixes
  phones whose Android Keystore has no RSA
  (`no such algorithm: RSA for provider AndroidKeyStore`): key storage now steps
  down through RSA-wrapped AES, a Keystore AES key and a device-local AES key, so
  a pasted key is still saved and usable. The plaintext key is never stored at
  any tier, and the app discloses when the weaker device-local tier is in use.
  All four downloaded assets matched `SHA256SUMS.txt`. Physical-device QA remains
  pending because the attached phone stayed ADB unauthorized/offline.
- `v1.1.9` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.9>. It was
  tagged at `b262244`, whose full CI matrix passed, and Release run
  `46203181912` succeeded. It keeps the official signing identity and the
  `santo-remote-vX.Y.Z.apk` filename. The signed APK hash is
  `47d9d329067d432f07b574659d673e10b6719fbe922e22fe1789ea952d94429a`; it was
  independently checked with `apksigner verify --print-certs` (signer digest
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`) and
  `aapt dump badging` (`versionCode='10109'`, `versionName='1.1.9'`). It fixes the
  Android key flow: a complete Gemini key pasted into Settings is stored at once
  through the native `saveKeyNow` bridge and the existing Keystore-backed
  repository, without waiting for a live check or a second tap, and a failed
  check keeps the key and the provider's reason on screen instead of clearing
  the field. Only Gemini-looking keys are auto-stored, so partial typing cannot
  replace a working key; no key is returned to JavaScript or written directly to
  `config/api_keys.json`. All four downloaded assets matched `SHA256SUMS.txt`.
  Physical-device QA remains pending for the same reason as `v1.1.7`.
- `v1.1.8` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.8>. It was
  tagged at `175c50a`, whose CI matrix passed, and Release run
  `46198354834` succeeded. It keeps the official signing identity and the
  `santo-remote-vX.Y.Z.apk` filename. The signed APK hash is
  `4fb5cbc42d7e3559df1a32230451ed520b2db75caf7447d534063d4ede16a188`; it was
  independently checked with `apksigner verify --print-certs` (signer digest
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`) and
  `aapt dump badging` (`versionCode='10108'`, `versionName='1.1.8'`). The manifest
  declares the typed foreground service and the user-enabled accessibility
  service, and the bundled shell contains the honest key-check states with no
  browser network calls. It is a small follow-up to `v1.1.7`: answers now use the
  model name discovered by the live check instead of silently falling back to a
  pinned default, and screen snapshots exclude password fields and S.A.N.T.O's
  own settings so a typed key cannot be read back. All four downloaded assets
  matched `SHA256SUMS.txt`. Physical-device QA remains pending for the same
  reason as `v1.1.7`.
- `v1.1.7` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.7>. It was
  tagged at `b6d5a55`, whose CI matrix passed, and Release run
  `46197504972` succeeded. It keeps the official signing identity and the
  `santo-remote-vX.Y.Z.apk` filename. The signed APK hash is
  `28c5c59ed54ee6c29280e0736ed21bb9f143d2fc09a0b4bb93315017d0291067`; it was
  independently checked with `apksigner verify --print-certs` (signer digest
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`) and
  `aapt dump badging` (`versionCode='10107'`, `versionName='1.1.7'`). It saves a
  reachable key even when the live model check is inconclusive, with an honest
  warning, and adds user-enabled screen-text access plus task-scoped background
  operation behind a visible notification. All four downloaded assets matched
  `SHA256SUMS.txt`. Physical-device QA is **still pending** for the same reason
  as `v1.1.6`: the Infinix X669 stayed ADB unauthorized/offline.
- `v1.1.6` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.6>. It was
  tagged at `3c1a152`, whose CI matrix passed, and Release run
  `46193537029` succeeded. It keeps the official signing identity and the
  `santo-remote-vX.Y.Z.apk` filename. The signed APK hash is
  `733a5fb95cab7f6075e4bff890c72a4407bde5cd57f787c4743ffac23a140dca`; it was
  independently checked with `apksigner verify --print-certs` (signer digest
  `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`) and
  `aapt dump badging` (`versionCode='10106'`, `versionName='1.1.6'`). It adds
  on-screen confirmation for file deletion, app closing and message sending,
  named per-device rename/revoke from the desktop, and hardened Android BYOK
  storage. All four downloaded assets matched `SHA256SUMS.txt`.
  Physical-device QA is **still pending**: an Infinix X669 was attached but its
  ADB transport stayed unauthorized/offline and re-enumerated, so no install,
  display, microphone or camera check could be run on it.
- `v1.1.4` is published at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.4>, pointing
  at `4b8f723`. That APK is the original remote-only client.
- `v1.1.5` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.5>. It was
  tagged at `6020e82`, whose seven-job CI matrix passed, and Release run
  `46175490593` succeeded. It keeps the same signing identity and the
  `santo-remote-vX.Y.Z.apk` filename for continuity with existing download links,
  but the APK now contains both modes described in
  [Android client](#android-client). The downloaded APK hash is
  `9c660d2d8965e90d6600fe1cc8948570fcdba2943d1b8c12119a38ad0ff6d3e7`. All four
  published assets were downloaded and matched `SHA256SUMS.txt`; the APK was
  independently checked for the pinned signer, `versionCode='10105'`,
  `versionName='1.1.5'`, both activities and the bundled standalone assets, with
  no key material or browser network calls in the standalone JavaScript.
- All four required repository Actions secrets now exist:
  `SANTO_KEYSTORE_BASE64`, `SANTO_KEYSTORE_PASSWORD`, `SANTO_KEY_ALIAS` and
  `SANTO_KEY_PASSWORD`. Only their names are recorded here; values are never
  inspected, printed or committed.
- The **official APK signing identity** is the key held in those GitHub secrets:
  `CN=Loku Santo, OU=SANTO, O=santopro, L=kigali, ST=kigali, C=25`, SHA-256
  digest `0b363b3af8b8186a16cd6829d5e460c308a2d9264935a02660bbc5b41e79c7bc`.
  The Release workflow pins that digest so a different keystore cannot silently
  publish a "signed" APK.
- `v1.1.3` is **published** at
  <https://github.com/boanergejoe/santo-jarvis211/releases/tag/v1.1.3>. It was
  tagged at `85dc901`, whose six-job CI matrix passed, and Release run
  `46170185212` succeeded. It adds the phone-rendered 3-D head, mirrored
  content/review/quiz panels and a deterministic fix for the macOS
  upload-cancel test. Published assets: the signed APK, source zip, source
  tar.gz and `SHA256SUMS.txt`. The downloaded APK hash is
  `81ab396e8784d6a00e854d286a07cd9c6250eaa27fca75ec7652a56c8aa7f6d6`.
- `v1.1.1` was tagged at `33f4344` and its six-job Python/PWA CI matrix passed.
  The Release run built and signed the APK, then correctly failed at
  `Verify signed APK and checksums`: the GitHub keystore produced signer digest
  `0b363b3a…79c7bc`, not the earlier local test key `70718063…fc16f4`. **No GitHub
  Release or assets were published under `v1.1.1`.**
- `v1.1.2` was tagged at `f0f18c2` after the signer pin was updated to the
  official GitHub keystore. The APK signed by the expected digest and carried the
  right version, but the job failed because `SHA256SUMS.txt` records paths from
  the repository root while the verification step ran from inside `dist/`.
  **No GitHub Release or assets were published under `v1.1.2`.**
- `v1.1.0` is tagged at `441611e` and its six-job Python/PWA CI matrix passed.
  **No release assets were published under `v1.1.0`.** The Release run stopped at
  `Prepare Android signing keystore` because `SANTO_KEYSTORE_BASE64` was not
  configured.
- The Android project has also been compiled locally with JDK 17 and Android SDK
  34. A local verification APK was built with the one-time JKS keystore created
  by `android/tools/release-toolchain.ps1` and checked with
  `apksigner verify --print-certs` (certificate
  `CN=S.A.N.T.O Remote, OU=Release, O=Santo, C=US`, SHA-256 digest
  `707180631a6dcdcab3c2db5f7af270348e0e2af2968e7977c01bd7ad62fc16f4`) and
  `aapt dump badging` (`versionCode='10100'`, `versionName='1.1.0'`). That local
  test key is **not** the official release identity; it and its secret values
  live outside the repository and are not committed.
- `tests/android_wrapper_check.py` reached `ALL_OK` on emulator `emulator-5554`
  with the debug APK over `adb reverse`. It covers install, setup, exact manual
  URL entry, pairing, the `/ws/phone` socket, the WebView audio permission
  request plus the Android runtime grant, and an authenticated blob download.
  It checks that the QR **button exists**; it does not drive the camera scanner.
  The emulator has no usable audio source, so capture start is reported as
  `INFO absent`; the permission path itself is verified in logcat.
- `tests/android_wrapper_check.py` also returned `ALL_OK` with the signed
  release APK over a trusted HTTPS tunnel, covering the same install, pairing,
  socket, microphone-permission and authenticated-download checks. A quick
  tunnel that rotates its hostname mid-run is detected as `HOST_DRIFT` and must
  be rerun with the tunnel's current URL. Details are in
  [`TESTING-MOBILE.md`](TESTING-MOBILE.md).
- Physical Android and physical iPhone/iPad Safari checks are still pending. An
  emulator is not physical-device sign-off.
- CI now also compiles `android/` with `assembleDebug` on every push and PR, and
  the Release job verifies that the APK is signed, carries the tag's version,
  and that every published asset has a checksum before uploading anything.

## Where this project is published

- Canonical source: <https://github.com/boanergejoe/santo-jarvis211.git>
- Downloads: [GitHub Releases](https://github.com/boanergejoe/santo-jarvis211/releases) in the same repository.
- GitHub Pages is not a host for the running assistant. The phone remote is
  served by the desktop app's dashboard process, which provides the microphone,
  WebSocket and computer-control bridge. Static hosting can only be used for a
  separate landing page or documentation site.

## What a release contains

- `v1.0.0`: source zip, source tar.gz and `SHA256SUMS.txt`.
- `v1.1.3`: the first published APK release — the same source archives plus
  `santo-remote-v1.1.3.apk` and its SHA-256 entry in `SHA256SUMS.txt`. Direct APK:
  <https://github.com/boanergejoe/santo-jarvis211/releases/download/v1.1.3/santo-remote-v1.1.3.apk>.
- `v1.1.4`: remote-only APK at `4b8f723`, same asset layout.
- `v1.1.5`: same asset layout and filename pattern, with the standalone mode
  added to the APK. Direct APK:
  <https://github.com/boanergejoe/santo-jarvis211/releases/download/v1.1.5/santo-remote-v1.1.5.apk>.
- `v1.1.6`–`v1.1.11`: same four assets and filename pattern.
- `v1.1.12`: same four assets and filename pattern, rebuilt at the new version
  with the portable reference-capability ports on the desktop side. Direct APK
  for the current `v1.1.12`:
  <https://github.com/boanergejoe/santo-jarvis211/releases/download/v1.1.12/santo-remote-v1.1.12.apk>.
  Keep using the latest GitHub Release link rather than a hardcoded version if
  you want the current build.
- No Windows installer, macOS app bundle or Linux package. Those are deliberate
  non-goals; `python setup.py` is the supported install path, and
  `python setup.py --check` is the fast integrity check used by CI.
- No AAB is published here. Play Store distribution would need a separate
  `bundleRelease` pipeline and Play Console enrolment.

This is a desktop program. Serving only `mobile/` from Render, PythonAnywhere
or GitHub Pages would not provide the desktop bridge the remote controls.

## Android client

From `v1.1.5` the APK opens a mode chooser; before that it was a remote-only
Kotlin WebView wrapper.

### Standalone assistant (new in v1.1.5)

- Runs on the phone with **no desktop pairing and no dashboard address**. The
  shell is bundled in `assets/standalone/`, so there is no server to reach.
- Chat history and settings are local. Voice input/output use the phone's own
  `SpeechRecognizer` and `TextToSpeech`. The same 3-D head and review/quiz panels
  as the remote UI are bundled rather than reimplemented.
- Replies come from direct HTTPS `generateContent` calls in native Kotlin. The
  user supplies a Gemini API key in Settings; **no key is bundled or committed**.
  It is AES-GCM encrypted with a random key wrapped by a non-exportable Android
  Keystore RSA key, and is never returned to WebView JavaScript or written to logs.
- The narrow `SantoBridge` exposes only status, history, key set/delete, model,
  mute, prompts, voice, speech, clear-chat and opening the remote setup. It cannot
  open arbitrary URLs or start desktop transport; phone actions are separate
  native tools with their own Android permission checks.
- Standalone is **not offline**: model replies need internet and a valid key. It
  controls the phone it runs on, not a computer; desktop files and desktop
  confirmations belong to remote mode.
- All model calls have finite timeouts and a small fallback ladder, with errors
  redacted so a key cannot leak into the chat view. From `v1.1.8` a model name
  discovered by the live check is also used for answers, not just stored.
  From `v1.1.9` a complete key is saved natively as soon as it is entered, and a
  failed check leaves the key visible with the provider's reason instead of
  clearing the field. From `v1.1.10` storage steps down through Keystore AES and
  device-local AES when the phone's Keystore has no RSA, with on-screen disclosure.
- From `v1.1.11`, a named song or video uses the native `play_youtube` tool: it
  resolves the first non-Shorts video from YouTube's search page and opens the
  watch URL so playback starts on the phone. If auto-pick fails, it opens the
  filtered search page and says manual selection is needed; it never reports a
  search as completed playback. `find_files` and `open_file` join the file tools,
  and opt-in All files access covers Android shared storage such as Downloads,
  Documents, DCIM and Music. Paths are canonical-checked against external storage,
  `open_file` shares through a `FileProvider`, and other apps' private data and
  system partitions remain blocked by Android.
- From `v1.1.11`, the launcher art is a refined cyan vector identity with legacy,
  adaptive and round resources instead of the earlier flat bolt.
- From `v1.1.7`, screen text is available only through an Android accessibility
  service the user enables in system settings; it reads visible text on request,
  excludes password fields and S.A.N.T.O's own settings from `v1.1.8`, and is
  never a screenshot. Tasks continue behind other apps under a foreground-service
  notification, and approvals are refused while the app is not visible.

### Desktop remote (unchanged)

- Setup accepts an HTTPS dashboard address, or scans the desktop QR code when
  that QR advertises an HTTPS origin. The desktop defaults to a plain LAN `http://`
  QR, which the APK rejects; set `dashboard_public_url` in `config/api_keys.json`
  to a trusted HTTPS tunnel/proxy origin before opening **Remote Control**.
  Camera permission is requested only when the scan button is used.
- Navigation is locked to the selected dashboard origin. JavaScript and DOM
  storage are enabled; mixed content and TLS certificate errors are rejected.
  There is no `cleartextTrafficPermitted` escape hatch in release builds.
- Runtime microphone permission is required for voice; file selection and
  authenticated blob downloads are handled by the wrapper.
- Browser background microphone behaviour remains best-effort. Guaranteeing
  native-style background capture would require a foreground service in a
  separate, fully native client.

## Signing

The release workflow builds the APK with a keystore supplied by GitHub Actions
secrets. The keystore and passwords are never committed:

- `SANTO_KEYSTORE_BASE64` — base64-encoded JKS/PKCS12 keystore.
- `SANTO_KEYSTORE_PASSWORD`
- `SANTO_KEY_ALIAS`
- `SANTO_KEY_PASSWORD`

A tag whose workflow lacks these secrets fails rather than publishing an
unsigned APK. Keep the release keystore backed up outside the repository; losing
it prevents future updates signed with the same identity.

### Create the signing key (one time)

The repository helper finds a JDK even when `keytool` is not on `PATH`, forces
the JKS keystore type (so the store and key passwords are both honoured), and
writes the four secret values to a file outside the repository:

```powershell
.\android\tools\release-toolchain.ps1 -CreateKeystore `
    -KeystoreDir "$env:USERPROFILE\.santo-release"
```

If the JDK or SDK lives in a non-standard place, pass `-JavaHome` and
`-AndroidHome` as well. Back up the keystore and both passwords securely, keep
them out of the repository, and use the same key for every later release. The
helper writes `github-secrets.txt` beside the keystore; copy those four values
into the Actions secrets. To encode an existing keystore by hand:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes(".\santo-release.jks")) | Set-Clipboard
```

In the repository, open **Settings → Secrets and variables → Actions → New
repository secret** and add the four names above. Use the passwords and alias
from the `keytool` run. Never paste a keystore or password into an issue, a
commit, or release notes.

After the secrets exist, push `main`, wait for its CI matrix to pass, then tag
that exact commit with a **new** plain `vX.Y.Z` tag. Never force-move a public
tag: `v1.1.0`–`v1.1.2` are kept as historical failed release attempts.

```bash
git push origin main
git tag -a v1.1.5 <final-green-commit> -m "S.A.N.T.O v1.1.5"
git push origin v1.1.5
```

The workflow requires the tag commit to equal the commit whose CI matrix ran, so
a dispatch from stale `main` is rejected. Pushing the tag starts the Release job
automatically; **Actions → Release → Run workflow** is only for recovering an
existing tag from the branch whose CI ran on that exact commit. Confirm the
release contains `santo-remote-vX.Y.Z.apk`, the source archives and a
`SHA256SUMS.txt` covering all three.

`SHA256SUMS.txt` lists paths as `dist/...`. To verify a download, put the three
assets in a `dist` folder beside it:

```bash
mkdir -p dist
mv santo-remote-vX.Y.Z.apk santo-jarvis-vX.Y.Z-source.* dist/
sha256sum -c SHA256SUMS.txt
```

## License

The release is licensed under
**[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)** — personal,
non-commercial use with attribution. That restriction is intentional. Commercial
distribution or selling the app needs a separate licence from the maintainer.
Third-party components keep their own notices, listed in [`readme.md`](readme.md).

## Release gate and QA limits

- Before tagging: all six CI jobs (Windows, macOS and Linux × Python 3.11 and
  3.14) must pass `tests/run_all.py`, including the real Chromium remote-PWA
  suite and `tests/test_standalone_ui.py` (bundled shell with a fake native
  bridge, no key and no desktop), and the `Android APK / assembleDebug` job must
  compile the Kotlin sources including the standalone package.
- The wrapper is checked separately with `tests/android_wrapper_check.py`: APK
  installation, setup screen, exact manual URL entry, pairing, WebSocket
  connection, WebView microphone permission and authenticated download. The QR
  scanner button is only checked for presence, not driven through the camera.
  An emulator is not physical-device sign-off.
- Physical Android and physical iPhone/iPad Safari checks remain pending until
  they are run on real hardware. Standalone mode in particular has only had
  source checks, a debug APK build and a browser run with a fake bridge; it has
  not been exercised on a real phone. Release notes must keep that limit visible.
- Review [`SECURITY.md`](SECURITY.md) and [`PRIVACY.md`](PRIVACY.md) before
  exposing the remote to a network.
