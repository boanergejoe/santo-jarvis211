"""Headless Telegram control gateway for S.A.N.T.O.

Nothing in this package imports PyQt6, sounddevice, pyautogui or any other
widget/audio/desktop-automation library. The desktop app in ``main.py`` stays
untouched; this is a separate entry point: ``python -m gateway``.

Phase 1 is deliberately narrow: allow-listed text questions, a few read-only
checks, and a headless long-task queue. Phase 2 adds the inline Yes/No approval
layer (``gateway.approval``, built on ``core.confirm``) but connects no real
outbound tool to it yet. Outbound messages and calls stay unavailable.
"""
