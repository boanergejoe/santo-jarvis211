"""Paired-device persistence: manual pairing, restart, renewal, revocation.

Uses a throwaway config file so the user's real api_keys.json is untouched.
Run from the repo root with:  python tests/test_device_persistence.py
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import memory.config_manager as cm
from fastapi.testclient import TestClient
from dashboard.server import DashboardServer

ORIGINAL = cm.CONFIG_FILE

with tempfile.TemporaryDirectory(prefix="santo-test-") as tmp:
    test_config = Path(tmp) / "api_keys.json"
    cm.CONFIG_FILE = test_config
    try:
        srv = DashboardServer()          # persistence ON
        c = TestClient(srv.app)

        bad = c.post("/login", json={"pin": "AAAAAAAA"})
        assert bad.status_code == 401
        assert "device_token" not in bad.json()

        key = srv.new_key()
        r = c.post("/login", json={"pin": key})
        assert r.status_code == 200 and r.json()["ok"], r.text
        token = r.json()["token"]
        dev_token = r.json()["device_token"]
        assert dev_token and dev_token != token

        saved = json.loads(test_config.read_text(encoding="utf-8"))
        assert dev_token in saved["paired_devices"], saved
        assert saved["paired_devices"][dev_token]["session_key"] == key
        print("manual pairing persists a device token OK")

        # Simulate a desktop restart: a brand-new server with no in-memory state.
        restarted = DashboardServer()
        c2 = TestClient(restarted.app)
        assert c2.post("/api/ws-ticket",
                       headers={"Authorization": f"Bearer {token}"}).status_code == 401
        renewed = c2.post("/api/device-login", json={"device_token": dev_token})
        assert renewed.status_code == 200 and renewed.json()["ok"], renewed.text
        assert renewed.json()["key"] == key
        new_token = renewed.json()["token"]
        assert c2.post("/api/ws-ticket",
                       headers={"Authorization": f"Bearer {new_token}"}).status_code == 200
        print("renewal after restart OK")

        # Revocation is persisted too, so the next restart cannot resurrect it.
        rv = c2.post("/api/revoke-devices",
                     headers={"Authorization": f"Bearer {new_token}"})
        assert rv.status_code == 200, rv.text
        assert json.loads(test_config.read_text(encoding="utf-8"))["paired_devices"] == {}
        after = DashboardServer()
        c3 = TestClient(after.app)
        assert c3.post("/api/device-login", json={"device_token": dev_token}).status_code == 401
        print("revocation persists OK")

        c.close()
        c2.close()
        c3.close()
    finally:
        cm.CONFIG_FILE = ORIGINAL

print("ALL_OK")
