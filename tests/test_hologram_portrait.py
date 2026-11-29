"""Tests for the v1.1.13 human-hologram portrait.

The source checks run everywhere, including headless Linux CI. The render check
uses QImage directly (no QWidget, no event loop) and skips cleanly if Qt cannot
be imported at all.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


class HologramSourceTests(unittest.TestCase):
    def test_desktop_renderer_lights_real_geometry(self):
        src = _read("core/avatar.py").lower()
        for token in (
            "_skin_warm", "_hair_warm", "def _paint_hair",
            "def _paint_hair_strands", "sclera", "catchlight",
            "nose landmarks", "lower-lip highlight", "qradialgradient",
        ):
            with self.subTest(token=token):
                self.assertIn(token, src)

    def test_phone_renderer_uses_the_same_portrait_language(self):
        src = _read("mobile/avatar.js").lower()
        for token in (
            "hairv", "skinrgb", "hairrgb", "createradialgradient",
            "catchlight", "nostril shadows", "lips keep the articulation",
            "projection scaffolding",
        ):
            with self.subTest(token=token):
                self.assertIn(token, src)

    def test_stage_adds_a_projection_scan_without_touching_controls(self):
        html = _read("mobile/index.html")
        self.assertIn("#avatar-stage::after", html)
        self.assertIn("pointer-events: none", html)
        self.assertIn("repeating-linear-gradient", html)

    def test_installed_pwas_get_the_new_shell(self):
        sw = _read("mobile/sw.js")
        self.assertIn("const CACHE = 'santo-shell-v9';", sw)
        self.assertIn("'/avatar.js'", sw)

    def test_hud_button_names_the_new_portrait(self):
        src = _read("gui/window.py")
        self.assertIn("HUD: HOLOGRAM PORTRAIT", src)
        self.assertIn("A lit human hologram", src)


class HologramRenderTests(unittest.TestCase):
    def test_portrait_paints_a_lit_volume(self):
        try:
            from PyQt6.QtGui import QColor, QImage, QPainter
            from core.avatar import HoloAvatar
        except Exception as exc:  # pragma: no cover - depends on the runner
            self.skipTest(f"Qt renderer unavailable: {exc}")

        bg = QColor(0, 5, 10)
        img = QImage(320, 360, QImage.Format.Format_ARGB32)
        img.fill(bg)
        avatar = HoloAvatar()
        for _ in range(12):
            avatar.step(1 / 60, 0.22, speaking=True, state="LISTENING")
        painter = QPainter(img)
        try:
            avatar.paint(painter, 160, 145, 108,
                         QColor(87, 215, 255), QColor(167, 139, 250), bg)
        finally:
            painter.end()

        colours = set()
        warm_pixels = 0
        for y in range(30, 300, 5):
            for x in range(40, 280, 5):
                colours.add(img.pixel(x, y))
                c = img.pixelColor(x, y)
                # A cyan theme must not repaint the face blue: skin stays warm.
                if (c.red() > c.green() + 2 and c.green() >= c.blue() - 3
                        and c.red() > 60):
                    warm_pixels += 1
        self.assertGreater(len(colours), 40, "portrait should have lit shading")
        self.assertGreater(warm_pixels, 80,
                           "the face should have warm skin under a cyan theme")


if __name__ == "__main__":
    unittest.main(verbosity=2)
