"""Tests for the reference hologram projection port.

The filename is kept for runner compatibility with v1.1.13; the old warm-skin
portrait has been replaced by the MIT-licensed Iron Man suit and Arc Reactor
design from AbuZar-Ansarii/Jarvis. Source checks run everywhere; the render
check uses QImage directly (no QWidget, no event loop) and skips cleanly if Qt
cannot be imported.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ART = ("jarvis_core_cyan.png", "jarvis_core_gold.png",
       "jarvis_male_hologram.png", "jarvis_male_hologram_purple.png",
       "jarvis_male_hologram_gold.png")


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


class ReferenceHologramSourceTests(unittest.TestCase):
    def test_desktop_renderer_matches_reference_layers(self):
        src = _read("core/hologram.py").lower()
        for token in (
            "jarvis_male_hologram.png", "jarvis_core_cyan.png",
            "jarvis_core_gold.png", "emitter pedestal", "torso rings",
            "chest arc reactor", "42 radial", "orbital rings",
            "raster scanlines", "crossfaded", "0x00, 0xe5, 0xff",
            "0xba, 0x68, 0xc8", "0xff, 0xb3, 0x00",
        ):
            with self.subTest(token=token):
                self.assertIn(token, src)

    def test_phone_renderer_uses_the_same_projection_language(self):
        src = _read("mobile/avatar.js").lower()
        for token in (
            "hologram/", "jarvis_male_hologram.png", "jarvis_core_cyan.png",
            "setstyle", "drawpedestal", "drawtorso", "drawarc",
            "42 radial", "raster scanlines", "crossfade",
            "santo_hologram_style",
        ):
            with self.subTest(token=token):
                self.assertIn(token, src)

    def test_original_artwork_is_staged_for_every_shell(self):
        for rel in ("assets/hologram", "mobile/hologram",
                    "android/app/src/main/assets/standalone/hologram"):
            base = ROOT / rel
            for name in ART:
                with self.subTest(path=rel, name=name):
                    path = base / name
                    self.assertTrue(path.is_file(), f"missing {path}")
                    self.assertGreater(path.stat().st_size, 10000)

    def test_third_party_notice_is_present(self):
        notice = _read("THIRD_PARTY_NOTICES.md")
        self.assertIn("AbuZar-Ansarii/Jarvis", notice)
        self.assertIn("Copyright (c) 2026 AbuZar Ansarii", notice)
        self.assertIn("MIT License", notice)

    def test_stage_scan_and_offline_hologram_assets(self):
        html = _read("mobile/index.html")
        self.assertIn("#avatar-stage::after", html)
        self.assertIn("pointer-events: none", html)
        self.assertIn("repeating-linear-gradient", html)
        sw = _read("mobile/sw.js")
        # The shell version is bumped whenever cached assets change (branding,
        # avatar, holograms). Pin the naming rule here, not the current number.
        self.assertTrue(re.search(r"const CACHE = 'santo-shell-v\d+';", sw),
                        "service worker must use a versioned shell cache")
        for name in ART:
            self.assertIn(f"'/hologram/{name}'", sw)

    def test_hud_button_names_the_reference_projections(self):
        src = _read("gui/window.py")
        self.assertIn("HUD: IRON MAN SUIT", src)
        self.assertIn("HUD: ARC REACTOR", src)
        self.assertIn("HUD: STARK HUB", src)
        self.assertIn("translucent Stark suit", src)

    def test_old_hud_config_values_keep_their_meaning(self):
        # Deliberately import the Qt-free alias module: on headless Linux Qt may
        # be installed but unable to load libEGL, and a settings lookup must
        # still work there.
        from core.hologram_style import style_for
        self.assertEqual(style_for("face"), "suit")
        self.assertEqual(style_for("core"), "arc")
        self.assertEqual(style_for("dual"), "hub")
        self.assertEqual(style_for("unknown"), "suit")


class HologramRenderTests(unittest.TestCase):
    def _render(self, style: str, speaking: bool = False):
        try:
            from PyQt6.QtCore import QRectF
            from PyQt6.QtGui import QColor, QImage, QPainter
            from core.hologram import HoloAvatar
        except Exception as exc:  # pragma: no cover - depends on the runner
            self.skipTest(f"Qt renderer unavailable: {exc}")

        img = QImage(320, 360, QImage.Format.Format_ARGB32)
        img.fill(QColor(0, 0, 0))
        avatar = HoloAvatar()
        for _ in range(24):
            avatar.step(1 / 60, 0.35, speaking=speaking,
                        state="LISTENING", style=style)
        painter = QPainter(img)
        try:
            avatar.paint(painter, QRectF(10, 10, 300, 300), style=style)
        finally:
            painter.end()
        return img

    def test_suit_paints_cyan_reference_layers(self):
        img = self._render("suit")
        colours, cyan = set(), 0
        for y in range(0, 360, 5):
            for x in range(0, 320, 5):
                c = img.pixelColor(x, y)
                colours.add(img.pixel(x, y))
                if c.blue() > 140 and c.green() > 120 and c.red() < 100:
                    cyan += 1
        self.assertGreater(len(colours), 100, "suit should have lit layers")
        self.assertGreater(cyan, 20, "the suit should read as cyan projection art")

    def test_arc_sphere_paints_the_gold_speaking_state(self):
        img = self._render("arc", speaking=True)
        colours, gold = set(), 0
        for y in range(0, 360, 5):
            for x in range(0, 320, 5):
                c = img.pixelColor(x, y)
                colours.add(img.pixel(x, y))
                if c.red() > 150 and c.green() > 100 and c.blue() < 100:
                    gold += 1
        self.assertGreater(len(colours), 100, "sphere should have lit layers")
        self.assertGreater(gold, 10, "the speaking sphere should shift to gold")

    def test_hub_composites_both_projections(self):
        img = self._render("hub")
        colours = set()
        for y in range(0, 360, 5):
            for x in range(0, 320, 5):
                colours.add(img.pixel(x, y))
        self.assertGreater(len(colours), 100, "hub should draw suit and reactor")


if __name__ == "__main__":
    unittest.main(verbosity=2)
