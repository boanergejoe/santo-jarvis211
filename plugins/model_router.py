"""Inspect which provider and model would answer each kind of request.

Read-only: this plugin never changes a setting and never makes a model call.
It exposes the decisions in ``core.router`` so the user can see why a task went
to a particular model — and why a model was skipped. Changes to defaults belong
to ``ollama_manager`` and still need an on-screen Yes.
"""
from __future__ import annotations

from core import outcome, router

PLUGIN = {
    "name": "model_router",
    "description": (
        "Explain model routing. Use for 'which model handles coding', 'show my "
        "model routing', 'why was that model skipped', 'which model would read "
        "an image' or 'list task defaults'. Read-only: changing a default is an "
        "ollama_manager action and needs an on-screen Yes."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "plan", "recommend"]},
            "task": {"type": "STRING",
                     "description": "conversation | general | fast | reasoning | coding | documents | summarization | vision | embeddings | tools | search"},
        },
        "required": [],
    },
}


def _show(player, title: str, text: str) -> None:
    if player is not None:
        try:
            player.show_content(title, text[:4000])
        except Exception:
            pass


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = dict(parameters or {})
    action = str(params.get("action") or "status").strip().lower()
    try:
        if action == "status":
            info = router.status()
            lines = [f"Ollama service: {info['ollama_service']}"]
            lines += [f"{k}: {v}" for k, v in sorted(info["defaults"].items())]
            _show(player, "Model routing", "\n".join(lines))
            return outcome.done("model_router_status",
                                defaults=len(info["defaults"]),
                                providers=len(info["configured_providers"]))

        task = router.normalise_task(params.get("task") or "general")
        candidates = router.plan(task)
        usable = [c for c in candidates if c.capable]
        lines = [f"{c.provider} · {c.model or 'panel model'} · {c.reason}"
                 for c in candidates]
        _show(player, f"Routing · {task}", "\n".join(lines) or "No candidates.")

        if action == "plan":
            return outcome.done("model_router_plan", task=task,
                                candidates=len(candidates),
                                capable=len(usable))
        if action == "recommend":
            if not usable:
                return outcome.failed("model_router_recommend",
                                      f"no provider reports the capabilities needed for {task}",
                                      task=task)
            first = usable[0]
            return outcome.done("model_router_recommend", task=task,
                                provider=first.provider,
                                model=first.model or None,
                                reason=first.source)
        return outcome.failed("model_router", f"unknown action '{action[:40]}'")
    except Exception as e:
        return outcome.failed("model_router", f"the routing check failed: {e}")
