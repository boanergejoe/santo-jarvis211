"""core/states.py — the explicit holographic state vocabulary.

One small, Qt-free model for what the hologram is doing. The desktop HUD, the
phone avatar and background tools all read from here so a state means the same
thing everywhere. Existing states (``SLEEPING``, ``PROCESSING``) keep working:
they are mapped to the new vocabulary rather than removed.

This is deliberately not a second orchestration engine. It describes state and
its visual/telemetry profile; the existing Qt signals and phone socket remain
the only things that deliver it to a screen.
"""
from __future__ import annotations

from dataclasses import dataclass
from threading import RLock


STATES = (
    "IDLE", "LISTENING", "THINKING", "SPEAKING",
    "RESEARCHING", "ENGINEERING", "EXECUTING", "ERROR",
)

# States kept from older releases. They are visible in old config and old call
# sites, so they normalize to a canonical profile instead of disappearing.
LEGACY = {
    "INITIALISING": "IDLE",
    "INITIALIZING": "IDLE",
    "ACTIVE": "IDLE",
    "PROCESSING": "THINKING",
    "COMPUTING": "THINKING",
    "STANDBY": "SLEEPING",
    "MUTED": "MUTED",
}


@dataclass(frozen=True)
class StateProfile:
    """The single set of facts a state gives to every renderer."""

    name: str
    color: str            # gui.palette.C attribute, e.g. "PRI"
    spin: float           # reactor/core rate multiplier
    glow: float           # 0..1 energy of the holographic core
    active: bool          # should decorative animation run at full rate
    phone: str            # lowercase state for the phone avatar/protocol
    hold_ms: int = 0      # keep this visible before returning to LISTENING


_PROFILES: dict[str, StateProfile] = {
    "IDLE":        StateProfile("IDLE", "PRI", 0.30, 0.00, False, "active"),
    "LISTENING":   StateProfile("LISTENING", "GREEN", 0.55, 0.10, True, "listening"),
    "THINKING":    StateProfile("THINKING", "ACC2", 1.40, 0.48, True, "thinking"),
    "SPEAKING":    StateProfile("SPEAKING", "ACC", 1.65, 1.00, True, "speaking"),
    "RESEARCHING": StateProfile("RESEARCHING", "TEXT_MED", 1.05, 0.35, True,
                                "researching", 2200),
    "ENGINEERING": StateProfile("ENGINEERING", "GREEN", 1.80, 0.65, True,
                                "engineering", 3000),
    "EXECUTING":   StateProfile("EXECUTING", "ACC", 2.10, 0.78, True,
                                "executing", 2600),
    "ERROR":       StateProfile("ERROR", "RED", 0.70, 0.90, True, "error", 4000),
    # Legacy/quiet states, kept so the wake gate and muted mode still work.
    "SLEEPING":    StateProfile("SLEEPING", "MUTED_C", 0.05, 0.00, False, "sleeping"),
    "OFFLINE":     StateProfile("OFFLINE", "MUTED_C", 0.00, 0.00, False, "offline"),
    "MUTED":       StateProfile("MUTED", "MUTED_C", 0.12, 0.00, False, "sleeping"),
}


def normalize_state(state) -> str:
    """Upper-case and canonicalize a state. Unknown names are passed through."""
    text = str(state or "").strip().upper()
    return LEGACY.get(text, text) or "IDLE"


def profile(state) -> StateProfile:
    """Return the profile for ``state``; unknown states behave as IDLE."""
    name = normalize_state(state)
    return _PROFILES.get(name, _PROFILES["IDLE"])


def is_active(state) -> bool:
    return profile(state).active


def phone_state(state) -> str:
    return profile(state).phone


def hold_ms(state) -> int:
    """How long a tool-generated state should stay on screen."""
    return profile(state).hold_ms


class HolographicStateMachine:
    """Tiny observable state holder used by the Qt window.

    ``transition`` never rejects a state: speech, wake-word and tool events genuinely
    interleave. It does record whether anything changed so a repaint is only asked
    for when the visible state actually moved. Access is locked because tool
    workers call ``set_state`` from their own threads.
    """

    def __init__(self, initial: str = "IDLE"):
        self._lock = RLock()
        self._state = normalize_state(initial)

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def transition(self, state) -> bool:
        """Set the current state; return True if it changed."""
        name = normalize_state(state)
        with self._lock:
            changed = name != self._state
            self._state = name
        return changed

    def snapshot(self) -> dict:
        name = self.state
        return {"state": name, "profile": profile(name).__dict__}
