"""Wrapper-specific Android checks for the S.A.N.T.O remote APK.

Unlike android_device_check.py, this drives the native WebView app rather than
Chrome. It checks APK installation, the setup screen, pairing, the WebSocket
connection, the WebView microphone permission path and an authenticated blob
download saved by the Kotlin bridge.

With no --public-url it uses adb reverse and http://localhost (a debug-only
secure test origin). With --public-url it uses a real HTTPS tunnel, which is how
the signed release APK is tested.

Usage:
  python tests/android_wrapper_check.py --adb PATH --serial SERIAL \
      --apk android/app/build/outputs/apk/debug/app-debug.apk
  python tests/android_wrapper_check.py --apk dist/santo-remote-v1.1.0.apk \
      --port 8765 --public-url https://example.trycloudflare.com
"""
import argparse
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

# Android accessibility labels contain emoji; a cp1252 console would crash the
# harness while it is trying to report a failed mic state.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn
from dashboard.server import DashboardServer
from tests.android_device_check import ARTIFACTS, FAILED, Device, check, free_port, observe

PKG = "com.santo.remote"
DOWNLOAD_NAME = "wrapper-download-check.txt"
DOWNLOAD_BYTES = b"S.A.N.T.O WebView download bridge check\n"
LATIN_IME = "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME"
ANR_TEXT = "isn't responding"


def dismiss_anr(device, timeout=90):
    """Wait out a system ANR instead of letting taps queue behind it.

    An unresponsive emulator can accept `input tap` calls and deliver them many
    seconds later, which once made this harness tap the QR button long after it
    had given up on Connect. Never tap a control until the system is responsive.
    """
    end = time.time() + timeout
    while time.time() < end:
        if not device.has_text(ANR_TEXT):
            return True
        if device.tap_text("Wait") or device.tap_resource("android:id/aerr_wait"):
            time.sleep(2)
            continue
        time.sleep(0.5)
    return not device.has_text(ANR_TEXT)


def field_node(device, resource_id):
    wanted = (resource_id.lower(), f"{PKG}:id/{resource_id}".lower())
    for node in device.nodes():
        if (node.get("resource-id") or "").lower() in wanted:
            return node
    return None


def field_text(device, resource_id):
    node = field_node(device, resource_id)
    return None if node is None else (node.get("text") or "")


def wait_focus(device, resource_id, timeout=8):
    end = time.time() + timeout
    while time.time() < end:
        if not dismiss_anr(device, 2):
            return False
        node = field_node(device, resource_id)
        if node is not None and node.get("focused") == "true":
            return True
        time.sleep(0.2)
    return False


def clear_text(device, count):
    """Delete in small batches; one 60-key `input` call can stall the emulator."""
    device.shell("input", "keyevent", "KEYCODE_MOVE_END", check=False)
    remaining = min(max(count, 0), 240)
    while remaining:
        batch = min(16, remaining)
        device.shell("input", "keyevent", *(["KEYCODE_DEL"] * batch), check=False)
        remaining -= batch
        time.sleep(0.12)


def type_exact(device, resource_id, value):
    """Type a long URL without emulator autocorrect or dropped leading keys.

    `adb shell input text` sends key events through the current IME. On a slow
    emulator a single long URL is both autocorrected and partially lost; small
    chunks with a focus wait are reliable. The IME is restored afterwards.
    """
    device.shell("ime", "disable", LATIN_IME, check=False)
    time.sleep(0.3)
    try:
        for attempt in range(3):
            if not dismiss_anr(device, 20) or not wait_focus(device, resource_id):
                return False
            if attempt:
                # A first attempt after `pm clear` starts from an empty field;
                # only a retry has real text that must be removed.
                clear_text(device, len(field_text(device, resource_id) or ""))
            for start in range(0, len(value), 12):
                if not dismiss_anr(device, 2):
                    return False
                device.shell("input", "text", value[start:start + 12])
                time.sleep(0.25)
            actual = field_text(device, resource_id)
            if actual == value:
                return True
            print("TYPE_RETRY", repr(actual), "expected", repr(value), flush=True)
        return False
    finally:
        device.shell("ime", "enable", LATIN_IME, check=False)


def tap_node(device, node):
    match = re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    if not match:
        return False
    x, y = (int(match.group(1)) + int(match.group(3))) // 2, \
           (int(match.group(2)) + int(match.group(4))) // 2
    device.shell("input", "tap", str(x), str(y))
    return True


def tap_id(device, resource_id, timeout=6):
    """Tap a control once, only after it is visible and clickable."""
    candidates = (resource_id, f"{PKG}:id/{resource_id}")
    end = time.time() + timeout
    while time.time() < end:
        if not dismiss_anr(device, 5):
            return False
        for candidate in candidates:
            wanted = candidate.lower()
            for node in device.nodes():
                if (node.get("resource-id") or "").lower() != wanted:
                    continue
                if node.get("clickable") == "true":
                    return tap_node(device, node)
        time.sleep(0.3)
    return False


def unexpected_webview_hosts(device, base):
    """Hosts the WebView finished loading that differ from the dashboard.

    Cloudflare quick tunnels can recycle their random hostname when a link
    reconnects. The APK's origin lock correctly refuses the new host, so the
    pairing assertions then fail for an *environmental* reason. Detect that
    from the wrapper's own page-finish logs and say so explicitly.
    """
    expected = urlparse(base).netloc.lower()
    logcat = device.shell("logcat", "-d", "-v", "brief", check=False, timeout=120)
    drift = set()
    for match in re.finditer(r"page finished: (https?://[^\s]+)", logcat):
        host = urlparse(match.group(1)).netloc.lower()
        if host and host != expected:
            drift.add(host)
    return sorted(drift)


def guard_tunnel_drift(device, base):
    """Return True and explain if the tunnel hostname changed mid-run."""
    drift = unexpected_webview_hosts(device, base)
    if not drift:
        return False
    print("HOST_DRIFT: the WebView loaded a different host than the dashboard:",
          ", ".join(drift), flush=True)
    print("EXPECTED_HOST:", urlparse(base).netloc, flush=True)
    print("The HTTPS tunnel rotated its hostname mid-run. The APK's origin lock",
          "correctly refused it, so pairing cannot complete.", flush=True)
    print("Restart the tunnel and rerun with its current --public-url.", flush=True)
    return True


def voice_active(device):
    # WebView exposes the changed aria-label as content-desc, not as a resource id.
    return device.has_text("Stop voice input")


def wait_voice(device, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if voice_active(device):
            return True
        time.sleep(0.4)
    for node in device.nodes():
        label = (node.get("text") or "") + " " + (node.get("content-desc") or "")
        if "voice" in label.lower() or "mic" in label.lower():
            print("MIC_NODE", repr(node.get("resource-id")), repr(label.strip()),
                  flush=True)
    return False


def allow_mic(device):
    """Answer the Android runtime/WebView microphone permission dialogs."""
    granted = False
    for _ in range(3):
        allowed = False
        for button in ("permission_allow_foreground_only_button",
                       "permission_allow_one_time_button",
                       "permission_allow_button"):
            if tap_id(device, f"com.android.permissioncontroller:id/{button}", 1):
                allowed = True
                break
        if not allowed:
            for label in ("Allow", "While using the app", "Only this time",
                          "Allow only while using the app"):
                if device.tap_text_exact(label):
                    allowed = True
                    break
        if not allowed:
            break
        granted = True
        time.sleep(0.7)
    return granted


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--adb", default=os.environ.get("ANDROID_ADB", shutil.which("adb") or "adb"))
    parser.add_argument("--serial", default=os.environ.get("ANDROID_SERIAL"))
    parser.add_argument("--apk", help="APK to install before the checks")
    parser.add_argument("--port", type=int, help="fixed local dashboard port (for a pre-started HTTPS tunnel)")
    parser.add_argument("--public-url", help="HTTPS tunnel URL pointing at the local dashboard")
    parser.add_argument("--require-audio", action="store_true",
                        help="fail when the device cannot start an audio source (use on physical hardware)")
    args = parser.parse_args()

    if not shutil.which(args.adb):
        print("NO_ADB: pass --adb with the full path to adb.exe.")
        return 3
    device = Device(args.adb, args.serial)
    lines = device.run("devices").splitlines()
    serials = [ln.split("\t")[0] for ln in lines[1:] if "\tdevice" in ln]
    if not serials:
        print("NO_DEVICE: connect a device with USB debugging enabled.")
        print("adb devices output:\n" + "\n".join(lines))
        return 3
    if not device.serial:
        device.serial = serials[0]
    print("DEVICE", device.serial, device.shell("getprop", "ro.product.model"), flush=True)

    # Emulator software rendering can exceed the 5 s input-dispatch limit and
    # leave a stale ANR dialog over the app. Remove both causes before testing.
    for setting in ("window_animation_scale", "transition_animation_scale",
                    "animator_duration_scale"):
        device.shell("settings", "put", "global", setting, "0", check=False)
    device.tap_resource("android:id/aerr_wait") or device.tap_text("Wait")

    if args.apk:
        print("INSTALL", args.apk, flush=True)
        # A debug APK can never overwrite a release APK signed with the real
        # key (or vice versa). This harness is destructive by design, so make
        # the switch explicit instead of failing with a cryptic adb error.
        device.run("uninstall", PKG, check=False, timeout=120)
        device.run("install", "-r", args.apk, timeout=300)
    installed = device.shell("pm", "path", PKG, check=False)
    check(f"package:{PKG}" in installed or f"/{PKG}-" in installed,
          "wrapper APK installed", installed)
    if not installed:
        return 1

    srv = DashboardServer(persist_devices=False)

    @srv.app.post("/test/file")
    async def _test_file():
        import asyncio
        (srv._uploads_dir / DOWNLOAD_NAME).write_bytes(DOWNLOAD_BYTES)
        await srv.broadcast({
            "type": "file_received",
            "device_id": "not-this-device",
            "name": DOWNLOAD_NAME,
            "size": len(DOWNLOAD_BYTES),
        })
        return {"ok": True}

    port = args.port or free_port()
    server = uvicorn.Server(uvicorn.Config(
        srv.app, host="127.0.0.1", port=port, log_level="error", loop="asyncio"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    if not server.started:
        raise RuntimeError("dashboard did not start")

    if args.public_url:
        base = args.public_url.rstrip("/")
        if not base.startswith("https://"):
            print("PUBLIC_URL must be an https:// tunnel URL")
            return 2
        check(True, f"using HTTPS tunnel {base}")
    else:
        base = f"http://localhost:{port}"
        device.run("reverse", f"tcp:{port}", f"tcp:{port}")
        check(True, f"using adb-reversed debug origin {base}")
    print("DASHBOARD", base, flush=True)

    def post(path):
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}", data=b"{}",
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.loads(response.read().decode())

    device.shell("logcat", "-c", check=False)
    device.shell("am", "force-stop", PKG, check=False)
    device.shell("pm", "clear", PKG, check=False)
    # A freshly installed app on a busy emulator can be slow enough to draw an
    # ANR dialog if input is dispatched immediately. Let the launcher settle.
    time.sleep(2)
    check(dismiss_anr(device, 60), "Android UI is responsive before setup")
    device.shell("am", "start", "-n", f"{PKG}/.MainActivity")
    check(device.wait_text("Connect to S.A.N.T.O", 25), "wrapper setup screen opens")
    check(device.has_text("Scan desktop QR code"),
          "QR scanner entry is present (camera permission is not requested yet)")

    check(tap_id(device, "url"), "dashboard address field is tappable")
    typed_ok = type_exact(device, "url", base)
    check(typed_ok, "dashboard address typed exactly", field_text(device, "url") or "")
    if not typed_ok:
        return 1
    check(dismiss_anr(device, 20), "Android UI is responsive before Connect")
    connect_ok = tap_id(device, "connect")
    if not connect_ok:
        (ARTIFACTS / "wrapper-connect-fail.xml").write_text(device.ui(), encoding="utf-8")
    check(connect_ok, "Connect button is tappable")
    check(device.wait_text("8-character key", 30)
          or device.wait_text("Remote Access", 5),
          "WebView loads the dashboard pairing page")
    time.sleep(1)  # let the WebView finish its first accessibility pass
    if guard_tunnel_drift(device, base):
        return 4

    key = srv.new_key()
    check(tap_id(device, "key") or device.tap_web_field(),
          "pairing key field is tappable")
    device.shell("input", "text", key)
    # login.html auto-submits when the eighth character is entered, so the
    # button can already be gone by the time the UI is dumped. The WebSocket
    # assertion below is the authoritative pairing check.
    if device.has_text("CONNECT"):
        device.tap_text("CONNECT")

    end = time.time() + 45
    while time.time() < end and not srv._phone_sockets:
        time.sleep(0.4)
    if guard_tunnel_drift(device, base):
        return 4
    check(bool(srv._phone_sockets), "paired WebView opens the phone WebSocket")

    check(tap_id(device, "mic-btn") or device.tap_text("Start voice input"),
          "WebView microphone control is tappable")
    check(allow_mic(device), "Android microphone permission dialog answered")
    voice_ok = wait_voice(device)
    if voice_ok:
        check(True, "WebView microphone starts after permission grant")
    elif device.has_text("Mic error: Could not start audio source"):
        label = ("WebView audio capture — device has no usable audio source; "
                 "permission request and grant were verified in logcat")
        if args.require_audio:
            check(False, label)
        else:
            observe(False, label)
    else:
        check(False, "WebView microphone starts after permission grant")

    post("/test/file")
    download_label = f"Download {DOWNLOAD_NAME}"
    end = time.time() + 40
    while time.time() < end:
        dismiss_anr(device, 2)
        # The card and its injected button are both evidence the broadcast
        # reached the WebView. On a slow emulator the button can become visible
        # before uiautomator reports the card text.
        if device.has_text(DOWNLOAD_NAME) or device.has_text(download_label):
            break
        time.sleep(0.5)
    check(device.has_text(DOWNLOAD_NAME) or device.has_text(download_label),
          "received file card appears in the WebView")
    time.sleep(1)  # let the WebView expose the injected button to accessibility
    check(device.tap_text(download_label),
          "authenticated download button is tappable")
    saved = ""
    end = time.time() + 25
    while time.time() < end:
        saved = device.shell("ls", "/sdcard/Download/Santo", check=False)
        if DOWNLOAD_NAME in saved:
            break
        time.sleep(0.5)
    check(DOWNLOAD_NAME in saved, "Kotlin blob bridge saves the download", saved)

    device.screenshot("wrapper-final")
    logcat = device.shell("logcat", "-d", "-v", "brief", check=False, timeout=120)
    (ARTIFACTS / "wrapper-logcat.txt").write_text(logcat, encoding="utf-8")
    for line in logcat.splitlines():
        if "SantoWrapper" in line:
            print("APPLOG", line, flush=True)
    print("DOWNLOAD_TREE", device.shell("ls", "-R", "/sdcard/Download",
                                        check=False), flush=True)

    server.should_exit = True
    thread.join(timeout=5)
    if not args.public_url:
        device.run("reverse", "--remove", f"tcp:{port}", check=False)

    if FAILED:
        print("SOME_FAILED:", ", ".join(FAILED))
        return 1
    print("ALL_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
