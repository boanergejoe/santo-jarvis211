"""core/project_lab.py — persistent engineering projects, without a new memory system.

Project Lab documents are *work artifacts*, not long-term personal facts and not
a second task engine. They live in ``memory/project_lab`` next to the other
local data directories and are written atomically with the same helper the task
store uses. The action layer owns confirmation and model calls; this module only
owns document shape, persistence and bounded version history.

Every project has the twelve sections the engineering workspace needs: overview,
brief, plan, parts, files, ideas, CAD models, generated code, parts list,
engineering notes, testing results and version history.
"""
from __future__ import annotations

import copy
import re
import secrets
import threading
import time
from pathlib import Path

from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = BASE_DIR / "memory" / "project_lab"
PROJECTS_DIR = ROOT / "projects"
MODELS_DIR = ROOT / "models"
REPORTS_DIR = ROOT / "reports"
EXPORTS_DIR = ROOT / "exports"

_LOCK = threading.RLock()
_MAX_HISTORY = 24
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SECTIONS = (
    "overview", "brief", "plan", "parts", "files", "ideas", "models",
    "code", "parts_list", "engineering_notes", "testing_results",
)


def set_root(root: Path | str) -> None:
    """Point persistence at another root. Intended for isolated tests."""
    global ROOT, PROJECTS_DIR, MODELS_DIR, REPORTS_DIR, EXPORTS_DIR
    root = Path(root)
    with _LOCK:
        ROOT = root
        PROJECTS_DIR = root / "projects"
        MODELS_DIR = root / "models"
        REPORTS_DIR = root / "reports"
        EXPORTS_DIR = root / "exports"
        for path in (PROJECTS_DIR, MODELS_DIR, REPORTS_DIR, EXPORTS_DIR):
            path.mkdir(parents=True, exist_ok=True)


def ensure_root() -> None:
    for path in (PROJECTS_DIR, MODELS_DIR, REPORTS_DIR, EXPORTS_DIR):
        path.mkdir(parents=True, exist_ok=True)


def new_id() -> str:
    return f"p{time.strftime('%m%d')}{secrets.token_hex(3)}"


def _check_id(pid: str) -> str:
    pid = str(pid or "").strip()
    if not _ID_RE.match(pid):
        raise ValueError("invalid project id")
    return pid


def _path(pid: str) -> Path:
    ensure_root()
    return PROJECTS_DIR / f"{_check_id(pid)}.json"


def _empty(pid: str, title: str, request: str) -> dict:
    now = time.time()
    return {
        "id": pid,
        "title": title,
        "request": request,
        "created": now,
        "updated": now,
        "version": 1,
        "overview": "",
        "brief": {"summary": "", "requirements": [], "assumptions": [],
                  "open_questions": []},
        "plan": [],
        "parts": [],
        "files": [],
        "ideas": [],
        "models": {},
        "code": [],
        "parts_list": [],
        "engineering_notes": "",
        "testing_results": [],
        "version_history": [],
    }


def _compact_snapshot(doc: dict) -> dict:
    """A version snapshot that records decisions, not megabytes of mesh data."""
    models = {}
    for name, meta in (doc.get("models") or {}).items():
        if isinstance(meta, dict):
            models[name] = {k: v for k, v in meta.items()
                            if k in ("kind", "spec", "summary", "version", "validated")}
    return {
        "version": doc.get("version", 1),
        "overview": str(doc.get("overview") or "")[:2000],
        "brief": copy.deepcopy(doc.get("brief") or {}),
        "plan": copy.deepcopy(doc.get("plan") or []),
        "parts": copy.deepcopy(doc.get("parts") or [])[:50],
        "models": models,
        "parts_list": copy.deepcopy(doc.get("parts_list") or [])[:80],
        "engineering_notes": str(doc.get("engineering_notes") or "")[:4000],
        "testing_results": copy.deepcopy(doc.get("testing_results") or [])[-20:],
    }


def _history(doc: dict, summary: str) -> None:
    history = doc.setdefault("version_history", [])
    history.append({
        "version": doc.get("version", 1),
        "at": time.time(),
        "summary": str(summary or "updated")[:240],
        "snapshot": _compact_snapshot(doc),
    })
    if len(history) > _MAX_HISTORY:
        del history[:-_MAX_HISTORY]


def create(title: str, request: str = "", project_id: str = "",
           brief: dict | None = None, plan: list | None = None) -> dict:
    """Create a project document and return a deep copy."""
    title = str(title or "").strip()[:240]
    if not title:
        raise ValueError("a project needs a title")
    pid = _check_id(project_id) if project_id else new_id()
    with _LOCK:
        path = _path(pid)
        if path.exists():
            raise ValueError("that project id already exists")
        doc = _empty(pid, title, str(request or "")[:8000])
        if isinstance(brief, dict):
            doc["brief"].update(brief)
        if isinstance(plan, list):
            doc["plan"] = copy.deepcopy(plan)[:80]
        doc["overview"] = str((brief or {}).get("summary") or "")[:4000]
        doc["version_history"].append({
            "version": 1, "at": time.time(), "summary": "project created",
            "snapshot": _compact_snapshot(doc),
        })
        write_json(path, doc)
        return copy.deepcopy(doc)


def get(pid: str) -> dict | None:
    with _LOCK:
        data = read_json(_path(pid), None)
        return data if isinstance(data, dict) and data.get("id") else None


def require(pid: str) -> dict:
    doc = get(pid)
    if doc is None:
        raise ValueError("no such project")
    return doc


def all_projects() -> list[dict]:
    ensure_root()
    out = []
    with _LOCK:
        for path in sorted(PROJECTS_DIR.glob("*.json")):
            data = read_json(path, None)
            if isinstance(data, dict) and data.get("id"):
                out.append(data)
    return sorted(out, key=lambda d: d.get("updated", 0), reverse=True)


def summary(doc: dict) -> dict:
    doc = doc or {}
    models = doc.get("models") or {}
    return {
        "id": doc.get("id", ""),
        "title": doc.get("title", ""),
        "version": doc.get("version", 1),
        "updated": doc.get("updated", 0),
        "models": list(models.keys()) if isinstance(models, dict) else [],
        "brief": str((doc.get("brief") or {}).get("summary") or "")[:300],
    }


def update(pid: str, summary_text: str = "updated", **sections) -> dict:
    """Atomically replace named top-level sections and record a version."""
    allowed = {k: v for k, v in sections.items() if k in _SECTIONS}
    if not allowed and not str(summary_text or "").strip():
        raise ValueError("nothing to update")
    with _LOCK:
        doc = require(pid)
        for key, value in allowed.items():
            doc[key] = copy.deepcopy(value)
        doc["version"] = int(doc.get("version", 1)) + 1
        doc["updated"] = time.time()
        _history(doc, summary_text or f"updated {', '.join(allowed) or 'project'}")
        write_json(_path(pid), doc)
        return copy.deepcopy(doc)


def append(pid: str, section: str, item, summary_text: str = "added item") -> dict:
    """Append to a list section. Bounded sections never grow without limit."""
    if section not in ("parts", "files", "ideas", "code", "parts_list",
                       "plan", "testing_results"):
        raise ValueError("section is not a list")
    with _LOCK:
        doc = require(pid)
        items = doc.setdefault(section, [])
        if not isinstance(items, list):
            items = []
        items.append(copy.deepcopy(item))
        doc[section] = items[-200:]
        doc["version"] = int(doc.get("version", 1)) + 1
        doc["updated"] = time.time()
        _history(doc, summary_text)
        write_json(_path(pid), doc)
        return copy.deepcopy(doc)


def set_note(pid: str, text: str, summary_text: str = "engineering note") -> dict:
    return update(pid, summary_text, engineering_notes=str(text or "")[:20000])


def model_path(pid: str, name: str) -> Path:
    ensure_root()
    safe_pid = _check_id(pid)
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name or "model")).strip("._")[:80]
    folder = MODELS_DIR / safe_pid
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{safe_name or 'model'}.json"


def save_model(pid: str, name: str, spec: dict, parts: list[dict],
               summary_text: str = "", validated: bool | None = None) -> dict:
    """Store a mesh model beside the project and record its metadata in the doc."""
    name = str(name or "model").strip()[:80] or "model"
    data = {
        "name": name,
        "kind": str((spec or {}).get("kind") or "assembly"),
        "spec": copy.deepcopy(spec or {}),
        "parts": copy.deepcopy(parts or []),
        "created": time.time(),
    }
    with _LOCK:
        write_json(model_path(pid, name), data)
        doc = require(pid)
        meta = dict(doc.setdefault("models", {}).get(name) or {})
        meta.update({
            "kind": data["kind"],
            "spec": data["spec"],
            "summary": summary_text or f"{len(parts)} part(s)",
            "path": str(model_path(pid, name)),
            "version": int(meta.get("version", 0)) + 1,
            "created": data["created"],
        })
        if validated is not None:
            meta["validated"] = bool(validated)
        doc["models"][name] = meta
        doc["version"] = int(doc.get("version", 1)) + 1
        doc["updated"] = time.time()
        _history(doc, f"model {name}: {summary_text or 'regenerated'}")
        write_json(_path(pid), doc)
        return copy.deepcopy(doc)


def load_model(pid: str, name: str = "") -> dict | None:
    doc = get(pid)
    if not doc:
        return None
    models = doc.get("models") or {}
    if not isinstance(models, dict) or not models:
        return None
    if name:
        meta = models.get(str(name))
        if not meta:
            return None
        chosen = str(name)
    else:
        chosen = sorted(models, key=lambda k: models[k].get("created", 0))[-1]
    raw = read_json(Path(models[chosen].get("path") or model_path(pid, chosen)), None)
    if not isinstance(raw, dict) or not isinstance(raw.get("parts"), list):
        return None
    return raw


def export_path(pid: str, stem: str, extension: str) -> Path:
    ensure_root()
    safe_pid = _check_id(pid)
    safe_stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(stem or "model")).strip("._")[:80]
    safe_ext = re.sub(r"[^a-z0-9]+", "", str(extension or "").lower())[:8]
    if safe_ext not in ("stl", "step", "stp", "3mf", "svg", "md", "json"):
        raise ValueError("unsupported export format")
    folder = EXPORTS_DIR / safe_pid
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{safe_stem or 'model'}.{safe_ext}"


def write_report(pid: str) -> Path:
    doc = require(pid)
    lines = [
        f"# {doc.get('title', 'Project')}",
        "",
        f"Project id: `{doc.get('id')}` · version {doc.get('version', 1)}",
        "",
        "## Overview", str(doc.get("overview") or "No overview recorded."), "",
        "## Brief",
    ]
    brief = doc.get("brief") or {}
    for key in ("summary", "requirements", "assumptions", "open_questions"):
        value = brief.get(key)
        if isinstance(value, list):
            lines += [f"- {item}" for item in value] or ["- none recorded"]
        else:
            lines.append(str(value or "none recorded"))
    lines += ["", "## Plan"]
    for step in doc.get("plan") or []:
        lines.append(f"- {step if isinstance(step, str) else step.get('task', step)}")
    lines += ["", "## Parts list"]
    for row in doc.get("parts_list") or []:
        lines.append("- " + " · ".join(f"{k}={v}" for k, v in row.items()
                                      if v not in (None, "")))
    lines += ["", "## CAD models"]
    for name, meta in (doc.get("models") or {}).items():
        lines.append(f"- {name}: {meta.get('summary', '')} "
                     f"(validated={meta.get('validated', False)})")
    lines += ["", "## Engineering notes", str(doc.get("engineering_notes") or "none"),
              "", "## Testing results"]
    for row in doc.get("testing_results") or []:
        lines.append("- " + " · ".join(f"{k}={v}" for k, v in row.items()
                                      if v not in (None, "")))
    lines += ["", "## Version history"]
    for row in doc.get("version_history") or []:
        lines.append(f"- v{row.get('version')}: {row.get('summary')}")
    ensure_root()
    path = REPORTS_DIR / f"{doc['id']}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
