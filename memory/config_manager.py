import functools
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse, urlunparse

def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR    = get_base_dir()
CONFIG_DIR  = BASE_DIR / "config"
CONFIG_FILE = CONFIG_DIR / "api_keys.json"

def ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

def config_exists() -> bool:
    return CONFIG_FILE.exists()


# ── Reading and writing the file ─────────────────────────────────────────────
# Many threads use this file at once: the interface, the conversation loop,
# plugins polling a server, background tasks. Every setter read the file,
# changed one key and rewrote it IN PLACE, which failed two ways:
#
#   * a reader that arrived mid-write saw half a file, parsed nothing, and
#     treated every setting as unset — wake word off, no key, Gemini mode;
#   * a SETTER that arrived mid-write did the same, then wrote its one key into
#     an otherwise empty dict — erasing every other setting for good.
#
# Writes now go to a temporary file that replaces the real one in a single step,
# so a reader sees the old file or the new one and never half of either, and
# setters in this process take turns.
_lock = threading.RLock()


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)
    return wrapper


def _write_config(data: dict) -> None:
    ensure_config_dir()
    tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=4), encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, CONFIG_FILE)
            return
        except PermissionError:
            # Windows: an antivirus scan or a reader can hold the file for a
            # moment. Worth a short wait, never a lost setting.
            if attempt == 19:
                raise
            time.sleep(0.05)


def _read_for_write() -> dict:
    """The current settings, for a setter to change one of them.

    A file that exists but cannot be parsed is set aside as
    api_keys.json.broken-<time> rather than silently replaced by one key — it
    may be a hand edit with a missing comma, and it still holds the user's key."""
    if not CONFIG_FILE.exists():
        return {}
    last = None
    for _ in range(3):
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError) as e:
            last = e
            time.sleep(0.05)
    backup = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.broken-{int(time.time())}")
    try:
        os.replace(CONFIG_FILE, backup)
        print(f"[Config] api_keys.json could not be read ({last}) - kept as {backup.name}")
    except Exception:
        pass
    return {}

@_locked
def save_api_keys(gemini_api_key: str) -> None:
    ensure_config_dir()

    data = _read_for_write()

    data["gemini_api_key"] = gemini_api_key.strip()
    if data["gemini_api_key"]:
        data.pop("local_only", None)     # a key given is a choice to use Gemini again
    _write_config(data)

def load_api_keys() -> dict:
    if not CONFIG_FILE.exists():
        return {}
    for attempt in range(3):
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception as e:
            if attempt == 2:
                # Plain text: an emoji here raised UnicodeEncodeError on a
                # Windows console, turning a failed read into a crash.
                print(f"[Config] Failed to load api_keys.json: {e}")
                return {}
            time.sleep(0.05)
    return {}

def get_gemini_key() -> str | None:
    return load_api_keys().get("gemini_api_key")

def is_configured() -> bool:
    key = get_gemini_key()
    return bool(key and len(key) > 15)


DEFAULT_ASSISTANT_NAME = "S.A.N.T.O"
# A name saved before the rename must not survive as a visible ghost. Compare
# with spaces removed so the old spaced fallback is caught as well.
_LEGACY_NAMES = {"jarvis", "j.a.r.v.i.s"}


def _current_name(value) -> str:
    text = str(value or "").strip()
    if not text or text.casefold().replace(" ", "") in _LEGACY_NAMES:
        return DEFAULT_ASSISTANT_NAME
    return text


def get_assistant_name() -> str:
    """Return the configured assistant name, or 'S.A.N.T.O' if not set."""
    return _current_name(load_api_keys().get("assistant_name"))


def get_user_name() -> str:
    """Return the configured user name for addressing."""
    return load_api_keys().get("user_name", "")


def get_dashboard_public_url() -> str:
    """The HTTPS origin advertised in the desktop QR code and manual URL.

    A tunnel or reverse proxy has a real certificate, so its origin is safe for
    the APK. Only an origin is returned: paths, queries, credentials and plain
    HTTP are ignored because they must never be encoded into a QR target.
    """
    value = str(load_api_keys().get("dashboard_public_url", "")).strip().rstrip("/")
    if not value.startswith("https://"):
        return ""
    try:
        parsed = urlparse(value)
    except Exception:
        return ""
    if not parsed.netloc or parsed.username or parsed.password:
        return ""
    return urlunparse(("https", parsed.netloc, "", "", "", ""))


@_locked
def save_assistant_config(assistant_name: str, user_name: str) -> None:
    """Persist assistant name and user name to config."""
    ensure_config_dir()
    data = _read_for_write()
    data["assistant_name"] = _current_name(assistant_name)
    data["user_name"] = user_name.strip()
    _write_config(data)


# ── Remembered phone devices ──────────────────────────────────────────────────
# A device token is a long-lived random credential, separate from the short
# bearer token. Storing it here means a desktop restart does not silently
# unpair every phone. It lives beside the other credentials in api_keys.json
# and is always written through the atomic, locked config writer.

@_locked
def get_paired_devices() -> dict:
    data = load_api_keys().get("paired_devices", {})
    return dict(data) if isinstance(data, dict) else {}


@_locked
def save_paired_devices(devices: dict) -> None:
    ensure_config_dir()
    data = _read_for_write()
    data["paired_devices"] = dict(devices or {})
    _write_config(data)


# ── Assistant voice ──────────────────────────────────────────────────────────
# Gemini Live prebuilt voices. Names are proper nouns — identical in every
# language, so this list is safe to show verbatim in any locale.
AVAILABLE_VOICES = ["Charon", "Puck", "Kore", "Fenrir", "Aoede"]
DEFAULT_VOICE    = "Charon"


def get_voice() -> str:
    """Return the configured Live voice, falling back to the default if unset
    or if the stored value is not a voice we recognise."""
    v = load_api_keys().get("voice_name", DEFAULT_VOICE) or DEFAULT_VOICE
    return v if v in AVAILABLE_VOICES else DEFAULT_VOICE


@_locked
def save_voice(voice_name: str) -> None:
    """Persist the chosen Live voice. Unknown names collapse to the default so a
    bad value can never reach the API and break the session."""
    ensure_config_dir()
    data = _read_for_write()
    v = (voice_name or "").strip()
    data["voice_name"] = v if v in AVAILABLE_VOICES else DEFAULT_VOICE
    _write_config(data)


def get_wake_word_enabled() -> bool:
    """Whether local wake-word gating is on (assistant sleeps until 'Hey Santo')."""
    return load_api_keys().get("wake_word_enabled", False)


@_locked
def save_wake_word_enabled(enabled: bool) -> None:
    ensure_config_dir()
    data = _read_for_write()
    data["wake_word_enabled"] = bool(enabled)
    _write_config(data)


def get_push_to_talk_enabled() -> bool:
    """Hold-a-key-to-speak. When on, the mic is closed unless the chord is held."""
    return load_api_keys().get("push_to_talk_enabled", False)


def save_push_to_talk_enabled(enabled: bool) -> None:
    _save_flag("push_to_talk_enabled", enabled)


HUD_STYLES = ("face", "core", "dual", "neural")


def get_hud_style() -> str:
    """Which centrepiece the HUD draws: suit, reactor, hub or network map.

    Taste, not capability — all four render in the same software painter.
    Defaults to the suit because that is what MARK LIV shipped with; anyone
    who preferred the older look can switch back in ⚙ and the choice survives
    a restart. 'dual' is the Stark hub: the hologram head above an Arc Reactor
    platform, with one shared audio level driving both. 'neural' is the
    interactive module-network centrepiece; clicking a node explains it.
    """
    v = str(load_api_keys().get("hud_style", "face")).strip().lower()
    return v if v in HUD_STYLES else "face"


def save_hud_style(style: str) -> None:
    s = str(style or "").strip().lower()
    _save_flag("hud_style", s if s in HUD_STYLES else "face")


def get_reduced_motion() -> bool:
    """Freeze HUD animation. The diagram and state remain fully readable."""
    return bool(load_api_keys().get("reduced_motion", False))


def save_reduced_motion(enabled: bool) -> None:
    _save_flag("reduced_motion", bool(enabled))


def get_launcher_apps() -> list[dict]:
    """User-added applications for the launcher panel. Never a shell command."""
    raw = load_api_keys().get("launcher_apps")
    out = []
    if isinstance(raw, list):
        for item in raw[:40]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()[:80]
            command = str(item.get("command") or "").strip()[:400]
            if name and command:
                out.append({"name": name, "command": command})
    return out


def save_launcher_apps(apps: list) -> None:
    clean = [{"name": str(a.get("name") or "").strip()[:80],
              "command": str(a.get("command") or "").strip()[:400]}
             for a in (apps or []) if isinstance(a, dict)
             and str(a.get("name") or "").strip()
             and str(a.get("command") or "").strip()][:40]
    _save_flag("launcher_apps", clean)


def get_ui_scale() -> float:
    """How much larger than designed the whole interface is drawn, or 0 for
    'work it out from the screen'.

    Read once, before the window exists — Qt only takes a scale factor at
    start-up, so a change here applies on the next launch."""
    try:
        v = float(load_api_keys().get("ui_scale", 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    return min(v, 3.0) if v >= 0.5 else 0.0


def save_ui_scale(scale: float) -> None:
    _save_flag("ui_scale", float(scale or 0))


# ── Live-session tuning ──────────────────────────────────────────────────────
# Everything here is optional and has a working default, so an untouched
# config behaves exactly like a configured one. Each value is also a way out:
# if a future model dislikes one of these, set it back and nothing else changes.

def get_thinking_enabled() -> bool:
    """Whether the Live model may spend tokens thinking before it answers.

    Off by default. A voice assistant is judged on how fast it starts talking,
    and the reasoning that actually needs deliberation in this app is delegated
    to the planning tools, which run on a separate non-Live model.
    """
    return bool(load_api_keys().get("thinking_enabled", False))


def save_thinking_enabled(enabled: bool) -> None:
    _save_flag("thinking_enabled", enabled)


def get_turn_tuning() -> dict:
    """How eagerly the server decides you have stopped speaking.

    OFF by default, and that default was earned. Cutting turns shorter looks
    like a free speed win and is not: proactive audio has to judge whether an
    utterance was even addressed to the assistant, and a turn clipped early
    gives it less to judge, so it stays quiet — and the reply to your first
    sentence only arrives once your second one has given it enough context.
    That reads as the assistant being a turn behind, which is far worse than
    the fraction of a second the tuning saves.

    Turn it on with "turn_tuning": {"enabled": true} if your own microphone and
    speaking pace suit it. `silence_ms` is the one that is felt: the pause the
    server sits through before accepting your turn is over.
    """
    cfg = load_api_keys().get("turn_tuning")
    cfg = cfg if isinstance(cfg, dict) else {}

    def _int(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    return {
        "enabled":    bool(cfg.get("enabled", False)),
        "silence_ms": _int("silence_ms", 550, 200, 3000),
        "prefix_ms":  _int("prefix_ms", 150, 0, 1000),
        # "high" = quicker to decide speech has ended / has begun. A quiet mic
        # that never starts a turn benefits from the higher START sensitivity;
        # that is now the default when tuning is explicitly switched on.
        "end_sensitivity":   str(cfg.get("end_sensitivity", "high")).lower(),
        "start_sensitivity": str(cfg.get("start_sensitivity", "high")).lower(),
    }


@_locked
def save_turn_tuning(values: dict) -> None:
    ensure_config_dir()
    data = _read_for_write()
    cur = data.get("turn_tuning")
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update(values or {})
    data["turn_tuning"] = cur
    _write_config(data)


def get_proactive_audio_enabled() -> bool:
    """Whether the model gets to decide an utterance was not aimed at it and
    stay quiet.

    On by default — it is what stops the assistant answering the room. But it
    is also the first thing to switch off if replies ever seem to arrive a turn
    late: what looks like lag is usually the model having judged your previous
    sentence as not addressed to it, and only changing its mind once the next
    one arrives.
    """
    return bool(load_api_keys().get("proactive_audio", True))


def save_proactive_audio_enabled(enabled: bool) -> None:
    _save_flag("proactive_audio", enabled)


MEDIA_RESOLUTIONS = ("default", "low", "medium", "high")


def get_media_resolution() -> str:
    """How finely the model tokenises the screenshots and camera frames it is
    sent. 'medium' keeps on-screen text readable at a fraction of the tokens a
    full-resolution frame costs; 'low' is cheaper still but starts losing small
    text, which is most of what screen captures are for."""
    v = str(load_api_keys().get("media_resolution", "medium")).strip().lower()
    return v if v in MEDIA_RESOLUTIONS else "medium"


def save_media_resolution(value: str) -> None:
    v = str(value or "").strip().lower()
    _save_flag("media_resolution", v if v in MEDIA_RESOLUTIONS else "medium")


@_locked
def _save_flag(key: str, value) -> None:
    """Read-modify-write one key without disturbing the rest of the config."""
    ensure_config_dir()
    data = _read_for_write()
    data[key] = bool(value) if isinstance(value, bool) else value
    _write_config(data)


def get_brief_enabled() -> bool:
    return load_api_keys().get("morning_brief_enabled", True)


@_locked
def save_brief_enabled(enabled: bool) -> None:
    ensure_config_dir()
    data = _read_for_write()
    data["morning_brief_enabled"] = enabled
    _write_config(data)


# ── Audio devices ────────────────────────────────────────────────────────────
# Stored as device NAMES, not sounddevice indices. Indices shift every time a
# USB device is plugged in or removed, so a saved index silently starts pointing
# at a different microphone. The empty string means "system default", which is
# both the factory setting and what an unresolvable saved device falls back to —
# so unplugging a headset degrades to the built-in speakers instead of crashing.

@_locked
def _patch_config(**fields) -> None:
    """Read-modify-write one or more keys in api_keys.json.

    Every setter in this file open-coded this. Collapsing it here means a new
    setting is one line, and there is one place where a corrupt config file is
    handled instead of nine."""
    ensure_config_dir()
    data = _read_for_write()
    data.update(fields)
    _write_config(data)


def update_config(**fields) -> None:
    """Set one or more top-level settings, leaving every other one as it is.
    For code outside this file that used to rewrite api_keys.json itself."""
    _patch_config(**fields)


def get_input_device() -> str:
    """Microphone device name, or '' for the system default."""
    return (load_api_keys().get("input_device", "") or "").strip()


def save_input_device(name: str) -> None:
    _patch_config(input_device=(name or "").strip())


def get_output_device() -> str:
    """Speaker device name, or '' for the system default."""
    return (load_api_keys().get("output_device", "") or "").strip()


def save_output_device(name: str) -> None:
    _patch_config(output_device=(name or "").strip())


# ── Microphone input gain ─────────────────────────────────────────────────────
# "S.A.N.T.O can't hear me" is usually the wrong device. It is also sometimes a
# perfectly good device with its level set so low that the Live API's speech
# detector never starts a turn. A modest software gain closes that gap without
# asking the user to hunt through the OS sound panel. It is applied to the PCM
# inside the audio callback with a soft limiter, so a loud user cannot clip it.

MIC_GAIN_MIN = 1.0
MIC_GAIN_MAX = 3.0


def get_mic_gain() -> float:
    """Software gain applied to microphone PCM before it is streamed.

    1.5 by default: quiet headset and laptop mics are the common case, and the
    limiter in core.audio_devices keeps normal speech from clipping. Set 1.0
    for an unmodified signal. Never raises on a hand-edited config.
    """
    try:
        v = float(load_api_keys().get("mic_gain", 1.5))
    except (TypeError, ValueError):
        return 1.5
    return min(MIC_GAIN_MAX, max(MIC_GAIN_MIN, v))


def save_mic_gain(gain: float) -> None:
    try:
        v = float(gain)
    except (TypeError, ValueError):
        return
    _patch_config(mic_gain=min(MIC_GAIN_MAX, max(MIC_GAIN_MIN, v)))


def get_plugin_enabled(plugin_name: str) -> bool:
    """Plugins are enabled by default the moment they're discovered (opt-out model)."""
    return load_api_keys().get("plugins_enabled", {}).get(plugin_name, True)


# ── Per-plugin settings ("tokens" / connection details) ───────────────────────
# Generic store so a plugin can declare its own config fields (PLUGIN_SETTINGS)
# and the settings UI renders + persists them WITHOUT any core edit — keeping the
# drop-in model intact. Values live under plugin_config[<namespace>][<key>].
# A namespace defaults to the plugin name, but a suite of plugins (e.g. the
# several printer plugins) can share ONE namespace.
def get_plugin_config(namespace: str) -> dict:
    """All stored values for a namespace (empty dict if none set yet)."""
    cfg = load_api_keys().get("plugin_config")
    val = cfg.get(namespace) if isinstance(cfg, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_plugin_setting(namespace: str, key: str, default=None):
    """A single value from a namespace, or `default` if unset."""
    return get_plugin_config(namespace).get(key, default)


@_locked
def save_plugin_config(namespace: str, values: dict) -> None:
    """Merge `values` into a namespace's stored config (read-modify-write, like
    every other helper here). Only the provided keys are touched."""
    ensure_config_dir()
    data = _read_for_write()
    pc = data.get("plugin_config")
    if not isinstance(pc, dict):
        pc = {}
    cur = pc.get(namespace)
    if not isinstance(cur, dict):
        cur = {}
    cur.update(values)
    pc[namespace] = cur
    data["plugin_config"] = pc
    _write_config(data)


@_locked
def save_plugin_enabled(plugin_name: str, enabled: bool) -> None:
    ensure_config_dir()
    data = _read_for_write()
    plugins_cfg = data.get("plugins_enabled")
    if not isinstance(plugins_cfg, dict):
        plugins_cfg = {}
    plugins_cfg[plugin_name] = enabled
    data["plugins_enabled"] = plugins_cfg
    _write_config(data)

# ── Providers: local STT/LLM/TTS and non-Gemini APIs ─────────────────────────
# Stored here rather than in a file of their own, for the same reason plugin
# settings are: one config to back up, one already in .gitignore, one place a
# user knows to look.
#
# The important property is what happens when nobody has configured anything.
# `get_provider_mode()` returns "gemini" on a config that has never heard of
# providers, and every caller checks that BEFORE importing the providers
# package — so an ordinary install never executes a line of it. This is the
# whole basis of the claim that the folder costs nothing when unused.
PROVIDER_MODE_GEMINI = "gemini"      # the conversation runs on the Live API
PROVIDER_MODE_PIPELINE = "pipeline"  # STT -> LLM -> TTS, assembled from providers


def _upgrade_ids(block: dict) -> dict:
    """Give every catalog service its own id and its own stored settings.

    One provider serves Ollama, OpenAI, MiniMax and a dozen more, and they used
    to share ONE block of settings under "openai_compat" — so the fallback and
    ② THINKING could not be two different services, picking one overwrote the
    other's address, and an API key typed for MiniMax was sent to OpenAI after
    a switch. Each service is now "<provider>@<entry>", e.g.
    "openai_compat@minimax", with settings of its own.

    An older config is converted as it is read, not by a migration step: the
    shared block moves to the service its "catalog" key names (its key belonged
    to that service and nothing else), and every reference to it follows.
    Writing the providers block back persists it; until then nothing on disk
    changes."""
    creds = block.get("creds")
    if not isinstance(creds, dict):
        return block
    creds = dict(creds)
    moved: dict = {}
    for pid, cfg in list(creds.items()):
        if "@" in pid or not isinstance(cfg, dict):
            continue
        eid = str(cfg.get("catalog") or "").strip()
        if not eid:
            continue
        new = f"{pid}@{eid}"
        creds.setdefault(new, dict(cfg))
        del creds[pid]
        moved[pid] = new
    if not moved:
        return block
    block = dict(block)
    block["creds"] = creds
    pipe = block.get("pipeline")
    if isinstance(pipe, dict):
        block["pipeline"] = {k: moved.get(v, v) for k, v in pipe.items()}
    for key in ("sidecar", "coding"):
        if block.get(key) in moved:
            block[key] = moved[block[key]]
    return block


def get_providers() -> dict:
    """The whole providers block, or an empty dict."""
    val = load_api_keys().get("providers")
    return _upgrade_ids(dict(val)) if isinstance(val, dict) else {}


def get_provider_mode() -> str:
    """Which engine holds the conversation. Defaults to Gemini Live."""
    mode = str(get_providers().get("mode", "") or "").strip().lower()
    return mode if mode in (PROVIDER_MODE_GEMINI, PROVIDER_MODE_PIPELINE) \
        else PROVIDER_MODE_GEMINI


def get_provider_config(provider_id: str) -> dict:
    """Stored settings for one provider — address, model, key, limits."""
    creds = get_providers().get("creds")
    val = creds.get(provider_id) if isinstance(creds, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_pipeline() -> dict:
    """Which provider fills each slot of the pipeline engine."""
    val = get_providers().get("pipeline")
    return dict(val) if isinstance(val, dict) else {}


def get_sidecar_provider() -> str:
    """The provider id used for one-shot calls when Gemini cannot answer them,
    or '' for none.

    Separate from the conversation on purpose: these are different jobs with
    different failure modes. Gemini's Live quota and its text quota are separate
    pools, and on the free tier it is the text pool that runs out first — which
    kills document reading, screen reasoning and code generation while the
    conversation carries on. Being able to point only those at another model,
    without changing the voice at all, is the cheapest useful thing this whole
    folder does.
    """
    return str(get_providers().get("sidecar", "") or "").strip()


@_locked
def _patch_providers(**fields) -> None:
    p = get_providers()
    p.update(fields)
    _patch_config(providers=p)


def save_provider_mode(mode: str) -> None:
    mode = (mode or "").strip().lower()
    _patch_providers(mode=mode if mode in (PROVIDER_MODE_GEMINI,
                                           PROVIDER_MODE_PIPELINE)
                     else PROVIDER_MODE_GEMINI)


@_locked
def save_provider_config(provider_id: str, values: dict) -> None:
    """Merge settings for one provider. Only the given keys are touched, so the
    panel can save one field without reading and rewriting the rest."""
    p = get_providers()
    creds = p.get("creds")
    if not isinstance(creds, dict):
        creds = {}
    cur = creds.get(provider_id)
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update(values or {})
    creds[provider_id] = cur
    p["creds"] = creds
    _patch_config(providers=p)


@_locked
def save_pipeline(stt: str = None, llm: str = None, tts: str = None) -> None:
    """Set one or more pipeline slots. `None` leaves a slot alone; '' clears it."""
    p = get_providers()
    pipe = p.get("pipeline")
    pipe = dict(pipe) if isinstance(pipe, dict) else {}
    for slot, value in (("stt", stt), ("llm", llm), ("tts", tts)):
        if value is not None:
            pipe[slot] = str(value).strip()
    p["pipeline"] = pipe
    _patch_config(providers=p)


def save_sidecar_provider(provider_id: str) -> None:
    _patch_providers(sidecar=(provider_id or "").strip())


def get_coding_provider() -> str:
    """The service dev_agent writes code with, or '' to use whatever answers
    background requests.

    Its own setting because coding is the one background job where the model
    matters most and the request is longest — somebody may well want a strong
    coding model there and something cheap and fast for reading the screen."""
    return str(get_providers().get("coding", "") or "").strip()


def save_coding_provider(provider_id: str) -> None:
    _patch_providers(coding=(provider_id or "").strip())


def get_sidecar_first() -> bool:
    """Whether the side-call provider is tried BEFORE Gemini rather than after.

    Off by default: measured in core/gemini.py, the Gemini rungs answer a short
    request in well under a second, and a local model on ordinary hardware does
    not. On means something specific — 'I would rather this stayed on my
    machine, and I accept it being slower' — so it is a choice someone makes,
    never a default they inherit.
    """
    return bool(get_providers().get("sidecar_first", False))


def save_sidecar_first(enabled: bool) -> None:
    _patch_providers(sidecar_first=bool(enabled))


@_locked
def save_providers(mode: str = None, pipeline: dict = None, creds: dict = None,
                   sidecar: str = None, sidecar_first: bool = None,
                   coding: str = None) -> None:
    """Write the whole providers block in ONE file write.

    The settings panel used to call five setters in a row — one per provider's
    credentials, then the mode, then the pipeline, then the two side-call
    keys — and every one of them was a separate read-modify-write of
    api_keys.json. Five reads and five writes of the same file, in sequence,
    while the panel's own APPLY was already triggering a reconnect that makes
    main.py write to it too. Any interleaving loses whichever key was written
    first, and the one people noticed was the mode: set MY OWN SETUP, save,
    reopen, and it says Gemini again.

    `None` leaves a section alone; `creds` is merged per provider so a panel
    that only edited one does not have to send the others.
    """
    ensure_config_dir()
    data = _read_for_write()

    block = data.get("providers")
    block = _upgrade_ids(dict(block)) if isinstance(block, dict) else {}

    if mode is not None:
        m = str(mode).strip().lower()
        block["mode"] = m if m in (PROVIDER_MODE_GEMINI,
                                   PROVIDER_MODE_PIPELINE) else PROVIDER_MODE_GEMINI
    if pipeline is not None:
        current = block.get("pipeline")
        current = dict(current) if isinstance(current, dict) else {}
        current.update({k: str(v or "").strip() for k, v in pipeline.items()})
        block["pipeline"] = current
    if creds is not None:
        store = block.get("creds")
        store = dict(store) if isinstance(store, dict) else {}
        for pid, values in (creds or {}).items():
            one = store.get(pid)
            one = dict(one) if isinstance(one, dict) else {}
            one.update(values or {})
            store[pid] = one
        block["creds"] = store
    if sidecar is not None:
        block["sidecar"] = str(sidecar or "").strip()
    if sidecar_first is not None:
        block["sidecar_first"] = bool(sidecar_first)
    if coding is not None:
        block["coding"] = str(coding or "").strip()

    data["providers"] = block
    _write_config(data)


_CREDENTIAL_NAME = re.compile(r"(?i)(key|token|secret|password|passwd|credential|auth)")


def _credential_configured(values) -> bool:
    """True when a nested setting holds a non-empty credential-shaped value.

    Only field *names* are inspected here; the matched value is never returned,
    copied into a summary or logged. This keeps the phone view names-only.
    """
    if not isinstance(values, dict):
        return False
    for name, value in values.items():
        if not _CREDENTIAL_NAME.search(str(name or "")):
            continue
        if isinstance(value, dict):
            if _credential_configured(value):
                return True
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
            if str(value).strip():
                return True
    return False


def credentials_summary() -> dict:
    """Names and configured flags only — no values, field names or paths.

    This is the read-only credential surface for the dashboard and phone. It
    never reads a secret out to a caller: a provider or plugin is listed by its
    display name with a boolean, so a compromised phone session cannot turn a
    settings view into a credential export.
    """
    cfg = load_api_keys()
    items: list[dict] = []

    if str(cfg.get("gemini_api_key") or "").strip():
        items.append({"name": "Gemini", "configured": True})

    providers = cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {}
    creds = providers.get("creds") if isinstance(providers.get("creds"), dict) else {}
    for provider, values in creds.items():
        name = str(provider or "").strip()[:64]
        if name:
            items.append({"name": name,
                          "configured": _credential_configured(values)})

    plugin_config = cfg.get("plugin_config") if isinstance(cfg.get("plugin_config"), dict) else {}
    for namespace, values in plugin_config.items():
        name = str(namespace or "").strip()[:64]
        if name and _credential_configured(values):
            items.append({"name": name, "configured": True})

    unique: dict[str, dict] = {}
    for item in items:
        key = item["name"].lower()
        previous = unique.get(key, {})
        unique[key] = {"name": item["name"],
                       "configured": bool(previous.get("configured")) or item["configured"]}
    ordered = [unique[key] for key in sorted(unique)]
    return {"count": len(ordered), "items": ordered}


def desktop_settings_summary() -> dict:
    """A safe, non-secret snapshot of desktop settings for the mobile PWA.

    Reads through existing accessors only, never writes, never raises, and never
    includes API keys, tokens, paired-device identifiers, or provider credentials.
    """
    def _safe(fn, default):
        try:
            return fn()
        except Exception:
            return default

    def _safe_dict(fn):
        return _safe(fn, {})

    # ── hologram ──
    hologram = {
        "style": _safe(get_hud_style, "face"),
    }

    # ── assistant ──
    assistant = {
        "name": _safe(get_assistant_name, DEFAULT_ASSISTANT_NAME),
        "user": _safe(get_user_name, ""),
        "voice": _safe(get_voice, DEFAULT_VOICE),
    }

    # ── controls ──
    controls = {
        "wake_word": _safe(get_wake_word_enabled, False),
        "push_to_talk": _safe(get_push_to_talk_enabled, False),
        "thinking": _safe(get_thinking_enabled, False),
        "proactive_audio": _safe(get_proactive_audio_enabled, True),
        "morning_brief": _safe(get_brief_enabled, True),
        "media_resolution": _safe(get_media_resolution, "medium"),
        "ui_scale": _safe(get_ui_scale, 0.0),
        "turn_tuning": _safe(get_turn_tuning, {}),
    }

    # ── audio ──
    audio = {
        "input_device": _safe(get_input_device, ""),
        "output_device": _safe(get_output_device, ""),
        "mic_gain": _safe(get_mic_gain, 1.5),
    }

    # ── engine (no credentials) ──
    pipeline = _safe(get_pipeline, {})
    engine = {
        "provider_mode": _safe(get_provider_mode, PROVIDER_MODE_GEMINI),
        "pipeline": {
            "stt": str((pipeline or {}).get("stt", "") or ""),
            "llm": str((pipeline or {}).get("llm", "") or ""),
            "tts": str((pipeline or {}).get("tts", "") or ""),
        },
        "sidecar": _safe(get_sidecar_provider, ""),
        "sidecar_first": _safe(get_sidecar_first, False),
        "coding": _safe(get_coding_provider, ""),
        "gemini_configured": bool(_safe(is_configured, False)),
    }

    # ── plugins (enabled flags only, no config values) ──
    plugins = {"count": 0, "enabled": {}, "items": []}
    try:
        plugins_dir = BASE_DIR / "plugins"
        files = sorted(plugins_dir.glob("*.py")) if plugins_dir.is_dir() else []
        for path in files:
            if path.name.startswith("_"):
                continue
            name = path.stem
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r'"name"\s*:\s*"([a-zA-Z_][a-zA-Z0-9_]*)"', text)
                if m:
                    name = m.group(1)
            except Exception:
                pass
            enabled = bool(_safe(lambda n=name: get_plugin_enabled(n), True))
            plugins["items"].append({"name": name, "enabled": enabled})
            plugins["enabled"][name] = enabled
        plugins["count"] = len(plugins["items"])
    except Exception:
        plugins = {"count": 0, "enabled": {}, "items": []}

    # ── memory counts (safe only) ──
    memory = {"routines": 0, "notes": 0, "todos": 0}
    try:
        routines_path = BASE_DIR / "memory" / "routines.json"
        if routines_path.exists():
            data = json.loads(routines_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                items = data.get("routines")
                if isinstance(items, list):
                    memory["routines"] = len(items)
            elif isinstance(data, list):
                memory["routines"] = len(data)
    except Exception:
        pass
    try:
        cfg = load_api_keys()
        pc = cfg.get("plugin_config") if isinstance(cfg, dict) else {}
        if isinstance(pc, dict):
            notes = (pc.get("notes_knowledge") or {}).get("notes")
            todos = (pc.get("todo_list") or {}).get("items")
            if isinstance(notes, list):
                memory["notes"] = len(notes)
            if isinstance(todos, list):
                memory["todos"] = len(todos)
    except Exception:
        pass

    # ── devices (labels/count only, no tokens/ids) ──
    devices = {"count": 0, "labels": []}
    try:
        paired = get_paired_devices()
        if isinstance(paired, dict):
            labels = []
            for rec in paired.values():
                if not isinstance(rec, dict):
                    continue
                label = str(rec.get("label") or rec.get("device_name") or rec.get("name") or "").strip()
                if label:
                    labels.append(label[:64])
            devices["count"] = len(paired)
            devices["labels"] = labels
    except Exception:
        devices = {"count": 0, "labels": []}

    # ── tasks ──
    tasks = {"routine_count": memory.get("routines", 0)}

    return {
        "hologram": hologram,
        "assistant": assistant,
        "controls": controls,
        "audio": audio,
        "engine": engine,
        "plugins": plugins,
        "memory": memory,
        "devices": devices,
        "tasks": tasks,
    }
