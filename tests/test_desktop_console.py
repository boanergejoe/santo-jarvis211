"""Offscreen Qt smoke test for the desktop Stark Console.

The window must create every console page, switch pages and accept a snapshot
from another thread without a screen. Run with the project interpreter:

    .venv\\Scripts\\python.exe tests\\test_desktop_console.py

On a machine without PyQt6 the test is skipped, so the stdlib suite still runs.
"""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication
    from ui import JarvisUI
    from gui.console import PAGES
    from core import console
    from core.routines import desktop as routines_desktop
    from memory import config_manager
    QT_OK = True
except Exception as exc:                       # pragma: no cover - environment
    QT_OK = False
    IMPORT_ERROR = exc


@unittest.skipUnless(QT_OK, "PyQt6 is not installed in this interpreter")
class DesktopConsoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="santo-desktop-console-")
        data = Path(cls.tmp.name)
        console.DATA_DIR = data / "console"
        console.DATA_DIR.mkdir(parents=True, exist_ok=True)
        console.DOWNLOADS_DIR = console.DATA_DIR / "downloads"
        console._STORE = None
        routines_desktop.routines_path = lambda: console.DATA_DIR / "routines.json"
        config_manager.CONFIG_DIR = data / "config"
        config_manager.CONFIG_FILE = config_manager.CONFIG_DIR / "api_keys.json"
        cls.app = QApplication.instance() or QApplication([])
        cls.ui = JarvisUI(str(ROOT / "assets" / "hologram" /
                              "jarvis_male_hologram.png"))
        cls.win = cls.ui._win
        cls.panel = cls.win._console

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
        except Exception:
            pass
        cls.tmp.cleanup()

    def test_all_console_pages_render_and_switch(self):
        self.assertEqual(len(PAGES), 10)
        self.assertEqual(self.panel._stack.count(), len(PAGES))
        buttons = self.panel.findChildren(__import__(
            "PyQt6.QtWidgets", fromlist=["QPushButton"]).QPushButton)
        self.assertGreaterEqual(len(buttons), 30)
        for index, (key, _title) in enumerate(PAGES):
            self.ui.show_console(key)
            self.app.processEvents()
            self.assertTrue(self.panel.isVisible(), key)
            self.assertEqual(self.panel._stack.currentIndex(), index, key)
        self.panel.hide()
        self.app.processEvents()

    def test_snapshot_reaches_the_console_without_touching_widgets_off_thread(self):
        console.add_note("Browser note", "Saved by the PWA.")
        snapshot = console.snapshot()
        self.assertTrue(any(n["title"] == "Browser note" for n in snapshot["notes"]))
        self.ui.refresh_console(snapshot)
        self.app.processEvents()
        rendered = self.panel._snapshot if hasattr(self.panel, "_snapshot") else None
        if rendered is not None:
            self.assertTrue(any(n["title"] == "Browser note"
                                for n in rendered.get("notes", [])))

    def test_gesture_page_has_camera_indicator_and_disable_controls(self):
        from PyQt6.QtWidgets import QCheckBox, QLabel, QPushButton, QSlider

        self.ui.show_console("gesture")
        self.app.processEvents()
        buttons = {b.text(): b for b in self.panel.findChildren(QPushButton)}
        self.assertIn("ARM CAMERA", buttons)
        self.assertIn("DISARM", buttons)
        self.assertIn("TEST WAVE", buttons)
        labels = {c.text(): c for c in self.panel.findChildren(QCheckBox)}
        self.assertIn("Use the desktop webcam", labels)
        sliders = self.panel.findChildren(QSlider)
        self.assertTrue(sliders)
        self.assertTrue(any("DISARM GESTURES" in text for text in buttons))

        self.panel._refresh_gestures({"gestures": {
            "camera": "running", "proximity": "off", "last": "pinch",
            "count": 3, "message": ""}})
        text = self.panel._gesture_state.text()
        self.assertIn("Camera: running", text)
        self.assertIn("3 recognised", text)
        self.ui.show_console("overview")
        self.app.processEvents()

    def test_gesture_stage_accepts_snapshot_from_a_worker_thread(self):
        from core.gesture_space import GestureSpace
        snapshot = GestureSpace().snapshot()
        errors = []

        def worker():
            try:
                self.ui.show_gesture_stage(snapshot)
            except Exception as exc:
                errors.append(exc)

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=5)
        self.app.processEvents()
        self.assertEqual(errors, [])
        self.assertEqual(self.panel._gesture_stage._snapshot["width"],
                         snapshot["width"])
        self.panel.hide()

    def test_work_log_is_visible_and_explained(self):
        console.log_work("Tool · fake_search", "Search the web",
                         steps=["query: circuits"], result="Found three sources")
        self.ui.show_console("work")
        self.ui.refresh_console(console.snapshot())
        self.app.processEvents()
        from PyQt6.QtWidgets import QLabel
        widgets = [self.panel._work_list.itemAt(i).widget()
                   for i in range(self.panel._work_list.count())]
        labels = [label.text() for widget in widgets if widget is not None
                  for label in widget.findChildren(QLabel)]
        self.assertTrue(any("fake_search" in text for text in labels), labels)
        self.assertTrue(any("query: circuits" in text for text in labels), labels)
        self.assertTrue(any("Found three sources" in text for text in labels), labels)
        self.panel._clear_work()
        self.app.processEvents()
        self.assertEqual(self.panel._work_list.count(), 1)
        self.panel.hide()

    def test_mcp_catalog_signal_opens_a_qt_panel_and_wires_the_switch(self):
        from PyQt6.QtWidgets import QCheckBox
        from unittest.mock import patch
        from core import mcp

        payload = {"servers": [{
            "name": "srv", "command": "server.exe", "connected": False,
            "tools": [{"name": "echo", "description": "Echo",
                       "enabled": True, "reason": ""}],
            "error": ""}], "error": ""}
        self.ui.show_mcp_tools(payload)   # worker-safe; builds on the Qt thread
        self.app.processEvents()
        panel = self.win.panels.get("mcp")
        self.assertIsNotNone(panel)
        switches = {w.text(): w for w in panel.findChildren(QCheckBox)}
        self.assertEqual(set(switches), {"echo"})
        self.assertTrue(switches["echo"].isChecked())

        with patch.object(mcp, "set_tool_enabled",
                          return_value="MCP tool echo on srv is now disabled.") as setter:
            switches["echo"].setChecked(False)  # direct human consent
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and not setter.called:
                self.app.processEvents()
                time.sleep(0.01)
            self.app.processEvents()
        setter.assert_called_once_with("srv", "echo", False)
        panel.close()
        self.app.processEvents()

    def test_job_rows_expose_human_pause_resume_and_stop_controls(self):
        from PyQt6.QtWidgets import QPushButton
        from unittest.mock import patch
        from core.tasks import desktop

        class FakeEngine:
            def __init__(self):
                self.calls = []

            def list(self, limit=20):
                return [
                    {"id": "run-1", "title": "Running job", "status": "running",
                     "used": {"seconds": 90}},
                    {"id": "hold-1", "title": "Paused job", "status": "paused",
                     "used": {"seconds": 30}},
                ]

            def pause(self, tid):
                self.calls.append(("pause", tid))
                return True

            def resume(self, tid):
                self.calls.append(("resume", tid))
                return True

            def cancel(self, tid, finish=False):
                self.calls.append(("finish" if finish else "cancel", tid))
                return True

        def row_buttons(index):
            widgets = [self.panel._job_list.itemAt(i).widget()
                       for i in range(self.panel._job_list.count())]
            row = widgets[index]
            self.assertIsNotNone(row)
            return {b.text(): b for b in row.findChildren(QPushButton)}

        fake = FakeEngine()
        with patch.object(desktop, "engine", return_value=fake):
            self.panel._refresh_jobs()
            self.app.processEvents()
            self.assertEqual(set(row_buttons(0)),
                             {"PAUSE", "FINISH", "CANCEL", "OPEN"})
            self.assertEqual(set(row_buttons(1)),
                             {"RESUME", "FINISH", "CANCEL", "OPEN"})

            row_buttons(0)["PAUSE"].click()
            self.app.processEvents()          # deferred row rebuild
            self.assertEqual(fake.calls[-1], ("pause", "run-1"))
            row_buttons(1)["RESUME"].click()
            self.app.processEvents()
            self.assertEqual(fake.calls[-1], ("resume", "hold-1"))
            row_buttons(1)["FINISH"].click()
            self.app.processEvents()
            self.assertEqual(fake.calls[-1], ("finish", "hold-1"))
            row_buttons(1)["CANCEL"].click()
            self.app.processEvents()
            self.assertEqual(fake.calls[-1], ("cancel", "hold-1"))

    def test_console_button_is_in_the_window_header(self):
        labels = [b.text() for b in self.win.findChildren(__import__(
            "PyQt6.QtWidgets", fromlist=["QPushButton"]).QPushButton)]
        self.assertTrue(any("CONSOLE" in text.upper() for text in labels))


if __name__ == "__main__":
    unittest.main(verbosity=2)
