"""Offline tests for the Phase 2 inline Yes/No approval layer.

No bot token, Telegram network call, model call or Qt window is needed.
The dry-run action used here sends no message and places no call.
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
from gateway.approval import TelegramApprovals    # noqa: E402
from gateway.audit import AuditLog                # noqa: E402
from gateway.config import GatewayConfig          # noqa: E402
from gateway.formatting import chunks             # noqa: E402
from gateway.telegram.bot import GatewayBot       # noqa: E402

ok = []


def check(label, condition):
    if not condition:
        raise AssertionError(label)
    ok.append(label)


class Audit:
    def __init__(self):
        self.rows = []

    def record(self, event, **fields):
        self.rows.append((event, fields))

    def has(self, event):
        return any(name == event for name, _ in self.rows)

    def dump(self):
        return repr(self.rows)


class Rig:
    def __init__(self, ready=True):
        self.audit = Audit()
        self.shown = []
        self.reported = []
        self.hidden = []
        self.approvals = TelegramApprovals(
            self.audit,
            show=self.show,
            hide=self.hide,
            report=self.report,
            ready=lambda: ready,
        )

    def show(self, chat_id, token, title, detail):
        self.shown.append((chat_id, token, title, detail))

    def hide(self, chat_id, message_id, token):
        self.hidden.append((chat_id, message_id, token))

    def report(self, chat_id, text):
        self.reported.append((chat_id, text))


def wait_for(event, seconds=3.0):
    assert event.wait(seconds), "the approved action never ran"
    time.sleep(0.05)


# ── fail-closed before the bot is running ─────────────────────────────────────
rig = Rig(ready=False)
token, status = rig.approvals.request(11, 11, "Send a message?", "detail", lambda: "sent")
check("not ready issues no prompt", token == "" and "not ready" in status)
check("not ready runs nothing", not rig.shown and rig.approvals.pending_count() == 0)

# ── a prompt is issued, and the token is never sent to the model ──────────────
rig = Rig()
ran = threading.Event()
token, status = rig.approvals.request(
    11, 11, "Send a test message?", "DEMO ONLY. Nothing is sent.",
    lambda: (ran.set(), "Dry run only.")[1],
)
check("request issues a prompt", bool(token) and token.startswith("ap_"))
check("show callback fired once", len(rig.shown) == 1 and rig.shown[0][1] == token)
check("pending title visible to gate", confirm.pending_title() == "Send a test message?")
check("prompt titled for phone", "Send a test message?" in rig.shown[0][2])
check("no full token in audit", token not in rig.audit.dump())
check("no standing pre-approval", not rig.audit.has("approval_approved"))

# ── a wrong user and a stale token cannot approve ─────────────────────────────
out = rig.approvals.handle_callback(99, "y:" + token)
check("other user refused", out["state"] == "wrong_user" and not ran.is_set())
check("other user leaves prompt pending", rig.approvals.pending_count() == 1)
out = rig.approvals.handle_callback(11, "y:stale-token")
check("stale token refused", out["state"] == "unknown" and not ran.is_set())

# ── No releases nothing; second tap cannot approve a closed prompt ────────────
out = rig.approvals.handle_callback(11, "n:" + token)
check("No denies the action", out["state"] == "denied" and not ran.is_set())
check("No clears the prompt", rig.approvals.pending_count() == 0)
check("denial is audited", rig.audit.has("approval_denied"))
out = rig.approvals.handle_callback(11, "y:" + token)
check("closed prompt cannot be reused", out["state"] == "unknown" and not ran.is_set())

# ── Yes runs once, cooperatively, and reports back to the same chat ───────────
rig = Rig()
ran = threading.Event()
rig.approvals.set_message("unused-token", 555)
token, _ = rig.approvals.request(
    22, 22, "Place a test call?", "DEMO ONLY. No call is placed.",
    lambda: (ran.set(), "No call was placed.")[1],
)
out = rig.approvals.handle_callback(22, "y:" + token)
check("Yes approves", out["state"] == "approved")
wait_for(ran)
check("approved action ran once", ran.is_set())
check("approved action audited", rig.audit.has("approval_executed"))
check("result reported to chat", bool(rig.reported) and rig.reported[0][0] == 22)
check("report says dry run", "No call was placed." in rig.reported[0][1])

# ── message id is tracked so buttons can be retracted ─────────────────────────
rig = Rig()
token, _ = rig.approvals.request(33, 33, "Test?", "detail", lambda: "ok")
rig.approvals.set_message(token, 777)
out = rig.approvals.handle_callback(33, "n:" + token)
check("message id tracked", out["message_id"] == 777)

# ── expiry never runs the action ──────────────────────────────────────────────
saved = confirm.TIMEOUT_SECONDS
try:
    confirm.TIMEOUT_SECONDS = -1
    rig = Rig()
    ran = threading.Event()
    token, _ = rig.approvals.request(
        44, 44, "Send after expiry?", "old", lambda: (ran.set(), "sent")[1]
    )
    out = rig.approvals.handle_callback(44, "y:" + token)
    check("expired tap refused", out["state"] == "expired")
    check("expiry runs nothing", not ran.is_set())
    check("expiry audited", rig.audit.has("approval_expired") or rig.audit.has("approval_gate_log"))

    rig = Rig()
    token, _ = rig.approvals.request(45, 45, "Stale?", "old", lambda: "ok")
    stale = rig.approvals.expire_stale()
    check("sweeper finds stale prompt", len(stale) == 1)
    check("sweeper clears prompt", rig.approvals.pending_count() == 0)
finally:
    confirm.TIMEOUT_SECONDS = saved
    for rig in ():
        pass

# ── /stop denies everything waiting ───────────────────────────────────────────
rig = Rig()
ran = threading.Event()
tokens = []
for chat in (55, 55):
    token, _ = rig.approvals.request(
        chat, 55, f"Pending {chat}?", "detail", lambda: (ran.set(), "done")[1]
    )
    tokens.append(token)
check("two prompts cannot stack", tokens[1] == "" or rig.approvals.pending_count() == 1)
stopped = rig.approvals.cancel_all()
check("stop denies waiting prompt", len(stopped) == 1 and not ran.is_set())
check("stop clears prompt store", rig.approvals.pending_count() == 0)
check("stop audited", rig.audit.has("approval_cancelled"))

# ── approval prompts are phone-friendly ───────────────────────────────────────
prompt = chunks("Approval needed.\n\nSend a short message?\n\n" + "detail " * 120)
check("approval text bounded", all(len(part) <= 1800 for part in prompt))
check("approval lines short",
      all(len(line) <= 68 for part in prompt for line in part.splitlines()))

# ── real audit file redacts secrets from an approval row ──────────────────────
with tempfile.TemporaryDirectory() as folder:
    log = AuditLog(Path(folder) / "audit.jsonl")
    log.record("approval_requested", token="ap_" + "s3cr3t-token-value",
               title="Test", result="waiting")
    raw = (Path(folder) / "audit.jsonl").read_text(encoding="utf-8")
    check("audit log redacts token", "s3cr3t-token-value" not in raw)

# ── the bot really registers a callback handler and asks for callbacks ────────
with tempfile.TemporaryDirectory() as folder:
    cfg = GatewayConfig(
        token="123456:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        allowed_user_ids=frozenset({12}),
        read_folder=Path(folder),
        audit_log=Path(folder) / "audit.jsonl",
    )
    bot = GatewayBot(cfg)
    names = [type(handler).__name__ for handler in bot.application.handlers[0]]
    check("callback handler registered", "CallbackQueryHandler" in names)
    check("approvaltest command registered", "CommandHandler" in names and len(names) >= 4)

# ── /stop ends held gateway drafts as well as running work ───────────────────
from gateway.assistant.tasks import GatewayTasks  # noqa: E402

with tempfile.TemporaryDirectory(prefix="santo-gateway-stop-") as folder:
    tasks = GatewayTasks(root=Path(folder), log=lambda *_a: None)
    tasks.engine.shutdown(wait=0.5)       # no scheduler/model in this offline check
    running = tasks.engine.start("Draft a report")
    held = tasks.engine.start("Hold this draft")
    tasks.engine.pause(held["id"])
    check("paused draft is not counted active", tasks.active_count() == 1)
    stopped = {t["id"] for t in tasks.stop_all()}
    check("stop covers running gateway draft", running["id"] in stopped)
    check("stop covers paused gateway draft", held["id"] in stopped)
    check("stopped gateway drafts are cancelled", all(
        tasks.engine.get(tid)["status"] == "cancelled" for tid in stopped))
    tasks.shutdown()

# Leave the module gate unbound so this test cannot affect another in-process test.
confirm.bind(None, None, None)
print(f"GATEWAY_PHASE2_OK {len(ok)} checks")
