"""Offscreen Qt tests for holographic states and the engineering preview.

Run with the project interpreter:

    .venv\\Scripts\\python.exe tests\\test_engineering_ui.py

No real desktop, camera, model or network is used. On a machine without PyQt6
the Qt tests are skipped, while the pure-Python state tests still run.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core import cad, states                                     # noqa: E402
from core.states import HolographicStateMachine                  # noqa: E402

try:
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent, QPainter, QPixmap
    from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QPushButton
    from gui.engineering_panel import EngineeringPanel, EngineeringPreview
    from gui.hud import HudCanvas
    from gui.reactor import Reactor3D
    from gui.widgets import StateChip
    from memory import config_manager
    from ui import JarvisUI
    QT_OK = True
except Exception as exc:                                         # pragma: no cover
    QT_OK = False
    IMPORT_ERROR = exc


class StateVocabularyTests(unittest.TestCase):
    def test_legacy_names_normalize_without_losing_quiet_states(self):
        self.assertEqual(states.normalize_state("processing"), "THINKING")
        self.assertEqual(states.normalize_state("initialising"), "IDLE")
        self.assertEqual(states.normalize_state(""), "IDLE")
        self.assertEqual(states.phone_state("SLEEPING"), "sleeping")
        self.assertEqual(states.phone_state("muted"), "sleeping")
        self.assertEqual(states.phone_state("IDLE"), "active")
        self.assertTrue(states.is_active("RESEARCHING"))
        self.assertFalse(states.is_active("SLEEPING"))

    def test_tool_states_hold_but_conversation_states_do_not(self):
        for name in states.STATES:
            profile = states.profile(name)
            self.assertEqual(profile.name, name)
            self.assertIn(profile.phone, (
                "active", "listening", "thinking", "speaking", "researching",
                "engineering", "executing", "error", "sleeping", "offline"))
            self.assertGreaterEqual(profile.glow, 0.0)
            self.assertLessEqual(profile.glow, 1.0)
        self.assertGreater(states.hold_ms("ENGINEERING"), 0)
        self.assertGreater(states.hold_ms("ERROR"), 0)
        self.assertEqual(states.hold_ms("LISTENING"), 0)
        self.assertEqual(states.hold_ms("SPEAKING"), 0)

    def test_machine_records_real_transitions_only(self):
        machine = HolographicStateMachine("IDLE")
        self.assertTrue(machine.transition("engineering"))
        self.assertFalse(machine.transition("ENGINEERING"))
        self.assertEqual(machine.state, "ENGINEERING")
        snap = machine.snapshot()
        self.assertEqual(snap["state"], "ENGINEERING")
        self.assertEqual(snap["profile"]["phone"], "engineering")


@unittest.skipUnless(QT_OK, "PyQt6 is not installed in this interpreter")
class StateRenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_reactor_rate_and_energy_follow_the_shared_profile(self):
        research = Reactor3D()
        research.step(0.05, state="RESEARCHING")
        self.assertEqual(research.state, "RESEARCHING")
        self.assertAlmostEqual(research.energy, states.profile("RESEARCHING").glow)
        engineering = Reactor3D()
        engineering.step(0.05, state="ENGINEERING")
        self.assertGreater(engineering.spin, research.spin)
        self.assertGreater(engineering.energy, research.energy)
        frozen = Reactor3D()
        frozen.step(0.05, state="ENGINEERING", reduced_motion=True)
        self.assertEqual(frozen.spin, 0.0)

    def test_hud_and_chip_paint_new_states_without_error(self):
        canvas = HudCanvas("", "S.A.N.T.O")
        canvas.resize(420, 380)
        canvas.set_reduced_motion(True)
        canvas.state = "ENGINEERING"
        self.assertEqual(canvas._state_colour().name().lower(), "#00ff88")
        pm = QPixmap(420, 380)
        pm.fill()
        painter = QPainter(pm)
        canvas.render(painter)
        painter.end()
        self.assertFalse(pm.isNull())
        canvas.close()

        chip = StateChip()
        for name in states.STATES:
            chip.set_state(name)
        chip.set_state("RESEARCHING")
        self.assertEqual(chip._COLOURS["RESEARCHING"], "TEXT_MED")
        self.assertEqual(chip._COLOURS["ERROR"], "RED")


@unittest.skipUnless(QT_OK, "PyQt6 is not installed in this interpreter")
class EngineeringPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def _parts(kind="plate", spec=None):
        return [part.to_dict() for part in cad.build(kind, spec or {})]

    @staticmethod
    def _snapshot():
        return {
            "title": "Mounting plate", "project_id": "ptest", "version": 3,
            "kind": "plate", "model": {"name": "plate", "kind": "plate",
                                       "spec": {"width": 30, "depth": 24, "thickness": 4}},
            "parts": EngineeringPanelTests._parts("plate", {
                "width": 30, "depth": 24, "thickness": 4}),
            "validation": {"ok": True, "errors": [], "warnings": [],
                           "collisions": [], "total_volume_mm3": 2880,
                           "production_ready": False},
            "versions": [{"version": 1, "summary": "smaller plate", "kind": "plate",
                          "spec": {"width": 20, "depth": 20, "thickness": 3}}],
            "status": "plate · 1 part(s)",
        }

    def test_preview_orbits_pans_zooms_and_resets(self):
        view = EngineeringPreview()
        view.set_model(self._parts(), status="plate")
        view.resize(360, 300)
        info = view.snapshot()
        self.assertGreater(info["parts"], 0)
        self.assertGreater(info["triangles"], 0)
        self.assertEqual(info["yaw"], 32.0)

        press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(80, 80),
                            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
        move = QMouseEvent(QEvent.Type.MouseMove, QPointF(120, 100),
                           Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier)
        release = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(120, 100),
                              Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                              Qt.KeyboardModifier.NoModifier)
        view.mousePressEvent(press)
        view.mouseMoveEvent(move)
        view.mouseReleaseEvent(release)
        self.assertNotEqual(view.snapshot()["yaw"], 32.0)

        class _Wheel:
            def __init__(self, y):
                self._delta = type("Delta", (), {
                    "y": lambda self: y})()

            def angleDelta(self):
                return self._delta

        view.wheelEvent(_Wheel(120))
        self.assertGreater(view.snapshot()["zoom"], 1.0)

        pan = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(80, 80),
                          Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.ShiftModifier)
        view.mousePressEvent(pan)
        view.mouseMoveEvent(move)
        view.mouseReleaseEvent(release)
        self.assertNotEqual(view.snapshot()["pan"], [0.0, 0.0])

        view.set_exploded(True)
        self.assertTrue(view.snapshot()["exploded"])
        pm = QPixmap(360, 300)
        pm.fill()
        painter = QPainter(pm)
        view.render(painter)
        painter.end()
        self.assertFalse(pm.isNull())

        dbl = QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(100, 100),
                          Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.NoModifier)
        view.mouseDoubleClickEvent(dbl)
        reset = view.snapshot()
        self.assertEqual(reset["yaw"], 32.0)
        self.assertEqual(reset["zoom"], 1.0)
        self.assertEqual(reset["pan"], [0.0, 0.0])
        view.close()

    def test_panel_compares_a_recorded_version_and_toggles_exploded(self):
        panel = EngineeringPanel(self._snapshot())
        panel.resize(460, 380)
        combo = panel.findChild(QComboBox)
        self.assertEqual(combo.count(), 2)
        combo.setCurrentIndex(1)
        self.assertGreater(panel._preview.snapshot()["compare_parts"], 0)
        self.assertIn("orange", panel._details.text())
        box = panel.findChild(QCheckBox)
        box.setChecked(True)
        self.assertTrue(panel.snapshot()["exploded"])
        panel.findChild(QPushButton).click()
        self.assertEqual(panel._preview.snapshot()["yaw"], 32.0)
        panel.set_reduced_motion(True)
        self.assertTrue(panel.snapshot()["reduced_motion"])
        panel.close()


@unittest.skipUnless(QT_OK, "PyQt6 is not installed in this interpreter")
class JarvisUIBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="santo-engineering-ui-")
        data = Path(cls.tmp.name)
        config_manager.CONFIG_DIR = data / "config"
        config_manager.CONFIG_FILE = config_manager.CONFIG_DIR / "api_keys.json"
        cls.app = QApplication.instance() or QApplication([])
        cls.ui = JarvisUI(str(ROOT / "assets" / "hologram" /
                              "jarvis_male_hologram.png"))
        cls.messages = []
        cls.ui.on_phone_panel = lambda kind, payload: cls.messages.append((kind, payload))

    @classmethod
    def tearDownClass(cls):
        try:
            cls.ui._win.close()
        except Exception:
            pass
        cls.tmp.cleanup()

    def test_show_engineering_opens_the_panel_and_summarizes_to_phone(self):
        snapshot = EngineeringPanelTests._snapshot()
        self.ui.show_engineering(snapshot)
        QApplication.processEvents()
        panel = self.ui._win.panels.get("engineering")
        self.assertIsNotNone(panel)
        body = panel.findChild(EngineeringPanel)
        self.assertIsNotNone(body)
        self.assertEqual(body._snapshot["project_id"], "ptest")
        self.assertGreater(body._preview.snapshot()["triangles"], 0)
        phone = [p for k, p in self.messages if k == "content"
                 and p.get("title") == "Engineering preview"]
        self.assertTrue(phone)
        self.assertIn("Mounting plate", phone[-1]["text"])

    def test_state_signal_mirrors_phone_and_holds_brief_tool_states(self):
        self.ui.set_state("RESEARCHING")
        QApplication.processEvents()
        self.assertEqual(self.ui._win.hud.state, "RESEARCHING")
        seen = [p for k, p in self.messages if k == "state"]
        self.assertEqual(seen[-1]["state"], "researching")

        self.ui.set_state("ENGINEERING")
        self.ui.set_state("LISTENING")
        QApplication.processEvents()
        self.assertEqual(self.ui._win._state_machine.state, "ENGINEERING")
        self.assertEqual(self.ui._win.hud.state, "ENGINEERING")
        timer = self.ui._win._state_hold_timer
        timer.stop()
        self.ui._win._end_state_hold()
        self.assertEqual(self.ui._win.hud.state, "LISTENING")


if __name__ == "__main__":
    unittest.main(verbosity=2)
