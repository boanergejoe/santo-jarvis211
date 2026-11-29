"""gui/panels.py — a general floating-panel manager for the desktop HUD.

WHY THIS EXISTS
    The app already had individual overlays, each with its own geometry code,
    and a draggable bubble. What it did not have was one manager that could open
    any panel, let the user move and resize it, organise the visible ones, and
    minimise or close them all. This module is that manager.

THREADING
    Every class here is a QWidget and is created, changed and destroyed only on
    the Qt main thread. Nothing in actions/ or plugins/ imports this module. To
    open one of these panels from a tool, emit a signal on MainWindow and call
    ``PanelManager.open()`` in the connected slot.

COLOUR AND TYPE
    The palette comes from ``gui.theme.C`` and the button fonts from
    ``gui.style``. Stylesheets only use palette hex values so a live re-theme
    can repaint them by string replacement.
"""
from __future__ import annotations

import math
from typing import Callable

from PyQt6.QtCore import QEvent, QPoint, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from gui.style import btn_css, px_font
from gui.theme import C


class FloatingPanel(QWidget):
    """A frameless, draggable, resizable, minimisable panel.

    ``content`` is a QWidget built by the caller on this same Qt thread. The
    panel does not know what is inside it and performs no work itself.
    """

    closed = pyqtSignal(object)             # the panel being closed
    minimizedChanged = pyqtSignal(object, bool)

    _GRIP = 16
    _MIN_W, _MIN_H = 240, 140

    def __init__(self, title: str, content: QWidget, parent=None, key: str = ""):
        super().__init__(parent)
        self.key = str(key or "")
        self._title = str(title or "Panel")
        self._minimized = False
        self._restore_size = None
        self._drag = None
        self._resize = None

        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setAutoFillBackground(True)
        self.setMinimumSize(self._MIN_W, self._MIN_H)
        self.resize(440, 320)
        self.setStyleSheet(
            f"FloatingPanel {{ background: {C.PANEL}; border: 1px solid {C.BORDER_A}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._bar = QFrame(self)
        self._bar.setFixedHeight(30)
        self._bar.setStyleSheet(
            f"background: {C.PANEL2}; border-bottom: 1px solid {C.BORDER_A};")
        bar = QHBoxLayout(self._bar)
        bar.setContentsMargins(10, 0, 4, 0)
        bar.setSpacing(6)

        self._label = QLabel(self._title.upper(), self._bar)
        self._label.setFont(px_font(10, spacing=2))
        self._label.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(self._label)

        self._min_btn = QPushButton("—", self._bar)
        self._min_btn.setFixedSize(24, 22)
        self._min_btn.setToolTip("Minimise this panel (title bar stays visible)")
        self._min_btn.setStyleSheet(btn_css("dim", align="center"))
        self._min_btn.clicked.connect(lambda: self.set_minimized(True))
        bar.addWidget(self._min_btn)

        self._close_btn = QPushButton("×", self._bar)
        self._close_btn.setFixedSize(24, 22)
        self._close_btn.setToolTip("Close this panel")
        self._close_btn.setStyleSheet(btn_css("dim", align="center"))
        self._close_btn.clicked.connect(self.close)
        bar.addWidget(self._close_btn)
        root.addWidget(self._bar)

        self._body = QWidget(self)
        body_layout = QVBoxLayout(self._body)
        body_layout.setContentsMargins(8, 8, 8, 8)
        body_layout.setSpacing(6)
        if content is not None:
            content.setParent(self._body)
            body_layout.addWidget(content)
        self._body.setStyleSheet(f"background: {C.PANEL};")
        root.addWidget(self._body, stretch=1)

        # A small bottom-right grip is enough: dragging it resizes, dragging the
        # title bar moves. Both use global coordinates so a fast drag cannot
        # jump when the pointer leaves the panel.
        self._grip = QFrame(self)
        self._grip.setFixedSize(self._GRIP, self._GRIP)
        self._grip.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self._grip.setStyleSheet(
            f"background: transparent; border-right: 2px solid {C.BORDER_B}; "
            f"border-bottom: 2px solid {C.BORDER_B};")
        self._bar.installEventFilter(self)
        self._grip.installEventFilter(self)

    # ── state ─────────────────────────────────────────────────────────────────
    def is_minimized(self) -> bool:
        return self._minimized

    def set_minimized(self, value: bool) -> None:
        want = bool(value)
        if want == self._minimized:
            return
        if want:
            self._restore_size = self.size()
            self._body.hide()
            self._grip.hide()
            self.setMinimumHeight(self._bar.height())
            self.resize(self.width(), self._bar.height())
            self._min_btn.setText("+")
            self._min_btn.setToolTip("Restore this panel")
            try:
                self._min_btn.clicked.disconnect()
            except Exception:
                pass
            self._min_btn.clicked.connect(lambda: self.set_minimized(False))
        else:
            self._body.show()
            self._grip.show()
            self._min_btn.setText("—")
            self._min_btn.setToolTip("Minimise this panel (title bar stays visible)")
            try:
                self._min_btn.clicked.disconnect()
            except Exception:
                pass
            self._min_btn.clicked.connect(lambda: self.set_minimized(True))
            size = self._restore_size
            self.setMinimumSize(self._MIN_W, self._MIN_H)
            if size is not None:
                self.resize(size)
            self._restore_size = None
        self._minimized = want
        self.minimizedChanged.emit(self, want)

    def snapshot(self) -> dict:
        return {"key": self.key, "title": self._title,
                "visible": bool(self.isVisible()), "minimized": self._minimized,
                "x": self.x(), "y": self.y(),
                "width": self.width(), "height": self.height()}

    # ── dragging and resizing ─────────────────────────────────────────────────
    def eventFilter(self, obj, event):
        try:
            if event.type() == QEvent.Type.MouseButtonPress and \
                    event.button() == Qt.MouseButton.LeftButton:
                if obj is self._bar and not self._minimized:
                    self._drag = (event.globalPosition().toPoint(), self.pos())
                elif obj is self._grip and not self._minimized:
                    self._resize = (event.globalPosition().toPoint(), self.size())
            elif event.type() == QEvent.Type.MouseMove:
                if self._drag is not None:
                    start, origin = self._drag
                    now = event.globalPosition().toPoint()
                    self.move(origin + (now - start))
                    return True
                if self._resize is not None:
                    start, size = self._resize
                    now = event.globalPosition().toPoint()
                    self.resize(max(self._MIN_W, size.width() + now.x() - start.x()),
                                max(self._MIN_H, size.height() + now.y() - start.y()))
                    return True
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self._drag = None
                self._resize = None
        except Exception:
            self._drag = None
            self._resize = None
        return super().eventFilter(obj, event)

    def closeEvent(self, event):
        self.closed.emit(self)
        super().closeEvent(event)

    def mouseDoubleClickEvent(self, event):
        """Double-click the title bar toggles minimise."""
        try:
            if self._bar.geometry().contains(event.position().toPoint()):
                self.set_minimized(not self._minimized)
                return
        except Exception:
            pass
        super().mouseDoubleClickEvent(event)


class PanelManager:
    """Opens, tracks, arranges and tears down floating panels."""

    def __init__(self, parent=None):
        self.parent = parent
        self.panels: dict[str, FloatingPanel] = {}

    def get(self, key: str) -> FloatingPanel | None:
        return self.panels.get(str(key or ""))

    def open(self, key: str, title: str, factory: Callable[[], QWidget]) -> FloatingPanel:
        """Show an existing panel or build one from ``factory`` on the Qt thread."""
        key = str(key or "")
        panel = self.panels.get(key)
        if panel is not None:
            panel.show()
            panel.raise_()
            panel.activateWindow()
            return panel
        content = factory() if callable(factory) else None
        panel = FloatingPanel(title, content, self.parent, key)
        panel.closed.connect(self._on_closed)
        self.panels[key] = panel
        panel.show()
        panel.raise_()
        return panel

    def toggle(self, key: str, title: str, factory: Callable[[], QWidget]) -> None:
        panel = self.panels.get(str(key or ""))
        if panel is not None and panel.isVisible():
            panel.hide()
        else:
            self.open(key, title, factory)

    def close(self, key: str) -> bool:
        panel = self.panels.get(str(key or ""))
        if panel is None:
            return False
        panel.close()
        return True

    def close_all(self) -> int:
        keys = list(self.panels)
        for key in keys:
            self.close(key)
        return len(keys)

    def minimize_all(self) -> int:
        n = 0
        for panel in self.panels.values():
            if panel.isVisible() and not panel.is_minimized():
                panel.set_minimized(True)
                n += 1
        return n

    def restore_all(self) -> int:
        n = 0
        for panel in self.panels.values():
            if panel.is_minimized():
                panel.set_minimized(False)
                n += 1
        return n

    def organize(self) -> int:
        """Tile visible panels in the parent's area without overlapping."""
        visible = [p for p in self.panels.values() if p.isVisible()]
        if not visible:
            return 0
        if self.parent is not None and hasattr(self.parent, "geometry"):
            area = self.parent.geometry()
            ox, oy = self.parent.mapToGlobal(QPoint(0, 0)).x(), \
                     self.parent.mapToGlobal(QPoint(0, 0)).y()
        else:
            screen = QApplication.primaryScreen()
            area = screen.availableGeometry() if screen is not None else None
            ox = oy = 0
        if area is None:
            return 0
        cols = max(1, int(math.ceil(math.sqrt(len(visible)))))
        rows = max(1, int(math.ceil(len(visible) / cols)))
        margin = 12
        cw = max(FloatingPanel._MIN_W, area.width() // cols - margin * 2)
        ch = max(FloatingPanel._MIN_H, area.height() // rows - margin * 2)
        for i, panel in enumerate(visible):
            if panel.is_minimized():
                panel.set_minimized(False)
            col, row = i % cols, i // cols
            panel.move(ox + margin + col * (cw + margin),
                       oy + margin + row * (ch + margin))
            panel.resize(cw, ch)
        return len(visible)

    def snapshot(self) -> list[dict]:
        return [p.snapshot() for p in self.panels.values()]

    def _on_closed(self, panel: FloatingPanel) -> None:
        self.panels.pop(panel.key, None)
