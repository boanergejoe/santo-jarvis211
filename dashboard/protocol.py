"""Versioned wire protocol for the S.A.N.T.O phone remote.

One model for every message type on the phone sockets, so the desktop, the
browser client and (later) a native Android client cannot drift apart.

Transport rules
---------------
* ``/ws`` and ``/ws/phone`` carry **JSON envelopes** with a ``v`` (protocol
  version) and a ``type`` discriminator.
* **Binary frames** are audio: signed 16-bit PCM, mono, 16 kHz, little-endian.
  On ``/ws/phone`` a binary frame from the phone is microphone input; a binary
  frame from the server is assistant speech to play on the phone.
* Unknown message types are ignored rather than killing the connection, so an
  older phone keeps working after the desktop gains a new message type.

Older clients that send bare ``{"type": "command", ...}`` messages stay valid:
``v`` defaults to 1 and the extra fields are optional.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

PROTOCOL_VERSION = 1

# Audio is the same format Gemini Live already uses on the desktop side.
AUDIO_SAMPLE_RATE = 16_000
AUDIO_CHANNELS = 1
AUDIO_SAMPLE_WIDTH = 2          # bytes per sample (PCM16)
AUDIO_FRAME_MS = 20             # 320 samples / 640 bytes per frame


class Envelope(BaseModel):
    """Fields shared by every JSON message on the wire."""

    model_config = ConfigDict(extra="allow")

    v: int = PROTOCOL_VERSION
    type: str
    ts: float | None = None
    device_id: str | None = None


# ── Phone → desktop ───────────────────────────────────────────────────────────

class HelloMessage(Envelope):
    type: Literal["hello"] = "hello"
    device_name: str | None = None
    device_token: str | None = None


class CommandMessage(Envelope):
    type: Literal["command"] = "command"
    text: str | None = None
    enc: str | None = None      # AES-256-GCM, base64


class ControlMessage(Envelope):
    """Device-specific mute / wake controls."""

    type: Literal["control"] = "control"
    action: Literal["mute", "unmute", "wake", "sleep"]
    value: bool | None = None


class MicStateMessage(Envelope):
    type: Literal["mic_state"] = "mic_state"
    active: bool = False


class PingMessage(Envelope):
    type: Literal["ping"] = "ping"


class ConfirmResponseMessage(Envelope):
    """The user answered an irreversible-action prompt on their phone."""

    type: Literal["confirm_response"] = "confirm_response"
    key: str = ""
    accepted: bool = False


# ── Desktop → phone ───────────────────────────────────────────────────────────

class LogMessage(Envelope):
    type: Literal["log"] = "log"
    speaker: str = "santo"
    text: str = ""


class StatusMessage(Envelope):
    type: Literal["status"] = "status"
    # Connection states and the mirrored holographic state vocabulary:
    # active | sleeping | offline | reconnecting |
    # listening | thinking | speaking | researching | engineering | executing | error
    state: str = "active"


class SysMessage(Envelope):
    type: Literal["sys"] = "sys"
    text: str = ""


class WakeMessage(Envelope):
    type: Literal["wake"] = "wake"


class FileReceivedMessage(Envelope):
    type: Literal["file_received"] = "file_received"
    name: str = ""
    size: int = 0
    saved_to: str | None = None


class AudioFormatMessage(Envelope):
    """Sent once on connect so any client can decode the binary frames."""

    type: Literal["audio_format"] = "audio_format"
    sample_rate: int = AUDIO_SAMPLE_RATE
    channels: int = AUDIO_CHANNELS
    sample_width: int = AUDIO_SAMPLE_WIDTH
    frame_ms: int = AUDIO_FRAME_MS
    codec: str = "pcm16"


class PongMessage(Envelope):
    type: Literal["pong"] = "pong"


class ConfirmRequestMessage(Envelope):
    """Show an irreversible-action prompt on the phone.

    Mirrors the desktop HUD confirmation; either device can answer. It is never
    added to the replay history — an old prompt must not reappear on reconnect.
    """

    type: Literal["confirm_request"] = "confirm_request"
    key: str = ""
    title: str = ""
    detail: str = ""
    timeout: int = 90


class ConfirmClearMessage(Envelope):
    type: Literal["confirm_clear"] = "confirm_clear"
    key: str = ""


class ErrorMessage(Envelope):
    type: Literal["error"] = "error"
    error: str = ""


class ContentMessage(Envelope):
    """A rich panel from a plugin, mirrored from the desktop HUD."""

    type: Literal["content"] = "content"
    title: str = ""
    text: str = ""


class ReviewMessage(Envelope):
    """A structured document review, mirrored from the desktop board."""

    type: Literal["review"] = "review"
    title: str = ""
    summary: str = ""
    findings: list[dict[str, Any]] = Field(default_factory=list)
    unclear: list[str] = Field(default_factory=list)


class QuizMessage(Envelope):
    """An interactive quiz. Answers go back as a normal command when finished."""

    type: Literal["quiz"] = "quiz"
    topic: str = ""
    questions: list[dict[str, Any]] = Field(default_factory=list)


class QuizClearMessage(Envelope):
    """Close a quiz on every phone (the desktop quiz was dismissed)."""

    type: Literal["quiz_clear"] = "quiz_clear"


InboundMessage = Annotated[
    Union[
        HelloMessage,
        CommandMessage,
        ControlMessage,
        MicStateMessage,
        PingMessage,
        ConfirmResponseMessage,
    ],
    Field(discriminator="type"),
]

OutboundMessage = Annotated[
    Union[
        LogMessage,
        StatusMessage,
        SysMessage,
        WakeMessage,
        FileReceivedMessage,
        AudioFormatMessage,
        PongMessage,
        ConfirmRequestMessage,
        ConfirmClearMessage,
        ErrorMessage,
        ContentMessage,
        ReviewMessage,
        QuizMessage,
        QuizClearMessage,
    ],
    Field(discriminator="type"),
]

_inbound = TypeAdapter(InboundMessage)
_outbound = TypeAdapter(OutboundMessage)


def parse_inbound(data: Any) -> Envelope | None:
    """Validate a phone message. Returns None for unknown/malformed data."""
    try:
        return _inbound.validate_python(data)
    except Exception:
        return None


def parse_outbound(data: Any) -> Envelope | None:
    """Validate a desktop message (used by tests and the phone-side schema)."""
    try:
        return _outbound.validate_python(data)
    except Exception:
        return None


def envelope(message_type: str, **fields: Any) -> dict[str, Any]:
    """Build an outbound dict with the protocol version filled in."""
    return {"v": PROTOCOL_VERSION, "type": message_type, **fields}
