"""Extension marketplace: verify signed manifests and stage them locally.

Staging never auto-loads a plugin; existing plugins are unchanged.
"""
from __future__ import annotations

import json
import time

from core import confirm, extensions, outcome

PLUGIN = {
    "name": "extensions",
    "description": (
        "Check the signed-extension catalog, verify a manifest, or stage a verified local "
        "package. Use for 'extension status', 'verify this extension manifest' or 'stage this "
        "signed package'. Verification fails closed without a user-owned publisher key and "
        "staging never loads a plugin automatically."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "catalog", "verify", "install"],
                       "description": "status (default), catalog, verify, install"},
            "manifest": {"type": "STRING", "description": "Manifest as JSON text"},
            "path": {"type": "STRING", "description": "Local package folder for install"},
        },
        "required": [],
    },
}


def _show(player, title, text):
    if player:
        try:
            player.show_content(title, str(text)[:4000])
        except Exception:
            pass


def _render(rows: list[dict]) -> str:
    lines = [f"{r['name']} v{r.get('version', '0')} — {r.get('trust')} "
             f"loaded={str(r.get('loaded', False)).lower()}" for r in rows]
    return "\n".join(lines) or "No staged extension packages."


def _manifest(text: str) -> tuple[dict | None, str]:
    try:
        data = json.loads(text)
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"
    return (data, "") if isinstance(data, dict) else (None, "manifest is not an object")


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    try:
        if action in ("status", "catalog"):
            rows = extensions.catalog()
            _show(player, "Extension catalog", _render(rows))
            return extensions.status_line()

        if action == "verify":
            manifest, error = _manifest(str(params.get("manifest") or ""))
            if manifest is None:
                return outcome.failed("extensions", "invalid manifest", reason=error)
            result = extensions.verify_manifest(manifest)
            return (outcome.done("extensions_verify", valid="true",
                                 name=result.get("name", ""))
                    if result["valid"] else
                    outcome.unverified("extensions", result["reason"]))

        if action == "install":
            manifest, error = _manifest(str(params.get("manifest") or ""))
            if manifest is None:
                return outcome.failed("extensions", "invalid manifest", reason=error)
            path = str(params.get("path") or "").strip()
            if not path:
                return outcome.ask("extensions", "Which local package folder?")
            check = extensions.verify_package(path, manifest)
            if not check["valid"]:
                return outcome.unverified("extensions", check["reason"])

            def work():
                result = extensions.install(path, manifest)
                if not result.get("valid"):
                    return outcome.failed("extensions_install", result["reason"])
                _show(player, "Extension staged",
                      f"{result['name']} v{result['version']} staged at "
                      f"{result['staged_at']}\n{result['note']}")
                return outcome.done("extensions_install", name=result["name"],
                                    loaded="false")

            return confirm.request(
                key=f"extensions:install:{check.get('name')}:{time.time_ns()}",
                title=f"Stage verified extension {check.get('name')}?",
                detail=("The signature and every file digest matched. Staging copies files "
                        "locally and does NOT load a plugin or contact a server.")[:400],
                run=work)

        return outcome.failed("extensions", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("extensions", f"{type(e).__name__}: {e}")
