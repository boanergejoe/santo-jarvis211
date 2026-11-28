"""Smoke-test the versioned S.A.N.T.O phone protocol without opening a GUI.

Run from the repo root with:  python tests/test_phone_ws.py
Uses a real FastAPI app but never touches the user's config/api_keys.json.
"""
import asyncio
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from dashboard.server import DashboardServer
from dashboard.protocol import parse_inbound, parse_outbound, envelope

# Never touch the user's real config/api_keys.json from a test run.
s = DashboardServer(persist_devices=False)


# Test-only route: drive outbound audio from the app's own event loop.
@s.app.post("/test/audio")
async def _test_audio():
    await s.broadcast_audio(b"\x01\x02" * 160)
    return {"ok": True}


confirm_result = {}


@s.app.post("/test/confirm")
async def _test_confirm():
    async def _wait():
        confirm_result["value"] = await s.request_confirmation(
            "k-test", "Shutdown?", "The computer will switch off.", timeout=5)
    asyncio.create_task(_wait())
    return {"ok": True}


c = TestClient(s.app)
# Keep one event loop for HTTP and WebSocket calls — a future created by an
# HTTP route must be resolved by the socket handler on the *same* loop.
c.__enter__()


def expect(ws, msg_type, limit=30):
    """Read through replayed history until the wanted envelope arrives."""
    for _ in range(limit):
        m = ws.receive_json()
        if m.get("type") == msg_type:
            return m
    raise AssertionError(f"never received {msg_type}")


d = c.get("/api/discovery")
assert d.status_code == 200, d.text
body = d.json()
assert body["v"] == 1 and body["protocol"] == 1
assert body["audio"]["sample_rate"] == 16000
assert body["features"]["ws_tickets"] is True
assert body["features"]["bidirectional_audio"] is True
print("discovery OK", body["name"], body["port"], body["features"])

for path in ("/", "/login", "/api/discovery"):
    r = c.get(path)
    assert r.headers.get("cache-control") == "no-store", (path, r.headers)
print("no-store on pairing/api OK")

assert c.post("/api/device-control", json={"action": "mute"}).status_code == 401
print("device-control auth OK")

key = s.new_key()
assert len(key) == 8
r = c.post("/login", json={"pin": key})
assert r.status_code == 200, r.text
tok = r.json()["token"]

# WebSocket tickets: no bearer token in the socket URL, one-time use only.
assert c.post("/api/ws-ticket").status_code == 401
t = c.post("/api/ws-ticket", headers={"Authorization": f"Bearer {tok}"})
assert t.status_code == 200 and t.json()["expires_in"] == 30
ticket = t.json()["ticket"]
assert tok not in ticket
with c.websocket_connect(f"/ws/phone?ticket={ticket}") as tws:
    assert tws.receive_json()["type"] == "hello"
try:
    with c.websocket_connect(f"/ws/phone?ticket={ticket}"):
        raise AssertionError("a used ticket was accepted twice")
except WebSocketDisconnect as exc:
    assert exc.code == 4001, exc
print("one-time WS ticket OK")

r = c.post("/api/device-control",
           headers={"Authorization": f"Bearer {tok}"},
           json={"action": "mute", "device_id": "pixel-9"})
assert r.status_code == 200 and r.json()["device_id"] == "pixel-9"
assert s._phone_devices["pixel-9"]["muted"] is True
print("device-control mute OK")

with c.websocket_connect(f"/ws/phone?token={tok}") as ws:
    hello = ws.receive_json()
    assert hello["type"] == "hello" and hello["v"] == 1
    fmt = ws.receive_json()
    assert fmt["type"] == "audio_format"
    assert fmt["sample_rate"] == 16000 and fmt["codec"] == "pcm16"
    print("handshake OK", hello["device_id"], fmt["frame_ms"], "ms frames")

    ws.send_json({"v": 1, "type": "hello", "device_id": "pixel-9",
                  "device_name": "Pixel 9"})
    ack = expect(ws, "hello")
    assert ack["device_id"] == "pixel-9", ack

    ws.send_json({"type": "ping", "device_id": "pixel-9"})
    pong = expect(ws, "pong")
    assert pong["v"] == 1
    print("ping/pong OK")

    before = s._phone_audio_queue.qsize()
    ws.send_bytes(b"\x00\x00" * 160)
    for _ in range(20):
        if s._phone_audio_queue.qsize() > before:
            break
        time.sleep(0.02)
    assert s._phone_audio_queue.qsize() == before + 1
    print("phone mic bytes queued OK")

    # Unmute, then verify the outbound binary frame arrives intact.
    ws.send_json({"type": "control", "action": "unmute", "device_id": "pixel-9"})
    for _ in range(50):
        if s._phone_devices["pixel-9"]["muted"] is False:
            break
        time.sleep(0.02)
    assert s._phone_devices["pixel-9"]["muted"] is False
    assert c.post("/test/audio").status_code == 200
    frame = None
    for _ in range(30):
        message = ws.receive()
        if message.get("bytes") is not None:
            frame = message["bytes"]
            break
    assert frame == b"\x01\x02" * 160, frame
    print("assistant audio broadcast OK", len(frame), "bytes")

    r = c.post("/api/upload", headers={"Authorization": f"Bearer {tok}"},
               files={"file": ("note.txt", b"hello from pixel")})
    assert r.status_code == 200, r.text
    ev = expect(ws, "file_received")
    assert ev["device_id"] == "pixel-9", ev
    assert ev["name"] == r.json()["name"]
    print("file_received device_id OK")

    dl = c.get(f"/uploads/{r.json()['name']}?token={tok}")
    assert dl.status_code == 200
    assert dl.headers.get("cache-control") == "no-store"
    print("download no-store OK")

    assert c.post("/test/confirm").status_code == 200
    prompt = expect(ws, "confirm_request")
    assert prompt["key"] == "k-test" and prompt["title"] == "Shutdown?"
    ws.send_json({"v": 1, "type": "confirm_response",
                  "key": "k-test", "accepted": True})
    for _ in range(50):
        if "value" in confirm_result:
            break
        time.sleep(0.02)
    assert confirm_result.get("value") is True, confirm_result
    assert "k-test" not in s._confirm_waiters
    print("remote confirmation OK")

# Device tokens come from the QR flow; revoke must kill remembered devices,
# their live sockets, and any tickets minted before the revocation.
key2 = s.new_key()
qr = c.get(f"/auto-login?key={key2}")
assert qr.status_code == 200, qr.text
m = re.search(r"localStorage\.setItem\('santo_device_token','([^']+)'\)", qr.text)
assert m, qr.text
dev_tok = m.group(1)
rel = c.post("/api/device-login", json={"device_token": dev_tok})
assert rel.status_code == 200 and rel.json()["ok"]
tok2 = rel.json()["token"]
ticket2 = c.post("/api/ws-ticket", headers={"Authorization": f"Bearer {tok2}"}).json()["ticket"]

with c.websocket_connect(f"/ws/phone?ticket={ticket2}&device_id=pixel-revoked") as ws2:
    assert ws2.receive_json()["type"] == "hello"
    rv = c.post("/api/revoke-devices", headers={"Authorization": f"Bearer {tok}"})
    assert rv.status_code == 200 and rv.json()["revoked"] >= 1, rv.text
    try:
        # Queued sys events may still be delivered before the close frame.
        for _ in range(30):
            ws2.receive_json()
        raise AssertionError("revoked socket stayed open")
    except WebSocketDisconnect as exc:
        assert exc.code == 4001, exc
assert s._ws_tickets == {}
assert c.post("/api/device-login", json={"device_token": dev_tok}).status_code == 401
assert c.post("/api/ws-ticket", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401
print("device revocation + ticket cleanup OK")

# Simulate a desktop restart: a fresh server knows none of the old state.
fresh = DashboardServer(persist_devices=False)
fc = TestClient(fresh.app)
assert fc.post("/api/device-login", json={"device_token": dev_tok}).status_code == 401
assert fc.post("/api/ws-ticket", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
fc.close()
print("server restart invalidation OK")

# Protocol accepts both versioned and legacy shapes; unknown types are ignored.
assert parse_inbound({"type": "command", "text": "open notepad"}).text == "open notepad"
assert parse_inbound({"v": 1, "type": "confirm_response",
                      "key": "k1", "accepted": True}).accepted is True
assert parse_outbound(envelope("confirm_request", key="k1", title="Shutdown?")) is not None
# Rich assistant panels now travel over the same versioned envelope.
assert parse_outbound(envelope("content", title="Notes", text="hello")) is not None
assert parse_outbound(envelope("review", title="Doc", summary="ok",
                               findings=[{"severity": "note", "detail": "one"}])) is not None
assert parse_outbound(envelope("quiz", topic="Maths",
                               questions=[{"question": "2+2?", "options": ["4"],
                                           "answer": "4"}])) is not None
assert parse_outbound(envelope("quiz_clear")) is not None
assert parse_inbound({"type": "unknown_future_type"}) is None
print("protocol schema OK")

c.__exit__(None, None, None)
print("ALL_OK")
