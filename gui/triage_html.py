"""Qt-free HTML for the Arc Reactor Bubble's triage card.

Kept out of ``gui.system_overlay`` so tests, plugins and the phone dashboard can
build a card without importing PyQt6 (and therefore without needing a display
or EGL on a headless Linux runner). Tool-supplied text is always escaped: a
review is untrusted content, not markup.
"""
from __future__ import annotations

import html

from gui.palette import C


def render(title: str, summary: str, findings=None, unclear=None) -> str:
    """Return the full rich-text document shown inside the expandable card."""
    out = ["<div style='font-family:monospace;font-size:11px;line-height:1.45;'>"]
    if summary:
        out.append(f"<div style='color:{C.WHITE};margin-bottom:10px;'>"
                   f"{html.escape(summary)}</div>")
    for item in list(findings or []):
        if not isinstance(item, dict):
            item = {"detail": str(item)}
        sev = str(item.get("severity") or "note").lower()
        sev_col = {"serious": C.RED, "caution": C.ACC2}.get(sev, C.PRI)
        heading = str(item.get("heading") or "FINDING")
        detail = str(item.get("detail") or "")
        out.append(
            f"<div style='margin:0 0 8px 0;padding-left:7px;"
            f"border-left:2px solid {sev_col};'>"
            f"<b style='color:{sev_col};'>{html.escape(heading.upper())}</b><br>"
            f"<span style='color:{C.TEXT};'>{html.escape(detail)}</span>")
        quote = str(item.get("quote") or "").strip()
        if quote:
            out.append(f"<br><i style='color:{C.TEXT_DIM};'>“"
                       f"{html.escape(quote)}”</i>")
        suggestion = str(item.get("suggestion") or "").strip()
        if suggestion:
            out.append(f"<br><span style='color:{C.TEXT_MED};'>→ "
                       f"{html.escape(suggestion)}</span>")
        out.append("</div>")
    unclear = [str(u) for u in list(unclear or []) if str(u).strip()]
    if unclear:
        out.append(f"<div style='margin-top:10px;color:{C.TEXT_DIM};'>"
                   f"UNCLEAR: {html.escape('; '.join(unclear))}</div>")
    if not summary and not list(findings or []) and not unclear:
        out.append(f"<div style='color:{C.TEXT_DIM};'>{html.escape(title)} — "
                   "no findings were supplied.</div>")
    out.append("</div>")
    return "".join(out)


# Descriptive alias for callers that prefer an explicit name.
render_triage_html = render
