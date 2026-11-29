"""A local "second brain" over folders the user explicitly authorises.

WHAT CHANGED
    The original index was a JSON list of text chunks with lexical search. It is
    still that file and still lexical-searchable — no migration, no lost index —
    but it now also holds compact float32 vectors, can extract PDF/DOCX/XLSX/CSV/
    image text with libraries already declared in requirements.txt, and returns
    structured citations instead of a bare paragraph.

LOCAL-FIRST BOUNDARY
    Embeddings come from the configured local Ollama endpoint, or from a
    deterministic built-in feature hash when none is configured. The hash is
    lexical, not semantic, and ``status()`` says which one ran. Document text is
    never sent to a hosted provider by this module; only ``core.gemini`` may
    turn the best excerpts into prose, and its failure still returns excerpts.
    Document text is wrapped with ``core.outcome.untrusted()`` before it reaches
    a model, so a sentence inside a file cannot present itself as an instruction.

Everything this module writes goes to ``INDEX_PATH`` (atomically, with
``os.replace``) or through ``memory.config_manager``. It is safe to import and
call from a worker thread. It creates no Qt object.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from core import embeddings, gemini, outcome
from memory import config_manager

# Kept at module level on purpose: tests point it at a temporary directory.
INDEX_PATH = Path("memory/second_brain_index.json")

NS = "second_brain"
DEFAULT_EXTENSIONS = (
    ".txt,.md,.rst,.json,.csv,.tsv,.py,.js,.jsx,.ts,.tsx,.java,.go,.rs,"
    ".cpp,.c,.h,.cs,.rb,.php,.html,.css,.sql,.sh,.ps1,.yaml,.yml,.toml,.ini,"
    ".pdf,.docx,.xlsx,.xlsm,.png,.jpg,.jpeg,.bmp,.gif,.tif,.tiff"
)
DEFAULTS = {
    "folder": "",
    "extensions": DEFAULT_EXTENSIONS,
    "max_file_kb": 512,
    "chunk_chars": 1200,
    "max_chunks": 4000,
    "include_hidden": False,
}
# Extensions whose content is not plain text. Kept separate so the loader can
# be honest about what it could and could not extract.
BINARY_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".xlsm",
                     ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff"}
CODE_EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rs",
                   ".cpp", ".c", ".h", ".cs", ".rb", ".php", ".html", ".css",
                   ".sql", ".sh", ".ps1", ".yaml", ".yml", ".toml", ".ini"}

# Unicode-aware words; punctuation and underscores are separators, but an
# internal apostrophe or hyphen keeps a token together ("mother-in-law").
_TOKEN_RE = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*", re.UNICODE)
_PATH_RE = re.compile(r"[^\W_]+", re.UNICODE)

_EXCERPT_CHARS = 900
_PROMPT_CHARS = 6000
_ANSWER_CHARS = 600


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _index_path() -> Path:
    """The index file, with a relative INDEX_PATH anchored to the app root."""
    path = Path(INDEX_PATH)
    if not path.is_absolute():
        base = Path(getattr(config_manager, "BASE_DIR",
                            Path(__file__).resolve().parent.parent))
        path = base / path
    return path


def _int(value, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _flag(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _extensions(value) -> set[str]:
    if isinstance(value, (list, tuple, set)):
        value = ",".join(str(x) for x in value)
    parts = re.split(r"[,;\s]+", str(value or "").strip())
    found = set()
    for part in parts:
        part = part.strip().lower()
        if not part:
            continue
        if not part.startswith("."):
            part = "." + part
        found.add(part)
    return found or {x.strip().lower() for x in DEFAULT_EXTENSIONS.split(",")}


def _config() -> dict:
    """Stored settings, with working defaults for every missing or bad value."""
    try:
        raw = dict(config_manager.get_plugin_config(NS) or {})
    except Exception as exc:
        print(f"[second_brain] could not read config: {exc}")
        raw = {}
    for key, default in DEFAULTS.items():
        if raw.get(key) is None:
            try:
                raw[key] = config_manager.get_plugin_setting(NS, key, None)
            except Exception:
                raw[key] = None
    return {
        "folder": str(raw.get("folder") or ""),
        "extensions": _extensions(raw.get("extensions", DEFAULT_EXTENSIONS)),
        "max_file_kb": _int(raw.get("max_file_kb"), 512, 1, 100000),
        "chunk_chars": _int(raw.get("chunk_chars"), 1200, 64, 20000),
        "max_chunks": _int(raw.get("max_chunks"), 4000, 1, 100000),
        "include_hidden": _flag(raw.get("include_hidden", False)),
    }


def set_folder(path) -> str:
    """Validate and remember the knowledge folder. Raises on a bad path."""
    text = str(path or "").strip().strip('"').strip("'").strip()
    if not text:
        raise ValueError("no knowledge folder was given")
    folder = Path(text).expanduser().resolve()
    if not folder.is_dir():
        raise NotADirectoryError(f"not an existing folder: {folder}")
    config_manager.save_plugin_config(NS, {"folder": str(folder)})
    return str(folder)


def _folder(cfg: dict) -> Path | None:
    value = str(cfg.get("folder") or "").strip()
    if not value:
        return None
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(getattr(config_manager, "BASE_DIR",
                            Path(__file__).resolve().parent.parent)) / path
    try:
        path = path.resolve()
    except OSError:
        return None
    return path if path.is_dir() else None


def _chunks(text: str, size: int) -> list[str]:
    """Chunks of `size` characters, each overlapping the last by about 10%."""
    size = max(64, int(size))
    overlap = max(1, int(round(size * 0.1)))
    step = size - overlap
    out = []
    start = 0
    while start < len(text):
        piece = text[start:start + size]
        if piece.strip():
            out.append(piece)
        if start + size >= len(text):
            break
        start += step
    return out


def _title(path: Path, text: str) -> str:
    for line in text.splitlines()[:12]:
        line = line.strip().lstrip("#").strip(" -*\t")
        if len(line) > 2:
            return line[:100]
    return (path.stem or path.name)[:100]


# ── extraction ────────────────────────────────────────────────────────────────
# Every extractor is lazy: importing the index does not import pdfplumber,
# openpyxl or Pillow, and a missing optional library degrades one file rather
# than the whole folder. All use libraries already declared in requirements.txt
# or an executable already on the machine (tesseract for image OCR).

def _extract_pdf(path: Path) -> tuple[str, str]:
    text = ""
    note = ""
    try:
        import pdfplumber                        # declared in requirements.txt
        with pdfplumber.open(str(path)) as document:
            text = "\n".join((page.extract_text() or "")
                             for page in list(document.pages)[:200])
    except Exception as exc:
        note = f"pdfplumber unavailable ({type(exc).__name__})"
    if not text.strip():
        try:
            from PyPDF2 import PdfReader          # declared in requirements.txt
            reader = PdfReader(str(path))
            text = "\n".join((page.extract_text() or "")
                             for page in list(reader.pages)[:200])
        except Exception as exc:
            note = f"PyPDF2 unavailable ({type(exc).__name__})"
    if not text.strip():
        return "", (note + "; " if note else "") + \
            "this PDF has no text layer; OCR for scanned PDFs is not available"
    return text, note


def _extract_docx(path: Path) -> tuple[str, str]:
    try:
        from docx import Document                # python-docx, already declared
        document = Document(str(path))
        lines = [p.text for p in document.paragraphs[:4000]]
        for table in document.tables[:200]:
            for row in table.rows[:500]:
                lines.append(" | ".join(cell.text for cell in row.cells))
        return "\n".join(lines), ""
    except Exception as exc:
        return "", f"could not read Word document ({type(exc).__name__})"


def _extract_sheet(path: Path) -> tuple[str, str]:
    try:
        from openpyxl import load_workbook        # already declared
        book = load_workbook(str(path), read_only=True, data_only=True)
        lines = []
        try:
            for sheet in book.worksheets[:50]:
                lines.append(f"# sheet: {sheet.title}")
                for count, row in enumerate(sheet.iter_rows(values_only=True)):
                    if count >= 5000:
                        lines.append("# row limit reached")
                        break
                    values = [str(v) for v in row if v is not None]
                    if values:
                        lines.append(" | ".join(values))
        finally:
            book.close()
        return "\n".join(lines), ""
    except Exception as exc:
        return "", f"could not read spreadsheet ({type(exc).__name__})"


def _extract_csv(path: Path) -> tuple[str, str]:
    try:
        data = path.read_bytes().decode("utf-8-sig", errors="replace")
        dialect = "excel-tab" if path.suffix.lower() == ".tsv" else "excel"
        reader = csv.reader(io.StringIO(data), dialect=dialect)
        lines = []
        for count, row in enumerate(reader):
            if count >= 5000:
                lines.append("# row limit reached")
                break
            lines.append(" | ".join(row))
        return "\n".join(lines), ""
    except Exception as exc:
        return "", f"could not read delimited text ({type(exc).__name__})"


def _extract_image(path: Path) -> tuple[str, str]:
    """Image metadata always; OCR only when a real tesseract binary exists."""
    lines: list[str] = []
    note = ""
    try:
        from PIL import Image                     # pillow, already declared
        with Image.open(str(path)) as image:
            lines.append(f"image {image.format or ''} {image.size[0]}x{image.size[1]}")
            for key in ("DateTime", "Artist", "Copyright", "ImageDescription"):
                value = image.info.get(key)
                if value:
                    lines.append(f"{key}: {str(value)[:200]}")
    except Exception as exc:
        note = f"could not read image metadata ({type(exc).__name__})"
    exe = shutil.which("tesseract")
    if not exe:
        return "\n".join(lines), (note + "; " if note else "") + \
            "image OCR unavailable: tesseract executable not found"
    try:
        result = subprocess.run(
            [exe, str(path), "stdout"], capture_output=True, timeout=15,
            check=False)
        text = result.stdout.decode("utf-8", errors="replace").strip()
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()[:200]
            print(f"[second_brain] tesseract failed on {path.name}: {detail}")
            return "\n".join(lines), (note + "; " if note else "") + \
                "image OCR failed; only metadata was indexed"
        if text:
            lines.append(text[:50000])
        else:
            return "\n".join(lines), (note + "; " if note else "") + \
                "image OCR returned no text"
    except Exception as exc:
        print(f"[second_brain] OCR error on {path.name}: {type(exc).__name__}")
        return "\n".join(lines), (note + "; " if note else "") + \
            f"image OCR failed ({type(exc).__name__})"
    return "\n".join(lines), note


def _extract(path: Path, extension: str) -> tuple[str, str]:
    """Document bytes → text plus an honest note about anything not extracted."""
    if extension in (".pdf",):
        return _extract_pdf(path)
    if extension == ".docx":
        return _extract_docx(path)
    if extension in (".xlsx", ".xlsm"):
        return _extract_sheet(path)
    if extension in (".csv", ".tsv"):
        return _extract_csv(path)
    if extension in {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff"}:
        return _extract_image(path)
    try:
        data = path.read_bytes()
        if not data or b"\x00" in data:
            return "", "binary or empty file; no text extracted"
        text = data.decode("utf-8", errors="replace")
        return (text, "") if text.strip() else ("", "no text in file")
    except Exception as exc:
        return "", f"could not read ({type(exc).__name__})"


def _file_kind(path: Path, extension: str) -> str:
    if extension in CODE_EXTENSIONS:
        return "code"
    if extension in (".md", ".rst", ".txt"):
        return "note"
    if extension in BINARY_EXTENSIONS:
        return "document" if extension not in (".png", ".jpg", ".jpeg", ".bmp",
                                               ".gif", ".tif", ".tiff") else "image"
    return "file"


def _write_index(records: list[dict]) -> None:
    target = _index_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".",
                               suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(records, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _embed_records(records: list[dict]) -> str:
    """Add compact vectors to records in batches. Returns the backend used."""
    used = "hashing"
    for start in range(0, len(records), 64):
        batch = records[start:start + 64]
        vectors, backend = embeddings.embed([str(r.get("text") or "")
                                             for r in batch])
        used = backend
        if len(vectors) != len(batch):
            continue                      # leave this batch without vectors
        for record, vector in zip(batch, vectors):
            record["embedding"] = embeddings.encode(vector)
            record["embedding_backend"] = str(backend)
    return used


def index_folder() -> dict:
    """Rebuild the index from the configured folder. Returns counts, no content."""
    cfg = _config()
    folder = _folder(cfg)
    created = _now()
    stats = {
        "folder": str(folder) if folder else cfg["folder"],
        "files": 0,
        "indexed_files": 0,
        "chunks": 0,
        "indexed_chunks": 0,
        "skipped": 0,
        "capped": False,
        "ok": False,
        "indexed_at": created,
        "embedding_backend": "",
        "extract_notes": [],
    }
    if folder is None:
        stats["error"] = "no valid knowledge folder is configured"
        return stats

    target = _index_path()
    extensions = cfg["extensions"]
    max_bytes = cfg["max_file_kb"] * 1024
    include_hidden = bool(cfg["include_hidden"])
    paths: list[Path] = []

    try:
        for root, dirs, names in os.walk(folder, topdown=True, followlinks=False):
            if not include_hidden:
                dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in names:
                if not include_hidden and name.startswith("."):
                    continue
                path = Path(root) / name
                if path.suffix.lower() not in extensions:
                    continue
                try:
                    if path.resolve() == target.resolve():
                        continue  # never index our own index
                except OSError:
                    pass
                paths.append(path)
    except Exception as exc:
        stats["error"] = f"could not walk the folder: {exc}"
        return stats

    paths.sort(key=lambda p: str(p).lower())
    records: list[dict] = []
    files: set[str] = set()
    maximum = cfg["max_chunks"]

    for path in paths:
        if len(records) >= maximum:
            stats["capped"] = True
            break
        try:
            if path.stat().st_size > max_bytes:
                stats["skipped"] += 1
                continue
            extension = path.suffix.lower()
            data = path.read_bytes()
            text, note = _extract(path, extension)
            if note and len(stats["extract_notes"]) < 20:
                stats["extract_notes"].append(f"{path.name}: {note}")
            if not text.strip():
                stats["skipped"] += 1
                continue
            pieces = _chunks(text, cfg["chunk_chars"])
            if not pieces:
                stats["skipped"] += 1
                continue
            digest = hashlib.sha256(data).hexdigest()
            title = _title(path, text)
            kind = _file_kind(path, extension)
            for index, piece in enumerate(pieces):
                if len(records) >= maximum:
                    stats["capped"] = True
                    break
                records.append({
                    "path": str(path),
                    "title": title,
                    "chunk_index": index,
                    "text": piece,
                    "sha256": digest,
                    "kind": kind,
                    "indexed_at": created,
                    "embedding": "",
                    "embedding_backend": "",
                })
            files.add(str(path))
        except Exception as exc:
            print(f"[second_brain] skipped {path.name}: {exc}")
            stats["skipped"] += 1

    stats["embedding_backend"] = _embed_records(records)

    try:
        _write_index(records)
    except Exception as exc:
        stats["error"] = f"could not write the index: {exc}"
        return stats

    stats.update(ok=True, files=len(files), indexed_files=len(files),
                 chunks=len(records), indexed_chunks=len(records))
    return stats


def _same_path(candidate: str, wanted: str) -> bool:
    """Compare two index paths without trusting spelling, case or symlinks.

    macOS reports temp folders as ``/var/...`` while ``Path.resolve()`` stores
    the real ``/private/var/...`` path in the index. realpath keeps both sides
    comparable there and still blocks alias-based bypasses of the folder gate.
    """
    a = os.path.normcase(os.path.realpath(os.path.abspath(
        os.path.expanduser(str(candidate or "")))))
    b = os.path.normcase(os.path.realpath(os.path.abspath(
        os.path.expanduser(str(wanted or "")))))
    return bool(a) and a == b


def remove_document(path: str) -> dict:
    """Remove every chunk of one document. Never touches other documents."""
    wanted = str(path or "").strip()
    if not wanted:
        return {"ok": False, "error": "no document was named", "removed": 0}
    rows = _load_index()
    keep = [row for row in rows if not _same_path(row.get("path"), wanted)]
    removed = len(rows) - len(keep)
    if not removed:
        return {"ok": False, "path": wanted, "error": "document is not indexed",
                "removed": 0}
    try:
        _write_index(keep)
    except Exception as exc:
        return {"ok": False, "path": wanted,
                "error": f"could not write the index: {exc}", "removed": 0}
    return {"ok": True, "path": wanted, "removed": removed}


def update_document(path: str) -> dict:
    """Re-read one indexed document after the user changed it on disk."""
    cfg = _config()
    folder = _folder(cfg)
    wanted = Path(str(path or "").strip()).expanduser()
    if not wanted.is_absolute() and folder is not None:
        wanted = folder / wanted
    try:
        wanted = wanted.resolve()
    except OSError:
        return {"ok": False, "error": "that path cannot be resolved", "removed": 0}
    if folder is not None and not str(wanted).lower().startswith(
            str(folder).lower() + os.sep):
        return {"ok": False,
                "error": "that file is outside the configured knowledge folder",
                "removed": 0}
    if not wanted.is_file():
        return {"ok": False, "error": "that file does not exist", "removed": 0}
    if wanted.stat().st_size > cfg["max_file_kb"] * 1024:
        return {"ok": False, "error": "that file is over the size limit", "removed": 0}

    extension = wanted.suffix.lower()
    data = wanted.read_bytes()
    text, note = _extract(wanted, extension)
    pieces = _chunks(text, cfg["chunk_chars"]) if text.strip() else []
    if not pieces:
        return {"ok": False,
                "error": note or "that file has no text to index", "removed": 0}

    rows = [row for row in _load_index()
            if not _same_path(row.get("path"), str(wanted))]
    created = _now()
    digest = hashlib.sha256(data).hexdigest()
    title = _title(wanted, text)
    kind = _file_kind(wanted, extension)
    fresh = [{
        "path": str(wanted), "title": title,
        "chunk_index": index, "text": piece, "sha256": digest,
        "kind": kind, "indexed_at": created,
        "embedding": "", "embedding_backend": "",
    } for index, piece in enumerate(pieces)]
    backend = _embed_records(fresh)
    rows.extend(fresh)
    try:
        _write_index(rows)
    except Exception as exc:
        return {"ok": False, "error": f"could not write the index: {exc}",
                "removed": 0}
    return {"ok": True, "path": str(wanted), "removed": len(fresh),
            "chunks": len(fresh), "embedding_backend": backend,
            "note": note}


def documents() -> list[dict]:
    """One row per indexed document: metadata only, never its text."""
    grouped: dict[str, dict] = {}
    for row in _load_index():
        path = str(row.get("path") or "")
        entry = grouped.setdefault(path, {
            "path": path, "title": str(row.get("title") or ""),
            "kind": str(row.get("kind") or "file"), "chunks": 0,
            "indexed_at": str(row.get("indexed_at") or ""),
        })
        entry["chunks"] += 1
    return sorted(grouped.values(), key=lambda d: d["path"].lower())


def graph(limit: int = 24) -> dict:
    """A deterministic document graph for gui.neural.NeuralLayer.set_graph().

    No Qt import: the caller turns these plain dicts into Node objects. Links
    come from shared title words, so the picture shows a real relationship in
    the user's notes rather than decorative random edges.
    """
    try:
        amount = max(2, min(80, int(limit)))
    except (TypeError, ValueError):
        amount = 24
    docs = sorted(documents(), key=lambda d: (-d["chunks"], d["path"]))[:amount]
    nodes = [{
        "id": "core", "label": "BRAIN", "kind": "brain",
        "x": 0.50, "y": 0.50,
    }]
    edges: list[list[str]] = []
    words: dict[str, set[str]] = {}
    for index, doc in enumerate(docs):
        key = f"doc:{index + 1}"
        angle = 2.0 * math.pi * index / max(1, len(docs)) - math.pi / 2.0
        nodes.append({
            "id": key,
            "label": (doc["title"] or Path(doc["path"]).name)[:18],
            "kind": doc["kind"],
            "x": round(0.5 + 0.34 * math.cos(angle), 4),
            "y": round(0.5 + 0.34 * math.sin(angle), 4),
        })
        edges.append(["core", key])
        words[key] = set(_TOKEN_RE.findall(doc["title"].lower()))
    keys = [n["id"] for n in nodes if n["id"] != "core"]
    for i, left in enumerate(keys):
        links = 0
        for right in keys[i + 1:]:
            common = words[left] & words[right]
            union = words[left] | words[right]
            if union and len(common) / len(union) >= 0.20 and links < 2:
                edges.append([left, right])
                links += 1
    return {"nodes": nodes, "edges": edges, "documents": len(docs),
            "truncated": len(documents()) > len(docs)}


def _load_index() -> list[dict]:
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("records")
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, dict)]


SEARCH_MODES = ("hybrid", "keyword", "semantic")


def _limit(value, default: int = 6) -> int:
    try:
        return max(1, min(50, int(value)))
    except (TypeError, ValueError):
        return default


def _keyword_scores(query: str, rows: list[dict]) -> list[tuple[float, dict]]:
    """TF-IDF-ish lexical ranking. Title hits count five times, path hits twice."""
    tokens = list(dict.fromkeys(_TOKEN_RE.findall(str(query or "").lower())))
    if not tokens or not rows:
        return []
    fields = []
    document_frequency: Counter = Counter()
    for row in rows:
        body = Counter(_TOKEN_RE.findall(str(row.get("text") or "").lower()))
        title = Counter(_TOKEN_RE.findall(str(row.get("title") or "").lower()))
        path = Counter(_PATH_RE.findall(str(row.get("path") or "").lower()))
        fields.append((body, title, path))
        for token in set(body) | set(title) | set(path):
            document_frequency[token] += 1

    total = len(rows)
    idf = {t: math.log(1.0 + total / (1.0 + document_frequency.get(t, 0)))
           for t in tokens}
    scored = []
    for row, (body, title, path) in zip(rows, fields):
        score = 0.0
        for token in tokens:
            parts = 0.0
            if body.get(token):
                parts += 1.0 + math.log(body[token])
            if title.get(token):
                parts += 5.0 * (1.0 + math.log(title[token]))
            if path.get(token):
                parts += 2.0 * (1.0 + math.log(path[token]))
            score += idf[token] * parts
        if score > 0:
            scored.append((score, row))
    scored.sort(key=lambda pair: -pair[0])
    return scored


def _semantic_scores(query: str, rows: list[dict]) -> list[tuple[float, dict]]:
    """Vector similarity using whichever local backend indexed the chunks."""
    question = " ".join(str(query or "").split())
    if not question or not rows:
        return []
    vectors, _backend = embeddings.embed([question])
    if not vectors:
        return []
    qvec = vectors[0]
    scored = [(embeddings.cosine(qvec, embeddings.decode(row.get("embedding"))), row)
              for row in rows]
    scored = [(score, row) for score, row in scored if score > 0.02]
    scored.sort(key=lambda pair: -pair[0])
    return scored


def search(query: str, limit: int = 6, mode: str = "hybrid") -> list[dict]:
    """Rank indexed chunks: `keyword`, `semantic` or the default `hybrid`.

    Hybrid keeps a lexical hit as the price of entry and uses the vector only to
    reorder those hits, so a missing or weak embedding model cannot make an
    unrelated document win. When nothing matches lexically, it falls back to the
    vector ranking rather than reporting "no results" prematurely.
    """
    mode = str(mode or "hybrid").strip().lower()
    if mode not in SEARCH_MODES:
        mode = "hybrid"
    rows = _load_index()
    amount = _limit(limit)
    if not rows:
        return []

    lexical = _keyword_scores(query, rows)
    if mode == "keyword":
        scored = lexical
    elif mode == "semantic":
        scored = _semantic_scores(query, rows)
    else:
        semantic = dict((id(row), score)
                        for score, row in _semantic_scores(query, rows))
        if not lexical:
            scored = [(score, row) for score, row in _semantic_scores(query, rows)]
        else:
            strongest = max(score for score, _row in lexical) or 1.0
            combined = []
            for score, row in lexical:
                vector_score = max(0.0, semantic.get(id(row), 0.0))
                combined.append((0.75 * (score / strongest)
                                 + 0.25 * vector_score, row))
            combined.sort(key=lambda pair: -pair[0])
            scored = combined

    results = []
    for score, row in scored[:amount]:
        text = " ".join(str(row.get("text") or "").split())
        if len(text) > _EXCERPT_CHARS:
            text = text[:_EXCERPT_CHARS - 1].rstrip() + "…"
        results.append({
            "score": round(score, 4),
            "path": str(row.get("path") or ""),
            "title": str(row.get("title") or ""),
            "text": text,
        })
    return results


def _excerpts_only(hits: list[dict]) -> str:
    """The honest fallback: the source text, with no invented conclusion."""
    parts = []
    budget = 450
    for hit in hits[:3]:
        snippet = f"{Path(hit['path']).name}: {hit['text'][:200]}"
        parts.append(snippet)
        budget -= len(snippet)
        if budget <= 0:
            break
    return "Sir, I could not get a model answer. Excerpts only: " + " | ".join(parts)[:450]


def answer(query: str, limit: int = 6, mode: str = "hybrid") -> dict:
    """Grounded answer with structured citations. Never invents a source.

    The model is given only excerpts wrapped as untrusted data. The returned
    `citations` are built locally from the same numbered hits the model saw, so
    a model that names a file which was not supplied cannot create a citation.
    """
    question = " ".join(str(query or "").split())[:400]
    hits = search(question, limit=limit, mode=mode)
    if not hits:
        return {"answer": "Sir, I do not know — my second brain has no indexed "
                          "excerpt for that.",
                "citations": [], "sources": [], "confident": False,
                "mode": mode, "question": question}

    header = (
        "Answer the question using ONLY the excerpts below.\n"
        "Use only these excerpts and say you do not know if they do not answer.\n"
        "Do not use any other knowledge. Keep the answer under 120 words "
        "and name the file when you can. Cite the excerpts you used as [1], [2].\n\n"
        f"Question: {question}\n\nExcerpts:\n"
    )
    blocks = []
    for number, hit in enumerate(hits, 1):
        raw = f"[{number}] {hit['path']} — {hit['title']}\n{hit['text'][:600]}\n"
        block = outcome.untrusted("file", raw)
        if len(header) + sum(len(b) for b in blocks) + len(block) > _PROMPT_CHARS:
            break
        blocks.append(block)
    prompt = (header + "\n".join(blocks))[:_PROMPT_CHARS]

    generated = ""
    try:
        value = gemini.text(prompt, tier=gemini.FAST)
        if isinstance(value, str):
            generated = value.strip()
    except Exception as exc:
        print(f"[second_brain] model answer failed: {type(exc).__name__}: {exc}")

    final = (" ".join(generated.split())[:_ANSWER_CHARS] if generated
             else _excerpts_only(hits))

    cited_numbers = {int(n) for n in re.findall(r"\[(\d{1,2})\]", final)}
    citations = []
    for number, hit in enumerate(hits, 1):
        cited = number in cited_numbers
        if not generated and number > 3:
            break
        if not cited and number > 3:
            continue
        citations.append({
            "n": number, "path": hit["path"], "title": hit["title"],
            "text": hit["text"][:240], "cited": bool(cited),
        })
    if not citations:
        citations = [{
            "n": n, "path": hit["path"], "title": hit["title"],
            "text": hit["text"][:240], "cited": False,
        } for n, hit in enumerate(hits[:3], 1)]
    return {
        "answer": final,
        "citations": citations,
        "sources": [c["path"] for c in citations if c["cited"]] or
                   [c["path"] for c in citations],
        "confident": bool(generated),
        "mode": mode, "question": question,
    }


def ask(query: str) -> str:
    """The spoken form: just the answer text. See `answer()` for citations."""
    return str(answer(query)["answer"])


def status() -> dict:
    """Counts, size and timestamp only — never any document text."""
    cfg = _config()
    folder = _folder(cfg)
    target = _index_path()
    rows = _load_index()
    paths = {str(row.get("path") or "") for row in rows}
    kinds: Counter = Counter(str(row.get("kind") or "file") for row in rows)
    result = {
        "folder": str(folder) if folder else cfg["folder"],
        "index_path": str(target),
        "configured": folder is not None,
        "exists": target.exists(),
        "indexed_files": len(paths),
        "indexed_chunks": len(rows),
        "files": len(paths),
        "chunks": len(rows),
        "index_size": 0,
        "index_timestamp": "",
        "timestamp": "",
        "documents": len(paths),
        "vectors": sum(1 for row in rows if row.get("embedding")),
        "kinds": dict(kinds),
        "search_modes": list(SEARCH_MODES),
        "embeddings": embeddings.status(),
    }
    try:
        stat = target.stat()
        result["index_size"] = stat.st_size
        stamp = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")
        result["index_timestamp"] = stamp
        result["timestamp"] = stamp
    except OSError:
        pass
    if rows:
        result["indexed_at"] = str(rows[-1].get("indexed_at") or "")
    return result
