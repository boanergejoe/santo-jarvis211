"""core/extensions.py — signed extension packages, verified before they are staged.

WHY THIS IS NOT A MARKETPLACE CLIENT
    There is no remote catalog, no account and no publisher key shipped with the
    app. This module implements the LOCAL part of a signed extension flow: a
    canonical HMAC-SHA256 manifest check, per-file digest verification, and a
    bounded staging area. With no configured key it fails closed and says so.
    It deliberately does NOT hook into ``core.plugin_loader.discover_plugins``:
    doing so would disable every existing unsigned local plugin, sacrificing a
    working feature. Staged packages become usable only when a person moves
    them into ``plugins/`` after verification.

NO NEW DEPENDENCY
    hashlib, hmac, json and the existing atomic JSON helper only.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from core.tasks.store import read_json, write_json

BASE_DIR = Path(__file__).resolve().parents[1]
ROOT = BASE_DIR / "memory" / "extensions"
STAGING = ROOT / "staging"
CATALOG = ROOT / "catalog.json"
NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
PATH_RE = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*$")
MAX_FILES = 64
_MAX_BYTES = 512 * 1024
_LOCK = threading.RLock()


def set_root(root: Path | str) -> None:
    global ROOT, STAGING, CATALOG
    with _LOCK:
        ROOT = Path(root)
        STAGING = ROOT / "staging"
        CATALOG = ROOT / "catalog.json"
        STAGING.mkdir(parents=True, exist_ok=True)


def secret() -> str:
    """The publisher key is user-owned, read from the environment. Never invented."""
    return str(os.environ.get("SANTO_EXTENSION_KEY") or "")


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sign_manifest(manifest: dict, key: str | None = None) -> dict:
    """Sign a canonical manifest. Intended for a user's own publishing tool."""
    secret_key = str(key if key is not None else secret() or "")
    if not secret_key:
        raise ValueError("no publisher key is configured")
    body = dict(manifest or {})
    body.pop("signature", None)
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {**body, "signature": hmac.new(secret_key.encode("utf-8"), canonical,
                                          hashlib.sha256).hexdigest()}


def verify_manifest(manifest: dict, key: str | None = None) -> dict:
    """Verify signature shape and digest. Never trusts a model-written flag."""
    secret_key = str(key if key is not None else secret() or "")
    if not secret_key:
        return {"valid": False, "reason": "no publisher key is configured",
                "transport": "not_implemented"}
    if not isinstance(manifest, dict):
        return {"valid": False, "reason": "manifest is not an object"}
    name = str(manifest.get("name") or "")
    if not NAME_RE.match(name):
        return {"valid": False, "reason": "invalid extension name"}
    files = manifest.get("files")
    if not isinstance(files, dict) or not files or len(files) > MAX_FILES:
        return {"valid": False, "reason": "missing or excessive file list"}
    signature = str(manifest.get("signature") or "")
    if len(signature) != 64 or any(c not in "0123456789abcdef" for c in signature.lower()):
        return {"valid": False, "reason": "malformed signature"}
    body = {k: v for k, v in manifest.items() if k != "signature"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    expected = hmac.new(secret_key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature.lower()):
        return {"valid": False, "reason": "signature does not match the manifest"}
    for rel, digest in files.items():
        if not isinstance(rel, str) or not PATH_RE.match(rel) or rel.startswith("."):
            return {"valid": False, "reason": "unsafe file path in manifest"}
        if not isinstance(digest, str) or len(digest) != 64:
            return {"valid": False, "reason": "malformed file digest"}
    return {"valid": True, "name": name, "version": str(manifest.get("version") or "0"),
            "files": sorted(files), "reason": ""}


def verify_package(package: Path | str, manifest: dict, key: str | None = None) -> dict:
    """Verify every declared file against its digest inside a local folder."""
    check = verify_manifest(manifest, key)
    if not check["valid"]:
        return check
    root = Path(package).expanduser()
    if not root.is_dir():
        return {"valid": False, "reason": "no such package folder"}
    files = manifest["files"]
    for rel, digest in files.items():
        path = root / rel
        try:
            resolved = path.resolve()
            if root.resolve() not in resolved.parents:
                return {"valid": False, "reason": "file escapes the package folder"}
            raw = path.read_bytes()
        except Exception as e:
            return {"valid": False, "reason": f"cannot read {rel}: {type(e).__name__}"}
        if len(raw) > _MAX_BYTES:
            return {"valid": False, "reason": f"{rel} exceeds the size limit"}
        if not hmac.compare_digest(_digest(raw), digest.lower()):
            return {"valid": False, "reason": f"{rel} does not match its digest"}
    return {**check, "package": str(root)}


def install(package: Path | str, manifest: dict, key: str | None = None) -> dict:
    """Copy a fully verified package into staging. No plugin is loaded here."""
    check = verify_package(package, manifest, key)
    if not check["valid"]:
        return check
    name = check["name"]
    target = STAGING / name
    with _LOCK:
        try:
            if target.exists():
                shutil.rmtree(target)
            target.mkdir(parents=True, exist_ok=True)
            for rel in check["files"]:
                source = Path(package) / rel
                dest = target / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
            doc = _load()
            rows = [row for row in doc["packages"] if row.get("name") != name]
            rows.insert(0, {"name": name, "version": check["version"],
                            "staged": time.time(), "files": check["files"],
                            "trust": "signature_verified", "loaded": False})
            doc["packages"] = rows[:MAX_FILES]
            write_json(CATALOG, doc)
        except Exception as e:
            return {"valid": False, "reason": f"staging failed: {type(e).__name__}: {e}"[:200]}
    return {**check, "staged_at": str(target), "loaded": False,
            "note": "Staged only. A person must review it before it becomes a plugin."}


def _load() -> dict:
    data = read_json(CATALOG, None)
    if not isinstance(data, dict) or not isinstance(data.get("packages"), list):
        return {"version": 1, "updated": 0.0, "packages": []}
    return data


def catalog() -> list[dict]:
    with _LOCK:
        rows = _load()["packages"]
    return [dict(row) for row in rows]


def status() -> dict:
    rows = catalog()
    return {"publisher_key": "configured" if secret() else "not_configured",
            "staged_packages": len(rows),
            "verified": sum(1 for r in rows if r.get("trust") == "signature_verified"),
            "loaded_by_discovery": False,
            "transport": "not_implemented",
            "note": ("Verification is local and fails closed. Existing plugins are "
                     "unchanged; staging never auto-loads a package.")}


def status_line() -> str:
    data = status()
    return (f"action=extensions publisher_key={data['publisher_key']} "
            f"staged={data['staged_packages']} loaded=0 transport=not_implemented")
