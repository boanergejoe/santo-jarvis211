"""plugins/voice_studio.py — manage an external VoiceStudio / OmniVoice engine.

Reads status and voice lists, chooses the default voice, speaks a short
notification (with a text-only fallback), transcribes a local audio file, and
clones a voice from sample files. Cloning creates a lasting voice, so it is
always put behind the on-screen confirmation gate — a model-supplied
"confirmed" argument is never permission. This plugin touches no widget:
`player` is optional and only its thread-safe methods are used.
"""
from __future__ import annotations

from pathlib import Path

from core import confirm, voice_studio
from memory import config_manager

PLUGIN = {
    "name": "voice_studio",
    "description": (
        "Inspect, configure and clone voices on an external VoiceStudio or "
        "OmniVoice engine (HTTP or CLI). Use for: voice studio status, list "
        "available voices, set the voice, clone a voice from sample audio. "
        "Do not use for the system, Piper or ElevenLabs voices."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["status", "voices", "set_voice", "clone",
                         "speak", "transcribe"],
                "description": ("status, voices, set_voice, clone, speak "
                                "(spoken notification) or transcribe (local audio)"),
            },
            "voice": {"type": "STRING",
                      "description": "Voice id or name for set_voice"},
            "name": {"type": "STRING",
                     "description": "Name for the new cloned voice"},
            "sample_paths": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
                "description": "Paths to existing audio sample files for clone",
            },
            "text": {"type": "STRING",
                     "description": "Short notification text for 'speak'."},
            "path": {"type": "STRING",
                     "description": "Local audio file for 'transcribe'."},
        },
        "required": [],
    },
}


def _short(text) -> str:
    return " ".join(str(text or "").split())[:220]


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(f"S.A.N.T.O: {_short(text)}")
        except Exception:
            pass


def _run(parameters: dict, player=None) -> str:
    params = parameters if isinstance(parameters, dict) else {}
    action = str(params.get("action") or "status").strip().lower()

    if action == "status":
        message = voice_studio.status()
        _log(player, message)
        return _short(message)

    if action == "voices":
        rows = voice_studio.voices()
        if not rows:
            return "Voice Studio has no voice list (CLI mode) or it could not be read."
        lines = [f"{identifier} — {name}" for identifier, name in rows[:40]]
        if player:
            try:
                player.show_content("Voice Studio voices", "\n".join(lines))
            except Exception:
                pass
        preview = ", ".join(f"{name} ({identifier})"
                            for identifier, name in rows[:6])
        return _short(f"Voice Studio has {len(rows)} voices: {preview}.")

    if action == "set_voice":
        value = str(params.get("voice") or "").strip()
        if not value:
            return "Tell me which Voice Studio voice to use."
        config_manager.save_plugin_config("voice_studio", {"voice": value})
        # Keep the provider panel's active mode/base URL in the overlay; replacing
        # it with only the voice would make the adapter look unconfigured.
        current = dict(voice_studio.config())
        current["voice"] = value
        voice_studio.configure(current)
        _log(player, f"Voice Studio voice set to {value}.")
        return _short(f"Voice Studio voice set to {value}.")

    if action in ("speak", "notify"):
        text = " ".join(str(params.get("text") or "").split())
        if not text:
            return "Tell me what Voice Studio should say."
        try:
            voice_studio.synthesize(text[:400])
            return _short(f"Voice Studio spoke: {text}")
        except Exception as e:
            # Text-only fallback: the words still reach the user, on screen,
            # and the spoken failure is never hidden behind a fake success.
            if player:
                try:
                    player.show_content("Voice Studio — text only", text[:4000])
                except Exception:
                    pass
            _log(player, f"voice unavailable: {_short(e)}")
            return _short(f"Voice is unavailable, so text only: {text}")

    if action in ("transcribe", "stt"):
        raw = str(params.get("path") or "").strip()
        if not raw:
            return "Give me a local audio file to transcribe."
        try:
            path = Path(raw).expanduser()
            if not path.is_file():
                return f"That audio file does not exist: {_short(path)}"
            if path.stat().st_size > 32 * 1024 * 1024:
                return "That audio file is too large to transcribe."
            text = voice_studio.transcribe(
                path.read_bytes(), language=str(params.get("language") or ""))
        except Exception as e:
            return _short(f"Voice Studio transcription failed: {_short(e)}")
        if not text:
            return "Voice Studio returned no transcript."
        if player:
            try:
                player.show_content("Voice Studio — transcript", text[:4000])
            except Exception:
                pass
        _log(player, "Voice Studio transcript ready.")
        return _short(f"Transcript: {text}")

    if action == "clone":
        name = str(params.get("name") or "").strip()
        samples = params.get("sample_paths") or []

        def do_clone() -> str:
            try:
                message = voice_studio.clone(name, samples)
            except Exception as e:
                message = f"Voice Studio clone failed: {_short(e)}"
            _log(player, message)
            return _short(message)

        # Every call goes through the gate. There is deliberately no path from
        # `params['confirmed']` (or any other model-written value) to do_clone.
        return confirm.request(
            key="voice_studio_clone",
            title="Clone a voice?",
            detail=(f"Create the Voice Studio voice '{name or 'unnamed'}' "
                    f"from {len(samples) if isinstance(samples, (list, tuple)) else 1} "
                    f"sample file(s). This cannot be undone."),
            run=do_clone,
        )

    return ("Voice Studio actions are status, voices, set_voice, speak, "
            f"transcribe and clone. '{action}' is not one of them.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    """Never raise; always hand back a short sentence for the assistant."""
    try:
        return _short(_run(parameters or {}, player))
    except Exception as e:
        return _short(f"Voice Studio failed: {_short(e)}")
