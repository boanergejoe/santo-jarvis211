"""Browser and source checks for the bundled standalone APK shell.

Standalone mode must not need a desktop URL, and the API key must never reach
JavaScript. This test loads the exact APK asset shell in Chromium with a fake
native bridge, then exercises no-key state, BYOK save, chat, avatar, structured
panels and local-only actions. No network or real key is involved.
"""
import re
import shutil
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ASSETS = ROOT / "android" / "app" / "src" / "main" / "assets" / "standalone"
MOBILE = ROOT / "mobile"
KOTLIN = ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "santo" / "remote"


def check(condition, label):
    if not condition:
        raise AssertionError(label)
    print("PASS", label)


def source_checks():
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    js = (ASSETS / "standalone.js").read_text(encoding="utf-8")
    kotlin = "".join(
        p.read_text(encoding="utf-8")
        for p in (KOTLIN / "standalone").glob("*.kt")
    )
    gradle = (ROOT / "android" / "app" / "build.gradle").read_text(encoding="utf-8")

    for name, text in (("index.html", html), ("standalone.js", js)):
        lowered = text.lower()
        for forbidden in ("your-desktop", "localhost", "fetch(", "api_key", "auto-login"):
            check(forbidden not in lowered, f"{name} has no {forbidden}")
    check("SantoBridge" in js, "standalone shell uses only the native bridge")
    check("shared/avatar-mesh.js" in html and "shared/avatar.js" in html,
          "standalone shell reuses the desktop avatar renderer")
    check("AndroidKeyStore" in kotlin and "OAEP" in kotlin,
          "BYOK is wrapped by the Android Keystore")
    check("x-goog-api-key" in kotlin and "generativelanguage.googleapis.com" in kotlin,
          "model calls go direct over HTTPS from native code")
    check("return key" not in kotlin.lower() and "getKey" not in kotlin,
          "native bridge never returns the stored key")
    check("copyStandaloneAssets" in gradle and "avatar-mesh.js" in gradle,
          "Gradle bundles the shared avatar assets into the APK")


FAKE_BRIDGE = r"""
(() => {
  window.__calls = [];
  const rec = (name, ...args) => window.__calls.push([name, ...args]);
  const models = ["gemini-3.5-flash-lite", "gemini-flash-lite-latest"];
  let hasKey = false;
  let history = [];
  window.SantoBridge = {
    status: () => JSON.stringify({ ok: true, state: {
      hasKey: hasKey, model: models[0], muted: false, models: models, standalone: true
    }}),
    history: () => JSON.stringify(history),
    setKey: value => {
      rec("setKey", value);
      hasKey = !!String(value || "").trim();
      return JSON.stringify({ ok: true, hasKey: hasKey, error: "" });
    },
    clearKey: () => { rec("clearKey"); hasKey = false;
      return JSON.stringify({ ok: true, hasKey: false, error: "" }); },
    selectModel: value => { rec("selectModel", value);
      return JSON.stringify({ ok: true, model: value, error: "" }); },
    setMuted: value => { rec("setMuted", value);
      return JSON.stringify({ ok: true, muted: value, error: "" }); },
    clearHistory: () => { rec("clearHistory"); history = [];
      return JSON.stringify({ ok: true, error: "" }); },
    sendPrompt: (text, id) => {
      rec("sendPrompt", text);
      history.push({ role: "user", text: text, ts: Date.now() });
      setTimeout(() => {
        let answer = "Hello from standalone.";
        if (/^review/i.test(text)) {
          answer = JSON.stringify({ santo_panel: {
            kind: "review", title: "Test review", summary: "All clear.",
            findings: [{ title: "One note", detail: "Local panel works.", severity: "caution" }]
          }});
        } else if (/^quiz/i.test(text)) {
          answer = JSON.stringify({ santo_panel: {
            kind: "quiz", title: "Test quiz", questions: [{
              question: "Is this standalone?", options: ["Yes", "No"],
              answer: "Yes", note: "No desktop is involved."
            }]
          }});
        }
        history.push({ role: "assistant", text: answer, ts: Date.now() });
        window.__santoNativeResult(id, JSON.stringify({ ok: true, text: answer, error: "" }));
      }, 20);
    },
    speak: text => rec("speak", text),
    startVoice: () => rec("startVoice"),
    stopVoice: () => rec("stopVoice"),
    openRemote: () => rec("openRemote")
  };
})();
"""

TEST_KEY = "TEST_KEY_SHOULD_NOT_APPEAR_IN_DOM"


def browser_check():
    with tempfile.TemporaryDirectory(prefix="santo-standalone-") as tmp:
        root = Path(tmp) / "standalone"
        root.mkdir(parents=True)
        for source in ASSETS.iterdir():
            if source.is_file():
                shutil.copy2(source, root / source.name)
        shared = root / "shared"
        shared.mkdir()
        for name in ("avatar-mesh.js", "avatar.js", "icon-192.png", "icon-512.png"):
            shutil.copy2(MOBILE / name, shared / name)

        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True, executable_path=p.chromium.executable_path)
            context = browser.new_context(viewport={"width": 390, "height": 844},
                                          device_scale_factor=2, is_mobile=True,
                                          has_touch=True)
            context.add_init_script(FAKE_BRIDGE)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto((root / "index.html").as_uri())

            check(page.locator("#st").inner_text() == "ADD KEY",
                  "no-key standalone state is shown honestly")
            check(page.locator("#settings").is_visible(),
                  "no-key state opens BYOK settings")
            check("No desktop is needed" in page.locator("#feed").inner_text(),
                  "standalone shell says no desktop is needed")

            page.fill("#key", TEST_KEY)
            page.click("#save-key")
            check(page.evaluate("window.__calls.some(c => c[0] === 'setKey')"),
                  "entered key is sent to native storage only")
            check(page.locator("#st").inner_text() == "LOCAL",
                  "key state switches to local")
            check(not page.locator("#settings").is_visible(),
                  "settings closes after saving a key")
            check(TEST_KEY not in page.content(),
                  "the API key is never rendered into the DOM")

            page.fill("#inp", "hello there")
            page.click("#send")
            page.wait_for_function(
                "document.getElementById('feed').innerText.includes('Hello from standalone.')",
                timeout=5000)
            check("hello there" in page.locator("#feed").inner_text(),
                  "user message appears in local history view")
            check(page.evaluate("window.__calls.some(c => c[0] === 'sendPrompt')"),
                  "prompt is routed through the native bridge")
            check(page.evaluate("window.__calls.some(c => c[0] === 'speak')"),
                  "reply is offered to phone-local speech")
            check(page.locator("#feed .msg").filter(
                has_text="Hello from standalone.").count() == 1,
                "the reply is shown once, not duplicated by a history reload")
            check(page.evaluate("JSON.parse(window.SantoBridge.history()).length") == 2,
                  "both turns are saved to local native history")

            page.wait_for_function(
                "window.SantoAvatar && window.SantoAvatar.ready && window.SantoAvatar._painted() > 0",
                timeout=5000)
            check(True, "shared 3-D avatar paints in standalone mode")

            page.fill("#inp", "review this")
            page.click("#send")
            page.wait_for_function("!document.getElementById('panel').hidden", timeout=5000)
            check("Test review" in page.locator("#panel-body").inner_text(),
                  "structured review panel renders")
            check("Local panel works." in page.locator("#panel-body").inner_text(),
                  "review findings render")

            page.click("#panel-close")
            page.fill("#inp", "quiz me")
            page.click("#send")
            page.wait_for_function("!document.getElementById('panel').hidden", timeout=5000)
            check(page.locator("#panel-body .opt").count() == 2,
                  "quiz options render in the panel")
            page.locator("#panel-body .opt").first.click()
            page.wait_for_function(
                "document.getElementById('feed').innerText.includes('Yes')", timeout=5000)
            check(True, "quiz answers return to the conversation")

            page.click("#settings-btn")
            page.click("#clear-history")
            check(page.evaluate("window.__calls.some(c => c[0] === 'clearHistory')"),
                  "clear chat is a local native action")
            page.click("#remote-btn")
            check(page.evaluate("window.__calls.some(c => c[0] === 'openRemote')"),
                  "desktop remote remains available as a separate mode")
            check(not errors, f"no browser errors: {errors}")

            browser.close()


if __name__ == "__main__":
    source_checks()
    browser_check()
    print("ALL_OK")
