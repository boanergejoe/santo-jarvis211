"""Inline Yes/No approval layer for the Telegram gateway.

This reuses ``core.confirm`` — the same gate the desktop app uses — so a
one-shot key, a wrong-key rejection, expiry and cooperative execution behave
identically in both front ends. The model never sees the token and cannot
approve its own action: only a tap by the requesting allow-listed Telegram
user calls ``resolve()`` with that token.

Phase 2 registers NO real outbound tool. The only action gated in this phase
is a dry run that records what would have happened; it sends no message and
places no call. Real messaging/calling tools stay behind later phases.

No Qt, audio or desktop automation is imported here. All Telegram work is
handed to the bot through the small ``show``/``hide``/``report`` callbacks so
this module stays pure and testable off-line.
"""
from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass

from core import confirm

TOKEN_PREFIX = "ap_"


@dataclass
class _Entry:
    token: str
    chat_id: int
    user_id: int
    title: str
    detail: str
    at: float
    message_id: int | None = None
    sensitive: bool = False


class TelegramApprovals:
    """Bridge ``core.confirm`` to Telegram inline buttons.

    ``show(chat_id, token, title, detail)``
        Called on a worker thread; the bot schedules the Telegram send.
    ``hide(chat_id, message_id, token)``
        Called when a prompt is resolved; the bot may retract the buttons.
    ``report(chat_id, text)``
        Called with the result of an approved action.
    ``ready()``
        Fail-closed guard: refuse to issue a prompt before the bot is running.
    """

    def __init__(self, audit, show=None, hide=None, report=None,
                 ready=None, log=None):
        self.audit = audit
        self._show_cb = show or (lambda *_a: None)
        self._hide_cb = hide or (lambda *_a: None)
        self._report_cb = report or (lambda *_a: None)
        self._ready_cb = ready or (lambda: True)
        self._log_cb = log or (lambda *_a: None)
        self._lock = threading.RLock()
        self._pending: dict[str, _Entry] = {}
        self._local = threading.local()
        # This process is headless; binding the module-level gate here is safe.
        # gateway is started as its own process, never inside main.py.
        confirm.bind(self._confirm_show, self._confirm_hide, self._confirm_log)

    # ── public API ────────────────────────────────────────────────────────────
    def request(self, chat_id, user_id, title, detail, run,
                sensitive_result: bool = False) -> tuple[str, str]:
        """Park ``run`` behind an inline Yes/No prompt. Returns (token, status).

        An empty token means no prompt was issued; ``status`` explains why.
        ``run`` is called only after an allow-listed user taps Yes. Set
        ``sensitive_result`` when the result is private data: it is still sent
        to the requester, but the audit log records a placeholder instead.
        """
        if not self._ready_cb():
            return "", "The gateway is not ready to ask for approval. Nothing was done."
        if confirm.pending_title():
            return "", "An approval is already waiting. Answer it first."

        token = TOKEN_PREFIX + secrets.token_urlsafe(12)
        entry = _Entry(
            token=token,
            chat_id=int(chat_id),
            user_id=int(user_id),
            title=str(title or "")[:120],
            detail=str(detail or "")[:400],
            at=time.monotonic(),
            sensitive=bool(sensitive_result),
        )
        with self._lock:
            self._pending[token] = entry
        self._local.token = token  # _confirm_show runs synchronously below

        def execute():
            # Capture the chat now: resolve() removes the registry entry before
            # the worker thread starts, so the report must not look it up again.
            self._execute(token, run, entry.chat_id, entry.sensitive)

        status = confirm.request(token, entry.title, entry.detail, execute)
        if "interface is not available" in status or "Could not ask" in status:
            with self._lock:
                self._pending.pop(token, None)
            return "", status

        self.audit.record(
            "approval_requested", token=self._short(token),
            chat=entry.chat_id, sender=entry.user_id,
            title=entry.title, result="waiting",
        )
        return token, status

    def handle_callback(self, user_id, data) -> dict | None:
        """Resolve a Yes/No tap. Returns an outcome for the bot to display."""
        value = str(data or "")
        if not value.startswith(("y:", "n:")):
            return None
        accepted = value[0] == "y"
        token = value[2:]

        with self._lock:
            entry = self._pending.get(token)

        base = {
            "token": token,
            "title": entry.title if entry else "",
            "chat_id": entry.chat_id if entry else None,
            "message_id": entry.message_id if entry else None,
        }
        if entry is None:
            return {**base, "state": "unknown"}

        if time.monotonic() - entry.at > confirm.TIMEOUT_SECONDS:
            with self._lock:
                self._pending.pop(token, None)
            self._local.token = token
            confirm.resolve(False, key=token)  # clear the core gate too
            self.audit.record("approval_expired", token=self._short(token),
                              title=entry.title, result="not run")
            return {**base, "state": "expired"}

        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            uid = -1
        if uid != entry.user_id:
            # A different allow-listed user must not approve someone else's
            # prompt. /stop from any allowed user can still cancel everything.
            return {**base, "state": "wrong_user"}

        self._local.token = token  # _confirm_hide runs inside resolve()
        confirm.resolve(accepted, key=token)
        state = "approved" if accepted else "denied"
        self.audit.record(
            "approval_" + state, token=self._short(token),
            sender=uid, title=entry.title, result=state,
        )
        return {**base, "state": state}

    def set_message(self, token: str, message_id) -> None:
        """Record the message id once Telegram confirms the prompt was sent."""
        with self._lock:
            entry = self._pending.get(str(token or ""))
            if entry is not None:
                entry.message_id = message_id

    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    def cancel_all(self) -> list[dict]:
        """Deny every waiting prompt. Used by /stop."""
        with self._lock:
            tokens = list(self._pending)
        stopped: list[dict] = []
        for token in tokens:
            with self._lock:
                entry = self._pending.get(token)
            if entry is None:
                continue
            self._local.token = token
            confirm.resolve(False, key=token)
            stopped.append({
                "token": token, "title": entry.title,
                "chat_id": entry.chat_id, "message_id": entry.message_id,
            })
        if stopped:
            self.audit.record("approval_cancelled", count=len(stopped),
                              result="all waiting prompts denied")
        return stopped

    def expire_stale(self) -> list[dict]:
        """Drop prompts older than the gate timeout; bot retracts their buttons."""
        now = time.monotonic()
        stale: list[_Entry] = []
        with self._lock:
            for token, entry in list(self._pending.items()):
                if now - entry.at > confirm.TIMEOUT_SECONDS:
                    self._pending.pop(token, None)
                    stale.append(entry)
        for entry in stale:
            self._local.token = entry.token
            confirm.resolve(False, key=entry.token)
            self.audit.record("approval_expired", token=self._short(entry.token),
                              title=entry.title, result="not run")
        return [{
            "token": e.token, "title": e.title,
            "chat_id": e.chat_id, "message_id": e.message_id,
        } for e in stale]

    # ── core.confirm callbacks ───────────────────────────────────────────────
    def _confirm_show(self, title, detail, key=None) -> None:
        token = str(key or "")
        with self._lock:
            entry = self._pending.get(token)
        if entry is None:
            return
        try:
            self._show_cb(entry.chat_id, token, entry.title, entry.detail)
        except Exception as exc:
            self.audit.record("approval_show_error", token=self._short(token),
                              result=f"{type(exc).__name__}: {exc}")

    def _confirm_hide(self) -> None:
        token = getattr(self._local, "token", None)
        if not token:
            return
        with self._lock:
            entry = self._pending.pop(token, None)
        if entry is None:
            return
        try:
            self._hide_cb(entry.chat_id, entry.message_id, token)
        except Exception:
            pass

    def _confirm_log(self, text) -> None:
        self._log_cb(text)
        self.audit.record("approval_gate", detail=str(text or "")[:200])

    def _execute(self, token: str, run, chat_id: int, sensitive: bool = False) -> None:
        try:
            result = str(run() or "Done.")[:400]
        except Exception as exc:
            result = f"Action failed: {type(exc).__name__}: {str(exc)[:120]}"
        self.audit.record("approval_executed", token=self._short(token),
                          result="[private detail withheld]" if sensitive else result)
        try:
            self._report_cb(chat_id, f"Approved action finished.\n{result}")
        except Exception:
            pass

    @staticmethod
    def _short(token: str) -> str:
        return str(token or "")[:8] + "…"
