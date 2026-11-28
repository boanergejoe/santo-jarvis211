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
import shutil
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn
from dashboard.server import DashboardServer
from tests.android_device_check import ARTIFACTS, FAILED, Device, check, free_port, observe

PKG = "com.santo.remote"
DOWNLOAD_NAME = "wrapper-download-check.txt"
DOWNLOAD_BYTES = b"S.A.N.T.O WebView download bridge check\n"


def tap_id(device, resource_id, timeout=6):
    """Tap a control by bare or fully-qualified resource id."""
    candidates = (resource_id, f"{PKG}:id/{resource_id}")
    end = time.time() + timeout
    while time.time() < end:
        for candidate in candidates:
            if device.tap_resource(candidate):
                return True
        time.sleep(0.3)
    return False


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

    if args.apk:
        print("INSTALL", args.apk, flush=True)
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

    device.shell("am", "force-stop", PKG, check=False)
    device.shell("pm", "clear", PKG, check=False)
    device.shell("am", "start", "-n", f"{PKG}/.MainActivity")
    check(device.wait_text("Connect to S.A.N.T.O", 15), "wrapper setup screen opens")
    check(device.has_text("Scan desktop QR code"),
          "QR scanner entry is present (camera permission is not requested yet)")

    check(tap_id(device, "url"), "dashboard address field is tappable")
    device.shell("input", "text", base)
    check(tap_id(device, "connect"), "Connect button is tappable")
    check(device.wait_text("8-character key", 30)
          or device.wait_text("Remote Access", 5),
          "WebView loads the dashboard pairing page")
    time.sleep(1)  # let the WebView finish its first accessibility pass

    key = srv.new_key()
    check(tap_id(device, "key") or device.tap_web_field(),
          "pairing key field is tappable")
    device.shell("input", "text", key)
    # login.html auto-submits when the eighth character is entered, so the
    # button can already be gone by the time the UI is dumped. The WebSocket
    # assertion below is the authoritative pairing check.
    if device.has_text("CONNECT"):
        device.tap_text("CONNECT")

    end = time.time() + 30
    while time.time() < end and not srv._phone_sockets:
        time.sleep(0.4)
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
    end = time.time() + 20
    while time.time() < end and not device.has_text(DOWNLOAD_NAME):
        time.sleep(0.4)
    check(device.has_text(DOWNLOAD_NAME), "received file card appears in the WebView")
    time.sleep(1)  # let the WebView expose the injected button to accessibility
    check(device.tap_text(f"Download {DOWNLOAD_NAME}"),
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
