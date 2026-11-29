"""One decision point for whether a tool may run, and where the answer comes from.

WHY THIS EXISTS
    ``core.confirm`` is the *mechanism* for asking a human. It is deliberately a
    primitive: it knows nothing about tools, sources or roles, and every call
    site decides for itself whether to use it. That worked while the number of
    gates was small, but it left no single place to answer questions like
    "what may a phone command do that a spoken one may not?" or "show me the
    whole access policy". This module is that place.

    It does NOT replace ``core.confirm`` and it does not execute anything. It
    decides ``allow`` / ``confirm`` / ``deny`` and hands the caller a typed
    result. A ``confirm`` decision is parked through the existing unforgeable
    gate — a model-written ``confirmed`` argument has no effect here.

DEFAULTS ARE PERMISSIVE ON PURPOSE
    Out of the box every source is allowed, so installing this authority changes
    nothing about how the assistant already behaves. Rules are opt-in through
    the ``permission_policy`` plugin (or the config namespace directly). A user
    who wants a low-privilege phone role can now have one; a user who does not
    is not suddenly asked to approve every reminder.

NO QT, NO MODEL, NO NETWORK
    Pure standard library, imported from worker threads and the event loop alike.
"""
from __future__ import annotations

import json
import secrets
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from memory import config_manager

NAMESPACE = "permission_policy"

DECISIONS = ("allow", "confirm", "deny")
SOURCES = ("voice", "desktop_ui", "phone", "gateway", "routine", "background")

# A source we do not recognise is treated as the most conservative known one.
UNKNOWN_SOURCE = "gateway"

DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "version": 1,
    "default": "allow",
    "sources": {name: "allow" for name in SOURCES},
    "rules": [],
    "audit": True,
}

_PRIORITY = {"deny": 0, "confirm": 1, "allow": 2}
_audit_lock = threading.Lock()

# Trusted source of the CURRENT call. This is set by the orchestrator at an
# ingress (voice mic, phone command, gateway, routine), never from tool
# arguments: a model-written ``source`` field is just data and cannot change it.
# A ContextVar keeps concurrent turns and worker threads from borrowing each
# other's role. Defaulting to voice preserves the existing behaviour.
_current_source: ContextVar[str] = ContextVar("santo_tool_source", default="voice")


@dataclass(frozen=True)
class Decision:
    decision: str
    reason: str
    key: str = ""
    source: str = ""
    tool: str = ""
    action: str = ""


@dataclass(frozen=True)
class GuardResult:
    """What a caller may do next.

    ``allowed`` is deliberately about *right now*: a ``confirm`` decision has
    parked the real callable behind the on-screen button and returns False so
    the caller cannot accidentally also run it inline.
    """

    allowed: bool
    response: str = ""
    decision: Decision | None = None


def load_config() -> dict:
    """Stored policy with defaults filled in. Never raises."""
    try:
        stored = config_manager.get_plugin_config(NAMESPACE)
    except Exception:
        stored = {}
    cfg = dict(DEFAULTS)
    if not isinstance(stored, dict):
        cfg["sources"] = {name: cfg["default"] for name in SOURCES}
        return cfg
    for key in ("enabled", "version", "default", "audit"):
        if key in stored:
            cfg[key] = stored[key]
    if cfg["default"] not in DECISIONS:
        cfg["default"] = "allow"
    # A global default is the starting point for EVERY source; an explicit
    # per-source entry then overrides just that one. This is what makes
    # "set_default deny" actually mean something without editing six keys.
    cfg["sources"] = {name: cfg["default"] for name in SOURCES}
    sources = stored.get("sources")
    if isinstance(sources, dict):
        for name in SOURCES:
            if sources.get(name) in DECISIONS:
                cfg["sources"][name] = sources[name]
    rules = stored.get("rules")
    if isinstance(rules, list):
        cfg["rules"] = [dict(r) for r in rules if isinstance(r, dict)]
    if cfg["default"] not in DECISIONS:
        cfg["default"] = "allow"
    cfg["enabled"] = bool(cfg["enabled"])
    cfg["audit"] = bool(cfg["audit"])
    return cfg


def normalise_source(source: str) -> str:
    value = str(source or "").strip().lower().replace("-", "_").replace(" ", "_")
    return value if value in SOURCES else UNKNOWN_SOURCE


def current_source() -> str:
    """The trusted source bound to this turn or worker."""
    return _current_source.get()


def set_source(source: str):
    """Bind a trusted source and return a token for :func:`reset_source`."""
    return _current_source.set(normalise_source(source))


def reset_source(token) -> None:
    """Undo a :func:`set_source` call."""
    _current_source.reset(token)


@contextmanager
def source_context(source: str):
    """Temporarily bind a trusted source (used around executor calls)."""
    token = set_source(source)
    try:
        yield
    finally:
        reset_source(token)


def action_of(tool: str, parameters: dict | None) -> str:
    """The action a policy rule should match, without trusting a free-form blob."""
    p = parameters if isinstance(parameters, dict) else {}
    for key in ("action", "action_name", "mode", "op"):
        value = str(p.get(key) or "").strip().lower()
        if value:
            return value[:64]
    return "*"


def _field(rule: dict, name: str) -> str:
    value = str(rule.get(name) or "*").strip().lower()
    return value or "*"


def _matches(rule: dict, source: str, tool: str, action: str) -> int | None:
    """Return a specificity score, or None when the rule does not apply."""
    rs, rt, ra = _field(rule, "source"), _field(rule, "tool"), _field(rule, "action")
    if rs != "*" and rs != source:
        return None
    if rt != "*" and rt != tool:
        return None
    if ra != "*" and ra != action:
        return None
    return (1 if rs != "*" else 0) + (1 if rt != "*" else 0) + (1 if ra != "*" else 0)


def decide(source: str, tool: str, parameters: dict | None = None,
           *, cfg: dict | None = None) -> Decision:
    """Allow, confirm or deny one tool call. Never raises."""
    src = normalise_source(source)
    name = str(tool or "").strip().lower()[:64] or "*"
    action = action_of(name, parameters)
    policy = cfg if isinstance(cfg, dict) else load_config()

    def result(value: str, reason: str) -> Decision:
        return Decision(value, reason[:240], source=src, tool=name, action=action)

    if not policy.get("enabled", True):
        return result("allow", "policy is switched off")
    if policy.get("default") not in DECISIONS:
        return result("allow", "no valid policy default")

    best: tuple[int, int, int, str] | None = None
    for index, rule in enumerate(policy.get("rules") or []):
        if not isinstance(rule, dict):
            continue
        score = _matches(rule, src, name, action)
        if score is None:
            continue
        value = str(rule.get("decision") or "").strip().lower()
        if value not in DECISIONS:
            continue
        # Most specific rule wins. At equal specificity deny beats confirm beats
        # allow, so a restrictive rule can never be watered down by a later one.
        candidate = (score, -_PRIORITY[value], -index, value)
        if best is None or candidate[:3] > best[:3]:
            best = candidate
    if best is not None:
        value = best[3]
        return result(value, f"matched a {value} rule for {name} ({action})")

    value = str((policy.get("sources") or {}).get(src) or policy.get("default") or "allow")
    if value not in DECISIONS:
        value = "allow"
    return result(value, f"source default for {src}")


def _audit_path() -> Path:
    return config_manager.CONFIG_DIR / "policy_audit.jsonl"


def _audit(decision: Decision) -> None:
    """Append a redacted decision line. Never record argument values."""
    try:
        path = _audit_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source": decision.source,
            "tool": decision.tool,
            "action": decision.action,
            "decision": decision.decision,
            "reason": decision.reason,
            "key": decision.key,
        }
        line = json.dumps(record, ensure_ascii=False, sort_keys=True)
        with _audit_lock, path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass  # auditing must never turn a decision into a failed tool call


def guard(source: str, tool: str, parameters: dict | None = None,
          run: Callable[[], str] | None = None,
          *, cfg: dict | None = None, audit: bool = True) -> GuardResult:
    """Decide and, for ``confirm``, park ``run`` behind the on-screen gate.

    Pass ``run=None`` when only the decision is wanted (management/test actions).
    """
    from core import confirm, outcome

    decision = decide(source, tool, parameters, cfg=cfg)
    if audit and (cfg is None or cfg.get("audit", True)):
        _audit(decision)

    if decision.decision == "allow":
        return GuardResult(True, "", decision)

    if decision.decision == "deny":
        return GuardResult(False, outcome.failed(
            tool or "tool", "not allowed: " + decision.reason,
            source=decision.source, rule=decision.action), decision)

    # Windows' monotonic clock has only millisecond resolution here, so two
    # prompts in one tick used to share a key. The random suffix keeps every
    # approval token distinct and unguessable on every OS.
    key = f"policy:{time.monotonic_ns()}-{secrets.token_hex(8)}"
    detail = f"{decision.source} → {decision.tool} ({decision.action}). {decision.reason}"
    try:
        response = confirm.request(
            key=key,
            title=f"Allow {decision.tool}?",
            detail=detail[:400],
            run=run or (lambda: "Nothing was done: no action was supplied."),
        )
    except Exception as e:
        response = outcome.failed(tool or "tool", f"confirmation unavailable: {e}")
    return GuardResult(False, response, Decision(
        "confirm", decision.reason, key=key,
        source=decision.source, tool=decision.tool, action=decision.action))


def rules_snapshot() -> list[dict]:
    """Live rules, names only, in config order. Never raises."""
    try:
        rules = load_config().get("rules") or []
    except Exception:
        return []
    out = []
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            continue
        out.append({
            "index": index,
            "source": str(rule.get("source") or "*")[:32],
            "tool": str(rule.get("tool") or "*")[:64],
            "action": str(rule.get("action") or "*")[:32],
            "decision": str(rule.get("decision") or "?")[:10],
        })
    return out


def status() -> dict:
    """A redacted summary for the security facade and the status plugin."""
    cfg = load_config()
    return {
        "enabled": cfg["enabled"],
        "version": cfg["version"],
        "default": cfg["default"],
        "sources": dict(cfg["sources"]),
        "rules": len(cfg["rules"]),
        "rules_list": rules_snapshot(),
        "audit": cfg["audit"],
        "audit_path": str(_audit_path()),
    }
