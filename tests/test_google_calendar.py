"""Offline checks for the Google Calendar core module and plugin.

No Google API call, OAuth request, config file write or Qt object is involved:
config_manager, _credentials, _service and confirm are replaced with fakes.
Run from the repo root with:  python tests/test_google_calendar.py
"""
import io
import json
import re
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import google_calendar as cal
from plugins import google_calendar as plugin

NS = "google_calendar"


class FakeConfig:
    """In-memory stand-in for config_manager's namespaced plugin store."""

    def __init__(self, values=None):
        self.values = {NS: dict(values or {})}
        self.saves = []

    def get_plugin_config(self, namespace):
        return dict(self.values.get(namespace, {}))

    def save_plugin_config(self, namespace, values):
        self.saves.append((namespace, dict(values)))
        current = self.values.setdefault(namespace, {})
        current.update(values)


class FakeRequest:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class FakeEvents:
    def __init__(self):
        self.calls = []
        self.results = {
            "list": {"items": [
                {"id": "ev1", "summary": "Standup", "start": {"dateTime": "2026-11-29T09:00:00+00:00"},
                 "end": {"dateTime": "2026-11-29T09:15:00+00:00"}, "location": "Room 1",
                 "description": "Daily sync"},
                {"id": "ev2", "summary": "Lunch", "start": {"date": "2026-11-29"},
                 "end": {"date": "2026-11-30"}, "location": "", "description": ""},
                "not-a-dict",
            ]},
            "insert": {"id": "new1", "summary": "Created", "start": {"dateTime": "2026-11-29T15:00:00+00:00"},
                       "end": {"dateTime": "2026-11-29T16:00:00+00:00"}},
            "delete": {},
        }

    def list(self, **kwargs):
        self.calls.append(("list", kwargs))
        return FakeRequest(self.results["list"])

    def insert(self, **kwargs):
        self.calls.append(("insert", kwargs))
        return FakeRequest(self.results["insert"])

    def delete(self, **kwargs):
        self.calls.append(("delete", kwargs))
        return FakeRequest(self.results["delete"])


class FakeService:
    def __init__(self):
        self.resource = FakeEvents()

    def events(self):
        return self.resource


class FakeCreds:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.token = kwargs.get("token")
        self.refresh_token = kwargs.get("refresh_token")
        self.expiry = kwargs.get("expiry")
        self.expired = True
        self.refreshed_with = None

    def refresh(self, request):
        self.refreshed_with = request
        self.token = "refreshed-token"


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeConfig({
            "client_secret": "C:/fake/client_secret.json",
            "calendar_id": "primary",
            "token": {
                "token": "secret-access-token", "refresh_token": "secret-refresh-token",
                "token_uri": "https://oauth2.googleapis.com/token", "client_id": "client-id",
                "client_secret": "secret-client-secret",
                "scopes": [cal._SCOPE], "expiry": "2030-01-01T00:00:00+00:00",
            },
        })
        self.service = FakeService()
        patches = [
            patch.object(cal.config_manager, "get_plugin_config",
                         side_effect=self.cfg.get_plugin_config),
            patch.object(cal.config_manager, "save_plugin_config",
                         side_effect=self.cfg.save_plugin_config),
            patch.object(cal, "_credentials", return_value=object()),
            patch.object(cal, "_service", return_value=self.service),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_status_is_redacted(self):
        info = cal.status()
        blob = json.dumps(info)
        for secret in ("secret-access-token", "secret-refresh-token", "secret-client-secret"):
            self.assertNotIn(secret, blob)
        self.assertTrue(info["connected"])
        self.assertTrue(info["has_refresh_token"])
        self.assertEqual(info["calendar_id"], "primary")
        self.assertEqual(info["scope"], cal._SCOPE)
        self.assertEqual(info["expiry"], "2030-01-01T00:00:00+00:00")

    def test_available_uses_find_spec(self):
        with patch.object(cal.importlib.util, "find_spec", side_effect=[object(), None, object()]):
            self.assertFalse(cal.available())
        with patch.object(cal.importlib.util, "find_spec",
                          side_effect=[object(), object(), object()]):
            self.assertTrue(cal.available())

    def test_credentials_rebuild_and_refresh_is_saved(self):
        with patch("google.oauth2.credentials.Credentials", FakeCreds), \
             patch("google.auth.transport.requests.Request", object):
            creds = cal.credentials()
        self.assertIsInstance(creds, FakeCreds)
        self.assertIsNotNone(creds.refreshed_with)
        namespace, values = self.cfg.saves[-1]
        self.assertEqual(namespace, NS)
        self.assertEqual(values["token"]["token"], "refreshed-token")
        self.assertEqual(values["token"]["scopes"], [cal._SCOPE])

    def test_list_events_payload_and_simplification(self):
        events = cal.list_events(max_results=3, query="standup",
                                 time_min="2026-11-29T00:00:00+00:00",
                                 time_max="2026-11-30T00:00:00+00:00")
        kind, params = self.service.resource.calls[-1]
        self.assertEqual(kind, "list")
        self.assertEqual(params["calendarId"], "primary")
        self.assertEqual(params["maxResults"], 3)
        self.assertEqual(params["q"], "standup")
        self.assertEqual(params["timeMin"], "2026-11-29T00:00:00+00:00")
        self.assertEqual(params["timeMax"], "2026-11-30T00:00:00+00:00")
        self.assertTrue(params["singleEvents"])
        self.assertEqual(params["orderBy"], "startTime")
        self.assertEqual(len(events), 2)
        self.assertEqual(set(events[0]), {"id", "title", "start", "end", "location", "description"})
        self.assertEqual(events[1]["start"], "2026-11-29")

    def test_create_event_payload_and_limits(self):
        event = cal.create_event(
            "  Planning  ", "2026-11-29T15:00:00+00:00", "2026-11-29T16:00:00+00:00",
            description="x" * 5000, location="Boardroom",
            attendees=["a@example.com", "bad", "A@example.com", "b@example.com"],
        )
        kind, params = self.service.resource.calls[-1]
        self.assertEqual(kind, "insert")
        self.assertEqual(params["calendarId"], "primary")
        body = params["body"]
        self.assertEqual(body["summary"], "Planning")
        self.assertEqual(body["start"], {"dateTime": "2026-11-29T15:00:00+00:00"})
        self.assertEqual(body["end"], {"dateTime": "2026-11-29T16:00:00+00:00"})
        self.assertEqual(body["location"], "Boardroom")
        self.assertEqual(len(body["description"]), cal._LIMITS["description"])
        self.assertEqual(body["attendees"],
                         [{"email": "a@example.com"}, {"email": "b@example.com"}])
        self.assertEqual(event["id"], "new1")
        with self.assertRaises(ValueError):
            cal.create_event("No time", "tomorrow", "2026-11-29T16:00:00+00:00")

    def test_delete_event_payload(self):
        self.assertEqual(cal.delete_event(" ev1 "), "ev1")
        kind, params = self.service.resource.calls[-1]
        self.assertEqual(kind, "delete")
        self.assertEqual(params["calendarId"], "primary")
        self.assertEqual(params["eventId"], "ev1")
        with self.assertRaises(ValueError):
            cal.delete_event("")

    def test_cli_parser_exists(self):
        parser = cal._build_parser()
        self.assertEqual(parser.parse_args(["--status"]).status, True)
        self.assertEqual(parser.parse_args(["--auth-url"]).auth_url, True)
        self.assertEqual(parser.parse_args(["--connect", "code"]).connect, "code")
        self.assertEqual(parser.parse_args(["--list"]).list, True)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cal.main(["--status"]), 0)
        self.assertIn('"connected": true', out.getvalue())


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeConfig({"calendar_id": "primary"})
        patches = [
            patch.object(cal.config_manager, "get_plugin_config",
                         side_effect=self.cfg.get_plugin_config),
            patch.object(cal.config_manager, "save_plugin_config",
                         side_effect=self.cfg.save_plugin_config),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_metadata(self):
        self.assertEqual(plugin.PLUGIN["name"], "google_calendar")
        self.assertEqual(plugin.PLUGIN["parameters"]["type"], "OBJECT")
        self.assertTrue(callable(plugin.run))

    def test_today_reads_directly_with_local_day_bounds(self):
        class Player:
            def __init__(self):
                self.content = []
            def show_content(self, title, text):
                self.content.append((title, text))
            def write_log(self, text):
                pass

        player = Player()
        rows = [{"id": "e1", "title": "Standup", "start": "2026-11-29T09:00:00+00:00",
                 "end": "2026-11-29T09:15:00+00:00", "location": "", "description": ""}]
        with patch.object(cal, "list_events", return_value=rows) as listed, \
             patch.object(plugin.confirm, "request", side_effect=AssertionError("read was gated")):
            result = plugin.run({"action": "today"}, player=player)
        self.assertIn("1 event", result)
        kwargs = listed.call_args.kwargs
        self.assertRegex(kwargs["time_min"], r"T00:00:00[+-]\d{2}:\d{2}$")
        self.assertRegex(kwargs["time_max"], r"T00:00:00[+-]\d{2}:\d{2}$")
        self.assertEqual(player.content[0][0], "GOOGLE CALENDAR - TODAY")

    def test_writes_always_use_confirm_and_ignore_confirmed_param(self):
        cases = [
            ({"action": "connect", "code": "one-time-code", "confirmed": "yes"},
             "connect", ("one-time-code",)),
            ({"action": "create", "title": "Meeting", "start": "2026-11-29T15:00:00+00:00",
              "end": "2026-11-29T16:00:00+00:00", "confirmed": "yes"},
             "create_event", ("Meeting", "2026-11-29T15:00:00+00:00",
                              "2026-11-29T16:00:00+00:00", "", "", [])),
            ({"action": "delete", "event_id": "ev1", "confirmed": "yes"},
             "delete_event", ("ev1",)),
        ]
        for params, target, expected in cases:
            with self.subTest(action=params["action"]):
                gates = []

                def fake_gate(**kwargs):
                    gates.append(kwargs)
                    return "[CONFIRMATION_PENDING] Awaiting confirmation."

                with patch.object(plugin.confirm, "request", side_effect=fake_gate), \
                     patch.object(plugin.confirm, "pending_title", return_value=""), \
                     patch.object(plugin.calendar, target, return_value={}) as write:
                    result = plugin.run(params)
                    self.assertIn("CONFIRMATION_PENDING", result)
                    self.assertEqual(len(gates), 1,
                                     "write must go through the gate every time")
                    self.assertEqual(write.call_count, 0,
                                     "confirmed=yes from the model is not permission")
                    gates[0]["run"]()  # a human pressing CONFIRM runs this later
                    write.assert_called_once_with(*expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
