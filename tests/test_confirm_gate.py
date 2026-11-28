"""Confirm-gate checks: the model cannot approve its own actions.

Run from the repo root with:  python tests/test_confirm_gate.py
No GUI, no real files outside a temporary folder in the user's home, and no
real application is closed or message sent.
"""
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Actions log a few glyphs; a Windows console defaults to cp1252 and would
# otherwise turn an unrelated print into a UnicodeEncodeError.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import confirm
from actions import computer_control, file_controller, send_message


def wait_for(event, seconds=3.0):
    assert event.wait(seconds), "the approved action never ran"
    time.sleep(0.05)  # let the worker finish its return value


class Gate:
    """A stand-in for the HUD: records what was shown and the key issued."""

    def __init__(self):
        self.shown = []
        self.hidden = 0
        self.logs = []
        confirm.bind(self.show, self.hide, self.log)

    def show(self, title, detail, key=None):
        self.shown.append((title, detail, key))

    def hide(self):
        self.hidden += 1

    def log(self, text):
        self.logs.append(text)

    @property
    def key(self):
        return self.shown[-1][2]

    def close(self):
        confirm.resolve(False)
        confirm.bind(None, None, None)


# ── The gate itself ────────────────────────────────────────────────────────────

confirm.bind(None, None, None)
ran = threading.Event()
text = confirm.request(
    "headless", "Shutdown?", "No HUD is bound.", lambda: ran.set())
assert "interface is not available" in text and not ran.is_set(), \
    "an unbound gate must refuse, never perform the action"
print("headless refusal OK")

gate = Gate()
ran = threading.Event()
text = confirm.request("one", "Delete a file?", "One file.", lambda: ran.set())
assert "[CONFIRMATION_PENDING]" in text and len(gate.shown) == 1
assert gate.shown[0][2] == "one" and confirm.pending_title() == "Delete a file?"
confirm.resolve(False, "one")
assert not ran.is_set() and gate.hidden == 1
print("pending title and cancel OK")

ran = threading.Event()
confirm.request("two", "Delete a file?", "One file.", lambda: ran.set())
confirm.resolve(True, "wrong-key")
assert not ran.is_set(), "a stale key must not approve a newer prompt"
confirm.resolve(True, "two")
wait_for(ran)
print("key mismatch and correct approval OK")

saved_timeout = confirm.TIMEOUT_SECONDS
try:
    confirm.TIMEOUT_SECONDS = -1
    ran = threading.Event()
    confirm.request("expired", "Shutdown?", "Old prompt.", lambda: ran.set())
    assert confirm.pending_title() == "", "an expired prompt is not pending"
    confirm.resolve(True, "expired")
    assert not ran.is_set(), "an expired prompt must never run its callable"
finally:
    confirm.TIMEOUT_SECONDS = saved_timeout
    confirm.resolve(False)
print("expiry OK")
gate.close()

# ── Action-level gating ────────────────────────────────────────────────────────

gate = Gate()
if file_controller._SEND2TRASH:
    tmp = Path(tempfile.mkdtemp(prefix="santo-confirm-", dir=str(Path.home())))
    try:
        victim = tmp / "note.txt"
        victim.write_text("keep me", encoding="utf-8")
        result = file_controller.file_controller(
            {"action": "delete", "path": str(tmp), "name": victim.name})
        assert "[CONFIRMATION_PENDING]" in result, result
        assert victim.exists(), "the file was deleted before anyone approved"
        confirm.resolve(True, gate.key)
        for _ in range(60):
            if not victim.exists():
                break
            time.sleep(0.05)
        assert not victim.exists(), "the approved deletion never happened"
        print("file delete gating OK")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
else:
    print("SKIP file delete gating (send2trash not installed)")
gate.close()

gate = Gate()
psutil_was = computer_control.appidentity._PSUTIL
running_was = computer_control.appidentity.running
close_was = computer_control.appidentity.request_close
closed = threading.Event()
try:
    computer_control.appidentity._PSUTIL = True
    computer_control.appidentity.running = lambda name: [
        SimpleNamespace(label="FakeApp", score=100, is_self=False)
    ]
    computer_control.appidentity.request_close = lambda match: (closed.set(), "closed")[1]

    result = computer_control.computer_control(
        {"action": "close_app", "app_name": "FakeApp", "confirmed": "yes"})
    assert "[CONFIRMATION_PENDING]" in result, result
    assert not closed.is_set(), "confirmed=yes from the model is not a human"
    confirm.resolve(True, gate.key)
    wait_for(closed)
    print("close_app gating OK (confirmed=yes is not permission)")
finally:
    computer_control.appidentity._PSUTIL = psutil_was
    computer_control.appidentity.running = running_was
    computer_control.appidentity.request_close = close_was
    confirm.resolve(False)
gate.close()

gate = Gate()
pyautogui_was = send_message._PYAUTOGUI
send_was = send_message._send_and_report
sent = threading.Event()
try:
    send_message._PYAUTOGUI = True
    send_message._send_and_report = lambda *args: sent.set()
    result = send_message.send_message({
        "receiver": "Ada", "message_text": "hello", "platform": "whatsapp"})
    assert "[CONFIRMATION_PENDING]" in result, result
    assert not sent.is_set(), "a message went out before anyone approved"
    confirm.resolve(True, gate.key)
    wait_for(sent)
    print("send_message gating OK")
finally:
    send_message._PYAUTOGUI = pyautogui_was
    send_message._send_and_report = send_was
    confirm.resolve(False)
gate.close()

print("ALL_OK")
