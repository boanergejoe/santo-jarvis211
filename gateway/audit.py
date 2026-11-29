"""Credential-redacted JSONL audit log for the gateway.

Every accepted or ignored command is recorded. Values are passed through the
same redaction helpers the desktop work log uses, so a token pasted into a
message never lands in the audit file.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from core import worklog


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.path.touch(exist_ok=True)
            self.path.chmod(0o600)
        except OSError:
            # Windows ignores POSIX mode bits; the file still stays in the
            # user's home directory and never in the repository.
            pass

    def record(self, event: str, **fields) -> None:
        row = {
            "ts": round(time.time(), 3),
            "event": worklog.excerpt(event, 80),
        }
        for name, value in fields.items():
            row[worklog.excerpt(name, 60)] = worklog.excerpt(value, 400)
        try:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            # Auditing must never take the gateway down. The console still
            # shows the error through the caller's normal reply path.
            pass
