"""gui/gesture_stage.py — Qt view of the worker-thread gesture scene.

Only this Qt-thread widget knows about QPainter. The gesture engine and camera
controller stay on worker threads and hand it a plain JSON snapshot through a
signal, so no widget is ever created or changed outside the Qt thread.

The drawing is intentionally procedural — folder orbs, note cards, hand cursors,
a drag tether and wireframe 3D props — so it needs no three.js build, no model
file and no dependency beyond the PyQt6 and palette code S.A.N.T.O already ships.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSlot
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QSizePolicy, QWidget

from gui.palette import C
from gui.style import px_font


class GestureStage(QWidget):
    """A small holographic board: cards and hands from the latest snapshot."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("GestureStage")
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._snapshot: dict = {}
        self._tick = 0.0
        self._tmr = QTimer(self)
        self._tmr.setInterval(50)
        self._tmr.timeout.connect(self._animate)
        self._tmr.start()

    @pyqtSlot(object)
    def set_snapshot(self, snapshot: dict | None) -> None:
        self._snapshot = dict(snapshot or {})
        self.update()

    def _animate(self) -> None:
        self._tick += 0.05
        if self._snapshot:
            self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = max(1, self.width()), max(1, self.height())
        p.fillRect(0, 0, w, h, QColor(C.BG))

        grid = QPen(QColor(C.PRI_GHO))
        grid.setWidth(1)
        p.setPen(grid)
        for x in range(0, w, 46):
            p.drawLine(x, 0, x, h)
        for y in range(0, h, 46):
            p.drawLine(0, y, w, y)
        p.setPen(QPen(QColor(C.BORDER)))
        p.drawRect(0, 0, w - 1, h - 1)

        snap = self._snapshot
        sw = float(snap.get("width") or 1280)
        sh = float(snap.get("height") or 720)
        sx, sy = w / max(1.0, sw), h / max(1.0, sh)
        cards = [c for c in (snap.get("cards") or []) if isinstance(c, dict)]
        by_id = {str(c.get("id") or ""): c for c in cards}

        for card in cards:
            kind = str(card.get("kind") or "")
            x = float(card.get("x") or 0.0) * sx
            y = float(card.get("y") or 0.0) * sy
            scale = max(0.05, float(card.get("s") or 1.0))
            title = str(card.get("title") or "")[:24]
            if kind == "folder":
                radius = 52.0 * scale * min(sx, sy)
                glow = QColor(C.PRI_DIM)
                glow.setAlphaF(0.22)
                p.setBrush(glow)
                p.setPen(QPen(QColor(C.PRI), 2))
                p.drawEllipse(QRectF(x - radius, y - radius, radius * 2, radius * 2))
                p.setPen(QPen(QColor(C.BORDER_A)))
                p.drawEllipse(QRectF(x - radius * 0.66, y - radius * 0.66,
                                     radius * 1.32, radius * 1.32))
            elif kind == "note":
                rect = QRectF(x - 120 * scale * sx, y - 78 * scale * sy,
                              240 * scale * sx, 156 * scale * sy)
                p.setBrush(QColor(C.PANEL))
                p.setPen(QPen(QColor(C.BORDER_B), 2))
                p.drawRoundedRect(rect, 10, 10)
                p.setPen(QPen(QColor(C.PRI_DIM)))
                p.drawLine(int(rect.left() + 8), int(rect.top() + 22),
                           int(rect.right() - 8), int(rect.top() + 22))
            else:
                self._draw_prop(p, x, y, scale, sx, sy, card)
                p.setBrush(Qt.BrushStyle.NoBrush)
            if kind != "obj":
                p.setFont(px_font(10))
                p.setPen(QPen(QColor(C.WHITE if kind == "note" else C.TEXT)))
                p.drawText(QRectF(x - 120 * sx, y - 12, 240 * sx, 24),
                           Qt.AlignmentFlag.AlignCenter, title)

        drag_id = str(snap.get("drag") or "")
        hands = [hd for hd in (snap.get("hands") or []) if isinstance(hd, dict)]
        hand_points = []
        for hand in hands:
            if not hand.get("present"):
                continue
            hand_points.append((float(hand.get("x") or 0.0) * sx,
                                float(hand.get("y") or 0.0) * sy))
        if drag_id and hand_points:
            card = by_id.get(drag_id)
            if card is not None:
                tx = float(card.get("x") or 0.0) * sx
                ty = float(card.get("y") or 0.0) * sy
                tether = QPen(QColor(C.ACC))
                tether.setWidth(2)
                p.setPen(tether)
                p.drawLine(QPointF(*hand_points[0]), QPointF(tx, ty))

        for hand, point in zip(hands, hand_points):
            pinch = bool(hand.get("pinch"))
            colour = QColor(C.ACC if pinch else C.PRI)
            p.setPen(QPen(colour, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            radius = 13.0
            p.drawEllipse(QRectF(point[0] - radius, point[1] - radius,
                                 radius * 2, radius * 2))
            p.drawLine(int(point[0] - 20), int(point[1]),
                       int(point[0] - radius), int(point[1]))
            p.drawLine(int(point[0] + radius), int(point[1]),
                       int(point[0] + 20), int(point[1]))
            if pinch:
                p.setFont(px_font(9))
                p.drawText(int(point[0] + 16), int(point[1] - 14), "PINCH")

        counts = snap.get("counts") or {}
        events = [e for e in (snap.get("events") or []) if isinstance(e, dict)]
        recent = [str(e.get("event") or "") for e in events[-3:]]
        caption = " · ".join(recent) if recent else "waiting for hands"
        p.setFont(px_font(10))
        p.setPen(QPen(QColor(C.TEXT_DIM)))
        p.drawText(10, h - 10, f"{len(cards)} objects · {caption}")
        zoom = int(float(counts.get("zoom") or 0))
        spin = int(float(counts.get("rotate") or 0))
        p.drawText(w - 150, h - 10, f"zoom {zoom} · turn {spin}")
        p.end()

    @staticmethod
    def _draw_prop(p: QPainter, x: float, y: float, scale: float,
                   sx: float, sy: float, card: dict) -> None:
        """Wireframe 3D prop with twist and continuous scale-driven explode."""
        ry = float(card.get("ry") or 0.0)
        rx = float(card.get("rx") or 0.0)
        explode = max(0.0, min(1.0, float(card.get("explode") or 0.0)))
        radius = 52.0 * scale * min(sx, sy)
        phase = math.sin(ry + 0.4)
        points = QPolygonF()
        for i in range(6):
            angle = i * math.pi / 3.0
            points.append(QPointF(x + math.cos(angle) * radius * (0.5 + 0.5 * abs(phase)),
                                  y + math.sin(angle) * radius + rx * 8))
        p.setPen(QPen(QColor(C.ACC if explode > 0.3 else C.ACC2), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(points)
        p.drawLine(QPointF(x, y), points[0])
        if explode > 0.001:
            for i in range(6):
                angle = i * math.pi / 3.0
                px = x + math.cos(angle) * radius * explode * 0.9
                py = y + math.sin(angle) * radius * explode * 0.9
                p.drawEllipse(QRectF(px - 4, py - 4, 8, 8))
