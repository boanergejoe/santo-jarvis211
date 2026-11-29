"""Foreground-window time ledger — portable screen-time equivalent.

This is deliberately not Android UsageStatsManager and does not invent app
names. It samples the real foreground window title at a fixed interval and
reports only observed samples. When the platform cannot supply a title, it says
so instead of guessing.
"""
from __future__ import annotations

import subprocess
import threading
import time
from datetime import datetime

from plugins import _store

_NS = "screen_time"
_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()


def _active_title() -> str:
    try:
        import platform

        system = platform.system()
        if system == "Linux":
            out = subprocess.run(["xdotool", "getactivewindow", "getwindowname"],
                                 capture_output=True, text=True, timeout=3)
            return out.stdout.strip()[:200] if out.returncode == 0 else ""
        try:
            import pygetwindow

            win = pygetwindow.getActiveWindow()
            return str(win.title or "").strip()[:200] if win is not None else ""
        except Exception:
            return ""
    except Exception as exc:
        print(f"[screen_time] active window unavailable: {type(exc).__name__}: {exc}")
        return ""


def _samples() -> list[dict]:
    data = _store.load(_NS, "samples", [])
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def _write(samples: list[dict]) -> None:
    _store.save(_NS, "samples", samples[-5000:])


def _monitor(interval: float) -> None:
    while not _stop.wait(interval):
        try:
            title = _active_title()
            if not title:
                continue
            samples = _samples()
            samples.append({"t": time.time(), "title": title})
            _write(samples)
        except Exception as exc:
            print(f"[screen_time] sample failed: {type(exc).__name__}: {exc}")


PLUGIN = {
    "name": "screen_time",
    "description": (
        "Report how long the foreground window was actually observed. Use for "
        "'start tracking screen time', 'stop screen time tracking', 'show my screen "
        "time today'. It samples real window titles on a timer; it is not Android "
        "app usage statistics and reports nothing when a title is unavailable."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start, stop, report or reset"},
            "interval_minutes": {"type": "NUMBER", "description": "Sampling interval, 1-30 (default 1)."},
            "date": {"type": "STRING", "description": "YYYY-MM-DD for report (default today)."},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Observed foreground-window time ledger: start, stop, report.",
}


def _report(day: str) -> tuple[str, str]:
    try:
        start = datetime.strptime(day, "%Y-%m-%d")
        end = start.replace(hour=23, minute=59, second=59)
        lo, hi = start.timestamp(), end.timestamp()
    except (TypeError, ValueError):
        return "", ""

    samples = [s for s in _samples() if lo <= float(s.get("t") or 0) <= hi]
    if not samples:
        return f"No foreground-window samples were observed for {day}.", ""
    totals: dict[str, float] = {}
    for a, b in zip(samples, samples[1:]):
        gap = min(float(b.get("t") or 0) - float(a.get("t") or 0), 30 * 60)
        if gap > 0:
            totals[str(a.get("title") or "unknown")] = \
                totals.get(str(a.get("title") or "unknown"), 0.0) + gap
    if not totals:
        return f"Only one foreground sample was observed for {day}; no duration can be measured yet.", ""
    rows = sorted(totals.items(), key=lambda kv: -kv[1])
    lines = [f"{title} — {seconds / 60:.1f} min" for title, seconds in rows[:20]]
    head = f"Observed foreground windows for {day} (from real samples):"
    return head + "\n" + "\n".join(lines), "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    global _thread
    try:
        p = dict(parameters or {})
        action = str(p.get("action") or "report").strip().lower()

        if action == "start":
            with _lock:
                if _thread is not None and _thread.is_alive():
                    return "Sir, screen-time tracking is already running."
                try:
                    minutes = min(30.0, max(1.0, float(p.get("interval_minutes") or 1)))
                except (TypeError, ValueError):
                    minutes = 1.0
                _stop.clear()
                _thread = threading.Thread(target=_monitor, args=(minutes * 60,),
                                           daemon=True, name="screen-time-monitor")
                _thread.start()
            return f"Sir, foreground-window tracking started every {minutes:g} minute(s)."

        if action == "stop":
            with _lock:
                _stop.set()
                running = _thread is not None and _thread.is_alive()
                _thread = None
            return ("Sir, screen-time tracking stopped." if running
                    else "Sir, screen-time tracking was not running.")

        if action == "reset":
            _write([])
            return "Sir, the screen-time samples were cleared."

        day = str(p.get("date") or datetime.now().strftime("%Y-%m-%d"))
        text, brief = _report(day)
        if not text:
            return "Sir, that is not a valid YYYY-MM-DD date for a screen-time report."
        _store.show_content(player, "SCREEN TIME — " + day, text)
        if brief.startswith("Observed") or "—" in brief:
            return f"Sir, the observed screen-time report for {day} is on screen."
        return "Sir, " + text.lower()
    except Exception as exc:
        print(f"[screen_time] failed: {type(exc).__name__}: {exc}")
        return "Sir, the screen-time report could not be produced."
