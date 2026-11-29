"""Deterministic local embeddings with an optional Ollama model behind them.

WHY THIS EXISTS
    The Second Brain needs a vector for semantic search, but the project has no
    vector database library and must not add one. Two backends are enough:

    * **ollama** — when the user has assigned a model to the ``embeddings``
      category, vectors come from that model over the native, loopback-by-default
      Ollama API. No document text is sent anywhere else.
    * **hashing** — a built-in, deterministic 384-dimensional feature hash.
      It is lexical, *not* semantic, and says so in ``status()``. It exists so
      indexing never fails just because no embedding model is installed.

Vectors are stored as base64 float32 in the index, not as Python repr strings,
so a 4,000-chunk index stays a reasonable size.
"""
from __future__ import annotations

import base64
import hashlib
import math
import re
import struct
from typing import Iterable

from core import ollama

DIMS = 384
_TOKEN = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*", re.UNICODE)


def backend() -> str:
    """Which backend a call would use, without making a network call."""
    try:
        model = str((ollama.config().get("defaults") or {}).get("embeddings") or "").strip()
    except Exception:
        model = ""
    return f"ollama:{model}" if model else "hashing"


def hashing_vector(text: str, dims: int = DIMS) -> list[float]:
    """A stable signed feature hash. Deterministic on every machine."""
    vec = [0.0] * dims
    counts: dict[bytes, int] = {}
    for token in _TOKEN.findall(str(text or "").lower()):
        raw = token.encode("utf-8")
        counts[raw] = counts.get(raw, 0) + 1
    for raw, count in counts.items():
        digest = hashlib.blake2b(raw, digest_size=8).digest()
        pos = int.from_bytes(digest[:4], "little") % dims
        sign = 1.0 if digest[4] & 1 else -1.0
        vec[pos] += sign * (1.0 + math.log(count))
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def _clean(vector, dims: int) -> list[float] | None:
    try:
        out = [float(v) for v in vector]
    except (TypeError, ValueError):
        return None
    if not out:
        return None
    # Keep every backend at one width so the index stays mixable if the user
    # changes embedding models later. Shorter vectors are padded, longer cut.
    out = (out + [0.0] * dims)[:dims]
    norm = math.sqrt(sum(v * v for v in out))
    if norm <= 0:
        return None
    return [v / norm for v in out]


def embed(texts: Iterable[str], *, allow_ollama: bool = True) -> tuple[list[list[float]], str]:
    """Embed texts. Returns (vectors, backend used). Never raises.

    A configured Ollama model is tried first. Any failure — offline, missing
    model, timeout — falls back to the local hash so indexing still completes,
    and the returned backend name tells the caller honestly which one ran.
    """
    values = [str(t or "") for t in texts]
    if not values:
        return [], backend()
    if allow_ollama and backend().startswith("ollama:"):
        try:
            data = ollama.embed(values)
            cleaned = [_clean(v, DIMS) for v in data.get("embeddings") or []]
            if len(cleaned) == len(values) and all(v is not None for v in cleaned):
                return [v for v in cleaned if v is not None], data.get("backend", "ollama")
        except Exception:
            pass
    return [hashing_vector(t) for t in values], "hashing"


def encode(vector: list[float] | None) -> str:
    if not vector:
        return ""
    return base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode("ascii")


def decode(blob: str, dims: int = DIMS) -> list[float] | None:
    try:
        raw = base64.b64decode(str(blob or ""), validate=True)
        count = len(raw) // 4
        if count < 1 or count > dims:
            return None
        vals = struct.unpack(f"<{count}f", raw[:count * 4])
        return _clean(vals, dims)
    except Exception:
        return None


def cosine(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b:
        return 0.0
    # Vectors are unit length when they enter the index, but a short tuple from
    # a test or an old index still needs the denominator.
    na = math.sqrt(sum(v * v for v in a))
    nb = math.sqrt(sum(v * v for v in b))
    if na <= 0 or nb <= 0:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def status() -> dict:
    return {"backend": backend(), "dims": DIMS,
            "semantic": backend().startswith("ollama:"),
            "note": ("Ollama embeddings run on the configured local endpoint."
                     if backend().startswith("ollama:") else
                     "Built-in feature hash: lexical, not semantic. "
                     "Assign an embeddings model in ollama_manager for semantic search.")}
