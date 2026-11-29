"""core/console.py — the shared data behind the Stark Console.

The desktop window, the phone PWA and the standalone APK all show the same
things: daily assignments, a to-do list, notes, reminders, past chats and the
files research has brought back. This module owns that data. It knows nothing
about Qt, the web or Android, so every surface can read it on its own thread.

Daily assignments live in the routine store rather than in a second schedule:
a weekly rule with all seven days is a chosen local time, every day. When the
desktop has attached its routine engine, assignments are created through it so
the running scheduler sees them at once. Without the desktop (tests, a phone
asking the dashboard, an APK) the same JSON file is edited directly and the
desktop picks it up the next time it starts.

Settings are plugin-owned config, written through memory.config_manager. This
module never opens config/api_keys.json itself.
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

from core.tasks.store import read_json, write_json

_BASE = Path(__file__).resolve().parent.parent
DATA_DIR = _BASE / "memory" / "console"
DOWNLOADS_DIR = DATA_DIR / "downloads"
SOURCE = "console_daily"

_LOCK = threading.RLock()
_STORE = None

DEFAULT_SETTINGS = {
    "mode": "agent",                 # agent | chat | jarvis, the reference switcher
    "hud_style": "face",             # face = Jarvis, core = Arc Reactor, dual = both
    "gesture_enabled": False,
    "gesture_camera": True,
    "gesture_proximity": True,
    "gesture_sensitivity": 0.5,      # 0..1, lower = easier to trigger
    "gesture_voice_feedback": True,
    "gesture_actions": {
        "wave": "next_track",
        "swipe_left": "next_track",
        "swipe": "next_track",
        "swipe_right": "previous_track",
        "hover": "play_pause",
        "palm_hover": "play_pause",
        "double_wave": "screenshot",
        "double": "screenshot",
        # HOLO-style scene events are mapped to nothing until the user asks for
        # one of the allow-listed actions. The scene itself still runs locally.
        "grab": "none",
        "tap": "none",
        "double_pinch": "none",
        "open_folder": "none",
        "close_folder": "none",
        "open_note": "none",
        "fling": "none",
        "dismiss": "none",
        "dock": "none",
        "zoom": "none",
        "rotate": "none",
        "peace": "none",
        "reset": "none",
        "tidy": "none",
        "summarize": "none",
        "explode": "none",
        "assemble": "none",
    },
}

_SAFE_ACTIONS = ("none", "next_track", "previous_track", "play_pause", "screenshot",
                 "wake", "stop", "new_chat")


def _doc(name: str, default):
    return read_json(DATA_DIR / f"{name}.json", default)


def _save(name: str, data) -> None:
    write_json(DATA_DIR / f"{name}.json", data)


def _new_id(prefix: str) -> str:
    return prefix + time.strftime("%m%d") + secrets.token_hex(3)


def _clean(text, limit: int = 600) -> str:
    return " ".join(str(text or "").split())[:limit]


def _normalise_time(value) -> str:
    from core.routines.rules import hhmm
    return hhmm(value)


# ── daily assignments (a routine with an all-days weekly rule) ───────────────

def _engine():
    """The live routine engine, or None when the desktop has not attached it."""
    try:
        from core.routines import desktop
        return desktop.engine()
    except Exception:
        return None


def _routines_doc() -> dict:
    try:
        from core.routines.desktop import routines_path
        doc = read_json(routines_path(), None)
    except Exception:
        doc = None
    return doc if isinstance(doc, dict) else {"version": 1, "routines": []}


def _view(r: dict) -> dict:
    rule = (r.get("trigger") or {}).get("rule") or {}
    return {
        "id": r.get("id", ""),
        "goal": r.get("text") or r.get("name") or "",
        "name": r.get("name") or "",
        "time": rule.get("time", ""),
        "agent": r.get("agent") or "general",
        "minutes": int(r.get("minutes") or 10),
        "deliver": r.get("deliver") or "voice",
        "enabled": bool(r.get("enabled", True)),
        "next_ts": float(r.get("next_ts") or 0),
        "last_run": float(r.get("last_run") or 0),
        "runs": int(r.get("runs") or 0),
        "last_result": r.get("last_result") or "",
    }


def _daily_rules() -> list[dict]:
    eng = _engine()
    rows = eng.list() if eng else _routines_doc().get("routines", [])
    # Reminders are the same all-days weekly rule with kind="say". They live in
    # the routine file beside assignments, but they are not work to run.
    return [_view(r) for r in rows
            if r.get("source") == SOURCE and r.get("kind") == "task"]


def _daily_entry(goal: str, at: str, agent: str, minutes: int, deliver: str,
                 enabled: bool) -> dict:
    from core.routines.rules import next_fire
    rule = {"type": "weekly", "time": _normalise_time(at), "days": [1, 2, 3, 4, 5, 6, 7]}
    now = datetime.now().astimezone()
    entry = {
        "id": "r" + secrets.token_hex(3),
        "name": _clean(goal, 80),
        "kind": "task",
        "builtin": "",
        "text": _clean(goal, 2000),
        "trigger": {"type": "time", "rule": rule},
        "options": {},
        "deliver": deliver if deliver in ("voice", "panel", "silent") else "silent",
        "agent": agent or "general",
        "minutes": max(1, min(720, int(minutes or 10))),
        "quiet": False,
        "system": False,
        "enabled": bool(enabled),
        "source": SOURCE,
        "created": time.time(),
        "next_ts": 0.0,
        "last_run": 0.0,
        "runs": 0,
        "last_result": "",
    }
    nxt = next_fire(rule, now)
    entry["next_ts"] = nxt.timestamp() if nxt else 0.0
    return entry


def add_daily_task(goal: str, at: str, agent: str = "general", minutes: int = 10,
                   deliver: str = "silent", enabled: bool = True) -> dict:
    """Assign a goal to run at a chosen local time, every day."""
    goal = _clean(goal, 2000)
    if not goal:
        raise ValueError("give the assistant a goal to carry out")
    at = _normalise_time(at)
    eng = _engine()
    if eng is not None:
        r = eng.add(name=goal, kind="task", text=goal,
                    trigger={"type": "time", "rule": {"type": "weekly", "time": at,
                                                      "days": [1, 2, 3, 4, 5, 6, 7]}},
                    agent=agent or "general", minutes=minutes, deliver=deliver,
                    source=SOURCE, enabled=enabled, quiet=False)
        return _view(r)
    with _LOCK:
        entry = _daily_entry(goal, at, agent, minutes, deliver, enabled)
        doc = _routines_doc()
        doc.setdefault("routines", []).append(entry)
        try:
            from core.routines.desktop import routines_path
            write_json(routines_path(), doc)
        except Exception:
            pass
        return _view(entry)


def update_daily_task(task_id: str, **fields) -> dict:
    eng = _engine()
    if eng is not None:
        patch = {}
        goal = fields.get("goal")
        if goal is not None:
            goal = _clean(goal, 2000)
            if not goal:
                raise ValueError("give the assistant a goal to carry out")
            patch.update(name=goal[:80], text=goal)
        for key in ("agent", "minutes", "deliver", "enabled"):
            if key in fields and fields[key] is not None:
                patch[key] = fields[key]
        if fields.get("time"):
            patch["trigger"] = {"type": "time", "rule": {
                "type": "weekly", "time": _normalise_time(fields["time"]),
                "days": [1, 2, 3, 4, 5, 6, 7]}}
        return _view(eng.update(task_id, **patch))
    with _LOCK:
        doc = _routines_doc()
        for r in doc.get("routines", []):
            if (r.get("id") != task_id or r.get("source") != SOURCE
                    or r.get("kind") != "task"):
                continue
            if fields.get("goal") is not None:
                goal = _clean(fields["goal"], 2000)
                r["text"], r["name"] = goal, goal[:80]
            if fields.get("time"):
                r["trigger"] = {"type": "time", "rule": {
                    "type": "weekly", "time": _normalise_time(fields["time"]),
                    "days": [1, 2, 3, 4, 5, 6, 7]}}
                r["next_ts"] = _daily_entry(r["text"], fields["time"], r.get("agent"),
                                            r.get("minutes"), r.get("deliver"),
                                            True)["next_ts"]
            for key in ("agent", "minutes", "deliver", "enabled"):
                if fields.get(key) is not None:
                    r[key] = fields[key]
            try:
                from core.routines.desktop import routines_path
                write_json(routines_path(), doc)
            except Exception:
                pass
            return _view(r)
    raise ValueError("no daily assignment with that id")


def delete_daily_task(task_id: str, kind: str = "task") -> bool:
    eng = _engine()
    if eng is not None:
        try:
            return bool(eng.remove(task_id))
        except ValueError:
            return False
    with _LOCK:
        doc = _routines_doc()
        keep = [r for r in doc.get("routines", [])
                if not (r.get("id") == task_id and r.get("source") == SOURCE
                        and r.get("kind") == kind)]
        if len(keep) == len(doc.get("routines", [])):
            return False
        doc["routines"] = keep
        try:
            from core.routines.desktop import routines_path
            write_json(routines_path(), doc)
        except Exception:
            pass
        return True


def run_daily_task(task_id: str) -> str:
    eng = _engine()
    if eng is not None:
        try:
            return eng.run_now(task_id)
        except Exception as e:
            return f"failed: {e}"
    return "Run it from the desktop console, where the task engine is available."


# ── notes, to-dos and reminders ──────────────────────────────────────────────

def notes() -> list[dict]:
    data = _doc("notes", [])
    return data if isinstance(data, list) else []


def add_note(title: str, text: str, tags=None) -> dict:
    with _LOCK:
        items = notes()
        note = {"id": _new_id("n"), "title": _clean(title, 120) or "Untitled note",
                "text": str(text or "")[:20_000],
                "tags": [str(t).strip()[:40] for t in (tags or []) if str(t).strip()][:12],
                "created": time.time(), "updated": time.time()}
        items.insert(0, note)
        _save("notes", items[:200])
        return note


def update_note(note_id: str, **fields) -> dict | None:
    with _LOCK:
        items = notes()
        for note in items:
            if note.get("id") != note_id:
                continue
            for key in ("title", "text", "tags"):
                if fields.get(key) is not None:
                    note[key] = fields[key]
            note["updated"] = time.time()
            _save("notes", items)
            return dict(note)
    return None


def delete_note(note_id: str) -> bool:
    with _LOCK:
        items = notes()
        keep = [n for n in items if n.get("id") != note_id]
        if len(keep) == len(items):
            return False
        _save("notes", keep)
        return True


def todos() -> list[dict]:
    data = _doc("todos", [])
    return data if isinstance(data, list) else []


def add_todo(text: str) -> dict:
    text = _clean(text, 500)
    if not text:
        raise ValueError("write what needs doing")
    with _LOCK:
        items = todos()
        item = {"id": _new_id("d"), "text": text, "done": False, "created": time.time()}
        items.append(item)
        _save("todos", items[-300:])
        return item


def toggle_todo(todo_id: str, done=None) -> bool:
    with _LOCK:
        items = todos()
        for item in items:
            if item.get("id") == todo_id:
                item["done"] = (not item["done"]) if done is None else bool(done)
                _save("todos", items)
                return True
    return False


def delete_todo(todo_id: str) -> bool:
    with _LOCK:
        items = todos()
        keep = [i for i in items if i.get("id") != todo_id]
        if len(keep) == len(items):
            return False
        _save("todos", keep)
        return True


def reminders() -> list[dict]:
    """Timed routines that speak or prompt, as opposed to background tasks."""
    eng = _engine()
    rows = eng.list() if eng else _routines_doc().get("routines", [])
    out = []
    for r in rows:
        if r.get("source") != SOURCE or r.get("kind") == "task":
            continue
        rule = (r.get("trigger") or {}).get("rule") or {}
        out.append({"id": r.get("id", ""), "text": r.get("text", ""),
                    "time": rule.get("time", ""), "enabled": bool(r.get("enabled")),
                    "next_ts": float(r.get("next_ts") or 0),
                    "kind": r.get("kind", "say")})
    return out


def add_reminder(text: str, at: str) -> dict:
    text = _clean(text, 500)
    if not text:
        raise ValueError("write what you want to be reminded of")
    at = _normalise_time(at)
    eng = _engine()
    if eng is not None:
        r = eng.add(name=text, kind="say", text=text,
                    trigger={"type": "time", "rule": {"type": "weekly", "time": at,
                                                      "days": [1, 2, 3, 4, 5, 6, 7]}},
                    source=SOURCE, deliver="voice")
        return {"id": r["id"], "text": text, "time": at, "enabled": True,
                "next_ts": r["next_ts"], "kind": "say"}
    with _LOCK:
        entry = _daily_entry(text, at, "general", 10, "voice", True)
        entry.update(kind="say", name=text[:80])
        doc = _routines_doc()
        doc.setdefault("routines", []).append(entry)
        try:
            from core.routines.desktop import routines_path
            write_json(routines_path(), doc)
        except Exception:
            pass
        return {"id": entry["id"], "text": text, "time": at, "enabled": True,
                "next_ts": entry["next_ts"], "kind": "say"}


def delete_reminder(rid: str) -> bool:
    eng = _engine()
    if eng is not None:
        try:
            return bool(eng.remove(rid))
        except ValueError:
            return False
    return delete_daily_task(rid, kind="say")


# ── past chats ───────────────────────────────────────────────────────────────

def sessions() -> list[dict]:
    data = _doc("sessions", [])
    return data if isinstance(data, list) else []


def record_session(title: str, preview: str, turns: int = 0,
                   summary_id: str = "") -> dict:
    with _LOCK:
        items = sessions()
        entry = {"id": _new_id("s"), "title": _clean(title, 120) or "Conversation",
                 "preview": _clean(preview, 280), "turns": int(turns or 0),
                 "summary_id": summary_id, "created": time.time()}
        items.insert(0, entry)
        _save("sessions", items[:80])
        return entry


def delete_session(session_id: str) -> bool:
    """Delete a past chat from the console and its long-term summary."""
    with _LOCK:
        items = sessions()
        target = next((s for s in items if s.get("id") == session_id), None)
        if target is None:
            return False
        _save("sessions", [s for s in items if s.get("id") != session_id])
    sid = target.get("summary_id")
    if sid:
        try:
            from memory.memory_manager import delete_session_summaries
            delete_session_summaries([sid])
        except Exception:
            pass
    return True


def clear_sessions() -> int:
    """Delete every past chat, including stored summaries. Facts are kept."""
    with _LOCK:
        ids = [s.get("summary_id") for s in sessions() if s.get("summary_id")]
        count = len(sessions())
        _save("sessions", [])
    if ids:
        try:
            from memory.memory_manager import delete_session_summaries
            delete_session_summaries(ids)
        except Exception:
            pass
    try:
        from memory.memory_manager import delete_session_summaries
        delete_session_summaries([], all_sessions=True)
    except Exception:
        pass
    return count


def import_summaries() -> int:
    """Bring summaries saved before the console existed into the chat list."""
    try:
        from memory.memory_manager import list_session_summaries
        stored = list_session_summaries()
    except Exception:
        return 0
    known = {s.get("summary_id") for s in sessions()}
    added = 0
    for entry in stored:
        if entry.get("id") in known:
            continue
        with _LOCK:
            items = sessions()
            items.insert(0, {
                "id": _new_id("s"), "title": "Past conversation",
                "preview": str(entry.get("summary") or "")[:280],
                "turns": 0, "summary_id": entry.get("id", ""),
                "created": time.time(),
            })
            _save("sessions", items[:80])
            added += 1
    return added


# ── research downloads ───────────────────────────────────────────────────────

def artifacts() -> list[dict]:
    data = _doc("artifacts", [])
    return data if isinstance(data, list) else []


def record_artifact(title: str, path: str, url: str = "", size: int = 0,
                    kind: str = "report") -> dict:
    with _LOCK:
        items = artifacts()
        item = {"id": _new_id("a"), "title": _clean(title, 160) or "Research result",
                "path": str(path), "url": str(url or "")[:2000],
                "size": int(size or 0), "kind": kind, "created": time.time()}
        items.insert(0, item)
        _save("artifacts", items[:120])
        return item


def delete_artifact(artifact_id: str) -> bool:
    with _LOCK:
        items = artifacts()
        target = next((a for a in items if a.get("id") == artifact_id), None)
        if target is None:
            return False
        _save("artifacts", [a for a in items if a.get("id") != artifact_id])
    path = Path(target.get("path") or "")
    # Only remove a file the console itself owns. Reports in the shared reports
    # folder stay, because they are also listed in task history.
    try:
        if DOWNLOADS_DIR in path.resolve().parents and path.is_file():
            path.unlink()
    except Exception:
        pass
    return True


# ── work log: what the assistant actually did ───────────────────────────────

_WORK_STATUSES = ("running", "done", "failed", "skipped")


def work_log(limit: int = 120) -> list[dict]:
    """Recent tool/task runs, newest first. Every surface reads the same log."""
    data = _doc("worklog", [])
    rows = data if isinstance(data, list) else []
    try:
        limit = max(1, min(300, int(limit)))
    except (TypeError, ValueError):
        limit = 120
    return rows[:limit]


def log_work(title: str, detail: str = "", steps=None, status: str = "done",
             source: str = "desktop", task_id: str = "", result: str = "") -> dict:
    """Record one finished piece of work in a single call."""
    with _LOCK:
        rows = work_log(300)
        now = time.time()
        step_list = [_clean(step, 400) for step in (steps or [])
                     if str(step or "").strip()][:40]
        entry = {
            "id": _new_id("w"),
            "title": _clean(title, 160) or "Task",
            "detail": _clean(detail, 2000),
            "steps": step_list,
            "status": status if status in _WORK_STATUSES else "done",
            "source": _clean(source, 40) or "desktop",
            "task_id": _clean(task_id, 80),
            "result": _clean(result, 2000),
            "created": now,
            "updated": now,
        }
        rows.insert(0, entry)
        _save("worklog", rows[:200])
        return entry


def begin_work(title: str, source: str = "desktop", task_id: str = "") -> str:
    """Start a log entry and return its id so steps can be added as work runs."""
    return log_work(title, status="running", source=source, task_id=task_id)["id"]


def step_work(work_id: str, text: str) -> dict | None:
    """Add one explanation line to a running work entry."""
    with _LOCK:
        rows = work_log(300)
        for entry in rows:
            if entry.get("id") != work_id:
                continue
            steps = entry.get("steps")
            if not isinstance(steps, list):
                steps = []
            steps.append(_clean(text, 400))
            entry["steps"] = steps[-40:]
            entry["updated"] = time.time()
            _save("worklog", rows)
            return dict(entry)
    return None


def finish_work(work_id: str, result: str = "", status: str = "done") -> dict | None:
    """Close a running entry with the outcome the user can see and hear."""
    with _LOCK:
        rows = work_log(300)
        for entry in rows:
            if entry.get("id") != work_id:
                continue
            entry["status"] = status if status in _WORK_STATUSES else "done"
            entry["result"] = _clean(result, 2000)
            entry["updated"] = time.time()
            _save("worklog", rows)
            return dict(entry)
    return None


def clear_work_log() -> int:
    """Delete the recorded work history."""
    with _LOCK:
        count = len(work_log(300))
        _save("worklog", [])
        return count


# ── settings ─────────────────────────────────────────────────────────────────

def settings() -> dict:
    from memory.config_manager import get_hud_style, get_plugin_config
    out = dict(DEFAULT_SETTINGS)
    actions = dict(DEFAULT_SETTINGS["gesture_actions"])
    try:
        out.update({k: v for k, v in get_plugin_config("console").items()
                    if k in DEFAULT_SETTINGS})
    except Exception:
        pass
    saved_actions = out.get("gesture_actions")
    if isinstance(saved_actions, dict):
        actions.update({k: v for k, v in saved_actions.items() if k in actions})
    out["gesture_actions"] = actions
    try:
        style = get_hud_style()
        out["hud_style"] = {"core": "core", "dual": "dual"}.get(style, "face")
    except Exception:
        pass
    return out


def update_settings(**fields) -> dict:
    from memory.config_manager import save_hud_style, save_plugin_config
    with _LOCK:
        merged = settings()
        for key in DEFAULT_SETTINGS:
            if key in fields and fields[key] is not None:
                if key == "gesture_actions" and isinstance(fields[key], dict):
                    actions = dict(merged["gesture_actions"])
                    for gesture, action in fields[key].items():
                        if gesture in actions and str(action) in _SAFE_ACTIONS:
                            actions[gesture] = str(action)
                    merged["gesture_actions"] = actions
                elif key == "mode":
                    merged["mode"] = str(fields[key]) if str(fields[key]) in (
                        "agent", "chat", "jarvis") else "agent"
                elif key == "hud_style":
                    merged["hud_style"] = str(fields[key]) if str(fields[key]) in (
                        "face", "core", "dual") else "face"
                elif key == "gesture_sensitivity":
                    try:
                        merged[key] = max(0.0, min(1.0, float(fields[key])))
                    except (TypeError, ValueError):
                        pass
                else:
                    merged[key] = bool(fields[key])
        save_plugin_config("console", {k: v for k, v in merged.items()
                                       if k in DEFAULT_SETTINGS})
        if merged.get("hud_style"):
            try:
                save_hud_style(merged["hud_style"])
            except Exception:
                pass
        return merged


def gesture_action(gesture: str) -> str:
    """The action mapped to a recognised gesture, never an arbitrary command."""
    key = str(gesture or "").strip().lower().replace(" ", "_")
    action = settings()["gesture_actions"].get(key, "none")
    return action if action in _SAFE_ACTIONS else "none"


def snapshot() -> dict:
    """One payload for the PWA and the APK."""
    return {
        "mode": settings().get("mode", "agent"),
        "settings": settings(),
        "daily_tasks": _daily_rules(),
        "todos": todos(),
        "notes": notes(),
        "reminders": reminders(),
        "sessions": sessions(),
        "artifacts": artifacts(),
        "work_log": work_log(),
        "gestures": gesture_status(),
        "gesture_scene": gesture_scene(),
        "devices": _devices_snapshot(),
        "server_time": time.time(),
    }


def _devices_snapshot() -> dict:
    """Redacted paired-device view for the desktop console and the phone.

    A failure in the device view must never break the rest of the console, so
    this is deliberately best-effort and never exposes credential material.
    """
    try:
        from core import devices
        return devices.summary()
    except Exception:
        return {"devices": 0, "credentials": "omitted", "note": "device view unavailable"}


# ── gesture runtime state (in-memory, owned by the active surface) ───────────
_GESTURE_STATE = {
    "camera": "off",       # off | starting | running | error
    "proximity": "off",
    "last": "none",
    "count": 0,
    "message": "Gestures offline",
    "at": 0.0,
}
# A read-only copy of the worker-thread gesture scene. It is deliberately a
# small JSON shape: the Qt stage, PWA and assistant can all show it without
# importing the gesture engine or touching a camera frame.
_GESTURE_SCENE: dict = {}


def gesture_scene() -> dict:
    with _LOCK:
        return dict(_GESTURE_SCENE)


def set_gesture_scene(snapshot: dict | None) -> dict:
    """Publish a thin copy of the live gesture scene; never holds Qt or frames."""
    with _LOCK:
        _GESTURE_SCENE.clear()
        if isinstance(snapshot, dict):
            cards = [dict(c) for c in (snapshot.get("cards") or [])[:40]
                     if isinstance(c, dict)]
            hands = [dict(h) for h in (snapshot.get("hands") or [])[:2]
                     if isinstance(h, dict)]
            events = [dict(e) for e in (snapshot.get("events") or [])[-12:]
                      if isinstance(e, dict)]
            counts = {str(k): int(v) for k, v in
                      (snapshot.get("counts") or {}).items()
                      if isinstance(v, (int, float))}
            _GESTURE_SCENE.update({
                "cards": cards,
                "hands": hands,
                "events": events,
                "counts": counts,
                "drag": str(snapshot.get("drag") or ""),
                "world": dict(snapshot.get("world")) if isinstance(snapshot.get("world"), dict) else None,
                "reader": dict(snapshot.get("reader")) if isinstance(snapshot.get("reader"), dict) else None,
                "summary": dict(snapshot.get("summary")) if isinstance(snapshot.get("summary"), dict) else None,
                "at": time.time(),
            })
        return dict(_GESTURE_SCENE)


def gesture_status() -> dict:
    with _LOCK:
        return dict(_GESTURE_STATE, at=float(_GESTURE_STATE.get("at") or 0))


def set_gesture_status(**fields) -> dict:
    with _LOCK:
        for key in ("camera", "proximity", "last", "count", "message"):
            if key in fields:
                _GESTURE_STATE[key] = fields[key]
        if "last" in fields or "count" in fields:
            _GESTURE_STATE["at"] = time.time()
        return dict(_GESTURE_STATE)


def note_gesture(gesture: str, action: str = "") -> dict:
    """Record a recognised gesture and return the mapped, allow-listed action."""
    with _LOCK:
        _GESTURE_STATE["last"] = str(gesture or "none")[:40]
        _GESTURE_STATE["count"] = int(_GESTURE_STATE.get("count") or 0) + 1
        _GESTURE_STATE["at"] = time.time()
        _GESTURE_STATE["message"] = f"{_GESTURE_STATE['last']} → {action or gesture}"
        return dict(_GESTURE_STATE)


class ConsoleStore:
    """A small object facade for callers that prefer store() over module calls."""

    def snapshot(self): return snapshot()
    def settings(self): return settings()
    def update_settings(self, **kw): return update_settings(**kw)
    def daily_tasks(self): return _daily_rules()
    def add_daily_task(self, *a, **kw): return add_daily_task(*a, **kw)
    def update_daily_task(self, *a, **kw): return update_daily_task(*a, **kw)
    def delete_daily_task(self, tid): return delete_daily_task(tid)
    def run_daily_task(self, tid): return run_daily_task(tid)
    def notes(self): return notes()
    def add_note(self, *a, **kw): return add_note(*a, **kw)
    def update_note(self, *a, **kw): return update_note(*a, **kw)
    def delete_note(self, nid): return delete_note(nid)
    def todos(self): return todos()
    def add_todo(self, text): return add_todo(text)
    def toggle_todo(self, tid, done=None): return toggle_todo(tid, done)
    def delete_todo(self, tid): return delete_todo(tid)
    def reminders(self): return reminders()
    def add_reminder(self, text, at): return add_reminder(text, at)
    def delete_reminder(self, rid): return delete_reminder(rid)
    def sessions(self): return sessions()
    def record_session(self, *a, **kw): return record_session(*a, **kw)
    def delete_session(self, sid): return delete_session(sid)
    def clear_sessions(self): return clear_sessions()
    def import_summaries(self): return import_summaries()
    def artifacts(self): return artifacts()
    def record_artifact(self, *a, **kw): return record_artifact(*a, **kw)
    def delete_artifact(self, aid): return delete_artifact(aid)
    def work_log(self, limit=120): return work_log(limit)
    def log_work(self, *a, **kw): return log_work(*a, **kw)
    def begin_work(self, *a, **kw): return begin_work(*a, **kw)
    def step_work(self, wid, text): return step_work(wid, text)
    def finish_work(self, wid, result="", status="done"):
        return finish_work(wid, result, status)
    def clear_work_log(self): return clear_work_log()
    def gesture_status(self): return gesture_status()
    def set_gesture_status(self, **kw): return set_gesture_status(**kw)
    def note_gesture(self, gesture, action=""): return note_gesture(gesture, action)
    def gesture_scene(self): return gesture_scene()
    def set_gesture_scene(self, snapshot=None): return set_gesture_scene(snapshot)


def store() -> ConsoleStore:
    global _STORE
    if _STORE is None:
        _STORE = ConsoleStore()
    return _STORE
