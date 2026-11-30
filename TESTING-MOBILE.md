# Mobile / dashboard verification

Automated checks live in this repo under [`tests/`](tests/) — they are not in a
temporary folder. Run the Python/PWA suite with the project interpreter:

```bash
python tests/run_all.py
```

The two adb harnesses are opt-in (`--device` / `--wrapper`) because they need a
connected Android device; see the device sections below.

That script installs nothing. It runs `py_compile`, `node --check` (including
the APK's standalone JavaScript), the PWA route smoke test, the versioned
protocol/ticket/revocation test, paired-device persistence, the HTTPS
QR/manual-URL test, the shared-console, work-log and gesture tests, an offscreen
Qt console test, and two real Chromium browser suites. The remote PWA suite
checks that the reference hologram paints at every viewport width, that its
state follows the desktop, that the settings drawer mirrors the desktop
categories and persists only the hologram style, and that content/review/quiz
panels reach the phone and return quiz answers as commands. It also opens the
console drawer and checks daily assignments at a chosen time, to-dos,
reminders, notes, gesture settings, research requests, the work log, single
chat/report deletion, whole-history clear and a 320px layout with no horizontal
overflow. The standalone suite loads the exact APK shell with a fake native
bridge and checks no-key state, live key rejection, BYOK save, chat, local
history, phone-permission rows, Allow/Deny approvals, tool results, the bundled
avatar and its offline hologram layers, the three style buttons and review/quiz
panels without a desktop or a real key. Its source checks cover 34 native
tools, call/link and research boundaries, local model settings, offline speech
preference and the cleartext boundary that still keeps the remote WebView
HTTPS-only, alongside local daily alarm scheduling, boot restore, time
validation, no exact-alarm permission, persisted gesture arming and a gesture
test that does not change a real track. The browser half opens the standalone
console and exercises task add/pause/delete, notes, calls/links, research,
work-log clear and ARM/TEST/disarm through the fake bridge.
First-time browser setup:

```bash
pip install -r requirements.txt
python -m playwright install chromium
```

Use `SANTO_SKIP_BROWSER=1 python tests/run_all.py` on a machine where Chromium
cannot be installed; the Python-side checks still run.

### Recorded results — 2026-11-28/29

| Check | Environment | Result |
|---|---|---|
| `python tests/run_all.py` | Windows, project `.venv` | `ALL_OK` |
| `python tests/test_pwa_browser.py` | Headless Chromium, fake microphone | `ALL_OK`; `320×640` Send on screen at `bottom=630`, plus an explicit stale `--app-h` guard |
| `python tests/test_standalone_ui.py` | Headless Chromium, fake `SantoBridge`, no desktop or key | `ALL_OK`; no-key BYOK prompt, rejected key stays visible with the reason and is not stored, complete key auto-saves through `saveKeyNow` without SAVE KEY and goes straight to LOCAL, verified key closes Settings, inconclusive check saves with an honest warning, key never in DOM, live model choice, native save before UI round trip, stuck-key timeout guard, chat/local history, permission rows, Allow/Deny callbacks including Wi-Fi, tool results, no duplicated reply, bundled avatar, review/quiz panels, remote mode still reachable, source checks for user-enabled screen reading, foreground-service tasks and no invisible approvals, no page errors |
| `gradlew assembleDebug` after the phone-tool change | Windows, JDK 17 + Android SDK 34 | `BUILD SUCCESSFUL`; native phone-tool layer compiled and APK packaged with `assets/standalone/...` |
| `gradlew assembleDebug` after the `v1.1.9` auto-save change | Windows, JDK 17 + Android SDK 34 | `BUILD SUCCESSFUL`; `saveKeyNow` and the updated shell compile and package into the debug APK |
| `gradlew assembleDebug` after the `v1.1.10` Keystore fallback | Windows, JDK 17 + Android SDK 34 | `BUILD SUCCESSFUL`; RSA → Keystore AES → device-local AES cascade compiles and packages into the debug APK |
| `gradlew assembleDebug` after the `v1.1.11` YouTube, shared-storage and icon work | Windows, JDK 17 + Android SDK 34 | `BUILD SUCCESSFUL`; `play_youtube`, `find_files`, `open_file`, FileProvider, All files access and the refined adaptive/round vector icon compile and package into the debug APK |
| `python tests/run_all.py` after the `v1.1.11` tool additions | Windows, project `.venv`, headless Chromium | `ALL_OK`; 27 native tool declarations, shared-storage setting disclosure, search-then-play prompt guidance, canonical-path checks, icon resources and all earlier key/permission/panel checks pass |
| `python tests/run_all.py` after the `v1.1.12` reference-gap ports | Windows, project `.venv`, `SANTO_SKIP_BROWSER=1` | `ALL_OK`; 137 Python files compile, 20 new reference-gap tests pass with no network/model/display, 7 headless HUD/audio tests pass, and plugin discovery reports 19 active plugins |
| `python tests/run_all.py` after the `v1.1.13` hologram portrait | Windows, project `.venv`, `SANTO_SKIP_BROWSER=1`, then separate browser suites | `ALL_OK`; 138 Python files compile, 6 new hologram tests pass including a QImage render check, `node --check mobile/avatar.js` passes, and the source checks confirm the `santo-shell-v9` cache bump. The Chromium remote-PWA and standalone-shell suites both pass; the phone canvas reports painted and warm-toned face pixels, and a QImage render check confirms warm skin survives a cyan desktop theme |
| `python tests/run_all.py` after the reference-hologram + phone-settings work | Windows, project `.venv`, headless Chromium | `ALL_OK`; QImage render checks confirm the suit, Arc sphere and hub paint distinct cyan/gold layers, `test_shell_routes.py` verifies the allowlisted hologram route and the authenticated no-store settings endpoint, the PWA suite confirms 31 settings fields, three style buttons and `santo-shell-v10` with all five PNGs cached offline, and the standalone suite confirms the bundled style controls. Physical-device QA remains pending. |
| `python tests/run_all.py` after the Stark Console work | Windows, project `.venv`, headless Chromium | `ALL_OK`; 147 Python files compile, 7 console-store tests (daily rule, redirect loop, 50 MB cap, sanitised filename), 7 gesture classifier/plugin tests and 3 offscreen Qt console tests pass; the PWA suite checks the console drawer, chat deletion, 320px fit and `santo-shell-v11` offline cache; the standalone suite checks task add/pause/delete, notes and gesture arm/test/disarm through the fake bridge, while source checks confirm local alarms, boot restore and no exact-alarm permission |
| `python tests/run_all.py` after the calls/research/work-log/local-model work | Windows, project `.venv`, headless Chromium | `ALL_OK`; 34 native phone tools, credential-redacted work-log tests, console call/research/work-log controls, local endpoint/model/offline-speech settings, and source checks for visible-only call taps, research redirects and the HTTPS-only remote WebView |
| `gradlew compileDebugKotlin compileDebugJavaWithJavac` after the standalone alarm/gesture work | Windows, JDK 21 + Android SDK 34 | `BUILD SUCCESSFUL`; `DailyTaskScheduler.kt`, `DailyTaskReceiver.kt`, `AirGestureService.kt` and the bridge changes compile and package; only pre-existing deprecation warnings remain |
| `gradlew compileDebugKotlin compileDebugJavaWithJavac` after the calls/research/local-model work | Windows, JDK 21 + Android SDK 34 | `BUILD SUCCESSFUL`; `WebTools.kt`, `LocalModelClient.kt`, `SantoScreenService.kt`, the bridge and repository changes compile; only pre-existing deprecation warnings remain |
| CI matrix after the `v1.1.19` header fix | GitHub Actions `00f6df5`, run `46329763784` | `success` on Windows/macOS/Linux with Python 3.11 and 3.14; 7/7 jobs green, including the 360px PWA boundary, compact standalone icon rows at 320/359/360/375/390px, the God's Eye bridge suite, both browser suites and Android `assembleDebug` |
| CI matrix after the `v1.1.16` commit | GitHub Actions `b1c3fbd`, run `46264598146` | `success` on Windows/macOS/Linux with Python 3.11 and 3.14; 7/7 jobs green, including console/work-log browser suites and Android `compileDebugKotlin compileDebugJavaWithJavac` |
| CI matrix after the `v1.1.15` commit | GitHub Actions `ed1f3f7`, run `46257702870` | `success` on Windows/macOS/Linux with Python 3.11 and 3.14; 7/7 jobs green, including console/work-log browser suites and Android `assembleDebug` |
| CI matrix after the `v1.1.14` release-candidate commit | GitHub Actions `c04f8f1`, run `46246548607` | `success` on Windows/macOS/Linux with Python 3.11 and 3.14; 7/7 jobs green, including reference hologram, Qt-free alias, full browser suites and Android `assembleDebug` |
| CI matrix after the `v1.1.13` commit | GitHub Actions `826ec28`, run `46238348740` | `success` on Windows/macOS/Linux with Python 3.11 and 3.14; 7/7 jobs green, including hologram tests, full browser suites and Android `assembleDebug` |
| CI matrix after the `v1.1.12` commit | GitHub Actions `d1bf6f9`, run `46215349500` | `success` on Windows/macOS/Linux with Python 3.11 and 3.14; full browser suites, new gap tests and Android `assembleDebug` all passed |
| Phone avatar + assistant panels | Same Chromium run | `ALL_OK`; head paints at 320–1440px, follows sleep state, panel/quiz events render and quiz answers return as commands |
| `python tests/android_device_check.py --adb … --serial emulator-5554` | Android emulator, `sdk_gphone64_x86_64` | `ALL_OK` — permissions, keyboard, audio, HOME-backgrounding, socket drop/reconnect and screen off/on |
| Android Media Session metadata | Same emulator | `INFO absent` — Chrome may not publish it without a real audio track; the app's own audio state is still checked |
| Android WebView APK wrapper (debug) | Emulator `sdk_gphone64_x86_64`, `adb reverse` | `ALL_OK` — install, setup, QR button presence, exact manual URL entry, pairing, socket, WebView mic request + Android grant, authenticated blob download; audio-source start `INFO absent` (emulator has no usable mic) |
| Android debug APK reference-hologram flows | Emulator `emulator-5554`, `adb` UI dump + WebView DevTools | No crash reproduced in launcher, standalone or remote mode; no `com.santo.remote` fatal exception in logcat; suit/arc/hub clicks changed `getStyle()` and `localStorage` in the bundled shell. Physical-device QA remains pending. |
| Android WebView APK wrapper (signed release) | Emulator `sdk_gphone64_x86_64`, trusted HTTPS tunnel | `ALL_OK` — signed JKS APK installs, accepts only the HTTPS origin, pairs, opens the socket, requests/grants the mic and saves the authenticated download; audio-source start `INFO absent` (emulator has no usable mic) |
| GitHub Release `v1.1.3` | Release run `46170185212`, public asset downloads | `success` — signed APK, source archives and `SHA256SUMS.txt` published; all three downloaded hashes match; APK hash `81ab396e8784d6a00e854d286a07cd9c6250eaa27fca75ec7652a56c8aa7f6d6` |
| GitHub Release `v1.1.5` | Release run `46175490593`, public asset downloads | `success` — signed APK with standalone + remote modes, source archives and `SHA256SUMS.txt` published; all four downloaded hashes match; APK hash `9c660d2d8965e90d6600fe1cc8948570fcdba2943d1b8c12119a38ad0ff6d3e7`; signer digest, `versionCode='10105'`, `versionName='1.1.5'`, both activities and bundled standalone assets verified; no key material or browser network calls in standalone JavaScript |
| GitHub Release `v1.1.7` | Release run `46197504972`, public asset downloads | `success` — signed APK, source archives and `SHA256SUMS.txt` published; all four downloaded hashes match; APK hash `28c5c59ed54ee6c29280e0736ed21bb9f143d2fc09a0b4bb93315017d0291067`; signer digest `0b363b3a…79c7bc`, `versionCode='10107'`, `versionName='1.1.7'` verified; inconclusive key saves, screen access and background tasks are in the signed build |
| GitHub Release `v1.1.8` | Release run `46198354834`, public asset downloads | `success` — signed APK, source archives and `SHA256SUMS.txt` published; all four downloaded hashes match; APK hash `4fb5cbc42d7e3559df1a32230451ed520b2db75caf7447d534063d4ede16a188`; signer digest `0b363b3a…79c7bc`, `versionCode='10108'`, `versionName='1.1.8'` verified; foreground and accessibility services declared in the signed manifest |
| GitHub Release `v1.1.9` | Release run `46203181912`, public asset downloads | `success` — signed APK, source archives and `SHA256SUMS.txt` published; all four downloaded hashes match; APK hash `47d9d329067d432f07b574659d673e10b6719fbe922e22fe1789ea952d94429a`; signer digest `0b363b3a…79c7bc`, `versionCode='10109'`, `versionName='1.1.9'` verified; auto-save and visible rejection reason included in the signed build. Field report from a physical phone: storage failed with `no such algorithm: RSA for provider AndroidKeyStore`; fixed in `v1.1.10`. |
| GitHub Release `v1.1.10` | Release run `46205895229`, public asset downloads | `success` — signed APK, source archives and `SHA256SUMS.txt` published; all four downloaded hashes match; APK hash `1f9fdbaf1babb9310ed08d52dce27c5af05a239bf3b409f016d1349de7088c5e`; signer digest `0b363b3a…79c7bc`, `versionCode='10110'`, `versionName='1.1.10'` verified; RSA → Keystore AES → device-local AES cascade included in the signed build. User later confirmed the phone connects. |
| GitHub Release `v1.1.11` | Release run `46209093868`, public asset downloads | `success` — signed APK, source archives and `SHA256SUMS.txt` published; all four downloaded hashes match; APK hash `2af9fd0c886af5a752fb7da801185872d3397c8d0b2e1e86d4cc7ef44096ac3a`; signer digest `0b363b3a…79c7bc`, `versionCode='10111'`, `versionName='1.1.11'` verified; `play_youtube`, shared-storage tools, FileProvider, All files access and the refined launcher art are in the signed build |
| GitHub Release `v1.1.12` | Release run `46215587765`, public asset downloads | `success` — signed APK, source archives and `SHA256SUMS.txt` published; all four downloaded hashes match; APK hash `eb2d2965f7dee842aa59d2586ee1a2b031a455f309737f299568a4d76bc6c752`; signer digest `0b363b3a…79c7bc` independently read from the APK Signature Block, `versionCode='10112'`, `versionName='1.1.12'` verified; native phone tools unchanged from `v1.1.11`, desktop capability ports included in the source archives |
| GitHub Release `v1.1.19` | Release run `46329779234`, public asset downloads | `success` — exactly four assets published; all three checksum lines match; APK hash `62672bcc990d86d360e8f8a33fdaf6b1dde79fb03d99c92a191f52f430b0b4cd`; signer digest `0b363b3a…79c7bc` verified in the release job, `versionCode='10119'`, `versionName='1.1.19'` verified; release notes carry the bounded God's Eye bridge, compact phone icons and email-only contact with no stale `v1.1.18`/`v1.1.17` paragraphs; the unpublished failed tag was moved only after GitHub API confirmed no release existed, and `v1.1.18` assets remain unchanged |
| GitHub Release `v1.1.16` | Release run `46267413752`, public asset downloads | `success` — exactly four assets published; all three checksum lines match; APK hash `a22b6fe6e5233414f0def3090b7f5cb5b281f12eb536626d41a7f1275fcacffc`; signer digest `0b363b3a…79c7bc` independently read from the APK Signature Block, `versionCode='10116'`, `versionName='1.1.16'` verified; source archives and release notes carry calls/links, research, work log and local/offline speech with no stale pending text; `v1.1.13`–`v1.1.15` assets were redownloaded and unchanged |
| GitHub Release `v1.1.15` | Release run `46257968610`, public asset downloads | `success` — exactly four assets published; all three checksum lines match; APK hash `e6f4ebceca1546370dbc971ecc74038f7b4863ddddeaef61e1d45261863928e7`; signer digest `0b363b3a…79c7bc` independently read from the APK Signature Block, `versionCode='10115'`, `versionName='1.1.15'` verified; source archives and release notes carry the Stark Console, gestures and safe-download work with no stale pending text |
| GitHub Release `v1.1.14` | Release run `46247674699`, public asset downloads | `success` — exactly four assets published; all three checksum lines match; APK hash `bbdc0e9b1b739ed40d9544f14b00febb48227b182de448951067a39635a71ace`; signer digest `0b363b3a…79c7bc` independently read from the APK Signature Block, `versionCode='10114'`, `versionName='1.1.14'` verified; the APK bundles `assets/standalone/shared/avatar.js` and all five hologram PNGs, source archives and release notes carry the reference design and `santo-shell-v10` with no stale `v1.1.13` portrait paragraph |
| GitHub Release `v1.1.13` | Release run `46238550457`, public asset downloads | `success` — exactly four assets published; all three checksum lines match; APK hash `e9aa196605b5ef7ea870012a28ea2b14b6cb60133796a6d8f6ce6dbec8e98014`; signer digest `0b363b3a…79c7bc` independently read from the APK Signature Block, `versionCode='10113'`, `versionName='1.1.13'` verified; source archives and the APK's bundled `avatar.js` contain the hologram renderer, the PWA cache is `santo-shell-v9`, and the release notes contain no stale `v1.1.12` paragraph |
| Physical Android device | Infinix X669 attached, ADB transport unauthorized/offline | Pending — no automated install or display check could run; the `v1.1.11` YouTube, All files access and icon flows carried into `v1.1.14` still need a physical-device test; see [RELEASE.md](RELEASE.md) |
| Physical iPhone / iPad | Not available | Pending |

These results are a release gate for the automated and emulator layers only.
An emulator is not a physical device; the checklist below remains the record for
real Android and iOS sign-off. See [RELEASE.md](RELEASE.md) for the release
decisions that depend on these limits.

### Real Android device / emulator automation

`tests/android_device_check.py` drives an actual Android browser over adb, so
it covers what a desktop browser cannot: permission grant/deny, the on-screen
keyboard, Media Session and audio state, screen off/on, HOME-backgrounding and
socket drops. It starts its own dashboard and maps device localhost to it with
`adb reverse`, giving the PWA a secure origin without HTTPS setup.

```bash
# one device connected with USB debugging, or a running emulator
python tests/android_device_check.py --adb E:\path\to\adb.exe --serial <serial> [--apk E:\path\to\chrome.apk]
```

Evidence (screenshots and logcat) is written to `tests/_android_artifacts/`,
which is gitignored. The script starts from a clean Chrome tab, dismisses stale
system ANR dialogs and Chrome's first-run flow, grants and revokes the
microphone permission, and reports each permission/keyboard/audio/background
check individually. After screen off/on it re-opens the PWA so the persisted
device token's automatic reconnect is verified; strict in-page microphone
survival is `INFO` because browsers cannot guarantee it. Chrome's profile is
reset between the deny and grant passes so a saved site denial cannot fake a
grant failure. It exits 3 with an
explicit message when no
device or browser is present — it never pretends a hardware check passed. A
physical device still has to be plugged in; an emulator is not a substitute for
final hardware QA. Android Media Session metadata is reported as `INFO`, not a
hard failure: Chrome may not publish it without a real audio track, while the
app's own active/inactive state is still verified on screen.

To create an emulator locally (Windows PowerShell, JDK 17 required):

```powershell
$sdk = 'E:\path\to\android-sdk'
$env:JAVA_HOME = "$sdk\jdk-17"
$env:ANDROID_HOME = $sdk
& "$sdk\cmdline-tools\latest\bin\sdkmanager.bat" `
  'platform-tools' 'platforms;android-34' 'emulator' `
  'system-images;android-34;google_apis;x86_64'
& "$sdk\cmdline-tools\latest\bin\avdmanager.bat" create avd -n santo_test `
  -k 'system-images;android-34;google_apis;x86_64' --device pixel_7 --force
& "$sdk\emulator\emulator.exe" -avd santo_test -no-snapshot -no-boot-anim `
  -gpu swiftshader_indirect
```

### Standalone APK shell automation

`tests/test_standalone_ui.py` does not need a phone, a desktop, a tunnel or a real
key. It copies the APK's `assets/standalone/` shell plus the shared avatar files
from `mobile/` into a temporary folder, injects a fake `SantoBridge` into
Chromium and drives the real bundled HTML/JS. It also rejects an explicitly
rejected key while still accepting an inconclusively checked one, checks the
permission list and the Allow/Deny callbacks (including Wi-Fi), and prints tool
results in the conversation. Source
assertions guard the security boundaries: no desktop URL, no browser network
requests, no embedded key literal, direct HTTPS model calls in native Kotlin,
Keystore-backed BYOK with no `getKey`-style bridge method, manifest permissions,
permission checks and
sandboxed file tools in `PhoneTools.kt`, and Gemini function calling in
`GeminiClient.kt`. The expanded checks count 34 tools, drive the calls/links,
research and work-log controls, save the local endpoint/model and offline-speech
preference, and prove that cleartext is permitted for native local tools while
`UrlRules` still rejects a non-HTTPS remote dashboard. It also proves that an inconclusive live check still stores
the key with an honest warning, that screen reading is a user-enabled
accessibility service behind a permission check, that background tasks use a
typed foreground service with a notification, and that approval cannot be
granted by an invisible dialog. The fake bridge records calls so the test can
prove where the key and prompts go.

```bash
python tests/test_standalone_ui.py
```

This is a browser check of the shell, **not** a test of the Android Keystore,
the real HTTPS model request or phone speech engines. Those need a device and a
user-supplied key. Remote-mode emulator automation remains the separate harness
below.

### Android WebView APK wrapper automation

`tests/android_wrapper_check.py` installs the APK and drives the native WebView
instead of Chrome. It checks APK installation, the setup screen, QR **button
presence**, exact manual URL entry, pairing, the `/ws/phone` socket, the WebView
audio permission request plus the Android runtime grant, and an authenticated
blob download saved by the Kotlin bridge into `Download/Santo/`. It does not
drive the camera scanner or execute `UrlRules.scannedTarget`; QR scanning still
needs a physical-device check.

```bash
# Debug APK: loopback origin through adb reverse
python tests/android_wrapper_check.py \
  --adb E:\path\to\adb.exe --serial <serial> \
  --apk android/app/build/outputs/apk/debug/app-debug.apk

# Signed release APK: HTTPS-only, so it needs a trusted tunnel
python tests/android_wrapper_check.py \
  --adb E:\path\to\adb.exe --serial <serial> \
  --apk dist/santo-remote-vX.Y.Z.apk \
  --port 8765 --public-url https://your-tunnel.example
```

The tunnel must forward to the local `--port` (the harness starts its dashboard
on that port). For the desktop QR to advertise that origin, set
`dashboard_public_url` in `config/api_keys.json` before opening **Remote
Control**; the default LAN `http://` QR is rejected by a release APK. Add
`--require-audio` on physical hardware: without it, an
emulator whose audio source cannot start is reported as `INFO` while the
permission request and grant are still verified in logcat. Screenshots, the UI
dump and logcat land in `tests/_android_artifacts/`.

Quick-tunnel hostnames are not stable: a reconnect can give the same tunnel a
different `*.trycloudflare.com` name mid-run. The APK's origin lock correctly
refuses the new host, so pairing would fail. The harness detects that from its
own `page finished` logs and exits with `HOST_DRIFT` (code 4) plus the current
URL to use; restart the tunnel and rerun. Use a stable reverse proxy for
repeatable results, and run only one tunnel process at a time.

## What the automated suite covers

- Responsive shell at 320, 359, **360**, 375, 390, 600, 768, 1024, 1440 and
  844×390 CSS pixels: no horizontal document **or body** overflow, controls on
  screen. The 320px case also injects a stale `--app-h` value to prove the CSS
  viewport cap keeps Send on screen.
- Manual pairing, persistent device token, renewal after a simulated desktop
  restart, revocation, and QR pairing.
- One-time WebSocket tickets; the bearer token is verified absent from socket
  URLs. A failed ticket request on a current server is verified to retry rather
  than leak the token; the legacy token URL is allowed only when discovery
  explicitly advertises an old desktop, and is announced in the log.
- Command failure state, text preservation and retry; dropped sockets;
  distinct offline/reconnecting states; a command sent while offline is refused
  (never queued) and retried successfully after reconnect; remote confirmations
  keep a retry path when the socket drops.
- Upload failure and cancel, plus a successful upload → authenticated download
  round-trip; every fetch has a deadline so a dead LAN cannot hang the shell.
- Service-worker shell cache, offline reload of the installed app, offline
  pairing screen, automatic reconnect from that screen, and encryption-notice
  dismissal.
- Microphone: starts with fake media, survives a dropped socket and a hidden
  tab, resumes visibly, and stops on explicit action or permission denial.
- Standalone calls and links: dialler and public chat/meeting intents, and
  visible-only accessibility call/join taps behind on-screen approval; the
  source checks forbid typing, navigation and hang-up taps.
- Standalone research: bounded native page fetching, untrusted page text, and
  public-address rechecks on every redirect; the WebView itself stays offline.
- Work log: a credential-redacted entry for each tool call and task step, shown
  in the desktop console, PWA drawer and APK console, with a clear control.
- Local/offline options: an OpenAI-compatible endpoint/model can answer chat but
  cannot invoke phone tools; speech prefers on-device engines and says so when
  no offline voice is available.

## What still needs a physical device

Browser automation cannot prove iOS Safari or Android Chrome behavior with real
hardware, OS permissions, battery policy or input methods. Run this checklist
on both platforms and record the results.

| # | Check | Android Chrome | iOS Safari |
|---|---|---|---|
| 1 | Install from the HTTPS address via browser menu; icon appears; app opens full-screen | ☐ | ☐ |
| 2 | First launch: mic permission prompt; **Allow** starts voice; **Deny** shows a clear message and no recording state | ☐ | ☐ |
| 3 | Revoke mic permission in OS settings, then retry; app explains how to re-enable | ☐ | ☐ |
| 4 | Assistant audio plays through the phone; per-device mute stops only the phone, not desktop speakers | ☐ | ☐ |
| 5 | On-screen keyboard opens: footer stays above it; input and Send remain usable; closing keyboard restores layout | ☐ | ☐ |
| 6 | Speak with the tab visible, then switch apps / lock the screen / return: note whether the browser kept recording and whether the UI message matches reality | ☐ | ☐ |
| 7 | Drop the desktop network mid-voice: mic is held, then reconnects and resumes without a second tap | ☐ | ☐ |
| 8 | Airplane mode: status reads Offline; commands fail visibly; returning online reconnects | ☐ | ☐ |
| 9 | Upload a photo and a large file; cancel mid-upload; confirm the file arrives or is marked failed | ☐ | ☐ |
| 10 | Ask the desktop for a shutdown/restart/Wi-Fi confirmation; approve and deny from the phone | ☐ | ☐ |
| 11 | Browser text at 200%, with a screen reader: every control has a name, focus is visible, status changes are announced | ☐ | ☐ |
| 12 | With reduced motion enabled, animations stop but controls still work | ☐ | ☐ |
| 13 | Pair, restart the desktop app, confirm automatic renewal; revoke devices and confirm the phone is unpair | ☐ | ☐ |
| 14 | Apply a PWA update notice; shell refreshes without losing pairing | ☐ | ☐ |
| 15 | On the desktop, open Remote Control → DEVICES; confirm a paired phone is named and rename it | ☐ | ☐ |
| 16 | Revoke one named device from the desktop; that phone loses access while the other stays connected | ☐ | ☐ |

### Recording results

Add a short note per device with OS/browser version, HTTPS method (LAN tunnel
or reverse proxy), and any deviation. Background capture is explicitly
best-effort: a browser may suspend it regardless of this app's behavior.
Guaranteeing native-style background recording needs a native client with a
foreground service, which is a separate project.

| Device | OS / browser | HTTPS method | Result / deviations |
|---|---|---|---|
| Android emulator | `sdk_gphone64_x86_64`, Chrome via adb | `adb reverse` to localhost | `ALL_OK` 2026-11-28; Media Session metadata `INFO absent`. Not a physical-device result. |
| Android emulator (APK wrapper, debug) | `sdk_gphone64_x86_64`, native WebView app | `adb reverse` to localhost, debug build | `ALL_OK` 2026-11-28; install, pairing, socket, mic permission request/grant and authenticated blob download verified; audio-source start `INFO absent` on the emulator. |
| Android emulator (APK wrapper, signed) | `sdk_gphone64_x86_64`, native WebView app | Cloudflare quick tunnel to the local dashboard | `ALL_OK` 2026-11-28; same checks over HTTPS with the signed APK, including the blob download bridge. Audio-source start still `INFO absent` on the emulator. |
| Physical Android (remote mode) | — | — | Pending — plug in a device with USB debugging and run the harness (add `--require-audio`), then complete the 14 checks above. |
| Physical Android (standalone mode) | — | — | Pending — open the APK, save a real BYOK key (including a rejected one and one with no model-list match), check direct replies, voice input/output, Keystore persistence across restart, key removal and switching back to remote. For phone tools: grant and revoke each Android permission and confirm the tool refuses while off; verify Allow/Deny on text, call, stop app, Wi-Fi and delete; confirm file tools stay in the `S.A.N.T.O` folder. Turn **Screen access** on in Android settings and ask what is on screen, then switch it off and confirm the tool refuses. Start a task, switch apps and confirm the "S.A.N.T.O is working" notification appears and clears when the task ends. Place an approved dialler/chat call and deny another; with Screen access on, confirm a visible call/join button is the only tap target and that S.A.N.T.O never types, navigates or hangs up. Run a bounded research request and read the work log. Switch to a local server and confirm chat works while a tool call honestly reports that it needs Gemini. Browser fake-bridge checks are not device sign-off. |
| iPhone / iPad | — | — | Pending — physical Safari check required; no iOS automation is included. |

Do not mark the release as physically QA'd until the three pending rows contain
real results. Automated and emulator evidence — including the signed APK over
HTTPS and the standalone browser suite — can be published before then, but the
platform notes must remain honest about what was and was not tested.
