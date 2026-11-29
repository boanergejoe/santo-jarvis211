"""Manage file-change events that can drive event-triggered routines.

No watcher package: ``core.automation.FileWatcher`` polls ``Path.stat()`` on a
worker thread. Folder changes are confirm-gated, because adding a folder means
future automation will react to it; reading status never writes anything.
"""
from __future__ import annotations

import time

from core import automation, confirm, event_bus, outcome
from memory import config_manager

PLUGIN = {
    "name": "event_file",
    "description": (
        "Manage the folders that trigger automation when a file changes. Use for "
        "'which folders are watched', 'watch my Downloads folder', 'stop watching "
        "<folder>' or 'automation status'. Adding or removing a folder needs an "
        "on-screen confirmation. This plugin never reads or sends file contents."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "status | list_folders | add_folder | remove_folder | start | stop",
            },
            "folder": {"type": "STRING", "description": "Absolute folder path for add/remove."},
        },
        "required": ["action"],
    },
}


def _log(player, text: str) -> None:
    if player is not None:
        try:
            player.write_log(f"S.A.N.T.O: {text}")
        except Exception:
            pass


def _show(player, title: str, text: str) -> None:
    if player is not None:
        try:
            player.show_content(title, text)
        except Exception:
            pass


def _folders() -> list[str]:
    watch = dict(event_bus.load_config().get("file_watch") or {})
    return [str(f) for f in (watch.get("folders") or [])]


def _write(title: str, detail: str, watch: dict) -> str:
    key = f"file-watch:{time.monotonic_ns()}"
    return confirm.request(
        key=key, title=title, detail=detail[:400],
        run=lambda: (config_manager.save_plugin_config(event_bus.NAMESPACE, {"file_watch": watch}),
                     "File watch settings updated.")[1],
    )


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        a = dict(parameters or {})
        action = str(a.get("action") or "status").strip().lower()
        cfg = event_bus.load_config()
        watch = dict(cfg.get("file_watch") or {})
        folders = _folders()
        status = automation.status()

        if action == "status":
            text = (f"event bus: {'on' if status['events']['enabled'] else 'off'} · "
                    f"file watcher: {'running' if status['file_watcher'] else 'stopped'} · "
                    f"event routines: {status['routines']}\n"
                    f"watched folders: {len(folders)}\n"
                    f"last event: {status['events']['last_type'] or 'none'}")
            _show(player, "Automation", text)
            return outcome.done("event_file", watcher="running" if status["file_watcher"] else "stopped",
                                folders=len(folders), events=status["events"]["last_type"] or None)

        if action == "list_folders":
            text = "\n".join(f"{i}. {f}" for i, f in enumerate(folders)) or "No folders are watched."
            _show(player, "Watched folders", text)
            return outcome.done("event_file", folders=len(folders))

        if action in ("add_folder", "remove_folder"):
            from pathlib import Path
            folder = str(a.get("folder") or "").strip()
            if not folder:
                return outcome.failed("event_file", "give the folder path")
            path = Path(folder).expanduser()
            if action == "add_folder":
                if not path.is_dir():
                    return outcome.failed("event_file", "that folder does not exist on this machine")
                folder = str(path.resolve())
                if folder in folders:
                    return outcome.done("event_file", folder=folder, changed=False)
                updated = folders + [folder]
                return _write(f"Watch {path.name}?", f"Automation will react to file changes in {folder}.",
                              {**watch, "folders": updated})
            if folder not in folders:
                return outcome.failed("event_file", "that folder is not being watched")
            updated = [f for f in folders if f != folder]
            return _write(f"Stop watching {folder}?", "Future file changes there will no longer trigger routines.",
                          {**watch, "folders": updated})

        if action == "start":
            if status["file_watcher"]:
                return outcome.done("event_file", watcher="already running")
            if not folders:
                return outcome.failed("event_file", "no folders are configured — add one first")
            automation.attach(player=player, log=lambda msg: _log(player, msg))
            return outcome.started("event_file", watcher="starting")

        if action == "stop":
            automation.stop()
            return outcome.done("event_file", watcher="stopped")

        return outcome.failed("event_file", f"unknown action '{action}'")
    except Exception as e:
        return outcome.failed("event_file", f"file automation failed: {e}")
