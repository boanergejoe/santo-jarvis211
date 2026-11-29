"""Small helpers for describing work without leaking credentials.

The work log records what the assistant actually did, not just what it said.
Tool arguments are useful there — ``search_web(query=...)`` explains the step —
but an argument can also be an API key, a token or a password. Everything that
looks like a credential is replaced before it reaches the log.

No Qt, web framework or Android API belongs here. Both the desktop tool loaders
and the phone bridges can import this module safely from a worker thread.
"""
from __future__ import annotations

import re

_KEY = re.compile(r"(key|token|secret|password|passwd|credential|authorization)", re.I)


def redact(value, depth: int = 0) -> str:
    """Turn one value into a short, safe, human-readable string."""
    if depth > 3:
        return "…"
    if isinstance(value, dict):
        parts = []
        for name, item in list(value.items())[:12]:
            label = str(name)[:40]
            parts.append(f"{label}={'[redacted]' if _KEY.search(label) else redact(item, depth + 1)}")
        return "{" + ", ".join(parts) + ("…}" if len(value) > 12 else "}")
    if isinstance(value, (list, tuple, set)):
        items = [redact(item, depth + 1) for item in list(value)[:8]]
        if len(value) > 8:
            items.append("…")
        return "[" + ", ".join(items) + "]"
    text = str(value or "")
    if _KEY.search(text) and len(text) > 12:
        return "[redacted]"
    return text[:240]


def call_steps(parameters: dict | None) -> list[str]:
    """One readable step per tool argument, with credentials removed."""
    if not isinstance(parameters, dict) or not parameters:
        return []
    steps = []
    for name, value in list(parameters.items())[:16]:
        label = str(name)[:40]
        shown = "[redacted]" if _KEY.search(label) else redact(value)
        steps.append(f"{label}: {shown}"[:400])
    if len(parameters) > 16:
        steps.append(f"…and {len(parameters) - 16} more arguments")
    return steps


def excerpt(text, limit: int = 1000) -> str:
    """A bounded result line for the log; never a full document or API key."""
    value = " ".join(str(text or "").split())
    if _KEY.search(value) and len(value) > 12:
        # A result can contain a key only if a tool echoed one back. Keep the
        # shape of the answer without printing the credential itself.
        value = re.sub(r"([A-Za-z0-9_\-]{16,})", "[redacted]", value)
    return value[:limit] + ("…" if len(value) > limit else "")


def work_helpers():
    """Return ``(console, call_steps, excerpt)`` without importing Qt or a UI.

    The console store is imported lazily because the loaders run during start-up
    on machines where the log folder may not exist yet. If it cannot be loaded,
    a no-op triple is returned so a tool call still works.
    """
    try:
        from core import console
        return console, call_steps, excerpt
    except Exception:
        return None, (lambda _p: []), (lambda _t: "")
