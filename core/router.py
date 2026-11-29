"""Task → capability → model routing across configured providers.

WHY THIS EXISTS
    ``core.ollama`` stores a model per job category, but nothing read those
    defaults: a user could set "vision = llava" and the app still asked whatever
    model happened to be in the provider panel. ``core.gemini`` had a fixed
    sidecar and the pipeline had a fixed LLM slot. This module is the missing
    decision point: given a *task*, it says which provider/model should answer,
    why, and what to try when that one is unavailable.

WHAT "CAPABILITY" MEANS HERE
    Two different kinds of claim, kept apart on purpose:

    * HARD gates — ``vision``, ``tools``, ``embeddings``, ``grounded_search``.
      These are only true when a provider declaration or the model itself says
      so. Unknown is NOT treated as yes: a model that does not report vision is
      never handed an image on the strength of its name.
    * SOFT categories — general, reasoning, coding, documents, summarization.
      A language model can attempt all of them, so they rank candidates rather
      than gate them. A user's per-category Ollama default ranks first.

    Network capability checks are cached for a short while and bounded to a
    couple of seconds, so routing never becomes a blocking model call.

NO NEW DEPENDENCY, NO QUIET EXTERNAL TRAFFIC
    Standard library plus the existing config manager and provider registry.
    Ollama is queried only at its configured address, loopback by default.
    Nothing here sends a prompt, a file or a key anywhere.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from core import ollama
from memory import config_manager

OLLAMA_SERVICE = ollama.PROVIDER_ID   # "openai_compat@ollama"

# Tasks the rest of the app asks for. The category is the key used in
# plugin_config["ollama_manager"]["defaults"]; the requirements are hard gates.
TASKS: dict[str, dict[str, Any]] = {
    "conversation":  {"category": "general",      "requires": ("chat",)},
    "general":       {"category": "general",      "requires": ("chat",)},
    "fast":          {"category": "general",      "requires": ("chat",)},
    "reasoning":     {"category": "reasoning",    "requires": ("chat",)},
    "coding":        {"category": "coding",       "requires": ("chat",)},
    "documents":     {"category": "documents",    "requires": ("chat",)},
    "summarization": {"category": "summarization","requires": ("chat",)},
    "vision":        {"category": "vision",       "requires": ("vision",)},
    "embeddings":    {"category": "embeddings",   "requires": ("embeddings",)},
    "tools":         {"category": "tools",        "requires": ("tools",)},
    "search":        {"category": "documents",    "requires": ("grounded_search",)},
}

# Which task a one-shot Gemini tier corresponds to. SEARCH is deliberately
# excluded from provider routing: only Google's REST models return grounding
# metadata, so a provider answer without sources would be a fabrication.
TIER_TASK = {"fast": "fast", "smart": "reasoning", "search": "search"}

_CAP_CACHE: dict[tuple[str, str], tuple[float, bool]] = {}
_CAP_TTL = 60.0
_MAX_PLAN = 6


@dataclass(frozen=True)
class Candidate:
    """One provider/model that may answer a task."""
    provider: str
    model: str
    source: str
    capable: bool
    reason: str

    def as_dict(self) -> dict:
        return {"provider": self.provider, "model": self.model,
                "source": self.source, "capable": self.capable,
                "reason": self.reason}


def normalise_task(task: str) -> str:
    value = str(task or "").strip().lower().replace("-", "_").replace(" ", "_")
    return value if value in TASKS else "general"


def category(task: str) -> str:
    return TASKS[normalise_task(task)]["category"]


def _declared_capabilities(provider_id: str) -> dict:
    """What the provider module and its catalog entry claim. Never raises."""
    try:
        from providers import registry
        decl = registry.get_declaration(provider_id) or {}
        entry = registry.catalog_entry(provider_id) or {}
        caps = dict(decl.get("caps") or {})
        caps.update(entry.get("caps") or {})
        return caps
    except Exception:
        return {}


def _is_llm(provider_id: str) -> bool:
    """Whether a service id names a language model rather than a voice or engine."""
    from providers import registry
    if registry.split_id(provider_id)[0] == "openai_compat":
        return True
    decl = _declared_capabilities(provider_id)
    return bool(decl.get("llm")) or registry.split_id(provider_id)[0] in (
        "anthropic", "gemini", "llm", "local_llm")


def _model_capable(provider_id: str, model: str, requirement: str) -> tuple[bool, str]:
    """One hard capability check, cached. Unknown never means yes."""
    if requirement == "chat":
        return _is_llm(provider_id), "a language-model service" if _is_llm(provider_id) \
            else "not a language-model service"

    key = (provider_id, model)
    now = time.monotonic()
    cached = _CAP_CACHE.get(key)
    if cached and now - cached[0] < _CAP_TTL:
        return cached[1], "reported by the model" if cached[1] else \
            "the model did not report this capability"

    value = False
    if provider_id == OLLAMA_SERVICE and model:
        try:
            caps = ollama.capabilities(model)
            value = caps.get(requirement) is True
        except Exception:
            value = False
    else:
        caps = _declared_capabilities(provider_id)
        value = caps.get(requirement) is True
    _CAP_CACHE[key] = (now, value)
    return value, "reported by the provider" if value else \
        "the provider did not report this capability"


def _stored_providers() -> list[str]:
    """Service ids that have stored settings, in insertion order. No secrets."""
    try:
        creds = (config_manager.get_providers().get("creds") or {})
        return [str(pid) for pid in creds if isinstance(pid, str)]
    except Exception:
        return []


def ollama_default(task: str, cfg: dict | None = None) -> str:
    """The model the user assigned to this task's category, or ''.

    Reads only the manager's stored defaults. It does not ping Ollama and does
    not fall back to a model mentioned in a prompt — an unset default stays unset.
    """
    settings = cfg if isinstance(cfg, dict) else ollama.config()
    defaults = settings.get("defaults")
    if not isinstance(defaults, dict):
        return ""
    return str(defaults.get(category(task)) or "").strip()


def plan(task: str = "general", *, cfg: dict | None = None,
         capability_checks: bool = True) -> list[Candidate]:
    """Ranked provider/model candidates for a task.

    Preference order: a service chosen for this exact job, the user's Ollama
    category default, then every other configured language-model service. A
    candidate with an unmet hard capability is returned with ``capable=False``
    so a UI can explain why it was skipped — it is never placed first.
    """
    task = normalise_task(task)
    required = TASKS[task]["requires"]
    settings = cfg if isinstance(cfg, dict) else ollama.config()
    providers: list[tuple[str, str, str]] = []

    def add(provider_id: str, model: str, source: str) -> None:
        provider_id = str(provider_id or "").strip()
        if not provider_id:
            return
        if any(p == provider_id for p, _, _ in providers):
            return
        providers.append((provider_id, str(model or "").strip(), source))

    try:
        if task == "coding":
            add(config_manager.get_coding_provider(), "", "chosen for coding")
        add(config_manager.get_sidecar_provider(), "", "chosen for side calls")
    except Exception:
        pass

    default_model = ollama_default(task, settings)
    if default_model:
        add(OLLAMA_SERVICE, default_model, "Ollama category default")

    for pid in _stored_providers():
        add(pid, "", "configured provider")

    out: list[Candidate] = []
    for pid, model, source in providers[:_MAX_PLAN]:
        capable = True
        reason = source
        if capability_checks:
            for need in required:
                ok, why = _model_capable(pid, model, need)
                if not ok:
                    capable = False
                    reason = f"{source}; skipped: {why} ({need})"
                    break
        out.append(Candidate(pid, model, source, capable, reason))

    # Capable candidates keep their preference order; skipped ones sink to the
    # bottom so a caller that just takes [0] cannot accidentally use one.
    return [c for c in out if c.capable] + [c for c in out if not c.capable]


def recommend(task: str = "general", *, cfg: dict | None = None) -> Candidate | None:
    """The first capable candidate, or None when nothing qualifies."""
    for candidate in plan(task, cfg=cfg):
        if candidate.capable:
            return candidate
    return None


def config_for(provider_id: str, task: str, cfg: dict | None,
               *, cfg_ollama: dict | None = None) -> dict:
    """A copy of a provider's settings with this task's default model applied.

    This is how a stored ``defaults['vision'] = 'llava:7b'`` reaches an actual
    call. The original dict is never mutated, so the panel's stored provider
    config stays exactly what the user typed.
    """
    out = dict(cfg or {})
    if str(provider_id or "").strip() != OLLAMA_SERVICE:
        return out
    model = ollama_default(task, cfg_ollama)
    if model:
        out["model"] = model
    return out


def status(*, cfg: dict | None = None) -> dict:
    """Redacted routing summary for the console and integration dashboard."""
    settings = cfg if isinstance(cfg, dict) else ollama.config()
    defaults = settings.get("defaults") if isinstance(settings.get("defaults"), dict) else {}
    return {
        "ollama_service": OLLAMA_SERVICE,
        "tasks": sorted(TASKS),
        "defaults": {k: str(v) for k, v in defaults.items() if k in ollama.CATEGORIES},
        "configured_providers": _stored_providers(),
        "note": "Unknown hard capabilities are never treated as yes.",
    }


def clear_cache() -> None:
    """Forget cached capability answers (settings testers and tests)."""
    _CAP_CACHE.clear()
