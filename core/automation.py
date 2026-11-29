"""Automation Engine — the friendly facade over events, routines and tasks.

The two execution engines (``core.routines`` and ``core.tasks``) already work.
What they lacked was a generic "when something happens" input: their triggers
were only time, startup and idle. This module owns a small event bus, routes
events into event-triggered routines, and runs a dependency-free file poll loop
so a changed file can start a routine without installing a watcher package.

No Qt. The watcher is a daemon worker thread; anything that needs the screen
goes through the existing thread-safe ``player`` methods held by the routines
host.
"""
from __future__ import annotations

import hashlib
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

from core import event_bus

_namespace = "event_triggers"  # kept for callers that ask where settings live

_routines: Any = None
_player: Any = None
_log_fn: Callable[[str], None] | None = None
_attached = False
_event_log: deque[dict] = deque(maxlen=50)
_event_log_seq = 0


def _write(text: str) -> None:
    """Log through the host without letting a broken logger break automation."""
    if _log_fn is None:
        return
    try:
        _log_fn(text)
    except Exception:
        pass


class FileWatcher:
    """Poll configured folders for changes using ``stat`` only.

    A burst of saves is coalesced: signatures are collected on every poll but
    an event is published only after a quiet poll, so writing three files in a
    second produces one event instead of three routines firing over each other.
    File *contents* never leave this machine and are never logged.
    """

    def __init__(self, log: Callable[[str], None] | None = None):
        self._log = log
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sigs: dict[str, tuple] = {}
        self._quiet_polls = 0
        self._pending: list[dict] = []
        self._lock = threading.RLock()

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        with self._lock:
            if self.running():
                return
            self._stop.clear()
            thread = threading.Thread(
                target=self._loop, daemon=True, name="automation-filewatch")
            self._thread = thread
        thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _write(self, text: str) -> None:
        if self._log is None:
            return
        try:
            self._log(text)
        except Exception:
            pass

    @staticmethod
    def _signature(path: Path) -> tuple | None:
        try:
            st = path.stat()
        except OSError:
            return None
        return (int(st.st_size), int(getattr(st, "st_mtime_ns", int(st.st_mtime))))

    @staticmethod
    def _path_key(path: Path) -> str:
        try:
            return str(path.resolve()).lower()
        except OSError:
            return str(path).lower()

    def scan_once(self, cfg: dict | None = None) -> list[dict]:
        """Compare one snapshot against the last. Returns pending changes."""
        settings = cfg or event_bus.load_config()
        watch = dict(settings.get("file_watch") or {})
        extensions = [str(e).lower() for e in (watch.get("extensions") or [])]
        max_kb = max(1, int(watch.get("max_file_kb") or 2048))
        found: dict[str, tuple] = {}
        scanned: set[str] = set()
        for folder in watch.get("folders") or []:
            try:
                root = Path(str(folder)).expanduser()
                if not root.is_dir():
                    continue
                scanned.add(self._path_key(root))
                for path in root.iterdir():
                    if not path.is_file():
                        continue
                    if extensions and path.suffix.lower() not in extensions:
                        continue
                    sig = self._signature(path)
                    if sig is None or sig[0] > max_kb * 1024:
                        continue
                    found[self._path_key(path)] = sig
            except (OSError, ValueError):
                continue

        with self._lock:
            first = not self._sigs
            changed = [] if first else [
                {"path": key, "old": self._sigs[key], "new": sig}
                for key, sig in found.items()
                if key in self._sigs and self._sigs[key] != sig
            ]
            added = [] if first else [
                {"path": key, "old": None, "new": sig}
                for key, sig in found.items() if key not in self._sigs
            ]
            # Only call it a removal when the folder itself was readable. A
            # transient permission error must not look like a deleted library.
            removed = [] if first else [
                {"path": key, "old": sig, "new": None}
                for key, sig in self._sigs.items()
                if key not in found
                and self._path_key(Path(key).parent) in scanned
            ]
            self._sigs = found
            self._pending.extend(changed + added + removed)
            # Only the last two transitions are named; a directory full of new
            # files becomes a count, not a transcript of somebody's private names.
            if len(self._pending) > 20:
                self._pending = self._pending[-20:]
            return list(self._pending)

    def loop_once(self) -> None:
        settings = event_bus.load_config()
        watch = dict(settings.get("file_watch") or {})
        if not watch.get("enabled", True):
            with self._lock:
                self._pending = []
                self._quiet_polls = 0
            return
        self.scan_once(settings)
        with self._lock:
            pending = list(self._pending)
            self._quiet_polls += 1
            if pending and self._quiet_polls < 2:
                return
            if not pending:
                self._quiet_polls = 0
                return
            self._pending = []
            self._quiet_polls = 0
        changed = [item for item in pending if item["new"] is not None]
        removed = [item for item in pending if item["new"] is None]
        if not changed and not removed:
            return
        for kind, group in (("changed", changed), ("removed", removed)):
            if not group:
                continue
            names = [Path(item["path"]).name for item in group]
            digest = hashlib.sha256("\n".join(sorted(names)).encode("utf-8")).hexdigest()[:16]
            publish(f"file.{kind}", "files",
                    {"count": len(group), "names": names[:5]},
                    dedupe_key=f"files:{kind}:{digest}")
        self._write(f"SYS: file watcher observed {len(changed)} changed, "
                    f"{len(removed)} removed")

    def _loop(self) -> None:
        self._write("SYS: Automation file watcher started")
        while not self._stop.is_set():
            try:
                self.loop_once()
            except Exception as e:
                self._write(f"ERR: automation file watcher: {e}")
            seconds = max(1.0, float(event_bus.load_config().get("poll_seconds") or 10))
            self._stop.wait(seconds)
        self._write("SYS: Automation file watcher stopped")


_watcher: FileWatcher | None = None


def publish(event_type: str, source: str = "system", data: dict | None = None,
            dedupe_key: str = "") -> bool:
    return event_bus.publish_simple(event_type, source, data, dedupe_key)


def subscribe(event_type: str, callback: Callable[[event_bus.Event], None]) -> str:
    return event_bus.subscribe(event_type, callback)


def attach(routines: Any = None, player: Any = None,
           log: Callable[[str], None] | None = None) -> None:
    """Wire events to routine triggers and start the configured sources.

    Safe to call from more than one place. A caller that only wants to start
    the watcher (for example the ``event_file`` plugin) passes ``None`` for the
    host and must NOT wipe the routines reference installed at boot: doing so
    made every event routine silently stop firing after "watch this folder".
    """
    global _routines, _player, _log_fn, _attached, _watcher
    if routines is not None:
        _routines = routines
    if player is not None:
        _player = player
    if log is not None:
        _log_fn = log
    if not _attached:
        event_bus.subscribe("*", _on_event)
        _attached = True
    cfg = event_bus.load_config()
    watch = dict(cfg.get("file_watch") or {})
    if cfg.get("enabled", True) and watch.get("enabled", True) and watch.get("folders"):
        if _watcher is None:
            _watcher = FileWatcher(log=log)
            _watcher.start()


def stop() -> None:
    global _watcher
    if _watcher is not None:
        _watcher.stop()
        _watcher = None


def watcher() -> FileWatcher | None:
    return _watcher


def event_log(limit: int = 50) -> list[dict]:
    """Recent event → routine results. Names in event data are never logged."""
    with event_bus._lock:
        items = list(reversed(list(_event_log)))[:max(1, int(limit or 50))]
        return [dict(item) for item in items]


def _record_event(event: event_bus.Event, outcome: str, detail: str = "") -> None:
    global _event_log_seq
    with event_bus._lock:
        _event_log_seq += 1
        _event_log.append({
            "id": f"ev{_event_log_seq}", "type": str(event.type)[:80],
            "source": str(event.source)[:40], "outcome": outcome[:40],
            "detail": event_bus._clean(detail, 200), "ts": time.time(),
        })


def _on_event(event: event_bus.Event) -> None:
    if _routines is None or not hasattr(_routines, "fire_event"):
        return
    try:
        results = _routines.fire_event(event) or []
        summary = ",".join(str(r) for r in list(results)[:6]) or "no routine ran"
        detail = f"{event.source}: {summary}"
        _write(f"SYS: event {event.type} -> {detail}")
        _record_event(event, "delivered", detail)
    except Exception as e:
        detail = event_bus._clean(e, 200)
        message = f"ERR: event routine failed for {event.type}: {detail}"
        _write(message)
        _record_event(event, "failed", detail)


def status() -> dict:
    def count(fn):
        try:
            return len(fn())
        except Exception:
            return 0

    routines_count = count(_routines.list) if _routines is not None else 0
    tasks = 0
    try:
        from core.tasks import desktop as tasks_desktop
        eng = tasks_desktop.engine()
        tasks = count(eng.list) if eng is not None else 0
    except Exception:
        pass
    return {
        "events": event_bus.status(),
        "routines": routines_count,
        "tasks": tasks,
        "file_watcher": bool(_watcher is not None and _watcher.running()),
        "event_log": len(_event_log),
        "namespace": _namespace,
    }
