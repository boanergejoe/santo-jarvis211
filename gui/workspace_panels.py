"""gui/workspace_panels.py — content for the two workspace floating panels.

APP LAUNCHER
    A stored list of applications the user chose. A click launches the program
    with ``QProcess.startDetached`` — the click itself is the explicit approval,
    no shell is involved, and nothing is launched in the background by a model.

FILE EXPLORER
    A read-only Qt file view rooted at a folder the user picks. It can open a
    selected item with the operating system's default application and copy its
    path. It never writes, renames or deletes a file.

Both widgets are Qt-thread only. They exchange information with the rest of the
app through pyqtSignal, never by calling a worker-thread object directly.
"""
from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

from PyQt6.QtCore import QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFileSystemModel
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QListWidget, QMessageBox,
    QPushButton, QTreeView, QVBoxLayout, QWidget,
)

from gui.style import btn_css, hud_font
from gui.theme import C
from memory import config_manager


def _default_apps() -> list[dict]:
    """A small, honest starting list. Everything in it must already exist."""
    system = platform.system()
    candidates: list[tuple[str, str]] = []
    if system == "Windows":
        candidates = [("Notepad", "notepad.exe"), ("Calculator", "calc.exe"),
                      ("File Explorer", "explorer.exe")]
    elif system == "Darwin":
        candidates = [("TextEdit", "/System/Applications/TextEdit.app"),
                      ("Calculator", "/System/Applications/Calculator.app")]
    else:
        for exe, label in (("xdg-open", "Open with default app"),
                           ("gnome-terminal", "Terminal"),
                           ("xterm", "Terminal")):
            found = shutil.which(exe)
            if found:
                candidates.append((label, found))
    return [{"name": n, "command": c} for n, c in candidates
            if system == "Windows" or Path(c).exists() or shutil.which(c)]


class AppLauncherPanel(QWidget):
    """A user-owned list of applications, launched one click at a time."""

    launched = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {C.PANEL}; color: {C.TEXT};")
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(6)

        hint = QLabel("Apps you added. A click launches the program directly — "
                      "no shell, no background launches.", self)
        hint.setWordWrap(True)
        hint.setFont(hud_font(9))
        hint.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        root.addWidget(hint)

        self._list = QListWidget(self)
        self._list.setStyleSheet(
            f"QListWidget {{ background: {C.PANEL2}; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER}; }}")
        self._list.itemDoubleClicked.connect(lambda _: self.launch_selected())
        root.addWidget(self._list, stretch=1)

        row = QHBoxLayout()
        self._launch_btn = QPushButton("Launch", self)
        self._launch_btn.setStyleSheet(btn_css("primary", align="center"))
        self._launch_btn.clicked.connect(self.launch_selected)
        self._add_btn = QPushButton("Add app…", self)
        self._add_btn.setStyleSheet(btn_css("dim", align="center"))
        self._add_btn.clicked.connect(self.add_app)
        self._remove_btn = QPushButton("Remove", self)
        self._remove_btn.setStyleSheet(btn_css("dim", align="center"))
        self._remove_btn.clicked.connect(self.remove_app)
        for btn in (self._launch_btn, self._add_btn, self._remove_btn):
            row.addWidget(btn)
        root.addLayout(row)

        stored = config_manager.get_launcher_apps()
        self._apps = stored if stored else _default_apps()
        self._refresh()

    def _refresh(self) -> None:
        self._list.clear()
        for app in self._apps:
            self._list.addItem(f"{app['name']}   ·   {app['command']}")

    def snapshot(self) -> list[dict]:
        return [dict(a) for a in self._apps]

    def launch_selected(self) -> bool:
        row = self._list.currentRow()
        if row < 0 or row >= len(self._apps):
            self.failed.emit("Select an app first.")
            return False
        app = self._apps[row]
        command = str(app.get("command") or "")
        try:
            from PyQt6.QtCore import QProcess
            result = QProcess.startDetached(command)
            ok = result[0] if isinstance(result, tuple) else result
            if not ok:
                self.failed.emit(f"Could not launch {app.get('name', command)}.")
                return False
            self.launched.emit(f"Launched {app.get('name', command)}.")
            return True
        except Exception as e:
            self.failed.emit(f"Could not launch {app.get('name', command)}: {e}")
            return False

    def add_app(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose an application",
            str(Path.home()), "Executables (*.exe *.app *)")
        if not path:
            return
        name = Path(path).stem[:80] or Path(path).name[:80]
        if any(a.get("command") == path for a in self._apps):
            self.failed.emit("That app is already in the launcher.")
            return
        self._apps.append({"name": name, "command": path})
        config_manager.save_launcher_apps(self._apps)
        self._refresh()
        self.launched.emit(f"Added {name} to the launcher.")

    def remove_app(self) -> None:
        row = self._list.currentRow()
        if row < 0 or row >= len(self._apps):
            return
        name = self._apps[row].get("name", "this app")
        answer = QMessageBox.question(
            self, "Remove app", f"Remove {name} from the launcher?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._apps.pop(row)
        config_manager.save_launcher_apps(self._apps)
        self._refresh()


class FileExplorerPanel(QWidget):
    """Read-only file browsing with explicit open/copy actions."""

    opened = pyqtSignal(str)
    copied = pyqtSignal(str)

    def __init__(self, root: str = "", parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"background: {C.PANEL}; color: {C.TEXT};")
        root_path = str(root or Path.home())
        if not Path(root_path).is_dir():
            root_path = str(Path.home())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(6)

        self._root_label = QLabel(f"ROOT  {root_path}", self)
        self._root_label.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._root_label.setFont(hud_font(9))
        self._root_label.setWordWrap(True)
        layout.addWidget(self._root_label)

        self._model = QFileSystemModel(self)
        self._model.setReadOnly(True)
        self._root = self._model.setRootPath(root_path)

        self._view = QTreeView(self)
        self._view.setModel(self._model)
        self._view.setRootIndex(self._root)
        self._view.setAlternatingRowColors(False)
        self._view.setStyleSheet(
            f"QTreeView {{ background: {C.PANEL2}; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER}; }}")
        self._view.doubleClicked.connect(lambda _: self.open_selected())
        layout.addWidget(self._view, stretch=1)

        row = QHBoxLayout()
        for label, slot in (("Home", self.go_home),
                            ("Choose folder…", self.choose_folder),
                            ("Open", self.open_selected),
                            ("Copy path", self.copy_path)):
            btn = QPushButton(label, self)
            btn.setStyleSheet(btn_css("dim", align="center"))
            btn.clicked.connect(slot)
            row.addWidget(btn)
        layout.addLayout(row)

    def selected_path(self) -> str:
        try:
            return str(self._model.filePath(self._view.currentIndex()) or "")
        except Exception:
            return ""

    def snapshot(self) -> dict:
        return {"root": self._model.rootPath(), "selected": self.selected_path()}

    def set_root(self, path: str) -> None:
        path = str(path or "")
        if not Path(path).is_dir():
            return
        self._root = self._model.setRootPath(path)
        self._view.setRootIndex(self._root)
        self._root_label.setText(f"ROOT  {path}")

    def go_home(self) -> None:
        self.set_root(str(Path.home()))

    def choose_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder",
                                                self._model.rootPath())
        if path:
            self.set_root(path)

    def open_selected(self) -> bool:
        path = self.selected_path()
        if not path or not os.path.exists(path):
            return False
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception:
            return False
        self.opened.emit(path)
        return True

    def copy_path(self) -> bool:
        path = self.selected_path()
        if not path:
            return False
        try:
            QApplication.clipboard().setText(path)
        except Exception:
            return False
        self.copied.emit(path)
        return True
