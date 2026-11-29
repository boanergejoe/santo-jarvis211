"""Inspect and change the central permission policy.

This is the user-facing side of ``core.access_policy``. Reads are instant.
Every write is parked behind ``core.confirm.request``: the model cannot grant
itself permission by adding ``confirmed=yes`` to a tool argument, and there is
no remembered approval — each change needs its own button press.
"""
from __future__ import annotations

import re
import threading
import time

from core import access_policy, confirm, outcome
from memory import config_manager

PLUGIN = {
    "name": "permission_policy",
    "description": (
        "Inspect and change S.A.N.T.O's central access policy — who may run which "
        "tools. Use for 'security policy', 'show permission rules', 'make phone "
        "commands require confirmation', 'deny background agents access to files', "
        "'add a permission rule' or 'test whether a tool is allowed'. Never use this "
        "to bypass a confirmation; policy changes always need an on-screen Yes."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "status | list | set_default | set_source | add_rule | remove_rule | test",
            },
            "source": {"type": "STRING", "description": "voice | desktop_ui | phone | gateway | routine | background | *"},
            "tool": {"type": "STRING", "description": "Tool name, or * for every tool."},
            "action_name": {"type": "STRING", "description": "Tool action, or * for every action."},
            "decision": {"type": "STRING", "description": "allow | confirm | deny"},
            "rule_id": {"type": "STRING", "description": "Index of a rule in 'list', for remove_rule."},
        },
        "required": ["action"],
    },
}

_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")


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


def _write(title: str, detail: str, values: dict) -> str:
    """Park a config change behind a fresh, single-use confirmation."""
    key = f"policy-edit:{time.monotonic_ns()}"
    return confirm.request(
        key=key, title=title, detail=detail[:400],
        run=lambda: (_save(values), "Permission policy updated.")[1],
    )


def _save(values: dict) -> None:
    try:
        config_manager.save_plugin_config(access_policy.NAMESPACE, values)
    except Exception as e:
        print(f"[Policy] could not save: {e}")


def _valid_name(value, allow_star: bool = True) -> str:
    text = str(value or "").strip().lower()
    if allow_star and text == "*":
        return text
    return text if _NAME.match(text) else ""


def _rule_text(rule: dict) -> str:
    return (f"{rule.get('source', '*')} → {rule.get('tool', '*')} "
            f"({rule.get('action', '*')}) = {rule.get('decision', '?')}")


def _status_text() -> str:
    s = access_policy.status()
    lines = [
        f"enabled: {s['enabled']} · version: {s['version']} · default: {s['default']}",
        "source defaults: " + ", ".join(f"{k}={v}" for k, v in s["sources"].items()),
        f"rules: {s['rules']} · audit: {'on' if s['audit'] else 'off'}",
    ]
    return "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        a = dict(parameters or {})
        action = str(a.get("action") or "status").strip().lower()

        if action == "status":
            text = _status_text()
            _show(player, "Permission policy", text)
            return outcome.done("permission_policy", enabled=access_policy.load_config()["enabled"],
                                rules=access_policy.status()["rules"], default=access_policy.status()["default"])

        cfg = access_policy.load_config()

        if action == "list":
            rules = cfg["rules"]
            text = "\n".join(f"{i}. {_rule_text(r)}" for i, r in enumerate(rules)) or "No rules; defaults apply."
            _show(player, "Permission rules", text)
            return outcome.done("permission_policy_list", count=len(rules))

        if action == "test":
            d = access_policy.decide(a.get("source") or "voice", a.get("tool") or "unknown",
                                     {"action": a.get("action_name") or a.get("action") or "test"})
            return outcome.done("permission_policy_test", decision=d.decision,
                                reason=d.reason, source=d.source, tool=d.tool)

        if action == "set_default":
            value = str(a.get("decision") or "").strip().lower()
            if value not in access_policy.DECISIONS:
                return outcome.ask("permission_policy", "should the default be allow, confirm or deny?")
            if value == cfg["default"]:
                return outcome.done("permission_policy", default=value, changed=False)
            return _write(f"Set policy default to {value}?", f"Current default is {cfg['default']}.",
                          {"default": value})

        if action == "set_source":
            source = access_policy.normalise_source(a.get("source"))
            value = str(a.get("decision") or "").strip().lower()
            if value not in access_policy.DECISIONS:
                return outcome.ask("permission_policy", "should that source be allow, confirm or deny?")
            if cfg["sources"].get(source) == value:
                return outcome.done("permission_policy", source=source, decision=value, changed=False)
            sources = dict(cfg["sources"])
            sources[source] = value
            return _write(f"Set {source} to {value}?",
                          f"Source default changes from {cfg['sources'].get(source)} to {value}.",
                          {"sources": sources})

        if action == "add_rule":
            source = _valid_name(a.get("source")) if str(a.get("source") or "*").strip() != "*" else "*"
            tool = _valid_name(a.get("tool"))
            action_name = _valid_name(a.get("action_name"))
            value = str(a.get("decision") or "").strip().lower()
            if not (source and tool and action_name) or value not in access_policy.DECISIONS:
                return outcome.failed("permission_policy",
                                      "add_rule needs source, tool, action_name and decision "
                                      "(allow | confirm | deny); names may be *")
            rule = {"source": source, "tool": tool, "action": action_name, "decision": value}
            rules = list(cfg["rules"]) + [rule]
            rule.setdefault("note", "")
            rules[-1] = rule
            return _write("Add permission rule?", _rule_text(rule), {"rules": rules})

        if action == "remove_rule":
            try:
                index = int(a.get("rule_id"))
            except (TypeError, ValueError):
                return outcome.failed("permission_policy", "remove_rule needs the numeric index from 'list'")
            if index < 0 or index >= len(cfg["rules"]):
                return outcome.failed("permission_policy", "no rule with that index")
            rule = cfg["rules"][index]
            rules = [r for i, r in enumerate(cfg["rules"]) if i != index]
            return _write("Remove permission rule?", _rule_text(rule), {"rules": rules})

        return outcome.failed("permission_policy", f"unknown action '{action}'")
    except Exception as e:
        return outcome.failed("permission_policy", f"policy action failed: {e}")
