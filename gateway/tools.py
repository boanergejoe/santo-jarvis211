"""Read-only tools available to the Phase 1 Telegram gateway.

These are matched by small, explicit phrases rather than by model-chosen tool
calls. Nothing here can write, send, call, delete, navigate or run a command.
The only folder tool lists names; it never opens file contents.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import psutil

from actions.system_monitor import get_system_status

READ_ONLY_TOOLS = {
    "current_time": "local time",
    "battery": "battery level",
    "system_status": "system status",
    "list_approved_folder": "list approved folder",
}

_TIME_RE = re.compile(r"\b(time|clock)\b", re.I)
_SET_TIME_RE = re.compile(r"\b(set|change|sync|update)\b", re.I)
_BATTERY_RE = re.compile(r"\bbattery\b", re.I)
_STATUS_RE = re.compile(
    r"\b(system status|system health|cpu usage|ram usage|memory usage)\b", re.I
)
_LIST_FOLDER_RE = re.compile(
    r"\b(list|show)\b.*\b(approved|allowed|santo)\s+folder\b", re.I
)

_OUTBOUND_RE = re.compile(
    r"\b(send|reply|text|message|call|dial|ring)\b.{0,40}"
    r"\b(to|on|via|using|whatsapp|telegram|messenger|sms|phone|number|me|him|her|them)\b",
    re.I,
)
_CALL_RE = re.compile(
    r"\b(call|dial|ring)\s+(me|him|her|them|[A-Za-z][\w'-]*|\+?\d[\d\s-]*)", re.I
)
_DANGEROUS_RE = re.compile(
    r"\b(delete|erase|remove file|shutdown|restart|reboot|power off|turn off|"
    r"format|shell|execute|run command|write file|edit file|move file)\b",
    re.I,
)

_SENSITIVE_RE = re.compile(
    r"(api[_-]?keys?|token|secret|password|passwd|credential|authoriz|private|"
    r"\.env$|\.jks$|\.keystore$|certs?)",
    re.I,
)
_MAX_ENTRIES = 40


def normalize(text) -> str:
    return " ".join(str(text or "").split())


def match_read_only(text) -> tuple[str, dict] | None:
    """Return (tool, args) only for an unmistakably read-only request."""
    value = normalize(text)
    if not value:
        return None
    if _TIME_RE.search(value) and not _SET_TIME_RE.search(value):
        return "current_time", {}
    if _BATTERY_RE.search(value):
        return "battery", {}
    if _STATUS_RE.search(value):
        return "system_status", {}
    if _LIST_FOLDER_RE.search(value):
        return "list_approved_folder", {}
    return None


def needs_phase2(text) -> bool:
    """True for outbound/destructive requests that Phase 1 must refuse."""
    value = normalize(text)
    return bool(
        _OUTBOUND_RE.search(value)
        or _CALL_RE.search(value)
        or _DANGEROUS_RE.search(value)
    )


def inside_folder(root, candidate) -> Path:
    """Resolve ``candidate`` and refuse anything outside ``root``."""
    base = Path(root).resolve()
    target = Path(candidate).expanduser().resolve()
    if target != base and base not in target.parents:
        raise PermissionError("that path is outside the approved folder")
    return target


def _format_status(status: dict) -> str:
    lines = ["System status:"]
    for label, key in (
        ("CPU", "cpu_percent"),
        ("RAM", "ram_percent"),
        ("RAM used", "ram_used_gb"),
        ("CPU temp", "cpu_temp_c"),
        ("GPU", "gpu_percent"),
        ("Uptime", "uptime"),
        ("Processes", "process_count"),
    ):
        value = status.get(key)
        suffix = "%" if key.endswith("percent") else ""
        if key.endswith("_gb"):
            suffix = " GB"
        if key.endswith("_c"):
            suffix = " C"
        shown = "not available" if value in (None, -1, -1.0) else f"{value}{suffix}"
        lines.append(f"- {label}: {shown}")
    return "\n".join(lines)


def execute_read_only(name: str, args: dict | None, approved_folder) -> str:
    """Run one read-only check. Always returns a short honest string."""
    try:
        if name == "current_time":
            now = datetime.now().astimezone()
            return f"Local time: {now.strftime('%Y-%m-%d %H:%M:%S %Z')}".strip()

        if name == "battery":
            battery = psutil.sensors_battery()
            if battery is None:
                return "Battery information is not available on this computer."
            state = "charging" if battery.power_plugged else "on battery"
            return f"Battery: {round(battery.percent)}% ({state})."

        if name == "system_status":
            return _format_status(get_system_status())

        if name == "list_approved_folder":
            root = inside_folder(approved_folder, approved_folder)
            names = []
            for path in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if path.name.startswith(".") or _SENSITIVE_RE.search(path.name):
                    continue
                names.append(path.name + ("/" if path.is_dir() else ""))
                if len(names) >= _MAX_ENTRIES:
                    break
            if not names:
                return f"Approved folder: {root}\nNo shareable names found."
            return (
                f"Approved folder: {root}\n"
                "Names only; contents were not opened:\n"
                + "\n".join(f"- {name}" for name in names)
                + ("\n… more names hidden" if len(names) >= _MAX_ENTRIES else "")
            )

        return "That tool is not available in Phase 1."
    except Exception as exc:
        return f"Read-only check failed: {type(exc).__name__}: {str(exc)[:160]}"
