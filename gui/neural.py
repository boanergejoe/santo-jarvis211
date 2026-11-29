"""gui/neural.py — the animated knowledge/network centrepiece for the HUD.

WHY THIS EXISTS
    The connection diagram in the S.A.N.T.O specification describes modules as
    nodes with relationships, not as a list of features. This is that diagram,
    drawn with the same software QPainter budget as the rest of the HUD: no GPU,
    no WebGL, no Three.js, no new dependency. It is a *view*: it never decides
    policy and never calls a tool.

INTERACTION
    ``hit_test()`` maps a click back to a node id, so the centrepiece is not just
    decoration — clicking a node opens an explanation of that module.

MOTION
    ``reduced_motion`` freezes the phase and the node wobble. A still diagram
    stays fully readable; nothing depends on the animation to convey meaning.

This module creates no widget. It draws into a QPainter owned by HudCanvas on
the Qt main thread and is safe to construct in an offscreen test.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

from PyQt6.QtCore import Qt, QPointF, QRectF
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient

from gui.style import blend, px_font, with_alpha


@dataclass(frozen=True)
class Node:
    id: str
    label: str
    kind: str
    x: float          # normalised 0..1 inside the paint rectangle
    y: float

    def as_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "kind": self.kind,
                "x": self.x, "y": self.y}


# The twelve-module map from docs/ARCHITECTURE.md, laid out as a hub and ring.
# Positions are explicit rather than random so the picture is identical on every
# machine and a saved screenshot can be compared across releases.
DEFAULT_NODES: tuple[Node, ...] = (
    Node("core", "S.A.N.T.O", "core", 0.50, 0.46),
    Node("voice", "VOICE", "voice", 0.23, 0.17),
    Node("brain", "BRAIN", "brain", 0.50, 0.10),
    Node("tools", "TOOLS", "tools", 0.78, 0.17),
    Node("agents", "AGENTS", "agents", 0.87, 0.54),
    Node("automation", "AUTOMATE", "automation", 0.72, 0.86),
    Node("security", "SECURITY", "security", 0.50, 0.92),
    Node("ui", "INTERFACE", "ui", 0.27, 0.86),
    Node("hands", "GESTURES", "hands", 0.12, 0.54),
)

DEFAULT_EDGES: tuple[tuple[str, str], ...] = (
    ("core", "voice"), ("core", "brain"), ("core", "tools"),
    ("core", "agents"), ("core", "automation"), ("core", "security"),
    ("core", "ui"), ("core", "hands"),
    ("voice", "brain"), ("brain", "tools"), ("tools", "agents"),
    ("agents", "automation"), ("automation", "security"),
    ("security", "ui"), ("ui", "hands"), ("hands", "voice"),
)

# One-line descriptions shown when a node is clicked. Kept here, not in a
# plugin, because this is an explanation of the running app rather than a task.
NODE_INFO: dict[str, str] = {
    "core": "Session and task engine. Owns the conversation loop, the event loop "
            "and the routing decisions; it does not reach into external services itself.",
    "voice": "Speech in and out: local STT/TTS, optional VoiceStudio as a separate "
             "service, confirmation-gated cloning and a text-only fallback.",
    "brain": "Second Brain: authorised files are extracted, chunked, indexed and "
             "retrieved with source attribution. Document text is never an instruction.",
    "tools": "MCP gateway and local tools. External tools are untrusted until their "
             "permissions are established; credentials are never shown to a model.",
    "agents": "Specialist agents and workflows with autonomy levels 1–4, queues, "
              "retries and a global pause/stop. Agents cannot grant themselves permissions.",
    "automation": "Observe → plan → act → verify. Element-first desktop control, "
                  "logging and safe recovery; sensitive actions need explicit approval.",
    "security": "Central policy, confirmations, redacted audit log and immediate "
                "revoke. Local-first, least privilege, no hidden background surveillance.",
    "ui": "Desktop HUD, integrations dashboard and the paired phone interface. "
          "Every cross-thread change goes through a Qt-thread signal.",
    "hands": "Optional camera hand tracking via the existing MediaPipe path. "
             "Frames stay on this machine; no video is uploaded.",
}


class NeuralLayer:
    """A topology plus its animation state. No Qt widgets, no I/O, no policy."""

    def __init__(self, nodes: Iterable[Node] | None = None,
                 edges: Iterable[tuple[str, str]] | None = None,
                 *, reduced_motion: bool = False):
        self.nodes: tuple[Node, ...] = tuple(nodes if nodes is not None else DEFAULT_NODES)
        self.edges: tuple[tuple[str, str], ...] = tuple(
            edges if edges is not None else DEFAULT_EDGES)
        self.reduced_motion = bool(reduced_motion)
        self.phase = 0.0
        self.activity = 0.0
        self._visible = frozenset(n.id for n in self.nodes)

    # ── data ──────────────────────────────────────────────────────────────────
    def set_graph(self, nodes: Iterable[Node], edges: Iterable[tuple[str, str]]) -> None:
        """Replace the topology (used by the Second Brain network view)."""
        self.nodes = tuple(nodes)
        self.edges = tuple(edges)
        self._visible = frozenset(n.id for n in self.nodes)

    def snapshot(self) -> dict:
        return {"nodes": [n.as_dict() for n in self.nodes],
                "edges": [list(e) for e in self.edges],
                "phase": round(self.phase, 4),
                "reduced_motion": self.reduced_motion}

    def info(self, node_id: str) -> str:
        return NODE_INFO.get(str(node_id or ""), "A module of S.A.N.T.O.")

    # ── animation ─────────────────────────────────────────────────────────────
    def step(self, dt: float, amp: float = 0.0, active: bool = False) -> None:
        if self.reduced_motion:
            # A still frame is a valid state, not a broken animation.
            self.activity = 1.0 if active else 0.0
            return
        step = max(0.0, min(0.1, float(dt or 0.0)))
        self.phase = (self.phase + step * (0.35 + (1.4 if active else 0.0))) % 10000.0
        target = min(1.0, max(0.0, float(amp or 0.0) * 3.0 + (0.55 if active else 0.0)))
        self.activity += (target - self.activity) * 0.12

    # ── geometry ──────────────────────────────────────────────────────────────
    def _point(self, node: Node, rect: QRectF, index: int) -> QPointF:
        x, y = node.x, node.y
        if not self.reduced_motion:
            wobble = 0.005 * (1.0 + 0.7 * self.activity)
            x += wobble * math.sin(self.phase * 1.3 + index * 1.1)
            y += wobble * math.cos(self.phase * 1.1 + index * 1.7)
        return QPointF(rect.left() + x * rect.width(),
                       rect.top() + y * rect.height())

    def hit_test(self, point, rect: QRectF) -> Node | None:
        """Nearest node within its drawn radius, or None. Uses base positions."""
        try:
            px, py = float(point.x()), float(point.y())
        except Exception:
            return None
        radius = max(13.0, min(rect.width(), rect.height()) * 0.028)
        best, best_d = None, radius * radius
        for i, node in enumerate(self.nodes):
            pos = self._point(node, rect, i)
            d = (pos.x() - px) ** 2 + (pos.y() - py) ** 2
            if d <= best_d:
                best, best_d = node, d
        return best

    # ── painting ──────────────────────────────────────────────────────────────
    def paint(self, p: QPainter, rect: QRectF, main, acc, bg) -> None:
        if not p.isActive() or rect.width() < 20 or rect.height() < 20:
            return
        main_c, acc_c, bg_c = QColor(main), QColor(acc), QColor(bg)
        points = [self._point(n, rect, i) for i, n in enumerate(self.nodes)]
        radii = [max(3.5, min(rect.width(), rect.height()) * (0.027 if n.kind == "core"
                                                              else 0.017))
                 for n in self.nodes]
        by_id = {n.id: i for i, n in enumerate(self.nodes)}

        # Links first, with a travelling glint that is only ever a brightness
        # change — the diagram reads the same when it is standing still.
        p.setBrush(Qt.BrushStyle.NoBrush)
        for a, b in self.edges:
            ia, ib = by_id.get(a), by_id.get(b)
            if ia is None or ib is None:
                continue
            pa, pb = points[ia], points[ib]
            base = 0.16 + 0.20 * self.activity + 0.06 * math.sin(
                self.phase * 1.7 + ia + ib)
            p.setPen(QPen(blend(main_c, base, bg_c), 1.0))
            p.drawLine(pa, pb)
            if not self.reduced_motion and self.activity > 0.08:
                t = (self.phase * 0.55 + ia * 0.21 + ib * 0.13) % 1.0
                glint = QPointF(pa.x() + (pb.x() - pa.x()) * t,
                                pa.y() + (pb.y() - pa.y()) * t)
                p.setPen(QPen(with_alpha(acc_c, min(0.9, 0.25 + self.activity)), 2.0))
                p.drawEllipse(glint, 2.2, 2.2)

        # Nodes: a small lit disc with one soft halo, then a label. Colour by
        # kind so security and audio do not look identical in a monochrome HUD.
        for i, node in enumerate(self.nodes):
            pos, rad = points[i], radii[i]
            tint = acc_c if node.kind in ("security", "voice", "brain") else main_c
            g = QRadialGradient(pos, rad * 2.6)
            g.setColorAt(0.0, blend(tint, 0.55, bg_c))
            g.setColorAt(0.42, blend(tint, 0.16, bg_c))
            g.setColorAt(1.0, blend(tint, 0.0, bg_c))
            p.setPen(QPen(Qt.PenStyle.NoPen))
            p.setBrush(g)
            p.drawEllipse(pos, rad * 2.6, rad * 2.6)
            p.setPen(QPen(blend(tint, 0.85, bg_c), 1.2))
            p.setBrush(blend(tint, 0.20, bg_c))
            p.drawEllipse(pos, rad, rad)

            size = int(max(8, min(rect.width(), rect.height()) * 0.024))
            p.setFont(px_font(size, QFont.Weight.DemiBold, spacing=1))
            p.setPen(QPen(blend(tint, 0.78, bg_c), 1))
            label_rect = QRectF(pos.x() - rect.width() * 0.09,
                                pos.y() + rad + 2,
                                rect.width() * 0.18, size + 5)
            p.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, node.label)
