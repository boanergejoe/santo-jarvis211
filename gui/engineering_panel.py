"""gui/engineering_panel.py — interactive Project Lab preview, on the Qt thread.

This is a small software 3-D viewer built from the same triangle meshes the CAD
core writes to STL/STEP/3MF/SVG. Orbit with a drag, pan with Shift+drag, zoom
with the wheel, toggle exploded view, and compare the current model with any
recorded version. No browser, GPU or third-party 3-D framework is involved.

Only Qt's main thread may construct or change these widgets. Tools call
``JarvisUI.show_engineering(snapshot)``; the MainWindow signal lands here.
"""
from __future__ import annotations

import math
from typing import Iterable

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPolygonF, QPainter, QPen
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from gui.style import btn_css, px_font
from gui.theme import C, qcol

_MAX_DRAWN_TRIANGLES = 12000


def _hex_color(value: str, fallback: str = C.PRI) -> QColor:
    text = str(value or "").strip()
    col = QColor(text if text.startswith("#") and len(text) in (4, 7, 9) else fallback)
    return col if col.isValid() else QColor(fallback)


class _MeshView:
    """A part's mesh, prepared once for repeated painting."""

    def __init__(self, data: dict, color: str | None = None, offset=None):
        data = data or {}
        self.name = str(data.get("name") or "part")
        try:
            self.vertices = np.asarray(
                [[float(v) for v in xyz] for xyz in data.get("vertices") or []],
                dtype=float)
            self.triangles = np.asarray(
                [[int(i) for i in tri] for tri in data.get("triangles") or []],
                dtype=int)
        except (TypeError, ValueError):
            self.vertices = np.empty((0, 3), dtype=float)
            self.triangles = np.empty((0, 3), dtype=int)
        if self.vertices.ndim != 2 or self.vertices.shape[1] != 3:
            self.vertices = np.empty((0, 3), dtype=float)
        if self.triangles.ndim != 2 or self.triangles.shape[1] != 3:
            self.triangles = np.empty((0, 3), dtype=int)
        valid = (len(self.vertices) > 0 and
                 (len(self.triangles) == 0
                  or int(self.triangles.max()) < len(self.vertices)))
        if not valid:
            self.triangles = np.empty((0, 3), dtype=int)
        self.color = _hex_color(color or data.get("color"), C.PRI)
        self.offset = np.asarray(offset or (0.0, 0.0, 0.0), dtype=float)
        self.center = (self.vertices.mean(axis=0)
                       if len(self.vertices) else np.zeros(3, dtype=float))

    @property
    def triangle_count(self) -> int:
        return len(self.triangles)


class EngineeringPreview(QWidget):
    """Canvas2D-style orbit/zoom/pan view of a mesh assembly."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(280, 220)
        self.setMouseTracking(True)
        self._parts: list[_MeshView] = []
        self._compare: list[_MeshView] = []
        self._exploded = False
        self._reduced_motion = False
        self._yaw = math.radians(32.0)
        self._pitch = math.radians(24.0)
        self._zoom = 1.0
        self._pan_x = self._pan_y = 0.0
        self._drag = None
        self._status = "No model to preview."

    # ── data ──────────────────────────────────────────────────────────────────
    def set_model(self, parts: Iterable[dict], *, status: str = "") -> None:
        self._parts = [p for p in (_MeshView(d) for d in parts or [])
                       if p.triangle_count]
        self._status = str(status or self._status)[:400]
        self.update()

    def set_compare(self, parts: Iterable[dict] | None) -> None:
        self._compare = ([_MeshView(d, color=C.ACC) for d in parts or []]
                         if parts else [])
        self.update()

    def set_exploded(self, enabled: bool) -> None:
        self._exploded = bool(enabled)
        self.update()

    def set_reduced_motion(self, enabled: bool) -> None:
        """There is no decorative animation here; this keeps state explicit."""
        self._reduced_motion = bool(enabled)

    def reset_view(self) -> None:
        self._yaw = math.radians(32.0)
        self._pitch = math.radians(24.0)
        self._zoom = 1.0
        self._pan_x = self._pan_y = 0.0
        self.update()

    def snapshot(self) -> dict:
        return {
            "parts": len(self._parts),
            "compare_parts": len(self._compare),
            "exploded": self._exploded,
            "reduced_motion": self._reduced_motion,
            "yaw": round(math.degrees(self._yaw), 2),
            "pitch": round(math.degrees(self._pitch), 2),
            "zoom": round(self._zoom, 3),
            "pan": [round(self._pan_x, 2), round(self._pan_y, 2)],
            "triangles": sum(p.triangle_count for p in self._parts),
        }

    # ── interaction ──────────────────────────────────────────────────────────
    def mousePressEvent(self, event):
        self._drag = (event.position().toPoint(),
                      bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                      or event.button() == Qt.MouseButton.MiddleButton)
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseReleaseEvent(self, event):
        self._drag = None
        self.unsetCursor()

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return
        start, pan = self._drag
        now = event.position().toPoint()
        dx, dy = now.x() - start.x(), now.y() - start.y()
        if pan:
            self._pan_x += dx
            self._pan_y += dy
        else:
            self._yaw += math.radians(dx * 0.65)
            self._pitch = max(-math.radians(85), min(math.radians(85),
                                                     self._pitch + math.radians(dy * 0.65)))
        self._drag = (now, pan)
        self.update()

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120.0
        self._zoom = max(0.2, min(8.0, self._zoom * (1.12 ** steps)))
        self.update()

    def mouseDoubleClickEvent(self, event):
        self.reset_view()

    # ── painting ─────────────────────────────────────────────────────────────
    def _rotation(self) -> np.ndarray:
        cy, sy = math.cos(self._yaw), math.sin(self._yaw)
        cp, sp = math.cos(self._pitch), math.sin(self._pitch)
        ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
        rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
        return ry @ rx

    def _part_offset(self, part: _MeshView, parts: list[_MeshView]) -> np.ndarray:
        if not self._exploded or len(parts) < 2:
            return np.zeros(3)
        centers = [p.center for p in parts]
        middle = sum(centers) / len(centers)
        return (part.center - middle) * 0.42

    def _paint_model(self, p: QPainter, parts: list[_MeshView], cx: float, cy: float,
                     scale: float, *, ghost: bool) -> None:
        if not parts:
            return
        rotation = self._rotation()
        all_points = np.vstack([part.vertices for part in parts])
        lowest, highest = all_points.min(axis=0), all_points.max(axis=0)
        extent = max(float(highest[i] - lowest[i]) for i in range(3))
        if extent <= 1e-6:
            return
        unit = (scale * self._zoom) / extent
        middle = (lowest + highest) / 2.0
        compare_shift = np.array([extent * 0.72, 0.0, 0.0]) if ghost else np.zeros(3)

        faces = []
        for index, part in enumerate(parts):
            offset = (self._part_offset(part, parts) + compare_shift
                      + (part.offset if not ghost else np.zeros(3)))
            pts = (part.vertices + offset - middle) @ rotation.T
            screen = np.column_stack((
                cx + self._pan_x + pts[:, 0] * unit,
                cy + self._pan_y - pts[:, 1] * unit,
                pts[:, 2]))
            for tri in part.triangles:
                i, j, k = (int(v) for v in tri)
                a, b, c = pts[i], pts[j], pts[k]
                normal = np.cross(b - a, c - a)
                norm = float(np.linalg.norm(normal))
                shade = abs(normal[2] / norm) if norm > 1e-9 else 0.0
                depth = float((screen[i, 2] + screen[j, 2] + screen[k, 2]) / 3.0)
                faces.append((depth, part.color, 0.10 + 0.24 * shade,
                              [screen[i][:2], screen[j][:2], screen[k][:2]]))
        # Far faces first; a painter's algorithm is enough for a wireframe preview.
        faces.sort(key=lambda row: row[0])
        step = max(1, math.ceil(len(faces) / _MAX_DRAWN_TRIANGLES))
        for depth, color, alpha, points in faces[::step]:
            poly = QPolygonF([QPointF(float(x), float(y)) for x, y in points])
            if not ghost:
                fill = QColor(color)
                fill.setAlphaF(0.06 + 0.10 * max(0.0, min(1.0, alpha + depth * 0.05)))
                p.setBrush(fill)
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
            edge = QColor(color)
            edge.setAlphaF((0.30 if ghost else 0.58) * (0.7 + 0.3 * alpha))
            p.setPen(QPen(edge, 0.9 if ghost else 1.05))
            p.drawPolygon(poly)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        W, H = self.width(), self.height()
        p.fillRect(QRectF(0, 0, W, H), qcol(C.BG))
        # Faint construction grid — static, so reduced motion is unchanged.
        p.setPen(QPen(qcol(C.PRI_GHO), 1))
        for x in range(0, W, 40):
            p.drawLine(int(x), 0, int(x), H)
        for y in range(0, H, 40):
            p.drawLine(0, int(y), W, int(y))
        if not self._parts and not self._compare:
            p.setPen(qcol(C.TEXT_DIM))
            p.setFont(px_font(11))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._status)
            p.end()
            return
        cx, cy = W / 2.0 + self._pan_x, H / 2.0 + self._pan_y
        scale = min(W, H) * 0.38
        self._paint_model(p, self._parts, cx - (W * 0.14 if self._compare else 0),
                          cy, scale, ghost=False)
        if self._compare:
            self._paint_model(p, self._compare, cx + W * 0.18, cy, scale,
                              ghost=True)
        p.setPen(qcol(C.TEXT_DIM))
        p.setFont(px_font(9))
        p.drawText(QRectF(8, H - 20, W - 16, 16), Qt.AlignmentFlag.AlignLeft,
                   "drag: orbit · shift+drag: pan · wheel: zoom · double-click: reset")
        p.end()


class EngineeringPanel(QWidget):
    """The panel body: preview plus version/exploded controls."""

    def __init__(self, snapshot: dict | None = None, parent=None):
        super().__init__(parent)
        self._snapshot: dict = {}
        self._versions: list[dict] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        controls = QHBoxLayout()
        controls.setSpacing(5)
        self._version = QComboBox(self)
        self._version.setMinimumWidth(150)
        self._version.currentIndexChanged.connect(self._on_version)
        controls.addWidget(self._version)
        self._exploded = QCheckBox("Exploded", self)
        self._exploded.setStyleSheet(f"color: {C.TEXT};")
        self._exploded.stateChanged.connect(self._on_exploded)
        controls.addWidget(self._exploded)
        reset = QPushButton("Reset view", self)
        reset.setStyleSheet(btn_css("dim"))
        reset.clicked.connect(self._reset)
        controls.addWidget(reset)
        controls.addStretch(1)
        root.addLayout(controls)

        self._preview = EngineeringPreview(self)
        root.addWidget(self._preview, stretch=1)

        self._details = QLabel("No engineering project loaded.", self)
        self._details.setWordWrap(True)
        self._details.setFont(px_font(10))
        self._details.setStyleSheet(f"color: {C.TEXT_DIM};")
        root.addWidget(self._details)

        if snapshot:
            self.load_snapshot(snapshot)

    def set_reduced_motion(self, enabled: bool) -> None:
        self._preview.set_reduced_motion(enabled)

    def load_snapshot(self, snapshot: dict) -> None:
        """Replace the displayed model. Never raises on malformed input."""
        self._snapshot = dict(snapshot or {})
        parts = self._snapshot.get("parts") or []
        self._versions = [dict(v) for v in self._snapshot.get("versions") or []
                          if isinstance(v, dict)]
        self._preview.set_model(parts,
                                status=str(self._snapshot.get("status")
                                           or "No model to preview."))
        self._preview.set_compare(None)
        self._version.blockSignals(True)
        self._version.clear()
        self._version.addItem(f"Current · v{self._snapshot.get('version', '?')}")
        for row in self._versions:
            label = f"v{row.get('version', '?')} · {row.get('summary', 'version')[:28]}"
            self._version.addItem(label[:70])
        self._version.setCurrentIndex(0)
        self._version.blockSignals(False)
        self._exploded.setChecked(bool(self._snapshot.get("exploded")))
        self._refresh_details()

    def _refresh_details(self) -> None:
        s = self._snapshot
        meta = s.get("model") or {}
        stats = self._preview.snapshot()
        validation = s.get("validation") or {}
        self._details.setText(
            f"{s.get('title', 'Project')} · {s.get('project_id', '')} · "
            f"project v{s.get('version', '?')}\n"
            f"Model: {meta.get('name') or s.get('kind') or 'none'} "
            f"({meta.get('kind') or s.get('kind') or '-'}) · "
            f"{stats['parts']} part(s) · {stats['triangles']} triangles\n"
            f"Validation: ok={validation.get('ok')} · "
            f"production_ready=False · "
            f"cyan=current, orange={self._version.currentText() if self._version.count() > 1 else 'none'}"
        )

    def _on_version(self, index: int) -> None:
        if index <= 0 or index > len(self._versions):
            self._preview.set_compare(None)
        else:
            row = self._versions[index - 1]
            try:
                from core import cad
                kind = str(row.get("kind") or self._snapshot.get("kind") or "bracket")
                spec = dict(row.get("spec") or {})
                compare = cad.build(kind, spec)
                self._preview.set_compare([part.to_dict() for part in compare])
            except Exception as exc:
                self._preview.set_compare(None)
                self._details.setText(f"Cannot rebuild that version: {exc}"[:400])
                return
        self._refresh_details()

    def _on_exploded(self, _state) -> None:
        self._preview.set_exploded(self._exploded.isChecked())

    def _reset(self) -> None:
        self._preview.reset_view()

    def snapshot(self) -> dict:
        view = self._preview.snapshot()
        view.update({
            "project_id": self._snapshot.get("project_id", ""),
            "version_index": self._version.currentIndex(),
            "versions": len(self._versions),
            "exploded": self._exploded.isChecked(),
        })
        return view
