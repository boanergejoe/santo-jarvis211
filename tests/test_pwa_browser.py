"""Real-browser smoke suite for the S.A.N.T.O phone PWA.

Runs a real uvicorn dashboard (with test-only control routes) and drives
Chromium through Playwright: pairing, responsive widths, the 3-D avatar,
mirrored content/review/quiz panels, the Stark Console (tasks, notes, gesture
settings and chat deletion), WAKE visibility, command failure + retry,
reconnect, confirmation, uploads, service worker, background microphone,
socket-ticket security and mic-denial cleanup.
It does not emulate iOS Safari or real Android background audio — those need
manual device QA (see TESTING-MOBILE.md).

Run from the repo root with:  python tests/test_pwa_browser.py
"""
import json
import socket
import sys
import tempfile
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
from core import console
from core.routines import desktop as routines_desktop
from memory import config_manager

# Browser checks must never add a daily task or a note to the user's live
# assistant, nor change their saved settings or pairing keys. The dashboard
# imports the console and the config lazily, so redirecting both here is enough.
TMP = tempfile.TemporaryDirectory(prefix="santo-pwa-test-")
CONSOLE_DATA = Path(TMP.name) / "console"
CONSOLE_DATA.mkdir(parents=True, exist_ok=True)
console.DATA_DIR = CONSOLE_DATA
console.DOWNLOADS_DIR = CONSOLE_DATA / "downloads"
console._STORE = None
routines_desktop.routines_path = lambda: CONSOLE_DATA / "routines.json"
config_manager.CONFIG_DIR = Path(TMP.name) / "config"
config_manager.CONFIG_FILE = config_manager.CONFIG_DIR / "api_keys.json"

srv = DashboardServer(persist_devices=False)
confirm_result = {}
console_actions = []


@srv.app.post("/test/status")
async def _test_status(req: Request):
    body = await req.json()
    await srv.broadcast(envelope("status", state=body["state"]))
    return {"ok": True}


@srv.app.post("/test/panel")
async def _test_panel(req: Request):
    body = await req.json()
    await srv.broadcast(envelope(body["type"], **body.get("fields", {})))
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


def drop_phone():
    """Drop the phone socket, tolerating a transport-level RST race.

    On Windows the WebSocket close scheduled by ``/test/drop`` can abort the
    HTTP control response after the server has handled it. The operation is
    idempotent, so a short retry keeps CI from failing on that race; it never
    masks a PWA assertion because only connection errors are retried.
    """
    for attempt in range(3):
        try:
            return post("/test/drop")
        except (ConnectionAbortedError, ConnectionResetError):
            if attempt == 2:
                raise
            time.sleep(0.2)


def check(cond, label):
    if not cond:
        raise AssertionError(label)
    print("PASS", label)


def on_console_action(action, payload):
    """Stand in for main.py: prove live console actions reach the desktop."""
    console_actions.append((action, dict(payload or {})))
    return {"message": f"{action} sent"}


srv.set_console_callback(on_console_action)


def wait_for_action(predicate, timeout=3.0):
    """Wait for the live callback itself, not the UI's 'Saved' text.

    The console drawer marks a control saved before the WebSocket callback has
    necessarily been observed by this process. Polling the recorded action
    removes that race without masking a genuine failure: it still returns False
    (and fails the check) when the desktop never receives the action.
    """
    deadline = time.time() + timeout
    while True:
        if any(predicate(action, payload) for action, payload in console_actions):
            return True
        if time.time() >= deadline:
            return False
        time.sleep(0.05)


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

    # First-run service worker registration can reload the page while an
    # evaluation is in flight. Playwright reports that race either as a
    # destroyed execution context or as a stale context id, depending on which
    # side of the navigation loses the race. Retry only those two errors: a real
    # JavaScript error must still fail the test.
    NAV_RACE_MESSAGES = (
        "Execution context was destroyed",
        "Cannot find context with specified id",
    )

    def _is_navigation_race(exc):
        return any(message in str(exc) for message in NAV_RACE_MESSAGES)

    def stable_eval(expression, arg=None):
        for attempt in range(12):
            try:
                return page.evaluate(expression, arg)
            except Exception as exc:
                if not _is_navigation_race(exc) or attempt == 11:
                    raise
                page.wait_for_timeout(250)
        raise AssertionError("unreachable")

    def stable_frames(count=2):
        # An animation-frame promise can be destroyed mid-wait by the same
        # navigation. Route it through stable_eval so the whole wait is retried.
        stable_eval("""(n) => new Promise(resolve => {
          let left = n;
          const step = () => {
            left -= 1;
            if (left <= 0) resolve(); else requestAnimationFrame(step);
          };
          requestAnimationFrame(step);
        })""", count)

    ws_urls = []
    page.on("websocket", lambda ws: ws_urls.append(ws.url))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    # ── pairing (manual key → persistent device token) ────────────────────
    key = srv.new_key()
    page.goto(BASE + "/login", wait_until="domcontentloaded")
    page.fill("#key", key)
    page.wait_for_url("**/", timeout=10000)
    check(stable_eval("!!localStorage.getItem('santo_device_token')"),
          "manual pairing stores a device token")
    check(stable_eval("!!sessionStorage.getItem('santo_token')"),
          "manual pairing stores a session token")
    page.wait_for_function(connected(), timeout=10000)
    check(True, "unified socket connected")
    check(bool(ws_urls) and all("ticket=" in u for u in ws_urls)
          and not any("token=" in u for u in ws_urls),
          f"bearer token stays out of the socket URL: {ws_urls}")

    # ── responsive shell, including the 1px-overflow boundary at 360 ──────
    layout_probe = """() => {
      const send  = document.getElementById('send-btn').getBoundingClientRect();
      const input = document.getElementById('inp').getBoundingClientRect();
      const av    = document.getElementById('avatar-stage').getBoundingClientRect();
      const avCss = getComputedStyle(document.getElementById('avatar-stage'));
      const hdr   = document.querySelector('header').getBoundingClientRect();
      const controls = ['spk-btn', 'console-btn', 'settings-btn'].map(id => {
        const el = document.getElementById(id);
        return { id: el, box: el.getBoundingClientRect() };
      });
      const tops = controls.map(c => c.box.top);
      return {
        avatar: av.width > 60 && av.height > 60 && avCss.display !== 'none',
        doc: document.documentElement.scrollWidth,
        body: document.body.scrollWidth,
        inner: window.innerWidth,
        height: window.innerHeight,
        sendBottom: Math.round(send.bottom),
        sendRight: Math.round(send.right),
        send: send.right <= window.innerWidth + 1
              && send.bottom <= window.innerHeight + 1,
        input: input.width > 60 && input.right <= window.innerWidth + 1,
        // Header controls are one no-wrap icon cluster: all three are on
        // screen, touch-sized and aligned on the same row at every width.
        header: hdr.height <= 72 && hdr.right <= window.innerWidth + 1,
        controls: controls.every(c => c.box.width >= 40 && c.box.height >= 40
                  && c.box.right <= window.innerWidth + 1
                  && c.box.bottom <= window.innerHeight + 1)
                  && Math.max(...tops) - Math.min(...tops) <= 2,
      };
    }"""
    for w, h, label in [(320, 640, "compact phone"), (359, 740, "small phone"),
                        (360, 740, "360 boundary"), (375, 812, "phone"),
                        (390, 844, "phone"), (600, 900, "small tablet"),
                        (768, 1024, "tablet"), (1024, 768, "landscape tablet"),
                        (1440, 900, "desktop"), (844, 390, "short landscape")]:
        page.set_viewport_size({"width": w, "height": h})
        page.wait_for_function(
            "([w,h]) => window.innerWidth === w && window.innerHeight === h",
            arg=[w, h], timeout=5000)
        # A viewport resize can be reported before ResizeObserver and the flex
        # layout have settled. Wait two painted frames, then retry the
        # measurement briefly instead of failing on a half-applied height.
        stable_frames()
        metrics = None
        fits = False
        for _ in range(5):
            metrics = stable_eval(layout_probe)
            fits = (metrics["doc"] <= metrics["inner"] + 1
                    and metrics["body"] <= metrics["inner"] + 1
                    and metrics["send"] and metrics["input"] and metrics["avatar"]
                    and metrics["header"] and metrics["controls"])
            if fits:
                break
            page.wait_for_timeout(100)
        check(fits, f"layout: {label} ({w}x{h}) {metrics}")

        # Guard the exact reviewer regression: a stale --app-h from a mobile
        # browser must not be able to push the Send button below the fold.
        if label == "compact phone":
            stable_eval(
                "document.documentElement.style.setProperty('--app-h','1200px')")
            page.wait_for_timeout(60)
            stale = stable_eval(layout_probe)
            check(stale["send"] and stale["sendBottom"] <= h + 1,
                  f"compact shell ignores a stale JS viewport: {stale}")
            stable_eval(
                "document.documentElement.style.removeProperty('--app-h');"
                "window.dispatchEvent(new Event('resize'))")

    # ── the reference hologram is really rendered, not a hidden placeholder ─
    painted = stable_eval(
        "window.SantoAvatar && window.SantoAvatar.ready "
        "? window.SantoAvatar._painted() : 0")
    check(painted > 5, f"hologram canvas paints pixels ({painted})")
    cyan = stable_eval(
        "window.SantoAvatar && window.SantoAvatar.ready "
        "? window.SantoAvatar._cyanPixels() : 0")
    check(cyan > 5, f"Iron Man suit renders in reference cyan ({cyan})")

    # ── the phone exposes the desktop settings surface and style switch ────
    page.click("#settings-btn")
    page.wait_for_selector("#settings-drawer:not([hidden])", timeout=5000)
    page.wait_for_function(
        "document.querySelector('[data-setting=\"assistant.name\"]')?.textContent !== '—'",
        timeout=5000)
    fields = page.locator("[data-setting]").count()
    check(fields >= 25, f"settings drawer mirrors desktop categories ({fields} fields)")
    check("Desktop-managed" in page.locator("#settings-drawer").inner_text(),
          "desktop-owned values are honestly marked read-only")
    check(page.locator('[data-setting="security.policy.rules_list"]').count() == 1,
          "settings drawer exposes the live policy rule list")
    check(page.locator('[data-setting="security.credentials.items"]').count() == 1,
          "settings drawer exposes names-only credentials")
    page.click("#holo-style-arc")
    page.wait_for_function("window.SantoAvatar.getStyle() === 'arc'", timeout=5000)
    check(stable_eval("localStorage.getItem('santo_hologram_style')") == "arc",
          "hologram style persists locally without caching desktop settings")
    page.click("#settings-close")
    page.wait_for_function("document.getElementById('settings-drawer').hidden",
                           timeout=5000)
    page.click("#settings-btn")
    check(page.locator("#holo-style-arc").get_attribute("aria-pressed") == "true",
          "saved hologram style is active when the drawer reopens")
    page.click("#settings-close")

    # The drawer must not introduce horizontal overflow on a 320 px phone,
    # even with every desktop-managed value rendered.
    page.set_viewport_size({"width": 320, "height": 640})
    page.wait_for_function("window.innerWidth === 320", timeout=5000)
    page.click("#settings-btn")
    page.wait_for_selector("#settings-drawer:not([hidden])", timeout=5000)
    stable_frames()
    overflow = stable_eval("""(() => {
      const d = document.documentElement;
      const p = document.querySelector('.settings-panel');
      const b = document.querySelector('.settings-body');
      return {
        doc: d.scrollWidth, inner: window.innerWidth,
        panel: p ? p.getBoundingClientRect().width : 0,
        bodyScroll: b ? b.scrollWidth - b.clientWidth : 0
      };
    })()""")
    check(overflow["doc"] <= overflow["inner"] + 1
          and overflow["panel"] <= 321
          and overflow["bodyScroll"] <= 1,
          f"settings drawer fits 320px with no horizontal overflow: {overflow}")
    page.click("#settings-close")
    page.set_viewport_size({"width": 390, "height": 844})

    # ── Stark Console: the phone drives the same store as the desktop ──────
    console.record_session("Old chat", "a chat saved before this session", 2)
    console.record_artifact("Brief", str(CONSOLE_DATA / "brief.txt"),
                            "https://example.test/brief.txt", 10)
    page.click("#console-btn")
    page.wait_for_selector("#console-drawer:not([hidden])", timeout=5000)
    page.wait_for_function(
        "window.SantoConsole && window.SantoConsole.state() "
        "&& Array.isArray(window.SantoConsole.state().daily_tasks)", timeout=5000)
    check("daily assignments" in page.locator("#console-summary").inner_text(),
          "console drawer loads the shared snapshot")
    check("Old chat" in page.locator("#console-chats").inner_text()
          and "Brief" in page.locator("#console-artifacts").inner_text(),
          "saved chats and research reports reach the phone")

    # A desktop broadcast must repaint the drawer without a page reload.
    post("/test/panel", {"type": "console_state", "fields": {"state": {
        "mode": "jarvis", "settings": {"hud_style": "core", "gesture_actions": {}},
        "daily_tasks": [], "todos": [], "notes": [], "reminders": [],
        "sessions": [], "artifacts": [],
        "gestures": {"camera": "off", "proximity": "off", "last": "none", "count": 0},
    }}})
    page.wait_for_function("window.SantoConsole.state().mode === 'jarvis'", timeout=5000)
    check(page.locator('#console-drawer [data-console-action="mode"][data-value="jarvis"]')
          .get_attribute("aria-pressed") == "true",
          "console_state broadcast repaints the phone")
    page.locator('#console-drawer [data-console-action="mode"][data-value="agent"]').click()
    page.wait_for_function("window.SantoConsole.state().mode === 'agent'", timeout=5000)
    check(True, "console mode change reaches the shared store")
    page.wait_for_function(
        "window.SantoConsole.state().daily_tasks.length === 0", timeout=5000)

    # Every list is written through the desktop API, not a second phone copy.
    page.fill("#console-task-goal", "Read the daily brief")
    page.fill("#console-task-time", "07:45")
    page.select_option("#console-task-agent", "researcher")
    page.locator('#console-drawer [data-console-action="task-add"]').click()
    page.wait_for_function(
        "window.SantoConsole.state().daily_tasks.length === 1", timeout=5000)
    page.wait_for_timeout(200)
    check(len(console._daily_rules()) == 1,
          f"one assignment is stored once: {[t['goal'] for t in console._daily_rules()]}")
    check("07:45 daily" in page.locator("#console-tasks").inner_text()
          and "researcher" in page.locator("#console-tasks").inner_text(),
          "daily assignment uses the chosen local time and agent")
    page.locator('#console-drawer [data-console-action="task-toggle"]').click()
    page.wait_for_function(
        "window.SantoConsole.state().daily_tasks[0].enabled === false", timeout=5000)
    check(True, "daily assignment can be paused from the phone")

    page.fill("#console-todo-text", "Buy milk")
    page.locator('#console-drawer [data-console-action="todo-add"]').click()
    page.wait_for_function("window.SantoConsole.state().todos.length === 1", timeout=5000)
    page.locator('#console-drawer [data-console-action="todo-toggle"]').click()
    page.wait_for_function("window.SantoConsole.state().todos[0].done === true", timeout=5000)
    check("Buy milk" in page.locator("#console-todos").inner_text(),
          "to-do add and complete sync through the dashboard")

    page.fill("#console-reminder-text", "Drink water")
    page.fill("#console-reminder-time", "21:30")
    page.locator('#console-drawer [data-console-action="reminder-add"]').click()
    page.wait_for_function(
        "window.SantoConsole.state().reminders.length === 1", timeout=5000)
    check("21:30" in page.locator("#console-reminders").inner_text(),
          "daily reminder keeps its local time")

    page.fill("#console-note-title", "Wi-Fi")
    page.fill("#console-note-text", "Router is in the closet.")
    page.fill("#console-note-tags", "home")
    page.locator('#console-drawer [data-console-action="note-add"]').click()
    page.wait_for_function("window.SantoConsole.state().notes.length === 1", timeout=5000)
    check("Router is in the closet." in page.locator("#console-notes").inner_text(),
          "note body and tags reach the shared store")

    page.fill("#console-research-text", "Find the annual report")
    page.locator('#console-drawer [data-console-action="research"]').click()
    page.wait_for_function(
        "document.getElementById('console-status').textContent.includes('Saved')",
        timeout=5000)
    check(wait_for_action(lambda a, p: a == "research" and
                          p.get("text") == "Find the annual report"),
          "research request reaches the desktop")

    console.log_work("Tool · web_search", "Search the web",
                     steps=["query: annual report"], result="Found three sources")
    page.locator('#console-drawer [data-console-action="mode"][data-value="agent"]').click()
    page.wait_for_function(
        "window.SantoConsole.state().work_log "
        "&& window.SantoConsole.state().work_log.length === 1", timeout=5000)
    check("web_search" in page.locator("#console-work-log").inner_text()
          and "Found three sources" in page.locator("#console-work-log").inner_text(),
          "the phone shows what the assistant did and what came back")
    page.locator('#console-drawer [data-console-action="work-clear"]').click()
    page.wait_for_function("window.SantoConsole.state().work_log.length === 0", timeout=5000)
    check(not console.work_log(), "work history can be cleared from the phone")

    page.uncheck("#console-gesture-camera")
    page.wait_for_function(
        "document.getElementById('console-status').textContent.includes('Saved')",
        timeout=5000)
    check(stable_eval("window.SantoConsole.state().settings.gesture_camera") is False,
          "gesture source change is saved from the phone")
    page.select_option("#console-gesture-wave", "screenshot")
    page.wait_for_function(
        "window.SantoConsole.state().settings.gesture_actions.wave === 'screenshot'",
        timeout=5000)
    check(True, "gesture sources and actions are saved from the phone")
    page.locator('#console-drawer [data-console-action="gesture_start"]').last.click()
    page.wait_for_function(
        "document.getElementById('console-status').textContent.includes('Saved')",
        timeout=5000)
    check(wait_for_action(lambda a, _: a == "gesture_start"),
          "arming gestures reaches the desktop callback")

    page.locator('#console-drawer [data-console-action="chat-delete"]').click()
    page.wait_for_function(
        "window.SantoConsole.state().sessions.length === 0", timeout=5000)
    page.locator('#console-drawer [data-console-action="artifact-delete"]').click()
    page.wait_for_function(
        "window.SantoConsole.state().artifacts.length === 0", timeout=5000)
    check(not console.sessions() and not console.artifacts(),
          "one chat and one report can be removed from the phone")
    page.locator('#console-drawer [data-console-action="task-delete"]').click()
    page.wait_for_function(
        "window.SantoConsole.state().daily_tasks.length === 0", timeout=5000)

    stable_eval("append('user', 'temporary chat line')")
    check("temporary chat line" in page.locator("#feed").inner_text(),
          "chat line exists before deletion")
    page.locator('#console-drawer [data-console-action="clear_chat"]').first.click()
    page.wait_for_function("""() => {
      const lines = Array.from(document.querySelectorAll('#feed .msg'));
      return lines.length === 1 && lines[0].textContent.includes('Chat history cleared');
    }""", timeout=5000)
    check(wait_for_action(lambda a, p: a == "clear_chat" and
                          p.get("forget_saved") is True),
          "clear chat reaches the desktop and broadcasts history_clear")

    # The drawer must fit a 320 px phone even with every list populated.
    page.fill("#console-todo-text", "Check the narrow layout")
    page.locator('#console-drawer [data-console-action="todo-add"]').click()
    page.wait_for_function("window.SantoConsole.state().todos.length === 2", timeout=5000)
    page.set_viewport_size({"width": 320, "height": 640})
    page.wait_for_function("window.innerWidth === 320", timeout=5000)
    stable_frames()
    console_overflow = stable_eval("""(() => {
      const d = document.documentElement;
      const p = document.querySelector('#console-drawer .settings-panel');
      const b = document.querySelector('#console-drawer .settings-body');
      return {
        doc: d.scrollWidth, inner: window.innerWidth,
        panel: p ? p.getBoundingClientRect().width : 0,
        bodyScroll: b ? b.scrollWidth - b.clientWidth : 0
      };
    })()""")
    check(console_overflow["doc"] <= console_overflow["inner"] + 1
          and console_overflow["panel"] <= 321
          and console_overflow["bodyScroll"] <= 1,
          f"console drawer fits 320px with no horizontal overflow: {console_overflow}")
    page.click("#console-close")
    page.wait_for_function("document.getElementById('console-drawer').hidden",
                           timeout=5000)
    page.set_viewport_size({"width": 390, "height": 844})

    # ── rich assistant panels mirror the desktop board ─────────────────────
    post("/test/panel", {"type": "content",
                         "fields": {"title": "Weather", "text": "Sunny, 24C."}})
    page.wait_for_selector("#assistant-panel:not([hidden])", timeout=5000)
    check(page.locator("#panel-body").inner_text().find("Sunny, 24C.") >= 0,
          "content panel reaches the phone")

    post("/test/panel", {"type": "review", "fields": {
        "title": "Contract", "summary": "Two issues.",
        "findings": [{"severity": "serious", "heading": "Clause 4",
                      "detail": "Auto-renewal hidden."}]}})
    page.wait_for_function(
        "document.querySelector('#panel-body').textContent.includes('Auto-renewal hidden.')",
        timeout=5000)
    check(page.locator(".panel-finding.serious").count() == 1,
          "review panel keeps severity on the phone")

    post("/test/panel", {"type": "quiz", "fields": {
        "topic": "Maths", "questions": [
            {"question": "2 + 2?", "options": ["3", "4"], "answer": "4"},
            {"question": "Capital of France?", "answer": "Paris"}]}})
    page.wait_for_function(
        "document.querySelector('.panel-q')?.textContent === '2 + 2?'", timeout=5000)
    page.locator(".panel-opt", has_text="4").first.click()
    check("correct" in page.locator(".panel-note").first.inner_text().lower(),
          "quiz multiple choice is marked on the phone")
    page.locator(".panel-opt", has_text="NEXT").click()
    page.fill(".panel-typed input", "Paris")
    page.locator(".panel-typed button").click()
    check("judge" in page.locator(".panel-note").first.inner_text().lower(),
          "quiz typed answer is left for the assistant")
    page.locator(".panel-opt", has_text="FINISH").click()
    page.wait_for_function("document.getElementById('assistant-panel').hidden",
                           timeout=5000)
    check(True, "quiz results are sent back as a command")

    # ── WAKE hidden while active, shown while sleeping ─────────────────────
    check(not page.locator("#wake").is_visible(), "WAKE hidden while active")
    post("/test/status", {"state": "sleeping"})
    page.wait_for_function(
        "document.getElementById('wake').classList.contains('show')", timeout=5000)
    check(page.locator("#wake").is_visible(), "WAKE visible while sleeping")
    check(stable_eval("window.SantoAvatar.getState()") == "sleeping",
          "avatar follows the sleeping state")
    post("/test/status", {"state": "active"})
    page.wait_for_function(
        "!document.getElementById('wake').classList.contains('show')", timeout=5000)

    # ── rich holographic states mirror to the pill and avatar; WAKE stays off ─
    for state, label in (("researching", "Researching"),
                         ("engineering", "Engineering"),
                         ("executing", "Executing"),
                         ("speaking", "Speaking"),
                         ("thinking", "Thinking"),
                         ("error", "Error")):
        post("/test/status", {"state": state})
        page.wait_for_function(
            "s => document.getElementById('st').textContent === s",
            arg=label, timeout=5000)
        check(stable_eval("window.SantoAvatar.getState()") == state,
              f"avatar follows {state}")
        check(not page.locator("#wake").is_visible(),
              f"WAKE stays hidden while {state}")
    post("/test/status", {"state": "active"})
    page.wait_for_function(
        "document.getElementById('st').textContent === 'Active'", timeout=5000)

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
    drop_phone()
    page.wait_for_function(
        "['Reconnecting','Computer unreachable'].includes(document.getElementById('st').textContent)",
        timeout=5000)
    page.wait_for_function(connected(), timeout=10000)
    check(True, "dropped socket recovers")

    # ── offline state is distinct; commands fail visibly, never queue ─────
    context.set_offline(True)
    page.wait_for_function(
        "document.getElementById('st').textContent === 'Offline'", timeout=5000)
    page.fill("#inp", "offline command")
    page.click("#send-btn")
    page.wait_for_selector(".msg-failed .retry-btn", timeout=5000)
    check(page.input_value("#inp") == "offline command",
          "offline command text is preserved, not silently queued")
    offline_reason = page.locator(".msg-failed .cmd-state").first.inner_text()
    check("not sent" in offline_reason.lower(),
          f"offline command has a visible reason: {offline_reason}")
    context.set_offline(False)
    page.wait_for_function(connected(), timeout=10000)
    check(True, "offline and reconnecting are distinct states")
    page.click(".msg-failed .retry-btn")
    page.wait_for_function(
        "document.querySelector('.msg-pending') === null", timeout=5000)
    check(page.input_value("#inp") == "", "offline command retries after reconnect")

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

    # Hold the request open instead of relying on a 1 s sleep: on a loaded
    # macOS runner the upload can finish mid-click and remove the button, so
    # Playwright's multi-step click() reports "element detached". With the
    # request held, the button stays until the page-side click fires.
    held = {}

    def hold_upload(route):
        held["route"] = route        # deliberately leave the request in flight

    page.route("**/api/upload", hold_upload)
    page.set_input_files("#file-inp", {"name": "cancel.txt", "mimeType": "text/plain",
                                       "buffer": b"x" * 200000})
    # click() re-runs actionability checks; the app's finish() removes the
    # button as soon as the XHR settles. Dispatch the DOM click synchronously
    # the moment the button exists, then verify the visible result.
    page.wait_for_function("""
        () => {
          const b = document.querySelector('.fc-cancel');
          if (!b) return false;
          b.click();
          return true;
        }
    """, timeout=10000)
    page.unroute("**/api/upload", hold_upload)
    page.wait_for_function(
        "Array.from(document.querySelectorAll('.fc-lbl')).some(e => e.textContent === 'Cancelled')",
        timeout=5000)
    check(True, "upload cancel works")

    # ── successful upload → authenticated download round-trip ──────────────
    payload = b"santo download check"
    dl_name = f"download-check-{int(time.time() * 1000)}.txt"
    with page.expect_download(timeout=15000) as download_info:
        page.set_input_files("#file-inp", {
            "name": dl_name, "mimeType": "text/plain", "buffer": payload,
        })
        page.wait_for_selector(".msg-file:not(.received) .fc-dl", timeout=10000)
        page.click(".msg-file:not(.received) .fc-dl")
    download = download_info.value
    check(download.suggested_filename == dl_name,
          f"download keeps the saved name: {download.suggested_filename}")
    check(Path(download.path()).read_bytes() == payload,
          "authenticated download succeeds")

    # ── service worker shell only ──────────────────────────────────────────
    page.wait_for_function("!!navigator.serviceWorker.controller", timeout=10000)
    caches = stable_eval("caches.keys()")
    check(any(k.startswith("santo-shell-") for k in caches),
          f"service worker shell cached {caches}")
    shell_assets = stable_eval("""async () => {
      const name = (await caches.keys()).find(k => k.startsWith('santo-shell-'));
      if (!name) return [];
      const cache = await caches.open(name);
      return (await cache.keys()).map(r => new URL(r.url).pathname);
    }""")
    check("/avatar.js" in shell_assets and "/avatar-mesh.js" in shell_assets,
          f"avatar assets are cached offline: {shell_assets}")
    check({"/icon-180.png", "/santo.svg"} <= set(shell_assets),
          f"brand assets are cached offline: {shell_assets}")

    # ── installed shell is usable with no internet ─────────────────────────
    context.set_offline(True)
    page.reload(wait_until="domcontentloaded")
    page.wait_for_function(
        "['Offline','Reconnecting','Computer unreachable'].includes("
        "document.getElementById('st').textContent)", timeout=5000)
    check(page.locator("#feed").is_visible() and page.locator("#send-btn").is_visible(),
          "installed shell loads with no internet")
    check(True, "offline startup has a clear status")
    # A fresh offline launch has no session token: core.js must land on the
    # cached pairing page, not on a browser error screen.
    stable_eval("sessionStorage.removeItem('santo_token')")
    page.goto(BASE + "/", wait_until="domcontentloaded")
    page.wait_for_url("**/login", timeout=5000)
    check(page.locator("#key").is_visible(), "cached pairing shell loads offline")
    check("Offline" in (page.locator("#reconnecting").inner_text()
                        + page.locator("#err").inner_text()),
          "offline pairing screen explains the state")
    context.set_offline(False)
    page.wait_for_url("**/", timeout=10000)
    page.wait_for_function(connected(), timeout=10000)
    check(True, "saved device reconnects from the offline pairing shell")

    # ── background mic: survives a dropped socket and a hidden tab ─────────
    page.click("#mic-btn")
    page.wait_for_function(
        "document.getElementById('mic-btn').classList.contains('recording')",
        timeout=10000)
    check(True, "microphone starts in a real browser")

    drop_phone()
    page.wait_for_function(connected(), timeout=10000)
    check(stable_eval("document.getElementById('mic-btn').classList.contains('recording')"),
          "mic survives a socket drop")
    check(not stable_eval(
        "Array.from(document.querySelectorAll('.msg-sys')).some("
        "e => e.textContent.includes('Voice stopped'))"),
        "socket drop does not stop voice")

    stable_eval("""() => {
      Object.defineProperty(document, 'visibilityState',
        { get: () => 'hidden', configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.wait_for_timeout(300)
    check(stable_eval("document.getElementById('mic-btn').classList.contains('recording')"),
          "mic survives a hidden tab")
    stable_eval("""() => {
      Object.defineProperty(document, 'visibilityState',
        { get: () => 'visible', configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.wait_for_timeout(300)
    check(stable_eval("document.getElementById('mic-btn').classList.contains('recording')"),
          "mic resumes on return to the foreground")

    # Use a DOM click: continuous log updates can make the footer button's
    # bounding box jitter in headless Chromium, tripping Playwright stability.
    stable_eval("document.getElementById('mic-btn').click()")
    check(not stable_eval(
        "document.getElementById('mic-btn').classList.contains('recording')"),
          "explicit stop releases the microphone")

    # ── permission denial cleans up and explains itself ────────────────────
    stable_eval("""() => {
      navigator.mediaDevices.getUserMedia = () =>
        Promise.reject(Object.assign(new Error('denied'), {name:'NotAllowedError'}));
    }""")
    stable_eval("document.getElementById('mic-btn').click()")
    page.wait_for_function(
        "Array.from(document.querySelectorAll('.msg-sys')).some(e => e.textContent.includes('Microphone denied'))",
        timeout=5000)
    check(not stable_eval(
        "document.getElementById('mic-btn').classList.contains('recording')"),
          "mic denial leaves no recording state")
    check(not errors, f"no uncaught page errors: {errors}")

    # ── encryption notice dismisses cleanly (no stale warning) ────────────
    # Secondary contexts block the service worker: a first-run claim can reload
    # the page mid-assertion and erase the notice being checked here.
    ctx2 = browser.new_context(viewport={"width": 390, "height": 844},
                               service_workers="block")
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
    ctx3 = browser.new_context(viewport={"width": 390, "height": 844},
                               service_workers="block")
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
    drop_phone()
    p3.wait_for_function(
        "Array.from(document.querySelectorAll('.msg-sys')).some("
        "e => e.textContent.includes('Secure session ticket unavailable'))",
        timeout=10000)
    # Give the backoff a moment to make more than one attempt; none may fall
    # back to a token URL just because the ticket endpoint answered 500.
    p3.wait_for_timeout(1500)
    check(bool(secure_urls) and not any("token=" in u for u in secure_urls),
          f"ticket failure does not leak the bearer token: {secure_urls}")
    check(True, "ticket failure is visible to the user")
    p3.unroute("**/api/ws-ticket")
    p3.wait_for_function(connected(), timeout=10000)
    check(any("ticket=" in u for u in secure_urls),
          "client recovers with a fresh ticket")
    ctx3.close()

    # ── only an old desktop is allowed the legacy token URL ───────────────
    ctx4 = browser.new_context(viewport={"width": 390, "height": 844},
                               service_workers="block")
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
    # The service worker can claim this fresh context and reload the page just
    # after the socket opens. Wait for a stable DOM instead of evaluating into
    # a navigation and losing the notice with it.
    p4.wait_for_function(
        "Array.from(document.querySelectorAll('.msg-sys')).some("
        "e => e.textContent.includes('Legacy desktop detected'))",
        timeout=10000)
    check(True, "legacy fallback is announced, not silent")
    ctx4.close()

    browser.close()

http_server.should_exit = True
thread.join(timeout=5)
print("ALL_OK")
