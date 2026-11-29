"""Home Assistant control — real REST only, no demo entities.

The reference app shipped a fake offline light list. This plugin refuses to
claim any device it has not actually discovered from a configured Home
Assistant instance, and never sends the bearer token back to the UI.
"""
from __future__ import annotations

from urllib.parse import urlparse

from memory import config_manager
from plugins import _store

_NS = "smart_home"

PLUGIN_SETTINGS = {
    "namespace": _NS,
    "title": "SMART HOME — HOME ASSISTANT",
    "fields": [
        {"key": "url", "label": "Home Assistant URL", "type": "text",
         "placeholder": "https://home.example.org"},
        {"key": "token", "label": "Long-lived access token", "type": "password"},
        {"key": "allow_http_lan", "label": "Allow plain HTTP on a private LAN", "type": "toggle",
         "default": False},
        {"key": "verify_tls", "label": "Verify HTTPS certificate", "type": "toggle",
         "default": True},
    ],
}

PLUGIN = {
    "name": "smart_home",
    "description": (
        "Control a configured Home Assistant. Use for 'discover my smart home "
        "devices', 'turn on the kitchen light', 'toggle the fan'. Requires the "
        "Home Assistant URL and a long-lived token in Plugin Settings. Without "
        "a live discovery result this tool reports no devices; it never invents "
        "demo entities."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "discover, list, turn_on, turn_off or toggle"},
            "entity_id": {"type": "STRING", "description": "Entity from the last discovery."},
            "name": {"type": "STRING", "description": "Friendly name to match from discovery."},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Home Assistant discovery and on/off control (configured only).",
}


def _base_url() -> str:
    cfg = config_manager.get_plugin_config(_NS)
    raw = str(cfg.get("url") or "").strip().rstrip("/")
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.username or parsed.password or parsed.path not in ("", "/"):
        return ""
    if parsed.scheme == "https":
        return raw
    if parsed.scheme == "http" and cfg.get("allow_http_lan") is True:
        host = (parsed.hostname or "").lower()
        private_172 = False
        if host.startswith("172."):
            parts = host.split(".")
            if len(parts) >= 2 and parts[1].isdigit():
                private_172 = 16 <= int(parts[1]) <= 31
        if host in ("localhost", "127.0.0.1", "::1") or host.startswith(("192.168.", "10.")) \
                or private_172:
            return raw
    return ""


def _headers() -> dict:
    token = str(config_manager.get_plugin_setting(_NS, "token", "") or "").strip()
    return {"Authorization": f"Bearer {token}", "Accept": "application/json"} if token else {}


def _verify() -> bool:
    cfg = config_manager.get_plugin_config(_NS)
    return cfg.get("verify_tls") is not False


def _discover():
    import requests

    base = _base_url()
    if not base or not _headers():
        return None, "Home Assistant is not configured; set URL and token in Plugin Settings."
    try:
        reply = requests.get(base + "/api/states", headers=_headers(),
                             timeout=8, verify=_verify())
        reply.raise_for_status()
        data = reply.json()
    except Exception as exc:
        return None, f"Home Assistant discovery failed: {type(exc).__name__}"
    if not isinstance(data, list):
        return None, "Home Assistant returned no entity list."
    entities = []
    for row in data:
        if not isinstance(row, dict) or not str(row.get("entity_id") or ""):
            continue
        attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
        entities.append({"entity_id": str(row["entity_id"]),
                         "name": str(attrs.get("friendly_name") or row["entity_id"]),
                         "state": str(row.get("state") or "unknown")})
    _store.save(_NS, "entities", entities)
    return entities, ""


def _match(entities: list[dict], params: dict) -> dict | None:
    eid = str(params.get("entity_id") or "").strip().lower()
    if eid:
        return next((e for e in entities if e["entity_id"].lower() == eid), None)
    name = " ".join(_store.words(params.get("name")))
    if not name:
        return None
    return next((e for e in entities if name in " ".join(_store.words(e["name"]))), None)


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = dict(parameters or {})
        action = str(p.get("action") or "list").strip().lower()

        if action in ("discover", "refresh"):
            entities, error = _discover()
            if error:
                return f"Sir, {error}"
            _store.show_content(player, "SMART HOME — DISCOVERED",
                                "\n".join(f"{e['entity_id']} — {e['name']} [{e['state']}]"
                                          for e in entities[:100]))
            return f"Sir, I found {len(entities)} real Home Assistant entities."

        entities = _store.load(_NS, "entities", [])
        if action == "list":
            if not entities:
                return ("Sir, no devices have been discovered yet. Say 'discover my smart home "
                        "devices' first.")
            _store.show_content(player, "SMART HOME — KNOWN",
                                "\n".join(f"{e['entity_id']} — {e['name']} [{e['state']}]"
                                          for e in entities[:100]))
            return f"Sir, {len(entities)} discovered entities are on screen."

        if action in ("turn_on", "turn_off", "toggle"):
            target = _match(entities, p)
            if target is None:
                return ("Sir, that is not in the last discovery. Say 'discover my smart home "
                        "devices' first, then name an entity from the list.")
            domain = target["entity_id"].split(".", 1)[0]
            service = ("toggle" if action == "toggle"
                       else "turn_on" if action == "turn_on" else "turn_off")
            import requests

            base = _base_url()
            if not base or not _headers():
                return "Sir, Home Assistant is not configured; check Plugin Settings."
            try:
                reply = requests.post(f"{base}/api/services/{domain}/{service}",
                                      headers=_headers(), json={"entity_id": target["entity_id"]},
                                      timeout=8, verify=_verify())
                reply.raise_for_status()
            except Exception as exc:
                return f"Sir, Home Assistant rejected the command: {type(exc).__name__}"
            return f"Sir, {service.replace('_', ' ')} sent for {target['name']}."

        return f"Sir, unknown smart-home action '{action}'."
    except Exception as exc:
        print(f"[smart_home] failed: {type(exc).__name__}: {exc}")
        return "Sir, the smart-home command could not be completed."
