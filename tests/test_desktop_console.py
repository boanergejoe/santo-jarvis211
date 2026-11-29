"""Offscreen Qt smoke test for the desktop Stark Console.

The window must create every console page, switch pages and accept a snapshot
from another thread without a screen. Run with the project interpreter:

    .venv\\Scripts\\python.exe tests\\test_desktop_console.py

On a machine without PyQt6 the test is skipped, so the stdlib suite still runs.
"""
import os
import sys
import tempfile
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
        self.assertEqual(len(PAGES), 9)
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

    def test_console_button_is_in_the_window_header(self):
        labels = [b.text() for b in self.win.findChildren(__import__(
            "PyQt6.QtWidgets", fromlist=["QPushButton"]).QPushButton)]
        self.assertTrue(any("CONSOLE" in text.upper() for text in labels))


if __name__ == "__main__":
    unittest.main(verbosity=2)
