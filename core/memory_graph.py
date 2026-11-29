"""core/memory_graph.py — typed personal memory with relationships and provenance.

WHY THIS IS NOT ``memory/long_term.json``
    The existing fact store is a flat ``category/key -> value`` dictionary with
    lexical recall. Its update path drops metadata and its trim path deletes the
    oldest entries, so it cannot hold "this decision came from that project and
    was confirmed by the user on this date". This module owns that shape instead,
    in its own atomic file, and does not touch the fact store — old memories keep
    working unchanged.

WHAT IS STORED
    An entity has a type, a name, bounded properties and a bounded provenance
    list. A relationship joins two entities with a kind and its own provenance.
    Every write records where the information came from; a fact with no source
    is marked ``unattributed`` rather than pretending to be verified.

PRIVACY
    Text that looks like a token, password or API key is redacted before it is
    written. No network call, no model call, no Qt object. Read-only views emit
    plain ``nodes`` / ``edges`` dictionaries suitable for the existing QPainter
    network renderer and for a bounded phone message.

The action layer owns confirmation. Destructive operations are exposed through
a plugin that parks them behind ``core.confirm``; this module is the store.
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from pathlib import Path

from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
GRAPH_PATH = BASE_DIR / "memory" / "knowledge_graph.json"

MAX_ENTITIES = 4000
MAX_RELATIONS = 12000
MAX_PROPERTIES = 40
MAX_PROVENANCE = 20
_VALUE_CAP = 2000
_NAME_CAP = 200

_SECRET = re.compile(r"(?i)\b(token|secret|password|api[_-]?key|apikey|authorization)\s*[=:]\s*[^\s,;]+")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+")
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_LOCK = threading.RLock()

# Common types are named here so callers do not invent a new spelling for the
# same thing. An unknown type is still accepted — this is a hint, not a schema.
TYPES = ("person", "project", "decision", "document", "task", "device",
         "tool", "topic", "place", "event", "note")


def set_path(path: Path | str) -> None:
    """Point persistence at another file. Intended for isolated tests."""
    global GRAPH_PATH
    with _LOCK:
        GRAPH_PATH = Path(path)


def _clean(value, cap: int = _VALUE_CAP) -> str:
    text = " ".join(str(value or "").split())
    text = _BEARER.sub("Bearer [redacted]",
                       _SECRET.sub(lambda m: m.group(1) + "=[redacted]", text))
    return text[:cap]


def _empty() -> dict:
    return {"version": 1, "updated": time.time(), "entities": {}, "relations": {}}


def _load() -> dict:
    data = read_json(GRAPH_PATH, None)
    if not isinstance(data, dict) or not isinstance(data.get("entities"), dict):
        return _empty()
    data.setdefault("relations", {})
    if not isinstance(data["relations"], dict):
        data["relations"] = {}
    return data


def _save(doc: dict) -> None:
    doc["updated"] = time.time()
    write_json(GRAPH_PATH, doc)


def new_id(prefix: str = "e") -> str:
    return f"{prefix}{time.strftime('%m%d')}{secrets.token_hex(3)}"


def _check_id(value: str) -> str:
    value = str(value or "").strip()
    if not _TOKEN.match(value):
        raise ValueError("invalid id")
    return value


def _provenance(source, at: float | None = None) -> dict:
    return {"kind": _clean(source, 40) or "unattributed",
            "at": float(at or time.time())}


# ── entities ──────────────────────────────────────────────────────────────────
def add_entity(name: str, kind: str = "note", properties: dict | None = None,
               source: str = "user", entity_id: str = "") -> dict:
    """Create one entity and return a copy. Raises on a bad id or a full graph."""
    name = _clean(name, _NAME_CAP)
    if not name:
        raise ValueError("an entity needs a name")
    eid = _check_id(entity_id) if entity_id else new_id()
    kind = _clean(kind, 40) or "note"
    props = {}
    for key, value in (properties or {}).items():
        if len(props) >= MAX_PROPERTIES:
            break
        props[_clean(key, 60)] = _clean(value)
    with _LOCK:
        doc = _load()
        if eid in doc["entities"]:
            raise ValueError("that entity id already exists")
        if len(doc["entities"]) >= MAX_ENTITIES:
            raise ValueError("the memory graph is full")
        now = time.time()
        entity = {"id": eid, "name": name, "type": kind, "properties": props,
                  "created": now, "updated": now,
                  "provenance": [_provenance(source, now)]}
        doc["entities"][eid] = entity
        _save(doc)
        return dict(entity)


def get_entity(eid: str) -> dict | None:
    with _LOCK:
        return (_load()["entities"].get(_check_id(eid)) or None)


def update_entity(eid: str, properties: dict | None = None, *,
                  name: str | None = None, source: str = "user") -> dict | None:
    """Merge bounded properties and append one provenance record."""
    with _LOCK:
        doc = _load()
        entity = doc["entities"].get(_check_id(eid))
        if entity is None:
            return None
        for key, value in (properties or {}).items():
            entity["properties"][_clean(key, 60)] = _clean(value)
        if len(entity["properties"]) > MAX_PROPERTIES:
            entity["properties"] = dict(list(entity["properties"].items())[-MAX_PROPERTIES:])
        if name is not None:
            entity["name"] = _clean(name, _NAME_CAP) or entity["name"]
        entity["provenance"] = (entity.get("provenance") or [])[-MAX_PROVENANCE + 1:]
        entity["provenance"].append(_provenance(source))
        entity["updated"] = time.time()
        _save(doc)
        return dict(entity)


def remove_entity(eid: str) -> bool:
    """Delete an entity AND every relationship that pointed at it."""
    with _LOCK:
        doc = _load()
        eid = _check_id(eid)
        if doc["entities"].pop(eid, None) is None:
            return False
        for rid, rel in list(doc["relations"].items()):
            if rel.get("from") == eid or rel.get("to") == eid:
                doc["relations"].pop(rid, None)
        _save(doc)
        return True


def entities(kind: str = "", limit: int = 200) -> list[dict]:
    with _LOCK:
        doc = _load()
        rows = list(doc["entities"].values())
    if kind:
        rows = [row for row in rows if row.get("type") == _clean(kind, 40)]
    return sorted(rows, key=lambda e: e.get("updated", 0), reverse=True)[:limit]


# ── relationships ─────────────────────────────────────────────────────────────
def add_relation(from_id: str, to_id: str, kind: str = "related_to",
                 properties: dict | None = None, source: str = "user") -> dict:
    """Relate two existing entities. Repeated identical relations are reused."""
    a, b = _check_id(from_id), _check_id(to_id)
    kind = _clean(kind, 60) or "related_to"
    with _LOCK:
        doc = _load()
        if a not in doc["entities"] or b not in doc["entities"]:
            raise ValueError("both entities must exist")
        for existing in doc["relations"].values():
            if (existing.get("from"), existing.get("to"), existing.get("kind")) == (a, b, kind):
                return dict(existing)
        if len(doc["relations"]) >= MAX_RELATIONS:
            raise ValueError("the memory graph is full")
        props = {_clean(k, 60): _clean(v) for k, v in (properties or {}).items()}
        rid = new_id("r")
        rel = {"id": rid, "from": a, "to": b, "kind": kind, "properties": props,
               "created": time.time(),
               "provenance": [_provenance(source)]}
        doc["relations"][rid] = rel
        _save(doc)
        return dict(rel)


def remove_relation(rid: str) -> bool:
    with _LOCK:
        doc = _load()
        if doc["relations"].pop(_check_id(rid), None) is None:
            return False
        _save(doc)
        return True


def relations(from_id: str = "", to_id: str = "", kind: str = "",
              limit: int = 400) -> list[dict]:
    with _LOCK:
        rows = list(_load()["relations"].values())
    if from_id:
        rows = [r for r in rows if r.get("from") == _check_id(from_id)]
    if to_id:
        rows = [r for r in rows if r.get("to") == _check_id(to_id)]
    if kind:
        rows = [r for r in rows if r.get("kind") == _clean(kind, 60)]
    return rows[:limit]


def neighbors(eid: str, limit: int = 50) -> list[dict]:
    """Entities directly connected to ``eid``, with the connecting relation."""
    eid = _check_id(eid)
    out = []
    with _LOCK:
        doc = _load()
        for rel in doc["relations"].values():
            other = None
            if rel.get("from") == eid:
                other = rel.get("to")
            elif rel.get("to") == eid:
                other = rel.get("from")
            if other and other in doc["entities"]:
                out.append({"entity": dict(doc["entities"][other]),
                            "relation": dict(rel)})
    return out[:limit]


def search(query: str, limit: int = 20) -> list[dict]:
    """Small lexical search over names and properties. No model, no embedding."""
    words = [w.lower() for w in re.findall(r"[^\W_]+", str(query or ""), re.UNICODE) if len(w) > 1]
    if not words:
        return []
    with _LOCK:
        rows = list(_load()["entities"].values())
    scored = []
    for row in rows:
        haystack = " ".join([row.get("name", ""), row.get("type", ""),
                             *[str(v) for v in (row.get("properties") or {}).values()]]).lower()
        hits = sum(1 for word in words if word in haystack)
        if hits:
            scored.append((hits, row))
    scored.sort(key=lambda pair: (pair[0], pair[1].get("updated", 0)), reverse=True)
    return [dict(row) for _, row in scored[:limit]]


# ── views ─────────────────────────────────────────────────────────────────────
def snapshot(max_nodes: int = 80, max_edges: int = 160) -> dict:
    """Plain nodes/edges for the visual graph. Bounded for a phone message."""
    with _LOCK:
        doc = _load()
        rows = sorted(doc["entities"].values(),
                      key=lambda e: e.get("updated", 0), reverse=True)[:max_nodes]
        keep = {row["id"] for row in rows}
        edges = [rel for rel in doc["relations"].values()
                 if rel.get("from") in keep and rel.get("to") in keep][:max_edges]
    return {
        "nodes": [{"id": e.get("id", ""), "label": e.get("name", "")[:60],
                   "type": e.get("type", "note")} for e in rows],
        "edges": [{"from": r.get("from", ""), "to": r.get("to", ""),
                   "kind": r.get("kind", "")} for r in edges],
    }


def stats() -> dict:
    with _LOCK:
        doc = _load()
    types: dict[str, int] = {}
    for row in doc["entities"].values():
        key = row.get("type", "note")
        types[key] = types.get(key, 0) + 1
    return {"entities": len(doc["entities"]), "relations": len(doc["relations"]),
            "types": types, "path": str(GRAPH_PATH), "updated": doc.get("updated", 0)}
