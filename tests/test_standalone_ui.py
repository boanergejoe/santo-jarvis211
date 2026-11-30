"""Browser and source checks for the bundled standalone APK shell.

Standalone mode must not need a desktop URL, and the API key must never reach
JavaScript. This test loads the exact APK asset shell in Chromium with a fake
native bridge, then exercises no-key state, live key validation, BYOK save,
chat, phone permissions, on-screen confirmations, tool results, avatar and
structured panels. No network or real key is involved.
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
HOLOGRAM_ASSETS = (
    "jarvis_core_cyan.png", "jarvis_core_gold.png", "jarvis_male_hologram.png",
    "jarvis_male_hologram_gold.png", "jarvis_male_hologram_purple.png",
)
HOLO_STYLES = ("suit", "arc", "hub")
MOBILE = ROOT / "mobile"
KOTLIN = ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "santo" / "remote"
MANIFEST = ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml"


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
    manifest = MANIFEST.read_text(encoding="utf-8")
    tools = (KOTLIN / "standalone" / "PhoneTools.kt").read_text(encoding="utf-8")
    client = (KOTLIN / "standalone" / "GeminiClient.kt").read_text(encoding="utf-8")
    bridge = (KOTLIN / "standalone" / "SantoBridge.kt").read_text(encoding="utf-8")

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
    check("return key" not in kotlin.lower() and "getKey" not in bridge,
          "native bridge never returns the stored key")
    check("copyStandaloneAssets" in gradle and "avatar-mesh.js" in gradle,
          "Gradle bundles the shared avatar assets into the APK")
    check("assets.srcDirs += [generatedStandaloneAssets]" in gradle,
          "Gradle keeps the bundled standalone asset tree, hologram art included")
    for name in HOLOGRAM_ASSETS:
        check((ASSETS / "hologram" / name).is_file(),
              f"hologram art {name} ships in standalone assets")
    check(all(f'id="standalone-holo-{style}"' in html for style in HOLO_STYLES)
          and ">HOLOGRAM<" in html,
          "settings expose three compact hologram style buttons")
    check("santo_hologram_style" in js and "setStyle(" in js,
          "hologram choice is persisted and applied to the shared avatar")

    for permission in ("SEND_SMS", "CALL_PHONE", "CAMERA", "VIBRATE",
                       "CHANGE_WIFI_STATE", "WRITE_SETTINGS",
                       "ACCESS_NOTIFICATION_POLICY", "POST_NOTIFICATIONS"):
        check(f'android.permission.{permission}' in manifest,
              f"manifest declares {permission}")
    check("<queries>" in manifest, "manifest can find launchable apps")
    check("fun descriptors" in tools and "checkSelfPermission" in tools,
          "phone tools publish declarations and check Android permissions")
    check("SmsManager" in tools and "CameraManager" in tools and "WifiManager" in tools,
          "phone tools drive real Android APIs")
    check("ACTION_MANAGE_WRITE_SETTINGS" in tools and "ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS" in tools,
          "special permissions open Android settings instead of being bypassed")
    check("safeFile" in tools, "file tools are sandboxed to the app folder")
    tool_names = re.findall(r'Tool\("([^"]+)"', tools)
    check(len(tool_names) == 34 and len(set(tool_names)) == 34,
          "all 34 native tools are declared exactly once")
    check("android.permission.MANAGE_EXTERNAL_STORAGE" in manifest
          and "android.permission.READ_EXTERNAL_STORAGE" in manifest
          and 'android:requestLegacyExternalStorage="true"' in manifest,
          "manifest declares opt-in shared-storage access for legacy and modern Android")
    check("Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION" in tools
          and "Environment.isExternalStorageManager()" in tools
          and '"all_files" to PermissionSpec' in tools,
          "All files access is a user-opened Android setting, not a silent grant")
    provider_paths = (ROOT / "android" / "app" / "src" / "main" / "res" /
                      "xml" / "provider_paths.xml").read_text(encoding="utf-8")
    check('android:name="androidx.core.content.FileProvider"' in manifest
          and "@xml/provider_paths" in manifest
          and '<external-path name="shared" path="." />' in provider_paths,
          "open_file shares only user files under external storage")
    check('"play_youtube"' in tools and "resolveYoutubeId" in tools
          and "watch?v=$videoId" in tools and "play_youtube" in client
          and "including the singer" in client,
          "named YouTube requests use a native search-then-play tool")
    check('"find_files"' in tools and '"open_file"' in tools
          and "FileProvider.getUriForFile" in tools and "canonicalFile" in tools
          and "startsWith(root.path + File.separator)" in tools,
          "shared-storage tools can find and open files inside a verified root")
    res = ROOT / "android" / "app" / "src" / "main" / "res"
    foreground = (res / "drawable" / "ic_launcher_foreground.xml").read_text(encoding="utf-8")
    background = (res / "drawable" / "ic_launcher_background.xml").read_text(encoding="utf-8")
    legacy_icon = (res / "mipmap-anydpi" / "ic_launcher.xml").read_text(encoding="utf-8")
    adaptive_icon = (res / "mipmap-anydpi-v26" / "ic_launcher.xml").read_text(encoding="utf-8")
    round_icon = (res / "mipmap-anydpi-v26" / "ic_launcher_round.xml").read_text(encoding="utf-8")
    check("#22D3EE" in foreground and "#A5F3FC" in foreground
          and "#075985" in foreground and "@color/ic_launcher_background" in background
          and "#22D3EE" in legacy_icon and "@drawable/ic_launcher_foreground" in adaptive_icon
          and "@drawable/ic_launcher_foreground" in round_icon
          and 'android:roundIcon="@mipmap/ic_launcher_round"' in manifest,
          "the refined cyan identity ships as legacy, adaptive and round launcher art")
    check("functionDeclarations" in client and "functionResponse" in client,
          "Gemini client performs native tool calling")
    check("fun validate" in client and "checkKey" in kotlin,
          "a key is checked live before it is accepted")
    check("Call a tool" in client, "the model is told to use phone tools")
    check("__santoToolConfirm" in js and "resolveConfirmation" in js,
          "irreversible phone actions ask for on-screen approval")
    wifi_tool = re.search(r'Tool\("set_wifi".*?label = "Wi-Fi"\)', tools, re.S)
    check(wifi_tool is not None and "confirm = true" in wifi_tool.group(0),
          "Wi-Fi changes are marked as requiring on-screen approval")
    check('if (name == "set_wifi")' in tools and 'action == "on" || action == "off"' in tools,
          "reading Wi-Fi state stays read-only and needs no approval")
    check("needsConfirmation(name, args)" in bridge,
          "the native gate sees tool arguments before deciding to ask")
    keystore = (KOTLIN / "standalone" / "SecureKeyStore.kt").read_text(encoding="utf-8")
    check("listModels" in client and "fun validate(model: String): Validation" in client,
          "key validation is live and chooses a model the key can actually use")
    check("repository.saveKey(key)" in bridge and "repository.selectModel(validation.model)" in bridge,
          "a verified key is saved natively before the UI round trip")
    check("lastError" in keystore and "repository.keyError()" in bridge,
          "Keystore failures are reported instead of silently swallowed")
    load_body = re.search(r"fun loadSecret\(\): String\? \{(.*?)\n    \}",
                          keystore, re.S)
    check(load_body is not None and "clearSecret()" not in load_body.group(1),
          "a temporarily unreadable key is not wiped from storage")
    check(".commit()" in keystore and "val previous = Stored(" in keystore,
          "key writes are durable and a failed save keeps the old key")
    check("scratch.fill(0)" in keystore and "keyBytes.fill(0)" in keystore,
          "temporary AES keys are wiped on both success and failure")
    encrypt_body = re.search(
        r"private fun encrypt\(secret: String, scratch: ByteArray\): Stored \{(.*?)\n    \}",
        keystore, re.S)
    check(encrypt_body is not None and all(
        token in encrypt_body.group(1)
        for token in ("rsaEntry()", "keystoreAesKey()", "SCHEME_SOFTWARE_AES", "doFinal(plain)")),
        "key storage steps down through RSA, Keystore AES and device-local AES")
    check("usesSoftwareFallback()" in bridge and "no RSA" in bridge,
          "a phone needing the weaker storage tier is told about it")
    check("validatedKey.isNotEmpty() && key == validatedKey" in bridge,
          "setKey cannot bypass the live key check")
    clear_body = re.search(r"fun clearKey\(\): String \{(.*?)\n    \}", bridge, re.S)
    check(clear_body is not None and "validatedKey = \"\"" in clear_body.group(1),
          "clearing a key also forgets the verified value in memory")
    check("private fun redact(" in bridge and "safeError(e, key)" in bridge,
          "errors shown to the user never carry the key itself")
    check("No reply from the key check" in js,
          "a missing native result cannot leave the panel stuck on CHECKING KEY")
    check("val verified: Boolean = true" in client and "verified = false" in client,
          "a reachable key is saved even when the model check is inconclusive")
    check("isUsableExtra" in client and "ordered.take(6)" in client,
          "validation reaches newer models while answers stay time-bounded")
    check("safeModel" in (KOTLIN / "standalone" / "StandaloneRepository.kt").read_text(encoding="utf-8"),
          "live-chosen model names are stored behind a strict URL-safe check")
    check("put(\"verified\", validation.verified)" in bridge
          and "result.verified === false" in js,
          "the UI says plainly when a saved key was not confirmed")
    check("isSafeModel(model)" in client,
          "a live-discovered model is used for answers, not merely stored")
    check("fun saveKeyNow(value: String): String" in bridge,
          "a native save path works without waiting for a live key check")
    save_now = re.search(r"fun saveKeyNow\(value: String\): String \{(.*?)\n    \}", bridge, re.S)
    check(save_now is not None and "repository.saveKey(key)" in save_now.group(1)
          and "validatedKey = key" in save_now.group(1),
          "auto-save stores through the native repository and marks the key usable")
    check("function looksLikeKey" in js and "keyTimer = setTimeout(autoSaveKey, 700)" in js,
          "a complete key is saved as soon as it is entered")
    check('id="key-note"' in html and "function setKeyNote" in js,
          "key problems stay visible next to the field")
    fail_body = re.search(r"if \(!result \|\| !result\.ok\) \{(.*?)\n        \}", js, re.S)
    check(fail_body is not None and "setKeyNote(" in fail_body.group(1)
          and "$('key').value = ''" not in fail_body.group(1),
          "a failed key check keeps the entered key and shows why")

    # Screen access and background operation are consent-based and visible.
    screen_service = (KOTLIN / "standalone" / "SantoScreenService.kt").read_text(encoding="utf-8")
    task_service = (KOTLIN / "standalone" / "SantoTaskService.kt").read_text(encoding="utf-8")
    activity = (KOTLIN / "standalone" / "StandaloneActivity.kt").read_text(encoding="utf-8")
    check("AccessibilityService" in screen_service and "canRetrieveWindowContent" in
          (ROOT / "android" / "app" / "src" / "main" / "res" / "xml" / "santo_accessibility.xml").read_text(encoding="utf-8"),
          "screen reading is a user-enabled Android accessibility service")
    check("startForeground" in task_service and "STOP_FOREGROUND_REMOVE" in task_service,
          "background tasks show a foreground notification and remove it on stop")
    check("android.permission.FOREGROUND_SERVICE_DATA_SYNC" in manifest
          and "android:foregroundServiceType=\"dataSync\"" in manifest,
          "manifest declares the typed foreground service")
    check("BIND_ACCESSIBILITY_SERVICE" in manifest
          and "android.accessibilityservice.AccessibilityService" in manifest,
          "only Android can bind the screen-reading service")
    check("Settings.ACTION_ACCESSIBILITY_SETTINGS" in tools
          and "Settings.ACTION_APP_NOTIFICATION_SETTINGS" in tools,
          "screen access and background switches open Android settings")
    check("\"read_screen\"" in tools and "special = listOf(\"screen\")" in tools
          and "if (!granted(\"screen\"))" in tools,
          "screen reading is task-scoped and stops when permission is off")
    check("node.isPassword" in screen_service and "owner == packageName" in screen_service
          and "snapshot.packageName == app.packageName" in tools,
          "screen snapshots exclude password fields and the app's own key settings")
    check("SantoTaskService.start(app)" in bridge and "SantoTaskService.stop(app)" in bridge,
          "the background indicator follows a task from start to finish")
    check("inForeground" in activity and "Approval.UNAVAILABLE" in bridge,
          "approval is never granted by a dialog the user cannot see")
    check("Screen access" in html and "visible notification" in html,
          "settings disclose screen reading and the background indicator")

    # Calls, research, work explanations and optional offline model must be real.
    web = (KOTLIN / "standalone" / "WebTools.kt").read_text(encoding="utf-8")
    local = (KOTLIN / "standalone" / "LocalModelClient.kt").read_text(encoding="utf-8")
    repository = (KOTLIN / "standalone" / "StandaloneRepository.kt").read_text(encoding="utf-8")
    check('"open_chat"' in tools and '"call_in_app"' in tools
          and '"click_call_button"' in tools and '"dial_number"' in tools,
          "native tools cover dialler, chat handoff and visible call-button taps")
    check("ACTION_DIAL" in tools and "wa.me" in tools and "t.me" in tools
          and "m.me" in tools and "https://meet.google.com" in tools,
          "calls use real public intents for phone, chat and meeting links")
    check("ACTION_CLICK" in screen_service and "BLOCKED" in screen_service
          and "end call" in screen_service,
          "accessibility tapping is allow-listed and refuses hang-up buttons")
    check("EXTRA_PREFER_OFFLINE" in (KOTLIN / "standalone" / "StandaloneVoice.kt").read_text(encoding="utf-8"),
          "speech recognition asks for an on-device engine first")
    check("Chat no universal" not in tools and "no universal Android" in tools,
          "the tool descriptions are honest about Android's call boundary")
    check('"web_search"' in tools and '"fetch_page"' in tools
          and '"research_topic"' in tools and "HttpURLConnection" in web
          and "isSiteLocalAddress" in web and "safeUrl" in web,
          "research tools fetch the public web behind an address guard")
    check("v1/chat/completions" in local and '"choices"' in local
          and "fun localReady()" in repository and '"workLog"' in repository,
          "local OpenAI-compatible models and a persistent work log are available")
    net_config = (ROOT / "android" / "app" / "src" / "main" / "res" / "xml"
                  / "network_security_config.xml").read_text(encoding="utf-8")
    url_rules = (KOTLIN / "UrlRules.kt").read_text(encoding="utf-8")
    check('cleartextTrafficPermitted="true"' in net_config
          and "isDebugLocalhost" in url_rules and "HTTPS is required" in url_rules,
          "plain HTTP is available to native local tools, not to the remote WebView")
    check('id="work-list"' in html and 'id="research-run"' in html
          and 'id="call-voice"' in html and 'id="prefer-local"' in html,
          "console and settings expose calls, research, work log and local model")
    check("consoleClearWorkLog" in js and "consoleResearch" in js
          and "setLocalEndpoint" in js and "setOfflineSpeech" in js,
          "the standalone shell wires every new capability to the native bridge")

    # Daily console assignments must really run on the phone, not just display.
    scheduler = (KOTLIN / "standalone" / "DailyTaskScheduler.kt").read_text(encoding="utf-8")
    receiver = (KOTLIN / "standalone" / "DailyTaskReceiver.kt").read_text(encoding="utf-8")
    check("AlarmManager" in scheduler and "setAndAllowWhileIdle" in scheduler
          and "Calendar.DAY_OF_YEAR" in scheduler,
          "daily assignments are scheduled at their chosen local time")
    check("hour !in 0..23 || minute !in 0..59" in scheduler
          and "DailyTaskScheduler.normalise" in bridge,
          "impossible times are rejected before an alarm is set")
    check("reschedule(app)" in bridge and "DailyTaskScheduler.reschedule" in
          (KOTLIN / "standalone" / "StandaloneActivity.kt").read_text(encoding="utf-8"),
          "add, toggle and delete rebuild the alarm schedule")
    check("updateDailyTask(id, true, true)" in receiver
          and "repository.append(\"user\"" in receiver,
          "a fired task is recorded in local history and counted")
    check("GeminiClient(key).generate" in receiver and "Could not run" in receiver,
          "a fired task runs the model when a key exists and reports failures")
    check("RECEIVE_BOOT_COMPLETED" in manifest
          and ".standalone.DailyTaskReceiver" in manifest
          and "BOOT_COMPLETED" in manifest,
          "daily alarms are restored after a phone restart")
    check(re.search(r'<uses-permission\s+android:name="android\.permission\.SCHEDULE_EXACT_ALARM"',
                    manifest) is None,
          "no exact-alarm permission is demanded from the user")
    check("repository.setAirGestureEnabled(armed)" in bridge
          and "repository.airGestureEnabled()" in bridge
          and "put(\"enabled\", air.isArmed())" in bridge,
          "gesture arm state is persisted and reported from the live sensor")
    check("no media key sent" in bridge and "gestureCount.incrementAndGet()" in bridge,
          "a gesture test reports an event without changing a real track")


FAKE_BRIDGE = r"""
(() => {
  window.__calls = [];
  const rec = (name, ...args) => window.__calls.push([name, ...args]);
  const models = ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-2.5-flash"];
  let hasKey = false;
  let history = [];
  let tasks = [];
  let notes = [];
  let work = [{ id: "w1", title: "Tool · web_search", detail: "Search the web",
    status: "done", steps: ["query: circuits"], result: "Found 3 results",
    created: Date.now() }];
  let armed = false;
  let gestureCount = 0;
  let nativeSeq = 0;
  const perms = {
    sms: { label: "Send text messages", granted: false, special: false },
    call: { label: "Make phone calls", granted: false, special: false },
    camera: { label: "Camera and flashlight", granted: false, special: false },
    all_files: { label: "All files on this phone (shared storage)", granted: false, special: true },
    brightness: { label: "Change brightness", granted: false, special: true }
  };
  window.SantoBridge = {
    status: () => JSON.stringify({ ok: true, state: {
      hasKey: hasKey, model: models[0], muted: false, models: models,
      permissions: perms, toolCount: 34, standalone: true,
      local: { endpoint: "", model: "", prefer: false, ready: false }, offlineSpeech: true
    }}),
    history: () => JSON.stringify(history),
    checkKey: (value, id) => {
      rec("checkKey", value);
      const raw = String(value || "");
      const unverified = raw.indexOf("SAVED_UNVERIFIED_") === 0;
      const valid = raw.indexOf("VALID_KEY") === 0 || unverified;
      setTimeout(() => window.__santoNativeResult(id, JSON.stringify({
        ok: valid, valid: valid, hasKey: valid, model: "gemini-2.5-flash",
        verified: !unverified,
        note: unverified ? "Key stored, but Gemini could not confirm it just now." : "",
        error: valid ? "" : "Gemini rejected this API key."
      })), 15);
    },
    setKey: value => {
      rec("setKey", value);
      hasKey = !!String(value || "").trim();
      return JSON.stringify({ ok: true, hasKey: hasKey, error: "" });
    },
    saveKeyNow: value => {
      rec("saveKeyNow", value);
      hasKey = !!String(value || "").trim();
      return JSON.stringify({ ok: hasKey, hasKey: hasKey,
        error: hasKey ? "" : "Paste a Gemini API key first." });
    },
    clearKey: () => { rec("clearKey"); hasKey = false;
      return JSON.stringify({ ok: true, hasKey: false, error: "" }); },
    selectModel: value => { rec("selectModel", value);
      return JSON.stringify({ ok: true, model: value, error: "" }); },
    setMuted: value => { rec("setMuted", value);
      return JSON.stringify({ ok: true, muted: value, error: "" }); },
    clearHistory: () => { rec("clearHistory"); history = [];
      return JSON.stringify({ ok: true, error: "" }); },
    consoleState: () => {
      rec("consoleState");
      return JSON.stringify({ dailyTasks: tasks, notes: notes, workLog: work,
        local: { endpoint: "http://192.168.1.10:11434", model: "llama3.2",
          prefer: true, ready: true }, offlineSpeech: true,
        airGestures: { enabled: armed, supported: true, count: gestureCount } });
    },
    consoleAddTask: (goal, time) => {
      rec("consoleAddTask", goal, time);
      const clean = String(time || "").trim();
      if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(clean))
        return JSON.stringify({ ok: false, error: "Choose a time like 08:30." });
      const task = { id: "t" + (++nativeSeq), goal: String(goal || "").trim(),
        time: clean, enabled: true, runs: 0 };
      tasks.push(task);
      return JSON.stringify({ ok: true, task: task, error: "" });
    },
    consoleToggleTask: (id, enabled) => {
      rec("consoleToggleTask", id, enabled);
      const task = tasks.filter(t => t.id === id)[0];
      if (!task) return JSON.stringify({ ok: false, error: "No such task." });
      task.enabled = !!enabled;
      return JSON.stringify({ ok: true, error: "" });
    },
    consoleDeleteTask: id => {
      rec("consoleDeleteTask", id);
      const before = tasks.length;
      tasks = tasks.filter(t => t.id !== id);
      return JSON.stringify({ ok: tasks.length !== before, error: "" });
    },
    consoleAddNote: (title, text) => {
      rec("consoleAddNote", title, text);
      const note = { id: "n" + (++nativeSeq), title: String(title || "").trim(),
        text: String(text || "").trim() };
      if (!note.title && !note.text)
        return JSON.stringify({ ok: false, error: "Write a note first." });
      notes.push(note);
      return JSON.stringify({ ok: true, note: note, error: "" });
    },
    consoleDeleteNote: id => {
      rec("consoleDeleteNote", id);
      const before = notes.length;
      notes = notes.filter(n => n.id !== id);
      return JSON.stringify({ ok: notes.length !== before, error: "" });
    },
    consoleWorkLog: () => JSON.stringify(work),
    consoleClearWorkLog: () => { rec("consoleClearWorkLog"); work = [];
      return JSON.stringify({ ok: true }); },
    consoleDial: (number, app) => { rec("consoleDial", number, app);
      return JSON.stringify({ ok: true, text: "Opened dialler for " + number }); },
    consoleOpenChat: (app, recipient) => { rec("consoleOpenChat", app, recipient);
      return JSON.stringify({ ok: true, text: "Opened " + app + " chat" }); },
    consoleCall: (app, recipient, mode) => { rec("consoleCall", app, recipient, mode);
      return JSON.stringify({ ok: false, text: "Screen access is off in this browser test." }); },
    consoleSearch: query => { rec("consoleSearch", query);
      return JSON.stringify({ ok: true, text: "Found results for " + query }); },
    consoleFetch: url => { rec("consoleFetch", url);
      return JSON.stringify({ ok: true, text: "Read " + url }); },
    consoleResearch: topic => { rec("consoleResearch", topic);
      return JSON.stringify({ ok: true, text: "Research brief: " + topic }); },
    setLocalEndpoint: value => { rec("setLocalEndpoint", value);
      return JSON.stringify({ ok: true, endpoint: value }); },
    setLocalModel: value => { rec("setLocalModel", value);
      return JSON.stringify({ ok: true, model: value }); },
    setPreferLocal: value => { rec("setPreferLocal", value);
      return JSON.stringify({ ok: true, prefer: value }); },
    checkLocalModel: () => { rec("checkLocalModel");
      return JSON.stringify({ ok: false, text: "No local server in this browser test." }); },
    setOfflineSpeech: value => { rec("setOfflineSpeech", value);
      return JSON.stringify({ ok: true, offline: value }); },
    airGesture: action => {
      rec("airGesture", action);
      const what = String(action || "").trim().toLowerCase();
      if (what === "start" || what === "arm") armed = true;
      else if (what === "stop" || what === "disarm") armed = false;
      else if (what === "test") setTimeout(() => window.__santoAirGesture &&
        window.__santoAirGesture(JSON.stringify({ gesture: "wave", durationMs: 0,
          action: "Test pattern — no media key sent", count: ++gestureCount })), 15);
      return JSON.stringify({ ok: true, armed: armed, supported: true,
        count: gestureCount, error: "" });
    },
    permissions: () => JSON.stringify(perms),
    requestPermission: key => {
      rec("requestPermission", key);
      if (perms[key]) perms[key].granted = true;
      setTimeout(() => window.__santoPermissions && window.__santoPermissions(
        JSON.stringify({ events: [{ key: key, granted: true }] })), 15);
    },
    resolveConfirmation: (id, allow) => rec("resolveConfirmation", id, allow),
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

TEST_KEY = "VALID_KEY_SHOULD_NOT_APPEAR_IN_DOM"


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
        hologram = root / "hologram"
        hologram.mkdir()
        for name in HOLOGRAM_ASSETS:
            shutil.copy2(ASSETS / "hologram" / name, hologram / name)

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

            # The phone shell's quick controls must stay icons on one header
            # row from 320px upward, including the 360px breakpoint where
            # macOS/Linux font metrics used to push the cluster off screen.
            header_probe = """() => {
              const hdr = document.querySelector('header').getBoundingClientRect();
              const ids = ['mute', 'console-btn', 'settings-btn'];
              const rows = ids.map(id => {
                const el = document.getElementById(id);
                const box = el.getBoundingClientRect();
                return { id: id, box: box,
                         icon: el.textContent.trim().length <= 2 };
              });
              const tops = rows.map(r => r.box.top);
              return {
                ok: hdr.height <= 72 && hdr.right <= window.innerWidth + 1
                    && rows.every(r => r.icon && r.box.width >= 40
                        && r.box.height >= 40 && r.box.right <= window.innerWidth + 1)
                    && Math.max(...tops) - Math.min(...tops) <= 2,
                height: Math.round(hdr.height),
                inner: window.innerWidth,
              };
            }"""
            for width, height in ((320, 640), (359, 740), (360, 740),
                                  (375, 812), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                metrics = page.evaluate(header_probe)
                check(metrics["ok"],
                      f"standalone header icons fit {width}x{height}: {metrics}")
            page.set_viewport_size({"width": 390, "height": 844})

            check(page.locator("#st").inner_text() == "ADD KEY",
                  "no-key standalone state is shown honestly")
            check(page.locator("#settings").is_visible(),
                  "no-key state opens BYOK settings")
            check("No desktop is needed" in page.locator("#feed").inner_text(),
                  "standalone shell says no desktop is needed")
            check(page.locator("#permissions .perm").count() == 5,
                  "phone permissions are listed in settings")
            check("All files on this phone" in page.locator("#permissions").inner_text(),
                  "shared-storage access is disclosed in Phone access")
            check(page.locator("#settings label").filter(has_text="HOLOGRAM").count() == 1,
                  "hologram label sits inside the standalone settings dialog")
            for style in HOLO_STYLES:
                check(page.locator(f"#standalone-holo-{style}").count() == 1,
                      f"hologram style button {style} exists")
            page.click("#standalone-holo-arc")
            check(page.evaluate("localStorage.getItem('santo_hologram_style')") == "arc",
                  "hologram choice is stored locally without the native bridge")
            page.reload()
            check(page.locator("#standalone-holo-arc").get_attribute("aria-pressed") == "true",
                  "saved hologram style is active on startup")
            page.evaluate("""() => {
              window.__holoStyles = [];
              const avatar = window.SantoAvatar || (window.SantoAvatar = {});
              avatar.setStyle = style => window.__holoStyles.push(style);
            }""")
            for style in HOLO_STYLES:
                page.click(f"#standalone-holo-{style}")
                check(page.locator(f"#standalone-holo-{style}").get_attribute("aria-pressed") == "true",
                      f"clicking {style} marks its button active")
            check(page.evaluate("window.__holoStyles.join(',')") == "suit,arc,hub",
                  "each hologram style is handed to the shared avatar")
            check(page.locator("#settings").is_visible(),
                  "settings stay open while hologram style is changed")
            check(page.locator("#local-endpoint").count() == 1
                  and page.locator("#local-model").count() == 1
                  and page.locator("#prefer-local").count() == 1,
                  "settings expose an optional local model server")
            check(page.locator("#offline-speech").is_checked(),
                  "offline speech is preferred by default")
            page.fill("#local-endpoint", "http://192.168.1.10:11434")
            page.fill("#local-model", "llama3.2")
            page.check("#prefer-local")
            page.click("#local-save")
            check(page.evaluate("window.__calls.some(c => c[0] === 'setLocalEndpoint' && "
                                "c[1] === 'http://192.168.1.10:11434')"),
                  "local model address is stored through the native bridge")
            page.click("#local-check")
            check("No local server" in page.locator("#local-note").inner_text(),
                  "a local model check reports failure instead of pretending success")

            # A rejected key stays visible with the reason; the field is never
            # silently cleared and a placeholder is never stored.
            page.fill("#key", "BAD_KEY")
            page.click("#save-key")
            page.wait_for_function(
                "document.getElementById('key-note').textContent.length > 0", timeout=5000)
            check(page.locator("#key").input_value() == "BAD_KEY",
                  "a rejected key stays in the field instead of vanishing")
            check("Gemini rejected this API key." in page.locator("#key-note").inner_text(),
                  "the rejection reason stays on screen next to the field")
            check(page.locator("#st").inner_text() == "ADD KEY",
                  "a rejected key leaves the assistant not ready")
            check(page.locator("#settings").is_visible(),
                  "a rejected key keeps settings open")
            check(page.evaluate("window.__calls.some(c => c[0] === 'checkKey' && c[1] === 'BAD_KEY')"),
                  "entered key is checked with the native bridge")
            check(not page.evaluate("window.__calls.some(c => c[0] === 'saveKeyNow')"),
                  "a non-Gemini value is never auto-stored")

            # A complete Gemini key is stored by the phone as soon as it is
            # entered, with no second tap and no successful live check.
            auto_key = "AIzaSyD" + "1234567890abcdef" * 3
            page.fill("#key", auto_key)
            page.wait_for_function(
                "window.__calls.some(c => c[0] === 'saveKeyNow')", timeout=5000)
            check(page.evaluate("(k) => window.__calls.some(c => c[0] === 'saveKeyNow' "
                                "&& c[1] === k)", auto_key),
                  "a pasted Gemini key is saved natively without pressing SAVE KEY")
            check(page.locator("#st").inner_text() == "LOCAL",
                  "auto-saved key makes the assistant ready at once")
            check(not page.locator("#settings").is_visible(),
                  "settings close after a key is auto-saved")
            check("saved on this phone" in page.locator("#key-note").inner_text().lower(),
                  "auto-save explains that the key is on this phone")
            check(auto_key not in page.content(),
                  "the auto-saved key is not rendered into the DOM")

            # Continue with a live-validated key for the rest of the session.
            page.click("#settings-btn")
            page.fill("#key", TEST_KEY)
            page.click("#save-key")
            page.wait_for_function(
                "!document.getElementById('settings').classList.contains('show') "
                "&& document.getElementById('st').textContent === 'LOCAL'", timeout=5000)
            check(page.evaluate("window.__calls.filter(c => c[0] === 'checkKey').length === 2"),
                  "a good key is validated live before it is saved")
            check(page.evaluate("window.__calls.some(c => c[0] === 'setKey')"),
                  "verified key is sent to native storage only")
            check(page.locator("#model").input_value() == "gemini-2.5-flash",
                  "the model chosen by live validation is used for the first command")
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

            page.evaluate("window.__santoTool(JSON.stringify({name:'set_volume', ok:true, "
                          "text:'Volume set to 40%.'}))")
            check("Did set volume: Volume set to 40%." in page.locator("#feed").inner_text(),
                  "tool results appear in the conversation")

            page.click("#console-btn")
            page.fill("#call-app", "whatsapp")
            page.fill("#call-recipient", "+250788000000")
            page.click("#call-open")
            check(page.evaluate("window.__calls.some(c => c[0] === 'consoleOpenChat' && "
                                "c[1] === 'whatsapp')"),
                  "the console opens a real chat handoff")
            page.click("#call-voice")
            check(page.evaluate("window.__calls.some(c => c[0] === 'consoleCall' && c[3] === 'voice')"),
                  "voice-call button asks the native bridge to tap the visible call control")
            page.fill("#research-topic", "solar cells")
            page.click("#research-run")
            check("Research brief: solar cells" in page.locator("#research-result").inner_text(),
                  "research results are shown in the console")
            check(page.locator("#work-list .perm").count() >= 1,
                  "the console displays a work log with explanations")
            page.click("#work-clear")
            check(page.evaluate("window.__calls.some(c => c[0] === 'consoleClearWorkLog')"),
                  "work history can be cleared from the console")
            page.click("#console-close")

            page.evaluate("window.__santoToolConfirm(JSON.stringify({id:'c1', name:'send_sms', "
                          "title:'Send text message', detail:'Send to +1: hello'}))")
            check(page.locator("#confirm").is_visible(),
                  "irreversible actions show an on-screen approval dialog")
            check("Send to +1: hello" in page.locator("#confirm-detail").inner_text(),
                  "approval dialog shows what the assistant will do")
            page.click("#confirm-allow")
            check(page.evaluate("window.__calls.some(c => c[0] === 'resolveConfirmation' "
                                "&& c[1] === 'c1' && c[2] === true)"),
                  "Allow is returned to the native tool gate")
            page.evaluate("window.__santoToolConfirm(JSON.stringify({id:'c2', name:'make_call', "
                          "title:'Make phone call', detail:'Call +1'}))")
            page.click("#confirm-deny")
            check(page.evaluate("window.__calls.some(c => c[0] === 'resolveConfirmation' "
                                "&& c[1] === 'c2' && c[2] === false)"),
                  "Deny is returned to the native tool gate")

            page.evaluate("window.__santoToolConfirm(JSON.stringify({id:'c3', name:'set_wifi', "
                          "title:'Wi-Fi', detail:'Turn Wi-Fi off'}))")
            check(page.locator("#confirm").is_visible()
                  and "Turn Wi-Fi off" in page.locator("#confirm-detail").inner_text(),
                  "Wi-Fi changes show the on-screen approval dialog")
            page.click("#confirm-allow")
            check(page.evaluate("window.__calls.some(c => c[0] === 'resolveConfirmation' "
                                "&& c[1] === 'c3' && c[2] === true)"),
                  "Wi-Fi approval is returned to the native tool gate")

            page.click("#settings-btn")
            check(page.locator("#permissions .perm").count() == 5,
                  "permissions stay visible after chat starts")
            page.locator("#permissions button").filter(has_text="GRANT").first.click()
            page.wait_for_function(
                "document.querySelectorAll('#permissions .perm.on').length === 1", timeout=5000)
            check(page.evaluate("window.__calls.some(c => c[0] === 'requestPermission')"),
                  "granting a permission goes through Android")
            page.click("#close-settings")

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

            # ── standalone Stark Console ───────────────────────────────────────
            page.click("#close-settings")
            page.click("#console-btn")
            check(page.locator("#console").get_attribute("class") == "show",
                  "the standalone console drawer opens")
            page.fill("#task-goal", "Read the daily brief")
            page.fill("#task-time", "07:45")
            page.click("#task-add")
            page.wait_for_function(
                "document.getElementById('task-list').innerText.includes('07:45 daily')",
                timeout=5000)
            check(page.evaluate("window.__calls.some(c => c[0] === 'consoleAddTask' "
                                "&& c[1] === 'Read the daily brief' && c[2] === '07:45')"),
                  "a daily task is stored on the phone with its chosen local time")
            check("07:45 daily" in page.locator("#task-list").inner_text(),
                  "the assigned time is shown in the console")
            page.locator("#task-list button").filter(has_text="OFF").first.click()
            page.wait_for_function(
                "document.getElementById('task-list').innerText.includes('· off')",
                timeout=5000)
            check(True, "a daily task can be paused on the phone")

            page.fill("#note-title", "Wi-Fi")
            page.fill("#note-text", "Router is in the closet.")
            page.click("#note-add")
            page.wait_for_function(
                "document.getElementById('note-list').innerText.includes('Router is in')",
                timeout=5000)
            check(True, "console notes are saved through the native repository")

            page.click("#gesture-arm")
            page.wait_for_function(
                "document.getElementById('gesture-state').innerText.includes('armed')",
                timeout=5000)
            check(page.evaluate("window.__calls.some(c => c[0] === 'airGesture' "
                                "&& c[1] === 'start')"),
                  "arming proximity gestures goes through the native bridge")
            page.click("#gesture-test")
            page.wait_for_function(
                "document.getElementById('gesture-state').innerText.includes('Test pattern')",
                timeout=5000)
            check(True, "a gesture test reports an event on screen")
            page.click("#gesture-disarm")
            page.wait_for_function(
                "document.getElementById('gesture-state').innerText.includes('off')",
                timeout=5000)

            page.locator("#task-list button").filter(has_text="DELETE").first.click()
            page.wait_for_function(
                "document.getElementById('task-list').innerText.includes('No daily tasks')",
                timeout=5000)
            page.locator("#note-list button").filter(has_text="DELETE").first.click()
            page.wait_for_function(
                "document.getElementById('note-list').innerText.includes('No notes')",
                timeout=5000)
            check(True, "a saved task and note can be removed on the phone")
            page.click("#console-back")
            check(page.locator("#console").get_attribute("class") != "show",
                  "the console drawer closes")
            page.click("#settings-btn")

            # A reachable key whose live check is inconclusive must still be
            # stored, with an honest warning instead of a false "verified".
            page.fill("#key", "SAVED_UNVERIFIED_KEY")
            page.click("#save-key")
            page.wait_for_function(
                "!document.getElementById('settings').classList.contains('show') "
                "&& document.getElementById('st').textContent === 'LOCAL'", timeout=5000)
            check("could not confirm" in page.locator("#toast").inner_text(),
                  "an inconclusive check saves the key but says it was not confirmed")
            check(page.evaluate("window.__calls.some(c => c[0] === 'setKey' "
                                "&& c[1] === 'SAVED_UNVERIFIED_KEY')"),
                  "the inconclusive key reaches native storage")
            check(not errors, f"no browser errors: {errors}")

            browser.close()


if __name__ == "__main__":
    source_checks()
    browser_check()
    print("ALL_OK")
