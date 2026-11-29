"""Verified WhatsApp transport lookup — no blind desktop typing.

This helper exists because a sequence of clicks and keystrokes cannot prove
which conversation received a personal message. A WhatsApp send is only allowed
through a transport that can verify the conversation and report the result.
This project ships no such driver by default: personal WhatsApp is deliberately
off-limits to blind automation, so ``get()`` returns ``None`` and the caller
reports an honest failure.

A trusted in-process component may install a verified transport with
``install_transport()``. Nothing in configuration or in a model response can do
it: there is no module-path loading, no subprocess and no Qt here.
"""
from __future__ import annotations

import threading

_NO_DRIVER = (
    "no verified WhatsApp driver is configured; S.A.N.T.O. will not type "
    "blind into a personal messaging window"
)

_lock = threading.RLock()
_transport = None


def install_transport(transport) -> None:
    """Register a verified in-process WhatsApp transport.

    The object must expose ``send_message_to(receiver, message)`` returning
    ``(sent, failure)``. Installing a driver is a code-level decision, never a
    setting or a model-supplied argument.
    """
    global _transport
    send = getattr(transport, "send_message_to", None)
    if not callable(send):
        raise ValueError("the WhatsApp transport must implement send_message_to")
    with _lock:
        _transport = transport


def clear_transport() -> None:
    """Remove a previously installed transport (used by tests and shutdown)."""
    global _transport
    with _lock:
        _transport = None


def get():
    """Return ``(transport, reason)``.

    ``transport`` is ``None`` unless trusted code has installed a verified
    driver. ``reason`` explains the refusal in words a person can act on.
    """
    with _lock:
        transport = _transport
    if transport is None or not callable(getattr(transport, "send_message_to", None)):
        return None, _NO_DRIVER
    return transport, ""
