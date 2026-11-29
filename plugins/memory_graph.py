"""Personal knowledge graph: remember typed facts, connect them and see the map.

Deletion is parked behind ``core.confirm`` every time. The graph store itself is
local, Qt-free and never sends anything to a model or a network service.
"""
from __future__ import annotations

import json

from core import access_policy, confirm, memory_graph as graph, outcome

PLUGIN = {
    "name": "memory_graph",
    "description": (
        "Store a typed fact about a project, decision, document, task, device or person; "
        "connect two facts; find what is known; or draw the knowledge graph. Use for "
        "'remember that the motor project uses a 12V supply', 'link the motor decision to "
        "the project', 'what do you know about X', 'show my knowledge graph' and 'forget X'. "
        "Use recall_memory instead for the old flat fact store."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["remember", "relate", "find", "graph",
                                                  "stats", "forget", "neighbors"],
                       "description": "remember (default), relate, find, graph, stats, forget, neighbors"},
            "name": {"type": "STRING", "description": "Name of the fact or entity"},
            "kind": {"type": "STRING", "description": "Type, e.g. project, decision, document, task"},
            "detail": {"type": "STRING", "description": "Short detail, or JSON object of properties"},
            "source": {"type": "STRING", "description": "Where this came from (recorded as provenance)"},
            "from_id": {"type": "STRING", "description": "Entity id at one end of a relation"},
            "to_id": {"type": "STRING", "description": "Entity id at the other end"},
            "relation": {"type": "STRING", "description": "Relationship kind, e.g. part_of"},
            "query": {"type": "STRING", "description": "Text to search for"},
            "entity_id": {"type": "STRING", "description": "Entity id for neighbors or forget"},
        },
        "required": [],
    },
}


def _properties(raw: str) -> dict:
    text = str(raw or "").strip()
    if not text:
        return {}
    if text.startswith("{"):
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"detail": text}


def _show(player, title: str, text: str) -> None:
    if player:
        try:
            player.show_content(title, text[:4000])
        except Exception:
            pass


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    action = str(params.get("action") or "remember").strip().lower()
    trusted = access_policy.current_source()
    try:
        if action == "remember":
            name = str(params.get("name") or "").strip()
            if not name:
                return outcome.ask("memory_graph", "What should I remember?")
            entity = graph.add_entity(
                name, str(params.get("kind") or "note"),
                _properties(params.get("detail")),
                source=str(params.get("source") or trusted))
            return outcome.done("memory_remember", id=entity["id"],
                                type=entity["type"])

        if action == "relate":
            a, b = str(params.get("from_id") or ""), str(params.get("to_id") or "")
            if not a or not b:
                return outcome.ask("memory_graph", "Which two facts should I connect?")
            rel = graph.add_relation(a, b, str(params.get("relation") or "related_to"),
                                     source=str(params.get("source") or trusted))
            return outcome.done("memory_relate", id=rel["id"], kind=rel["kind"])

        if action == "find":
            rows = graph.search(str(params.get("query") or ""), limit=12)
            text = "\n".join(f"{r['id']}  [{r['type']}] {r['name']}" for r in rows) \
                or "Nothing in the knowledge graph matched that."
            _show(player, "What I know", text)
            return outcome.done("memory_find", matches=len(rows))

        if action == "neighbors":
            eid = str(params.get("entity_id") or "")
            if not eid:
                return outcome.ask("memory_graph", "Which fact should I look around?")
            rows = graph.neighbors(eid)
            text = "\n".join(f"{r['relation']['kind']} -> {r['entity']['name']}" for r in rows) \
                or "No connections recorded."
            _show(player, "Connected facts", text)
            return outcome.done("memory_neighbors", count=len(rows))

        if action == "graph":
            snap = graph.snapshot()
            shown = False
            if player:
                try:
                    show_graph = getattr(player, "show_graph", None)
                    if callable(show_graph):
                        show_graph(snap)
                        shown = True
                except Exception:
                    shown = False
            if not shown:
                _show(player, "Knowledge graph",
                      "\n".join(f"{n['label']} [{n['type']}]" for n in snap["nodes"]) or "empty")
            return outcome.done("memory_graph", nodes=len(snap["nodes"]),
                                edges=len(snap["edges"]), on_screen=str(shown).lower())

        if action == "stats":
            data = graph.stats()
            _show(player, "Memory graph", json.dumps(data, ensure_ascii=False, indent=1)[:2000])
            return outcome.done("memory_stats", entities=data["entities"],
                                relations=data["relations"])

        if action in ("forget", "remove", "delete"):
            eid = str(params.get("entity_id") or params.get("name") or "").strip()
            if not eid:
                return outcome.ask("memory_graph", "Which fact should I forget?")
            entity = graph.get_entity(eid)
            if entity is None:
                matches = graph.search(eid, limit=1)
                entity = matches[0] if matches else None
            if entity is None:
                return outcome.failed("memory_forget", "no such fact was found")

            def work():
                removed = graph.remove_entity(entity["id"])
                return outcome.done("memory_forget", removed=str(bool(removed)).lower())

            return confirm.request(
                key=f"memory:forget:{entity['id']}",
                title="Forget this fact?",
                detail=f"{entity['name']} and all its connections will be removed.",
                run=work)

        return outcome.failed("memory_graph", "unknown action", action=action)
    except Exception as e:
        return outcome.failed("memory_graph", f"{type(e).__name__}: {e}")
