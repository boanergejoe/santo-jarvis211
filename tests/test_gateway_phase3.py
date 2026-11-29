"""Offline tests for Phase 3: private contacts and approval-gated lookup.

No bot token, Telegram network call, model call or Qt window is needed. No
contact value is written outside a temporary folder.
"""
from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import confirm                          # noqa: E402
from gateway import contacts                      # noqa: E402
from gateway.approval import TelegramApprovals    # noqa: E402
from gateway.config import GatewayConfig          # noqa: E402
from gateway.formatting import chunks             # noqa: E402
from gateway.telegram.bot import GatewayBot       # noqa: E402

ok = []
SECRET = "+1 555 0100"


def check(label, condition):
    if not condition:
        raise AssertionError(label)
    ok.append(label)


class Audit:
    def __init__(self):
        self.rows = []

    def record(self, event, **fields):
        self.rows.append((event, fields))

    def dump(self):
        return repr(self.rows)


class Rig:
    def __init__(self):
        self.audit = Audit()
        self.shown = []
        self.reported = []
        self.approvals = TelegramApprovals(
            self.audit,
            show=lambda *a: self.shown.append(a),
            report=lambda *a: self.reported.append(a),
            ready=lambda: True,
        )


def wait_for(event, seconds=3.0):
    assert event.wait(seconds), "the approved action never ran"
    time.sleep(0.05)


# ── storage: private, atomic, git-ignored ─────────────────────────────────────
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "config" / "contacts.private.json"
    store = contacts.ContactStore(path)
    key = store.add("John", name="John Stark", phone=SECRET, telegram="@john")
    check("contact key normalised", key == "john")
    check("contact file created", path.exists())
    check("only names listed", store.names() == ["john"] and SECRET not in repr(store.names()))
    detail = store.detail("john")
    check("detail contains saved value", SECRET in detail and "John Stark" in detail)
    check("detail is phone-friendly", all(len(line) <= 68 for line in chunks(detail)[0].splitlines()))
    check("unknown contact refused", not store.has("nobody"))

    store.add("john", phone=SECRET, whatsapp=SECRET)
    check("update keeps other fields", "@john" in store.detail("john"))
    check("remove works", store.remove("john") and not store.has("john"))

    for bad in ("../escape", "bad name!", ""):
        try:
            store.add(bad, phone=SECRET)
            raise AssertionError("bad contact key accepted: " + repr(bad))
        except contacts.ContactsError:
            ok.append("bad contact key rejected")
    try:
        store.add("bad", phone="line1\nline2")
        raise AssertionError("line break accepted in contact value")
    except contacts.ContactsError:
        ok.append("line break in value rejected")
    try:
        store.add("empty")
        raise AssertionError("empty contact accepted")
    except contacts.ContactsError:
        ok.append("empty contact rejected")

    raw = path.read_text(encoding="utf-8")
    check("stored as JSON, not executable", raw.startswith("{") and "version" in raw)

gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
check("contacts file is git-ignored", "config/contacts.private.json" in gitignore)

# ── lookup intent parsing ─────────────────────────────────────────────────────
for text in ("who is John", "lookup john", "find contact john", "contact John?"):
    check(f"lookup intent parsed: {text}", contacts.lookup_key(text) == "john")
for text in ("what time is it", "call John", "send a message to John"):
    check(f"not a lookup: {text}", contacts.lookup_key(text) == "")

# ── gated reveal: Yes reports privately, audit keeps only a placeholder ───────
rig = Rig()
ran = threading.Event()


def reveal():
    ran.set()
    return f"Contact: john\n- phone: {SECRET}"


token, status = rig.approvals.request(
    11, 11, "Reveal contact: john?", "Only you will see this.",
    reveal, sensitive_result=True,
)
check("lookup prompt issued", bool(token))
out = rig.approvals.handle_callback(11, "y:" + token)
check("Yes approves lookup", out["state"] == "approved")
wait_for(ran)
check("private detail reaches requester", SECRET in rig.reported[0][1])
check("private detail absent from audit", SECRET not in rig.audit.dump())
check("audit records placeholder", "[private detail withheld]" in rig.audit.dump())
check("token absent from audit", token not in rig.audit.dump())

# ── No, a different user, and expiry never reveal ─────────────────────────────
rig = Rig()
ran = threading.Event()
token, _ = rig.approvals.request(
    22, 22, "Reveal contact: john?", "Only you will see this.",
    lambda: (ran.set(), "detail")[1], sensitive_result=True,
)
check("other user refused", rig.approvals.handle_callback(99, "y:" + token)["state"] == "wrong_user")
check("No denies reveal", rig.approvals.handle_callback(22, "n:" + token)["state"] == "denied")
check("nothing revealed", not ran.is_set() and not rig.reported)

saved = confirm.TIMEOUT_SECONDS
try:
    confirm.TIMEOUT_SECONDS = -1
    rig = Rig()
    ran = threading.Event()
    token, _ = rig.approvals.request(
        33, 33, "Reveal contact: john?", "old",
        lambda: (ran.set(), "detail")[1], sensitive_result=True,
    )
    check("expired reveal refused", rig.approvals.handle_callback(33, "y:" + token)["state"] == "expired")
    check("expiry reveals nothing", not ran.is_set() and not rig.reported)
finally:
    confirm.TIMEOUT_SECONDS = saved

# ── bot wiring ────────────────────────────────────────────────────────────────
with tempfile.TemporaryDirectory() as folder:
    cfg = GatewayConfig(
        token="123456:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        allowed_user_ids=frozenset({12}),
        read_folder=Path(folder),
        audit_log=Path(folder) / "audit.jsonl",
    )
    bot = GatewayBot(cfg)
    names = [type(handler).__name__ for handler in bot.application.handlers[0]]
    check("contacts command registered", "CommandHandler" in names and len(names) >= 5)
    check("callback handler still registered", "CallbackQueryHandler" in names)

# ── no GUI imports were introduced ────────────────────────────────────────────
for name in ("contacts.py", "approval.py", "bot.py", "formatting.py"):
    source = (ROOT / "gateway" / name).read_text(encoding="utf-8") if name != "bot.py" \
        else (ROOT / "gateway" / "telegram" / "bot.py").read_text(encoding="utf-8")
    check(f"no Qt in {name}", "PyQt6" not in source and "QWidget" not in source)

confirm.bind(None, None, None)
print(f"GATEWAY_PHASE3_OK {len(ok)} checks")
