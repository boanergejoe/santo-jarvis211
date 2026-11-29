"""Optional Telegram question bridge with a hard allow-list.

This is not a remote terminal for arbitrary tools. It polls a configured bot,
accepts only chat IDs the user listed in Plugin Settings, and answers questions
through core.gemini. No computer-control action can be triggered from Telegram.
"""
from __future__ import annotations

import threading

from core import gemini
from memory import config_manager

_NS = "telegram_bridge"
_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()

PLUGIN_SETTINGS = {
    "namespace": _NS,
    "title": "TELEGRAM BRIDGE — ALLOW-LIST ONLY",
    "fields": [
        {"key": "bot_token", "label": "Bot token from BotFather", "type": "password"},
        {"key": "allowed_chat_ids", "label": "Allowed chat IDs (comma-separated)", "type": "text"},
        {"key": "interval_seconds", "label": "Poll interval, 5-60", "type": "text", "default": "15"},
    ],
}

PLUGIN = {
    "name": "telegram_bridge",
    "description": (
        "Optionally answer questions from a whitelisted Telegram chat. Use for "
        "'start the Telegram bridge', 'stop the Telegram bridge', 'show Telegram "
        "bridge status'. Requires a bot token and allowed chat IDs in Plugin "
        "Settings. This bridge never runs computer tools or accepts commands "
        "from unknown chats."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start, stop or status"},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Allow-listed Telegram question bridge (no remote tool control).",
}


def _config() -> dict:
    cfg = config_manager.get_plugin_config(_NS)
    allowed = [x.strip() for x in str(cfg.get("allowed_chat_ids") or "").split(",") if x.strip()]
    try:
        interval = min(60, max(5, int(cfg.get("interval_seconds") or 15)))
    except (TypeError, ValueError):
        interval = 15
    return {"token": str(cfg.get("bot_token") or "").strip(),
            "allowed": set(allowed), "interval": interval}


def _api(cfg: dict, method: str, payload: dict | None = None) -> dict | None:
    import requests

    url = f"https://api.telegram.org/bot{cfg['token']}/{method}"
    try:
        reply = requests.post(url, json=payload or {}, timeout=20)
        reply.raise_for_status()
        data = reply.json()
        return data if isinstance(data, dict) and data.get("ok") else None
    except Exception as exc:
        print(f"[telegram_bridge] {method} failed: {type(exc).__name__}: {exc}")
        return None


def _send(cfg: dict, chat_id, text: str) -> None:
    _api(cfg, "sendMessage", payload={"chat_id": chat_id, "text": text[:3500]})


def _poll(cfg: dict, player=None) -> None:
    offset = 0
    while not _stop.is_set():
        data = _api(cfg, "getUpdates", {"offset": offset, "timeout": 10})
        updates = data.get("result") if data else []
        for update in updates if isinstance(updates, list) else []:
            try:
                offset = max(offset, int(update.get("update_id") or 0) + 1)
                msg = update.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id") or "")
                text = str(msg.get("text") or "").strip()
                if chat_id not in cfg["allowed"] or not text:
                    continue
                if player:
                    try:
                        player.write_log(f"S.A.N.T.O: Telegram question from {chat_id}")
                    except Exception:
                        pass
                if text.lower() in ("/ping", "/status"):
                    _send(cfg, chat_id, "S.A.N.T.O bridge online. Questions only; no computer tools.")
                    continue
                if text.lower().startswith("/ask "):
                    text = text[5:].strip()
                elif text.startswith("/"):
                    _send(cfg, chat_id, "Only /ping, /status and /ask <question> are accepted.")
                    continue
                answer = ""
                try:
                    answer = str(gemini.text(
                        "Answer briefly and honestly. The user wrote over Telegram: " + text[:3000],
                        tier=gemini.FAST, timeout_ms=30_000, default="") or "").strip()
                except Exception as exc:
                    print(f"[telegram_bridge] model failed: {type(exc).__name__}: {exc}")
                _send(cfg, chat_id, answer or "Sir, I could not answer that just now.")
            except Exception as exc:
                print(f"[telegram_bridge] update failed: {type(exc).__name__}: {exc}")


def run(parameters: dict, player=None, session_memory=None) -> str:
    global _thread
    try:
        action = str(dict(parameters or {}).get("action") or "status").strip().lower()
        if action == "start":
            cfg = _config()
            if not cfg["token"]:
                return "Sir, set a Telegram bot token in Plugin Settings first."
            if not cfg["allowed"]:
                return "Sir, add at least one allowed chat ID in Plugin Settings first."
            with _lock:
                if _thread is not None and _thread.is_alive():
                    return "Sir, the Telegram bridge is already running."
                _stop.clear()
                _thread = threading.Thread(target=_poll, args=(cfg, player),
                                           daemon=True, name="telegram-bridge")
                _thread.start()
            return (f"Sir, the Telegram bridge is running for {len(cfg['allowed'])} allowed "
                    "chat(s). Computer tools are not exposed.")
        if action == "stop":
            with _lock:
                _stop.set()
                running = _thread is not None and _thread.is_alive()
                _thread = None
            return ("Sir, the Telegram bridge stopped." if running
                    else "Sir, the Telegram bridge was not running.")
        with _lock:
            running = _thread is not None and _thread.is_alive()
        cfg = _config()
        return (f"Sir, the Telegram bridge is {'running' if running else 'off'}, "
                f"with {len(cfg['allowed'])} allowed chat(s).")
    except Exception as exc:
        print(f"[telegram_bridge] failed: {type(exc).__name__}: {exc}")
        return "Sir, the Telegram bridge could not be changed."
