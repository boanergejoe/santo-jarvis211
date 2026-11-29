"""Offline tests for the event bus, event routines and file-change source.

No Qt, no network, no watcher package. Config, the routine clock and the
publisher are patched at their module boundaries.
Run: python tests/test_event_automation.py
"""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from core import automation, event_bus  # noqa: E402
from core.routines import engine as routines_engine  # noqa: E402
from actions import routines as routines_action  # noqa: E402


class Host:
    def __init__(self, ready=True):
        self.ready_flag = ready
        self.said = []
        self.prompts = []
        self.tasks = []

    def ready(self):
        return self.ready_flag

    def idle_seconds(self):
        return 0.0

    def say(self, text):
        self.said.append(text)

    def prompt(self, text):
        self.prompts.append(text)

    def builtin(self, name, options):
        pass

    def start_task(self, text, agent, minutes, deliver):
        self.tasks.append(text)

    def log(self, text):
        pass


def make_engine(host=None, clock=None):
    host = host or Host()
    clock = clock or (lambda: datetime.now().astimezone().timestamp())
    unique = f"santo-event-test-{time.monotonic_ns()}.json"
    eng = routines_engine.RoutineEngine(
        Path(tempfile.gettempdir()) / unique,
        host, clock=clock, mono=lambda: 1000.0, tick=60.0,
        log=lambda msg: None, autostart=False)
    eng._save = lambda: None  # keep the test off disk
    return eng


class EventBusTests(unittest.TestCase):
    def setUp(self):
        with event_bus._lock:
            event_bus._subs.clear()
            event_bus._seen.clear()
            event_bus._recent.clear()
            event_bus._dropped_duplicates = 0
            event_bus._dropped_rate = 0
            event_bus._dropped_callbacks = 0
            event_bus._history.clear()
            event_bus._dead.clear()
            event_bus._redelivered = 0

    def test_publish_calls_matching_subscribers(self):
        got = []
        event_bus.subscribe("file.changed", lambda e: got.append(e))
        event_bus.subscribe("*", lambda e: got.append(e))
        self.assertTrue(event_bus.publish_simple("file.changed", "files", {"count": 1}))
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0].type, "file.changed")
        self.assertEqual(got[0].data["count"], 1)

    def test_dedupe_suppresses_second_event_in_window(self):
        got = []
        event_bus.subscribe("file.changed", lambda e: got.append(e))
        cfg = {"enabled": True, "max_events_per_minute": 30, "dedupe_window_seconds": 60}
        with patch.object(event_bus, "load_config", return_value=cfg):
            self.assertTrue(event_bus.publish_simple("file.changed", dedupe_key="same"))
            self.assertFalse(event_bus.publish_simple("file.changed", dedupe_key="same"))
        self.assertEqual(len(got), 1)
        self.assertEqual(event_bus.status()["dropped_duplicates"], 1)

    def test_rate_limit_drops_excess_events(self):
        cfg = {"enabled": True, "max_events_per_minute": 2, "dedupe_window_seconds": 0}
        with patch.object(event_bus, "load_config", return_value=cfg):
            results = [event_bus.publish_simple("tick") for _ in range(3)]
        self.assertEqual(results, [True, True, False])
        self.assertEqual(event_bus.status()["dropped_rate"], 1)

    def test_bad_callback_does_not_break_other_subscribers(self):
        got = []

        def bad(e):
            raise RuntimeError("broken subscriber")

        event_bus.subscribe("x", bad)
        event_bus.subscribe("x", lambda e: got.append(e))
        self.assertTrue(event_bus.publish_simple("x"))
        self.assertEqual(len(got), 1)
        self.assertEqual(event_bus.status()["dropped_callbacks"], 1)

    def test_history_and_dead_letters_are_bounded_and_redacted(self):
        def bad(e):
            raise RuntimeError("token=hunter2 rejected")

        event_bus.subscribe("x", bad)
        event_bus.publish_simple("x", data={"token": "hunter2",
                                            "names": ["private-file.txt"]})
        record = event_bus.history()[0]
        self.assertEqual(record["type"], "x")
        self.assertEqual(record["failed"], 1)
        self.assertNotIn("hunter2", str(record))
        self.assertEqual(record["data"]["token"], "[redacted]")
        dead = event_bus.dead_letters()
        self.assertEqual(len(dead), 1)
        self.assertNotIn("hunter2", str(dead))
        self.assertNotIn("event", dead[0])  # no second copy of the payload

    def test_redeliver_retries_only_the_failed_subscriber(self):
        calls = []
        state = {"fail": True}

        def flaky(e):
            calls.append(e.type)
            if state["fail"]:
                raise RuntimeError("temporarily down")

        event_bus.subscribe("x", flaky)
        event_bus.subscribe("x", lambda e: calls.append("good"))
        event_bus.publish_simple("x")
        self.assertEqual(calls, ["x", "good"])
        dead_id = event_bus.dead_letters()[0]["id"]
        self.assertFalse(event_bus.redeliver("unknown"))
        self.assertFalse(event_bus.redeliver(dead_id))
        self.assertEqual(event_bus.dead_letters()[0]["attempts"], 2)
        state["fail"] = False
        self.assertTrue(event_bus.redeliver(dead_id))
        self.assertEqual(calls[-2:], ["x", "x"])
        self.assertEqual(event_bus.dead_letters(), [])
        self.assertEqual(event_bus.status()["redelivered"], 1)


class EventRoutineTests(unittest.TestCase):
    def test_event_trigger_validation_and_description(self):
        with self.assertRaises(ValueError):
            routines_engine.RoutineEngine._check_trigger({"type": "event"})
        trig = routines_engine.RoutineEngine._check_trigger(
            {"type": "event", "event": "file.changed", "source": "files",
             "contains": "RELEASE", "cooldown": 5})
        self.assertEqual(trig["event"], "file.changed")
        self.assertEqual(trig["cooldown"], 5)

        host = Host()
        eng = make_engine(host)
        r = eng.add("watch", "say", "a file changed", trigger=trig, quiet=False)
        self.assertIn("when file.changed", eng.describe(r))
        self.assertIn("from files", eng.describe(r))

    def test_fire_event_matches_type_source_and_contains(self):
        host = Host()
        eng = make_engine(host)
        eng.add("a", "say", "first", trigger={"type": "event", "event": "file.changed"}, quiet=False)
        eng.add("b", "say", "second", trigger={"type": "event", "event": "file.changed",
                                               "source": "phone"}, quiet=False)
        eng.add("c", "say", "third", trigger={"type": "event", "event": "file.changed",
                                              "contains": "release"}, quiet=False)

        results = eng.fire_event({"type": "file.changed", "source": "files",
                                  "data": {"names": ["RELEASE notes"]}})
        self.assertEqual(results, ["ran"])
        self.assertEqual(host.said, ["first"])

        results = eng.fire_event({"type": "file.changed", "source": "phone", "data": {}})
        self.assertEqual(len(results), 2)  # first and the phone-specific one
        self.assertEqual(len(host.said), 3)

    def test_event_routine_can_start_a_task(self):
        host = Host()
        eng = make_engine(host)
        eng.add("task", "task", "summarise the new file",
                trigger={"type": "event", "event": "file.changed"}, quiet=False)
        self.assertEqual(eng.fire_event({"type": "file.changed", "source": "files"}), ["ran"])
        self.assertEqual(host.tasks, ["summarise the new file"])

    def test_quiet_holds_back_event_routine(self):
        moment = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0).timestamp()
        host = Host()
        eng = make_engine(host, clock=lambda: moment)
        start = datetime.fromtimestamp(moment).astimezone().hour
        end = (start + 1) % 24
        eng.set_quiet_hours(f"{start:02d}:00-{end:02d}:00")
        eng.add("quiet", "say", "held", trigger={"type": "event", "event": "x"}, quiet=True)
        self.assertEqual(eng.fire_event({"type": "x"}), [])
        self.assertEqual(host.said, [])

    def test_routine_action_builds_event_trigger(self):
        trig = routines_action._trigger({"on": "event", "event": "phone.command",
                                         "event_source": "phone", "event_contains": "reminder"})
        self.assertEqual(trig, {"type": "event", "event": "phone.command",
                                "source": "phone", "contains": "reminder", "cooldown": 0})


class AutomationAttachTests(unittest.TestCase):
    def test_partial_reattach_preserves_the_routines_host(self):
        """event_file.start() calls attach(player=..., log=...) only.

        That must not clear the routines host installed at boot, or every
        event-triggered routine stops firing after "watch this folder".
        """
        old = (automation._routines, automation._player, automation._log_fn,
               automation._attached)
        host = Host()
        player = object()
        log = lambda msg: None
        try:
            automation._routines = host
            automation._player = None
            automation._log_fn = None
            automation._attached = True
            with patch.object(event_bus, "load_config",
                              return_value={"enabled": False}), \
                 patch.object(event_bus, "subscribe", return_value="noop"):
                automation.attach(player=player, log=log)
            self.assertIs(automation._routines, host)
            self.assertIs(automation._player, player)
            self.assertIs(automation._log_fn, log)
        finally:
            (automation._routines, automation._player, automation._log_fn,
             automation._attached) = old


    def test_event_results_are_logged_without_event_data(self):
        old = (automation._routines, automation._log_fn)
        lines = []
        try:
            automation._routines = type("Host", (), {
                "fire_event": lambda self, event: ["ran"]})()
            automation._log_fn = lines.append
            automation._event_log.clear()
            event = event_bus.Event("file.changed", "files",
                                    {"names": ["private.txt"]})
            automation._on_event(event)
            self.assertTrue(any("event file.changed" in line for line in lines))
            self.assertNotIn("private.txt", " ".join(lines))
            entry = automation.event_log()[0]
            self.assertEqual(entry["outcome"], "delivered")
            self.assertNotIn("private.txt", str(entry))
        finally:
            automation._routines, automation._log_fn = old


class FileWatcherTests(unittest.TestCase):
    def test_burst_of_writes_becomes_one_event(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            b = Path(folder) / "b.txt"
            a.write_text("one", encoding="utf-8")
            b.write_text("two", encoding="utf-8")
            cfg = {"enabled": True, "poll_seconds": 1,
                   "max_events_per_minute": 100, "dedupe_window_seconds": 0,
                   "file_watch": {"enabled": True, "folders": [folder],
                                  "extensions": [".txt"], "max_file_kb": 64}}
            watcher = automation.FileWatcher()
            watcher.scan_once(cfg)                       # baseline
            a.write_text("one changed", encoding="utf-8")
            b.write_text("two changed", encoding="utf-8")
            published = []
            with patch.object(event_bus, "load_config", return_value=cfg), \
                 patch.object(automation, "publish", side_effect=lambda *args, **kw: published.append((args, kw))):
                watcher.loop_once()                      # quiet poll: not yet published
                self.assertEqual(published, [])
                watcher.loop_once()                      # settled: one event
            self.assertEqual(len(published), 1)
            self.assertEqual(published[0][0][0], "file.changed")
            self.assertEqual(published[0][0][2]["count"], 2)
            watcher.stop()

    def test_deleted_file_emits_a_removed_event(self):
        with tempfile.TemporaryDirectory() as folder:
            gone = Path(folder) / "gone.txt"
            gone.write_text("local", encoding="utf-8")
            cfg = {"enabled": True, "poll_seconds": 1,
                   "max_events_per_minute": 100, "dedupe_window_seconds": 0,
                   "file_watch": {"enabled": True, "folders": [folder],
                                  "extensions": [".txt"], "max_file_kb": 64}}
            watcher = automation.FileWatcher()
            watcher.scan_once(cfg)
            gone.unlink()
            published = []
            with patch.object(event_bus, "load_config", return_value=cfg), \
                 patch.object(automation, "publish",
                              side_effect=lambda *args, **kw: published.append((args, kw))):
                watcher.loop_once()
                watcher.loop_once()
            self.assertEqual(len(published), 1)
            self.assertEqual(published[0][0][0], "file.removed")
            self.assertEqual(published[0][0][2]["names"], ["gone.txt"])
            watcher.stop()

    def test_missing_folder_is_not_reported_as_mass_deletion(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Path(folder) / "a.txt"
            a.write_text("local", encoding="utf-8")
            cfg = {"enabled": True, "poll_seconds": 1,
                   "max_events_per_minute": 100, "dedupe_window_seconds": 0,
                   "file_watch": {"enabled": True, "folders": [folder],
                                  "extensions": [".txt"], "max_file_kb": 64}}
            watcher = automation.FileWatcher()
            watcher.scan_once(cfg)
            a.unlink()
            Path(folder).rmdir()  # the whole watched folder vanished
            published = []
            with patch.object(event_bus, "load_config", return_value=cfg), \
                 patch.object(automation, "publish",
                              side_effect=lambda *args, **kw: published.append((args, kw))):
                watcher.loop_once()
                watcher.loop_once()
            self.assertEqual(published, [])
            watcher.stop()

    def test_automation_status_has_no_secrets(self):
        self.assertIn("events", automation.status())
        self.assertIn("file_watcher", automation.status())
        self.assertNotIn("token", str(automation.status()))

    def test_worker_modules_import_no_qt(self):
        for path in ("core/event_bus.py", "core/automation.py", "plugins/event_file.py"):
            text = (ROOT / path).read_text(encoding="utf-8")
            self.assertNotIn("PyQt6", text, path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
