"""Run every S.A.N.T.O mobile/dashboard check from one command.

    python tests/run_all.py

Run it with the project interpreter (the repo's `.venv`), not a bare system
Python: FastAPI, uvicorn and Playwright are project dependencies listed in
requirements.txt. If Chromium is missing, install it once with:

    python -m playwright install chromium

Browser checks cover the remote PWA (test_pwa_browser.py) and the APK's bundled
standalone shell (test_standalone_ui.py); both use Playwright Chromium.
Set SANTO_SKIP_BROWSER=1 to run only the Python-side checks on a machine where
Chromium cannot be installed (CI, offline box). Add --device to also run the
adb device harness when an Android phone or emulator is connected; add --wrapper
to run the WebView APK harness. Extra arguments (for example --adb PATH
--serial SERIAL --apk PATH) are passed to the selected device harness.
"""
import os
import pathlib
import py_compile
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
TESTS = pathlib.Path(__file__).resolve().parent

failed = []


def preflight():
    missing = []
    for module in ("fastapi", "uvicorn", "playwright", "cryptography", "telegram"):
        try:
            __import__(module)
        except Exception:
            missing.append(module)
    if missing:
        print("MISSING DEPENDENCIES:", ", ".join(missing))
        print("Install them with:  pip install -r requirements.txt")
        print("Then install the browser with:  python -m playwright install chromium")
        return False
    return True


def run(label, command):
    print("\n" + "=" * 72)
    print("RUN", label)
    print("=" * 72)
    result = subprocess.run(command, cwd=str(ROOT))
    if result.returncode != 0:
        failed.append(label)
        print("FAILED", label, "exit", result.returncode)


if not preflight():
    raise SystemExit(2)

# Syntax: every Python file, plus the two browser scripts.
files = [p for p in ROOT.rglob("*.py") if ".venv" not in p.parts]
try:
    for path in files:
        py_compile.compile(str(path), doraise=True)
    print(f"PASS py_compile {len(files)} files")
except Exception as exc:
    failed.append("py_compile")
    print("FAIL py_compile", exc)

node = shutil.which("node")
if node:
    for js in (ROOT / "mobile" / "core.js", ROOT / "mobile" / "sw.js",
               ROOT / "mobile" / "avatar.js",
               ROOT / "android" / "app" / "src" / "main" / "assets" /
               "standalone" / "standalone.js"):
        result = subprocess.run([node, "--check", str(js)], cwd=str(ROOT))
        if result.returncode != 0:
            failed.append(f"node --check {js.name}")
else:
    print("SKIP node --check (node not on PATH)")

for script in ("test_confirm_gate.py", "test_shell_routes.py",
               "test_phone_ws.py", "test_device_persistence.py",
               "test_device_management.py", "test_dashboard_public_url.py",
               "test_hud_audio_triage.py", "test_stark_plugins.py", "test_console.py", "test_worklog.py",
               "test_hand_gestures.py", "test_holo_gestures.py",
               "test_mcp_tools.py", "test_google_calendar.py",
               "test_second_brain.py", "test_voice_studio.py",
               "test_ollama_manager.py", "test_model_router.py",
               "test_hologram_ui.py", "test_engineering_ui.py", "test_memory_workflows.py",
                "test_access_policy.py", "test_event_automation.py",
                "test_whatsapp_safety.py", "test_screen_agent.py",
               "test_desktop_console.py",
               "test_reference_gaps.py", "test_hologram_portrait.py",
               "test_project_lab.py", "test_brand_assets.py",
                "test_guardian.py", "test_orchestrator.py",
                "test_memory_graph.py", "test_health.py",
                "test_computer_control.py", "test_personal_cloud.py",
                "test_research_lab.py", "test_dev_studio.py",
                "test_predictions.py",
                "test_digital_twin.py", "test_finance.py", "test_robotics.py",
                "test_spatial.py", "test_creative_studio.py", "test_devices.py",
                "test_extensions.py", "test_adaptive_models.py", "test_gods_eye.py",
               "test_gateway_phase1.py", "test_gateway_phase2.py",
               "test_gateway_phase3.py"):
    run(script, [sys.executable, str(TESTS / script)])

if os.environ.get("SANTO_SKIP_BROWSER") == "1":
    print("\nSKIP test_pwa_browser.py (SANTO_SKIP_BROWSER=1)")
    print("SKIP test_standalone_ui.py (SANTO_SKIP_BROWSER=1)")
else:
    run("test_pwa_browser.py", [sys.executable, str(TESTS / "test_pwa_browser.py")])
    run("test_standalone_ui.py", [sys.executable, str(TESTS / "test_standalone_ui.py")])

if "--device" in sys.argv:
    extra = [a for a in sys.argv[1:] if a != "--device"]
    run("android_device_check.py",
        [sys.executable, str(TESTS / "android_device_check.py"), *extra])
else:
    print("\nSKIP android_device_check.py (pass --device with a device connected)")

if "--wrapper" in sys.argv:
    extra = [a for a in sys.argv[1:] if a != "--wrapper"]
    run("android_wrapper_check.py",
        [sys.executable, str(TESTS / "android_wrapper_check.py"), *extra])
else:
    print("\nSKIP android_wrapper_check.py (pass --wrapper with an APK and a device)")

print("\n" + "=" * 72)
if failed:
    print("SOME_FAILED:", ", ".join(failed))
    raise SystemExit(1)
print("ALL_OK")
