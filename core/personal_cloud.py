"""core/personal_cloud.py — local-first pairing and an honest outbound outbox.

WHY THIS EXISTS
    Two things called "cloud" already exist but neither is a personal sync
    service. ``core.cloud`` is a separate headless server with pairing codes and
    its own process; ``dashboard`` is a LAN-only phone connection with real
    device pairing, tokens and revocation. Reminders even mention a
    ``cloud_agent`` plugin that does not exist. Nothing in the desktop session
    owns a bounded, inspectable set of changes waiting to leave the machine.

    This module owns exactly that: a local pairing record and a bounded outbox
    of *prepared* records. It implements NO transport. When no user-owned
    endpoint is configured, ``status()`` says ``local_only`` and
    ``prepare_batch()`` says the transport is not implemented. It never claims
    that something was delivered, and it never invents an address, account or
    credential.

SECURITY
    Pairing here is local state, not a credential for any third party. A code is
    generated with ``secrets`` and stored through the same atomic JSON helper
    the task store uses. Payload text is bounded and secret-looking values are
    redacted before they are written. Unpairing is confirm-gated in the plugin.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from pathlib import Path

from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = BASE_DIR / "memory" / "personal_cloud"
STATE_PATH = ROOT / "state.json"
OUTBOX_PATH = ROOT / "outbox.json"
NAMESPACE = "personal_cloud"

MAX_RECORDS = 500
_MAX_PAYLOAD = 2000
_SECRET = re.compile(r"(?i)\b(token|secret|password|api[_-]?key|authorization)\s*[=:]\s*[^\s,;]+")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._-]+")
_LOCK = threading.RLock()


def set_root(root: Path | str) -> None:
    """Point persistence at another root. Intended for isolated tests."""
    global ROOT, STATE_PATH, OUTBOX_PATH
    with _LOCK:
        ROOT = Path(root)
        STATE_PATH = ROOT / "state.json"
        OUTBOX_PATH = ROOT / "outbox.json"
        ROOT.mkdir(parents=True, exist_ok=True)


def _clean(value, cap: int = _MAX_PAYLOAD) -> str:
    text = " ".join(str(value or "").split())
    text = _BEARER.sub("Bearer [redacted]",
                       _SECRET.sub(lambda m: m.group(1) + "=[redacted]", text))
    return text[:cap]


def _state() -> dict:
    data = read_json(STATE_PATH, None)
    if not isinstance(data, dict):
        return {"paired": False, "code": "", "label": "", "created": 0.0}
    return data


def _outbox() -> list[dict]:
    data = read_json(OUTBOX_PATH, None)
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, dict)]


def pair(label: str = "") -> dict:
    """Create or rotate a LOCAL pairing record. This contacts nobody."""
    code = secrets.token_hex(3).upper()
    doc = {"paired": True, "code": code, "label": _clean(label, 80),
           "created": time.time(), "rotated": time.time()}
    with _LOCK:
        write_json(STATE_PATH, doc)
    return {"paired": True, "code": code, "label": doc["label"],
            "note": "Local pairing record only. No remote service was contacted."}


def unpair() -> bool:
    """Forget the local pairing record. The prepared outbox is kept."""
    with _LOCK:
        doc = _state()
        if not doc.get("paired"):
            return False
        doc["paired"] = False
        doc["code"] = ""
        doc["unpaired_at"] = time.time()
        write_json(STATE_PATH, doc)
    return True


def enqueue(kind: str, payload) -> dict:
    """Prepare one bounded record for a future sync. Nothing is sent."""
    kind = _clean(kind, 40) or "note"
    text = _clean(payload)
    digest = hashlib.sha1(f"{kind}:{text}".encode("utf-8")).hexdigest()[:12]
    row = {"id": f"o{int(time.time())}{digest[:4]}", "kind": kind,
           "payload": text, "created": time.time(), "prepared": True,
           "delivered": False, "transport": "not_implemented"}
    with _LOCK:
        rows = _outbox()
        if any(old.get("id") == row["id"] for old in rows):
            row["id"] = f"{row['id']}{secrets.token_hex(2)}"
        rows.append(row)
        write_json(OUTBOX_PATH, rows[-MAX_RECORDS:])
    return dict(row)


def outbox(limit: int = 50) -> list[dict]:
    with _LOCK:
        rows = _outbox()
    return rows[-max(1, min(int(limit), 100)):][::-1]


def prepare_batch(limit: int = 20) -> list[dict]:
    """Records ready for a transport that does not exist yet.

    Each row says ``transport=not_implemented`` and ``delivered=False`` so a
    caller cannot mistake preparation for delivery.
    """
    return [dict(row) for row in outbox(limit) if row.get("prepared")]


def configured_endpoint() -> str:
    """Only a user-owned setting can supply an endpoint. Never invented."""
    try:
        from memory import config_manager
        value = config_manager.get_plugin_setting(NAMESPACE, "endpoint", "")
        return _clean(value, 200)
    except Exception:
        return ""


def status() -> dict:
    state = _state()
    rows = _outbox()
    endpoint = configured_endpoint()
    code = str(state.get("code") or "")
    return {
        "paired": bool(state.get("paired")),
        "code_masked": ("*" * max(0, len(code) - 2) + code[-2:]) if code else "",
        "label": str(state.get("label") or ""),
        "endpoint_configured": bool(endpoint),
        "delivery": "declared_only",
        "transport": "not_implemented",
        "queued": len(rows),
        "prepared": sum(1 for row in rows if row.get("prepared")),
        "delivered": sum(1 for row in rows if row.get("delivered")),
        "last_prepared": max((row.get("created", 0) for row in rows), default=0),
        "note": ("No transport is implemented. Records stay on this machine "
                 "until the user configures and approves one."),
    }


def status_line() -> str:
    data = status()
    return ("action=personal_cloud paired=" + str(bool(data["paired"])).lower()
            + f" queued={data['queued']} delivery={data['delivery']} "
            + "transport=not_implemented")
