"""Offline tests for the Phase 1 Telegram gateway.

No bot token, Telegram network call, model call or Qt window is needed.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gateway import tools
from gateway.assistant.bridge import answer
from gateway.assistant.tasks import is_long
from gateway.audit import AuditLog
from gateway.config import ConfigError, load_config, parse_allowed_ids
from gateway.formatting import chunks

ok = []


def check(label, condition):
    if not condition:
        raise AssertionError(label)
    ok.append(label)


# ── configuration ─────────────────────────────────────────────────────────────
ids = parse_allowed_ids(" 12, 34,12 ")
check("allow-list parses and deduplicates", ids == frozenset({12, 34}))
try:
    parse_allowed_ids("12,not-a-number")
    raise AssertionError("invalid IDs should fail")
except ConfigError:
    ok.append("invalid IDs rejected")

with tempfile.TemporaryDirectory() as folder:
    env = {
        "SANTO_TG_BOT_TOKEN": "12345:secret-token-value",
        "SANTO_TG_ALLOWED_USER_IDS": "12,34",
        "SANTO_TG_READ_FOLDER": folder,
        "SANTO_TG_AUDIT_LOG": str(Path(folder) / "audit.jsonl"),
    }
    cfg = load_config(env)
    check("config allow-list", cfg.allowed_count == 2 and cfg.is_allowed(12))
    check("config rejects other senders", not cfg.is_allowed(99))
    check("token hidden from repr", "secret-token-value" not in repr(cfg))
try:
    load_config({"SANTO_TG_ALLOWED_USER_IDS": "12"})
    raise AssertionError("missing token should fail")
except ConfigError:
    ok.append("missing token rejected")

# ── formatting: phone and desktop friendly ───────────────────────────────────
long_reply = "This is a sentence that stays short enough for a phone. " * 80
parts = chunks(long_reply)
check("all chunks bounded", all(len(part) <= 1800 for part in parts))
check("all lines short", all(len(line) <= 68 for part in parts for line in part.splitlines()))
check("long replies capped", len(chunks("x " * 5000)) <= 8)

# ── read-only matching and Phase 2 refusal ───────────────────────────────────
check("time intent", tools.match_read_only("what time is it") == ("current_time", {}))
check("battery intent", tools.match_read_only("battery?") == ("battery", {}))
check("status intent", tools.match_read_only("show system status") == ("system_status", {}))
check("folder intent", tools.match_read_only("list approved folder") == ("list_approved_folder", {}))
check("delete is not read-only", tools.match_read_only("delete approved folder") is None)
check("send refused", tools.needs_phase2("send a message to John"))
check("call refused", tools.needs_phase2("call John"))
check("delete refused", tools.needs_phase2("delete the file"))
check("draft is not outbound", not tools.needs_phase2("write a report about the Arc Reactor"))
check("question is not outbound", not tools.needs_phase2("what time is it"))
check("long task detected", is_long("research the Arc Reactor history"))
check("short question not a long task", not is_long("what time is it"))

with tempfile.TemporaryDirectory() as folder:
    env = {
        "SANTO_TG_BOT_TOKEN": "token",
        "SANTO_TG_ALLOWED_USER_IDS": "12",
        "SANTO_TG_READ_FOLDER": folder,
        "SANTO_TG_AUDIT_LOG": str(Path(folder) / "audit.jsonl"),
    }
    cfg = load_config(env)
    refusal = answer("call John", cfg)
    check("outbound refusal needs no model", len(refusal) == 1 and "Phase 2" in refusal[0])

# ── approved folder boundary and secret-name filtering ───────────────────────
with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    (root / "notes.txt").write_text("harmless", encoding="utf-8")
    (root / "api_keys.json").write_text("secret", encoding="utf-8")
    (root / "token.txt").write_text("secret", encoding="utf-8")
    (root / ".env").write_text("secret", encoding="utf-8")
    (root / "mykeystore.jks").write_text("secret", encoding="utf-8")

    listing = tools.execute_read_only("list_approved_folder", {}, root)
    check("approved file name shown", "notes.txt" in listing)
    for hidden in ("api_keys.json", "token.txt", ".env", "mykeystore.jks"):
        check(f"secret name hidden: {hidden}", hidden not in listing)

    try:
        tools.inside_folder(root, Path(folder) / ".." / "elsewhere")
        raise AssertionError("path escape should fail")
    except PermissionError:
        ok.append("approved folder blocks escapes")

# ── audit redaction ───────────────────────────────────────────────────────────
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "audit.jsonl"
    log = AuditLog(path)
    log.record("accepted", sender=12, command="/start",
               token="supersecret-token-must-not-appear", result="allowed")
    raw = path.read_text(encoding="utf-8")
    check("audit records event", '"event": "accepted"' in raw)
    check("audit redacts secrets", "supersecret-token-must-not-appear" not in raw)

print(f"GATEWAY_PHASE1_OK {len(ok)} checks")
