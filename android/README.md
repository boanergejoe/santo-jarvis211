# S.A.N.T.O Android remote APK

This is a Kotlin WebView wrapper around the existing phone PWA. It is not a
standalone assistant: the desktop app must be running and reachable over HTTPS.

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
dashboard through a trusted HTTPS tunnel and pass its URL:

```bash
python tests/android_wrapper_check.py \
  --adb E:\path\to\adb.exe --serial <serial> \
  --apk dist/santo-remote-vX.Y.Z.apk \
  --public-url https://your-tunnel.example
```

The debug build may use `http://localhost:PORT` through `adb reverse`; that is
a loopback test origin, not a certificate bypass. Add `--require-audio` when
running on physical hardware: an emulator with no usable audio source reports
`Mic error: Could not start audio source` as `INFO`, while the WebView's audio
permission request and the Android runtime grant are still verified in logcat.
On real hardware that message is a hard failure.
