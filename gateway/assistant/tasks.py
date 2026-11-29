"""Headless long-task queue for the Telegram gateway.

Uses the project's existing TaskEngine with a private store under the user's
home directory, so it never touches the desktop app's tasks or Qt player.
Cancellation is cooperative: the running task stops at its next model/tool
boundary and queued or paused tasks are finished immediately. No process is
force-killed.
"""
from __future__ import annotations

import re
from pathlib import Path

from core.tasks.engine import ACTIVE, STOPPABLE, TaskEngine

_AGENTS_DIR = Path(__file__).resolve().parents[2] / "agents"
_LONG_RE = re.compile(
    r"\b(research|investigate|compare|draft|write a report|make a plan|"
    r"find sources|look into|summarize several)\b",
    re.I,
)


def is_long(text) -> bool:
    """Whether a text request should go to the background task engine."""
    value = " ".join(str(text or "").split())
    return bool(_LONG_RE.search(value)) or len(value) > 240


class GatewayTasks:
    def __init__(self, notify=None, root: Path | None = None, agents_dir: Path | None = None,
                 log=print):
        base = Path(root or (Path.home() / ".santo" / "gateway"))
        self.engine = TaskEngine(
            base / "tasks",
            base / "reports",
            [Path(agents_dir or _AGENTS_DIR)],
            notify=notify or (lambda *_a: None),
            max_parallel=1,
            log=log,
        )

    def start(self, text: str, chat_id: int) -> dict:
        return self.engine.start(
            text,
            agent="general",
            deliver="silent",
            origin="telegram",
            extra={"telegram_chat_id": int(chat_id)},
        )

    def active(self) -> list[dict]:
        return [t for t in self.engine.list(limit=100) if t.get("status") in ACTIVE]

    def active_count(self) -> int:
        return len(self.active())

    def cancellable(self) -> list[dict]:
        """Everything `/stop` can end: active work plus held/paused work."""
        return [t for t in self.engine.list(limit=100)
                if t.get("status") in STOPPABLE]

    def stop_all(self) -> list[dict]:
        stopped = self.cancellable()
        for task in stopped:
            self.engine.cancel(task["id"])
        return stopped

    def shutdown(self) -> None:
        self.engine.shutdown()
