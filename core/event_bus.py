"""A small, thread-safe event bus for automation.

WHY THIS IS NOT A THIRD-PARTY BUS
    Routines already know how to say things, prompt the assistant, start tasks
    and run built-ins. The missing piece was a way for something that *happens*
    — a file changing, a phone command arriving — to reach those routines. One
    publish/subscribe module is enough; a dependency and a broker would add
    more failure modes than capability.

CALLBACKS RUN ON THE PUBLISHER'S THREAD
    Every publisher today is already a worker thread (the file poll loop, the
    dashboard relay). Calling subscribers inline keeps delivery deterministic
    and testable. Callbacks must not touch Qt; use the thread-safe ``player``
    methods if a result needs to reach the screen. An exception in one callback
    is swallowed and counted so it cannot break the others or the publisher.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

from memory import config_manager

NAMESPACE = "event_triggers"
MAX_TYPE = 80
MAX_SOURCE = 40

DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "poll_seconds": 10,
    "max_events_per_minute": 30,
    "dedupe_window_seconds": 60,
    "file_watch": {
        "enabled": True,
        "folders": [],
        "extensions": [".txt", ".md", ".pdf", ".docx"],
        "max_file_kb": 2048,
    },
    "gateway_events": {"enabled": False},
    "subscriptions": [],
}


@dataclass(frozen=True)
class Event:
    type: str
    source: str = "system"
    data: dict = field(default_factory=dict)
    ts: float = field(default_factory=time.time)
    dedupe_key: str = ""


_lock = threading.RLock()
_subs: dict[str, tuple[str, Callable[[Event], None]]] = {}
_seq = 0
_recent: deque[float] = deque()
_seen: dict[str, float] = {}
_dropped_duplicates = 0
_dropped_rate = 0
_dropped_callbacks = 0
_last: dict[str, Any] = {"type": "", "ts": 0.0}


def load_config() -> dict:
    """Stored trigger settings with defaults filled in. Never raises."""
    try:
        stored = config_manager.get_plugin_config(NAMESPACE)
    except Exception:
        stored = {}
    cfg = dict(DEFAULTS)
    cfg["file_watch"] = dict(DEFAULTS["file_watch"])
    cfg["gateway_events"] = dict(DEFAULTS["gateway_events"])
    if not isinstance(stored, dict):
        return cfg
    for key in ("enabled", "poll_seconds", "max_events_per_minute", "dedupe_window_seconds"):
        if key in stored:
            cfg[key] = stored[key]
    for key in ("file_watch", "gateway_events"):
        value = stored.get(key)
        if isinstance(value, dict):
            cfg[key] = {**cfg[key], **value}
    value = stored.get("subscriptions")
    if isinstance(value, list):
        cfg["subscriptions"] = [dict(v) for v in value if isinstance(v, dict)]
    return cfg


def subscribe(event_type: str, callback: Callable[[Event], None]) -> str:
    """Register a callback. Returns an id for ``unsubscribe``."""
    global _seq
    name = str(event_type or "").strip()[:MAX_TYPE]
    if not name or not callable(callback):
        return ""
    with _lock:
        _seq += 1
        sub_id = f"s{_seq}"
        _subs[sub_id] = (name, callback)
        return sub_id


def unsubscribe(sub_id: str) -> bool:
    with _lock:
        return _subs.pop(str(sub_id or ""), None) is not None


def publish(event: Event) -> bool:
    """Deliver one event. Returns False when it was filtered out. Never raises."""
    global _dropped_duplicates, _dropped_rate, _dropped_callbacks, _last
    if not isinstance(event, Event):
        return False
    event_type = str(event.type or "").strip()[:MAX_TYPE]
    if not event_type:
        return False
    event = Event(event_type, str(event.source or "system")[:MAX_SOURCE],
                  dict(event.data or {}), event.ts or time.time(),
                  str(event.dedupe_key or "")[:200])

    now = time.monotonic()
    with _lock:
        cfg = load_config()
        if not cfg.get("enabled", True):
            return False

        window = max(0.0, float(cfg.get("dedupe_window_seconds") or 0))
        if event.dedupe_key and window:
            prior = _seen.get(event.dedupe_key)
            if prior is not None and now - prior < window:
                _dropped_duplicates += 1
                return False
            _seen[event.dedupe_key] = now
            if len(_seen) > 1000:
                for key in [k for k, v in _seen.items() if now - v > window][:500]:
                    _seen.pop(key, None)

        limit = max(1, int(cfg.get("max_events_per_minute") or 30))
        while _recent and now - _recent[0] >= 60:
            _recent.popleft()
        if len(_recent) >= limit:
            _dropped_rate += 1
            return False
        _recent.append(now)
        _last = {"type": event.type, "ts": event.ts}

        callbacks = [cb for want, cb in _subs.values()
                     if want == event.type or want == "*"]

    for cb in callbacks:
        try:
            cb(event)
        except Exception as e:
            with _lock:
                _dropped_callbacks += 1
            print(f"[Events] callback for {event.type} failed: {e}")
    return True


def publish_simple(event_type: str, source: str = "system",
                   data: dict | None = None, dedupe_key: str = "") -> bool:
    """Convenience for adapters that have no Event object to hand."""
    return publish(Event(str(event_type or ""), str(source or "system"),
                         dict(data or {}), time.time(), str(dedupe_key or "")))


def status() -> dict:
    with _lock:
        counts: dict[str, int] = {}
        for want, _cb in _subs.values():
            counts[want] = counts.get(want, 0) + 1
        return {
            "enabled": bool(load_config().get("enabled", True)),
            "subscriptions": counts,
            "dropped_duplicates": _dropped_duplicates,
            "dropped_rate": _dropped_rate,
            "dropped_callbacks": _dropped_callbacks,
            "last_type": _last["type"],
            "last_ts": _last["ts"],
        }
