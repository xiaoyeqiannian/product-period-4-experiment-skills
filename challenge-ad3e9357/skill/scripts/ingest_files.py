#!/usr/bin/env python3
"""Ingest the actual case files (USPTO facsimile PDFs, scientific papers and
any text-layer material) into the structured records that ``build_result.py``
consumes, then emit an ``ingested_case.json`` for the pipeline.

Design contract (mirrors the frozen task):

* PDF parsing receives the actual PDF **without a pre-extracted answer layer** —
  this script opens the real bytes and extracts a text layer (or OCR fallback),
  never trusting a filename, label or topic name.
* Output records contain only what the parsed bytes support. An unreadable
  field is left ``null`` plus an uncertainty note, never fabricated.
* Per-file provenance (path, byte size, extraction engine, tool version) is
  recorded so a reviewer can rerun the extraction.

Standard library only. External extractors are discovered from the runtime:
``environment/resources.yaml`` (preinstalled tools) and the PATH, in that order.

CLI:
  python3 scripts/ingest_files.py \\
      --input /input/case.json \\
      --files-root /input \\
      --work /app/work \\
      --out /app/work/ingested_case.json
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from common import (discover_records, dump_json, extract_identifiers, load_json,  # noqa: E402
                    normalize_identifier, prepare_payload)

SCHEMA = "patent-search-skill/ingest-files/1.0"

# Keys that may hold ordered file references (paths) in an unknown case schema.
FILE_REF_KEYS = (
    "files",
    "input_files",
    "provided_files",
    "material_files",
    "source_files",
    "supplemental_files",
    "data_files",
    "file_refs",
    "files_list",
    "attachments",
    "materials",
    "facsimiles",
    "facsimile",
    "papers",
    "papers_list",
    "claims_files",
    "claims",
    "claim_files",
    "claim_versions_files",
)

# Subtrees that describe records/queries rather than file references; discovery
# must never reinterpret a record identifier as a path.
_FILE_REF_SKIP_KEYS = {
    "candidates", "records", "patents", "documents", "results", "items",
    "corpus", "search_results", "queries", "query_trace", "query_plan",
    "output_contract", "outputContract", "_scoring", "_file_ingest", "evidence",
    "candidate_set", "sources", "source_authorization",
}

_CORPUS_EXTS = (".json", ".jsonl", ".ndjson", ".csv")
_MATERIAL_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".txt") + _CORPUS_EXTS

# Tool / executable names we look for in environment/resources.yaml.
TOOL_MENTIONS = (
    "pdf-text-tool", "pdftotext", "pdf-render-tool", "ocr-tool", "tesseract",
    "pypdf", "pdfminer", "pdfminer.six", "fitz", "pymupdf",
    "office-renderer", "browser-automation", "font-discovery",
    "latex-compiler", "scientific-python",
)

DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s\"'<>]+", re.IGNORECASE)

_CC = r"WO|US|EP|JP|CN|KR|GB|DE|FR|CA|AU|IN|RU|BR|TW"
# Country-prefixed number token, tolerant of a glued OCR residue and a trailing
# kind code (e.g. "WO 2020/123456PCT/US2020 A1").
_NUMBER_TOKEN_RE = re.compile(
    r"(?P<raw>(?:" + _CC + r")\s*[0-9][0-9A-Za-z/,.\-]{2,}(?:\s*[A-Z]\d{1})?)",
    re.IGNORECASE,
)

# INID bibliographic code -> record field (facsimile zone mapping).
# Markers are parenthesized two-digit codes; real facsimile OCR frequently puts
# several codes on one line ("(10) Patent No.: US ... (45) Date of Patent: ..."),
# so parsing scans for every marker instead of only the line prefix.
_INID_CODE_FIELDS = {
    "10": "publication_number",
    "11": "publication_number",
    "86": "publication_number",
    "21": "application_number",
    "22": "filing_date",
    "30": "priority_line",
    "43": "publication_date",
    "45": "publication_date",
    "51": "classification",
    "54": "title",
    "57": "abstract",
    "71": "applicant",
    "72": "inventor",
    "73": "assignee",
    "13": "kind_code",
}
_INID_MARKER_RE = re.compile(
    r"(?<![0-9A-Za-z])\(\s*(10|11|13|21|22|30|43|45|51|54|57|71|72|73|86)\s*\)"
)
_INID_LINE = [
    (re.compile(r"^\s*\(\s*%s\s*\)" % code), field)
    for code, field in _INID_CODE_FIELDS.items()
]
# Leading zone labels that are not part of the bibliographic value.
_INID_VALUE_LABELS = (
    r"patent\s+no\.?\s*:?",
    r"date\s+of\s+patent\s*:?",
    r"prior\s+publication\s+data\s*:?",
    r"appl\.?\s+no\.?\s*:?",
    r"application\s+no\.?\s*:?",
    r"filed\s*:?",
    r"int\.?\s*cl\.?\s*:?",
    r"title\s*:?",
    r"inventors?\s*:?",
    r"assignee\s*:?",
    r"applicant\s*:?",
    r"abstract\s*:?",
)
_INID_LABEL_RE = re.compile(
    r"(?i)^\s*(?:%s)\s*" % "|".join(_INID_VALUE_LABELS)
)
_INID_DATE_RE = re.compile(
    r"(?i)\b(\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}|"
    r"\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{2,4})\b"
)


# ---------------------------------------------------------------------------
# Environment / resource discovery
# ---------------------------------------------------------------------------

def read_resources_yaml(files_root):
    """Locate ``environment/resources.yaml`` and report recognized tool names.

    Returns ``{"path", "found", "tool_mentions"}``. The YAML structure is not
    fixed by the task, so we only scan the raw text for known tool identifiers;
    we never interpret other keys as facts.
    """
    bases = []
    for base in (files_root, os.path.dirname(files_root.rstrip(os.sep)), "/app", "/"):
        if base and base not in bases:
            bases.append(base)
    seen = set()
    for base in bases:
        for rel in (os.path.join("environment", "resources.yaml"), "resources.yaml"):
            path = os.path.abspath(os.path.join(base, rel))
            if path in seen:
                continue
            seen.add(path)
            if not os.path.isfile(path):
                continue
            try:
                text = open(path, "r", encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            mentions = sorted({t for t in TOOL_MENTIONS if t.lower() in text.lower()})
            return {"path": path, "found": True, "tool_mentions": mentions}
    return {"path": None, "found": False, "tool_mentions": []}


# ---------------------------------------------------------------------------
# Declared-tool-first engine selection
# ---------------------------------------------------------------------------

# Abstract tool name (as listed in environment/resources.yaml) -> the concrete
# executables that satisfy the capability. The literal runtime name comes first;
# the canonical engine is a guaranteed fallback.
_DECLARED_TOOL_EXECUTABLES = {
    "ocr-tool": ("ocr-tool", "tesseract"),
    "pdf-text-tool": ("pdf-text-tool", "pdftotext"),
    "pdf-render-tool": ("pdf-render-tool", "pdftoppm", "pdftocairo", "gs"),
    "tesseract": ("tesseract",),
    "pdftotext": ("pdftotext",),
    "pdftoppm": ("pdftoppm",),
}


def _declared_tools(resources):
    """Lower-case set of tool names declared in ``environment/resources.yaml``."""
    if not isinstance(resources, dict):
        return set()
    mentions = resources.get("tool_mentions") or resources.get("declared_tools") or []
    return {str(t).lower() for t in mentions}


def _dedup(names):
    seen = set()
    out = []
    for name in names:
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _ocr_candidates(resources):
    """Executable order for OCR, declared-tool-first.

    When ``environment/resources.yaml`` declares ``ocr-tool`` its own name comes
    first, then ``tesseract``; when nothing is declared, ``tesseract`` comes
    first with a literal ``ocr-tool`` as an extra fallback (never regresses the
    pre-declaration behavior).
    """
    declared = _declared_tools(resources)
    if "ocr-tool" in declared:
        ordered = ["ocr-tool", "tesseract"]
    else:
        ordered = ["tesseract", "ocr-tool"]
    return _dedup(ordered)


def _ocr_declared_tool(resources):
    declared = _declared_tools(resources)
    return "ocr-tool" if "ocr-tool" in declared else (
        "tesseract" if "tesseract" in declared else None)


def _render_candidates(resources):
    """Executable order for PDF page rendering, declared-tool-first."""
    declared = _declared_tools(resources)
    if "pdf-render-tool" in declared:
        ordered = ["pdf-render-tool", "pdftoppm", "pdftocairo", "gs"]
    elif "pdftoppm" in declared or "pdftocairo" in declared:
        ordered = ["pdftoppm", "pdftocairo", "pdf-render-tool", "gs"]
    else:
        ordered = ["pdftoppm", "pdftocairo", "gs"]
    return _dedup(ordered)


def _render_declared_tool(resources):
    declared = _declared_tools(resources)
    for name in ("pdf-render-tool", "pdftoppm", "pdftocairo"):
        if name in declared:
            return name
    return None


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _role_from_key(key):
    return {
        "facsimiles": "uspto_facsimile",
        "facsimile": "uspto_facsimile",
        "papers": "scientific_paper",
        "papers_list": "scientific_paper",
        "claims_files": "claims",
        "claims": "claims",
        "claim_files": "claims",
        "claim_versions_files": "claims",
        "materials": "material",
        "material_files": "material",
        "input_files": "file",
        "provided_files": "file",
        "source_files": "file",
        "supplemental_files": "file",
        "data_files": "file",
        "file_refs": "file",
        "files_list": "file",
        "attachments": "attachment",
        "files": "file",
    }.get(key, "file")


def _file_ref_item(entry, key):
    if isinstance(entry, str):
        text = entry.strip()
        if not text or text.lower().startswith(("http://", "https://")):
            return None
        return {"path": text, "role": _role_from_key(key), "label": None,
                "kind_source": key}
    if isinstance(entry, dict):
        path = (entry.get("path") or entry.get("file_path") or entry.get("abs_path")
                or entry.get("filename") or entry.get("name") or entry.get("locator"))
        if not path:
            return None
        path = str(path).strip()
        if not path or path.lower().startswith(("http://", "https://")):
            return None
        role = entry.get("kind") or entry.get("type") or entry.get("role") or _role_from_key(key)
        return {"path": path, "role": str(role),
                "label": entry.get("label") or entry.get("notes"), "kind_source": key}
    return None


def discover_file_refs(payload):
    """Return ordered, de-duplicated file references from the case payload.

    Explicit file-ish keys are consulted recursively (nested dicts/lists, up to
    a bounded depth) while record/query/contract subtrees are skipped, so record
    locators or prose are never mistaken for local files. Remote URLs are
    skipped (they are not files to read from disk).
    """
    refs = []
    seen = set()

    def add(value, key):
        for entry in _as_list(value):
            item = _file_ref_item(entry, key)
            if item and item["path"] not in seen:
                seen.add(item["path"])
                refs.append(item)

    def walk(node, depth):
        if depth > 6 or not isinstance(node, (dict, list)):
            return
        if isinstance(node, list):
            for item in node:
                if isinstance(item, dict) and item.get("path") and depth > 0:
                    # A list nested under an already-handled file key is handled
                    # by add(); other dict lists are scanned for nested file keys.
                    walk(item, depth + 1)
                else:
                    walk(item, depth + 1)
            return
        for key, value in node.items():
            if key in _FILE_REF_SKIP_KEYS:
                continue
            if key in FILE_REF_KEYS:
                add(value, key)
            elif isinstance(value, (dict, list)):
                walk(value, depth + 1)

    # Declared source material paths (e.g. normalized catalog sources[].path).
    if isinstance(payload, dict):
        sources = payload.get("sources")
        if isinstance(sources, dict):
            sources = [dict(v, id=k) if isinstance(v, dict) else {"id": k, "path": v}
                       for k, v in sources.items()]
        if isinstance(sources, list):
            for entry in sources:
                if not isinstance(entry, dict):
                    continue
                path = entry.get("path") or entry.get("file_path") or entry.get("file")
                if not isinstance(path, str) or not path.strip():
                    continue
                if path.lower().startswith(("http://", "https://")):
                    continue
                kind = str(entry.get("kind") or "").lower()
                role = "file"
                if "claim" in kind:
                    role = "claims"
                elif "paper" in kind or "literature" in kind or "article" in kind:
                    role = "scientific_paper"
                elif "official_document" in kind or "facsimile" in kind or "patent" in kind:
                    role = "uspto_facsimile"
                if path.strip() not in seen:
                    seen.add(path.strip())
                    refs.append({"path": path.strip(), "role": role,
                                 "label": entry.get("name") or entry.get("id"),
                                 "kind_source": "sources[].path"})
    walk(payload, 0)
    return refs


def _search_roots(files_root, input_path=None):
    roots = []
    for base in (
        files_root,
        os.path.dirname(os.path.abspath(input_path)) if input_path else None,
        "/input",
        "/app",
        os.getcwd(),
    ):
        if not base:
            continue
        base = os.path.abspath(base)
        if base not in roots:
            roots.append(base)
    return roots


def resolve_path(path, files_root, input_path=None):
    """Resolve a referenced path across files-root/input/cwd bases.

    Relative paths are tried against the files root, the input payload's
    directory, /input, /app and cwd; a unique basename/suffix match under the
    files root is the last resort. Missing paths are returned as an absolute
    path under the files root so the caller reports them as unreadable.
    """
    if os.path.isabs(path):
        return path
    for root in _search_roots(files_root, input_path):
        candidate = os.path.abspath(os.path.join(root, path))
        if os.path.exists(candidate):
            return candidate
    # Suffix / basename search strictly inside files_root (bounded walk).
    try:
        root_abs = os.path.abspath(files_root or "")
    except Exception:
        root_abs = ""
    if root_abs and root_abs not in ("/", os.sep) and os.path.isdir(root_abs):
        normalized = path.replace("\\", "/").lstrip("./")
        base = os.path.basename(normalized)
        visited = 0
        match = None
        for dirpath, dirnames, filenames in os.walk(root_abs):
            dirnames[:] = [d for d in dirnames if d not in (
                "environment", "__pycache__", ".git", "node_modules", "output")]
            for name in filenames:
                visited += 1
                if visited > 5000:
                    break
                full = os.path.join(dirpath, name)
                if name == base:
                    rel = os.path.relpath(full, root_abs).replace(os.sep, "/")
                    if rel == normalized or rel.endswith("/" + normalized):
                        return full
                    if match is None:
                        match = full
            if visited > 5000:
                break
        if match:
            return match
    return os.path.abspath(os.path.join(files_root, path))


def _looks_like_case_payload(path):
    """True when a JSON file is itself a case/answer payload (has case_id /
    output_contract / queries), so a files-root scan never treats sibling case
    files as a corpus."""
    lower = path.lower()
    if not lower.endswith(".json"):
        return False
    try:
        if os.path.getsize(path) > 2 * 1024 * 1024:
            return False
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            obj = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(obj, dict):
        return False
    case_markers = {
        "case_id", "caseId", "output_contract", "outputContract", "queries",
        "task", "task_md", "taskMd", "_scoring", "challenge_id", "challengeId",
    }
    return any(k in obj for k in case_markers)


def discover_unlisted_files(files_root, known_paths=(), input_path=None):
    """Scan the files root for material files not named by the payload.

    Guarded: only real directories (never ``/``), bounded walk, skips hidden
    files, environment/output/work directories, the input payload itself and
    everything already referenced. Returns reference dicts in sorted order so
    the fallback is deterministic.
    """
    try:
        root_abs = os.path.abspath(files_root or "")
    except Exception:
        return []
    if not root_abs or root_abs in ("/", os.sep) or not os.path.isdir(root_abs):
        return []
    known = {os.path.realpath(p) for p in known_paths if p}
    if input_path:
        known.add(os.path.realpath(input_path))
    skip_dirs = {
        ".git", "__pycache__", "environment", "output", "outputs", "run",
        "node_modules", ".venv", "venv", "work", "tmp", "temp",
    }
    found = []
    visited = 0
    for dirpath, dirnames, filenames in os.walk(root_abs):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs and not d.startswith("."))
        for name in sorted(filenames):
            visited += 1
            if visited > 5000:
                break
            if name.startswith("."):
                continue
            lower = name.lower()
            if lower in ("task.md", "resources.yaml", "readme.md", "skill.md", "submission.md"):
                continue
            if not lower.endswith(_MATERIAL_EXTS):
                continue
            # Unlisted rendered previews/thumbnails are runtime artifacts, not
            # material records; never turn them into spurious candidates. An
            # explicitly referenced file with such a name is still processed.
            if ("preview" in lower or "thumbnail" in lower) and lower.endswith(
                    (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")):
                continue
            full = os.path.join(dirpath, name)
            if not os.path.isfile(full):
                continue
            if os.path.realpath(full) in known:
                continue
            if lower.endswith(".json") and _looks_like_case_payload(full):
                continue
            known.add(os.path.realpath(full))
            if lower.endswith(_CORPUS_EXTS):
                role = "corpus"
            elif lower.endswith(".pdf"):
                role = "material"
            elif lower.endswith(".txt"):
                role = "material"
            else:
                role = "image"
            found.append({
                "path": os.path.relpath(full, root_abs),
                "role": role,
                "label": None,
                "kind_source": "files_root_scan",
                "discovered_by": "files_root_scan",
            })
        if visited > 5000:
            break
    return found


def _corpus_records_from_text(path, text):
    """Parse a JSON / JSONL / CSV corpus file into structured records."""
    lower = path.lower()
    if lower.endswith(".jsonl") or lower.endswith(".ndjson"):
        records = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                records.append(obj)
            elif isinstance(obj, list):
                records.extend(x for x in obj if isinstance(x, dict))
        return records
    if lower.endswith(".csv"):
        import csv
        import io
        records = []
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            cleaned = {}
            for key, value in row.items():
                if key is None:
                    continue
                val = value.strip() if isinstance(value, str) else value
                cleaned[str(key).strip()] = val if val not in ("", None) else None
            if cleaned:
                records.append(cleaned)
        return records
    # .json
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, dict):
        inner, _ = discover_records(obj)
        if inner:
            return inner
        for key in ("data", "result", "payload"):
            if isinstance(obj.get(key), (list, dict)):
                inner2, _ = discover_records(obj[key])
                if inner2:
                    return inner2
                if isinstance(obj[key], list):
                    rows = [x for x in obj[key] if isinstance(x, dict)]
                    if rows:
                        return rows
        # A single record object (identifier/source/document/title keys).
        recordish = ("publication_number", "application_number", "grant_number",
                     "priority_number", "doi", "title", "source", "document_type")
        if any(k in obj for k in recordish):
            return [obj]
    return []


# ---------------------------------------------------------------------------
# Byte-level extraction (text layer first, OCR second)
# ---------------------------------------------------------------------------

def _read_head(path, n):
    try:
        with open(path, "rb") as handle:
            return handle.read(n)
    except OSError:
        return b""


def _py_module_available(name):
    try:
        mod = __import__(name)
    except Exception:
        return False
    return mod is not None


_PDF_TEXT_PY_LIBS = ("pypdf", "PyPDF2", "pdfminer.six", "fitz", "pdfplumber")


def _pdf_py_lib_available(lib):
    try:
        if lib == "pdfminer.six":
            __import__("pdfminer.high_level", fromlist=["extract_text"])
        elif lib == "fitz":
            import fitz  # noqa: F401
        elif lib == "pdfplumber":
            import pdfplumber  # noqa: F401
        else:
            __import__(lib)
    except Exception:
        return False
    return True


def _extract_pdf_python(path, lib):
    if lib == "pypdf":
        from pypdf import PdfReader
        reader = PdfReader(path)
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if lib == "PyPDF2":
        from PyPDF2 import PdfReader
        reader = PdfReader(path)
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if lib == "pdfminer.six":
        pdfminer_high = __import__("pdfminer.high_level", fromlist=["extract_text"])
        return pdfminer_high.extract_text(path) or ""
    if lib == "fitz":
        import fitz
        doc = fitz.open(path)
        try:
            return "\n".join(page.get_text() for page in doc)
        finally:
            doc.close()
    if lib == "pdfplumber":
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            return "\n".join((page.extract_text() or "") for page in pdf.pages)
    raise RuntimeError("unsupported PDF python text library: %s" % lib)


def _extract_pdf_python_any(path, libs=None):
    """Try each available Python PDF text library in order.

    Returns ``(text, lib, detail, errors)``. ``text`` is ``None`` when every
    available library failed; an empty string means a library succeeded but
    found no text layer (image-only fax), which routes to OCR.
    """
    libs = list(libs or _PDF_TEXT_PY_LIBS)
    errors = []
    available = [lib for lib in libs if _pdf_py_lib_available(lib)]
    first_ok = None
    for lib in available:
        try:
            text = _extract_pdf_python(path, lib) or ""
        except Exception as exc:
            errors.append("%s: %s" % (lib, exc))
            continue
        if text.strip():
            return text, lib, "python library", errors
        if first_ok is None:
            first_ok = lib
    if first_ok is not None:
        return "", first_ok, "python library", errors
    return None, None, None, errors


def _tool_version(tool):
    try:
        proc = subprocess.run([tool, "-v"], capture_output=True, timeout=10)
        line = (proc.stdout or proc.stderr).decode("utf-8", "replace")
        return line.strip().splitlines()[0][:120] if line.strip() else None
    except Exception:
        return None


_TEXT_OUTPUT_EXTS = (".txt", ".text", ".md", ".json")


def _read_first_text_output(dirpath, preferred=None):
    """Read text produced into a fresh temp directory by an external tool."""
    if preferred and os.path.isfile(preferred):
        try:
            text = open(preferred, "r", encoding="utf-8", errors="replace").read()
            if text.strip():
                return text
        except OSError:
            pass
    try:
        names = sorted(os.listdir(dirpath))
    except OSError:
        return None
    for name in names:
        lower = name.lower()
        if not lower.endswith(_TEXT_OUTPUT_EXTS):
            continue
        full = os.path.join(dirpath, name)
        if not os.path.isfile(full) or os.path.getsize(full) <= 0:
            continue
        try:
            text = open(full, "r", encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if lower.endswith(".json") and text.lstrip().startswith("{"):
            try:
                obj = json.loads(text)
            except Exception:
                obj = None
            if isinstance(obj, dict):
                for key in ("text", "content", "output", "result"):
                    val = obj.get(key)
                    if isinstance(val, str) and val.strip():
                        return val
        if text.strip():
            return text
    return None


def _run_pdf_text_exe(exe, path):
    """Try one executable as a PDF text extractor across common arg shapes."""
    base = os.path.basename(exe)
    stdout_shapes = [
        [exe, path],
        [exe, "-layout", path, "-"],
        [exe, path, "-"],
        [exe, "--layout", path, "-"],
        [exe, "--input", path],
    ]
    for argv in stdout_shapes:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                proc = subprocess.run(argv, capture_output=True, timeout=60, cwd=tmp)
                text = (proc.stdout or b"").decode("utf-8", "replace")
                if text.strip():
                    return text
                found = _read_first_text_output(tmp)
                if found:
                    return found
        except Exception:
            continue
    with tempfile.TemporaryDirectory() as tmp:
        out_file = os.path.join(tmp, "out.txt")
        file_shapes = [
            [exe, path, out_file],
            [exe, "-layout", path, out_file],
            [exe, "--layout", path, out_file],
            [exe, "--input", path, "--output", out_file],
            [exe, path, "--output", out_file],
            [exe, "-i", path, "-o", out_file],
        ]
        for argv in file_shapes:
            try:
                subprocess.run(argv, capture_output=True, timeout=60, cwd=tmp)
            except Exception:
                continue
            found = _read_first_text_output(tmp, preferred=out_file)
            if found:
                return found
    return None


def _run_ocr_exe(exe, path):
    """Run one OCR executable across ``outbase``, stdout and flag shapes; return
    ``(text_or_None, version_or_None, error_or_None)``."""
    version = _tool_version(exe)
    err = None
    with tempfile.TemporaryDirectory() as tmp:
        outbase = os.path.join(tmp, "ocr")
        out_file = os.path.join(tmp, "out.txt")
        shapes = [
            [exe, path, outbase],
            [exe, path, out_file],
            [exe, "--input", path, "--output", outbase],
            [exe, "--input", path, "--output", out_file],
            [exe, "--input", path, "--output-dir", tmp],
            [exe, "-i", path, "-o", out_file],
            [exe, path, "-o", out_file],
            [exe, path, outbase, "--psm", "6", "-l", "eng"],
        ]
        for index, argv in enumerate(shapes):
            sub = os.path.join(tmp, "try%d" % index)
            os.makedirs(sub, exist_ok=True)
            actual = [a.replace(outbase, os.path.join(sub, "ocr"))
                       .replace(out_file, os.path.join(sub, "out.txt")) for a in argv]
            try:
                subprocess.run(actual, capture_output=True, timeout=120, cwd=sub)
            except Exception as exc:
                err = err or ("error: %s" % exc)
                continue
            found = _read_first_text_output(sub, preferred=os.path.join(sub, "out.txt"))
            if found:
                return found, version, None
            if index == 0:
                try:
                    alt = os.path.join(sub, "ocr.txt")
                    if os.path.isfile(alt):
                        text = open(alt, "r", encoding="utf-8", errors="replace").read()
                        if text.strip():
                            return text, version, None
                except OSError:
                    pass
        for argv in ([exe, path], [exe, "--input", path], [exe, path, "stdout"]):
            try:
                proc = subprocess.run(argv, capture_output=True, timeout=120, cwd=tmp)
                text = (proc.stdout or b"").decode("utf-8", "replace")
                if text.strip():
                    return text, version, None
            except Exception as exc:
                err = err or ("error: %s" % exc)
    return None, version, err


_RENDER_IMAGE_EXTS = (
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".pbm", ".pgm", ".ppm",
)


def _run_render_exe(exe, pdf_path, outdir):
    """Render every page of a PDF to images; return ``(images, version, err)``.

    Scans each attempt's fresh subdirectory so any image files the renderer
    produced are accepted regardless of exact naming convention.
    """
    version = _tool_version(exe)
    base = os.path.basename(exe)
    if base in ("pdftoppm", "pdftocairo"):
        shapes = [[exe, "-png", "-r", "300", pdf_path, "{prefix}"]]
    elif base == "gs":
        shapes = [[exe, "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=png16m",
                   "-r300", "-sOutputFile={prefix}-%03d.png", pdf_path]]
    else:
        shapes = [
            [exe, "-png", "-r", "300", pdf_path, "{prefix}"],
            [exe, pdf_path, "{prefix}"],
            [exe, pdf_path, "{outdir}"],
            [exe, pdf_path],
            [exe, "--input", pdf_path, "--outdir", "{outdir}"],
            [exe, "--input", pdf_path, "--output-dir", "{outdir}"],
        ]
    err = None
    for index, shape in enumerate(shapes):
        sub = os.path.join(outdir, "try%d" % index)
        os.makedirs(sub, exist_ok=True)
        prefix = os.path.join(sub, "page")
        argv = [a.replace("{prefix}", prefix).replace("{outdir}", sub) for a in shape]
        try:
            proc = subprocess.run(argv, capture_output=True, timeout=180, cwd=sub)
        except Exception as exc:
            err = "error: %s" % exc
            continue
        images = []
        for name in sorted(os.listdir(sub)):
            full = os.path.join(sub, name)
            if (name.lower().endswith(_RENDER_IMAGE_EXTS)
                    and os.path.isfile(full) and os.path.getsize(full) > 0):
                images.append(full)
        if images:
            return images, version, None
        if proc.returncode != 0:
            stderr = (proc.stderr or b"").decode("utf-8", "replace").strip()
            if stderr:
                err = "exit %d: %s" % (proc.returncode, stderr[:200])
    return [], version, err


def _module_version(name):
    try:
        metadata = __import__("importlib.metadata", fromlist=["version"])
        return metadata.version(name)
    except Exception:
        return "python library"


def _render_pdf_python(pdf_path, outdir):
    """Render PDF pages to images via a Python library when no renderer
    executable exists. Returns ``(images, engine, version, error)``."""
    errors = []
    try:
        import fitz
        doc = fitz.open(pdf_path)
        try:
            images = []
            for index, page in enumerate(doc):
                out = os.path.join(outdir, "page-%03d.png" % (index + 1))
                pix = page.get_pixmap(dpi=300)
                pix.save(out)
                if os.path.isfile(out) and os.path.getsize(out) > 0:
                    images.append(out)
            if images:
                return images, "fitz", _module_version("pymupdf"), None
        finally:
            doc.close()
    except Exception as exc:
        errors.append("fitz: %s" % exc)
    try:
        pdfium = __import__("pypdfium2")
        pdf = pdfium.PdfDocument(pdf_path)
        try:
            images = []
            for index in range(len(pdf)):
                page = pdf[index]
                bitmap = page.render(scale=300 / 72.0)
                out = os.path.join(outdir, "page-%03d.png" % (index + 1))
                try:
                    pil_image = bitmap.to_pil()
                    pil_image.save(out)
                except Exception:
                    with open(out, "wb") as handle:
                        handle.write(bitmap.to_pil().tobytes())
                if os.path.isfile(out) and os.path.getsize(out) > 0:
                    images.append(out)
            if images:
                return images, "pypdfium2", _module_version("pypdfium2"), None
        finally:
            try:
                pdf.close()
            except Exception:
                pass
    except Exception as exc:
        errors.append("pypdfium2: %s" % exc)
    return [], None, None, "; ".join(errors) or "no python PDF renderer available"


def _run_ocr_images(exe, images):
    """OCR each rendered page image and join the non-empty page texts."""
    version = None
    err = None
    pages = []
    for image in images:
        text, page_version, page_err = _run_ocr_exe(exe, image)
        version = version or page_version
        if text and text.strip():
            pages.append(text.strip())
        elif page_err:
            err = page_err
    if pages:
        return "\n\n".join(pages), version, None
    return None, version, err


def extract_text(path, resources=None):
    """Return ``(text, engine, detail, declared_tool, basis)`` for one file.

    ``text`` is ``None`` when no text layer can be extracted; the caller decides
    whether to OCR. ``declared_tool`` is the abstract tool name that drove the
    engine choice (from ``environment/resources.yaml``) or ``None``; ``basis``
    makes the choice replayable.
    """
    declared = _declared_tools(resources)
    pdf_declared = "pdf-text-tool" in declared or "pdftotext" in declared
    pdf_name = "pdf-text-tool" if "pdf-text-tool" in declared else (
        "pdftotext" if "pdftotext" in declared else None)
    head = _read_head(path, 8)
    # Binary images are never plain text: reading their bytes as UTF-8 and
    # parsing the result as a facsimile record would fabricate a candidate.
    # Return no text so the caller routes the file through the OCR fallback.
    is_image = (
        head.startswith(b"\x89PNG\r\n\x1a\n")
        or head.startswith(b"\xff\xd8\xff")
        or head.startswith(b"GIF87a")
        or head.startswith(b"GIF89a")
        or head.startswith(b"II*\x00")
        or head.startswith(b"MM\x00*")
        or head.startswith(b"BM")
        or (_read_head(path, 12)[:4] == b"RIFF" and _read_head(path, 12)[8:12] == b"WEBP")
    )
    if is_image:
        return (None, "image", "binary image: no text layer; OCR fallback required",
                None, "image magic detected; text extraction not applicable")
    if head.startswith(b"%PDF"):
        if pdf_declared:
            # Declared-tool-first: honor the environment's declared PDF text
            # tool (its literal executable, then pdftotext), then the Python
            # libraries, recording which concrete engine satisfied it.
            for exe in _dedup(["pdf-text-tool", "pdftotext"]):
                if shutil.which(exe):
                    text = _run_pdf_text_exe(exe, path)
                    if text:
                        return (text, exe, _tool_version(exe), pdf_name,
                                "environment/resources.yaml declares %s; resolved to executable %s"
                                % (pdf_name, exe))
            text, lib, detail, errors = _extract_pdf_python_any(path)
            if lib:
                basis = ("environment/resources.yaml declares %s (no live executable); "
                         "resolved to python library %s" % (pdf_name, lib))
                if errors:
                    basis += " (earlier failures: %s)" % "; ".join(errors[:3])
                return (text, lib, detail, pdf_name, basis)
            if errors:
                return (None, None, "error: %s" % "; ".join(errors[:3]), pdf_name,
                        "declared %s; PDF python libraries all failed: %s"
                        % (pdf_name, "; ".join(errors[:3])))
            return (None, None, "no PDF text extractor available", pdf_name,
                    "environment/resources.yaml declares %s but no pdftotext or PDF python "
                    "library (pypdf/PyPDF2/pdfminer.six/PyMuPDF/pdfplumber) is available"
                    % pdf_name)
        # No declaration: unchanged engine order, now with an explicit basis.
        text, lib, detail, errors = _extract_pdf_python_any(path)
        if lib:
            basis = "no declared pdf-text-tool; python library %s" % lib
            if errors:
                basis += " (earlier failures: %s)" % "; ".join(errors[:3])
            return (text, lib, detail, None, basis)
        if shutil.which("pdftotext"):
            try:
                proc = subprocess.run(["pdftotext", "-layout", path, "-"],
                                      capture_output=True, timeout=60)
                text = proc.stdout.decode("utf-8", "replace")
                if text.strip():
                    return (text, "pdftotext", _tool_version("pdftotext"), None,
                            "no declared pdf-text-tool; executable pdftotext")
                return (None, "pdftotext", "no text layer (empty output)", None,
                        "pdftotext returned an empty text layer")
            except Exception as exc:
                return (None, "pdftotext", "error: %s" % exc, None,
                        "pdftotext failed: %s" % exc)
        return (None, None, "no PDF text extractor available", None,
                "no PDF text extractor available")
    try:
        text = open(path, "r", encoding="utf-8", errors="replace").read()
        if text.strip():
            return text, "plain-text", "utf-8", None, "plain-text file read directly"
    except OSError:
        pass
    return None, None, "unrecognized or unreadable file", None, "unrecognized or unreadable file"


def _ocr_fallback_result(path, role, resources):
    """OCR an image-only PDF/page, rendering PDF pages to images first when a
    render tool is declared/available. Returns a provenance dict; ``text`` is
    ``None`` with an honest reason when no engine can read the bytes."""
    exes = _ocr_candidates(resources)
    declared_tool = _ocr_declared_tool(resources)
    render_exes = _render_candidates(resources)
    render_declared = _render_declared_tool(resources)
    is_pdf = _read_head(path, 8).startswith(b"%PDF")
    attempts = []

    def direct():
        for exe in exes:
            if not shutil.which(exe):
                continue
            text, version, err = _run_ocr_exe(exe, path)
            if text and text.strip():
                basis = (("environment/resources.yaml declares %s; resolved to executable %s"
                          % (declared_tool, exe)) if declared_tool
                         else "executable %s (not declared; fallback)" % exe)
                return {"text": text, "engine": exe, "detail": version or "ocr engine",
                        "declared_tool": declared_tool, "basis": basis,
                        "render_engine": None, "rendered_pages": 0}
            attempts.append("%s direct: %s" % (exe, err or "no text"))
        return None

    def _ocr_rendered(images, render_label, rversion):
        for exe in exes:
            if not shutil.which(exe):
                continue
            text, version, err = _run_ocr_images(exe, images)
            if text and text.strip():
                if declared_tool:
                    basis = ("environment/resources.yaml declares %s; rendered %d "
                             "page(s) with %s then OCR via %s"
                             % (declared_tool, len(images), render_label, exe))
                else:
                    basis = ("rendered %d page(s) with %s then OCR via %s "
                             "(not declared; fallback)"
                             % (len(images), render_label, exe))
                return {"text": text, "engine": exe,
                        "detail": "%s; rendered via %s" % (version or "ocr engine", render_label),
                        "declared_tool": declared_tool, "basis": basis,
                        "render_engine": render_label, "rendered_pages": len(images),
                        "render_detail": rversion or "render engine"}
            attempts.append("%s ocr after %s: %s"
                            % (exe, render_label, err or "no text"))
        return None

    def rendered():
        if not is_pdf:
            return None
        if not any(shutil.which(exe) for exe in exes):
            attempts.append("no OCR executable available for rendered pages (%s)"
                            % ", ".join(exes))
            return None
        for render_exe in render_exes:
            if not shutil.which(render_exe):
                continue
            with tempfile.TemporaryDirectory() as tmp:
                images, rversion, rerr = _run_render_exe(render_exe, path, tmp)
                if not images:
                    attempts.append("%s render: %s" % (render_exe, rerr or "no images"))
                    continue
                result = _ocr_rendered(images, render_exe, rversion)
                if result:
                    return result
        # Python PDF renderer fallback when no renderer executable produced pages.
        with tempfile.TemporaryDirectory() as tmp:
            images, py_engine, py_version, py_err = _render_pdf_python(path, tmp)
            if images:
                result = _ocr_rendered(images, py_engine, py_version)
                if result:
                    return result
            else:
                attempts.append("python render: %s" % (py_err or "no images"))
        return None

    steps = [rendered, direct] if (is_pdf and render_declared) else [direct, rendered]
    for step in steps:
        result = step()
        if result:
            return result
    reason = ("ocr-tool/tesseract unavailable; image-only fax left unread "
              "(honest null, not fabricated)")
    if attempts:
        reason += " (attempts: %s)" % "; ".join(attempts[:6])
    return {"text": None, "engine": None, "detail": reason,
            "declared_tool": declared_tool,
            "basis": "no OCR/render engine produced text among ocr=%s render=%s"
                     % (", ".join(exes), ", ".join(render_exes) if is_pdf else "n/a"),
            "render_engine": None, "rendered_pages": 0}


def ocr_fallback(path, role, resources):
    """Compatibility wrapper returning ``(text, engine, detail, declared_tool, basis)``."""
    result = _ocr_fallback_result(path, role, resources)
    return (result["text"], result["engine"], result["detail"],
            result["declared_tool"], result["basis"])


# ---------------------------------------------------------------------------
# Text -> record parsers
# ---------------------------------------------------------------------------

def _number_token(text):
    if not text:
        return None
    m = _NUMBER_TOKEN_RE.search(text)
    return m.group("raw").strip() if m else None


def _looks_like_paper(role, text):
    role_l = (role or "").lower()
    if "paper" in role_l or "article" in role_l or "literature" in role_l:
        return True
    if "facsimile" in role_l or "patent" in role_l:
        return False
    if DOI_RE.search(text):
        return True
    if re.search(r"(?im)^\s*(doi|journal|venue|authors?)\s*[:：]", text):
        return True
    return False


def _clean_inid_value(field, value):
    """Strip the printed zone label (``Patent No.:``, ``Date of Patent:``…) and
    normalize dates; the raw bibliographic token itself is never guessed."""
    cleaned = value.strip()
    while True:
        stripped = _INID_LABEL_RE.sub("", cleaned, count=1).strip(" \t:.-")
        if stripped == cleaned:
            break
        cleaned = stripped
    if field in ("publication_date", "filing_date"):
        dm = _INID_DATE_RE.search(cleaned)
        if dm:
            return dm.group(1)
    return cleaned


def _apply_inid(rec, field, value, priority_parts):
    if not value:
        return
    if field == "priority_line":
        priority_parts.append(value)
    elif field == "classification":
        rec.setdefault("ipc", [])
        for chunk in re.split(r"[;\n]", value):
            chunk = chunk.strip()
            if chunk and chunk not in rec["ipc"]:
                rec["ipc"].append(chunk)
    elif field in ("abstract", "title") and rec.get(field):
        rec[field] = rec[field] + " " + value
    else:
        rec.setdefault(field, value)


def _inid_segments(stripped):
    """Split a line into ``(field, value)`` pairs for every INID marker it has.

    Real USPTO facsimile lines often combine zones, e.g.
    ``(10) Patent No.: US 10,123,456 B2 (45) Date of Patent: Dec. 8, 2020``.
    """
    markers = list(_INID_MARKER_RE.finditer(stripped))
    segments = []
    for index, marker in enumerate(markers):
        field = _INID_CODE_FIELDS.get(marker.group(1))
        if not field:
            continue
        end = markers[index + 1].start() if index + 1 < len(markers) else len(stripped)
        value = _clean_inid_value(field, stripped[marker.end():end])
        if value:
            segments.append((field, value))
    return segments


def parse_facsimile_record(text, file_meta):
    """Map facsimile bibliographic zones (INID codes) to record fields."""
    rec = {"document_type": "patent"}
    priority_parts = []
    claims_lines = []
    in_claims = False
    last_field = None
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        if re.match(r"(?i)^(what is claimed|claims|claim\s*1|1\.\s*(an?|a)\s)", stripped):
            in_claims = True
            last_field = None
        if in_claims:
            claims_lines.append(stripped)
            continue
        segments = _inid_segments(stripped)
        if segments:
            last_field = None
            for field, value in segments:
                _apply_inid(rec, field, value, priority_parts)
                if field in ("title", "abstract"):
                    last_field = field
            continue
        if re.match(r"(?i)^(sheet\s+\d+\s+of\s+\d+|page\s+\d+|\d+\s*/\s*\d+|[*\-=._\s]+)$",
                    stripped):
            continue
        # Continuation line of a wrapped title/abstract zone.
        if last_field in ("title", "abstract") and rec.get(last_field):
            rec[last_field] = rec[last_field] + " " + stripped
    pub = rec.get("publication_number")
    if pub:
        rec["publication_number"] = _number_token(pub) or pub
    # A PCT/application-style prefix (3+ letters) must not be re-spliced into a
    # false two-letter country code: keep the full raw body for application
    # numbers and let normalization reason about it honestly.
    app = rec.get("application_number")
    if app and not re.match(r"(?i)^pct[\s/]", app):
        rec["application_number"] = _number_token(app) or app
    if priority_parts:
        line = " ".join(priority_parts)
        token = _number_token(line)
        if token:
            rec["priority_number"] = token
        rec["priority_line"] = line
        dm = _INID_DATE_RE.search(line)
        if dm:
            rec["priority_date"] = dm.group(1)
    if claims_lines:
        rec["claim_text"] = "\n".join(claims_lines)
        rec["claim_locator"] = "%s#claims" % str(file_meta.get("path", ""))
    return rec


# Claim version / numbered-claim parsing (the frozen "source-located claim
# versions" material). A claims file is parsed from its real bytes, never from a
# filename or label; each claim keeps its version, number and source location
# and is never silently merged with another version.
_CLAIM_VERSION_HEADER_RE = re.compile(
    r"(?i)^\s*(?:what\s+is\s+claimed\s+is|amended\s+claims?|"
    r"claims?\s+as\s+(?:filed|granted|amended|published)|claim\s+set|version\b|"
    r"claims?)"
    r"(?:\s*[\(\[]\s*([^)\]]{0,80})\s*[\)\]])?\s*:?\s*$"
)
_CLAIM_LINE_RE = re.compile(r"(?i)^\s*(?:claim\s*)?(\d{1,3})\s*[.)\]:\-–]\s*(.*)$")
# Inline source locator: "[page 3, lines 12-18]" / "(p.3 l.12-18)" / "page 3, lines 12-18".
_LOCATOR_RE = re.compile(
    r"(?i)(?:\[|\()?\s*(?:page|p\.?|pag\.?)\s*(\d{1,4})"
    r"(?:\s*[,;:]\s*(?:lines?|l\.?|ll\.?)\s*(\d{1,3})(?:\s*[-–—]\s*(\d{1,3}))?)?\s*(?:\]|\))"
)


def _split_locator(body):
    """Split an inline locator off a claim body; returns ``(locator, body)``."""
    m = _LOCATOR_RE.search(body)
    if not m:
        return None, body
    loc = m.group(0).strip()
    cleaned = (body[:m.start()] + body[m.end():]).strip(" \t;:,")
    return loc, cleaned


def _locator_for(path_label, loc, number):
    base = "%s#claim %s" % (path_label, number) if number is not None else path_label
    if loc:
        return "%s [%s]" % (base, loc)
    return base


def parse_claims_record(text, file_meta):
    """Parse a claims file into versioned, source-located claim entries.

    A version header (``Claims``, ``Amended claims``, ``Claims (as filed)``,
    ``Version 2 ...``) starts a new claim version; numbered lines become claims
    under the current version. An inline page/line locator is kept verbatim and
    removed from the claim text; a claim without an inline locator still keeps
    the file-level locator so it is never silently detached from its source.
    """
    rec = {"document_type": "patent"}
    path_label = str(file_meta.get("path", "") or file_meta.get("referenced_as", ""))
    biblio_pub = None
    for raw_line in text.splitlines():
        m = re.match(r"^\s*\(?\s*(?:10|11|86)\s*\)?\s*[:：]?\s+(.+)$", raw_line)
        if m:
            token = _number_token(m.group(1))
            if token:
                biblio_pub = token
                break
    if biblio_pub:
        rec["publication_number"] = biblio_pub

    versions = []
    current_version = None
    last = None
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        if re.match(r"^\s*\(\s*\d{2}\s*\)", stripped):
            continue  # INID bibliographic line, not a claim
        cm = _CLAIM_LINE_RE.match(stripped)
        if cm:
            number = cm.group(1)
            body = cm.group(2).strip()
            loc, body_clean = _split_locator(body)
            last = {
                "version": current_version,
                "claim_number": number,
                "text": body_clean if body_clean else body,
                "source_locator": _locator_for(path_label, loc, number),
                "locator_granularity": "page_line" if loc else "file",
            }
            versions.append(last)
            continue
        hm = _CLAIM_VERSION_HEADER_RE.match(stripped)
        if hm:
            label = (hm.group(1) or "").strip(" \t:.-")
            current_version = label if label else stripped.rstrip(":")
            continue
        # Continuation prose of the current claim (kept, not dropped).
        if last is not None and last["claim_number"] is not None:
            last["text"] = (last["text"] + " " + stripped).strip()

    if not versions:
        body = text.strip()
        loc, _ = _split_locator(body)
        versions.append({
            "version": current_version,
            "claim_number": None,
            "text": body,
            "source_locator": _locator_for(path_label, loc, None),
            "locator_granularity": "page_line" if loc else "file",
        })
    rec["claim_versions"] = versions
    rec["claim_text"] = "\n\n".join(v["text"] for v in versions if v.get("text"))
    if current_version:
        rec["claim_version"] = current_version
    return rec


def parse_paper_record(text, file_meta):
    """Detect a scientific paper by explicit metadata, not filename."""
    rec = {"document_type": "technical_literature"}
    m = DOI_RE.search(text)
    if m:
        rec["doi"] = m.group(0).rstrip(".,;:]) ")
        rec["locator"] = "https://doi.org/" + rec["doi"]
    ti = re.search(r"(?im)^\s*(?:title|论文标题|題名)\s*[:：]\s*(.+)$", text)
    if ti:
        rec["title"] = ti.group(1).strip()
    else:
        for ln in text.splitlines():
            s = ln.strip()
            if not s:
                continue
            if re.match(r"(?i)^(authors?|abstract|keywords?|doi|journal|venue|year)\b", s):
                continue
            if s.startswith("(10)") or s.startswith("(21)"):
                continue
            rec["title"] = s
            break
    ve = re.search(r"(?im)^\s*(?:journal|venue|期刊)\s*[:：]\s*(.+)$", text)
    if ve:
        rec["venue"] = ve.group(1).strip()
    yr = re.search(r"\b(19|20)\d{2}\b", text)
    if yr:
        rec["year"] = yr.group(0)
    au = re.search(r"(?im)^\s*(?:authors?|作者)\s*[:：]\s*(.+)$", text)
    if au:
        rec["authors"] = au.group(1).strip()
    return rec


# ---------------------------------------------------------------------------
# Ingestion orchestrator
# ---------------------------------------------------------------------------

def _identifier_core(raw):
    """Canonical comparison core: country + year + serial digits.

    ``WO 2020/123456PCT/US2020`` (merged OCR tail) and
    ``WO 2020/123456PCT/US2020 A1`` both yield ``WO2020123456``. This lets a
    file-derived record merge with its inline corpus twin even when one side
    carries a kind code or a retained OCR residue. Falls back to the normalized
    number without its kind code for grant/priority forms.
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    m = re.match(r"^\s*([A-Za-z]{2})\s*(\d{4})\s*[/\-]?\s*(\d{5,7})", text)
    if m:
        return (m.group(1) + m.group(2) + m.group(3)).upper()
    norm = normalize_identifier(text)
    if not norm or not norm.get("normalized"):
        return None
    value = norm["normalized"]
    kind_code = norm.get("kind_code")
    if kind_code and value.endswith(kind_code):
        value = value[:-len(kind_code)]
    return value


def _record_identifier_keys(record):
    """Identifier comparison keys present on a record.

    Includes both the exact normalized form and the canonical core, plus a
    normalized DOI key so a paper supplied inline and as a PDF (or twice) is one
    candidate rather than a duplicate.
    """
    keys = set()
    for field, norm in extract_identifiers(record).items():
        if field == "_alias_sources" or not isinstance(norm, dict):
            continue
        if norm.get("normalized"):
            keys.add("norm:" + norm["normalized"])
        core = _identifier_core(norm.get("raw"))
        if core:
            keys.add("core:" + core)
    doi = record.get("doi") or record.get("DOI")
    if isinstance(doi, str):
        d = doi.strip().lower().rstrip(".,;:]) ")
        d = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", d)
        if d:
            keys.add("doi:" + d)
    return keys


def _merge_record_fields(target, source, source_path=None, source_role=None):
    """Fill missing inline fields from a file-derived twin; keep inline values."""
    for key, value in source.items():
        if key in ("_file_role", "ocred_from", "source", "_attached_files"):
            continue
        if key == "claim_versions":
            merged = list(target.get("claim_versions") or []) + list(value or [])
            seen, dedup = set(), []
            for entry in merged:
                k = (str(entry.get("version")), str(entry.get("claim_number")),
                     str(entry.get("text"))[:80], str(entry.get("source_locator")))
                if k not in seen:
                    seen.add(k)
                    dedup.append(entry)
            if dedup:
                target["claim_versions"] = dedup
            continue
        if key not in target or target[key] in (None, "", [], {}):
            target[key] = value
        elif isinstance(target[key], dict) and isinstance(value, dict):
            for subkey, subvalue in value.items():
                if subkey not in target[key] or target[key][subkey] in (None, "", [], {}):
                    target[key][subkey] = subvalue
    attachment = {
        "path": source_path or source.get("ocred_from"),
        "file_role": source_role or source.get("_file_role"),
        "source": source.get("source"),
        "merged_by": "identifier_core_or_doi_match",
    }
    attached = target.setdefault("_attached_files", [])
    if attachment not in attached:
        attached.append(attachment)


def _merge_duplicate_file_records(records):
    """Collapse file-derived records that duplicate an inline record or another
    file-derived record. Returns ``(records, merged_count)``.

    Inline records always win as the host row; file-derived facts only fill
    their missing fields and add provenance, so a 6-patent inline corpus with
    3 real facsimile PDFs stays 6 patent rows (not 9), and a paper supplied both
    inline and as PDF stays one row.
    """
    keys_by_index = {
        i: _record_identifier_keys(r) for i, r in enumerate(records) if isinstance(r, dict)
    }
    merged_into = set()
    merged_count = 0
    for i, rec in enumerate(records):
        if not isinstance(rec, dict) or i in merged_into:
            continue
        if rec.get("_file_role") in (None, "claims"):
            continue
        keys = keys_by_index.get(i) or set()
        if not keys:
            continue
        # Prefer matching an older row, and prefer inline hosts over file rows.
        candidates = []
        for j, other in enumerate(records):
            if j == i or j in merged_into or not isinstance(other, dict):
                continue
            if other.get("_file_role") == "claims":
                continue
            if keys & (keys_by_index.get(j) or set()):
                candidates.append((0 if other.get("_file_role") is None else 1, j))
        if not candidates:
            continue
        candidates.sort()
        host_index = candidates[0][1]
        host = records[host_index]
        _merge_record_fields(host, rec, source_path=rec.get("ocred_from"),
                             source_role=rec.get("_file_role"))
        merged_into.add(i)
        merged_count += 1
        keys_by_index[host_index] = keys_by_index.get(host_index, set()) | keys
    return [r for i, r in enumerate(records) if i not in merged_into], merged_count


def _attach_claims_file_records(records):
    """Attach a claims-file record's ``claim_versions`` to the record that shares
    an identifier core/normalized value, and drop the standalone claims row.

    Only identifier equality may link a claims document to a patent (never title
    or topic overlap); a claims file without a matchable identifier is kept as
    its own record so its located versions are still surfaced.
    """
    claims_idx = [
        i for i, r in enumerate(records)
        if isinstance(r, dict) and r.get("_file_role") == "claims"
    ]
    if not claims_idx:
        return records
    others = [
        (i, r, _record_identifier_keys(r))
        for i, r in enumerate(records) if i not in claims_idx and isinstance(r, dict)
    ]
    attached = set()
    for ci in claims_idx:
        claim_rec = records[ci]
        ckeys = _record_identifier_keys(claim_rec)
        if not ckeys:
            continue
        for oi, other, okeys in others:
            if ckeys & okeys:
                merged = list(other.get("claim_versions") or []) + list(claim_rec.get("claim_versions") or [])
                seen, dedup = set(), []
                for entry in merged:
                    k = (str(entry.get("version")), str(entry.get("claim_number")),
                         str(entry.get("text"))[:80], str(entry.get("source_locator")))
                    if k not in seen:
                        seen.add(k)
                        dedup.append(entry)
                other["claim_versions"] = dedup
                if not other.get("claim_text") and claim_rec.get("claim_text"):
                    other["claim_text"] = claim_rec["claim_text"]
                attached.add(ci)
                break
    return [r for i, r in enumerate(records) if i not in attached]


def ingest(payload, files_root, work_dir, input_path=None, scan_unlisted=True):
    """Merge inline records with file-derived records and attach provenance."""
    payload = prepare_payload(payload)
    resources = read_resources_yaml(files_root)
    refs = discover_file_refs(payload)
    inline_records, inline_path = discover_records(payload)

    seen_paths = set()
    for ref in refs:
        ref["_resolved"] = resolve_path(ref["path"], files_root, input_path=input_path)
        seen_paths.add(os.path.realpath(ref["_resolved"]))
    if scan_unlisted:
        unlisted = discover_unlisted_files(files_root, seen_paths, input_path=input_path)
        for ref in unlisted:
            resolved = resolve_path(ref["path"], files_root, input_path=input_path)
            real = os.path.realpath(resolved)
            if real in seen_paths:
                continue
            ref["_resolved"] = resolved
            refs.append(ref)
            seen_paths.add(real)

    file_records = []
    file_ingest = []
    uncertainties = []
    unlisted_count = 0
    corpus_file_count = 0

    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    for ref in refs:
        path = ref.get("_resolved") or resolve_path(ref["path"], files_root, input_path=input_path)
        if ref.get("discovered_by") == "files_root_scan":
            unlisted_count += 1
        byte_size = None
        try:
            byte_size = os.path.getsize(path)
        except OSError:
            byte_size = None
        text, engine, detail, declared_tool, basis = extract_text(path, resources)
        entry = {
            "path": path,
            "referenced_as": ref["path"],
            "role": ref["role"],
            "label": ref["label"],
            "discovered_by": ref.get("discovered_by", "payload_reference"),
            "byte_size": byte_size,
            "extraction_engine": engine,
            "extraction_detail": detail,
            "declared_tool": declared_tool,
            "engine_selection_basis": basis,
        }
        if not text or not text.strip():
            ocr = _ocr_fallback_result(path, ref["role"], resources)
            ocr_text = ocr.get("text")
            if ocr_text and ocr_text.strip():
                text, engine, detail = ocr_text, ocr.get("engine"), ocr.get("detail")
                entry["extraction_engine"] = engine
                entry["extraction_detail"] = detail
                entry["declared_tool"] = ocr.get("declared_tool")
                entry["engine_selection_basis"] = ocr.get("basis")
                entry["render_engine"] = ocr.get("render_engine")
                entry["rendered_pages"] = ocr.get("rendered_pages", 0)
                if ocr.get("render_engine"):
                    entry["render_detail"] = ocr.get("render_detail")
            else:
                entry["parsed_record"] = None
                entry["unreadable"] = True
                entry["declared_tool"] = ocr.get("declared_tool")
                entry["engine_selection_basis"] = ocr.get("basis")
                reason = (ocr.get("detail") or detail or "unknown")
                uncertainties.append(
                    "file unreadable, left null rather than guessed: %s (%s)" % (path, reason))
                file_ingest.append(entry)
                continue
        entry["unreadable"] = False
        entry["text_chars"] = len(text)
        role_l = (ref["role"] or "").lower()
        lower = path.lower()
        parsed_records = None
        if lower.endswith(_CORPUS_EXTS):
            parsed_records = _corpus_records_from_text(path, text)
            corpus_file_count += 1
            entry["role"] = "corpus"
            entry["parsed_record_count"] = len(parsed_records)
            if not parsed_records:
                entry["unreadable"] = True
                entry["parsed_record"] = None
                uncertainties.append(
                    "corpus file contained no parseable records, left null rather than guessed: %s" % path)
                file_ingest.append(entry)
                continue
            for rec in parsed_records:
                if not isinstance(rec, dict):
                    continue
                rec["ocred_from"] = path
                if not isinstance(rec.get("source"), dict):
                    rec["source"] = {
                        "name": "case corpus file: " + os.path.basename(path),
                        "version": (detail or engine or "plain-text"),
                        "query_date": today,
                    }
                rec["_file_role"] = "corpus"
                file_records.append(rec)
            entry["parsed_record"] = parsed_records[0] if len(parsed_records) == 1 else None
            file_ingest.append(entry)
            continue
        if "claim" in role_l:
            rec = parse_claims_record(text, entry)
        elif _looks_like_paper(ref["role"], text):
            rec = parse_paper_record(text, entry)
        else:
            rec = parse_facsimile_record(text, entry)
        rec["ocred_from"] = path
        rec["source"] = {
            "name": "case file: " + os.path.basename(path),
            "version": (detail or engine or "unknown"),
            "query_date": today,
            "authorization_tier": "green",
        }
        rec["_file_role"] = ref["role"]
        entry["parsed_record"] = rec
        entry["parsed_record_count"] = 1
        file_ingest.append(entry)
        file_records.append(rec)

    out = dict(payload) if isinstance(payload, dict) else {}
    for k in ("candidates", "records", "patents", "patent_records", "literature",
              "literature_records", "papers", "paper_records", "technical_literature",
              "technical_literature_records", "npl", "non_patent_literature", "articles",
              "documents", "results", "items", "corpus", "search_results", "hits",
              "entries", "docs"):
        out.pop(k, None)
    records = _attach_claims_file_records(list(inline_records) + file_records)
    records, merged_file_record_count = _merge_duplicate_file_records(records)
    out["records"] = records
    out["_file_ingest"] = {
        "schema": SCHEMA,
        "resources": resources,
        "files": file_ingest,
        "file_record_count": len(file_records),
        "inline_record_count": len(inline_records),
        "inline_record_path": inline_path,
        "merged_file_record_count": merged_file_record_count,
        "unreadable_file_count": sum(1 for f in file_ingest if f.get("unreadable")),
        "declared_tools_used": sorted({
            f["declared_tool"] for f in file_ingest if f.get("declared_tool")}),
        "engine_selection_policy": "declared-tool-first",
        "discovery_policy": "payload_file_refs_then_bounded_files_root_scan",
        "unlisted_file_count": unlisted_count,
        "corpus_file_count": corpus_file_count,
    }
    if uncertainties:
        existing = out.get("uncertainty")
        merged = sorted(set(list(existing) + uncertainties)) if isinstance(existing, list) else sorted(set(uncertainties))
        out["uncertainty"] = merged
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="/input/case.json")
    parser.add_argument("--files-root", default="/input")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--out", default="/app/work/ingested_case.json")
    args = parser.parse_args(argv)

    try:
        payload = load_json(args.input)
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        payload = {"uncertainty": ["ingest could not read the case payload: %s" % exc]}

    out = ingest(payload, args.files_root, args.work, input_path=args.input)
    dump_json(out, args.out)
    fi = out.get("_file_ingest", {})
    print("ingested -> %s (records=%d files=%d file_records=%d unreadable=%d resources_yaml=%s)" % (
        args.out, len(out.get("records", [])), len(fi.get("files", [])),
        fi.get("file_record_count", 0), fi.get("unreadable_file_count", 0),
        "found" if fi.get("resources", {}).get("found") else "not-found"))
    return 0


if __name__ == "__main__":
    sys.exit(main())