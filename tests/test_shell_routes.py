"""Smoke-test the dashboard shell + PWA routes without opening a GUI.

Run from the repo root with:  python tests/test_shell_routes.py
"""
import sys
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
    ("/icon-maskable-512.png", 200, "image/png"),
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
client.close()
print("ALL_OK" if ok else "SOME_FAILED")
raise SystemExit(0 if ok else 1)
