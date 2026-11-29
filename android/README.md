# S.A.N.T.O Android APK

The APK opens a chooser with two modes:

- **Standalone assistant** runs entirely on the phone with no desktop. The
  bundled WebView shell talks to native Kotlin (`standalone/`) for the Gemini
  key, model calls, phone tools, permissions, confirmations, voice and history.
  A complete key is saved natively as soon as it is entered; **SAVE KEY** still
  runs a live check and reports what Gemini said, and a failure keeps the key
  and the reason on screen. Storage steps down from Keystore RSA to Keystore AES
  to device-local AES on phones without RSA, with an on-screen disclosure.
  Tools
  run only with the matching Android permission, and irreversible actions require
  an on-screen Allow/Deny that is refused while the app is in the background.
  Screen text is read only through a user-enabled accessibility service, and
  tasks can continue behind other apps under a visible foreground notification.
  A named song or video is searched on YouTube and opened as the first real
  result. Files start in the app's own `S.A.N.T.O` folder; when the user enables
  All files access, `find_files` and `open_file` can reach Android shared storage
  inside a canonical-path check, never another app's private data. The launcher
  uses a refined cyan vector identity with legacy, adaptive and round resources.
- **Desktop remote** is the WebView wrapper around the phone PWA described
  below. The desktop app must be running and reachable over HTTPS.

Both modes live in the same APK; the shell assets are shared with `mobile/`.

## Toolchain

A JDK 17 and Android SDK 34 are required. If `java`/`keytool`/`adb` are not on
`PATH`, the helper finds them and sets the variables for the current PowerShell
session (pass the roots if they live in a non-standard place):

```powershell
.\android\tools\release-toolchain.ps1
# or:
.\android\tools\release-toolchain.ps1 `
    -JavaHome 'E:\path\to\jdk-17' -AndroidHome 'E:\path\to\android-sdk'
```

The same helper can create the one-time release keystore and a file containing
the four GitHub Actions secret values, always outside the repository:

```powershell
.\android\tools\release-toolchain.ps1 -CreateKeystore `
    -KeystoreDir "$env:USERPROFILE\.santo-release"
```

It forces the JKS format so the store and key passwords are both honoured.
Back up the keystore and both passwords; future updates must use the same key.

## Build locally

```bash
cd android
./gradlew assembleDebug          # app/build/outputs/apk/debug/app-debug.apk
```

A signed release build needs a keystore outside the repository:

```powershell
$env:JAVA_HOME='E:\path\to\jdk-17'
$env:ANDROID_HOME='E:\path\to\android-sdk'
$env:SANTO_KEYSTORE_FILE='E:\path\to\santo-release.jks'
$env:SANTO_KEYSTORE_PASSWORD='...'
$env:SANTO_KEY_ALIAS='santo'
$env:SANTO_KEY_PASSWORD='...'
.\gradlew assembleRelease
```

The output is `app/build/outputs/apk/release/app-release.apk`. The release
workflow uses the same variables from GitHub Actions secrets; see
[`RELEASE.md`](../RELEASE.md). Never commit the keystore.

## Test the wrapper

With a device or emulator connected:

```bash
python tests/android_wrapper_check.py \
  --adb E:\path\to\adb.exe --serial <serial> \
  --apk android/app/build/outputs/apk/debug/app-debug.apk
```

For the signed release APK, the app rejects plain HTTP. Expose the local
dashboard through a trusted HTTPS tunnel and pass both the tunnel URL and the
local port it forwards to:

```bash
python tests/android_wrapper_check.py \
  --adb E:\path\to\adb.exe --serial <serial> \
  --apk dist/santo-remote-vX.Y.Z.apk \
  --port 8765 --public-url https://your-tunnel.example
```

QR pairing needs the same HTTPS origin: set `dashboard_public_url` in
`config/api_keys.json` to the tunnel origin before opening **Remote Control**.
The desktop's default LAN QR is `http://`, which a release APK refuses.

The debug build may use `http://localhost:PORT` through `adb reverse`; that is
a loopback test origin, not a certificate bypass. Add `--require-audio` when
running on physical hardware: an emulator with no usable audio source reports
`Mic error: Could not start audio source` as `INFO`, while the WebView's audio
permission request and the Android runtime grant are still verified in logcat.
On real hardware that message is a hard failure.
