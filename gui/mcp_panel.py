"""gui/mcp_panel.py — read-only MCP server/tool view with per-tool switches.

WHY THIS IS A WIDGET MODULE
    Discovery can start a local MCP process and take seconds, so it runs on a
    worker thread. The payload is passed here through a MainWindow signal and
    this module is built only on the Qt main thread. No worker imports it.

    A switch is a direct human click in a settings panel, so it is its own
    confirmation. Voice/plugin changes go through core.confirm instead.
"""
from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QLabel, QScrollArea, QVBoxLayout, QWidget,
)

from gui.style import px_font
from gui.theme import C


class MCPPanel(QWidget):
    """Structured MCP catalogue. Never starts a server or writes config here."""

    toolToggled = pyqtSignal(str, str, bool)   # server, tool, enabled

    def __init__(self, payload: dict, parent=None):
        super().__init__(parent)
        self.setStyleSheet(
            f"MCPPanel {{ background: {C.PANEL}; color: {C.TEXT}; }}"
            f"QLabel {{ color: {C.TEXT}; background: transparent; }}"
            f"QCheckBox {{ color: {C.TEXT}; background: transparent; }}")
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        error = str((payload or {}).get("error") or "")
        if error:
            note = QLabel("MCP settings: " + error[:240], self)
            note.setFont(px_font(11))
            note.setStyleSheet(f"color: {C.RED};")
            note.setWordWrap(True)
            root.addWidget(note)

        servers = (payload or {}).get("servers") or []
        if not servers and not error:
            empty = QLabel("No MCP servers are configured.", self)
            empty.setFont(px_font(11))
            empty.setStyleSheet(f"color: {C.TEXT_DIM};")
            root.addWidget(empty)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(f"QScrollArea {{ background: {C.PANEL}; border: 0; }}")
        body = QWidget(scroll)
        box = QVBoxLayout(body)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)

        for server in servers[:40]:
            name = str(server.get("name") or "")[:64]
            state = "connected" if server.get("connected") else "not connected"
            head = QLabel(f"{name} — {state}", body)
            head.setFont(px_font(12, mono=True))
            head.setStyleSheet(f"color: {C.PRI};")
            box.addWidget(head)
            problem = str(server.get("error") or "")
            if problem:
                note = QLabel(problem[:240], body)
                note.setFont(px_font(10))
                note.setStyleSheet(f"color: {C.RED};")
                note.setWordWrap(True)
                box.addWidget(note)
            tools = server.get("tools") or []
            if not tools:
                hint = QLabel("  no tools discovered", body)
                hint.setFont(px_font(10))
                hint.setStyleSheet(f"color: {C.TEXT_DIM};")
                box.addWidget(hint)
            for tool in tools[:100]:
                tool_name = str(tool.get("name") or "")[:64]
                switch = QCheckBox(tool_name, body)
                switch.setChecked(bool(tool.get("enabled")))
                switch.setToolTip(str(tool.get("description") or "")[:240])
                switch.setFont(px_font(10, mono=True))
                switch.stateChanged.connect(
                    lambda state, s=name, t=tool_name: self.toolToggled.emit(
                        s, t, bool(state)))
                box.addWidget(switch)
                detail = str(tool.get("description") or "")
                if detail:
                    desc = QLabel("    " + detail[:180], body)
                    desc.setFont(px_font(9))
                    desc.setStyleSheet(f"color: {C.TEXT_DIM};")
                    desc.setWordWrap(True)
                    box.addWidget(desc)
        box.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll)
