"""core/devices.py — a redacted device-ecosystem view over real pairing state.

WHY THIS IS A VIEW
    ``dashboard/server.py`` already pairs phones, stores device tokens through
    ``config_manager.get_paired_devices`` and knows which socket is live. It
    deliberately keeps credentials out of its device list. This module reuses
    that record to answer "what devices exist, what are they trusted to do and
    which are connected?" without creating a second pairing system and without
    ever exposing a session key, device token or bearer token.

TRUST
    A paired device starts at autonomy Level 1 (observe/recommend). Raising it is
    a user decision stored in the ``devices`` config namespace and confirm-gated
    in the plugin. No device grants itself a higher level.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

from memory import config_manager

NAMESPACE = "devices"
VALID_LEVELS = (1, 2, 3, 4)


def _clean(value, cap: int = 80) -> str:
    return " ".join(str(value or "").split())[:cap]


def _mask(value) -> str:
    text = _clean(value, 120)
    if not text:
        return ""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:6]
    return f"dev-{digest}"


def _config() -> dict:
    try:
        data = config_manager.get_plugin_config(NAMESPACE)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _trust_map() -> dict:
    data = _config()
    rows = data.get("trust")
    return rows if isinstance(rows, dict) else {}


def set_trust(device_id: str, level) -> dict:
    """Store a user-granted autonomy level for one public device id."""
    try:
        value = int(level)
    except (TypeError, ValueError):
        return {"ok": False, "reason": "level must be 1..4"}
    if value not in VALID_LEVELS:
        return {"ok": False, "reason": "level must be 1..4"}
    key = _mask(device_id)
    if not key:
        return {"ok": False, "reason": "no device id"}
    data = _config()
    trust = dict(_trust_map())
    trust[key] = {"level": value, "set_at": time.time()}
    data["trust"] = trust
    try:
        config_manager.save_plugin_config(NAMESPACE, data)
    except Exception as e:
        return {"ok": False, "reason": f"{type(e).__name__}: {e}"[:160]}
    return {"ok": True, "id": key, "level": value}


def snapshot() -> list[dict]:
    """Describe every paired device with NO credential material."""
    try:
        paired = config_manager.get_paired_devices()
    except Exception:
        paired = {}
    trust = _trust_map()
    out = []
    for token, record in (paired.items() if isinstance(paired, dict) else []):
        if not isinstance(record, dict):
            continue
        public = _mask(record.get("public_id") or token)
        name = _clean(record.get("label") or record.get("device_name") or
                      record.get("name") or "Paired device", 64)
        granted = trust.get(public) or {}
        level = granted.get("level", 1)
        if level not in VALID_LEVELS:
            level = 1
        out.append({
            "id": public,
            "name": name,
            "method": _clean(record.get("name") or "paired", 24),
            "device_id": _mask(record.get("device_id")),
            "last_seen": float(record.get("last_seen", 0) or 0),
            "autonomy_level": level,
            "trust": "user_granted" if granted else "paired_unverified",
            "capabilities": ["chat", "console_read"] if level == 1 else
                            ["chat", "console_read", "console_write"][:level + 1],
            "credentials": "omitted",
        })
    out.sort(key=lambda row: (-row["last_seen"], row["name"].lower()))
    return out


def summary() -> dict:
    rows = snapshot()
    levels: dict[str, int] = {}
    for row in rows:
        key = f"level_{row['autonomy_level']}"
        levels[key] = levels.get(key, 0) + 1
    return {"devices": len(rows), "by_level": levels,
            "credentials": "omitted", "trust_source": "user only",
            "note": ("Paired devices start at Level 1. Raising a level needs a human "
                     "decision; this view never exposes a token or session key.")}


def status_line() -> str:
    data = summary()
    return f"action=devices devices={data['devices']} credentials=omitted trust=user_only"
