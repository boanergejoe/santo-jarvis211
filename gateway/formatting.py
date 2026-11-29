"""Small, screen-size-friendly Telegram formatting helpers.

Telegram renders on a 320 px phone and a 4K desktop the same way. Long lines
wrap badly on the phone, so replies use short lines, no tables, no HTML and no
Markdown. Oversized replies are sent as a few bounded messages.
"""
from __future__ import annotations

AI_PREFIX = "S.A.N.T.O (AI)\n"


def wrap(text, width: int = 68) -> list[str]:
    """Wrap prose to short lines without breaking words or URLs."""
    lines: list[str] = []
    for paragraph in str(text or "").splitlines() or [""]:
        if not paragraph.strip():
            lines.append("")
            continue
        current = ""
        for word in paragraph.split():
            candidate = word if not current else f"{current} {word}"
            if current and len(candidate) > width:
                lines.append(current)
                current = word
            else:
                current = candidate
        lines.append(current)
    return lines


def chunks(text, limit: int = 1800, width: int = 68, max_chunks: int = 8) -> list[str]:
    """Split text into bounded Telegram messages of short wrapped lines."""
    prepared: list[str] = []
    for line in wrap(text, width=width):
        while len(line) > limit:
            prepared.append(line[:limit])
            line = line[limit:]
        prepared.append(line)

    parts: list[str] = []
    current: list[str] = []
    size = 0
    for line in prepared:
        extra = len(line) + (1 if current else 0)
        if current and size + extra > limit:
            parts.append("\n".join(current).rstrip())
            current = []
            size = 0
            extra = len(line)
        current.append(line)
        size += extra
    if current:
        parts.append("\n".join(current).rstrip())

    if not parts:
        return [""]
    if len(parts) > max_chunks:
        parts = parts[:max_chunks]
        parts[-1] = parts[-1].rstrip() + "\n\n… [reply truncated]"
    return parts
