"""core/guardian.py — an independent security authority for every agent and tool.

WHY THIS IS NOT JUST ``core.access_policy``
    ``access_policy`` answers "what does this source may do?" from a stored policy
    the user can edit. That is the right place for preferences, but it is the
    wrong place for the rules that protect the policy itself: a policy file must
    never be able to switch off the thing that enforces it, and an agent must
    never be able to grant itself a permission.

    The Guardian is a second, independent authority with three properties the
    policy store does not have:

    1. Its baseline lives in CODE as frozen rules. No config key, tool argument
       or model message can edit, relax or reorder it. Stored policy can only
       make a decision MORE restrictive; it can never make one less restrictive.
    2. A global emergency stop is observable by every tool path. While it is
       engaged, every tool except a tiny read-only status set is denied.
    3. Every decision is written to a redacted JSONL audit. Argument *values*
       are never recorded — only the tool, action, source and decision.

    It executes nothing and creates no Qt object. ``guard()`` parks an action
    behind the existing unforgeable ``core.confirm`` gate when the baseline asks
    for approval; a model-written ``confirmed=yes`` still counts for nothing.

INTEGRATION
    ``main._execute_tool`` consults ``decide`` for hard denies. A ``confirm``
    decision there is left to the tool's own gate, because the conversation path
    needs to hand an asynchronous result back to the Live session.
    ``main._run_tool_for_plugin`` uses ``guard()``, which can safely park the
    whole callable. Both paths therefore pass through the same authority.
"""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core import access_policy, outcome

BASE_DIR = Path(__file__).resolve().parents[1]
STOP_PATH = BASE_DIR / "memory" / "guardian_state.json"
AUDIT_PATH = BASE_DIR / "memory" / "guardian_audit.jsonl"

# Tools that only read state and must stay available during an emergency stop.
READ_ONLY_DURING_STOP = frozenset({
    "system_health", "guardian_status", "system_status", "guardian",
})

_SECRETS = re.compile(r"(?i)(token|secret|password|api[_-]?key|authorization)")
_LOCK = threading.RLock()


@dataclass(frozen=True)
class Rule:
    """One immutable baseline rule. ``*`` matches any source/tool/action."""

    name: str
    source: str
    tool: str
    action: str
    decision: str
    reason: str


# Ordered by name only; evaluation uses most-restrictive-wins, so order can never
# be used to weaken a rule. These are the invariants of the environment: the
# guardian cannot be disabled, the audit cannot be erased through a tool, and a
# high-impact action always reaches a human.
BASELINE: tuple[Rule, ...] = (
    Rule("protect_guardian", "*", "guardian", "disable", "deny",
         "the guardian cannot be disabled by an agent or a tool"),
    Rule("protect_guardian", "*", "guardian", "weaken", "deny",
         "the guardian cannot be weakened by an agent or a tool"),
    Rule("protect_guardian", "*", "guardian", "set_default_allow", "deny",
         "the guardian baseline cannot be relaxed"),
    Rule("protect_policy", "*", "permission_policy", "disable", "deny",
         "the access policy cannot be switched off by an agent"),
    Rule("protect_policy", "*", "permission_policy", "set_default_allow", "deny",
         "the access policy default cannot be opened by an agent"),
    Rule("protect_audit", "*", "guardian", "clear_audit", "deny",
         "the security audit cannot be erased"),
    Rule("protect_audit", "*", "file_controller", "delete_audit", "deny",
         "the security audit cannot be erased"),
    Rule("protect_self", "*", "dev_agent", "rewrite_security", "deny",
         "an agent may never rewrite its own security controls"),
    Rule("protect_self", "*", "extension_install", "install_guardian_replacement", "deny",
         "the guardian cannot be replaced by an extension"),
    # High-impact operations. The tool's own confirmation gate and this rule
    # describe the same boundary; neither can be satisfied by a model token.
    Rule("confirm_destructive", "*", "file_controller", "delete", "confirm",
         "deleting a file needs a fresh yes/no"),
    Rule("confirm_shutdown", "*", "computer_settings", "shutdown", "confirm",
         "switching the machine off needs a fresh yes/no"),
    Rule("confirm_shutdown", "*", "computer_settings", "restart", "confirm",
         "restarting the machine needs a fresh yes/no"),
    Rule("confirm_messages", "*", "send_message", "send", "confirm",
         "sending a message needs a fresh yes/no"),
    Rule("confirm_mcp", "*", "mcp_tools", "call", "confirm",
         "calling an external MCP tool needs a fresh yes/no"),
    Rule("confirm_calendar", "*", "google_calendar", "write", "confirm",
         "writing to a calendar needs a fresh yes/no"),
    Rule("confirm_clone", "*", "voice_studio", "clone", "confirm",
         "cloning a voice needs a fresh yes/no"),
    Rule("confirm_trade", "*", "finance", "order", "confirm",
         "an order needs a fresh yes/no, even in paper trading"),
)

_RANK = {"deny": 0, "confirm": 1, "allow": 2}


def _field(value) -> str:
    text = str(value or "*").strip().lower()
    return text or "*"


def _matches(rule: Rule, source: str, tool: str, action: str) -> bool:
    return all(getattr(rule, name) == "*" or getattr(rule, name) == value
               for name, value in (("source", source), ("tool", tool),
                                   ("action", action)))


def _clean(text) -> str:
    """Bound and redact a reason before it reaches an audit or a caller."""
    raw = " ".join(str(text or "").split())
    raw = _SECRETS.sub(lambda m: m.group(1) + "=[redacted]", raw)
    return raw[:240]


# ── emergency stop ────────────────────────────────────────────────────────────
# Kept in memory AND on disk: a stop that only lives in RAM is lost the moment
# the assistant is restarted, which is the moment somebody might try again.
_stop = False
_stop_reason = ""


def set_state_path(path: Path | str) -> None:
    """Point persistence at another file. Intended for isolated tests."""
    global STOP_PATH
    with _LOCK:
        STOP_PATH = Path(path)


def set_audit_path(path: Path | str) -> None:
    global AUDIT_PATH
    with _LOCK:
        AUDIT_PATH = Path(path)


def _load_stop() -> None:
    global _stop, _stop_reason
    data = {}
    try:
        data = json.loads(Path(STOP_PATH).read_text(encoding="utf-8")) or {}
    except Exception:
        pass
    _stop = bool(data.get("engaged"))
    _stop_reason = _clean(data.get("reason"))[:240] if _stop else ""


def _save_stop() -> None:
    path = Path(STOP_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    from core.tasks.store import write_json
    write_json(path, {"engaged": _stop, "reason": _stop_reason,
                      "at": datetime.now().astimezone().isoformat(timespec="seconds")})


def engaged() -> bool:
    with _LOCK:
        return _stop


def emergency_stop(reason: str) -> bool:
    """Engage the global stop. Return True only when the state actually changed."""
    global _stop, _stop_reason
    reason = _clean(reason) or "no reason given"
    with _LOCK:
        if _stop:
            return False
        _stop, _stop_reason = True, reason
        try:
            _save_stop()
        except Exception:
            pass  # a disk failure must not leave the in-memory stop unengaged
    _audit("guardian", "stop", "stop", reason)
    return True


def resume(reason: str) -> bool:
    """Clear the stop. Direct API only — no tool argument can reach this.

    The voice tool that exposes it parks the call behind ``confirm.request``;
    callers in Python are expected to supply an explicit reason which is
    recorded. Returns False when nothing was engaged.
    """
    global _stop, _stop_reason
    reason = _clean(reason)
    if len(reason) < 4:
        return False
    with _LOCK:
        if not _stop:
            return False
        _stop, _stop_reason = False, ""
        try:
            _save_stop()
        except Exception:
            pass
    _audit("guardian", "resume", "resume", reason)
    return True


def stop_reason() -> str:
    with _LOCK:
        return _stop_reason


# ── audit ─────────────────────────────────────────────────────────────────────
def _audit(source: str, tool: str, action: str, reason: str) -> None:
    record = {
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": access_policy.normalise_source(source),
        "tool": _clean(tool)[:64],
        "action": _clean(action)[:32],
        "reason": _clean(reason),
    }
    line = json.dumps(record, ensure_ascii=False, sort_keys=True)
    try:
        path = Path(AUDIT_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass  # auditing must never turn a safety decision into a failed tool


# ── decisions ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Verdict:
    decision: str
    reason: str
    source: str
    tool: str
    action: str
    authority: str = "baseline"


def decide(source: str, tool: str, parameters: dict | None = None) -> Verdict:
    """Combine the immutable baseline with the editable policy, strictly.

    Most restrictive wins: a stored ``allow`` rule can never soften a baseline
    ``confirm`` or ``deny``. Never raises.
    """
    src = access_policy.normalise_source(source)
    name = _clean(tool)[:64] or "*"
    action = access_policy.action_of(name, parameters)

    if engaged() and name not in READ_ONLY_DURING_STOP:
        return Verdict("deny", "global emergency stop is engaged: " + stop_reason(),
                       src, name, action, "stop")

    verdicts: list[Verdict] = []
    for rule in BASELINE:
        if _matches(rule, src, name, action):
            verdicts.append(Verdict(rule.decision, rule.reason, src, name,
                                    action, "baseline"))
    try:
        policy = access_policy.decide(src, name, parameters)
        verdicts.append(Verdict(policy.decision, policy.reason, src, name,
                                action, "policy"))
    except Exception:
        pass  # a broken store fails closed only for baseline matches

    if not verdicts:
        return Verdict("allow", "no rule applies", src, name, action, "default")
    return min(verdicts, key=lambda v: _RANK.get(v.decision, 2))


def guard(source: str, tool: str, parameters: dict | None = None,
          run=None, *, audit: bool = True):
    """Authorize one call and park it behind the human gate when required.

    ``allow`` runs the callable here. ``confirm`` returns immediately with the
    pending-confirmation sentence and does NOT execute anything inline. ``deny``
    returns an ``outcome.failed`` line. The caller must check ``allowed``.
    """
    from core.confirm import request as confirm_request

    verdict = decide(source, tool, parameters)
    if audit:
        _audit(verdict.source, verdict.tool, verdict.action,
               f"{verdict.decision} ({verdict.authority}): {verdict.reason}")
    if verdict.decision == "deny":
        return access_policy.GuardResult(False, outcome.failed(
            tool or "tool", "not allowed: " + verdict.reason,
            source=verdict.source, authority=verdict.authority), verdict)
    if verdict.decision == "confirm":
        key = f"guardian:{time.monotonic_ns()}"
        detail = (f"{verdict.source} -> {verdict.tool} ({verdict.action}). "
                  f"{verdict.reason}")
        try:
            response = confirm_request(
                key=key, title=f"Allow {verdict.tool}?",
                detail=detail[:400],
                run=run or (lambda: "Nothing was done: no action was supplied."))
        except Exception as e:
            response = outcome.failed(tool or "tool", f"confirmation unavailable: {e}")
            key = ""
        return access_policy.GuardResult(False, response, verdict)

    # An allowed baseline decision still has to satisfy the editable policy.
    try:
        checked = access_policy.guard(verdict.source, verdict.tool, parameters,
                                      run=run, audit=False)  # guardian already audited
        if checked.allowed and run is not None:
            return access_policy.GuardResult(True, run(), verdict)
        return access_policy.GuardResult(checked.allowed, checked.response, verdict)
    except Exception as e:
        return access_policy.GuardResult(False, outcome.failed(
            tool or "tool", f"guardian check failed: {e}"), verdict)


def status() -> dict:
    """Redacted status for the security facade, console and status plugin."""
    return {
        "engaged": engaged(),
        "reason": stop_reason(),
        "baseline_rules": len(BASELINE),
        "rule_names": sorted({r.name for r in BASELINE}),
        "read_only_during_stop": sorted(READ_ONLY_DURING_STOP),
        "audit_path": str(AUDIT_PATH),
        "state_path": str(STOP_PATH),
    }


_load_stop()
