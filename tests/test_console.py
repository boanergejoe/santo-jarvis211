"""Stdlib tests for the shared Stark Console store and safe research downloads.

The console is plain JSON, so it can be tested without Qt, a browser or a
model. Every write is redirected to a temporary folder — a test must never add
a task or a note to the user's live assistant. Run with:

    python tests/test_console.py
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import console
from core.routines import desktop as routines_desktop
from core.tasks import web
from core.tasks.tools import TaskTools

TMP = tempfile.TemporaryDirectory(prefix="santo-console-test-")
DATA = Path(TMP.name) / "console"
DATA.mkdir(parents=True, exist_ok=True)
console.DATA_DIR = DATA
console.DOWNLOADS_DIR = DATA / "downloads"
console._STORE = None
routines_desktop.routines_path = lambda: DATA / "routines.json"
STORE = console.store()


class FakeResponse:
    def __init__(self, body=b"", status=200, headers=None, redirect=None):
        self.body, self.status_code = body, status
        self.headers = headers or {}
        self.is_redirect = redirect is not None
        if redirect:
            self.headers = {"Location": redirect}

    def iter_content(self, _size):
        yield self.body

    def close(self):
        return None


class ConsoleStoreTests(unittest.TestCase):
    def setUp(self):
        for name in ("notes", "todos", "reminders", "sessions", "artifacts", "worklog"):
            (DATA / f"{name}.json").unlink(missing_ok=True)
        routines_desktop.routines_path().unlink(missing_ok=True)

    def test_daily_task_uses_a_local_time_on_every_day(self):
        task = console.add_daily_task("Read the brief", "07:45", agent="researcher",
                                      minutes=15, deliver="panel")
        self.assertEqual(task["time"], "07:45")
        self.assertTrue(task["enabled"])
        self.assertEqual(STORE.daily_tasks()[0]["goal"], "Read the brief")
        raw = console._routines_doc()["routines"][0]
        self.assertEqual(raw["source"], "console_daily")
        self.assertEqual(raw["trigger"]["rule"], {
            "type": "weekly", "time": "07:45", "days": [1, 2, 3, 4, 5, 6, 7]})

        console.update_daily_task(task["id"], time="18:05", enabled=False)
        changed = STORE.daily_tasks()[0]
        self.assertEqual(changed["time"], "18:05")
        self.assertFalse(changed["enabled"])
        self.assertTrue(console.delete_daily_task(task["id"]))
        self.assertEqual(STORE.daily_tasks(), [])

    def test_notes_todos_reminders_chats_and_artifacts(self):
        note = console.add_note("Wi-Fi", "Router is in the closet.", ["home"])
        self.assertEqual(console.notes()[0]["text"], "Router is in the closet.")
        self.assertTrue(console.delete_note(note["id"]))

        todo = console.add_todo("Book the dentist")
        self.assertFalse(console.todos()[0]["done"])
        console.toggle_todo(todo["id"])
        self.assertTrue(console.todos()[0]["done"])
        self.assertTrue(console.delete_todo(todo["id"]))

        rem = console.add_reminder("Take the tablets", "21:30")
        self.assertEqual(console.reminders()[0]["time"], "21:30")
        # A reminder is a weekly routine too, but it is not work to run.
        self.assertEqual(STORE.daily_tasks(), [])
        self.assertTrue(console.delete_reminder(rem["id"]))

        chat = console.record_session("Trip planning", "Flights to Lisbon", 4)
        self.assertEqual(console.sessions()[0]["title"], "Trip planning")
        self.assertTrue(console.delete_session(chat["id"]))

        art = console.record_artifact("Weather PDF", "/tmp/weather.pdf",
                                      "https://example.test/w.pdf", 12)
        self.assertEqual(console.artifacts()[0]["kind"], "report")
        self.assertTrue(console.delete_artifact(art["id"]))

    def test_snapshot_has_every_surface_and_gesture_action_is_allow_listed(self):
        console.add_daily_task("Check the server", "06:00")
        console.add_note("Server", "Restart on Fridays.")
        snap = console.snapshot()
        for key in ("mode", "settings", "daily_tasks", "todos", "notes", "reminders",
                    "sessions", "artifacts", "work_log", "gestures"):
            self.assertIn(key, snap)
        from memory import config_manager
        config = {}

        def save_config(name, data):
            config.clear()
            config.update(data)

        with patch.object(config_manager, "get_plugin_config", side_effect=lambda name: dict(config)), \
             patch.object(config_manager, "save_plugin_config", side_effect=save_config), \
             patch.object(config_manager, "get_hud_style", return_value="face"), \
             patch.object(config_manager, "save_hud_style"):
            console.update_settings(gesture_actions={"wave": "run_shell_command"})
            self.assertNotEqual(console.gesture_action("wave"), "run_shell_command")
            self.assertIn(console.gesture_action("wave"), console._SAFE_ACTIONS)
            console.update_settings(gesture_actions={"wave": "previous_track"})
            self.assertEqual(console.gesture_action("wave"), "previous_track")


class SafeDownloadTests(unittest.TestCase):
    def setUp(self):
        self.workdir = Path(TMP.name) / "task"
        self.tools = TaskTools(self.workdir, ["download_file"], log=lambda *_: None)
        for name in ("notes", "todos", "reminders", "sessions", "artifacts", "worklog"):
            (DATA / f"{name}.json").unlink(missing_ok=True)

    def test_download_saves_a_sanitised_name_inside_the_task_folder(self):
        response = FakeResponse(b"%PDF-1.7 test", 200, {"Content-Length": "12"})
        with patch.object(web, "check_url", side_effect=lambda u: u), \
             patch("requests.get", return_value=response) as get:
            result = self.tools.execute("download_file", {
                "url": "https://example.test/report.pdf",
                "filename": "../../evil.pdf",
            })
        self.assertIn("status=done", result)
        target = self.workdir / "files" / "downloads" / "evil.pdf"
        self.assertEqual(target.read_bytes(), b"%PDF-1.7 test")
        self.assertEqual(get.call_args.args[0], "https://example.test/report.pdf")
        self.assertEqual(console.artifacts()[0]["title"], "evil.pdf")

    def test_private_redirect_is_rechecked_and_refused(self):
        seen = []

        def check(url):
            seen.append(url)
            if "127.0.0.1" in url or "localhost" in url:
                raise web.Refused("the address points at a local or private network")
            return url

        first = FakeResponse(redirect="http://127.0.0.1/admin")
        with patch.object(web, "check_url", side_effect=check), \
             patch("requests.get", return_value=first) as get:
            result = self.tools.execute("download_file", {
                "url": "https://example.test/file.txt"})
        self.assertIn("status=failed", result)
        self.assertEqual(seen, ["https://example.test/file.txt", "http://127.0.0.1/admin"])
        self.assertEqual(get.call_count, 1)
        self.assertFalse((self.workdir / "files" / "downloads" / "file.txt").exists())

    def test_a_redirect_loop_stops_before_writing(self):
        response = FakeResponse(redirect="https://example.test/loop")
        with patch.object(web, "check_url", side_effect=lambda u: u), \
             patch("requests.get", return_value=response) as get:
            result = self.tools.execute("download_file", {
                "url": "https://example.test/loop"})
        self.assertIn("too many redirects", result)
        self.assertEqual(get.call_count, web._MAX_REDIRECTS + 1)
        self.assertEqual(console.artifacts(), [])

    def test_declared_size_over_the_cap_is_refused_before_writing(self):
        response = FakeResponse(b"x", 200, {"Content-Length": str(51 * 1024 * 1024)})
        with patch.object(web, "check_url", side_effect=lambda u: u), \
             patch("requests.get", return_value=response):
            result = self.tools.execute("download_file", {
                "url": "https://example.test/big.zip", "max_mb": 50})
        self.assertIn("larger than the 50 MB cap", result)
        self.assertEqual(console.artifacts(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
