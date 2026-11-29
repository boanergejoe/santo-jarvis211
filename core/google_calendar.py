"""Google Calendar access through the user's own OAuth credentials.

Nothing here happens until the user points ``client_secret`` at a Google
OAuth client-secrets JSON file and finishes the code-based installed-app flow.
The resulting token is stored through ``memory.config_manager`` under the
``google_calendar`` plugin namespace; this module never writes a config file
itself and never sends a token back to the interface.

The Google libraries are imported lazily inside the functions that need them,
so a machine without them can still load the plugin and report its status.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from memory import config_manager

_NS = "google_calendar"
_SCOPE = "https://www.googleapis.com/auth/calendar.events"
_REDIRECT_URI = "urn:ietf:wg:oauth:2.0:oob"

# Voice input is untrusted, and these values end up in API URLs and bodies.
_LIMITS = {
    "path": 1000, "calendar": 320, "query": 300, "title": 200,
    "time": 64, "description": 4000, "location": 300, "email": 254,
    "code": 4096, "event_id": 512,
}
_MAX_RESULTS = 50
_MAX_ATTENDEES = 50
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WS_RE = re.compile(r"\s+")


# ── configuration and validation ───────────────────────────────────────────

def _text(value, limit: int, *, multiline: bool = False) -> str:
    """Clean and cap one untrusted string; control characters never reach the API."""
    text = str(value if value is not None else "").strip()
    kept = []
    for ch in text:
        code = ord(ch)
        if code == 127 or (code < 32 and (not multiline or ch not in "\n\t")):
            kept.append(" ")
        else:
            kept.append(ch)
    return "".join(kept)[:limit]


def config() -> dict:
    """The stored plugin configuration (a copy; never a live reference)."""
    try:
        data = config_manager.get_plugin_config(_NS)
    except Exception:
        return {}
    return dict(data) if isinstance(data, dict) else {}


def client_secret_path() -> str:
    return _text(config().get("client_secret"), _LIMITS["path"])


def calendar_id() -> str:
    return _text(config().get("calendar_id"), _LIMITS["calendar"]) or "primary"


def _token() -> dict:
    data = config().get("token")
    return dict(data) if isinstance(data, dict) else {}


def _store_credentials(creds) -> None:
    """Persist a plain, JSON-safe credential dict through config_manager."""
    expiry = getattr(creds, "expiry", None)
    data = {
        "token": _text(getattr(creds, "token", ""), 4096),
        "refresh_token": _text(getattr(creds, "refresh_token", ""), 4096),
        "token_uri": _text(getattr(creds, "token_uri", ""), _LIMITS["path"]),
        "client_id": _text(getattr(creds, "client_id", ""), 512),
        "client_secret": _text(getattr(creds, "client_secret", ""), 512),
        "scopes": [str(s) for s in (getattr(creds, "scopes", None) or [_SCOPE])][:8],
        "expiry": expiry.isoformat() if isinstance(expiry, datetime) else "",
    }
    config_manager.save_plugin_config(_NS, {"token": data})


def _parse_expiry(value) -> datetime | None:
    text = _text(value, _LIMITS["time"])
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# ── capability and redacted status ─────────────────────────────────────────

def available() -> bool:
    """True when every Google library this module needs is importable."""
    for name in ("googleapiclient.discovery", "google.oauth2.credentials",
                 "google_auth_oauthlib.flow"):
        try:
            if importlib.util.find_spec(name) is None:
                return False
        except (ImportError, ModuleNotFoundError, ValueError):
            return False
    return True


def status() -> dict:
    """A non-secret snapshot safe to print, show on screen or send to a phone."""
    token = _token()
    return {
        "available": available(),
        "client_secret_set": bool(client_secret_path()),
        "calendar_id": calendar_id(),
        "scope": _SCOPE,
        "redirect_uri": _REDIRECT_URI,
        "connected": bool(token.get("token")),
        "has_refresh_token": bool(token.get("refresh_token")),
        "expiry": _text(token.get("expiry"), _LIMITS["time"]),
        "scopes": [str(s) for s in (token.get("scopes") or [])][:8],
    }


# ── OAuth installed-app (copy/paste code) flow ─────────────────────────────

def _flow():
    """Build an InstalledAppFlow with the out-of-band redirect URI."""
    path = client_secret_path()
    if not path:
        raise RuntimeError("Set the client_secret path in Plugin Settings first.")
    secrets_file = Path(path).expanduser()
    if not secrets_file.is_file():
        raise RuntimeError("The configured client_secret file does not exist.")
    from google_auth_oauthlib.flow import InstalledAppFlow

    return InstalledAppFlow.from_client_secrets_file(
        str(secrets_file), scopes=[_SCOPE], redirect_uri=_REDIRECT_URI)


def auth_url() -> str:
    """Return the consent URL the user opens to obtain a one-time code."""
    if not available():
        raise RuntimeError("The Google API libraries are not installed.")
    url, _state = _flow().authorization_url(prompt="consent", access_type="offline")
    return _text(url, 8192)


def connect(code: str) -> str:
    """Exchange a pasted authorization code and store the resulting token."""
    if not available():
        raise RuntimeError("The Google API libraries are not installed.")
    clean = _WS_RE.sub("", _text(code, _LIMITS["code"], multiline=True))
    if not clean:
        raise ValueError("No authorization code was provided.")
    creds = _flow().fetch_token(code=clean)
    _store_credentials(creds)
    return f"Google Calendar connected to {calendar_id()}."


# ── credentials and service ────────────────────────────────────────────────

def credentials():
    """Rebuild Credentials from storage, refreshing an expired token in place."""
    token = _token()
    if not token.get("token"):
        raise RuntimeError("Google Calendar is not connected; run Google Calendar auth first.")
    from google.oauth2.credentials import Credentials

    creds = Credentials(
        token=str(token.get("token")),
        refresh_token=str(token.get("refresh_token") or "") or None,
        token_uri=str(token.get("token_uri") or "https://oauth2.googleapis.com/token"),
        client_id=str(token.get("client_id") or ""),
        client_secret=str(token.get("client_secret") or ""),
        scopes=list(token.get("scopes") or [_SCOPE]),
        expiry=_parse_expiry(token.get("expiry")),
    )
    if creds.expired:
        if not creds.refresh_token:
            raise RuntimeError("Google Calendar authorization expired; reconnect it.")
        from google.auth.transport.requests import Request

        creds.refresh(Request())
        _store_credentials(creds)
    return creds


# Internal seam used by offline tests and by _service below; the public name
# stays `credentials()` for callers and the CLI.
_credentials = credentials


def _service():
    from googleapiclient.discovery import build

    return build("calendar", "v3", credentials=_credentials(), cache_discovery=False)


def _time_field(value) -> tuple[str, str]:
    """Return ('date'|'dateTime', RFC3339 value) for an event boundary."""
    text = _text(value, _LIMITS["time"])
    if not text:
        raise ValueError("A start and end time are required.")
    if _DATE_RE.match(text):
        try:
            date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError("Invalid calendar date.") from exc
        return "date", text
    iso = text.replace("Z", "+00:00").replace("z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError as exc:
        raise ValueError("Use RFC3339, e.g. 2026-11-29T15:00:00+00:00.") from exc
    if parsed.tzinfo is None:
        raise ValueError("Include a UTC offset in the time, e.g. +00:00.")
    return "dateTime", text


def _simplify(event: dict) -> dict:
    start = event.get("start") if isinstance(event.get("start"), dict) else {}
    end = event.get("end") if isinstance(event.get("end"), dict) else {}
    return {
        "id": _text(event.get("id"), _LIMITS["event_id"]),
        "title": _text(event.get("summary"), _LIMITS["title"]),
        "start": _text(start.get("dateTime") or start.get("date"), _LIMITS["time"]),
        "end": _text(end.get("dateTime") or end.get("date"), _LIMITS["time"]),
        "location": _text(event.get("location"), _LIMITS["location"]),
        "description": _text(event.get("description"), 500, multiline=True),
    }


# ── Calendar v3 reads and writes ───────────────────────────────────────────

def list_events(max_results: int = 10, query: str = "", time_min=None,
                time_max=None) -> list[dict]:
    """List upcoming events as small dicts; no raw API payload reaches the UI."""
    try:
        count = int(max_results)
    except (TypeError, ValueError):
        count = 10
    count = max(1, min(_MAX_RESULTS, count))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    params = {
        "calendarId": calendar_id(),
        "maxResults": count,
        "singleEvents": True,
        "orderBy": "startTime",
    }
    q = _text(query, _LIMITS["query"])
    if q:
        params["q"] = q
    if time_min is not None:
        params["timeMin"] = _time_field(time_min)[1]
    else:
        params["timeMin"] = now
    if time_max is not None:
        params["timeMax"] = _time_field(time_max)[1]
    result = _service().events().list(**params).execute()
    items = result.get("items", []) if isinstance(result, dict) else []
    return [_simplify(e) for e in items if isinstance(e, dict)][:count]


def create_event(title, start, end, description="", location="",
                 attendees=None) -> dict:
    """Insert one event and return its simplified representation."""
    summary = _text(title, _LIMITS["title"])
    if not summary:
        raise ValueError("An event title is required.")
    start_key, start_value = _time_field(start)
    end_key, end_value = _time_field(end)
    body = {
        "summary": summary,
        "start": {start_key: start_value},
        "end": {end_key: end_value},
    }
    detail = _text(description, _LIMITS["description"], multiline=True)
    if detail:
        body["description"] = detail
    place = _text(location, _LIMITS["location"])
    if place:
        body["location"] = place
    emails = []
    for item in (attendees or []):
        email = _WS_RE.sub("", _text(item, _LIMITS["email"])).lower()
        if email and "@" in email and email not in emails:
            emails.append(email)
        if len(emails) >= _MAX_ATTENDEES:
            break
    if emails:
        body["attendees"] = [{"email": e} for e in emails]
    result = _service().events().insert(calendarId=calendar_id(), body=body).execute()
    return _simplify(result) if isinstance(result, dict) else {"title": summary}


def delete_event(event_id) -> str:
    """Delete one event by id. Returns the id that was actually removed."""
    target = _text(event_id, _LIMITS["event_id"])
    if not target:
        raise ValueError("An event id is required.")
    _service().events().delete(calendarId=calendar_id(), eventId=target).execute()
    return target


# ── command line ───────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="google_calendar",
        description="Set up and inspect Google Calendar access for S.A.N.T.O.")
    parser.add_argument("--status", action="store_true", help="show redacted configuration")
    parser.add_argument("--auth-url", action="store_true", help="print the Google consent URL")
    parser.add_argument("--connect", metavar="CODE", help="exchange a pasted authorization code")
    parser.add_argument("--list", action="store_true", help="list upcoming events")
    return parser


def main(argv=None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.status:
            print(json.dumps(status(), indent=2, ensure_ascii=False))
        elif args.auth_url:
            print(auth_url())
        elif args.connect:
            print(connect(args.connect))
        elif args.list:
            events = list_events()
            if not events:
                print("No upcoming events.")
            for event in events:
                print(f"{event['start']}  {event['title']}  [{event['id']}]")
        else:
            parser.print_help()
    except Exception as exc:
        print(f"Google Calendar error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
