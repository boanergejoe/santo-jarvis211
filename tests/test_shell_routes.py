"""Smoke-test the dashboard shell + PWA routes without opening a GUI.

Run from the repo root with:  python tests/test_shell_routes.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from dashboard.server import DashboardServer

srv = DashboardServer(persist_devices=False)
client = TestClient(srv.app)

checks = [
    ("/", 200, "text/html"),
    ("/login", 200, "text/html"),
    ("/core.js", 200, "application/javascript"),
    ("/manifest.webmanifest", 200, "application/manifest+json"),
    ("/sw.js", 200, "application/javascript"),
    ("/icon-192.png", 200, "image/png"),
    ("/icon-180.png", 200, "image/png"),
    ("/santo.svg", 200, "image/svg+xml"),
    ("/icon-maskable-512.png", 200, "image/png"),
    ("/hologram/jarvis_core_cyan.png", 200, "image/png"),
    ("/api/desktop-settings", 401, "application/json"),
]
ok = True
for path, status, ctype in checks:
    try:
        r = client.get(path)
        good = r.status_code == status and ctype in r.headers.get("content-type", "")
        print(f"{'PASS' if good else 'FAIL'} {path}: {r.status_code} {r.headers.get('content-type')}")
        if path == "/" and good:
            core = client.get("/core.js").text
            manifest = client.get("/manifest.webmanifest").text
            print("  manifest linked:", "manifest.webmanifest" in r.text)
            print("  service worker:", "sw.js" in core)
            print("  share target:", "share_target" in manifest)
            print("  branding:", "S.A.N.T.O" in r.text)
        ok &= good
    except Exception as e:
        print(f"FAIL {path}: {type(e).__name__}: {e}")
        ok = False

# Authenticated desktop-settings should be no-store and non-secret.
try:
    srv._tokens["test-settings-token"] = time.time()
    r = client.get("/api/desktop-settings", headers={"Authorization": "Bearer test-settings-token"})
    good = r.status_code == 200 and "no-store" in r.headers.get("cache-control", "").lower()
    body = r.json() if good else {}
    # Basic secret-safety smoke check: no key/token fields.
    dumped = str(body).lower()
    no_secrets = "api_key" not in dumped and "token" not in dumped and "secret" not in dumped
    security = body.get("security") if isinstance(body.get("security"), dict) else {}
    policy = security.get("policy") if isinstance(security.get("policy"), dict) else {}
    wired = (isinstance(policy.get("rules_list"), list)
             and isinstance(security.get("credentials"), dict))
    good = good and no_secrets and wired and isinstance(body.get("hologram"), dict)
    print(f"{'PASS' if good else 'FAIL'} /api/desktop-settings auth: {r.status_code} {r.headers.get('cache-control')}")
    ok &= good
except Exception as e:
    print(f"FAIL /api/desktop-settings auth: {type(e).__name__}: {e}")
    ok = False

client.close()
print("ALL_OK" if ok else "SOME_FAILED")
raise SystemExit(0 if ok else 1)
