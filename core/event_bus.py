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
    is swallowed and counted so it cannot break the others or the publisher; a
    redacted dead letter is kept so the failed delivery can be retried with
    ``redeliver()``. Accepted events have a bounded, redacted history.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

from memory import config_manager

NAMESPACE = "event_triggers"
MAX_TYPE = 80
MAX_SOURCE = 40
MAX_HISTORY = 200
MAX_DEAD = 100
MAX_DATA_CHARS = 600

# Event data and callback errors can contain user paths or tokens. Neither the
# bounded history nor the dead-letter queue may become a second copy of a
# secret in memory or in a log line.
_SECRET_KV = re.compile(
    r"(?i)\b(token|secret|password|api[_-]?key|apikey|authorization)\s*[=:]\s*[^\s,;]+")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+")
_SECRET_KEY = re.compile(r"(?i)(token|secret|password|api[_-]?key|apikey|authorization)")


def _clean(text: Any, limit: int = 240) -> str:
    """Redact common secret shapes and bound a string for logging."""
    out = _BEARER.sub("Bearer [redacted]",
                      _SECRET_KV.sub(lambda m: m.group(1) + "=[redacted]", str(text or "")))
    return " ".join(out.split())[:limit]


def _safe_data(data: dict | None) -> dict:
    """A bounded, redacted copy of event data for history/dead letters."""
    out: dict[str, Any] = {}
    used = 0
    for key, value in (data or {}).items():
        if used >= MAX_DATA_CHARS:
            out["..."] = "[truncated]"
            break
        name = str(key)[:40]
        if _SECRET_KEY.search(name):
            text = "[redacted]"
        elif isinstance(value, (int, float, bool)):
            text = value
        else:
            text = _clean(value, max(1, 200 - used))
        out[name] = text
        used += len(str(text)) + len(name)
    return out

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

# Observability: a bounded record of what was accepted, and a bounded dead
# letter for each callback that raised. Nothing here blocks a publisher, and a
# failed subscriber can be retried explicitly with `redeliver()`.
_history: deque[dict] = deque(maxlen=MAX_HISTORY)
_dead: deque[dict] = deque(maxlen=MAX_DEAD)
_history_seq = 0
_dead_seq = 0
_redelivered = 0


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
    global _history_seq, _dead_seq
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
        _history_seq += 1
        record = {"id": f"e{_history_seq}", "type": event.type,
                  "source": event.source, "data": _safe_data(event.data),
                  "ts": event.ts, "delivered": 0, "failed": 0}
        _history.append(record)

        callbacks = [(sub_id, cb) for sub_id, (want, cb) in _subs.items()
                     if want == event.type or want == "*"]

    for sub_id, cb in callbacks:
        try:
            cb(event)
        except Exception as e:
            message = _clean(e, 240)
            with _lock:
                _dropped_callbacks += 1
                record["failed"] += 1
                _dead_seq += 1
                _dead.append({
                    "id": f"d{_dead_seq}", "event_id": record["id"],
                    "sub_id": sub_id, "type": event.type,
                    "source": event.source, "error": message,
                    "ts": time.time(), "attempts": 1,
                    "event": Event(event.type, event.source,
                                   _safe_data(event.data), event.ts,
                                   event.dedupe_key),
                })
            print(f"[Events] callback for {event.type} failed: {message}")
        else:
            with _lock:
                record["delivered"] += 1
    return True


def publish_simple(event_type: str, source: str = "system",
                   data: dict | None = None, dedupe_key: str = "") -> bool:
    """Convenience for adapters that have no Event object to hand."""
    return publish(Event(str(event_type or ""), str(source or "system"),
                         dict(data or {}), time.time(), str(dedupe_key or "")))


def history(limit: int = 50) -> list[dict]:
    """Recent accepted events, newest first. Data is redacted and bounded."""
    with _lock:
        items = list(reversed(list(_history)))[:max(1, int(limit or 50))]
        return [dict(item) for item in items]


def dead_letters(limit: int = 50) -> list[dict]:
    """Failed callback deliveries, newest first. The stored event is omitted."""
    with _lock:
        out = []
        for item in list(reversed(list(_dead)))[:max(1, int(limit or 50))]:
            out.append({k: v for k, v in item.items() if k != "event"})
        return out


def redeliver(dead_id: str) -> bool:
    """Retry ONE failed callback with its original event. No dedupe/rate gate.

    Returns False when the id is unknown, the subscriber has gone away, or the
    callback raises again. A successful retry removes the dead letter; a failed
    one stays with a higher attempt count so it can be retried later.
    """
    global _redelivered
    with _lock:
        record = next((r for r in _dead if r["id"] == str(dead_id or "")), None)
        if record is None:
            return False
        sub = _subs.get(record["sub_id"])
        if sub is None:
            return False
        callback = sub[1]
        event = record["event"]
    try:
        callback(event)
    except Exception as e:
        with _lock:
            record["error"] = _clean(e, 240)
            record["attempts"] += 1
        return False
    with _lock:
        _redelivered += 1
        try:
            _dead.remove(record)
        except ValueError:
            pass
    return True


def clear_dead(dead_id: str = "") -> int:
    """Drop one dead letter, or all of them when no id is given."""
    with _lock:
        if dead_id:
            record = next((r for r in _dead if r["id"] == str(dead_id)), None)
            if record is None:
                return 0
            _dead.remove(record)
            return 1
        count = len(_dead)
        _dead.clear()
        return count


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
            "history": len(_history),
            "dead_letters": len(_dead),
            "redelivered": _redelivered,
        }
