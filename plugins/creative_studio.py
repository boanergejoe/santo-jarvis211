"""Creative Studio: supervised text drafts; no image, video or music generator."""
from __future__ import annotations

import threading

from core import creative_studio as studio, outcome
from core import gemini

PLUGIN = {
    "name": "creative_studio",
    "description": (
        "Open a creative brief, draft text with the configured model and record reviews. Use "
        "for 'draft a short story brief', 'creative studio status' or 'review that draft'. "
        "Only text drafting is available: image, video, music and unconfigured audio are "
        "declared as unavailable, never silently claimed."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["status", "brief", "draft", "review", "list"],
                       "description": "status (default), brief, draft, review, list"},
            "id": {"type": "STRING", "description": "Brief id from brief/list"},
            "title": {"type": "STRING", "description": "Title for a new brief"},
            "medium": {"type": "STRING", "description": "text (only available medium)"},
            "prompt": {"type": "STRING", "description": "What the draft should say"},
            "note": {"type": "STRING", "description": "Review note"},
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


def _render(brief: dict) -> str:
    lines = [f"{brief['id']} — {brief['title']} [{brief['medium']}]",
             f"status: {brief['status']}  available: {str(brief['available']).lower()}",
             f"why: {brief['note']}"]
    for item in brief.get("drafts") or []:
        lines.append(f"  draft at {int(item['at'])}: {item['text'][:600]}")
    for item in brief.get("reviews") or []:
        lines.append(f"  review: {item['note'][:300]}")
    if not brief.get("drafts"):
        lines.append("  No draft recorded yet.")
    return "\n".join(lines)


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    bid = str(params.get("id") or "").strip()
    try:
        if action == "status":
            data = studio.status()
            _show(player, "Creative Studio",
                  "\n".join(f"{k}: {v['available']} — {v['note']}"
                            for k, v in data["media"].items())
                  + f"\nbriefs: {data['briefs']}")
            return studio.status_line()

        if action == "list":
            rows = studio.list_briefs(12)
            _show(player, "Creative briefs",
                  "\n".join(f"{r['id']} [{r['status']}] {r['title']}" for r in rows)
                  or "No briefs yet.")
            return f"action=creative_studio_list count={len(rows)}"

        if action == "brief":
            title = str(params.get("title") or "").strip()
            if not title:
                return outcome.ask("creative_studio", "What should I call this brief?")
            medium = str(params.get("medium") or "text").strip().lower()
            row = studio.create(title, medium, str(params.get("prompt") or ""))
            if not row["available"]:
                return outcome.unverified("creative_studio", row["note"],
                                          id=row["id"], medium=medium)
            return outcome.done("creative_studio_brief", id=row["id"], medium=medium)

        bid = bid or (studio.list_briefs(1)[0]["id"] if studio.list_briefs(1) else "")
        if not bid:
            return outcome.ask("creative_studio", "Which brief should I use?")

        if action == "review":
            note = str(params.get("note") or "").strip()
            if not note:
                return outcome.ask("creative_studio", "What should the review say?")
            return outcome.done("creative_studio_review", id=bid,
                                recorded=str(studio.review(bid, note)).lower())

        if action == "draft":
            brief = studio.get(bid)
            if brief is None:
                return outcome.failed("creative_studio", "no such brief")
            if not brief["available"]:
                return outcome.unverified("creative_studio", brief["note"], id=bid)
            prompt = str(params.get("prompt") or brief.get("request") or "").strip()
            if not prompt:
                return outcome.ask("creative_studio", "What should the draft say?")

            def work():
                text = None
                try:
                    text = gemini.text(
                        "Write a concise, original draft. Do not invent facts.\n" + prompt,
                        tier=gemini.SMART)
                except Exception:
                    text = None
                if not text:
                    return outcome.unverified("creative_studio",
                                              "the model returned no draft", id=bid)
                result = studio.draft(bid, text)
                if not result.get("ok"):
                    return outcome.failed("creative_studio",
                                          result.get("reason", "draft failed"))
                _show(player, f"Draft — {bid}", text[:4000])
                return outcome.done("creative_studio_draft", id=bid,
                                    chars=result["chars"])

            threading.Thread(target=work, name="santo-creative-draft", daemon=True).start()
            return outcome.started("creative_studio_draft", id=bid, source="core.gemini")

        return outcome.failed("creative_studio", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("creative_studio", f"{type(e).__name__}: {e}")
