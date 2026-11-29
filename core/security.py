"""Security Engine — one friendly name for the controls already in the app.

The work is spread across ``core.confirm`` (a gate a model cannot forge),
``core.outcome`` (the boundary around content this machine did not write),
``core.worklog`` (redaction) and ``core.access_policy`` (who may run what).
Callers that need one of those directly should still use it directly; this
module is the facade for status pages, audits and anyone asking "where is the
security engine?".

No Qt, no side effects at import time.
"""
from __future__ import annotations

from core import access_policy as _policy
from core import confirm as _confirm
from core import outcome as _outcome
from core import worklog as _worklog
from memory import config_manager as _config

# The primitives, re-exported under names that say what they are.
request_confirmation = _confirm.request
resolve_confirmation = _confirm.resolve
pending_confirmation = _confirm.pending_title
bind_confirmation = _confirm.bind

untrusted = _outcome.untrusted
unwrap = _outcome.unwrap
redact = _worklog.redact
excerpt = _worklog.excerpt

# The policy authority.
decide = _policy.decide
guard = _policy.guard
policy_status = _policy.status


def status() -> dict:
    """A redacted snapshot, safe to show in a panel or log."""
    return {
        "confirmation_bound": bool(getattr(_confirm, "_show_cb", None)),
        "confirmation_pending": _confirm.pending_title(),
        "policy": _policy.status(),
        "credentials": _config.credentials_summary(),
    }


def snapshot() -> dict:
    """Read-only view for the dashboard/phone: no pending banner or local path.

    Rules are live from `access_policy`; credentials are names and configured
    booleans only. Nothing here can be used to edit a policy or recover a key.
    """
    data = status()
    data.pop("confirmation_pending", None)
    policy = dict(data.get("policy") or {})
    policy.pop("audit_path", None)
    data["policy"] = policy
    return data
