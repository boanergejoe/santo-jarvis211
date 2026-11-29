"""Semantic form filling without invented profile data.

The reference service supplied a fake Alex Stark profile. This port fills a
field only from a value the user gave this call or a fact actually stored in
long-term memory; anything else is listed as still needed.
"""
from __future__ import annotations

import json

from memory import memory_manager
from plugins import _store

PLUGIN = {
    "name": "form_filler",
    "description": (
        "Work out what to type into a form using values you supplied or facts "
        "S.A.N.T.O has actually stored. Use for 'fill in this form with what you "
        "know about me', giving the field names. It does not type by itself and "
        "never invents a name, address or company."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "fields": {"type": "STRING", "description": "Comma-separated field labels, e.g. 'full name, email, company'."},
            "values": {"type": "STRING", "description": "Optional JSON object of real values supplied by the user."},
        },
        "required": ["fields"],
    },
    "tier": "extra",
    "brief": "Map form fields to real stored/user values; ask for the rest.",
}


def _fields(raw) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()][:30]
    return [x.strip() for x in str(raw or "").split(",") if x.strip()][:30]


def _given(raw) -> dict:
    if isinstance(raw, dict):
        return {str(k).strip().lower(): str(v) for k, v in raw.items() if str(v).strip()}
    try:
        data = json.loads(str(raw or ""))
        if isinstance(data, dict):
            return {str(k).strip().lower(): str(v) for k, v in data.items() if str(v).strip()}
    except Exception:
        pass
    return {}


def _stored(field: str) -> str:
    try:
        text = memory_manager.search_memory(field, limit=5) or ""
    except Exception as exc:
        print(f"[form_filler] memory lookup failed: {type(exc).__name__}: {exc}")
        return ""
    words = _store.words(field)
    for line in text.splitlines():
        lowered = line.lower()
        if not any(w in lowered for w in words):
            continue
        if ":" not in line:
            continue
        value = line.split(":", 1)[1].strip()
        if value and not value.startswith(("Nothing stored", "Everything currently")):
            return value[:300]
    return ""


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = dict(parameters or {})
        fields = _fields(p.get("fields"))
        if not fields:
            return "Sir, tell me which form fields to fill."
        given = _given(p.get("values"))
        filled: list[str] = []
        missing: list[str] = []
        for field in fields:
            key = field.lower()
            value = given.get(key) or given.get(" ".join(_store.words(key))) or _stored(field)
            if value:
                filled.append(f"{field}: {value}")
            else:
                missing.append(field)
        lines = ["Filled from real values you supplied or S.A.N.T.O has stored:"]
        lines += filled or ["(none)"]
        if missing:
            lines += ["", "Still needed from you:", ", ".join(missing)]
        lines += ["", "No typing was performed; review the values before using them."]
        _store.show_content(player, "FORM FILLER", "\n".join(lines))
        if missing:
            return (f"Sir, I filled {len(filled)} field(s) from real values and still need "
                    f"{', '.join(missing)}.")
        return f"Sir, {len(filled)} field(s) are ready on screen for review."
    except Exception as exc:
        print(f"[form_filler] failed: {type(exc).__name__}: {exc}")
        return "Sir, the form could not be prepared; nothing was typed."
