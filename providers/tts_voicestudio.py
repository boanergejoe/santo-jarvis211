"""
VoiceStudio / OmniVoice — an external TTS engine, adapted to Live's dialect.

There are no weights in this folder and no model to load. The user points this
provider at a speech service they already run (HTTP) or at a synthesiser on
their PATH (CLI); `core.voice_studio` owns the transport and this file only
turns its audio into the 24 kHz mono PCM the rest of the app already plays.

Nothing here imports httpx, a speech library or Qt. `requires` is empty, so a
fresh install can select this provider without installing anything at all.
"""
from __future__ import annotations

import asyncio
from typing import AsyncIterator

from core import voice_studio

from . import audio
from .base import DEFAULT_CAPS, Field


class VoiceStudioTTS:
    def __init__(self, cfg: dict):
        self.cfg = dict(cfg or {})
        # Panel settings are an overlay on the stored "voice_studio" namespace;
        # configure() never writes the user's config file.
        voice_studio.configure(self.cfg)
        self.voice = str(self.cfg.get("voice") or "").strip()
        self.caps = dict(DEFAULT_CAPS)
        self.caps["audio_out"] = True

    async def speak(self, text: str, voice: str = "") -> AsyncIterator[bytes]:
        chosen = str(voice or self.voice or "").strip()
        # urllib / subprocess block in proportion to the engine's latency, so
        # they run on a worker thread rather than the session's event loop.
        data = await asyncio.to_thread(voice_studio.synthesize, text, chosen)
        if not data:
            return
        pcm = audio.wav_to_pcm(data, audio.SPEAKER_RATE)
        if not pcm and not data.startswith(b"RIFF"):
            # A CLI may already emit raw 24 kHz mono PCM; wav_to_pcm found no
            # WAV header, so the bytes are playable as they are.
            pcm = data
        for piece in audio.chunk(pcm):
            yield piece

    def voices(self) -> list[tuple[str, str]]:
        return voice_studio.voices()

    def probe(self) -> tuple[bool, str]:
        return voice_studio.probe()


def _make(cfg: dict) -> VoiceStudioTTS:
    return VoiceStudioTTS(cfg)


PROVIDER = {
    "id": "voicestudio",
    "kind": "tts",
    "label": "Voice Studio",
    "hint": "Your own HTTP or CLI voice engine — no model files bundled",
    "requires": (),
    "local": True,
    "catalog": (
        {"id": "voicestudio", "label": "Voice Studio / OmniVoice",
         "note": "external engine · HTTP or CLI · no weights to download",
         "local": True, "values": {}},
    ),
    "needs": (
        Field("mode", "Mode", kind="choice", choices=("http", "cli"),
              default="http", required=False,
              hint="http talks to a base URL; cli runs a command on PATH"),
        Field("base_url", "Base URL", default="http://127.0.0.1:8000",
              required=False, hint="Your local or network TTS service"),
        Field("api_key_env", "API key environment variable", required=False,
              hint="The NAME of a variable holding the key, never the key itself"),
        Field("voice", "Voice", required=False,
              hint="Voice id or name sent with each request"),
        Field("tts_path", "Speech path", default="/v1/tts", required=False,
              advanced=True),
        Field("voices_path", "Voices path", default="/v1/voices", required=False,
              advanced=True),
        Field("command", "CLI command", required=False,
              hint="Template with {text} and {voice}; arguments are passed directly"),
        Field("clone_path", "Clone path", default="/v1/voices/clone",
              required=False, advanced=True),
        Field("clone_command", "Clone command", required=False, advanced=True,
              hint="Template with {name} and {samples}; confirmed on the HUD"),
    ),
    "caps": {"audio_out": True},
    "factory": _make,
}


def available() -> bool:
    """Whether the external adapter has a usable mode configured."""
    try:
        return bool(voice_studio.available())
    except Exception:
        return False
