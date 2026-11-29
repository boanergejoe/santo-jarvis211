"""gui/system_overlay.py — the system-wide Arc Reactor Bubble / triage panel.

The reference Android app floats a Stark bubble above every other window.
This is the desktop equivalent: one small frameless, always-on-top Qt window
that shows S.A.N.T.O's real conversation state, and expands into a triage card
when a tool has something worth reading without switching to the main window.

It is created and driven only on the Qt thread. Other threads call
``JarvisUI.show_triage()`` or ``JarvisUI.toggle_arc_bubble()``; those emit
signals on MainWindow, and the slots here do the widget work. No plugin or
action ever imports this module.
"""
from __future__ import annotations

import html
import math

from PyQt6.QtCore import QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from gui.style import hud_font, mono_font, with_alpha
from gui.theme import C


class ArcBubbleOverlay(QWidget):
    """Draggable reactor bubble with an expandable triage card.

    Collapsed it is a live state indicator: cyan idle, green listening, amber
    thinking/speaking, red muted. Expanded it is a real panel with buttons, so
    it takes focus only when the user opens it. Dragging either form moves the
    same centre point; collapsing returns to that point rather than jumping to
    a corner.
    """

    rescan_requested = pyqtSignal()   # user pressed RESCAN on a triage card

    _BUBBLE = 112
    _PANEL_W = 384
    _PANEL_H = 440

    def __init__(self, assistant_name: str = "S.A.N.T.O", parent=None):
        super().__init__(parent)
        self._assistant_name = str(assistant_name or "S.A.N.T.O")
        self._state = "IDLE"
        self._phase = 0.0
        self._expanded = False
        self._drag_start: QPoint | None = None
        self._drag_origin: QPoint | None = None
        self._moved = False

        self.setWindowTitle(f"{self._assistant_name} — Arc Reactor")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)

        screen = QApplication.primaryScreen()
        rect = screen.availableGeometry() if screen is not None else None
        self._centre = (QPoint(rect.center().x(), rect.center().y())
                        if rect is not None else QPoint(300, 240))

        self._build_panel()
        self._collapse(place=False)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)      # ~30 Hz; a reactor is smooth at this rate

    # ── public API, all on the Qt thread ─────────────────────────────────────

    def set_state(self, state: str) -> None:
        self._state = str(state or "IDLE").upper()
        self.update()

    def show_triage(self, title: str, summary: str, findings=None,
                    unclear=None) -> None:
        """Fill the card from a tool result and open it over the user's work."""
        self._title_lbl.setText(str(title or "TRIAGE")[:120])
        self._state_lbl.setText(self._state)
        self._summary.setHtml(self._html(
            str(title or "TRIAGE"), str(summary or ""), findings, unclear))
        self.set_state(self._state)
        self._expand()

    def toggle(self) -> None:
        (self._collapse if self._expanded else self._expand)()

    def collapse(self) -> None:
        self._collapse()

    # ── layout ───────────────────────────────────────────────────────────────

    def _build_panel(self) -> None:
        host = QWidget(self)
        host.setObjectName("ArcBubblePanel")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(9)

        head = QHBoxLayout()
        self._title_lbl = QLabel("TRIAGE")
        self._title_lbl.setFont(hud_font(10, QFont.Weight.Bold))
        self._title_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        self._state_lbl = QLabel("IDLE")
        self._state_lbl.setFont(mono_font(8, QFont.Weight.Bold))
        self._state_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        close = QPushButton("×")
        close.setFixedSize(24, 24)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setToolTip("Back to the bubble")
        close.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {C.TEXT_DIM}; "
            f"border: 1px solid {C.BORDER}; border-radius: 12px; font-size: 15px; }}"
            f"QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI}; }}")
        close.clicked.connect(self._collapse)
        head.addWidget(self._title_lbl, 1)
        head.addWidget(self._state_lbl)
        head.addWidget(close)
        lay.addLayout(head)

        self._summary = QTextEdit()
        self._summary.setReadOnly(True)
        self._summary.setObjectName("ArcBubbleText")
        self._summary.setStyleSheet(
            f"QTextEdit {{ background: transparent; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER}; border-radius: 6px; padding: 8px; "
            f"selection-background-color: {C.PRI_GHO}; }}")
        lay.addWidget(self._summary, 1)

        btns = QHBoxLayout()
        rescan = QPushButton("RESCAN")
        rescan.setFixedHeight(28)
        rescan.setCursor(Qt.CursorShape.PointingHandCursor)
        rescan.setToolTip("Ask S.A.N.T.O to look at the current screen again")
        rescan.setStyleSheet(
            f"QPushButton {{ background: {C.PRI_GHO}; color: {C.PRI}; "
            f"border: 1px solid {C.PRI_DIM}; border-radius: 4px; }}"
            f"QPushButton:hover {{ border-color: {C.PRI}; }}")
        rescan.clicked.connect(self.rescan_requested.emit)
        btns.addWidget(rescan)

        back = QPushButton("COLLAPSE")
        back.setFixedHeight(28)
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {C.TEXT_MED}; "
            f"border: 1px solid {C.BORDER}; border-radius: 4px; }}"
            f"QPushButton:hover {{ color: {C.TEXT}; border-color: {C.BORDER_B}; }}")
        back.clicked.connect(self._collapse)
        btns.addWidget(back)
        lay.addLayout(btns)

        self._panel_host = host
        host.hide()

    def _place(self, w: int, h: int) -> None:
        """Keep the bubble's centre put while the window changes size."""
        screen = QApplication.primaryScreen()
        rect = screen.availableGeometry() if screen is not None else None
        x, y = self._centre.x() - w // 2, self._centre.y() - h // 2
        if rect is not None:
            x = max(rect.left(), min(x, rect.right() - w))
            y = max(rect.top(), min(y, rect.bottom() - h))
            self._centre = QPoint(x + w // 2, y + h // 2)
        self.setGeometry(x, y, w, h)

    def _expand(self) -> None:
        self._expanded = True
        self._panel_host.show()
        self._place(self._PANEL_W, self._PANEL_H)
        self.show()
        self.raise_()

    def _collapse(self, place: bool = True) -> None:
        self._expanded = False
        self._panel_host.hide()
        if place:
            self._place(self._BUBBLE, self._BUBBLE)
        else:
            # Also set the position: a hidden top-level widget has no useful
            # geometry yet, so a first show from the button would otherwise put
            # the bubble at (0, 0) instead of the screen centre.
            self._place(self._BUBBLE, self._BUBBLE)

    # ── dragging ─────────────────────────────────────────────────────────────

    def mousePressEvent(self, e):
        # Child buttons handle their own clicks. Dragging anywhere else on the
        # card moves it, same as dragging the bubble.
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_start = e.globalPosition().toPoint()
            self._drag_origin = self.pos()
            self._moved = False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if (self._drag_start is not None and self._drag_origin is not None
                and e.buttons() & Qt.MouseButton.LeftButton):
            now = e.globalPosition().toPoint()
            delta = now - self._drag_start
            if delta.manhattanLength() > 5:
                self._moved = True
            if self._moved:
                self.move(self._drag_origin + delta)
                self._centre = self.geometry().center()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._drag_start is not None:
            if not self._moved and not self._expanded:
                self._expand()
            self._drag_start = None
            self._drag_origin = None
        super().mouseReleaseEvent(e)

    # ── animation and painting ───────────────────────────────────────────────

    def _tick(self) -> None:
        if not self.isVisible():
            return
        rate = 2.4 if self._state in ("THINKING", "PROCESSING") else 1.0
        self._phase = (self._phase + 0.045 * rate) % (2 * math.pi)
        if not self._expanded:
            self.update()

    def _colour(self) -> QColor:
        st = self._state
        if st == "MUTED":
            return QColor(C.MUTED_C)
        if st == "LISTENING":
            return QColor(C.GREEN)
        if st in ("THINKING", "PROCESSING"):
            return QColor(C.ACC2)
        if st == "SPEAKING":
            return QColor(C.ACC)
        return QColor(C.PRI)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._expanded:
            self._paint_frame(p)
        else:
            self._paint_bubble(p)
        p.end()

    def _paint_frame(self, p: QPainter) -> None:
        col = self._colour()
        box = QRectF(1, 1, self.width() - 2, self.height() - 2)
        grad = QLinearGradient(box.topLeft(), box.bottomRight())
        grad.setColorAt(0.0, with_alpha(C.PANEL, 0.97))
        grad.setColorAt(1.0, with_alpha(C.BG, 0.97))
        p.setPen(QPen(with_alpha(col, 0.55), 1.5))
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(box, 14, 14)

    def _paint_bubble(self, p: QPainter) -> None:
        col = self._colour()
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = min(self.width(), self.height()) * 0.43

        glow = QRadialGradient(cx, cy, r * 1.9)
        glow.setColorAt(0.0, with_alpha(col, 0.40))
        glow.setColorAt(0.45, with_alpha(col, 0.12))
        glow.setColorAt(1.0, with_alpha(col, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QRectF(cx - r * 1.9, cy - r * 1.9, r * 3.8, r * 3.8))

        # Three gyroscopic rings, each foreshortened differently, plus orbiting
        # photons. This is the same trick as the main reactor, reduced to badge
        # size: depth comes from drawing the back half before the bright core.
        for k, (squash, tilt, alpha, width) in enumerate((
                (0.36, 0.0, 0.72, 1.8),
                (0.52, 0.85, 0.48, 1.3),
                (0.30, -0.65, 0.38, 1.1))):
            ang = self._phase * (1.0 + k * 0.4) + tilt
            p.save()
            p.translate(cx, cy)
            p.rotate(math.degrees(math.sin(ang) * 0.25))
            p.setPen(QPen(with_alpha(col, alpha), width))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(-r * (1.0 - k * 0.10), -r * squash,
                                 r * 2 * (1.0 - k * 0.10), r * 2 * squash))
            p.restore()

        p.setPen(Qt.PenStyle.NoPen)
        for k in range(3):
            a = self._phase * 2.0 + k * (2 * math.pi / 3)
            x = cx + math.cos(a) * r * 0.97
            y = cy + math.sin(a) * r * 0.34
            dot = QRadialGradient(x, y, 5.5)
            dot.setColorAt(0.0, with_alpha(C.WHITE, 0.95))
            dot.setColorAt(0.35, with_alpha(col, 0.75))
            dot.setColorAt(1.0, with_alpha(col, 0.0))
            p.setBrush(QBrush(dot))
            p.drawEllipse(QRectF(x - 5.5, y - 5.5, 11, 11))

        core = QRadialGradient(cx, cy, r * 0.62)
        core.setColorAt(0.0, with_alpha(C.WHITE, 0.95))
        core.setColorAt(0.16, with_alpha(col, 0.85))
        core.setColorAt(0.62, with_alpha(col, 0.26))
        core.setColorAt(1.0, with_alpha(col, 0.04))
        p.setBrush(QBrush(core))
        p.drawEllipse(QRectF(cx - r * 0.62, cy - r * 0.62, r * 1.24, r * 1.24))

        hub_r = r * 0.32
        p.setBrush(QBrush(with_alpha(C.BG, 0.92)))
        p.setPen(QPen(with_alpha(col, 0.90), 1.6))
        p.drawEllipse(QRectF(cx - hub_r, cy - hub_r, hub_r * 2, hub_r * 2))

        # Plain geometric glyphs: the HUD font does not promise an emoji face,
        # and a tofu box in the middle of the reactor would ruin the illusion.
        glyph = "◉" if self._state == "LISTENING" else (
            "✦" if self._state in ("THINKING", "PROCESSING") else "⌁")
        p.setFont(hud_font(11, QFont.Weight.Bold))
        p.setPen(QPen(with_alpha(col, 0.95)))
        p.drawText(QRectF(cx - hub_r, cy - hub_r, hub_r * 2, hub_r * 2),
                   Qt.AlignmentFlag.AlignCenter, glyph)

    @staticmethod
    def _html(title: str, summary: str, findings, unclear=None) -> str:
        """Escape every tool-supplied string — a review is untrusted content."""
        out = ["<div style='font-family:monospace;font-size:11px;line-height:1.45;'>"]
        if summary:
            out.append(f"<div style='color:{C.WHITE};margin-bottom:10px;'>"
                       f"{html.escape(summary)}</div>")
        for item in list(findings or []):
            if not isinstance(item, dict):
                item = {"detail": str(item)}
            sev = str(item.get("severity") or "note").lower()
            sev_col = {"serious": C.RED, "caution": C.ACC2}.get(sev, C.PRI)
            heading = str(item.get("heading") or "FINDING")
            detail = str(item.get("detail") or "")
            out.append(
                f"<div style='margin:0 0 8px 0;padding-left:7px;"
                f"border-left:2px solid {sev_col};'>"
                f"<b style='color:{sev_col};'>{html.escape(heading.upper())}</b><br>"
                f"<span style='color:{C.TEXT};'>{html.escape(detail)}</span>")
            quote = str(item.get("quote") or "").strip()
            if quote:
                out.append(f"<br><i style='color:{C.TEXT_DIM};'>“"
                           f"{html.escape(quote)}”</i>")
            suggestion = str(item.get("suggestion") or "").strip()
            if suggestion:
                out.append(f"<br><span style='color:{C.TEXT_MED};'>→ "
                           f"{html.escape(suggestion)}</span>")
            out.append("</div>")
        unclear = [str(u) for u in list(unclear or []) if str(u).strip()]
        if unclear:
            out.append(f"<div style='margin-top:10px;color:{C.TEXT_DIM};'>"
                       f"UNCLEAR: {html.escape('; '.join(unclear))}</div>")
        if not summary and not list(findings or []) and not unclear:
            out.append(f"<div style='color:{C.TEXT_DIM};'>{html.escape(title)} — "
                       "no findings were supplied.</div>")
        out.append("</div>")
        return "".join(out)
