"""Say the assistant's name the way it is meant to sound.

The brand is written S.A.N.T.O, but every text-to-speech engine — Piper, the
operating system's voices, ElevenLabs, and the model's own voice when it spells
the name out — reads the letters one by one unless it is told otherwise. This
module is the single place that turns the written name into the spoken one.

Used at the one boundary every local voice passes through
(``providers/engine_pipeline.py``). Gemini Live's voice is generated on the
server, so the matching rule lives in ``core/prompt.txt`` instead.
"""
from __future__ import annotations

import re

SPOKEN_NAME = "Santo"

# Letter form (with dots, dashes or spaces), already-correct form, and the
# legacy name for configs saved before the rename. Whole words only: an
# unrelated word containing these letters must never be rewritten.
_NAME = re.compile(
    r"\bS(?:[ .-]+)A(?:[ .-]+)N(?:[ .-]+)T(?:[ .-]+)O\b"
    r"|\bSANTO\b"
    r"|\bJARVIS\b",
    re.IGNORECASE,
)


def for_speech(text: str) -> str:
    """Return ``text`` with the assistant's name spelled as one word: 'Santo'.

    Never raises and never changes anything else, so a speech provider can call
    it unconditionally on every sentence.
    """
    if not text:
        return text or ""
    try:
        return _NAME.sub(SPOKEN_NAME, str(text))
    except Exception:
        return text


def instruction() -> str:
    """The sentence added to prompts so a server-side voice says it correctly."""
    return (
        f"Your name is S.A.N.T.O, written with dots but always pronounced "
        f"'{SPOKEN_NAME}' as one word (SAHN-toh). Never spell the letters out "
        f"when speaking."
    )
