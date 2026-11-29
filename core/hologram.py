"""
Software-rendered reference hologram for the HUD centre.

The visual design is adapted from AbuZar-Ansarii/Jarvis (MIT; see
THIRD_PARTY_NOTICES.md).  The reference is a Flutter app; this module is the
Qt/QPainter equivalent used by S.A.N.T.O's desktop HUD.  There are two
projections:

* `suit` — the translucent Iron Man bust, its emitter pedestal, torso rings,
  chest Arc Reactor ripples and raster scanlines;
* `arc`  — the levitating Arc Reactor sphere, with a 42-spoke acoustic
  spectrum, three orbital rings, crossfaded core artwork, shockwaves and
  flares.

`hub` composites both.  The old config values (`face`, `core`, `dual`) are
mapped to these three looks by `gui.hud`, so saved settings keep working.

Everything is QPainter on the Qt thread: no WebGL, no shader compile, no new
pip dependency.  The only borrowed assets are the five PNG layers staged in
`assets/hologram/` and mirrored in `mobile/hologram/`.
"""
from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath,
    QPen, QPolygonF, QRadialGradient,
)

from core.hologram_style import style_for


# Reference palette. cyan = idle/listening, purple = computing, gold = speaking.
CYAN = QColor(0x00, 0xE5, 0xFF)
PURPLE = QColor(0xBA, 0x68, 0xC8)
GOLD = QColor(0xFF, 0xB3, 0x00)
WHITE = QColor(0xFF, 0xFF, 0xFF)
MUTED = QColor(0x64, 0x74, 0x84)

_SUIT = "jarvis_male_hologram.png"
_SUIT_PURPLE = "jarvis_male_hologram_purple.png"
_SUIT_GOLD = "jarvis_male_hologram_gold.png"
_CORE_CYAN = "jarvis_core_cyan.png"
_CORE_GOLD = "jarvis_core_gold.png"


def _alpha(col: QColor, a: float) -> QColor:
    q = QColor(col)
    q.setAlpha(int(max(0.0, min(255.0, a * 255.0))))
    return q


def _lerp(a: QColor, b: QColor, t: float) -> QColor:
    f = max(0.0, min(1.0, float(t)))
    return QColor(int(a.red() + (b.red() - a.red()) * f),
                  int(a.green() + (b.green() - a.green()) * f),
                  int(a.blue() + (b.blue() - a.blue()) * f))


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


class HoloAvatar:
    """The reference hologram projection, stepped and painted by `gui.hud`.

    The public shape mirrors the old avatar so the HUD can swap it in without
    growing a second animation clock:

        av.step(dt, amp, speaking=..., muted=..., state=..., style=...)
        av.paint(painter, rect, style="suit")
    """

    def __init__(self, assets_dir: str | Path | None = None) -> None:
        base = Path(assets_dir) if assets_dir else Path(__file__).resolve().parent.parent / "assets" / "hologram"
        self._base = base
        # QImage, not QPixmap: the renderer is used in QImage unit tests and on
        # headless CI where no QGuiApplication owns Qt's pixmap cache.
        self._images: dict[str, QImage] = {}
        self._scaled: dict[tuple, QImage] = {}
        for name in (_SUIT, _SUIT_PURPLE, _SUIT_GOLD, _CORE_CYAN, _CORE_GOLD):
            path = base / name
            img = QImage(str(path)) if path.exists() else QImage()
            self._images[name] = img

        self._t = 0.0
        self._amp = 0.0
        self._gold = 0.0
        self._phase = "idle"
        self._drag_x = 0.0
        self._drag_y = 0.0
        self._drag_until = 0.0

    # ── animation ────────────────────────────────────────────────────────────
    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        """Nudge the projection's tilt, the reference's drag-to-tilt gesture."""
        self._drag_x = _clamp(float(dx or 0.0), -1.0, 1.0)
        self._drag_y = _clamp(float(dy or 0.0), -1.0, 1.0)
        self._drag_until = self._t + max(0.2, float(hold or 1.1))

    def step(self, dt: float, amp: float = 0.0, speaking: bool = False,
             muted: bool = False, state: str = "IDLE", style: str = "suit",
             **_kwargs) -> None:
        """Advance one frame.  `dt` and `amp` come from the HUD's one audio clock."""
        try:
            d = max(0.0, min(0.1, float(dt or 0.0)))
        except (TypeError, ValueError):
            d = 0.0
        try:
            a = _clamp(float(amp or 0.0), 0.0, 1.0)
        except (TypeError, ValueError):
            a = 0.0
        self._t += d
        # Fast attack, slow release, so spikes follow the voice without jitter.
        k = 0.55 if a > self._amp else 0.16
        self._amp += (a - self._amp) * k
        from core import states as _states
        st = _states.normalize_state(state)
        if muted:
            self._phase = "muted"
            target = 0.0
        elif speaking:
            self._phase = "speaking"
            target = 1.0
        elif st in ("THINKING", "RESEARCHING", "ENGINEERING", "EXECUTING", "ERROR"):
            # One thinking phase, but different energy levels: research is a
            # slow pulse, engineering/execution are brighter, error is sharp.
            self._phase = "thinking"
            target = {
                "THINKING": 0.5, "RESEARCHING": 0.35, "ENGINEERING": 0.65,
                "EXECUTING": 0.75, "ERROR": 0.9,
            }[st]
        elif st == "LISTENING":
            self._phase = "listening"
            target = 0.0
        else:
            self._phase = "idle"
            target = 0.0
        self._gold += (target - self._gold) * (1.0 - math.exp(-d / 0.18))

    # ── shared drawing helpers ───────────────────────────────────────────────
    def _colour(self):
        if self._phase == "muted":
            return QColor(MUTED), QColor(MUTED)
        main = _lerp(CYAN, PURPLE, min(1.0, self._gold * 2.0)) if self._gold <= 0.5 \
            else _lerp(PURPLE, GOLD, (self._gold - 0.5) * 2.0)
        return main, main

    def _image(self, name: str, w: float, h: float) -> QImage | None:
        img = self._images.get(name)
        if img is None or img.isNull():
            return None
        key = (name, int(w), int(h))
        got = self._scaled.get(key)
        if got is None:
            got = img.scaled(max(1, int(w)), max(1, int(h)),
                             Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
            self._scaled[key] = got
            if len(self._scaled) > 24:
                self._scaled.clear()
        return got

    def _draw_layer(self, p: QPainter, name: str, rect: QRectF,
                    opacity: float, rotation: float = 0.0) -> bool:
        if opacity <= 0.002:
            return False
        img = self._image(name, rect.width(), rect.height())
        if img is None or img.isNull():
            return False
        p.save()
        p.setOpacity(_clamp(opacity, 0.0, 1.0))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        cx, cy = rect.center().x(), rect.center().y()
        if rotation:
            p.translate(cx, cy)
            p.rotate(rotation)
            p.drawImage(QRectF(-img.width() / 2.0, -img.height() / 2.0,
                               img.width(), img.height()), img)
        else:
            p.drawImage(QRectF(cx - img.width() / 2.0, cy - img.height() / 2.0,
                               img.width(), img.height()), img)
        p.restore()
        return True

    def _glow(self, p: QPainter, cx: float, cy: float, r: float,
              col: QColor, strength: float) -> None:
        if r <= 1:
            return
        g = QRadialGradient(cx, cy, r)
        g.setColorAt(0.0, _alpha(col, 0.85 * strength))
        g.setColorAt(0.35, _alpha(col, 0.30 * strength))
        g.setColorAt(1.0, _alpha(col, 0.0))
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        p.restore()

    def _crossfade(self):
        g = self._gold
        purple = g * 2.0 if g <= 0.5 else (1.0 - g) * 2.0
        gold = (g - 0.5) * 2.0 if g > 0.5 else 0.0
        cyan = _clamp(1.0 - purple - gold, 0.0, 1.0)
        return cyan, _clamp(purple, 0.0, 1.0), _clamp(gold, 0.0, 1.0)

    # ── Iron Man suit projection ─────────────────────────────────────────────
    def _paint_pedestal(self, p: QPainter, r: QRectF, col: QColor) -> None:
        """Elliptical emitter pedestal, conical volume beam and rising motes."""
        cx, cy = r.center().x(), r.y() + r.height() * 0.88
        rx = r.width() * 0.38
        ry = rx * 0.28
        active = self._phase in ("speaking", "listening", "thinking")
        strength = (0.16 + 0.18 * self._amp) if active else 0.06

        beam = QPolygonF([
            QPointF(cx - rx * 0.85, cy),
            QPointF(cx - rx * 0.45, cy - r.height() * 0.65),
            QPointF(cx + rx * 0.45, cy - r.height() * 0.65),
            QPointF(cx + rx * 0.85, cy),
        ])
        path = QPainterPath()
        path.addPolygon(beam)
        path.closeSubpath()
        g = QLinearGradient(0, cy, 0, cy - r.height() * 0.65)
        g.setColorAt(0.0, _alpha(col, strength))
        g.setColorAt(0.55, _alpha(col, strength * 0.3))
        g.setColorAt(1.0, _alpha(col, 0.0))
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawPath(path)

        # Concentric ground ellipses and rotating telemetry ticks.
        for k, a in ((1.0, 0.36), (0.62, 0.24), (0.28, 0.16)):
            p.setPen(QPen(_alpha(col, a), 1.2))
            p.drawEllipse(QRectF(cx - rx * k, cy - ry * k, rx * 2 * k, ry * 2 * k))
        ticks = []
        for i in range(24):
            ang = math.radians(i * 15.0 + (self._t * 12.0 if active else 0.0))
            ca, sa = math.cos(ang), math.sin(ang)
            length = 6.0 if i % 4 == 0 else 3.5
            ticks.append(QLineF(cx + ca * rx, cy + sa * ry,
                                cx + ca * (rx - length), cy + sa * (ry - length * 0.28)))
        p.setPen(QPen(_alpha(col, 0.42 if active else 0.22), 1.0))
        p.drawLines(ticks)

        self._glow(p, cx, cy, rx * 0.32, WHITE, 0.55 if active else 0.28)

        # Fourteen deterministic rising light particles.
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(14):
            f = ((self._t * 0.22 + i / 14.0) % 1.0)
            px = cx + math.sin(i * 2.39 + self._t * 0.5) * rx * 0.72
            py = cy - f * r.height() * 0.58
            rr = 1.0 + 1.2 * (1.0 - f)
            p.setBrush(QBrush(_alpha(col, (1.0 - f) * (0.45 if active else 0.18))))
            p.drawEllipse(QRectF(px - rr, py - rr, rr * 2, rr * 2))
        p.restore()

    def _paint_torso_rings(self, p: QPainter, r: QRectF, col: QColor) -> None:
        cx, cy = r.center().x(), r.y() + r.height() * 0.60
        rx = r.width() * 0.44
        ry = rx * 0.22
        p.save()
        p.setPen(QPen(_alpha(col, 0.26), 1.0))
        p.drawEllipse(QRectF(cx - rx, cy - ry, rx * 2, ry * 2))
        p.translate(cx, cy)
        p.rotate(-8.0 if self._phase == "thinking" else 4.0)
        p.setPen(QPen(_alpha(col, 0.16), 1.0))
        p.drawEllipse(QRectF(-rx * 0.78, -ry * 0.78, rx * 1.56, ry * 1.56))
        ticks = []
        for i in range(16):
            ang = math.radians(i * 22.5 + self._t * 18.0)
            ca, sa = math.cos(ang), math.sin(ang)
            ticks.append(QLineF(ca * rx, sa * ry,
                                ca * (rx - 7.0), sa * (ry - 1.6)))
        p.setPen(QPen(_alpha(col, 0.34), 1.0))
        p.drawLines(ticks)
        ph = math.radians(self._t * 40.0)
        px, py = math.cos(ph) * rx, math.sin(ph) * ry
        p.setBrush(QBrush(_alpha(WHITE, 0.8)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(px - 2, py - 2, 4, 4))
        p.restore()

    def _paint_suit(self, p: QPainter, r: QRectF, col: QColor,
                    compact: bool = False) -> None:
        if r.width() < 4 or r.height() < 4:
            return
        active = self._phase in ("speaking", "listening", "thinking")
        self._paint_pedestal(p, r, col)

        avatar_h = min(r.height() * (0.66 if compact else 0.78), 500.0)
        avatar_w = avatar_h * (896.0 / 1200.0)
        if avatar_w > r.width() * 0.84:
            avatar_w = r.width() * 0.84
            avatar_h = avatar_w * (1200.0 / 896.0)
        top = r.y() + r.height() * (0.09 if compact else 0.06)
        cx = r.center().x()
        tilt = (self._drag_x * 0.16 if self._t < self._drag_until else 0.0) \
            + math.sin(self._t * 0.55) * 0.022
        self._glow(p, cx, top + avatar_h * 0.55, max(avatar_w, avatar_h) * 0.46,
                   col, 0.22 if active else 0.13)
        self._paint_torso_rings(p, r, col)

        image = QRectF(cx - avatar_w / 2.0, top, avatar_w, avatar_h)
        cyan, purple, gold = self._crossfade()
        # Same bust, three recolour layers. The reference crossfades opacity
        # rather than tinting at runtime; this keeps the licensed artwork exact.
        drawn = self._draw_layer(p, _SUIT, image, cyan, tilt * 12.0)
        drawn |= self._draw_layer(p, _SUIT_PURPLE, image, purple, tilt * 12.0)
        drawn |= self._draw_layer(p, _SUIT_GOLD, image, gold, tilt * 12.0)

        if not drawn:
            # Procedural silhouette so the projection is never an empty frame
            # if the artwork has not been staged in a portable install.
            body = QPainterPath()
            body.moveTo(cx, top + avatar_h * 0.05)
            body.cubicTo(cx - avatar_w * 0.32, top + avatar_h * 0.05,
                         cx - avatar_w * 0.29, top + avatar_h * 0.42,
                         cx - avatar_w * 0.24, top + avatar_h * 0.62)
            body.lineTo(cx - avatar_w * 0.18, top + avatar_h)
            body.lineTo(cx + avatar_w * 0.18, top + avatar_h)
            body.lineTo(cx + avatar_w * 0.24, top + avatar_h * 0.62)
            body.cubicTo(cx + avatar_w * 0.29, top + avatar_h * 0.42,
                         cx + avatar_w * 0.32, top + avatar_h * 0.05,
                         cx, top + avatar_h * 0.05)
            p.save()
            p.setPen(QPen(_alpha(col, 0.55), 1.2))
            p.setBrush(QBrush(_alpha(col, 0.09)))
            p.drawPath(body)
            p.restore()

        # Chest Arc Reactor: a calm breathing glow plus two sonic ripples.
        chest_y = top + avatar_h * 0.38
        pulse = 0.42 + (0.14 * math.sin(self._t * 3.1) if active else
                        0.08 * math.sin(self._t * 1.7))
        self._glow(p, cx, chest_y, 21.0 + self._amp * 8.0,
                   WHITE if self._phase == "speaking" else col, pulse)
        if active:
            p.save()
            for i in range(2):
                f = (self._t * 0.8 + i * 0.5) % 1.0
                rr = 22.0 + f * 38.0
                p.setPen(QPen(_alpha(col, (1.0 - f) * 0.35), 1.2 * (1.0 - f) + 0.6))
                p.drawEllipse(QRectF(cx - rr, chest_y - rr, rr * 2, rr * 2))
            p.restore()

        # Fine raster scanlines; one bright band sweeps down the whole bust.
        p.save()
        step = 6.0
        y = r.y() + (self._t * 10.0) % step
        p.setPen(QPen(_alpha(col, 0.035), 1))
        lines = []
        while y < r.y() + r.height():
            lines.append(QLineF(r.x(), y, r.right(), y))
            y += step
        p.drawLines(lines)
        band_y = r.y() + (self._t * 0.18 % 1.0) * r.height()
        lg = QLinearGradient(r.x(), 0, r.right(), 0)
        lg.setColorAt(0.0, _alpha(col, 0.0))
        lg.setColorAt(0.5, _alpha(col, 0.65))
        lg.setColorAt(1.0, _alpha(col, 0.0))
        p.setPen(QPen(QBrush(lg), 2.5))
        p.drawLine(QLineF(r.x(), band_y, r.right(), band_y))
        p.restore()

    # ── Arc Reactor sphere projection ────────────────────────────────────────
    def _paint_arc(self, p: QPainter, r: QRectF, col: QColor,
                   scale: float = 1.0, alpha: float = 1.0) -> None:
        if r.width() < 4 or r.height() < 4:
            return
        cx = r.center().x()
        cy = r.y() + r.height() * 0.5 + math.sin(self._t * 0.8) * r.height() * 0.012
        rad = min(r.width() * 0.45, r.height() * 0.46) * scale
        if rad <= 4:
            return
        active = self._phase in ("speaking", "listening", "thinking")
        amp = self._amp
        p.save()
        p.setOpacity(alpha)

        # A. Breathing aura — a body of light, not a flat disc.
        aura_r = rad * (1.18 + 0.05 * math.sin(self._t * 3.2))
        g = QRadialGradient(cx, cy, aura_r)
        g.setColorAt(0.0, _alpha(col, (0.32 if active else 0.16) * (0.8 + amp)))
        g.setColorAt(0.45, _alpha(col, (0.12 if active else 0.05) * (0.8 + amp)))
        g.setColorAt(1.0, _alpha(col, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QRectF(cx - aura_r, cy - aura_r, aura_r * 2, aura_r * 2))

        # B. 42 radial acoustic spikes. Every third one is white-hot.
        base = rad * 0.95
        spikes, bright = [], []
        for i in range(42):
            ang = math.radians(i * (360.0 / 42.0))
            ca, sa = math.cos(ang), math.sin(ang)
            harmonic = 0.5 + 0.5 * math.sin(self._t * 5.0 + i * 0.53)
            if active:
                h = rad * (0.018 + amp * 0.17 * harmonic)
            else:
                h = rad * 0.015
            line = QLineF(cx + ca * base, cy + sa * base,
                          cx + ca * (base + h), cy + sa * (base + h))
            (bright if i % 3 == 0 else spikes).append(line)
        p.setPen(QPen(_alpha(col, 0.42 + 0.4 * amp), 1.35))
        p.drawLines(spikes)
        p.setPen(QPen(_alpha(WHITE, 0.42 + 0.45 * amp), 1.6))
        p.drawLines(bright)

        # C. Crossfaded core artwork, quarter-turn per twelve seconds.
        img = QRectF(cx - rad * 1.02, cy - rad * 1.02,
                     rad * 2.04, rad * 2.04)
        cyan, _purple, gold = self._crossfade()
        rot = (self._t / 12.0) * 90.0
        core_draw = self._draw_layer(p, _CORE_CYAN, img, cyan, rot)
        core_draw |= self._draw_layer(p, _CORE_GOLD, img, gold, rot)
        self._glow(p, cx, cy, rad * 0.42,
                   WHITE if self._phase == "speaking" else col,
                   0.7 if active else 0.42)
        if not core_draw:
            p.setPen(QPen(_alpha(col, 0.56), 1.5))
            p.drawEllipse(QRectF(cx - rad * 0.82, cy - rad * 0.82,
                                 rad * 1.64, rad * 1.64))

        # D. Three tilted armillary rings with degree ticks and a photon.
        for angle, ry_ratio, a in ((28.0, 0.36, 0.42), (-44.0, 0.30, 0.32),
                                   (72.0, 0.24, 0.25)):
            p.save()
            p.translate(cx, cy)
            p.rotate(angle + math.sin(self._t * 0.4) * 2.0)
            rr = rad * (0.98 if a > 0.3 else 0.86)
            ry = rad * ry_ratio
            p.setPen(QPen(_alpha(col, a), 1.2))
            p.drawEllipse(QRectF(-rr, -ry, rr * 2, ry * 2))
            ticks = []
            for i in range(16):
                th = math.radians(i * 22.5)
                ticks.append(QLineF(math.cos(th) * rr, math.sin(th) * ry,
                                    math.cos(th) * (rr - 6), math.sin(th) * (ry - 2)))
            p.setPen(QPen(_alpha(col, a * 0.7), 1))
            p.drawLines(ticks)
            ph = self._t * 0.9 + angle
            p.setBrush(QBrush(_alpha(WHITE, 0.8)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(math.cos(ph) * rr - 2,
                                 math.sin(ph) * ry - 2, 4, 4))
            p.restore()

        # E. Shockwaves and anamorphic flares from the white-hot nucleus.
        p.setPen(Qt.PenStyle.NoPen)
        wave_col = GOLD if self._phase == "speaking" else col
        for i in range(4):
            f = (self._t * 0.55 + i * 0.25) % 1.0
            rr = rad * (0.20 + f * 0.78)
            p.setPen(QPen(_alpha(wave_col, (1.0 - f) * (0.36 if active else 0.14)),
                          1.4 * (1.0 - f) + 0.4))
            p.drawEllipse(QRectF(cx - rr, cy - rr, rr * 2, rr * 2))
        p.setPen(Qt.PenStyle.NoPen)
        for ang in (0.0, 45.0, 90.0, 135.0):
            p.save()
            p.translate(cx, cy)
            p.rotate(ang + self._t * 12.0)
            lg = QLinearGradient(-rad * 1.2, 0, rad * 1.2, 0)
            lg.setColorAt(0.0, _alpha(col, 0.0))
            lg.setColorAt(0.5, _alpha(WHITE, 0.7 if active else 0.35))
            lg.setColorAt(1.0, _alpha(col, 0.0))
            p.setPen(QPen(QBrush(lg), 1.4))
            p.drawLine(QLineF(-rad * 1.2, 0, rad * 1.2, 0))
            p.restore()

        # F. Eight orbiting spark nodes and horizontal raster scanlines.
        for i in range(8):
            ang = self._t * 0.7 + i * (2.0 * math.pi / 8.0)
            rr = rad * (0.62 + 0.22 * math.sin(self._t + i))
            sx, sy = cx + math.cos(ang) * rr, cy + math.sin(ang) * rr * 0.72
            p.setBrush(QBrush(_alpha(WHITE if i % 2 == 0 else col, 0.72)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(sx - 1.8, sy - 1.8, 3.6, 3.6))
        step = max(7.0, rad / 16.0)
        y = r.y() + (self._t * 8.0) % step
        p.setPen(QPen(_alpha(col, 0.025), 1))
        lines = []
        while y < r.y() + r.height():
            lines.append(QLineF(cx - rad * 1.25, y, cx + rad * 1.25, y))
            y += step
        p.drawLines(lines)
        p.restore()

    # ── public paint entry point ─────────────────────────────────────────────
    def paint(self, p: QPainter, rect: QRectF | tuple, style: str = "suit",
              main: QColor | None = None, acc: QColor | None = None,
              bg: QColor | None = None) -> None:
        """Draw one projection into `rect`.

        `main`, `acc` and `bg` are accepted for compatibility with the old
        avatar/HUD call sites. The reference design uses its own cyan/purple/
        gold palette; a muted HUD is the only case that overrides it.
        """
        r = rect if isinstance(rect, QRectF) else QRectF(*rect)
        if r.width() < 2 or r.height() < 2:
            return
        col, accent = self._colour()
        if style in ("core", "arc"):
            self._paint_arc(p, r, col)
        elif style in ("dual", "hub"):
            suit_rect = QRectF(r.x(), r.y(), r.width(), r.height() * 0.92)
            self._paint_suit(p, suit_rect, col, compact=True)
            hub = QRectF(r.center().x() - r.width() * 0.19,
                         r.y() + r.height() * 0.62,
                         r.width() * 0.38, r.height() * 0.34)
            self._paint_arc(p, hub, accent, scale=1.0, alpha=0.95)
        else:
            self._paint_suit(p, r, col)

    @staticmethod
    def style_for(config_style: str) -> str:
        """Old saved HUD styles keep their meaning under the new names."""
        return style_for(config_style)
