"""Google Calendar: read the calendar, create and delete events.

Reads happen when asked. Connecting an account, creating an event and deleting
an event are put behind ``core.confirm`` every single time - a ``confirmed``
tool parameter is written by the model and is not permission from a human.
No Qt object is created or touched here; results reach the screen through the
thread-safe methods on ``player``.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from core import confirm
from core import google_calendar as calendar

PLUGIN_SETTINGS = {
    "namespace": "google_calendar",
    "title": "GOOGLE CALENDAR",
    "fields": [
        {"key": "client_secret", "label": "OAuth client secrets JSON (path)",
         "type": "text", "placeholder": "C:\\Users\\me\\client_secret.json"},
        {"key": "calendar_id", "label": "Calendar ID (blank = primary)",
         "type": "text", "default": "primary"},
    ],
}

PLUGIN = {
    "name": "google_calendar",
    "description": (
        "Real Google Calendar via the user's own OAuth credentials. Use for "
        "'what's on my calendar', 'what's today', 'show my events', 'add a "
        "calendar event', 'delete that event', and for connecting Google "
        "Calendar. Creating, connecting and deleting ask for on-screen "
        "confirmation. Do not use the to-do list or task engine for calendar "
        "events."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "status, auth, connect, list, today, create or delete"},
            "code": {"type": "STRING", "description": "One-time code from Google, for connect."},
            "title": {"type": "STRING", "description": "Event title, or title to match for delete."},
            "start": {"type": "STRING",
                      "description": "RFC3339 start, e.g. 2026-11-29T15:00:00+00:00 (or YYYY-MM-DD)."},
            "end": {"type": "STRING", "description": "RFC3339 end, same form as start."},
            "description": {"type": "STRING", "description": "Event notes."},
            "location": {"type": "STRING", "description": "Event location."},
            "attendees": {"type": "STRING", "description": "Comma-separated email addresses."},
            "event_id": {"type": "STRING", "description": "Event id from the list, for delete."},
            "query": {"type": "STRING", "description": "Text to search for in events."},
            "max_results": {"type": "INTEGER", "description": "Maximum events (default 10)."},
        },
        "required": [],
    },
    "tier": "extra",
    "brief": "Google Calendar: list today's events, create and delete events.",
}


def _text(value, limit: int = 400) -> str:
    return " ".join(str(value if value is not None else "").split())[:limit]


def _log(player, message: str) -> None:
    if player is None:
        return
    try:
        player.write_log(message)
    except Exception as exc:
        print(f"[google_calendar] log failed: {exc}")


def _panel(player, title: str, text: str) -> bool:
    if player is None:
        return False
    try:
        player.show_content(title, text)
        return True
    except Exception as exc:
        print(f"[google_calendar] panel failed: {exc}")
        return False


def _lines(events: list[dict]) -> str:
    return "\n".join(
        f"{e['title']} - {e['start']}" + (f" @ {e['location']}" if e["location"] else "")
        + f"  [{e['id']}]" for e in events[:50])


def _spoken(events: list[dict]) -> str:
    if not events:
        return "Sir, there are no events."
    names = ", ".join(e["title"] or "untitled" for e in events[:3])
    if len(events) > 3:
        names += f", and {len(events) - 3} more"
    return f"Sir, {len(events)} event{'s' if len(events) != 1 else ''}: {names}."


def _today_bounds() -> tuple[str, str]:
    now = datetime.now().astimezone()
    start = datetime.combine(now.date(), datetime.min.time(), tzinfo=now.tzinfo)
    end = start + timedelta(days=1)
    return start.isoformat(), end.isoformat()


def _attendees(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = str(value or "").replace(";", ",").split(",")
    return [_text(x, 254) for x in items if _text(x, 254)]


# ── the work performed only after a human presses CONFIRM ──────────────────

def _connect_now(code: str, player=None) -> str:
    try:
        message = calendar.connect(code)
    except Exception as exc:
        message = f"Sir, Google Calendar could not connect: {_text(exc, 160)}"
    _log(player, message)
    return message


def _create_now(title: str, start: str, end: str, description: str,
                location: str, attendees: list[str], player=None) -> str:
    try:
        event = calendar.create_event(title, start, end, description,
                                      location, attendees)
        message = f"Sir, created '{event.get('title') or title}'."
    except Exception as exc:
        message = f"Sir, the event was not created: {_text(exc, 160)}"
    _log(player, message)
    return message


def _delete_now(event_id: str, player=None) -> str:
    try:
        calendar.delete_event(event_id)
        message = f"Sir, deleted the event {event_id[:12]}."
    except Exception as exc:
        message = f"Sir, the event was not deleted: {_text(exc, 160)}"
    _log(player, message)
    return message


def _gate(title: str, detail: str, key: str, run) -> str:
    """Every write goes through this function; no model parameter can skip it."""
    if confirm.pending_title():
        return "Sir, there is already a confirmation waiting; answer it first."
    return confirm.request(key=key, title=title, detail=detail, run=run)


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        p = dict(parameters or {})
        action = _text(p.get("action") or "list", 40).lower()

        if action in ("status", "setup"):
            info = calendar.status()
            state = "connected" if info.get("connected") else "not connected"
            if not info.get("available"):
                return "Sir, the Google Calendar libraries are not installed."
            return (f"Sir, Google Calendar is {state} for "
                    f"{info.get('calendar_id') or 'primary'}.")

        if action in ("auth", "auth_url", "authorize"):
            url = calendar.auth_url()
            shown = _panel(player, "GOOGLE CALENDAR - SIGN IN",
                           "Open this link, sign in, then say: connect Google Calendar CODE\n"
                           + url)
            if shown:
                _log(player, "Google Calendar sign-in link is on screen.")
                return "Sir, the Google sign-in link is on screen; paste me the code when you have it."
            return f"Sir, open this Google sign-in link: {url[:400]}"

        if action in ("connect", "connect_calendar"):
            code = _text(p.get("code"), 4096)
            if not code:
                return "Sir, paste the one-time Google code first."
            # A `confirmed` field would be model-authored; it is ignored.
            return _gate(
                "Connect Google Calendar?",
                "Exchange the pasted Google code and store the calendar token.",
                "google_calendar:connect",
                lambda c=code: _connect_now(c, player),
            )

        if action in ("list", "today", "events"):
            try:
                limit = int(p.get("max_results") or 10)
            except (TypeError, ValueError):
                limit = 10
            limit = max(1, min(50, limit))
            if action == "today":
                start, end = _today_bounds()
                events = calendar.list_events(max_results=limit, time_min=start,
                                              time_max=end)
                heading = "GOOGLE CALENDAR - TODAY"
            else:
                events = calendar.list_events(max_results=limit,
                                              query=_text(p.get("query"), 300))
                heading = "GOOGLE CALENDAR - EVENTS"
            _panel(player, heading, _lines(events) or "No events found.")
            _log(player, f"Google Calendar: {len(events)} event(s).")
            return _spoken(events)

        if action in ("create", "add", "new"):
            title = _text(p.get("title"), 200)
            start = _text(p.get("start"), 64)
            end = _text(p.get("end"), 64)
            if not title or not start or not end:
                return "Sir, I need a title, a start time and an end time for the event."
            description = _text(p.get("description"), 4000)
            location = _text(p.get("location"), 300)
            attendees = _attendees(p.get("attendees"))
            return _gate(
                "Create a Google Calendar event?",
                f"'{title}' from {start} to {end}.",
                f"google_calendar:create:{title[:40].lower()}",
                lambda t=title, s=start, e=end, d=description, l=location, a=attendees:
                    _create_now(t, s, e, d, l, a, player),
            )

        if action in ("delete", "remove", "cancel"):
            event_id = _text(p.get("event_id"), 512)
            label = _text(p.get("title"), 200) or event_id
            if not event_id and label:
                matches = calendar.list_events(max_results=10, query=label)
                match = next((e for e in matches
                              if e["title"].casefold() == label.casefold()), None)
                event_id = match["id"] if match else ""
            if not event_id:
                return "Sir, give me the event id, or list the events and name one to delete."
            return _gate(
                "Delete a Google Calendar event?",
                f"Remove '{label}' ({event_id[:20]}) from Google Calendar.",
                f"google_calendar:delete:{event_id[:40].lower()}",
                lambda e=event_id: _delete_now(e, player),
            )

        return f"Sir, unknown Google Calendar action '{action}'."
    except Exception as exc:
        print(f"[google_calendar] failed: {type(exc).__name__}: {exc}")
        return f"Sir, Google Calendar could not complete that: {_text(exc, 120)}"
