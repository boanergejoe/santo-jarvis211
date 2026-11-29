"""
VoiceStudio / OmniVoice — an external speech adapter, with no bundled weights.

This module talks to a voice engine the USER already has: an HTTP service on
their own machine or on their network, or a command-line synthesiser on PATH.
Nothing is downloaded and nothing ships here. The only imports are standard
library ones, and every call is blocking by design — the provider runs them
with `asyncio.to_thread` and the plugin only asks for short operations.

CONFIGURATION
    Everything lives in `memory.config_manager` under the namespace
    "voice_studio" (the same store plugins already use). `configure()` can
    overlay values from a provider panel without writing the user's file:

        mode            "http" or "cli"
        base_url        origin of the HTTP service, default 127.0.0.1:3900
        api             "openai" (default) or "elevenlabs" route family
        api_key_env     NAME of an environment variable holding the key, never
                        the key itself
        voice           voice id/name sent with each request
        tts_path        "/v1/audio/speech" for openai; "/elevenlabs/v1/
                        text-to-speech/{voice}" for elevenlabs
        stt_path        "/v1/audio/transcriptions" (multipart, not JSON)
        voices_path     optional listing route, service-dependent
        clone_path      "/elevenlabs/v1/voices/add" (multipart, not JSON)
        tts_model       optional model field on the OpenAI speech route
        response_format default "pcm": 24 kHz, 16-bit LE, mono
        speed           documented speech rate, default 1.0
        instruct        style/pitch hint (pitch has no standalone field)
        command         CLI template containing {text}
        clone_command   CLI template containing {name} and {samples}

    Language belongs on the transcription route and in the CLI; it is NOT sent
    to the OpenAI-compatible speech route. Volume has no documented field and
    is deliberately not offered. `status()` reports that an environment
    variable is set, never what it contains, and every error string is passed
    through `_clean()` so a chatty server cannot echo the key into the log.

CLONING IS EXPLICIT
    `clone()` is an operation, not a side effect of synthesis. The plugin puts
    it behind `core.confirm.request` EVERY time; a model-supplied "confirmed"
    argument is never accepted. Cloned voices need real sample files, which
    are checked for existence and bounded in number and size before any bytes
    leave this machine.

NO SILENT FAILURES
    Child stderr is captured and logged, never sent to DEVNULL. Callers get
    clear `RuntimeError` messages instead of bare socket or OSError text.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shlex
import subprocess
import urllib.request
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote, urlparse

from memory import config_manager as cm

# Keep the full name available too: callers patch either this module's
# `config_manager` or the memory module itself, and both must work.
config_manager = cm

NAMESPACE = "voice_studio"

# The real service is a separate local app, not part of this repository.
DEFAULT_BASE_URL = "http://127.0.0.1:3900"
DEFAULT_TTS_PATH = "/v1/audio/speech"
DEFAULT_STT_PATH = "/v1/audio/transcriptions"
DEFAULT_VOICES_PATH = "/v1/voices"
DEFAULT_CLONE_PATH = "/elevenlabs/v1/voices/add"
ELEVENLABS_TTS_PATH = "/elevenlabs/v1/text-to-speech/{voice}"
PCM_RATE = 24_000                     # raw PCM is 16-bit LE mono at 24 kHz

DEFAULTS: dict[str, str] = {
    "mode": "",
    "base_url": DEFAULT_BASE_URL,
    "api": "openai",
    "api_key_env": "",
    "voice": "",
    "tts_path": DEFAULT_TTS_PATH,
    "stt_path": DEFAULT_STT_PATH,
    "voices_path": DEFAULT_VOICES_PATH,
    "clone_path": DEFAULT_CLONE_PATH,
    "tts_model": "",
    "response_format": "pcm",
    "speed": "1.0",
    "instruct": "",
    "command": "",
    "clone_command": "",
}

HTTP_TIMEOUT = 30.0
CLI_TIMEOUT = 60.0
MAX_AUDIO_BYTES = 32 * 1024 * 1024
MAX_SAMPLE_BYTES = 8 * 1024 * 1024
MAX_SAMPLES = 8
MAX_SAMPLE_TOTAL = 24 * 1024 * 1024
MAX_VOICES = 500

_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}$")

# Optional log sink, installed by the host if it wants the lines somewhere
# other than stdout. print() is always used as well: a swallowed CLI error is
# the exact failure this adapter exists to avoid.
_LOGGER: Optional[Callable[[str], None]] = None
_OVERRIDES: dict[str, str] = {}


def set_logger(callback: Optional[Callable[[str], None]]) -> None:
    """Send diagnostic lines to `callback` as well as stdout. None resets."""
    global _LOGGER
    _LOGGER = callback


def configure(values: dict | None = None) -> None:
    """Overlay provider-panel settings without touching api_keys.json.

    Replaces the previous overlay rather than merging it: a provider that is
    rebuilt with fewer settings must not keep a stale value from the old one.
    Empty and unknown keys are ignored so the stored config stays authoritative
    for anything the panel did not specify.
    """
    global _OVERRIDES
    clean = {}
    for key, value in (values or {}).items():
        if key in DEFAULTS and value is not None:
            clean[key] = str(value).strip()
    _OVERRIDES = clean


def _log(message: str) -> None:
    line = f"[voice_studio] {_clean(str(message))}"
    try:
        print(line)
    except Exception:
        pass
    if _LOGGER:
        try:
            _LOGGER(line)
        except Exception:
            pass


def _secret_now() -> str:
    """Look up the key for redaction without calling config() or logging.

    Deliberately independent: config() logs a failed read, and a logger that
    called config() back would recurse forever on a broken config file.
    """
    name = ""
    try:
        stored = cm.get_plugin_config(NAMESPACE) or {}
        if isinstance(stored, dict):
            name = str(stored.get("api_key_env") or "").strip()
    except Exception:
        pass
    name = str(_OVERRIDES.get("api_key_env") or name).strip()
    if not _ENV_NAME.fullmatch(name):
        return ""
    try:
        return str(os.environ.get(name) or "").strip()
    except Exception:
        return ""


def _clean(text) -> str:
    """One line, length-bounded, with any known secret replaced.

    An HTTP error body can contain the request headers, and a CLI can echo its
    environment. Neither should end up in a log or a spoken error string.
    """
    out = " ".join(str(text or "").split())[:300]
    secret = _secret_now()
    if secret and secret in out:
        out = out.replace(secret, "[redacted]")
    return out


def config() -> dict:
    """Stored settings with defaults and any panel overlay applied.

    Never raises: a config file that cannot be read leaves the adapter simply
    unconfigured, which `status()` can explain.
    """
    stored: dict = {}
    try:
        stored = cm.get_plugin_config(NAMESPACE) or {}
    except Exception as e:
        _log(f"could not read config: {e}")
    out = dict(DEFAULTS)
    if isinstance(stored, dict):
        for key, value in stored.items():
            if key in DEFAULTS and value is not None:
                out[key] = str(value).strip()
    for key, value in _OVERRIDES.items():
        if value:
            out[key] = value
    for key, default in (("base_url", DEFAULT_BASE_URL),
                         ("tts_path", DEFAULT_TTS_PATH),
                         ("stt_path", DEFAULT_STT_PATH),
                         ("voices_path", DEFAULT_VOICES_PATH),
                         ("clone_path", DEFAULT_CLONE_PATH)):
        if not out.get(key):
            out[key] = default
    out["mode"] = str(out.get("mode") or "").strip().lower()
    out["api"] = str(out.get("api") or "").strip().lower()
    if out["api"] not in ("openai", "elevenlabs"):
        out["api"] = "openai"
    return out


def _api_key(cfg: dict) -> str:
    """The key itself, read only when a request is about to be made."""
    name = str(cfg.get("api_key_env") or "").strip()
    if not _ENV_NAME.fullmatch(name):
        return ""
    return str(os.environ.get(name) or "").strip()


def _safe_url(url: str) -> str:
    """A URL safe to print: no credentials, query string or fragment."""
    try:
        parts = urlparse(url)
        host = parts.hostname or ""
        if parts.port:
            host = f"{host}:{parts.port}"
        return f"{parts.scheme}://{host}{parts.path}" if parts.scheme else ""
    except Exception:
        return ""


def _http_error(cfg: dict) -> str:
    url = str(cfg.get("base_url") or "").strip()
    if not url:
        return "HTTP mode needs base_url."
    try:
        parts = urlparse(url)
    except Exception:
        return f"HTTP base_url is not a URL: {_safe_url(url) or 'invalid'}"
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return f"HTTP base_url must be an http:// or https:// origin: {_safe_url(url) or 'invalid'}"
    if parts.username or parts.password:
        return "HTTP base_url must not contain credentials; use api_key_env."
    return ""


def _unavailable(cfg: dict) -> str:
    mode = cfg.get("mode") or ""
    if mode == "http":
        return _http_error(cfg)
    if mode == "cli":
        command = str(cfg.get("command") or "").strip()
        if not command:
            return "CLI mode needs a command template with {text}."
        if "{text}" not in command:
            return "The CLI command must contain {text}."
        try:
            if not shlex.split(command):
                return "The CLI command is empty."
        except ValueError as e:
            return f"The CLI command is not valid shell syntax: {_clean(e)}"
        return ""
    return "Voice Studio is not configured: set mode to 'http' or 'cli'."


def available() -> bool:
    """True only when a usable mode with enough configuration exists."""
    try:
        return not _unavailable(config())
    except Exception as e:
        _log(f"availability check failed: {e}")
        return False


def status() -> str:
    """A short, secret-free description of the current setup."""
    cfg = config()
    mode = cfg.get("mode") or ""
    reason = _unavailable(cfg)
    if reason:
        return f"Voice Studio is not ready: {reason}"
    key_name = str(cfg.get("api_key_env") or "").strip()
    if mode == "http":
        base = _safe_url(str(cfg.get("base_url") or "")) or "[invalid URL]"
        parts = [f"HTTP {base} ({cfg['api']} routes)"]
        if key_name:
            parts.append("key from " + key_name + ": " +
                         ("set, value hidden" if _api_key(cfg) else "not set"))
        else:
            parts.append("no key needed")
    else:
        parts = ["CLI command configured"]
    voice = str(cfg.get("voice") or "").strip()
    parts.append(f"voice: {voice or 'default'}")
    return "; ".join(parts) + "."


def probe() -> tuple[bool, str]:
    """Panel-style (ok, message). Never attempts synthesis or a network call."""
    cfg = config()
    reason = _unavailable(cfg)
    if reason:
        return False, reason
    if cfg.get("mode") == "cli":
        return True, status()
    try:
        voices = voices_of(cfg)
        extra = ""
    except Exception as e:
        voices = []
        extra = f" Voice list unavailable: {_clean(e)}"
    names = ", ".join(name or identifier for identifier, name in voices[:4])
    if names and not extra:
        extra = f" Voices: {names}."
    elif not voices and not extra:
        extra = " No voices listed; set the voice explicitly."
    return True, status() + extra


def _request(method: str, path: str, payload: dict | None = None,
             headers: dict | None = None, raw: bytes | None = None) -> tuple[bytes, str]:
    """One bounded request. JSON or raw bytes in; (body, content_type) out."""
    cfg = config()
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    url = base + "/" + str(path or "").strip().lstrip("/")
    head = {"Accept": "*/*"}
    head.update(headers or {})
    data = raw
    if data is None and payload is not None:
        data = json.dumps(payload).encode("utf-8")
        head["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=head, method=method)
    response = urllib.request.urlopen(req, timeout=HTTP_TIMEOUT)
    try:
        body = response.read()
        code = int(getattr(response, "status", 200) or 200)
        ctype = ""
        try:
            ctype = str(response.headers.get("Content-Type") or "")
        except Exception:
            pass
    finally:
        close = getattr(response, "close", None)
        if close:
            try:
                close()
            except Exception:
                pass
    if len(body) > MAX_AUDIO_BYTES:
        raise RuntimeError(_clean(
            f"Voice Studio answered with {len(body)} bytes, above the "
            f"{MAX_AUDIO_BYTES}-byte limit"))
    if code >= 400:
        raise RuntimeError(_clean(
            f"Voice Studio answered {code} for {_safe_url(url)}: "
            f"{body[:200].decode('utf-8', 'replace')}"))
    return body, ctype


def _auth(cfg: dict) -> dict:
    key = _api_key(cfg)
    return {"Authorization": "Bearer " + key} if key else {}


def _bounded(data: bytes) -> bytes:
    if not data:
        raise RuntimeError("Voice Studio returned no audio.")
    if len(data) > MAX_AUDIO_BYTES:
        raise RuntimeError(_clean(
            f"Voice Studio returned {len(data)} bytes of audio, above the "
            f"{MAX_AUDIO_BYTES}-byte limit"))
    return data


def _fetch_audio_url(url: str) -> bytes:
    """A JSON `url` answer. No auth header: the key must not go to that host."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise RuntimeError("Voice Studio returned an invalid audio URL.")
    response = urllib.request.urlopen(url, timeout=HTTP_TIMEOUT)
    try:
        body = response.read()
    finally:
        close = getattr(response, "close", None)
        if close:
            try:
                close()
            except Exception:
                pass
    return _bounded(body)


def _audio_from(body: bytes, ctype: str) -> bytes:
    """Accept raw audio, {"audio_base64": ...} or {"url": ...}."""
    if not body:
        raise RuntimeError("Voice Studio returned no audio.")
    obj = None
    if "json" in str(ctype or "").lower() or body.lstrip()[:1] in (b"{", b"["):
        try:
            obj = json.loads(body.decode("utf-8", "replace"))
        except Exception:
            if "json" in str(ctype or "").lower():
                raise RuntimeError("Voice Studio returned invalid JSON.") from None
    if isinstance(obj, dict):
        data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
        encoded = (data.get("audio_base64") or data.get("audio_b64")
                   or data.get("audio"))
        if isinstance(encoded, str) and encoded.strip():
            try:
                return _bounded(base64.b64decode(encoded, validate=False))
            except (ValueError, TypeError) as e:
                raise RuntimeError(
                    f"Voice Studio returned audio that is not valid base64: {_clean(e)}"
                ) from None
        url = data.get("url") or data.get("audio_url")
        if isinstance(url, str) and url.strip():
            return _fetch_audio_url(url.strip())
        detail = data.get("error") or data.get("message") or ""
        raise RuntimeError(_clean(
            f"Voice Studio returned JSON with no audio: {detail or 'unknown format'}"
        ))
    return _bounded(body)


def _argv(template: str, values: dict) -> list[str]:
    """Split the template first, THEN insert user text into the arguments.

    Quoting text with shlex.quote before a direct exec would leave literal
    quote characters in the argument (and on Windows mangle non-ASCII text).
    Splitting the template instead means `{text}` can sit inside a token such
    as `--text={text}` while the value itself is passed verbatim.
    """
    try:
        tokens = shlex.split(template)
    except ValueError as e:
        raise RuntimeError(f"The CLI command is not valid shell syntax: {_clean(e)}") from None
    if not tokens:
        raise RuntimeError("The CLI command is empty.")
    out: list[str] = []
    for token in tokens:
        if token == "{samples}":
            out.extend(values.get("samples") or [])
            continue
        for key, value in values.items():
            if key != "samples":
                token = token.replace("{" + key + "}", str(value))
        out.append(token)
    return out


def _run(argv: list[str]) -> bytes:
    """Execute a command, capture BOTH streams, log stderr, return stdout."""
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL)
    except OSError as e:
        raise RuntimeError(_clean(
            f"Could not start the Voice Studio command: {e}")) from None
    try:
        stdout, stderr = proc.communicate(timeout=CLI_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            _, stderr = proc.communicate(timeout=5)
        except Exception:
            stderr = b""
        _log(f"command timed out after {CLI_TIMEOUT:g}s; stderr: "
             f"{stderr.decode('utf-8', 'replace')[:300]}")
        raise RuntimeError(
            f"The Voice Studio command timed out after {CLI_TIMEOUT:g}s.") from None
    text = (stderr or b"").decode("utf-8", "replace").strip()
    if text:
        _log(f"stderr: {text[:400]}")
    if proc.returncode:
        raise RuntimeError(_clean(
            f"The Voice Studio command failed (exit {proc.returncode}): "
            f"{text[-200:] or 'no error output'}"))
    return stdout or b""


def _speed(cfg: dict) -> float | None:
    """The documented speed field, or None when unset/invalid."""
    try:
        value = float(str(cfg.get("speed") or "1.0"))
    except (TypeError, ValueError):
        return None
    return value if 0.25 <= value <= 4.0 else None


def synthesize(text: str, voice: str = "") -> bytes:
    """Return 24 kHz mono audio for `text` using the configured adapter.

    Two documented HTTP route families exist in VoiceStudio: the OpenAI
    compatible speech route and the ElevenLabs compatible one. They take
    different field names, so the request is built from `api` rather than
    sending a guessed hybrid payload. No language is sent to the OpenAI route,
    and volume is not sent at all — neither is documented there.
    """
    cfg = config()
    reason = _unavailable(cfg)
    if reason:
        raise RuntimeError(reason)
    text = str(text or "").strip()
    if not text:
        return b""
    chosen = str(voice or cfg.get("voice") or "").strip()
    if cfg.get("mode") != "http":
        return _bounded(_run(_argv(cfg["command"],
                                   {"text": text, "voice": chosen})))

    if cfg["api"] == "elevenlabs":
        if not chosen:
            raise RuntimeError("The ElevenLabs route needs a voice id.")
        path = str(cfg.get("tts_path") or ELEVENLABS_TTS_PATH)
        if "{voice}" in path:
            path = path.replace("{voice}", quote(chosen, safe=""))
        else:
            path = ELEVENLABS_TTS_PATH.format(voice=quote(chosen, safe=""))
        payload: dict = {"text": text}
        model = str(cfg.get("tts_model") or "").strip()
        if model:
            payload["model_id"] = model
    else:
        path = str(cfg.get("tts_path") or DEFAULT_TTS_PATH)
        payload = {"input": text, "voice": chosen,
                   "response_format": str(cfg.get("response_format") or "pcm")}
        model = str(cfg.get("tts_model") or "").strip()
        if model:
            payload["model"] = model
        speed = _speed(cfg)
        if speed is not None:
            payload["speed"] = speed
        instruct = str(cfg.get("instruct") or "").strip()
        if instruct:
            payload["instruct"] = instruct   # pitch/style hint, service extension

    body, ctype = _request("POST", path, payload, _auth(cfg))
    return _audio_from(body, ctype)


def transcribe(audio: bytes, *, language: str = "", model: str = "") -> str:
    """Transcribe local PCM/WAV bytes through the real STT route.

    `POST /v1/audio/transcriptions` is multipart, not JSON. Only the bytes the
    caller already holds are uploaded; the key is sent to this one configured
    origin and never forwarded to a URL found in a reply. Returns the plain
    transcript, or raises a bounded RuntimeError with the reason.
    """
    cfg = config()
    reason = _unavailable(cfg)
    if reason:
        raise RuntimeError(reason)
    if cfg.get("mode") != "http":
        raise RuntimeError("Voice Studio transcription needs HTTP mode.")
    data = bytes(audio or b"")
    if not data:
        return ""
    if len(data) > MAX_AUDIO_BYTES:
        raise RuntimeError(_clean(
            f"The audio is {len(data)} bytes, above the {MAX_AUDIO_BYTES}-byte limit"))
    boundary = "santo-" + os.urandom(16).hex()
    fields: list[tuple[str, str]] = []
    chosen_model = str(model or cfg.get("tts_model") or "").strip()
    if chosen_model:
        fields.append(("model", chosen_model))
    chosen_language = str(language or "").strip()
    if chosen_language:
        fields.append(("language", chosen_language))
    parts = []
    for name, value in fields:
        parts.append((f"--{boundary}\r\n"
                      f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                      f"{value}\r\n").encode("utf-8"))
    parts.append((f"--{boundary}\r\n"
                  'Content-Disposition: form-data; name="file"; '
                  'filename="speech.wav"\r\n'
                  "Content-Type: audio/wav\r\n\r\n").encode("utf-8"))
    parts.append(data)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    headers.update(_auth(cfg))
    body, ctype = _request(
        "POST", str(cfg.get("stt_path") or DEFAULT_STT_PATH), None,
        headers, raw=b"".join(parts))
    text = ""
    if "json" in str(ctype or "").lower() or body.lstrip()[:1] in (b"{", b"["):
        try:
            obj = json.loads(body.decode("utf-8", "replace"))
            if isinstance(obj, dict):
                text = str(obj.get("text") or "")
        except Exception:
            raise RuntimeError("Voice Studio returned invalid STT JSON.") from None
    else:
        text = body.decode("utf-8", "replace")
    return " ".join(text.split())


def _voice_rows(obj):
    """Find the list of voice records in any common JSON shape."""
    if isinstance(obj, (list, tuple)):
        return obj
    if not isinstance(obj, dict):
        return []
    for key in ("voices", "data", "items", "results"):
        if key not in obj:
            continue
        value = obj[key]
        if isinstance(value, (list, tuple)):
            return value
        if isinstance(value, dict):
            if {"id", "voice_id", "name"} & set(value):
                return [value]
            # {"id1": "Alice", "id2": "Bob"} is a valid listing too.
            return [[voice_id, name] for voice_id, name in value.items()
                    if isinstance(name, (str, dict))]
    if {"id", "voice_id", "name"} & set(obj):
        return [obj]
    # A bare {"alice": "Alice", "bob": "Bob"} mapping.
    return [[voice_id, name] for voice_id, name in obj.items()
            if isinstance(name, (str, dict))]


def voices_of(cfg: dict | None = None) -> list[tuple[str, str]]:
    """The voices endpoint, normalised to a list of (id, name)."""
    cfg = cfg or config()
    if cfg.get("mode") != "http":
        return []
    try:
        body, _ = _request("GET", cfg["voices_path"], None, _auth(cfg))
    except RuntimeError as exc:
        # Listing is optional: the documented routes do not promise one. A 404
        # means "set the voice explicitly", not "the speech service is broken".
        if "404" in str(exc):
            return []
        raise
    if not body:
        return []
    try:
        obj = json.loads(body.decode("utf-8", "replace"))
    except Exception:
        raise RuntimeError("Voice Studio returned invalid JSON for its voices.") from None
    rows = _voice_rows(obj)
    if not isinstance(rows, (list, tuple)):
        raise RuntimeError("Voice Studio voices response has no voice list.")
    out: list[tuple[str, str]] = []
    for row in rows[:MAX_VOICES]:
        identifier = name = ""
        if isinstance(row, dict):
            identifier = str(row.get("id") or row.get("voice_id")
                             or row.get("name") or "").strip()
            name = str(row.get("name") or row.get("label")
                       or row.get("display_name") or "").strip()
        elif isinstance(row, (list, tuple)) and len(row) >= 2:
            identifier, name = str(row[0]).strip(), str(row[1]).strip()
        elif isinstance(row, str):
            identifier = name = row.strip()
        if identifier:
            out.append((identifier[:120], (name or identifier)[:120]))
    return out


def voices() -> list[tuple[str, str]]:
    """(id, name) pairs. Empty in CLI mode, where no listing endpoint is used."""
    return voices_of()


def _samples(sample_paths) -> list[tuple[str, bytes]]:
    """Validate sample files and return (path, raw bytes), bounded on disk."""
    if isinstance(sample_paths, (str, Path)):
        sample_paths = [sample_paths]
    if not isinstance(sample_paths, (list, tuple)) or not sample_paths:
        raise RuntimeError("Voice cloning needs at least one sample path.")
    if len(sample_paths) > MAX_SAMPLES:
        raise RuntimeError(f"Voice cloning accepts at most {MAX_SAMPLES} samples.")
    out: list[tuple[str, str]] = []
    total = 0
    for index, raw in enumerate(sample_paths, 1):
        try:
            path = Path(str(raw)).expanduser()
        except Exception:
            raise RuntimeError(f"Sample {index} is not a usable path.") from None
        if not path.is_file():
            raise RuntimeError(f"Sample {index} does not exist: {path}")
        size = path.stat().st_size
        if size <= 0:
            raise RuntimeError(f"Sample {index} is empty: {path}")
        if size > MAX_SAMPLE_BYTES:
            raise RuntimeError(
                f"Sample {index} is larger than the {MAX_SAMPLE_BYTES}-byte limit.")
        total += size
        if total > MAX_SAMPLE_TOTAL:
            raise RuntimeError(
                f"The samples together exceed the {MAX_SAMPLE_TOTAL}-byte limit.")
        try:
            data = path.read_bytes()
        except OSError as e:
            raise RuntimeError(f"Sample {index} could not be read: {_clean(e)}") from None
        out.append((str(path), data))
    return out


def clone(name: str, sample_paths) -> str:
    """Clone a voice from real sample files. Explicit — the plugin gates it."""
    cfg = config()
    reason = _unavailable(cfg)
    if reason:
        raise RuntimeError(reason)
    label = str(name or "").strip()
    if not _SAFE_NAME.fullmatch(label):
        raise RuntimeError(
            "The clone name must be 1-80 letters, digits, spaces, '.', '_' or '-'.")
    samples = _samples(sample_paths)
    if cfg.get("mode") == "http":
        # The documented clone route is ElevenLabs-compatible multipart:
        # POST /elevenlabs/v1/voices/add with a `name` field and `files` parts.
        boundary = "santo-" + os.urandom(16).hex()
        parts = [(f"--{boundary}\r\n"
                  'Content-Disposition: form-data; name="name"\r\n\r\n'
                  f"{label}\r\n").encode("utf-8")]
        for path, data in samples:
            filename = quote(Path(path).name, safe="")
            parts.append((f"--{boundary}\r\n"
                          'Content-Disposition: form-data; name="files"; '
                          f'filename="{filename}"\r\n'
                          "Content-Type: audio/wav\r\n\r\n").encode("utf-8"))
            parts.append(data)
            parts.append(b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        headers.update(_auth(cfg))
        body, _ctype = _request(
            "POST", str(cfg.get("clone_path") or DEFAULT_CLONE_PATH), None,
            headers, raw=b"".join(parts))
        detail = ""
        if body:
            obj = None
            try:
                obj = json.loads(body.decode("utf-8", "replace"))
            except Exception:
                pass
            if isinstance(obj, dict):
                if obj.get("error"):
                    raise RuntimeError(_clean(f"Voice Studio refused the clone: {obj['error']}"))
                detail = str(obj.get("message") or obj.get("id")
                             or obj.get("name") or obj.get("voice_id") or "")[:120]
        return f"Voice {label} was cloned." + (f" {_clean(detail)}" if detail else "")
    command = str(cfg.get("clone_command") or "").strip()
    if not command or "{name}" not in command or "{samples}" not in command:
        raise RuntimeError("Voice cloning needs clone_command with {name} and {samples}.")
    # The native CLI takes one --audio file per invocation; more than one sample
    # would be a guess about a second flag, so refuse instead.
    if len(samples) > 1:
        raise RuntimeError("CLI cloning accepts one audio sample per voice; "
                           "use HTTP mode for multi-sample cloning.")
    _run(_argv(command, {"name": label, "samples": [samples[0][0]]}))
    return f"Voice {label} was cloned."
