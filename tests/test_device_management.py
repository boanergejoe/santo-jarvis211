"""Per-device management checks: name, list and revoke one paired phone.

Run from the repo root with:  python tests/test_device_management.py
Uses a real FastAPI app with persistence disabled — the user's paired devices
in config/api_keys.json are never read or written.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from dashboard.server import DashboardServer

s = DashboardServer(persist_devices=False)
c = TestClient(s.app)
c.__enter__()

assert c.get("/api/devices").status_code == 401
assert c.post("/api/devices/dev-none/rename", json={"name": "x"}).status_code == 401
assert c.post("/api/devices/dev-none/revoke").status_code == 401
print("device management auth OK")


def pair():
    key = s.new_key()
    r = c.post("/login", json={"pin": key})
    assert r.status_code == 200, r.text
    return r.json()


a = pair()
b = pair()
tok_a = a["token"]
headers_a = {"Authorization": f"Bearer {tok_a}"}

r = c.get("/api/devices", headers=headers_a)
assert r.status_code == 200, r.text
devices = r.json()["devices"]
assert len(devices) == 2, devices
assert "session_key" not in r.text and "device_token" not in r.text, r.text
assert all(set(d) >= {"id", "name", "method", "connected"} for d in devices)
print("named device list has no credentials OK")

id_a = next(d["id"] for d in devices if d["self"])
id_b = next(d["id"] for d in devices if not d["self"])

r = c.post(f"/api/devices/{id_b}/rename", headers=headers_a,
           json={"name": "Pixel Nine"})
assert r.status_code == 200 and r.json()["name"] == "Pixel Nine", r.text
r = c.get("/api/devices", headers=headers_a)
assert any(d["id"] == id_b and d["name"] == "Pixel Nine"
           for d in r.json()["devices"]), r.text
assert c.post("/api/devices/dev-unknown/rename", headers=headers_a,
              json={"name": "x"}).status_code == 404
print("per-device rename OK")

# The friendly name from the phone's hello is kept too, for devices the user
# has not renamed yet, and the socket shows as connected in the list.
ticket = c.post("/api/ws-ticket", headers={
    "Authorization": f"Bearer {b['token']}"}).json()["ticket"]
with c.websocket_connect(f"/ws/phone?ticket={ticket}") as ws:
    assert ws.receive_json()["type"] == "hello"
    ws.send_json({"v": 1, "type": "hello", "device_id": "pixel-nine",
                  "device_name": "Phone From Hello"})
    ws.receive_json()
    listed = {d["id"]: d for d in c.get(
        "/api/devices", headers=headers_a).json()["devices"]}
    assert listed[id_b]["connected"] is True, listed[id_b]
    assert listed[id_b]["device_id"] == "pixel-nine", listed[id_b]
    assert listed[id_a]["self"] is True, listed[id_a]

    # Revoking this one phone must end its live session, not the caller's.
    r = c.post(f"/api/devices/{id_b}/revoke", headers=headers_a)
    assert r.status_code == 200 and r.json()["sockets_closed"] >= 1, r.text
    try:
        for _ in range(30):
            ws.receive_json()
        raise AssertionError("revoked socket stayed open")
    except WebSocketDisconnect as exc:
        assert exc.code == 4001, exc

assert c.post("/api/device-login",
              json={"device_token": b["device_token"]}).status_code == 401
assert len(c.get("/api/devices", headers=headers_a).json()["devices"]) == 1
assert c.post(f"/api/devices/{id_a}/revoke", headers=headers_a).status_code == 400
assert c.get("/api/devices", headers=headers_a).status_code == 200
print("individual revoke leaves the caller connected OK")

r = c.post("/api/revoke-devices", headers=headers_a)
assert r.status_code == 200 and r.json()["revoked"] == 1, r.text
assert c.get("/api/devices", headers=headers_a).json()["devices"] == []
assert c.get("/api/devices", headers=headers_a).status_code == 200
assert c.post("/api/device-login",
              json={"device_token": a["device_token"]}).status_code == 401
print("global revoke still works OK")

c.__exit__(None, None, None)

# The HUD must actually expose the controls; an API alone is not management.
root = Path(__file__).resolve().parents[1]
overlays = (root / "gui" / "overlays.py").read_text(encoding="utf-8")
window = (root / "gui" / "window.py").read_text(encoding="utf-8")
ui_mod = (root / "ui.py").read_text(encoding="utf-8")
main = (root / "main.py").read_text(encoding="utf-8")
assert "class DevicesOverlay" in overlays and "REVOKE ALL" in overlays
assert "SURE?" in overlays, "revoke needs a second click"
assert "set_devices_callback" in overlays and "_open_devices" in window
assert "on_devices_revoke_all" in ui_mod and "_revoke_paired_device" in main
print("desktop device controls wired OK")

print("ALL_OK")
