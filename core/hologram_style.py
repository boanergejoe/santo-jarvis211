"""Saved HUD style aliases for the reference hologram.

This lives apart from `core.hologram` on purpose: settings code and source-only
tests must be able to translate old config values without importing Qt. On a
headless Linux runner PyQt6 can be installed but fail to load ``libEGL.so.1``,
which would otherwise turn a pure settings lookup into a hard ImportError.
"""
from __future__ import annotations

STYLE_ALIASES = {
    "face": "suit",
    "core": "arc",
    "dual": "hub",
}


def style_for(config_style: str) -> str:
    """Map a saved HUD config value onto a reference projection name."""
    return STYLE_ALIASES.get(str(config_style or "").strip().lower(), "suit")
