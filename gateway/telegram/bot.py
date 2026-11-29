"""python-telegram-bot polling gateway, with a strict sender allow-list.

The bot never exposes a public URL. Unknown senders are logged and ignored
without a reply. All replies are short, wrapped and prefixed with an AI
disclosure so they read well on a phone and on a desktop Telegram client.

Phase 2 adds inline Yes/No approval through ``core.confirm``. A tap by the
requesting allow-listed user is the only thing that can release a gated
action; a text message, a forwarded message or the model itself never can.
No real outbound tool is enabled in this phase — only a dry run.
"""
from __future__ import annotations

import asyncio

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from gateway import contacts
from gateway.approval import TelegramApprovals
from gateway.assistant.bridge import answer
from gateway.assistant.tasks import GatewayTasks
from gateway.audit import AuditLog
from gateway.config import GatewayConfig
from gateway.formatting import AI_PREFIX, chunks

_START = """Private S.A.N.T.O gateway online.

I am an AI assistant, not a person. This bot answers text questions and can run
read-only checks: local time, battery, system status and a name-only listing of
one approved folder.

Outbound messages and calls are not enabled. An inline Yes/No approval layer
now exists, but only its safe dry-run test is available so far.

Allowed senders only. Everyone else is logged and ignored.
"""


class GatewayBot:
    def __init__(self, config: GatewayConfig, tasks: GatewayTasks | None = None,
                 audit: AuditLog | None = None):
        self.config = config
        self.audit = audit or AuditLog(config.audit_log)
        self.tasks = tasks or GatewayTasks(notify=self._task_notify)
        self.loop: asyncio.AbstractEventLoop | None = None

        async def post_init(application: Application) -> None:
            self.loop = asyncio.get_running_loop()

        self.application: Application = (
            ApplicationBuilder()
            .token(config.token)
            .post_init(post_init)
            .build()
        )
        self.approvals = TelegramApprovals(
            self.audit,
            show=self._approval_show,
            report=self._approval_report,
            ready=self._approval_ready,
            log=self._approval_log,
        )
        self.application.add_handler(CommandHandler("start", self.cmd_start))
        self.application.add_handler(CommandHandler("status", self.cmd_status))
        self.application.add_handler(CommandHandler("stop", self.cmd_stop))
        self.application.add_handler(CommandHandler("approvaltest", self.cmd_approvaltest))
        self.application.add_handler(CommandHandler("contacts", self.cmd_contacts))
        self.application.add_handler(
            CallbackQueryHandler(self.on_callback, pattern=r"^[yn]:")
        )
        self.application.add_handler(
            MessageHandler(filters.TEXT & ~filters.COMMAND, self.on_text)
        )
        self.application.add_error_handler(self.on_error)

    # ── shared helpers ────────────────────────────────────────────────────────
    async def _send(self, chat_id: int, body: str) -> None:
        for part in chunks(str(body or "")):
            await self.application.bot.send_message(
                chat_id=chat_id,
                text=AI_PREFIX + part,
                disable_web_page_preview=True,
            )

    def _schedule(self, coro) -> None:
        """Hand work from a confirmation worker thread to the polling loop."""
        loop = self.loop
        if loop is None or loop.is_closed():
            coro.close()
            return
        try:
            asyncio.run_coroutine_threadsafe(coro, loop)
        except RuntimeError:
            coro.close()

    async def _allowed(self, update: Update, command: str) -> bool:
        user = update.effective_user
        uid = user.id if user else None
        if self.config.is_allowed(uid):
            self.audit.record("accepted", sender=uid, command=command, result="allowed")
            return True
        self.audit.record("ignored", sender=uid, command=command, result="not allow-listed")
        return False

    async def _sweep_expired(self) -> None:
        stale = await asyncio.to_thread(self.approvals.expire_stale)
        if stale:
            await self._close_prompts(stale, "This approval expired. Nothing was done.")

    async def _close_prompts(self, entries, reason: str) -> None:
        """Retract buttons on prompts closed without a Yes/No tap."""
        for entry in entries or []:
            chat_id = entry.get("chat_id")
            message_id = entry.get("message_id")
            if chat_id is None or message_id is None:
                continue
            body = chunks(f"{reason}\n{entry.get('title') or 'Approval'}")[0]
            try:
                await self.application.bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=message_id,
                    text=AI_PREFIX + body,
                    reply_markup=None,
                    disable_web_page_preview=True,
                )
            except Exception:
                pass

    # ── approval callbacks used from worker threads ──────────────────────────
    def _approval_ready(self) -> bool:
        return self.loop is not None and not self.loop.is_closed()

    def _approval_show(self, chat_id, token, title, detail) -> None:
        async def send() -> None:
            keyboard = InlineKeyboardMarkup([[
                InlineKeyboardButton("Yes", callback_data="y:" + token),
                InlineKeyboardButton("No", callback_data="n:" + token),
            ]])
            body = chunks(f"Approval needed.\n\n{title}\n\n{detail}")[0]
            try:
                message = await self.application.bot.send_message(
                    chat_id=chat_id,
                    text=AI_PREFIX + body,
                    reply_markup=keyboard,
                    disable_web_page_preview=True,
                )
                self.approvals.set_message(token, message.message_id)
            except Exception as exc:
                self.audit.record("approval_send_error", token=str(token)[:8],
                                  result=f"{type(exc).__name__}: {exc}")

        self._schedule(send())

    def _approval_report(self, chat_id, text) -> None:
        self._schedule(self._send(chat_id, text))

    def _approval_log(self, text) -> None:
        self.audit.record("approval_gate_log", detail=str(text or "")[:200])

    # ── commands ──────────────────────────────────────────────────────────────
    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self._allowed(update, "/start"):
            return
        await self._send(update.effective_chat.id, _START)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self._allowed(update, "/status"):
            return
        body = (
            "Gateway: online\n"
            f"Allowed Telegram users: {self.config.allowed_count}\n"
            f"Active long tasks: {self.tasks.active_count()}\n"
            f"Waiting approvals: {self.approvals.pending_count()}\n"
            "Read-only tools: time, battery, system status, list approved folder\n"
            "Contacts: names via /contacts; detail needs Yes/No approval\n"
            "Outbound tools: not enabled; approval layer is dry-run only"
        )
        await self._send(update.effective_chat.id, body)

    async def cmd_stop(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self._allowed(update, "/stop"):
            return
        stopped = await asyncio.to_thread(self.tasks.stop_all)
        cancelled = await asyncio.to_thread(self.approvals.cancel_all)
        lines = []
        if stopped:
            lines.append(f"Cancelled {len(stopped)} task(s):")
            for task in stopped[:10]:
                lines.append(f"- {task.get('id')}: {task.get('title') or 'untitled'}")
            if len(stopped) > 10:
                lines.append(f"… and {len(stopped) - 10} more")
        if cancelled:
            lines.append(f"Denied {len(cancelled)} waiting approval(s)")
            await self._close_prompts(cancelled, "Cancelled by /stop. Nothing was done.")
        body = "\n".join(lines) if lines else "No current or queued tasks to cancel."
        await self._send(update.effective_chat.id, body)

    async def cmd_approvaltest(self, update: Update,
                               context: ContextTypes.DEFAULT_TYPE) -> None:
        """Exercise the Yes/No layer with an action that has no side effects."""
        if not await self._allowed(update, "/approvaltest"):
            return
        await self._sweep_expired()
        chat_id = update.effective_chat.id
        user_id = update.effective_user.id

        def dry_run() -> str:
            self.audit.record(
                "dry_run_outbound", sender=user_id,
                result="no message sent, no call placed, nothing written",
            )
            return "Dry run only. No message was sent and no call was placed."

        token, status = await asyncio.to_thread(
            self.approvals.request,
            chat_id, user_id,
            "Test the Yes/No approval?",
            "DEMO ONLY. Approving this sends no message, places no call and "
            "changes no file. It checks that a human tap is required.",
            dry_run,
        )
        if not token:
            await self._send(chat_id, status)

    async def cmd_contacts(self, update: Update,
                           context: ContextTypes.DEFAULT_TYPE) -> None:
        """Show saved keys only — never a phone number or username."""
        if not await self._allowed(update, "/contacts"):
            return
        chat_id = update.effective_chat.id
        store = contacts.ContactStore()
        try:
            names = await asyncio.to_thread(store.names)
        except contacts.ContactsError as exc:
            await self._send(chat_id, str(exc))
            return
        if names:
            shown = names[:40]
            body = "Saved contacts (names only):\n" + "\n".join(
                f"- {name}" for name in shown
            )
            if len(names) > len(shown):
                body += f"\n… and {len(names) - len(shown)} more"
        else:
            body = "No contacts are saved on this computer."
        await self._send(chat_id, body)
        self.audit.record("contacts_listed", sender=update.effective_user.id,
                          count=len(names), result="names only")

    async def _gated_contact_lookup(self, chat_id: int, user_id: int,
                                    key: str) -> None:
        store = contacts.ContactStore()
        try:
            exists = await asyncio.to_thread(store.has, key)
        except contacts.ContactsError as exc:
            await self._send(chat_id, str(exc))
            return
        if not exists:
            await self._send(chat_id, f"No contact named '{key}' is saved.")
            return

        def reveal() -> str:
            return store.detail(key)

        token, status = await asyncio.to_thread(
            self.approvals.request,
            chat_id, user_id,
            f"Reveal contact: {key}?",
            "Only you will see the saved detail. Nothing is sent to anyone.",
            reveal,
            True,  # sensitive_result: audit keeps a placeholder, not the value
        )
        if not token:
            await self._send(chat_id, status)
            return
        self.audit.record("contact_lookup_requested", sender=user_id,
                          key=key, result="waiting for approval")

    # ── ordinary messages ────────────────────────────────────────────────────
    async def on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self._allowed(update, "text"):
            return
        await self._sweep_expired()
        question = (update.message.text or "").strip()
        if not question:
            return
        chat_id = update.effective_chat.id

        from gateway import tools

        key = contacts.lookup_key(question)
        if key:
            await self._gated_contact_lookup(chat_id, update.effective_user.id, key)
            return

        if tools.needs_phase2(question):
            parts = await asyncio.to_thread(answer, question, self.config)
            for part in parts:
                await self._send(chat_id, part)
            self.audit.record("blocked", sender=update.effective_user.id,
                              command="text", result="outbound tool not enabled")
            return

        if tools.is_long(question):
            task = await asyncio.to_thread(self.tasks.start, question, chat_id)
            await self._send(chat_id, "Working on it. I will send the result here.\n"
                                      f"Task: {task.get('id')}")
            self.audit.record("task_started", sender=update.effective_user.id,
                              command="text", result=task.get("id") or "started")
            return

        parts = await asyncio.to_thread(answer, question, self.config)
        for part in parts:
            await self._send(chat_id, part)
        self.audit.record("question", sender=update.effective_user.id,
                          command="text", result="answered",
                          question=question[:180])

    # ── inline Yes/No callbacks ──────────────────────────────────────────────
    async def on_callback(self, update: Update,
                          context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        user = query.from_user
        uid = user.id if user else None
        if not self.config.is_allowed(uid):
            self.audit.record("ignored", sender=uid, command="callback",
                              result="not allow-listed")
            await query.answer()
            return

        # Resolve first so an expired tap still reports "expired" with its
        # title; the sweep then retracts any other stale prompts.
        outcome = await asyncio.to_thread(
            self.approvals.handle_callback, uid, query.data or ""
        )
        await self._sweep_expired()
        if outcome is None:
            await query.answer()
            return

        state = outcome["state"]
        titles = {
            "approved": "Yes recorded — working on it.",
            "denied": "No recorded — nothing was done.",
            "expired": "That approval expired. Nothing was done.",
            "unknown": "That approval is no longer active.",
            "wrong_user": "That approval belongs to a different user.",
        }
        await query.answer("Recorded" if state in ("approved", "denied") else "Not active")
        body = chunks(f"{titles.get(state, 'Not active.')}\n{outcome['title']}")[0]
        try:
            await query.edit_message_text(
                text=AI_PREFIX + body,
                reply_markup=None,
                disable_web_page_preview=True,
            )
        except Exception:
            pass

    # ── task notifications from worker threads ───────────────────────────────
    def _task_notify(self, event: str, task: dict, text: str) -> None:
        chat_id = (task or {}).get("telegram_chat_id")
        if chat_id is None or event not in ("done", "failed", "cancelled"):
            return
        if event == "done":
            body = f"Task {task.get('id')} finished.\n{text or 'No written result.'}"
        elif event == "failed":
            body = f"Task {task.get('id')} failed.\n{text or 'No reason given.'}"
        else:
            body = f"Task {task.get('id')} was cancelled."
        self.audit.record("task_" + event, sender=chat_id,
                          command="background", result=text or event)
        self._schedule(self._send(int(chat_id), body))

    # ── errors and lifecycle ─────────────────────────────────────────────────
    async def on_error(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        error = getattr(context, "error", None)
        self.audit.record("error", sender=update.effective_user.id if update else None,
                          command="telegram", result=f"{type(error).__name__}: {error}")

    def run(self) -> None:
        try:
            self.application.run_polling(
                allowed_updates=["message", "callback_query"],
                drop_pending_updates=True,
            )
        finally:
            try:
                self.approvals.cancel_all()
            except Exception:
                pass
            self.tasks.shutdown()
