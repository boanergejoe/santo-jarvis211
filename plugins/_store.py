"""Small shared helpers for stateful plugins.

All persistent data goes through ``memory.config_manager`` (atomic, locked and
namespaced), never by writing ``config/api_keys.json`` directly. Helpers are
Qt-free and safe on worker threads.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from uuid import uuid4

from memory import config_manager


def load(namespace: str, key: str, default):
    value = config_manager.get_plugin_setting(namespace, key, None)
    if value is None:
        return deepcopy(default)
    return deepcopy(value)


def save(namespace: str, key: str, value) -> None:
    config_manager.save_plugin_config(namespace, {key: value})


def new_id() -> str:
    return uuid4().hex[:8]


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def show_content(player, title: str, text: str) -> bool:
    if player is None:
        return False
    try:
        player.show_content(title, text)
        return True
    except Exception as exc:
        print(f"[store] panel failed: {exc}")
        return False


def words(text) -> list[str]:
    import re
    return [w for w in re.split(r"[^\w]+", str(text or "").lower()) if len(w) > 1]
