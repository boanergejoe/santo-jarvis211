"""Real-browser smoke suite for the S.A.N.T.O phone PWA.

Runs a real uvicorn dashboard (with test-only control routes) and drives
Chromium through Playwright: pairing, responsive widths, WAKE visibility,
command failure + retry, reconnect, confirmation, uploads, service worker,
background microphone, socket-ticket security and mic-denial cleanup.
It does not emulate iOS Safari or real Android background audio — those need
manual device QA (see TESTING-MOBILE.md).

Run from the repo root with:  python tests/test_pwa_browser.py
"""
import json
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from fastapi import Request
from playwright.sync_api import sync_playwright
from dashboard.server import DashboardServer
from dashboard.protocol import envelope

srv = DashboardServer(persist_devices=False)
confirm_result = {}


@srv.app.post("/test/status")
async def _test_status(req: Request):
    body = await req.json()
    await srv.broadcast(envelope("status", state=body["state"]))
    return {"ok": True}


@srv.app.post("/test/confirm")
async def _test_confirm():
    async def _wait():
        confirm_result["value"] = await srv.request_confirmation(
            "k-browser", "Shutdown?", "The computer will switch off.", timeout=15)
    import asyncio
    asyncio.create_task(_wait())
    return {"ok": True}


@srv.app.post("/test/drop")
async def _test_drop():
    import asyncio
    for ws in list(srv._phone_sockets.values()):
        asyncio.create_task(ws.close(code=1011))
    return {"ok": True}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORT = free_port()
config = uvicorn.Config(srv.app, host="127.0.0.1", port=PORT,
                        log_level="error", loop="asyncio")
http_server = uvicorn.Server(config)
thread = threading.Thread(target=http_server.run, daemon=True)
thread.start()
for _ in range(200):
    if http_server.started:
        break
    time.sleep(0.05)
assert http_server.started, "dashboard did not start"
BASE = f"http://127.0.0.1:{PORT}"


def post(path, body=None):
    req = urllib.request.Request(BASE + path,
                                 data=json.dumps(body or {}).encode(),
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def check(cond, label):
    if not cond:
        raise AssertionError(label)
    print("PASS", label)


def connected():
    return ("['Active','Connected'].includes("
            "document.getElementById('st').textContent)")


with sync_playwright() as p:
    try:
        browser = p.chromium.launch(
            headless=True, executable_path=p.chromium.executable_path,
            args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    except Exception as exc:
        raise RuntimeError(
            "Chromium is not installed. Run: python -m playwright install chromium\n"
            f"Original error: {exc}") from exc

    context = browser.new_context(viewport={"width": 390, "height": 844},
                                  device_scale_factor=2, is_mobile=True,
                                  has_touch=True)
    context.grant_permissions(["microphone"], origin=BASE)
    page = context.new_page()

    def stable_eval(expression):
        # First-run service worker registration can reload the page once a new
        # controller takes over. Retry only that benign navigation.
        for attempt in range(8):
            try:
                return page.evaluate(expression)
            except Exception as exc:
                if "Execution context was destroyed" not in str(exc) or attempt == 7:
                    raise
                page.wait_for_timeout(250)
        raise AssertionError("unreachable")

    ws_urls = []
    page.on("websocket", lambda ws: ws_urls.append(ws.url))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    # ── pairing (manual key → persistent device token) ────────────────────
    key = srv.new_key()
    page.goto(BASE + "/login", wait_until="domcontentloaded")
    page.fill("#key", key)
    page.wait_for_url("**/", timeout=10000)
    check(page.evaluate("!!localStorage.getItem('santo_device_token')"),
          "manual pairing stores a device token")
    check(page.evaluate("!!sessionStorage.getItem('santo_token')"),
          "manual pairing stores a session token")
    page.wait_for_function(connected(), timeout=10000)
    check(True, "unified socket connected")
    check(bool(ws_urls) and all("ticket=" in u for u in ws_urls)
          and not any("token=" in u for u in ws_urls),
          f"bearer token stays out of the socket URL: {ws_urls}")

    # ── responsive shell, including the 1px-overflow boundary at 360 ──────
    for w, h, label in [(320, 640, "compact phone"), (359, 740, "small phone"),
                        (360, 740, "360 boundary"), (375, 812, "phone"),
                        (390, 844, "phone"), (600, 900, "small tablet"),
                        (768, 1024, "tablet"), (1024, 768, "landscape tablet"),
                        (1440, 900, "desktop"), (844, 390, "short landscape")]:
        page.set_viewport_size({"width": w, "height": h})
        page.wait_for_timeout(120)
        metrics = stable_eval("""() => ({
          doc: document.documentElement.scrollWidth,
          body: document.body.scrollWidth,
          inner: window.innerWidth,
          send: (() => { const r = document.getElementById('send-btn').getBoundingClientRect();
                         return r.right <= window.innerWidth + 1 && r.bottom <= window.innerHeight + 1; })(),
          input: (() => { const r = document.getElementById('inp').getBoundingClientRect();
                          return r.width > 60 && r.right <= window.innerWidth + 1; })(),
        })""")
        check(metrics["doc"] <= metrics["inner"] + 1
              and metrics["body"] <= metrics["inner"] + 1
              and metrics["send"] and metrics["input"],
              f"layout: {label} ({w}x{h}) {metrics}")

    # ── WAKE hidden while active, shown while sleeping ─────────────────────
    check(not page.locator("#wake").is_visible(), "WAKE hidden while active")
    post("/test/status", {"state": "sleeping"})
    page.wait_for_function(
        "document.getElementById('wake').classList.contains('show')", timeout=5000)
    check(page.locator("#wake").is_visible(), "WAKE visible while sleeping")
    post("/test/status", {"state": "active"})
    page.wait_for_function(
        "!document.getElementById('wake').classList.contains('show')", timeout=5000)

    # ── command failure preserves text, retry succeeds ─────────────────────
    page.route("**/api/command", lambda route: route.abort())
    page.fill("#inp", "open notepad")
    page.click("#send-btn")
    page.wait_for_selector(".msg-failed .retry-btn", timeout=5000)
    check(page.input_value("#inp") == "open notepad", "failed command text preserved")
    reason = page.locator(".msg-failed .cmd-state").first.inner_text()
    check(reason.lower().startswith("not sent"), "failed command has a visible reason")
    page.unroute("**/api/command")
    page.click(".msg-failed .retry-btn")
    page.wait_for_function(
        "document.querySelector('.msg-pending') === null", timeout=5000)
    check(page.input_value("#inp") == "", "successful retry clears input")

    # ── reconnect after a dropped socket ───────────────────────────────────
    post("/test/drop")
    page.wait_for_function(
        "['Reconnecting','Computer unreachable'].includes(document.getElementById('st').textContent)",
        timeout=5000)
    page.wait_for_function(connected(), timeout=10000)
    check(True, "dropped socket recovers")

    # ── offline state is distinct ──────────────────────────────────────────
    context.set_offline(True)
    page.wait_for_function(
        "document.getElementById('st').textContent === 'Offline'", timeout=5000)
    context.set_offline(False)
    page.wait_for_function(connected(), timeout=10000)
    check(True, "offline and reconnecting are distinct states")

    # ── remote confirmation ────────────────────────────────────────────────
    post("/test/confirm")
    page.wait_for_selector(".confirm-card", timeout=5000)
    check(page.locator(".confirm-card").get_attribute("role") == "alertdialog",
          "confirmation is an accessible dialog")
    page.click(".confirm-yes")
    for _ in range(100):
        if "value" in confirm_result:
            break
        time.sleep(0.05)
    check(confirm_result.get("value") is True, "confirmation answer reaches the desktop")

    # ── upload failure and cancel ──────────────────────────────────────────
    page.route("**/api/upload", lambda route: route.abort())
    page.set_input_files("#file-inp", {"name": "note.txt", "mimeType": "text/plain",
                                       "buffer": b"hello"})
    page.wait_for_function(
        "Array.from(document.querySelectorAll('.fc-status.err')).length > 0", timeout=5000)
    check(True, "upload failure is visible")
    page.unroute("**/api/upload")

    def slow_upload(route):
        time.sleep(1.0)          # keep the request in flight long enough to cancel
        route.continue_()

    page.route("**/api/upload", slow_upload)
    page.set_input_files("#file-inp", {"name": "cancel.txt", "mimeType": "text/plain",
                                       "buffer": b"x" * 200000})
    page.click(".fc-cancel", timeout=5000)
    page.unroute("**/api/upload", slow_upload)
    page.wait_for_function(
        "Array.from(document.querySelectorAll('.fc-lbl')).some(e => e.textContent === 'Cancelled')",
        timeout=5000)
    check(True, "upload cancel works")

    # ── service worker shell only ──────────────────────────────────────────
    page.wait_for_function("!!navigator.serviceWorker.controller", timeout=10000)
    caches = page.evaluate("caches.keys()")
    check(any(k.startswith("santo-shell-") for k in caches),
          f"service worker shell cached {caches}")

    # ── background mic: survives a dropped socket and a hidden tab ─────────
    page.click("#mic-btn")
    page.wait_for_function(
        "document.getElementById('mic-btn').classList.contains('recording')",
        timeout=10000)
    check(True, "microphone starts in a real browser")

    post("/test/drop")
    page.wait_for_function(connected(), timeout=10000)
    check(page.locator("#mic-btn").evaluate("e => e.classList.contains('recording')"),
          "mic survives a socket drop")
    check(not page.evaluate(
        "Array.from(document.querySelectorAll('.msg-sys')).some("
        "e => e.textContent.includes('Voice stopped'))"),
        "socket drop does not stop voice")

    page.evaluate("""() => {
      Object.defineProperty(document, 'visibilityState',
        { get: () => 'hidden', configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.wait_for_timeout(300)
    check(page.locator("#mic-btn").evaluate("e => e.classList.contains('recording')"),
          "mic survives a hidden tab")
    page.evaluate("""() => {
      Object.defineProperty(document, 'visibilityState',
        { get: () => 'visible', configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.wait_for_timeout(300)
    check(page.locator("#mic-btn").evaluate("e => e.classList.contains('recording')"),
          "mic resumes on return to the foreground")

    # Use a DOM click: continuous log updates can make the footer button's
    # bounding box jitter in headless Chromium, tripping Playwright stability.
    page.evaluate("document.getElementById('mic-btn').click()")
    check(not page.locator("#mic-btn").evaluate("e => e.classList.contains('recording')"),
          "explicit stop releases the microphone")

    # ── permission denial cleans up and explains itself ────────────────────
    page.evaluate("""() => {
      navigator.mediaDevices.getUserMedia = () =>
        Promise.reject(Object.assign(new Error('denied'), {name:'NotAllowedError'}));
    }""")
    page.evaluate("document.getElementById('mic-btn').click()")
    page.wait_for_function(
        "Array.from(document.querySelectorAll('.msg-sys')).some(e => e.textContent.includes('Microphone denied'))",
        timeout=5000)
    check(not page.locator("#mic-btn").evaluate("e => e.classList.contains('recording')"),
          "mic denial leaves no recording state")
    check(not errors, f"no uncaught page errors: {errors}")

    # ── encryption notice dismisses cleanly (no stale warning) ────────────
    ctx2 = browser.new_context(viewport={"width": 390, "height": 844})
    ctx2.add_init_script(
        "try { Object.defineProperty(window.crypto, 'subtle', "
        "{ get: () => undefined, configurable: true }); } catch (e) {}")
    p2 = ctx2.new_page()
    key2 = srv.new_key()
    p2.goto(BASE + "/login", wait_until="domcontentloaded")
    p2.fill("#key", key2)
    p2.wait_for_url("**/", timeout=10000)
    p2.wait_for_selector(".notice", timeout=5000)
    warning = p2.locator(".notice").first.inner_text()
    check("Encryption unavailable" in warning, "encryption warning shown")
    p2.locator(".notice button").first.click()
    check(p2.locator(".notice").count() == 0, "warning dismisses when acknowledged")
    ctx2.close()

    # ── a current desktop that fails to issue a ticket must NOT leak ───────
    # The bearer token is never placed in a WebSocket URL just because a ticket
    # request failed. The client retries the ticket instead.
    ctx3 = browser.new_context(viewport={"width": 390, "height": 844})
    p3 = ctx3.new_page()
    secure_urls = []
    p3.on("websocket", lambda ws: secure_urls.append(ws.url))
    key3 = srv.new_key()
    p3.goto(BASE + "/login", wait_until="domcontentloaded")
    p3.fill("#key", key3)
    p3.wait_for_url("**/", timeout=10000)
    p3.wait_for_function(connected(), timeout=10000)
    p3.route("**/api/ws-ticket",
             lambda route: route.fulfill(status=500, body="{}"))
    post("/test/drop")
    p3.wait_for_timeout(2500)
    check(bool(secure_urls) and not any("token=" in u for u in secure_urls),
          f"ticket failure does not leak the bearer token: {secure_urls}")
    check(p3.evaluate(
        "Array.from(document.querySelectorAll('.msg-sys')).some("
        "e => e.textContent.includes('Secure session ticket unavailable'))"),
        "ticket failure is visible to the user")
    p3.unroute("**/api/ws-ticket")
    p3.wait_for_function(connected(), timeout=10000)
    check(any("ticket=" in u for u in secure_urls),
          "client recovers with a fresh ticket")
    ctx3.close()

    # ── only an old desktop is allowed the legacy token URL ───────────────
    ctx4 = browser.new_context(viewport={"width": 390, "height": 844})
    p4 = ctx4.new_page()
    legacy_urls = []
    p4.on("websocket", lambda ws: legacy_urls.append(ws.url))

    def old_discovery(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps({
            "v": 1, "type": "discovery", "name": "S.A.N.T.O", "https": False,
            "port": PORT, "protocol": 1,
            "features": {"ws_tickets": False, "bidirectional_audio": True,
                         "remote_confirmation": True},
            "audio": {"codec": "pcm16", "sample_rate": 16000,
                      "channels": 1, "sample_width": 2},
        }))

    p4.route("**/api/discovery", old_discovery)
    p4.route("**/api/ws-ticket", lambda route: route.fulfill(status=404, body="{}"))
    key4 = srv.new_key()
    p4.goto(BASE + "/login", wait_until="domcontentloaded")
    p4.fill("#key", key4)
    p4.wait_for_url("**/", timeout=10000)
    p4.wait_for_function(connected(), timeout=10000)
    check(any("token=" in u for u in legacy_urls),
          f"legacy desktop keeps the token fallback: {legacy_urls}")
    check(p4.evaluate(
        "Array.from(document.querySelectorAll('.msg-sys')).some("
        "e => e.textContent.includes('Legacy desktop detected'))"),
        "legacy fallback is announced, not silent")
    ctx4.close()

    browser.close()

http_server.should_exit = True
thread.join(timeout=5)
print("ALL_OK")
