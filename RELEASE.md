# Release decisions

`v1.0.0` was the source-only release. The Android remote APK is added in
`v1.1.0`, built from a tag only after the six-job CI matrix passes. There is no
Google Play AAB in these GitHub releases; the APK is the direct-install file.

## Current status — 2026-11-28

- `v1.1.0` is tagged at `441611e` and its six-job Python/PWA CI matrix passed.
  **No release assets are published yet.** The Release run stopped at
  `Prepare Android signing keystore` because `SANTO_KEYSTORE_BASE64` was not
  configured; the APK is not downloadable until a Release run succeeds.
- The Android project has been compiled locally with JDK 17 and Android SDK 34.
  `assembleDebug` and a signed `assembleRelease` both succeeded; the signed APK
  was checked with `apksigner verify --print-certs` (signed with a local **QA**
  keystore, not the release identity) and `aapt dump badging`
  (`versionCode='10100'`, `versionName='1.1.0'`).
- `tests/android_wrapper_check.py` returned `ALL_OK` twice on emulator
  `emulator-5554`: the debug APK over `adb reverse`, and the signed release APK
  over a trusted HTTPS tunnel. Both cover install, setup and QR entry, pairing,
  the `/ws/phone` socket, the WebView audio permission request plus the Android
  runtime grant, and an authenticated blob download. The emulator has no usable
  audio source, so capture start is reported as `INFO absent`; the permission
  path itself is verified in logcat.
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
- `v1.1.0` and later: the same source archives plus `santo-remote-vX.Y.Z.apk`
  and its SHA-256 entry in `SHA256SUMS.txt`.
- No Windows installer, macOS app bundle or Linux package. Those are deliberate
  non-goals; `python setup.py` is the supported install path, and
  `python setup.py --check` is the fast integrity check used by CI.
- No AAB is published here. Play Store distribution would need a separate
  `bundleRelease` pipeline and Play Console enrolment.

This is a desktop program. Serving only `mobile/` from Render, PythonAnywhere
or GitHub Pages would not provide the desktop bridge the remote controls.

## Android client

The APK is a small Kotlin **WebView wrapper** around the existing PWA, not a
standalone assistant and not a fully native reimplementation. It packages the
remote UI so Android users have a direct GitHub download, but S.A.N.T.O must
still be running on a computer and reachable over HTTPS.

- Setup accepts an HTTPS dashboard address or scans the desktop QR code.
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

`keytool` ships with JDK 17. Run this on a machine you control:

```bash
keytool -genkeypair -v -keystore santo-release.jks -alias santo \
  -keyalg RSA -keysize 2048 -validity 10000
```

Back up `santo-release.jks` securely, keep it out of the repository, and use the
same key for every later release. Encode it for the Actions secret in PowerShell:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes(".\santo-release.jks")) | Set-Clipboard
```

In the repository, open **Settings → Secrets and variables → Actions → New
repository secret** and add the four names above. Use the passwords and alias
from the `keytool` run. Never paste a keystore or password into an issue, a
commit, or release notes.

After the secrets exist, re-run the existing tag — no new tag is needed:
**Actions → Release → Run workflow → `main`, tag `v1.1.0`**. Then confirm the
release contains `santo-remote-v1.1.0.apk`, the source archives and a
`SHA256SUMS.txt` covering all three, and check the APK hash before sharing it:

```bash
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
  3.14) must pass `tests/run_all.py`, including the real Chromium PWA suite, and
  the `Android wrapper / assembleDebug` job must compile the Kotlin sources.
- The wrapper is checked separately with `tests/android_wrapper_check.py`: APK
  installation, setup screen, pairing, WebSocket connection, WebView microphone
  permission and authenticated download. An emulator is not physical-device
  sign-off.
- Physical Android and physical iPhone/iPad Safari checks remain pending until
  they are run on real hardware. Release notes must keep that limit visible.
- Review [`SECURITY.md`](SECURITY.md) and [`PRIVACY.md`](PRIVACY.md) before
  exposing the remote to a network.
