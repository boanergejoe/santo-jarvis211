"""gui/console.py — the Stark Console inside the desktop window.

One overlay, one left rail, one page per job. Everything here lives on the Qt
thread: this module creates widgets and only widgets. Data comes from
core.console (plain JSON), and the few things that belong to the live assistant
— clearing the chat, gestures and research — go out through a signal to
main.py, which answers on another signal. No worker thread ever calls into
this file's widgets.

The page list follows the reference console: Tasks & To-Do, Calendar &
Reminders, Notes & Knowledge Base, Multi-Task Decoupler, research downloads,
recent chats, settings, gestures. An Overview page puts the common actions in
one place so they do not need a hunt through the rail.
"""
from __future__ import annotations

import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QDesktopServices, QFont
from PyQt6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QSlider, QSpinBox, QStackedWidget, QTextEdit, QTimeEdit, QVBoxLayout,
    QWidget,
)

from gui.gesture_stage import GestureStage
from gui.palette import C
from gui.style import DISPLAY_CSS, btn_css, hud_font, mono_font, px_font, scroll_css

PAGES = (
    ("overview",  "OVERVIEW"),
    ("tasks",     "TASKS & TO-DO"),
    ("calendar",  "CALENDAR & REMINDERS"),
    ("notes",     "NOTES & KNOWLEDGE"),
    ("decoupler", "MULTI-TASK DECOUPLER"),
    ("research",  "RESEARCH DOWNLOADS"),
    ("work",      "WORK LOG"),
    ("chats",     "RECENT CHATS"),
    ("gestures",  "HAND GESTURES"),
    ("settings",  "SETTINGS"),
)

GESTURES = (
    "wave", "swipe_left", "swipe_right", "palm_hover", "double_wave",
    "grab", "tap", "double_pinch", "fling", "zoom", "rotate", "peace", "tidy",
)
ACTIONS = ("none", "next_track", "previous_track", "play_pause", "screenshot",
           "wake", "stop", "new_chat")
AGENTS = ("general", "researcher")


def _store():
    from core import console
    return console.store()


def _stamp(ts) -> str:
    try:
        return time.strftime("%a %d %b · %H:%M", time.localtime(float(ts)))
    except Exception:
        return ""


class ConsolePanel(QWidget):
    """Full-window console overlay, raised above the HUD by MainWindow."""

    action_requested = pyqtSignal(str, object)
    mode_changed = pyqtSignal(str)

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._win = window
        self.setObjectName("StarkConsole")
        self.setStyleSheet(
            f"QWidget#StarkConsole {{ background: {C.BG}; }}"
            f"QLabel {{ color: {C.TEXT}; background: transparent; }}"
            f"QLineEdit, QTextEdit, QSpinBox, QTimeEdit, QComboBox {{"
            f" background: {C.PANEL}; color: {C.WHITE}; border: 1px solid {C.BORDER};"
            f" padding: 4px 6px; selection-background-color: {C.PRI_DIM}; }}"
            f"QGroupBox {{ color: {C.PRI}; border: 1px solid {C.BORDER};"
            f" margin-top: 14px; padding: 10px; }}"
            + scroll_css()
        )
        self.hide()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addLayout(self._build_topbar())

        body = QHBoxLayout()
        body.setContentsMargins(10, 8, 10, 10)
        body.setSpacing(10)
        body.addWidget(self._build_rail(), stretch=0)

        self._stack = QStackedWidget()
        self._stack.setStyleSheet("background: transparent;")
        for key, _title in PAGES:
            self._stack.addWidget(self._make_page(key))
        body.addWidget(self._stack, stretch=1)
        root.addLayout(body, stretch=1)

        self._tmr = QTimer(self)
        self._tmr.setInterval(2500)
        self._tmr.timeout.connect(self._tick)
        self._tick()
        self._load_settings()

    # ── chrome ────────────────────────────────────────────────────────────────
    def _button(self, text: str, slot, primary: bool = False, width: int = 0):
        b = QPushButton(text)
        b.setFont(px_font(11, QFont.Weight.DemiBold, spacing=0.8))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setStyleSheet(btn_css("primary" if primary else "dim", align="center"))
        b.setMinimumHeight(28)
        if width:
            b.setFixedWidth(width)
        b.clicked.connect(slot)
        return b

    def _build_topbar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setContentsMargins(14, 8, 14, 6)
        bar.setSpacing(10)
        title = QLabel("◈  STARK CONSOLE")
        title.setFont(hud_font(12, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        bar.addWidget(title)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        try:
            current = _store().settings().get("mode", "agent")
        except Exception:
            current = "agent"
        for mode in ("agent", "chat", "jarvis"):
            b = QPushButton(mode.upper())
            b.setCheckable(True)
            b.setChecked(mode == current)
            b.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1.2))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(btn_css("choice", align="center"))
            b.clicked.connect(lambda _checked, m=mode: self._set_mode(m))
            self._mode_group.addButton(b)
            bar.addWidget(b)
        bar.addStretch()
        self._headline = QLabel("")
        self._headline.setFont(mono_font(10))
        self._headline.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        bar.addWidget(self._headline)
        bar.addWidget(self._button("✕  CLOSE", self.hide))
        return bar

    def _build_rail(self) -> QWidget:
        w = QFrame()
        w.setStyleSheet(f"background: {C.PANEL}; border: 1px solid {C.BORDER};")
        w.setFixedWidth(196)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(6, 8, 6, 8)
        lay.setSpacing(4)
        self._rail_group = QButtonGroup(self)
        self._rail_group.setExclusive(True)
        for index, (_key, label) in enumerate(PAGES):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(index == 0)
            b.setFont(px_font(10, QFont.Weight.DemiBold, spacing=0.8))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(btn_css("dim", align="left"))
            b.clicked.connect(lambda _checked, i=index: self._stack.setCurrentIndex(i))
            self._rail_group.addButton(b)
            lay.addWidget(b)
        lay.addStretch()
        hint = QLabel("Assigned work keeps running\nwhile the console is closed.")
        hint.setFont(px_font(9))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        lay.addWidget(hint)
        return w

    def _make_page(self, key: str) -> QWidget:
        outer = QWidget()
        outer.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(outer)
        lay.setContentsMargins(0, 0, 0, 0)
        inner = {
            "overview": self._page_overview,
            "tasks": self._page_tasks,
            "calendar": self._page_calendar,
            "notes": self._page_notes,
            "decoupler": self._page_decoupler,
            "research": self._page_research,
            "work": self._page_work,
            "chats": self._page_chats,
            "gestures": self._page_gestures,
            "settings": self._page_settings,
        }[key]()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        scroll.viewport().setStyleSheet("background: transparent;")
        scroll.setWidget(inner)
        lay.addWidget(scroll)
        return outer

    def _section(self, title: str) -> QGroupBox:
        box = QGroupBox(title)
        box.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1.2))
        return box

    def _label(self, text: str, dim: bool = True) -> QLabel:
        lab = QLabel(text)
        lab.setFont(px_font(10))
        lab.setWordWrap(True)
        lab.setStyleSheet(f"color: {C.TEXT_DIM if dim else C.TEXT}; background: transparent;")
        return lab

    # ── overview ──────────────────────────────────────────────────────────────
    def _page_overview(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(12)
        head = QLabel("CONTROL THE ASSISTANT")
        head.setFont(hud_font(14, QFont.Weight.Light))
        head.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        lay.addWidget(head)
        self._ov_summary = self._label("Loading console state…", dim=False)
        lay.addWidget(self._ov_summary)

        box = self._section("QUICK ACTIONS")
        grid = QHBoxLayout(box)
        grid.setSpacing(8)
        grid.addWidget(self._button("＋  NEW CHAT", lambda: self._request("new_chat", {}), True))
        grid.addWidget(self._button("⌫  DELETE OLD CHATS",
                                    lambda: self._request("clear_chat", {"forget_saved": True})))
        grid.addWidget(self._button("⚡  ARM GESTURES",
                                    lambda: self._request("gesture_start", {})))
        grid.addWidget(self._button("⌁  DISARM GESTURES",
                                    lambda: self._request("gesture_stop", {})))
        lay.addWidget(box)

        box = self._section("HOLOGRAM STYLE")
        row = QHBoxLayout(box)
        for style, text in (("face", "IRON MAN SUIT"), ("core", "ARC REACTOR"),
                            ("dual", "STARK HUB")):
            row.addWidget(self._button(text, lambda _checked=False, s=style: self._set_hud_style(s)))
        lay.addWidget(box)
        self._ov_tasks = self._label("")
        lay.addWidget(self._ov_tasks)
        lay.addStretch()
        return w

    # ── tasks & to-do ─────────────────────────────────────────────────────────
    def _page_tasks(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(12)

        box = self._section("ASSIGN A DAILY TASK")
        form = QFormLayout(box)
        self._task_goal = QLineEdit()
        self._task_goal.setPlaceholderText("What should S.A.N.T.O do every day at this time?")
        form.addRow("Goal", self._task_goal)
        tr = QHBoxLayout()
        self._task_time = QTimeEdit()
        self._task_time.setDisplayFormat("HH:mm")
        self._task_time.setTime(self._task_time.time().fromString("08:30", "HH:mm"))
        tr.addWidget(self._task_time)
        self._task_agent = QComboBox()
        self._task_agent.addItems(AGENTS)
        tr.addWidget(self._task_agent)
        self._task_minutes = QSpinBox()
        self._task_minutes.setRange(1, 720)
        self._task_minutes.setValue(10)
        tr.addWidget(self._task_minutes)
        self._task_deliver = QComboBox()
        self._task_deliver.addItems(("silent", "voice", "panel"))
        tr.addWidget(self._task_deliver)
        form.addRow("Local time / agent / minutes / report", tr)
        form.addRow("", self._button("ASSIGN TASK", self._add_task, True))
        lay.addWidget(box)

        box = self._section("DAILY ASSIGNMENTS")
        self._daily_list = QVBoxLayout(box)
        self._daily_list.setSpacing(4)
        lay.addWidget(box)

        box = self._section("TO-DO")
        box_content = QVBoxLayout(box)
        tr = QHBoxLayout()
        self._todo_input = QLineEdit()
        self._todo_input.setPlaceholderText("Write one thing to do…")
        self._todo_input.returnPressed.connect(self._add_todo)
        tr.addWidget(self._todo_input)
        tr.addWidget(self._button("ADD", self._add_todo, True, 80))
        box_content.addLayout(tr)
        self._todo_list = QVBoxLayout()
        self._todo_list.setSpacing(2)
        box_content.addLayout(self._todo_list)
        lay.addWidget(box)
        lay.addStretch()
        return w

    # ── calendar ──────────────────────────────────────────────────────────────
    def _page_calendar(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(12)
        box = self._section("TODAY & THE WEEK AHEAD")
        self._week = QHBoxLayout(box)
        self._week.setSpacing(6)
        for _ in range(7):
            cell = QLabel("—")
            cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cell.setFont(px_font(9))
            cell.setStyleSheet(f"color: {C.TEXT_DIM}; background: {C.PANEL};"
                               f" border: 1px solid {C.BORDER}; padding: 6px;")
            self._week.addWidget(cell)
        lay.addWidget(box)

        box = self._section("SET A DAILY REMINDER")
        form = QFormLayout(box)
        self._rem_text = QLineEdit()
        self._rem_text.setPlaceholderText("What should S.A.N.T.O remind you of?")
        form.addRow("Reminder", self._rem_text)
        tr = QHBoxLayout()
        self._rem_time = QTimeEdit()
        self._rem_time.setDisplayFormat("HH:mm")
        form.addRow("Local time", self._rem_time)
        form.addRow("", self._button("SET REMINDER", self._add_reminder, True))
        lay.addWidget(box)

        box = self._section("REMINDERS")
        self._rem_list = QVBoxLayout(box)
        self._rem_list.setSpacing(4)
        lay.addWidget(box)
        lay.addStretch()
        return w

    # ── notes ─────────────────────────────────────────────────────────────────
    def _page_notes(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(12)
        box = self._section("NEW NOTE")
        form = QFormLayout(box)
        self._note_title = QLineEdit()
        self._note_title.setPlaceholderText("Title")
        form.addRow("Title", self._note_title)
        self._note_text = QTextEdit()
        self._note_text.setFixedHeight(100)
        form.addRow("Knowledge", self._note_text)
        self._note_tags = QLineEdit()
        self._note_tags.setPlaceholderText("comma, separated, tags")
        form.addRow("Tags", self._note_tags)
        form.addRow("", self._button("SAVE NOTE", self._add_note, True))
        lay.addWidget(box)
        box = self._section("KNOWLEDGE BASE")
        self._note_list = QVBoxLayout(box)
        self._note_list.setSpacing(4)
        lay.addWidget(box)
        lay.addStretch()
        return w

    # ── multi-task decoupler ──────────────────────────────────────────────────
    def _page_decoupler(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(12)
        intro = self._label(
            "Independent jobs run in their own folders on worker threads. "
            "Queue several at once; each keeps its own budget, tools and report."
        )
        lay.addWidget(intro)
        box = self._section("QUEUE A BACKGROUND JOB")
        form = QFormLayout(box)
        self._job_input = QLineEdit()
        self._job_input.setPlaceholderText("Describe the job to run independently…")
        self._job_input.returnPressed.connect(self._queue_job)
        form.addRow("Job", self._job_input)
        form.addRow("", self._button("QUEUE JOB", self._queue_job, True))
        lay.addWidget(box)
        box = self._section("RUNNING & RECENT JOBS")
        box_content = QVBoxLayout(box)
        self._job_head = QHBoxLayout()
        self._job_head.addWidget(self._button("REFRESH", self._refresh_jobs))
        self._job_head.addWidget(self._label(
            "Pause keeps the checkpoint; Finish writes up; Cancel stops without a report."))
        box_content.addLayout(self._job_head)
        self._job_list = QVBoxLayout()
        self._job_list.setSpacing(4)
        box_content.addLayout(self._job_list)
        lay.addWidget(box)
        lay.addStretch()
        return w

    # ── research ──────────────────────────────────────────────────────────────
    def _page_research(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(12)
        box = self._section("RESEARCH & DOWNLOAD")
        form = QFormLayout(box)
        self._research_input = QTextEdit()
        self._research_input.setFixedHeight(90)
        self._research_input.setPlaceholderText(
            "What should S.A.N.T.O research? Name any document or dataset to download."
        )
        form.addRow("Request", self._research_input)
        form.addRow("", self._button("START RESEARCH", self._start_research, True))
        form.addRow("", self._label(
            "Downloads are saved inside the task's own folder. Only public "
            "http(s) addresses are accepted, with a 50 MB limit."
        ))
        lay.addWidget(box)
        box = self._section("REPORTS & DOWNLOADS")
        self._artifact_list = QVBoxLayout(box)
        self._artifact_list.setSpacing(4)
        lay.addWidget(box)
        lay.addStretch()
        return w

    # ── work log ──────────────────────────────────────────────────────────────
    def _page_work(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(12)
        lay.addWidget(self._label(
            "Every tool call and background task records what S.A.N.T.O did, "
            "the steps it took and what came back. API keys and passwords are "
            "removed before anything is written."
        ))
        box = self._section("RECENT WORK")
        content = QVBoxLayout(box)
        head = QHBoxLayout()
        head.addWidget(self._button("CLEAR LOG", self._clear_work))
        content.addLayout(head)
        self._work_list = QVBoxLayout()
        self._work_list.setSpacing(4)
        content.addLayout(self._work_list)
        lay.addWidget(box)
        lay.addStretch()
        return w

    # ── recent chats ──────────────────────────────────────────────────────────
    def _page_chats(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(12)
        box = self._section("CONVERSATIONS")
        box_content = QVBoxLayout(box)
        head = QHBoxLayout()
        head.addWidget(self._button("＋  NEW CHAT", lambda: self._request("new_chat", {}), True))
        head.addWidget(self._button("DELETE ALL", self._clear_chats))
        head.addWidget(self._button("IMPORT OLD SUMMARIES", self._import_summaries))
        box_content.addLayout(head)
        self._chat_list = QVBoxLayout()
        self._chat_list.setSpacing(4)
        box_content.addLayout(self._chat_list)
        lay.addWidget(box)
        lay.addStretch()
        return w

    # ── gestures ──────────────────────────────────────────────────────────────
    def _page_gestures(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(12)
        self._gesture_state = self._label("Checking gesture state…", dim=False)
        lay.addWidget(self._gesture_state)
        box = self._section("CAMERA GESTURES")
        row = QHBoxLayout(box)
        row.addWidget(self._button("ARM CAMERA", lambda: self._request("gesture_start", {}), True))
        row.addWidget(self._button("DISARM", lambda: self._request("gesture_stop", {})))
        row.addWidget(self._button("TEST WAVE", lambda: self._request("gesture_test", {})))
        lay.addWidget(box)

        box = self._section("HOLO GESTURE STAGE")
        scene = QVBoxLayout(box)
        self._gesture_stage = GestureStage(box)
        scene.addWidget(self._gesture_stage)
        row = QHBoxLayout()
        row.addWidget(self._button("DEMO SCENE", lambda: self._request("gesture_scene_demo", {})))
        row.addWidget(self._button("TIDY GRID", lambda: self._request("gesture_scene_tidy", {})))
        row.addWidget(self._button("OPEN CARD", lambda: self._request("gesture_scene_open", {})))
        row.addWidget(self._button("RESET", lambda: self._request("gesture_scene_reset", {})))
        scene.addLayout(row)
        self._scene_state = self._label(
            "Pinch to grab · flick to throw · double-pinch opens · two hands zoom/turn · "
            "peace resets · two open palms swept down tidy the grid.", dim=True)
        scene.addWidget(self._scene_state)
        lay.addWidget(box)

        box = self._section("PREFERENCES")
        form = QFormLayout(box)
        self._g_camera = QCheckBox("Use the desktop webcam")
        self._g_proximity = QCheckBox("Use the Android proximity sensor")
        self._g_voice = QCheckBox("Speak when a gesture is recognised")
        for cb in (self._g_camera, self._g_proximity, self._g_voice):
            cb.setFont(px_font(10))
            cb.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
            cb.stateChanged.connect(self._save_gesture_settings)
        form.addRow("", self._g_camera)
        form.addRow("", self._g_proximity)
        form.addRow("", self._g_voice)
        self._g_sens = QSlider(Qt.Orientation.Horizontal)
        self._g_sens.setRange(0, 100)
        self._g_sens.valueChanged.connect(self._save_gesture_settings)
        form.addRow("Sensitivity", self._g_sens)
        lay.addWidget(box)

        box = self._section("GESTURE → ACTION")
        form = QFormLayout(box)
        self._gesture_map = {}
        for gesture in GESTURES:
            combo = QComboBox()
            combo.addItems(ACTIONS)
            combo.currentTextChanged.connect(self._save_gesture_settings)
            self._gesture_map[gesture] = combo
            label = gesture.replace("_", " ").title()
            form.addRow(label, combo)
        lay.addWidget(box)
        lay.addStretch()
        return w

    # ── settings ──────────────────────────────────────────────────────────────
    def _page_settings(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 4, 12, 4)
        lay.setSpacing(10)

        box = self._section("AI & ASSISTANT")
        form = QFormLayout(box)
        self._set_name = QLabel("—")
        self._set_name.setFont(px_font(10))
        form.addRow("Assistant", self._set_name)
        row = QHBoxLayout()
        row.addWidget(self._button("VOICE & IDENTITY", self._open_customize))
        row.addWidget(self._button("ENGINE & PROVIDERS", self._open_providers))
        form.addRow("", row)
        lay.addWidget(box)

        box = self._section("AUTONOMOUS CORE")
        row = QHBoxLayout(box)
        row.addWidget(self._button("MORNING BRIEF", self._toggle_brief))
        row.addWidget(self._button("WAKE WORD", self._toggle_wake))
        row.addWidget(self._button("PUSH TO TALK", self._toggle_ptt))
        row.addWidget(self._button("SETUP", self._open_setup))
        lay.addWidget(box)

        box = self._section("PERMISSIONS & DEVICES")
        row = QHBoxLayout(box)
        row.addWidget(self._button("REMOTE PAIRING", self._open_remote))
        row.addWidget(self._button("PAIRED DEVICES", self._open_devices))
        row.addWidget(self._button("PLUGIN PERMISSIONS", self._open_plugin_settings))
        lay.addWidget(box)

        box = self._section("AUTOMATION")
        row = QHBoxLayout(box)
        row.addWidget(self._button("AUTO-START", self._toggle_autostart))
        row.addWidget(self._button("DESKTOP SHORTCUT", self._make_shortcut))
        row.addWidget(self._button("AUDIO DEVICES", self._open_audio))
        lay.addWidget(box)

        box = self._section("TELEGRAM & REMOTE")
        row = QHBoxLayout(box)
        row.addWidget(self._button("PAIR A PHONE", self._open_remote))
        row.addWidget(self._label("Commands arrive through the encrypted remote channel."))
        lay.addWidget(box)

        box = self._section("APPEARANCE")
        row = QHBoxLayout(box)
        for style, text in (("face", "JARVIS SUIT"), ("core", "ARC REACTOR"),
                            ("dual", "STARK HUB")):
            row.addWidget(self._button(text, lambda _checked=False, s=style: self._set_hud_style(s)))
        row.addWidget(self._button("COLOUR", self._open_customize))
        lay.addWidget(box)
        lay.addStretch()
        return w

    # ── mode and appearance ───────────────────────────────────────────────────
    def _set_mode(self, mode: str) -> None:
        try:
            _store().update_settings(mode=mode)
        except Exception:
            pass
        self.mode_changed.emit(mode)

    def _set_hud_style(self, style: str) -> None:
        try:
            _store().update_settings(hud_style=style)
        except Exception:
            pass
        win = self._win
        try:
            win._apply_hud_style(style)
        except Exception:
            pass
        try:
            self._load_settings()
        except Exception:
            pass

    def _apply_snapshot(self, state: dict) -> None:
        """Thread-safe slot: a new console snapshot arrived."""
        if not self.isVisible():
            return
        if not state:
            # A caller that only asks for a repaint sends no state; read it here
            # on the Qt thread instead of blanking the overview counters.
            self._tick()
            return
        self._render_overview(state)
        if isinstance(state.get("gesture_scene"), dict):
            self._apply_gesture_scene(state["gesture_scene"])

    @pyqtSlot(object)
    def _apply_gesture_scene(self, snapshot: dict) -> None:
        """Thread-safe slot: worker threads publish scene snapshots here."""
        stage = getattr(self, "_gesture_stage", None)
        if stage is not None:
            stage.set_snapshot(snapshot)
        label = getattr(self, "_scene_state", None)
        if label is not None and isinstance(snapshot, dict):
            counts = snapshot.get("counts") or {}
            events = [str(e.get("event") or "") for e in
                      (snapshot.get("events") or [])[-2:] if isinstance(e, dict)]
            if counts or events:
                label.setText(" · ".join(events) or "Gesture scene live")

    def _on_action_result(self, action: str, result: dict) -> None:
        result = result if isinstance(result, dict) else {}
        message = result.get("message") or result.get("error") or ""
        if action == "gesture_start" and result.get("ok") is not False:
            message = message or "Camera gestures armed."
        if message:
            try:
                self._win._log.append_log(f"SYS: {str(message)[:200]}")
            except Exception:
                pass
        if isinstance(result.get("gesture_scene"), dict):
            self._apply_gesture_scene(result["gesture_scene"])
        self._tick()

    # ── live actions ──────────────────────────────────────────────────────────
    def _request(self, action: str, payload: dict | None = None) -> None:
        self.action_requested.emit(action, dict(payload or {}))

    def _clear_chats(self) -> None:
        self._request("clear_chat", {"forget_saved": True})

    def _start_research(self) -> None:
        text = " ".join(self._research_input.toPlainText().split())[:2000]
        if not text:
            self._research_input.setPlaceholderText("Write what should be researched first.")
            return
        self._request("research", {"text": text})
        self._research_input.clear()

    def _queue_job(self) -> None:
        text = " ".join(self._job_input.text().split())[:2000]
        if not text:
            return
        self._request("research", {"text": text})
        self._job_input.clear()

    # ── data edits (fast JSON writes, always on the Qt thread) ────────────────
    def _add_task(self) -> None:
        goal = self._task_goal.text().strip()
        at = self._task_time.time().toString("HH:mm")
        if not goal:
            self._task_goal.setPlaceholderText("Write the goal first.")
            return
        try:
            _store().add_daily_task(
                goal, at, agent=self._task_agent.currentText(),
                minutes=self._task_minutes.value(),
                deliver=self._task_deliver.currentText(),
            )
            self._task_goal.clear()
            self._win._log.append_log(f"SYS: Daily task assigned for {at}.")
        except Exception as e:
            self._win._log.append_log(f"SYS: Task not assigned — {e}")
        self._refresh_tasks()

    def _add_todo(self) -> None:
        text = self._todo_input.text().strip()
        if not text:
            return
        try:
            _store().add_todo(text)
            self._todo_input.clear()
        except Exception as e:
            self._win._log.append_log(f"SYS: To-do not saved — {e}")
        self._refresh_todos()

    def _add_reminder(self) -> None:
        text = self._rem_text.text().strip()
        if not text:
            self._rem_text.setPlaceholderText("Write the reminder first.")
            return
        try:
            _store().add_reminder(text, self._rem_time.time().toString("HH:mm"))
            self._rem_text.clear()
        except Exception as e:
            self._win._log.append_log(f"SYS: Reminder not saved — {e}")
        self._refresh_reminders()

    def _add_note(self) -> None:
        title, text = self._note_title.text().strip(), self._note_text.toPlainText().strip()
        if not (title or text):
            return
        try:
            tags = [t.strip() for t in self._note_tags.text().split(",") if t.strip()]
            _store().add_note(title, text, tags)
            self._note_title.clear()
            self._note_text.clear()
            self._note_tags.clear()
        except Exception as e:
            self._win._log.append_log(f"SYS: Note not saved — {e}")
        self._refresh_notes()

    def _save_gesture_settings(self, *_a) -> None:
        try:
            _store().update_settings(
                gesture_camera=self._g_camera.isChecked(),
                gesture_proximity=self._g_proximity.isChecked(),
                gesture_voice_feedback=self._g_voice.isChecked(),
                gesture_sensitivity=self._g_sens.value() / 100.0,
                gesture_actions={g: c.currentText() for g, c in self._gesture_map.items()},
            )
        except Exception:
            pass

    # ── row builders ──────────────────────────────────────────────────────────
    def _row(self, title: str, detail: str = "") -> tuple[QWidget, QVBoxLayout]:
        frame = QFrame()
        frame.setStyleSheet(f"background: {C.PANEL2}; border: 1px solid {C.BORDER};")
        lay = QHBoxLayout(frame)
        lay.setContentsMargins(8, 5, 8, 5)
        col = QVBoxLayout()
        col.setSpacing(0)
        t = QLabel(title[:120] or "Untitled")
        t.setFont(px_font(10, QFont.Weight.DemiBold))
        t.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        col.addWidget(t)
        if detail:
            d = QLabel(detail[:240])
            d.setFont(px_font(9))
            d.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            col.addWidget(d)
        lay.addLayout(col, stretch=1)
        return frame, lay

    def _clear_layout(self, lay: QVBoxLayout) -> None:
        while lay.count():
            item = lay.takeAt(0)
            child = item.widget()
            if child is not None:
                child.deleteLater()
            elif item.layout() is not None:
                sub = item.layout()
                while sub.count():
                    it = sub.takeAt(0)
                    if it.widget():
                        it.widget().deleteLater()
                sub.deleteLater()

    # ── renderers ─────────────────────────────────────────────────────────────
    def _tick(self) -> None:
        try:
            state = _store().snapshot()
        except Exception:
            state = {}
        self._render_overview(state)
        self._refresh_tasks(state)
        self._refresh_todos(state)
        self._refresh_reminders(state)
        self._refresh_notes(state)
        self._refresh_work(state)
        self._refresh_chats(state)
        self._refresh_artifacts(state)
        self._refresh_gestures(state)
        self._render_week(state)
        self._refresh_jobs()

    def _render_overview(self, state: dict) -> None:
        tasks = state.get("daily_tasks") or []
        todos = state.get("todos") or []
        self._ov_summary.setText(
            f"{len(tasks)} daily assignments · "
            f"{sum(1 for t in todos if not t.get('done'))} open to-dos · "
            f"{len(state.get('notes') or [])} notes · "
            f"{len(state.get('sessions') or [])} saved chats · "
            f"{len(state.get('work_log') or [])} work entries"
        )
        upcoming = sorted(
            (t for t in tasks if t.get("next_ts")), key=lambda t: t["next_ts"])[:3]
        lines = ["NEXT ASSIGNMENTS"]
        for task in upcoming:
            lines.append(f"· {_stamp(task.get('next_ts'))} — {task.get('goal', '')[:80]}")
        self._ov_tasks.setText("\n".join(lines))

    def _refresh_tasks(self, state: dict | None = None) -> None:
        lay = getattr(self, "_daily_list", None)
        if lay is None:
            return
        self._clear_layout(lay)
        state = state or {}
        rows = state.get("daily_tasks") or _store().daily_tasks()
        if not rows:
            lay.addWidget(self._label("No daily assignments yet."))
            return
        for task in rows:
            frame, row = self._row(
                task.get("goal", ""),
                f"{task.get('time', '--:--')} daily · {task.get('agent', 'general')} · "
                f"{task.get('minutes', 10)} min · {'ON' if task.get('enabled') else 'OFF'}",
            )
            if not task.get("enabled"):
                row.addWidget(self._button("ON", lambda _checked=False, t=task: self._toggle_task(t)))
            else:
                row.addWidget(self._button("OFF", lambda _checked=False, t=task: self._toggle_task(t)))
            row.addWidget(self._button("RUN", lambda _checked=False, t=task: self._run_task(t)))
            row.addWidget(self._button("✕", lambda _checked=False, t=task: self._delete_task(t)))
            lay.addWidget(frame)

    def _toggle_task(self, task: dict) -> None:
        try:
            _store().update_daily_task(task["id"], enabled=not task.get("enabled"))
        except Exception as e:
            self._win._log.append_log(f"SYS: Task not changed — {e}")
        self._refresh_tasks()

    def _run_task(self, task: dict) -> None:
        try:
            message = _store().run_daily_task(task["id"])
            self._win._log.append_log(f"SYS: {str(message)[:200]}")
        except Exception as e:
            self._win._log.append_log(f"SYS: Task could not run — {e}")

    def _delete_task(self, task: dict) -> None:
        try:
            _store().delete_daily_task(task["id"])
        except Exception:
            pass
        self._refresh_tasks()

    def _refresh_todos(self, state: dict | None = None) -> None:
        lay = getattr(self, "_todo_list", None)
        if lay is None:
            return
        self._clear_layout(lay)
        items = (state or {}).get("todos") or _store().todos()
        if not items:
            lay.addWidget(self._label("Nothing on the list."))
            return
        for item in items:
            frame, row = self._row(item.get("text", ""))
            cb = QCheckBox()
            cb.setChecked(bool(item.get("done")))
            cb.stateChanged.connect(lambda _s, i=item: self._toggle_todo(i))
            row.addWidget(cb)
            row.addWidget(self._button("✕", lambda _checked=False, i=item: self._delete_todo(i)))
            lay.addWidget(frame)

    def _toggle_todo(self, item: dict) -> None:
        try:
            _store().toggle_todo(item["id"])
        except Exception:
            pass
        self._refresh_todos()

    def _delete_todo(self, item: dict) -> None:
        try:
            _store().delete_todo(item["id"])
        except Exception:
            pass
        self._refresh_todos()

    def _refresh_reminders(self, state: dict | None = None) -> None:
        lay = getattr(self, "_rem_list", None)
        if lay is None:
            return
        self._clear_layout(lay)
        items = (state or {}).get("reminders") or _store().reminders()
        if not items:
            lay.addWidget(self._label("No reminders set."))
            return
        for rem in items:
            frame, row = self._row(rem.get("text", ""),
                                   f"{rem.get('time', '--:--')} daily · "
                                   f"{'ON' if rem.get('enabled') else 'OFF'}")
            row.addWidget(self._button("✕", lambda _checked=False, r=rem: self._delete_reminder(r)))
            lay.addWidget(frame)

    def _delete_reminder(self, rem: dict) -> None:
        try:
            _store().delete_reminder(rem["id"])
        except Exception:
            pass
        self._refresh_reminders()

    def _refresh_notes(self, state: dict | None = None) -> None:
        lay = getattr(self, "_note_list", None)
        if lay is None:
            return
        self._clear_layout(lay)
        items = (state or {}).get("notes") or _store().notes()
        if not items:
            lay.addWidget(self._label("No notes saved."))
            return
        for note in items:
            tags = ", ".join(note.get("tags") or [])
            frame, row = self._row(note.get("title", "Untitled"),
                                   " ".join(str(note.get("text", "")).split())[:100]
                                   + (f"  [{tags}]" if tags else ""))
            row.addWidget(self._button("OPEN", lambda _checked=False, n=note: self._open_note(n)))
            row.addWidget(self._button("✕", lambda _checked=False, n=note: self._delete_note(n)))
            lay.addWidget(frame)

    def _open_note(self, note: dict) -> None:
        text = f"{note.get('title', '')}\n\n{note.get('text', '')}"
        try:
            self._win._show_content("NOTE", text[:4000])
        except Exception:
            pass

    def _delete_note(self, note: dict) -> None:
        try:
            _store().delete_note(note["id"])
        except Exception:
            pass
        self._refresh_notes()

    def _render_week(self, state: dict) -> None:
        lay = getattr(self, "_week", None)
        if lay is None:
            return
        from datetime import datetime, timedelta
        now = datetime.now()
        tasks = (state.get("daily_tasks") or []) + (state.get("reminders") or [])
        for i in range(7):
            day = now + timedelta(days=i)
            label = self.findChild(QLabel, f"week-{i}")
            if label is None:
                # The cells were added in order; index 0 is the label itself.
                item = lay.itemAt(i)
                label = item.widget() if item is not None else None
            if label is None:
                continue
            if i == 0:
                count = sum(1 for t in tasks if t.get("time")
                            and str(t.get("time")).startswith(
                                f"{now.hour:02d}:{now.minute:02d}"))
            else:
                count = sum(1 for t in tasks if t.get("enabled", True))
            label.setText(f"{day.strftime('%a')}\n{day.day}\n{count} due")

    def _refresh_jobs(self) -> None:
        lay = getattr(self, "_job_list", None)
        if lay is None:
            return
        self._clear_layout(lay)
        try:
            from core.tasks import ACTIVE, STOPPABLE
            from core.tasks import desktop
            engine = desktop.engine()
            jobs = engine.list(12) if engine else []
        except Exception:
            jobs = []
        if not jobs:
            lay.addWidget(self._label("No background jobs running."))
            return
        for job in jobs:
            frame, row = self._row(job.get("title", "Task"),
                                   f"{job.get('status', '')} · "
                                   f"{int(job.get('used', {}).get('seconds', 0)) // 60} min")
            status = str(job.get("status") or "")
            if status in ACTIVE:
                row.addWidget(self._button(
                    "PAUSE", lambda _checked=False, j=job: self._control_job(j, "pause")))
            if status == "paused":
                row.addWidget(self._button(
                    "RESUME", lambda _checked=False, j=job: self._control_job(j, "resume")))
            if status in STOPPABLE:
                row.addWidget(self._button(
                    "FINISH", lambda _checked=False, j=job: self._control_job(j, "finish")))
                row.addWidget(self._button(
                    "CANCEL", lambda _checked=False, j=job: self._control_job(j, "cancel")))
            row.addWidget(self._button("OPEN", lambda _checked=False, j=job: self._open_job(j)))
            lay.addWidget(frame)

    def _control_job(self, job: dict, action: str) -> None:
        """A direct human click holds, releases or stops one background task.

        The engine's stop is cooperative: a running task ends at the next
        model/tool boundary. This slot runs on the Qt thread and only calls
        plain task-engine methods — no model, process kill or new widget.
        """
        def note(text: str) -> None:
            try:
                self._win._log.append_log(text)
            except Exception:
                pass

        tid = str(job.get("id") or "")
        ok = False
        try:
            from core.tasks import desktop
            engine = desktop.engine()
            if engine is not None and tid:
                if action == "pause":
                    ok = engine.pause(tid)
                elif action == "resume":
                    ok = engine.resume(tid)
                elif action == "finish":
                    ok = engine.cancel(tid, finish=True)
                elif action == "cancel":
                    ok = engine.cancel(tid)
            if ok:
                note(f"SYS: Background task {action} — {tid[:8]}")
        except Exception as e:
            note(f"SYS: Could not {action} background task: {e}")
        # Defer the rebuild: deleting the clicked button inside its own slot
        # can crash Qt. The next event-loop turn is soon enough on this thread.
        QTimer.singleShot(0, self._refresh_jobs)

    def _open_job(self, job: dict) -> None:
        try:
            self._win._open_task(job.get("id", ""))
        except Exception:
            pass

    def _refresh_artifacts(self, state: dict | None = None) -> None:
        lay = getattr(self, "_artifact_list", None)
        if lay is None:
            return
        self._clear_layout(lay)
        items = (state or {}).get("artifacts") or _store().artifacts()
        if not items:
            lay.addWidget(self._label("No reports or downloads yet."))
            return
        for art in items:
            path = str(art.get("path") or "")
            frame, row = self._row(art.get("title", "Research result"),
                                   f"{art.get('kind', '')} · {path[:120]}")
            row.addWidget(self._button("OPEN", lambda _checked=False, p=path: QDesktopServices.openUrl(QUrl.fromLocalFile(p))))
            row.addWidget(self._button("✕", lambda _checked=False, a=art: self._delete_artifact(a)))
            lay.addWidget(frame)

    def _delete_artifact(self, art: dict) -> None:
        try:
            _store().delete_artifact(art["id"])
        except Exception:
            pass
        self._refresh_artifacts()

    def _refresh_work(self, state: dict | None = None) -> None:
        lay = getattr(self, "_work_list", None)
        if lay is None:
            return
        self._clear_layout(lay)
        items = (state or {}).get("work_log")
        if items is None:
            try:
                items = _store().work_log()
            except Exception:
                items = []
        if not items:
            lay.addWidget(self._label("No work recorded yet."))
            return
        for item in items[:60]:
            steps = item.get("steps") or []
            detail = " ".join(str(item.get("detail") or "").split())[:120]
            if steps:
                detail += " · " + " → ".join(str(s)[:60] for s in steps[:3])
            if item.get("result"):
                detail += " · " + " ".join(str(item["result"]).split())[:160]
            frame, row = self._row(
                f"{item.get('title', 'Task')} · {item.get('status', 'done')}", detail)
            row.addWidget(self._button("OPEN", lambda _checked=False, i=item: self._open_work(i)))
            lay.addWidget(frame)

    def _open_work(self, item: dict) -> None:
        lines = [f"{item.get('title', 'Task')} — {item.get('status', 'done')}"]
        if item.get("detail"):
            lines.append(str(item["detail"]))
        for step in item.get("steps") or []:
            lines.append("· " + str(step))
        if item.get("result"):
            lines.append("Result: " + str(item["result"]))
        try:
            self._win._show_content("WORK LOG", "\n".join(lines)[:4000])
        except Exception:
            pass

    def _clear_work(self) -> None:
        try:
            _store().clear_work_log()
        except Exception as e:
            self._win._log.append_log(f"SYS: Work log not cleared — {e}")
        self._refresh_work()

    def _refresh_chats(self, state: dict | None = None) -> None:
        lay = getattr(self, "_chat_list", None)
        if lay is None:
            return
        self._clear_layout(lay)
        items = (state or {}).get("sessions") or _store().sessions()
        if not items:
            lay.addWidget(self._label("No saved chats."))
            return
        for session in items:
            frame, row = self._row(session.get("title", "Conversation"),
                                   session.get("preview", "")[:160])
            row.addWidget(self._button("✕", lambda _checked=False, s=session: self._delete_chat(s)))
            lay.addWidget(frame)

    def _delete_chat(self, session: dict) -> None:
        try:
            _store().delete_session(session["id"])
        except Exception:
            pass
        self._refresh_chats()

    def _import_summaries(self) -> None:
        try:
            count = _store().import_summaries()
            self._win._log.append_log(f"SYS: Imported {count} old chat summaries.")
        except Exception as e:
            self._win._log.append_log(f"SYS: Import failed — {e}")
        self._refresh_chats()

    def _refresh_gestures(self, state: dict | None = None) -> None:
        status = (state or {}).get("gestures") or _store().gesture_status()
        label = getattr(self, "_gesture_state", None)
        if label is not None:
            scene = (state or {}).get("gesture_scene") or _store().gesture_scene()
            objects = len(scene.get("cards") or []) if isinstance(scene, dict) else 0
            label.setText(
                f"Camera: {status.get('camera', 'off')} · "
                f"Proximity: {status.get('proximity', 'off')} · "
                f"Last: {status.get('last', 'none')} · "
                f"{status.get('count', 0)} recognised · {objects} scene objects"
            )

    def _load_settings(self) -> None:
        try:
            settings = _store().settings()
        except Exception:
            return
        self._g_camera.setChecked(bool(settings.get("gesture_camera", True)))
        self._g_proximity.setChecked(bool(settings.get("gesture_proximity", True)))
        self._g_voice.setChecked(bool(settings.get("gesture_voice_feedback", True)))
        self._g_sens.setValue(int(float(settings.get("gesture_sensitivity", 0.5)) * 100))
        for gesture, combo in self._gesture_map.items():
            action = settings.get("gesture_actions", {}).get(gesture, "none")
            if action in ACTIONS:
                combo.setCurrentText(action)
        try:
            from memory.config_manager import get_assistant_name
            self._set_name.setText(str(get_assistant_name()))
        except Exception:
            pass

    # ── settings shortcuts into the existing window ──────────────────────────
    def _open_customize(self): self._win._open_customize()
    def _open_providers(self): self._win._open_providers()
    def _open_setup(self): self._win._show_setup()
    def _open_remote(self): self._win._open_remote()
    def _open_devices(self): self._win._open_devices()
    def _open_plugin_settings(self): self._win._open_plugin_settings()
    def _open_audio(self): self._win._open_audio_devices()
    def _toggle_brief(self): self._win._toggle_brief()
    def _toggle_wake(self): self._win._toggle_wake_word()
    def _toggle_ptt(self): self._win._toggle_ptt()
    def _toggle_autostart(self): self._win._toggle_autostart()
    def _make_shortcut(self): self._win._create_desktop_shortcut()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._load_settings()
        self._tick()

    def show_page(self, page: str = "") -> None:
        for index, (key, _label) in enumerate(PAGES):
            if key == page:
                self._stack.setCurrentIndex(index)
                break
        self.show()
        self.raise_()
