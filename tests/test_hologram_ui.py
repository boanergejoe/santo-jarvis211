"""Offscreen Qt tests for the holographic UI additions.

Covers the neural-network centrepiece, the general floating-panel manager, the
launcher/file-explorer panels and the reduced-motion switch. No real desktop,
camera, model or network is used. Run with the project interpreter:

    .venv\\Scripts\\python.exe tests\\test_hologram_ui.py

On a machine without PyQt6 the test is skipped, so the stdlib suite still runs.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent, QPainter, QPixmap
    from PyQt6.QtWidgets import QApplication, QCheckBox, QLabel
    from gui.hud import HudCanvas
    from gui.mcp_panel import MCPPanel
    from gui.neural import DEFAULT_EDGES, DEFAULT_NODES, NeuralLayer
    from gui.panels import FloatingPanel, PanelManager
    from gui.workspace_panels import AppLauncherPanel, FileExplorerPanel
    from memory import config_manager
    from ui import JarvisUI
    QT_OK = True
except Exception as exc:                       # pragma: no cover - environment
    QT_OK = False
    IMPORT_ERROR = exc


@unittest.skipUnless(QT_OK, "PyQt6 is not installed in this interpreter")
class NeuralTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_default_topology_maps_the_twelve_modules(self):
        layer = NeuralLayer()
        ids = {n.id for n in layer.nodes}
        self.assertEqual(len(layer.nodes), len(DEFAULT_NODES))
        self.assertTrue({"core", "voice", "brain", "tools", "agents",
                         "automation", "security", "ui", "hands"} <= ids)
        self.assertTrue(set(DEFAULT_EDGES) <= {(a, b) for a, b in layer.edges})
        for node in layer.nodes:
            self.assertTrue(layer.info(node.id))

    def test_hit_test_finds_a_node_and_rejects_empty_space(self):
        layer = NeuralLayer()
        from PyQt6.QtCore import QRectF
        rect = QRectF(50, 30, 500, 420)
        # core is at the centre of the paint rectangle
        found = layer.hit_test(QPointF(rect.left() + 0.5 * rect.width(),
                                       rect.top() + 0.46 * rect.height()), rect)
        self.assertIsNotNone(found)
        self.assertEqual(found.id, "core")
        self.assertIsNone(layer.hit_test(QPointF(-500, -500), rect))

    def test_step_advances_and_reduced_motion_freezes(self):
        layer = NeuralLayer()
        layer.step(0.05, amp=0.8, active=True)
        self.assertGreater(layer.phase, 0)
        frozen = NeuralLayer(reduced_motion=True)
        frozen.step(0.05, amp=1.0, active=True)
        self.assertEqual(frozen.phase, 0.0)
        self.assertTrue(frozen.snapshot()["reduced_motion"])

    def test_paint_into_a_pixmap_does_not_raise(self):
        layer = NeuralLayer()
        layer.step(0.05, amp=0.5, active=True)
        pm = QPixmap(560, 460)
        pm.fill()
        p = QPainter(pm)
        from PyQt6.QtGui import QColor
        from PyQt6.QtCore import QRectF
        layer.paint(p, QRectF(20, 20, 520, 400), QColor("#00e5ff"),
                    QColor("#7cf7ff"), QColor("#000308"))
        p.end()
        self.assertFalse(pm.isNull())

    def test_hud_renders_neural_style_and_clicks_a_node(self):
        canvas = HudCanvas("", "S.A.N.T.O")
        canvas.resize(600, 520)
        canvas.hud_style = "neural"
        canvas.set_reduced_motion(True)
        pm = QPixmap(600, 520)
        pm.fill()
        p = QPainter(pm)
        canvas.render(p)
        p.end()
        self.assertFalse(pm.isNull())

        seen = []
        canvas.nodeClicked.connect(lambda a, b: seen.append((a, b)))
        fw = min(canvas.width(), canvas.height())
        sy = min(canvas.height() / 2 + fw * 0.38, canvas.height() - 74.0)
        band_h = max(60.0, sy - 14.0 - 30.0)
        rect_left = canvas.width() / 2 - fw * 0.46
        x = rect_left + 0.50 * fw * 0.92
        y = 30.0 + 0.46 * band_h
        event = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(x, y),
                            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
        canvas.mousePressEvent(event)
        self.assertEqual(seen, [("core", "S.A.N.T.O")])
        canvas.close()


@unittest.skipUnless(QT_OK, "PyQt6 is not installed in this interpreter")
class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _content(self, parent=None):
        from PyQt6.QtWidgets import QLabel
        return QLabel("body", parent)

    def test_panel_move_resize_minimize_restore_close(self):
        parent = QApplication.instance().topLevelWidgets()[0] if \
            QApplication.instance().topLevelWidgets() else None
        panel = FloatingPanel("Test", self._content(), parent, key="test")
        panel.show()
        panel.move(120, 90)
        panel.resize(500, 360)
        self.assertEqual((panel.x(), panel.y()), (120, 90))
        self.assertEqual(panel.snapshot()["width"], 500)
        panel.set_minimized(True)
        self.assertTrue(panel.is_minimized())
        self.assertLess(panel.height(), 100)
        panel.set_minimized(False)
        self.assertFalse(panel.is_minimized())
        self.assertEqual(panel.height(), 360)
        closed = []
        panel.closed.connect(lambda p: closed.append(p.key))
        panel.close()
        self.assertEqual(closed, ["test"])

    def test_manager_open_toggle_organize_and_close_all(self):
        parent = QApplication.instance().topLevelWidgets()[0] if \
            QApplication.instance().topLevelWidgets() else None
        manager = PanelManager(parent)
        one = manager.open("one", "One", lambda: self._content())
        manager.open("two", "Two", lambda: self._content())
        self.assertEqual(len(manager.snapshot()), 2)
        self.assertIs(manager.open("one", "One", lambda: self._content()), one)
        self.assertEqual(manager.minimize_all(), 2)
        self.assertEqual(manager.restore_all(), 2)
        self.assertEqual(manager.organize(), 2)
        self.assertNotEqual(manager.get("one").pos(), manager.get("two").pos())
        self.assertEqual(manager.close_all(), 2)
        self.assertEqual(manager.snapshot(), [])

    def test_launcher_uses_stored_apps_and_launches_without_a_shell(self):
        from PyQt6.QtCore import QProcess
        apps = [{"name": "Editor", "command": "editor.exe"}]
        with patch.object(config_manager, "get_launcher_apps", return_value=apps), \
             patch.object(config_manager, "save_launcher_apps") as save, \
             patch.object(QProcess, "startDetached", return_value=(True, 42)) as run:
            panel = AppLauncherPanel()
            panel._list.setCurrentRow(0)
            events = []
            panel.launched.connect(events.append)
            self.assertTrue(panel.launch_selected())
            self.assertEqual(run.call_args.args[0], "editor.exe")
            self.assertTrue(events)
            self.assertEqual(panel.snapshot(), apps)
            self.assertEqual(save.call_count, 0)
        panel.close()

    def test_explorer_is_read_only_and_reports_selection(self):
        with tempfile.TemporaryDirectory(prefix="santo-explorer-test-") as tmp:
            panel = FileExplorerPanel(tmp)
            snap = panel.snapshot()
            # Compare resolved paths: Windows can report the same folder with
            # an 8.3 short name (RUNNER~1) or its full spelling.
            self.assertEqual(Path(snap["root"]).resolve(), Path(tmp).resolve())
            self.assertIsInstance(snap["selected"], str)
            panel.set_root(str(Path.home()))
            self.assertEqual(Path(panel.snapshot()["root"]).resolve(),
                             Path.home().resolve())
            panel.close()

    def test_config_helpers_round_trip_in_an_isolated_config(self):
        with tempfile.TemporaryDirectory(prefix="santo-panel-config-") as tmp:
            old_dir, old_file = config_manager.CONFIG_DIR, config_manager.CONFIG_FILE
            config_manager.CONFIG_DIR = Path(tmp) / "config"
            config_manager.CONFIG_FILE = config_manager.CONFIG_DIR / "api_keys.json"
            try:
                self.assertFalse(config_manager.get_reduced_motion())
                config_manager.save_reduced_motion(True)
                self.assertTrue(config_manager.get_reduced_motion())
                config_manager.save_launcher_apps([
                    {"name": "A", "command": "a.exe"}, {"name": "", "command": "b"}])
                self.assertEqual(config_manager.get_launcher_apps(),
                                 [{"name": "A", "command": "a.exe"}])
            finally:
                config_manager.CONFIG_DIR, config_manager.CONFIG_FILE = old_dir, old_file


@unittest.skipUnless(QT_OK, "PyQt6 is not installed in this interpreter")
class McpPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_catalog_lists_tools_and_emits_a_direct_human_toggle(self):
        payload = {"servers": [{
            "name": "srv", "command": "server.exe", "connected": True,
            "error": "", "tools": [
                {"name": "echo", "description": "Echo text", "enabled": True,
                 "reason": ""},
                {"name": "danger", "description": "Needs approval",
                 "enabled": False, "reason": "disabled in MCP settings"},
            ]}], "error": ""}
        panel = MCPPanel(payload)
        labels = [w.text() for w in panel.findChildren(QLabel)]
        self.assertTrue(any("srv — connected" in text for text in labels))
        self.assertTrue(any("Needs approval" in text for text in labels))
        switches = {w.text(): w for w in panel.findChildren(QCheckBox)}
        self.assertEqual(set(switches), {"echo", "danger"})
        self.assertTrue(switches["echo"].isChecked())
        self.assertFalse(switches["danger"].isChecked())

        seen = []
        panel.toolToggled.connect(lambda *args: seen.append(args))
        switches["danger"].setChecked(True)
        self.assertEqual(seen[-1], ("srv", "danger", True))
        panel.close()

    def test_empty_catalog_has_a_readable_placeholder(self):
        panel = MCPPanel({"servers": [], "error": ""})
        labels = [w.text() for w in panel.findChildren(QLabel)]
        self.assertTrue(any("No MCP servers are configured" in text
                            for text in labels))
        self.assertEqual(panel.findChildren(QCheckBox), [])
        panel.close()

    def test_ui_method_only_emits_the_payload(self):
        class FakeSignal:
            def __init__(self):
                self.sent = []

            def emit(self, value):
                self.sent.append(value)

        class FakeWindow:
            def __init__(self):
                self._mcp_sig = FakeSignal()

        payload = {"servers": [{"name": "srv"}], "error": ""}
        proxy = JarvisUI.__new__(JarvisUI)   # no window, no widget, no I/O
        proxy._win = FakeWindow()
        proxy.show_mcp_tools(payload)
        self.assertEqual(proxy._win._mcp_sig.sent, [payload])
        self.assertIsNot(proxy._win._mcp_sig.sent[0], payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
