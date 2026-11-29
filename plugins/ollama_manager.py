"""Manage the local Ollama runtime from the assistant.

Reads are instant and bounded. Downloads, deletions, default changes and
configuration are parked behind ``core.confirm.request``: a model cannot grant
itself permission by adding ``confirmed=yes``. Slow downloads run on the
confirmation worker thread and report through the thread-safe ``player``
methods; this plugin creates no Qt object.
"""
from __future__ import annotations

import time

from core import confirm, ollama, outcome

PLUGIN = {
    "name": "ollama_manager",
    "description": (
        "Manage local Ollama models. Use for 'is Ollama running', 'list installed "
        "models', 'show model details', 'check what a model can do', 'download/pull "
        "a model', 'delete a model', 'switch to model X', 'set the default model for "
        "vision/coding', 'configure Ollama' and 'show model memory use'. Downloads, "
        "deletions and changes always need an on-screen Yes. Never sends model "
        "prompts or files anywhere; it only talks to the configured Ollama server."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["status", "models", "show", "capabilities",
                                "resources", "pull", "delete", "switch",
                                "set_default", "configure", "test"]},
            "model": {"type": "STRING", "description": "Ollama model name, e.g. qwen3:8b."},
            "category": {"type": "STRING",
                         "description": "general | reasoning | coding | documents | vision | embeddings | tools | summarization"},
            "base_url": {"type": "STRING", "description": "Native Ollama API URL, default http://127.0.0.1:11434."},
            "timeout": {"type": "NUMBER", "description": "Connection timeout in seconds."},
            "local_only": {"type": "BOOLEAN", "description": "Refuse non-loopback hosts unless false."},
            "parameters": {"type": "OBJECT", "description": "Supported Ollama sampling parameters to store."},
        },
        "required": [],
    },
}


def _log(player, text: str) -> None:
    if player is not None:
        try:
            player.write_log(f"S.A.N.T.O: {' '.join(str(text).split())[:160]}")
        except Exception:
            pass


def _show(player, title: str, text: str) -> None:
    if player is not None:
        try:
            player.show_content(title, text[:4000])
        except Exception:
            pass


def _gate(title: str, detail: str, key_prefix: str, work) -> str:
    key = f"{key_prefix}:{time.monotonic_ns()}"
    return confirm.request(key=key, title=title, detail=detail[:400], run=work)


def _read(action: str, params: dict, player=None) -> str:
    try:
        if action in ("status", "test"):
            info = ollama.status()
            if action == "test":
                ok = ollama.ping()
                return outcome.done("ollama_test", reachable=ok,
                                    host=info["host"])
            _show(player, "Ollama", "\n".join(
                f"{k}: {v}" for k, v in info.items() if k != "parameters"))
            return outcome.done("ollama_status", reachable=info["reachable"],
                                host=info["host"], models=info["models"],
                                loaded=info["loaded"], defaults=len(info["defaults"]))

        if action == "models":
            rows = ollama.models()
            lines = [f"{m['name']} · {m['parameters'] or '?'} · "
                     f"{m['quantization'] or '?'}" for m in rows]
            _show(player, "Ollama models", "\n".join(lines[:100]) or "No models installed.")
            return outcome.done("ollama_models", count=len(rows),
                                models=", ".join(m["name"] for m in rows[:8]))

        name = ollama._valid_model(params.get("model"))

        if action == "show":
            info = ollama.show(name)
            details = info.get("details") if isinstance(info.get("details"), dict) else {}
            caps = info.get("capabilities") if isinstance(info.get("capabilities"), list) else []
            _show(player, f"Ollama · {name}", "\n".join(
                f"{k}: {v}" for k, v in details.items()))
            return outcome.done("ollama_show", model=name,
                                family=str(details.get("family") or "unknown"),
                                capabilities=",".join(str(c) for c in caps) or "unreported")

        if action == "capabilities":
            caps = ollama.capabilities(name)
            def word(value):
                return "yes" if value is True else ("no" if value is False else "unknown")
            return outcome.done("ollama_capabilities", model=name,
                                tools=word(caps["tools"]), vision=word(caps["vision"]),
                                structured=word(caps["structured"]))

        if action == "resources":
            res = ollama.resources()
            return outcome.done("ollama_resources", loaded=len(res["loaded"]),
                                model_bytes=res["model_bytes"],
                                vram_bytes=res["vram_bytes"] or 0,
                                ram_available_bytes=res["system_ram_available_bytes"] or 0)

        return outcome.failed("ollama_manager", f"unknown action '{action[:40]}'")
    except ollama.OllamaError as e:
        return outcome.failed("ollama_manager", str(e))
    except Exception as e:
        return outcome.failed("ollama_manager", f"the request failed: {e}")


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = dict(parameters or {})
    action = str(params.get("action") or "status").strip().lower()

    if action in ("status", "test", "models", "show", "capabilities", "resources"):
        return _read(action, params, player)

    try:
        if action == "pull":
            model = ollama._valid_model(params.get("model"))
            def progress(item):
                status = str(item.get("status") or "").strip()
                if status:
                    _log(player, f"pulling {model}: {status[:100]}")

            def work():
                try:
                    ollama.pull(model, progress)
                    return outcome.done("ollama_pull", model=model,
                                        verified="Ollama reported success")
                except Exception as e:
                    return outcome.failed("ollama_pull", str(e), model=model)

            return _gate(f"Download {model}?",
                         "This downloads model weights from Ollama to this computer.",
                         "ollama-pull", work)

        if action == "delete":
            model = ollama._valid_model(params.get("model"))

            def work():
                try:
                    ollama.delete(model)
                    return outcome.done("ollama_delete", model=model)
                except Exception as e:
                    return outcome.failed("ollama_delete", str(e), model=model)

            return _gate(f"Delete {model}?",
                         "The model weights will be removed from this computer.",
                         "ollama-delete", work)

        if action in ("switch", "set_default"):
            model = ollama._valid_model(params.get("model"))
            category = "general" if action == "switch" else str(
                params.get("category") or "general").strip().lower()

            def work():
                try:
                    ollama.set_default(category, model)
                    return outcome.done("ollama_default", model=model, category=category)
                except Exception as e:
                    return outcome.failed("ollama_default", str(e), model=model)

            return _gate(f"Use {model} for {category}?",
                         "This changes the default model for that kind of task.",
                         "ollama-default", work)

        if action == "configure":
            values = {
                key: params[key] for key in
                ("base_url", "timeout", "local_only", "parameters") if key in params
            }
            if not values:
                return outcome.failed("ollama_manager",
                                      "say what to change: base_url, timeout, local_only or parameters")

            def work():
                try:
                    ollama.save_config(values)
                    return outcome.done("ollama_config", fields=",".join(values))
                except Exception as e:
                    return outcome.failed("ollama_config", str(e))

            return _gate("Change Ollama settings?",
                         "This changes where S.A.N.T.O looks for Ollama and how it "
                         "calls it.", "ollama-config", work)

        return outcome.failed("ollama_manager", f"unknown action '{action[:40]}'")
    except ollama.OllamaError as e:
        return outcome.failed("ollama_manager", str(e))
    except Exception as e:
        return outcome.failed("ollama_manager", f"the request failed: {e}")
