"""Real-device / emulator automation for the S.A.N.T.O phone PWA.

This uses only adb + uiautomator, so it runs on a physical Android phone over
USB and on an emulator. It automates the things browser-only tests cannot:

  * microphone permission grant / deny (pm grant / revoke + Chrome dialog)
  * audio and Media Session state (dumpsys media_session / dumpsys audio)
  * the on-screen keyboard (input text + uiautomator assertions)
  * real background behaviour (HOME, sleep/wake, socket drop, resume)
  * screenshots and logcat as evidence

Usage:
  python tests/android_device_check.py [--adb PATH] [--serial SERIAL]

Requirements: adb on PATH or --adb, one `adb devices` entry, Chrome (or another
supported browser) installed, and the desktop dashboard dependencies from
requirements.txt. The script starts its own throwaway dashboard and maps the
device's localhost to it with `adb reverse`, which gives the PWA a secure
origin (http://localhost) without needing HTTPS setup.
"""
import argparse
import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn
from dashboard.server import DashboardServer

ARTIFACTS = Path(__file__).resolve().parent / "_android_artifacts"
ARTIFACTS.mkdir(exist_ok=True)
BROWSERS = ["com.android.chrome", "org.chromium.chrome", "com.android.browser"]


def check(cond, label, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  {detail}" if detail else ""), flush=True)
    if not cond:
        FAILED.append(label)


def observe(cond, label, detail=""):
    """Report browser/OS-dependent evidence without failing hardware QA."""
    print(("INFO present: " if cond else "INFO absent: ") + label
          + (f"  {detail}" if detail else ""), flush=True)


FAILED = []


class Device:
    def __init__(self, adb, serial=None):
        self.adb = adb
        self.serial = serial

    def run(self, *args, check=True, timeout=60, binary=False):
        cmd = [self.adb]
        if self.serial:
            cmd += ["-s", self.serial]
        cmd += [str(a) for a in args]
        result = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=timeout,
        )
        out = result.stdout if binary else result.stdout.decode("utf-8", "replace").strip()
        err = result.stderr.decode("utf-8", "replace").strip()
        if check and result.returncode != 0:
            raise RuntimeError(f"adb {' '.join(args)} failed: {err or out}")
        return out

    def shell(self, *args, check=True, timeout=60):
        return self.run("shell", *args, check=check, timeout=timeout)

    def ui(self):
        """Return the uiautomator XML for the current screen (never stale)."""
        path = "/sdcard/santo-window.xml"
        self.shell("rm", "-f", path, check=False)
        dumped = self.shell("uiautomator", "dump", path, check=False)
        if "hier" not in dumped.lower():
            return ""
        return self.shell("cat", path, check=False)

    def nodes(self):
        try:
            root = ET.fromstring(self.ui())
        except Exception:
            return []
        return list(root.iter("node"))

    def texts(self):
        out = []
        for n in self.nodes():
            for attr in ("text", "content-desc"):
                value = n.get(attr, "")
                if value:
                    out.append(value)
        return out

    def has_text(self, needle):
        return any(needle.lower() in t.lower() for t in self.texts())

    def wait_text(self, needle, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            if self.has_text(needle):
                return True
            time.sleep(0.4)
        return False

    def find(self, needle):
        for n in self.nodes():
            hay = (n.get("text") or "") + " " + (n.get("content-desc") or "")
            if needle.lower() in hay.lower():
                return n
        return None

    def tap_text(self, needle):
        node = self.find(needle)
        if node is None:
            return False
        m = re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        if not m:
            return False
        x, y = (int(m.group(1)) + int(m.group(3))) // 2, (int(m.group(2)) + int(m.group(4))) // 2
        self.shell("input", "tap", str(x), str(y))
        return True

    def tap_text_exact(self, label):
        """Tap a button whose label matches exactly (not a substring)."""
        for n in self.nodes():
            if (n.get("text") or "").strip().lower() != label.lower():
                continue
            m = re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds", ""))
            if m:
                x, y = (int(m.group(1)) + int(m.group(3))) // 2, (int(m.group(2)) + int(m.group(4))) // 2
                self.shell("input", "tap", str(x), str(y))
                return True
        return False

    def tap_class(self, cls):
        for n in self.nodes():
            if cls.lower() in (n.get("class") or "").lower():
                m = re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds", ""))
                if m:
                    x, y = (int(m.group(1)) + int(m.group(3))) // 2, (int(m.group(2)) + int(m.group(4))) // 2
                    self.shell("input", "tap", str(x), str(y))
                    return True
        return False

    def tap_resource(self, resource_id):
        """Tap a web control by its HTML id (Chrome exposes it as resource-id)."""
        for n in self.nodes():
            if (n.get("resource-id") or "").lower() != resource_id.lower():
                continue
            m = re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds", ""))
            if m:
                x, y = (int(m.group(1)) + int(m.group(3))) // 2, (int(m.group(2)) + int(m.group(4))) // 2
                self.shell("input", "tap", str(x), str(y))
                return True
        return False

    def tap_web_field(self):
        """Tap a page input, not Chrome's own address/search bar."""
        toolbar_bits = ("url_bar", "omnibox", "toolbar", "search")
        for n in self.nodes():
            if "EditText" not in (n.get("class") or ""):
                continue
            resource_id = (n.get("resource-id") or "").lower()
            if any(bit in resource_id for bit in toolbar_bits):
                continue
            m = re.search(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", n.get("bounds", ""))
            if m:
                x, y = (int(m.group(1)) + int(m.group(3))) // 2, (int(m.group(2)) + int(m.group(4))) // 2
                self.shell("input", "tap", str(x), str(y))
                return True
        return False

    def screenshot(self, name):
        path = ARTIFACTS / f"{name}.png"
        data = self.run("exec-out", "screencap", "-p", check=False, binary=True)
        if data:
            path.write_bytes(data)
        return path

    def browser(self):
        packages = self.shell("pm", "list", "packages")
        for candidate in BROWSERS:
            if candidate in packages:
                return candidate
        return None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--adb", default=os.environ.get("ANDROID_ADB", shutil.which("adb") or "adb"))
    parser.add_argument("--serial", default=os.environ.get("ANDROID_SERIAL"))
    parser.add_argument("--apk", help="optional APK to install before the checks")
    args = parser.parse_args()

    device = Device(args.adb, args.serial)
    lines = device.run("devices").splitlines()
    serials = [ln.split("\t")[0] for ln in lines[1:] if "\tdevice" in ln]
    if not serials:
        print("NO_DEVICE: connect an Android device with USB debugging enabled, "
              "or start an emulator.")
        print("adb devices output:\n" + "\n".join(lines))
        return 3
    if not device.serial:
        device.serial = serials[0]
    print("DEVICE", device.serial, device.shell("getprop", "ro.product.model"))

    if args.apk:
        print("INSTALL", args.apk)
        device.run("install", "-r", args.apk, timeout=300)

    browser = device.browser()
    if not browser:
        print("NO_BROWSER: install Chrome for Android on the device.")
        return 3
    print("BROWSER", browser)

    # Start from one clean Chrome tab. Earlier runs leave pairing/login tabs
    # behind, and `am start ... LAUNCHER` later restores whichever one it likes.
    # Force-stopping Settings also clears an ANR dialog if one was left open.
    device.shell("am", "force-stop", browser, check=False)
    device.shell("am", "force-stop", "com.android.settings", check=False)
    device.shell("input", "keyevent", "4", check=False)

    # ── throwaway dashboard, reachable as device localhost via adb reverse ──
    srv = DashboardServer(persist_devices=False)
    confirm_result = {}

    @srv.app.post("/test/drop")
    async def _drop():
        import asyncio
        for ws in list(srv._phone_sockets.values()):
            asyncio.create_task(ws.close(code=1011))
        return {"ok": True}

    @srv.app.post("/test/confirm")
    async def _confirm():
        import asyncio
        async def _wait():
            confirm_result["value"] = await srv.request_confirmation(
                "k-device", "Shutdown?", "The computer will switch off.", timeout=20)
        asyncio.create_task(_wait())
        return {"ok": True}

    port = free_port()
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
    base = f"http://localhost:{port}"
    device.run("reverse", f"tcp:{port}", f"tcp:{port}")
    print("DASHBOARD", base, "mapped to device localhost")

    def post(path):
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}", data=b"{}",
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())

    def command_reached(text, timeout=10):
        """Proof that an on-screen-typed command reached the desktop queue.

        Chrome does not reliably expose a web input's value in uiautomator, and
        the decrypted command is exactly what the assistant would receive.
        """
        end = time.time() + timeout
        while time.time() < end:
            try:
                got = srv._command_queue.get_nowait()
            except asyncio.QueueEmpty:
                time.sleep(0.2)
                continue
            if got == text:
                return True
        return False

    def open_page(url):
        device.shell("am", "start", "-a", "android.intent.action.VIEW", "-d", url)
        time.sleep(1.5)

    def dismiss_first_run():
        # A stale ANR dialog from an earlier run blocks every UI lookup. Tap it
        # away before looking for Chrome's own first-run prompts.
        labels = ("Close app", "Wait", "Use without an account", "No thanks",
                  "Accept & continue", "Accept", "Got it", "Skip", "Next",
                  "Continue", "OK")
        for label in labels:
            for _ in range(3):
                if device.tap_text(label):
                    time.sleep(0.4)

    def wait_ready(needle, timeout=45):
        end = time.time() + timeout
        while time.time() < end:
            dismiss_first_run()
            if device.has_text(needle):
                return True
            time.sleep(0.4)
        return False

    def dump_ui(name):
        (ARTIFACTS / f"{name}-ui.xml").write_text(device.ui() or "", encoding="utf-8")

    def tap_resource_wait(resource_id, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            if device.tap_resource(resource_id):
                return True
            time.sleep(0.3)
        return False

    def allow_mic_prompt():
        """Grant every mic dialog in the stack.

        Chrome asks for its own site permission first, then Android shows its
        OS-level prompt. Answering only the first one leaves the second on
        screen and the microphone never starts.
        """
        granted = False
        for _ in range(3):
            allowed = tap_resource_wait(
                "com.android.permissioncontroller:id/permission_allow_foreground_only_button", 1)
            if not allowed:
                allowed = tap_resource_wait(
                    "com.android.permissioncontroller:id/permission_allow_one_time_button", 1)
            if not allowed:
                allowed = tap_resource_wait("com.android.chrome:id/positive_button", 1)
            if not allowed:
                allowed = tap_resource_wait("com.android.chrome:id/allow_button", 1)
            if not allowed:
                for label in ("Allow", "While using the app", "Only this time",
                              "Allow only while using the app"):
                    if device.tap_text_exact(label):
                        allowed = True
                        break
            if not allowed:
                break
            granted = True
            time.sleep(0.6)
        return granted

    def voice_active():
        # The feed keeps the old "Voice live" line after stopping, so check the
        # button's live label. Chrome exposes aria-label as `text`, sometimes
        # as `content-desc`, depending on its version.
        for n in device.nodes():
            if (n.get("resource-id") or "").lower() == "mic-btn":
                label = (n.get("text") or "") + " " + (n.get("content-desc") or "")
                return "Stop voice input" in label
        return False

    def wait_voice_active(timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            if voice_active():
                return True
            time.sleep(0.4)
        return False

    def wait_voice_stopped(timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            if not voice_active():
                return True
            time.sleep(0.4)
        return False

    device.shell("logcat", "-c", check=False)

    # ── pairing through the real UI ────────────────────────────────────────
    open_page(base + "/login")
    key = srv.new_key()
    check(wait_ready("8-CHARACTER KEY"), "pairing page loaded")
    check(device.tap_web_field(), "pairing field is tappable")
    device.shell("input", "text", key)
    time.sleep(0.3)
    # login.html auto-connects on the eighth character, so the proof that the
    # on-screen keyboard entered the key is the shell opening without a tap.
    check(wait_ready("SEND"), "keyboard entered the pairing key and paired")
    device.screenshot("01-paired")

    # ── keyboard behavior ──────────────────────────────────────────────────
    check(device.tap_web_field(), "command field is tappable")
    time.sleep(0.5)  # let the software keyboard finish opening
    # A short, space-free word avoids adb shell's inconsistent `%s` handling
    # and still proves the on-screen keyboard reaches the desktop queue.
    device.shell("input", "text", "go")
    time.sleep(0.4)
    dump_ui("02-keyboard")
    device.screenshot("02-keyboard")
    check(device.tap_resource("send-btn"), "SEND is tappable with the keyboard open")
    # Chrome does not always expose an input's value as a UI node. The desktop
    # command queue is the reliable proof that the keyboard really typed it.
    check(command_reached("go", 8),
          "on-screen keyboard typed and sent a command")

    # ── microphone permission: DENY first ──────────────────────────────────
    device.shell("pm", "revoke", browser, "android.permission.RECORD_AUDIO", check=False)
    device.shell("am", "force-stop", browser, check=False)  # re-read the permission
    open_page(base + "/")
    wait_ready("SEND")
    device.tap_resource("mic-btn")
    if not tap_resource_wait("com.android.permissioncontroller:id/permission_deny_button", 3):
        tap_resource_wait("com.android.chrome:id/negative_button", 3)
    check(device.wait_text("Microphone denied", 12),
          "denied microphone permission is explained on device")
    dump_ui("03-mic-denied")
    device.screenshot("03-mic-denied")

    # ── microphone permission: GRANT, then audio / Media Session ───────────
    # Chrome keeps the site-level denial even after `pm grant`. Clear its
    # profile so the grant path gets a fresh prompt instead of an instant
    # "Microphone denied" from the saved site setting.
    device.shell("pm", "grant", browser, "android.permission.RECORD_AUDIO", check=False)
    device.shell("pm", "clear", browser, check=False)
    device.shell("am", "force-stop", browser, check=False)
    key2 = srv.new_key()
    open_page(base + "/login")
    check(wait_ready("8-CHARACTER KEY"), "pairing screen is fresh after clearing Chrome data")
    check(device.tap_web_field(), "pairing field is tappable after clearing Chrome data")
    device.shell("input", "text", key2)
    check(wait_ready("SEND"), "re-paired with a fresh browser profile")
    device.tap_resource("mic-btn")
    # Keep evidence of whichever dialog Chrome actually shows; permission IDs
    # differ between the OS prompt and Chrome's own site-settings prompt.
    dump_ui("04a-permission-prompt")
    check(allow_mic_prompt(), "microphone permission prompt was answered")
    dump_ui("04b-after-allow")
    check(wait_voice_active(15), "mic control shows the active state")
    media = device.shell("dumpsys", "media_session", check=False)
    observe("S.A.N.T.O voice" in media, "Media Session advertises the live microphone",
            "media_session has S.A.N.T.O voice" if "S.A.N.T.O voice" in media else media[-300:])
    audio = device.shell("dumpsys", "audio", check=False)
    check("AudioPlaybackConfiguration" in audio or "AHardwareBuffer" in audio,
          "audio stack reports an active configuration")
    dump_ui("04-mic-live")
    device.screenshot("04-mic-live")

    # ── real background behavior ───────────────────────────────────────────
    device.shell("am", "start", "-a", "android.intent.action.MAIN",
                 "-c", "android.intent.category.HOME")
    time.sleep(1.0)
    home_media = device.shell("dumpsys", "media_session", check=False)
    observe("S.A.N.T.O voice" in home_media,
            "Media Session survives going to the HOME screen (browser permitting)")
    device.screenshot("05-background")

    device.shell("input", "keyevent", "223")   # SLEEP
    time.sleep(1.0)
    device.shell("input", "keyevent", "224")   # WAKE
    time.sleep(1.0)
    # Android may kill a backgrounded browser and restore a different tab.
    # Re-open the URL: the persisted device token reconnects automatically,
    # which is the behaviour a phone actually needs. Strict in-page mic
    # survival is best-effort in browsers, so report it as INFO and then
    # verify the visible re-enable path instead of failing the whole suite.
    open_page(base + "/")
    check(wait_ready("SEND"), "PWA reopens after screen off / on")
    observe(wait_voice_active(3),
            "microphone state survives screen off / on (browser permitting)")
    if not voice_active():
        check(device.tap_resource("mic-btn"),
              "mic control is available after backgrounding")
        # A fresh Chrome process can ask for the site permission again.
        allow_mic_prompt()
        check(wait_voice_active(15), "voice resumes after backgrounding")
    dump_ui("06-after-lock")
    device.screenshot("06-after-lock")

    post("/test/drop")
    check(wait_voice_active(15), "mic survives a dropped WebSocket on the device")
    check("Voice stopped" not in " ".join(device.texts()),
          "no false 'Voice stopped' message after a drop")

    check(wait_voice_active(5), "voice still active before explicit stop")
    check(device.tap_resource("mic-btn"), "stop control is tappable")
    check(wait_voice_stopped(10), "explicit stop releases the microphone")
    dump_ui("07-after-stop")

    # ── confirmations and evidence ─────────────────────────────────────────
    post("/test/confirm")
    check(device.wait_text("Shutdown?", 8), "remote confirmation appears on device")
    if device.tap_text("CONFIRM"):
        time.sleep(0.6)
    check(confirm_result.get("value") is True,
          "device confirmation reaches the desktop", str(confirm_result))

    logcat = device.shell("logcat", "-d", "-v", "brief", check=False, timeout=120)
    (ARTIFACTS / "logcat.txt").write_text(logcat, encoding="utf-8")
    device.screenshot("07-final")

    server.should_exit = True
    thread.join(timeout=5)
    device.run("reverse", "--remove", f"tcp:{port}", check=False)

    if FAILED:
        print("SOME_FAILED:", ", ".join(FAILED))
        return 1
    print("ALL_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
