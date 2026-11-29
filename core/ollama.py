"""Local Ollama model manager — discovery, show, pull, delete and defaults.

Ollama is the local-first runtime. The conversation already reaches it through
the OpenAI-compatible provider in ``providers/llm_openai.py``; this module owns
the *management* half that was missing: what models are installed, what they can
actually do, what they cost in memory, and which one is the default for a job.

NO NEW DEPENDENCY
    Everything here uses the standard library. ``psutil`` is used only if it is
    already present, and only for host RAM/CPU numbers; model memory comes from
    Ollama's own ``/api/ps``. No Qt, no model calls, no webcam data.

LOCAL-FIRST AND HONEST
    The default endpoint is the IPv4 loopback, not ``localhost`` (Windows may
    resolve that to IPv6 first). Remote hosts are refused unless the user has
    explicitly switched ``local_only`` off. Capabilities are reported as
    ``True`` / ``False`` / ``None`` (unknown) — an absent capability list is
    never treated as "yes", so a model is not given tools or images it cannot
    handle.
"""
from __future__ import annotations

import ipaddress
import json
import re
import urllib.error
import urllib.request
from typing import Any, Callable
from urllib.parse import urlparse

from memory import config_manager

NAMESPACE = "ollama_manager"
PROVIDER_ID = "openai_compat@ollama"     # the service id used by the LLM provider
DEFAULT_BASE_URL = "http://127.0.0.1:11434"
DEFAULT_TIMEOUT = 3.0
MAX_TIMEOUT = 30.0

CATEGORIES = ("general", "reasoning", "coding", "documents",
              "vision", "embeddings", "tools", "summarization")

PARAMETER_RANGES = {
    "temperature": (0.0, 2.0),
    "top_p": (0.0, 1.0),
    "top_k": (0, 200),
    "num_ctx": (512, 131072),
    "num_predict": (-1, 32768),
    "repeat_penalty": (0.0, 2.0),
    "seed": (-1, 2147483647),
}
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$")

DEFAULTS: dict[str, Any] = {
    "base_url": DEFAULT_BASE_URL,
    "timeout": DEFAULT_TIMEOUT,
    "local_only": True,
    "defaults": {},
    "parameters": {},
}

# Patch point for offline tests. Nothing else in the app needs to know about it.
_urlopen = urllib.request.urlopen


class OllamaError(RuntimeError):
    """A bounded, human-readable management failure."""


def config() -> dict:
    """Stored settings with defaults filled in. Never raises."""
    try:
        stored = config_manager.get_plugin_config(NAMESPACE)
    except Exception:
        stored = {}
    cfg = dict(DEFAULTS)
    if isinstance(stored, dict):
        for key in ("base_url", "timeout", "local_only", "defaults", "parameters"):
            if key in stored and stored[key] is not None:
                cfg[key] = stored[key]
    cfg["base_url"] = str(cfg["base_url"] or DEFAULT_BASE_URL).strip().rstrip("/")
    try:
        cfg["timeout"] = min(MAX_TIMEOUT, max(0.5, float(cfg["timeout"])))
    except (TypeError, ValueError):
        cfg["timeout"] = DEFAULT_TIMEOUT
    cfg["local_only"] = bool(cfg["local_only"])
    if not isinstance(cfg["defaults"], dict):
        cfg["defaults"] = {}
    if not isinstance(cfg["parameters"], dict):
        cfg["parameters"] = {}
    return cfg


def _clean_parameters(values: dict | None) -> dict:
    out: dict[str, Any] = {}
    for key, value in dict(values or {}).items():
        key = str(key or "").strip().lower()
        if key not in PARAMETER_RANGES:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if number.is_integer() and key not in ("temperature", "top_p", "repeat_penalty"):
            number = int(number)
        lo, hi = PARAMETER_RANGES[key]
        if lo <= number <= hi:
            out[key] = number
    return out


def save_config(values: dict | None) -> None:
    """Merge a whitelisted subset into config. No keys, tokens or paths stored."""
    supplied = dict(values or {})
    clean: dict[str, Any] = {}
    if "base_url" in supplied:
        clean["base_url"] = _validate_base_url(supplied["base_url"], config())
    if "timeout" in supplied:
        try:
            clean["timeout"] = min(MAX_TIMEOUT, max(0.5, float(supplied["timeout"])))
        except (TypeError, ValueError):
            raise OllamaError("timeout must be a number of seconds")
    if "local_only" in supplied:
        clean["local_only"] = bool(supplied["local_only"])
    if "parameters" in supplied:
        clean["parameters"] = _clean_parameters(supplied["parameters"])
    if "defaults" in supplied:
        defaults = {}
        raw = supplied["defaults"] if isinstance(supplied["defaults"], dict) else {}
        for category, model in raw.items():
            category = str(category or "").strip().lower()
            model = str(model or "").strip()
            if category in CATEGORIES and _valid_model(model):
                defaults[category] = model
        clean["defaults"] = defaults
    if clean:
        config_manager.save_plugin_config(NAMESPACE, clean)


def _valid_model(name: Any) -> str:
    value = str(name or "").strip()
    if not _NAME.match(value):
        raise OllamaError("that is not a valid Ollama model name")
    return value


def _host_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def _validate_base_url(value: Any, cfg: dict | None = None) -> str:
    url = str(value or "").strip().rstrip("/")
    if url.endswith("/v1"):             # users paste the provider URL here
        url = url[:-3]
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise OllamaError("the Ollama address must be an http:// or https:// URL")
    if parsed.username or parsed.password:
        raise OllamaError("do not put a username or password in the Ollama address")
    settings = cfg if isinstance(cfg, dict) else config()
    if settings.get("local_only", True):
        host = parsed.hostname.lower()
        loopback = host in ("localhost", "127.0.0.1", "::1")
        if not loopback:
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = False   # never resolve a hostname just to decide this
        if not loopback:
            raise OllamaError("remote Ollama hosts are switched off; "
                              "set local_only=false to allow one explicitly")
    return url


def endpoint(path: str) -> str:
    """Native Ollama API URL for a path."""
    return _validate_base_url(config()["base_url"]) + ("/" + path.lstrip("/"))


def _request(path: str, method: str = "GET", payload: dict | None = None,
             *, timeout: float | None = None) -> dict:
    cfg = config()
    url = _validate_base_url(cfg["base_url"], cfg) + "/" + path.lstrip("/")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _urlopen(req, timeout=float(timeout or cfg["timeout"])) as response:
            body = response.read()
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            try:
                detail = e.read().decode("utf-8", "replace")[:200]
            finally:
                e.close()  # HTTPError owns a socket-backed fp; release it.
        except Exception:
            pass
        raise OllamaError(f"Ollama returned HTTP {e.code}: {detail}") from None
    except Exception as e:
        raise OllamaError(f"cannot reach Ollama at {url}: "
                          f"{type(e).__name__}") from None
    if not body:
        return {}
    try:
        parsed = json.loads(body.decode("utf-8"))
    except Exception:
        raise OllamaError("Ollama returned a non-JSON answer") from None
    return parsed if isinstance(parsed, dict) else {}


def ping() -> bool:
    """True when the local Ollama API answers. Never raises."""
    try:
        _request("/api/tags", timeout=2.0)
        return True
    except OllamaError:
        return False


def models() -> list[dict]:
    """Installed models, shaped for a list or a router."""
    data = _request("/api/tags")
    out = []
    for raw in data.get("models") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or raw.get("model") or "").strip()
        if not name:
            continue
        details = raw.get("details") if isinstance(raw.get("details"), dict) else {}
        out.append({
            "name": name,
            "size": int(raw.get("size") or 0),
            "modified_at": str(raw.get("modified_at") or "")[:40],
            "digest": str(raw.get("digest") or "")[:80],
            "family": str(details.get("family") or "")[:60],
            "parameters": str(details.get("parameter_size") or "")[:40],
            "quantization": str(details.get("quantization_level") or "")[:40],
        })
    return out


def show(name: str) -> dict:
    """Native ``/api/show`` information for one installed model."""
    return _request("/api/show", method="POST", payload={"name": _valid_model(name)})


def embed(texts, model: str = "") -> dict:
    """Embeddings from the configured local model; raises OllamaError on failure.

    ``/api/embed`` is the current endpoint. Older Ollama builds only have
    ``/api/embeddings`` with one ``prompt`` per call, so a 404 falls back to that
    route rather than failing the whole index. The caller decides what to do
    when neither works; this function never pretends an embedding happened.
    """
    values = [str(v) for v in (texts or []) if str(v or "").strip()]
    if not values:
        return {"embeddings": [], "model": "", "backend": ""}
    chosen = str(model or config()["defaults"].get("embeddings") or "").strip()
    if not chosen:
        raise OllamaError("no embedding model is configured")
    chosen = _valid_model(chosen)
    try:
        data = _request("/api/embed", method="POST",
                        payload={"model": chosen, "input": values}, timeout=10.0)
        rows = data.get("embeddings")
        if not isinstance(rows, list):
            raise OllamaError("Ollama returned no embeddings")
        return {"embeddings": rows, "model": str(data.get("model") or chosen),
                "backend": "ollama"}
    except OllamaError as primary:
        # Only an explicit 404 means "route missing". Other failures (offline,
        # bad model, timeout) must stay visible instead of being retried.
        if "HTTP 404" not in str(primary):
            raise
        rows = []
        for value in values:
            data = _request("/api/embeddings", method="POST",
                            payload={"model": chosen, "prompt": value}, timeout=10.0)
            vector = data.get("embedding")
            if not isinstance(vector, list):
                raise OllamaError("Ollama returned no embedding")
            rows.append(vector)
        return {"embeddings": rows, "model": chosen, "backend": "ollama"}


def capabilities(name: str) -> dict:
    """What the model REPORTS it can do.

    ``None`` means unknown, not yes. A model that does not publish a capability
    list must not be given tools or an image on the strength of its name.
    """
    info = show(name)
    reported = info.get("capabilities")
    if not isinstance(reported, list):
        return {"tools": None, "vision": None, "structured": None}
    names = {str(v).strip().lower() for v in reported}
    return {
        "tools": "tools" in names,
        "vision": "vision" in names,
        "structured": "structured" in names or "json" in names,
    }


def pull(name: str, on_progress: Callable[[dict], None] | None = None) -> dict:
    """Download a model, streaming Ollama's progress lines.

    Returns the final progress object only when Ollama explicitly says success.
    """
    model = _valid_model(name)
    cfg = config()
    url = _validate_base_url(cfg["base_url"], cfg) + "/api/pull"
    req = urllib.request.Request(
        url, data=json.dumps({"name": model, "stream": True}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
        method="POST")
    last: dict = {}
    try:
        with _urlopen(req, timeout=float(cfg["timeout"])) as response:
            reader = getattr(response, "readline", None)
            if callable(reader):
                lines = iter(lambda: reader(), b"")
            else:
                lines = response.read().splitlines()
            for raw in lines:
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", "replace")
                raw = str(raw).strip()
                if not raw:
                    continue
                try:
                    item = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(item, dict):
                    continue
                last = item
                if on_progress is not None:
                    try:
                        on_progress(item)
                    except Exception:
                        pass
                if str(item.get("error") or "").strip():
                    raise OllamaError(str(item["error"])[:200])
                if str(item.get("status") or "").strip().lower() == "success":
                    return item
    except OllamaError:
        raise
    except Exception as e:
        raise OllamaError(f"model download failed: {type(e).__name__}") from None
    raise OllamaError("model download ended without a success confirmation; "
                      "nothing can be claimed as installed")


def delete(name: str) -> bool:
    """Remove one installed model. Returns True only after an OK answer."""
    model = _valid_model(name)
    _request("/api/delete", method="DELETE", payload={"name": model})
    return True


def running() -> list[dict]:
    """Models Ollama currently has loaded, with their reported memory use."""
    data = _request("/api/ps")
    out = []
    for raw in data.get("models") or []:
        if not isinstance(raw, dict):
            continue
        out.append({
            "name": str(raw.get("name") or "")[:128],
            "size": int(raw.get("size") or 0),
            "size_vram": int(raw.get("size_vram") or 0),
            "expires_at": str(raw.get("expires_at") or "")[:40],
        })
    return out


def resources() -> dict:
    """Model memory plus optional host CPU/RAM. All numbers are best effort."""
    loaded = running()
    result = {
        "loaded": loaded,
        "model_bytes": sum(m["size"] for m in loaded),
        "vram_bytes": sum(m["size_vram"] for m in loaded) or None,
        "system_ram_available_bytes": None,
        "cpu_percent": None,
        "note": "VRAM is what Ollama reports as loaded; GPU utilisation is not exposed.",
    }
    try:
        import psutil  # already a dependency; optional here so core stays light
        result["system_ram_available_bytes"] = int(psutil.virtual_memory().available)
        result["cpu_percent"] = float(psutil.cpu_percent(interval=None))
    except Exception:
        pass
    return result


def set_active_model(name: str) -> str:
    """Point the existing OpenAI-compatible Ollama provider at this model."""
    model = _valid_model(name)
    config_manager.save_provider_config(PROVIDER_ID, {"model": model})
    return model


def set_default(category: str, name: str, *, check_installed: bool = True) -> str:
    """Assign a model to a job category and return the model name."""
    key = str(category or "").strip().lower()
    if key not in CATEGORIES:
        raise OllamaError(f"unknown model category '{key[:40]}'")
    model = _valid_model(name)
    if check_installed and model not in {m["name"] for m in models()}:
        raise OllamaError(f"{model} is not installed here; download it first")
    defaults = dict(config()["defaults"])
    defaults[key] = model
    config_manager.save_plugin_config(NAMESPACE, {"defaults": defaults})
    if key == "general":
        set_active_model(model)
    return model


def status() -> dict:
    """A redacted summary for the plugin, panel and docs. Never raises."""
    cfg = config()
    data = {
        "base_url": cfg["base_url"],
        "host": _host_of(cfg["base_url"]),
        "local_only": cfg["local_only"],
        "timeout": cfg["timeout"],
        "reachable": False,
        "models": 0,
        "loaded": 0,
        "defaults": dict(cfg["defaults"]),
        "parameters": dict(cfg["parameters"]),
        "categories": list(CATEGORIES),
    }
    try:
        data["models"] = len(models())
        data["reachable"] = True
    except OllamaError as e:
        data["error"] = str(e)[:200]
    try:
        data["loaded"] = len(running())
    except OllamaError:
        pass
    return data
