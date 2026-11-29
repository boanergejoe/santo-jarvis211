"""Shared panel routing for tool plugins.

Plugins run on worker threads and must never touch Qt directly. ``JarvisUI``
exposes two thread-safe ways to lay a structured result on screen:
``show_review`` (the panel below the HUD) and ``show_triage`` (the floating
Arc Reactor Bubble). A plugin asks for whichever the running app provides, so
the same file works in the desktop app, in tests and on the phone dashboard.
"""
from __future__ import annotations


def show_triage(player, title, summary, findings, unclear=None) -> None:
    """Put a triage card on the Arc Bubble, or fall back to the HUD panel.

    Never raises: a panel failing is a cosmetic problem and must not turn a
    completed tool run into an error the assistant then has to explain.
    """
    if player is None:
        return
    show = getattr(player, "show_triage", None)
    if callable(show):
        try:
            show(title, summary, findings, unclear)
            return
        except Exception as exc:
            print(f"[presentation] triage panel failed: {exc}")
    show = getattr(player, "show_review", None)
    if callable(show):
        try:
            show(title, summary, findings, unclear)
        except Exception as exc:
            print(f"[presentation] review panel failed: {exc}")
