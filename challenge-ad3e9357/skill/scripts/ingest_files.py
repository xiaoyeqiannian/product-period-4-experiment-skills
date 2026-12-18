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

from common import discover_records, dump_json, extract_identifiers, load_json  # noqa: E402

SCHEMA = "patent-search-skill/ingest-files/1.0"

# Keys that may hold ordered file references (paths) in an unknown case schema.
FILE_REF_KEYS = (
    "files",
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
_INID_LINE = [
    (re.compile(r"^\s*\(?\s*(?:10|11|86)\s*\)?"), "publication_number"),
    (re.compile(r"^\s*\(?\s*21\s*\)?"), "application_number"),
    (re.compile(r"^\s*\(?\s*22\s*\)?"), "filing_date"),
    (re.compile(r"^\s*\(?\s*30\s*\)?"), "priority_line"),
    (re.compile(r"^\s*\(?\s*45\s*\)?"), "publication_date"),
    (re.compile(r"^\s*\(?\s*51\s*\)?"), "classification"),
    (re.compile(r"^\s*\(?\s*54\s*\)?"), "title"),
    (re.compile(r"^\s*\(?\s*57\s*\)?"), "abstract"),
    (re.compile(r"^\s*\(?\s*71\s*\)?"), "applicant"),
    (re.compile(r"^\s*\(?\s*72\s*\)?"), "inventor"),
    (re.compile(r"^\s*\(?\s*13\s*\)?"), "kind_code"),
]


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
    "tesseract": ("tesseract",),
    "pdftotext": ("pdftotext",),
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

    Only explicit file-ish keys are consulted, so record locators or prose are
    never mistaken for local files. Remote URLs are skipped (they are not files
    to read from disk).
    """
    refs = []
    seen = set()

    def add(value, key):
        for entry in _as_list(value):
            item = _file_ref_item(entry, key)
            if item and item["path"] not in seen:
                seen.add(item["path"])
                refs.append(item)

    if isinstance(payload, dict):
        for key in FILE_REF_KEYS:
            add(payload.get(key), key)
        if isinstance(payload.get("data"), dict):
            for key in FILE_REF_KEYS:
                add(payload["data"].get(key), key)
    return refs


def resolve_path(path, files_root):
    if os.path.isabs(path):
        return path
    return os.path.abspath(os.path.join(files_root, path))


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


def _extract_pdf_python(path, lib):
    if lib == "pypdf":
        from pypdf import PdfReader
    else:
        from PyPDF2 import PdfReader
    reader = PdfReader(path)
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _tool_version(tool):
    try:
        proc = subprocess.run([tool, "-v"], capture_output=True, timeout=10)
        line = (proc.stdout or proc.stderr).decode("utf-8", "replace")
        return line.strip().splitlines()[0][:120] if line.strip() else None
    except Exception:
        return None


def _run_pdf_text_exe(exe, path):
    """Try one executable as a PDF text extractor across common arg shapes."""
    for argv in ([exe, path], [exe, "-layout", path, "-"], [exe, path, "-"]):
        try:
            proc = subprocess.run(argv, capture_output=True, timeout=60)
            text = (proc.stdout or b"").decode("utf-8", "replace")
            if text.strip():
                return text
        except Exception:
            continue
    return None


def _run_ocr_exe(exe, path):
    """Run one OCR executable across ``outbase`` and stdout shapes; return
    ``(text_or_None, version_or_None, error_or_None)``."""
    version = _tool_version(exe)
    err = None
    with tempfile.TemporaryDirectory() as tmp:
        outbase = os.path.join(tmp, "ocr")
        try:
            subprocess.run([exe, path, outbase], capture_output=True, timeout=120)
        except Exception as exc:
            err = "error: %s" % exc
        txt = outbase + ".txt"
        if os.path.isfile(txt):
            try:
                text = open(txt, "r", encoding="utf-8", errors="replace").read()
            except OSError:
                text = ""
            if text.strip():
                return text, version, None
        try:
            proc = subprocess.run([exe, path], capture_output=True, timeout=120)
            text = (proc.stdout or b"").decode("utf-8", "replace")
            if text.strip():
                return text, version, None
        except Exception as exc:
            err = err or ("error: %s" % exc)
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
            for lib in ("pypdf", "PyPDF2"):
                if _py_module_available(lib):
                    try:
                        return (_extract_pdf_python(path, lib), lib, "python library",
                                pdf_name,
                                "environment/resources.yaml declares %s (no live executable); resolved to python library %s"
                                % (pdf_name, lib))
                    except Exception as exc:
                        return (None, lib, "error: %s" % exc, pdf_name,
                                "declared %s; python library %s failed: %s" % (pdf_name, lib, exc))
            return (None, None, "no PDF text extractor available", pdf_name,
                    "environment/resources.yaml declares %s but neither pdftotext nor pypdf/PyPDF2 is available"
                    % pdf_name)
        # No declaration: unchanged engine order, now with an explicit basis.
        for lib in ("pypdf", "PyPDF2"):
            if _py_module_available(lib):
                try:
                    return (_extract_pdf_python(path, lib), lib, "python library",
                            None, "no declared pdf-text-tool; python library %s" % lib)
                except Exception as exc:
                    return (None, lib, "error: %s" % exc, None,
                            "python library %s failed: %s" % (lib, exc))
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


def ocr_fallback(path, role, resources):
    """OCR an image-only page using the declared OCR tool when present.

    Honors ``environment/resources.yaml``: when ``ocr-tool`` is declared its own
    executable is tried first, then ``tesseract``; otherwise ``tesseract`` then a
    literal ``ocr-tool``. Honest ``None`` when no engine is available — an
    unreadable fax is never guessed.
    """
    exes = _ocr_candidates(resources)
    declared_tool = _ocr_declared_tool(resources)
    for exe in exes:
        if not shutil.which(exe):
            continue
        text, version, err = _run_ocr_exe(exe, path)
        if text and text.strip():
            basis = ("environment/resources.yaml declares %s; resolved to executable %s"
                     % (declared_tool, exe)) if declared_tool else \
                    "executable %s (not declared; fallback)" % exe
            return text, exe, version or "ocr engine", declared_tool, basis
    return (None, None,
            "ocr-tool/tesseract unavailable; image-only fax left unread (honest null, not fabricated)",
            declared_tool,
            "no OCR engine available among %s" % ", ".join(exes))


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


def parse_facsimile_record(text, file_meta):
    """Map facsimile bibliographic zones (INID codes) to record fields."""
    rec = {"document_type": "patent"}
    priority_parts = []
    claims_lines = []
    in_claims = False
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if re.match(r"(?i)^(what is claimed|claims|claim\s*1|1\.\s*(an?|a)\s)", stripped):
            in_claims = True
        if in_claims and stripped:
            claims_lines.append(stripped)
        for pattern, field in _INID_LINE:
            m = pattern.match(stripped)
            if not m:
                continue
            value = stripped[m.end():].lstrip(" \t:.-").strip()
            if not value:
                break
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
            break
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
        dm = re.search(r"\b(\d{1,2}\.\d{1,2}\.\d{2,4})\b", line)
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

def _record_identifier_keys(record):
    """Normalized identifier comparison keys present on a record."""
    keys = set()
    for field, norm in extract_identifiers(record).items():
        if field == "_alias_sources" or not isinstance(norm, dict):
            continue
        if norm.get("normalized"):
            keys.add(norm["normalized"])
    return keys


def _attach_claims_file_records(records):
    """Attach a claims-file record's ``claim_versions`` to the record that shares
    a normalized identifier, and drop the standalone claims row when attached.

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


def ingest(payload, files_root, work_dir):
    """Merge inline records with file-derived records and attach provenance."""
    resources = read_resources_yaml(files_root)
    refs = discover_file_refs(payload)
    inline_records, inline_path = discover_records(payload)

    file_records = []
    file_ingest = []
    uncertainties = []

    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    for ref in refs:
        path = resolve_path(ref["path"], files_root)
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
            "byte_size": byte_size,
            "extraction_engine": engine,
            "extraction_detail": detail,
            "declared_tool": declared_tool,
            "engine_selection_basis": basis,
        }
        if not text or not text.strip():
            ocr_text, ocr_engine, ocr_detail, ocr_declared, ocr_basis = ocr_fallback(path, ref["role"], resources)
            if ocr_text and ocr_text.strip():
                text, engine, detail = ocr_text, ocr_engine, ocr_detail
                entry["extraction_engine"] = engine
                entry["extraction_detail"] = detail
                entry["declared_tool"] = ocr_declared
                entry["engine_selection_basis"] = ocr_basis
            else:
                entry["parsed_record"] = None
                entry["unreadable"] = True
                entry["declared_tool"] = ocr_declared
                entry["engine_selection_basis"] = ocr_basis
                reason = (ocr_detail or detail or "unknown")
                uncertainties.append(
                    "file unreadable, left null rather than guessed: %s (%s)" % (path, reason))
                file_ingest.append(entry)
                continue
        entry["unreadable"] = False
        entry["text_chars"] = len(text)
        role_l = (ref["role"] or "").lower()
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
        file_ingest.append(entry)
        file_records.append(rec)

    out = dict(payload) if isinstance(payload, dict) else {}
    for k in ("candidates", "records", "patents", "results", "items",
              "corpus", "search_results"):
        out.pop(k, None)
    records = _attach_claims_file_records(list(inline_records) + file_records)
    out["records"] = records
    out["_file_ingest"] = {
        "schema": SCHEMA,
        "resources": resources,
        "files": file_ingest,
        "file_record_count": len(file_records),
        "inline_record_count": len(inline_records),
        "inline_record_path": inline_path,
        "unreadable_file_count": sum(1 for f in file_ingest if f.get("unreadable")),
        "declared_tools_used": sorted({
            f["declared_tool"] for f in file_ingest if f.get("declared_tool")}),
        "engine_selection_policy": "declared-tool-first",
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

    out = ingest(payload, args.files_root, args.work)
    dump_json(out, args.out)
    fi = out.get("_file_ingest", {})
    print("ingested -> %s (records=%d files=%d file_records=%d unreadable=%d resources_yaml=%s)" % (
        args.out, len(out.get("records", [])), len(fi.get("files", [])),
        fi.get("file_record_count", 0), fi.get("unreadable_file_count", 0),
        "found" if fi.get("resources", {}).get("found") else "not-found"))
    return 0


if __name__ == "__main__":
    sys.exit(main())