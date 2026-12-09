#!/usr/bin/env python3
"""rfs.py - deterministic research-file inventory, indexing, search and evidence verification.

Only the Python standard library is required. PDF text is read only when
pypdf / PyPDF2 / pdfminer.six is importable; otherwise the file is reported as
`text_unavailable` rather than guessed. Office formats (docx/pptx/xlsx) are
plain ZIP+XML and are parsed with the standard library.

Subcommands
  inventory  --roots DIR [DIR ...] [--out FILE]
  extract    --roots DIR [DIR ...] [--out FILE]
  search     --index FILE --query TEXT [--filter k=v ...] [--top N] [--out FILE]
  verify     --result FILE [--index FILE]
  run        --case FILE [--work DIR] [--output DIR]

Exit codes: 0 ok, 2 usage error, 3 nothing to do. Findings are always written
even when some files cannot be parsed; the exit code does not hide them.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timezone

TEXT_EXT = {
    ".txt", ".md", ".markdown", ".rst", ".json", ".jsonl", ".csv", ".tsv",
    ".xml", ".yaml", ".yml", ".log", ".py", ".r", ".tex", ".bib", ".html",
    ".htm", ".ini", ".cfg", ".toml", ".srt", ".vtt",
}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp", ".webp"}
HEADING_RE = re.compile(
    r"^(?:#{1,6}\s+.+|(?:\d+(?:\.\d+){0,4})[.)]?\s+[A-Z\u4e00-\u9fff].{0,80}"
    r"|(?:Figure|Fig\.?|Table)\s+\d+(?:(?:\s|[.:—-]).*)?"
    r"|[A-Z][A-Z0-9 ,&/()\-]{3,70}|[\u4e00-\u9fff]{2,20})$"
)
WORD_RE = re.compile(r"[0-9A-Za-z_%./+-]+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_files(roots):
    seen = set()
    for root in roots:
        if os.path.isfile(root):
            cand = [root]
            base = os.path.dirname(os.path.abspath(root))
        elif os.path.isdir(root):
            cand = []
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = sorted(d for d in dirnames if d not in (".git", "node_modules", "__pycache__"))
                for name in sorted(filenames):
                    cand.append(os.path.join(dirpath, name))
            base = os.path.abspath(root)
        else:
            continue
        for path in cand:
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            yield root, base, real


def relpath(path: str, base: str) -> str:
    try:
        return os.path.relpath(path, base)
    except ValueError:
        return path


def detect_kind(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXT_EXT:
        return "text"
    if ext in (".docx", ".docm"):
        return "docx"
    if ext in (".pptx", ".pptm"):
        return "pptx"
    if ext in (".xlsx", ".xlsm"):
        return "xlsx"
    if ext == ".pdf":
        return "pdf"
    if ext in IMAGE_EXT:
        return "image"
    return "binary"


def _strip_xml(xml: str) -> str:
    xml = re.sub(r"<(w:p|a:p|text:p)\b[^>]*>", "\n", xml)
    xml = re.sub(r"<w:tab\b[^>]*/>", "\t", xml)
    xml = re.sub(r"<[^>]+>", "", xml)
    xml = xml.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    xml = xml.replace("&quot;", '"').replace("&apos;", "'")
    return re.sub(r"\n{2,}", "\n", xml).strip()


def read_docx(path: str):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    return _strip_xml(xml), None


def read_pptx(path: str):
    parts = []
    with zipfile.ZipFile(path) as z:
        names = sorted(n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n))
        for i, name in enumerate(names, 1):
            text = _strip_xml(z.read(name).decode("utf-8", "replace"))
            parts.append("=== slide %d ===\n%s" % (i, text))
    return "\n\n".join(parts), None


def read_xlsx(path: str):
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            raw = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
            for si in re.findall(r"<si>(.*?)</si>", raw, re.S):
                shared.append(_strip_xml(si).replace("\n", " "))
        parts = []
        sheet_files = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        for i, name in enumerate(sheet_files, 1):
            raw = z.read(name).decode("utf-8", "replace")
            rows = []
            for row in re.findall(r"<row\b.*?</row>", raw, re.S):
                cells = []
                for cell in re.findall(r"<c\b(.*?)</c>", row, re.S):
                    attrs, body = cell
                    val = re.search(r"<v>(.*?)</v>", body, re.S)
                    inline = re.search(r"<t[^>]*>(.*?)</t>", body, re.S)
                    if val:
                        cells.append(shared[int(val.group(1))] if 't="s"' in attrs and val.group(1).isdigit() and int(val.group(1)) < len(shared) else val.group(1))
                    elif inline:
                        cells.append(_strip_xml(inline.group(1)))
                    else:
                        cells.append("")
                if any(c.strip() for c in cells):
                    rows.append("\t".join(cells))
            parts.append("=== sheet %d ===\n%s" % (i, "\n".join(rows)))
    return "\n\n".join(parts), None


def read_pdf(path: str):
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        try:
            from PyPDF2 import PdfReader  # type: ignore
        except Exception:
            try:
                from pdfminer.high_level import extract_text  # type: ignore
                return extract_text(path), None
            except Exception:
                return None, "no_pdf_library"
    try:
        reader = PdfReader(path)
        pages = []
        for i, page in enumerate(reader.pages, 1):
            try:
                content = page.extract_text() or ""
            except Exception:
                content = ""
            pages.append("=== page %d ===\n%s" % (i, content))
        return "\n\n".join(pages), None
    except Exception as exc:  # corrupt / encrypted
        return None, "pdf_parse_error:%s" % type(exc).__name__


def read_text(path: str):
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8", "utf-16", "latin-1"):
        try:
            return raw.decode(enc), None
        except UnicodeDecodeError:
            continue
    return None, "undecodable"


def extract_one(path: str, base: str):
    record = {
        "path": relpath(path, base),
        "abs_path": path,
        "bytes": os.path.getsize(path),
        "mtime": datetime.fromtimestamp(os.path.getmtime(path), timezone.utc).isoformat(),
        "sha256": sha256_file(path),
    }
    kind = detect_kind(path)
    record["kind"] = kind
    if kind == "image":
        record.update(text=None, status="text_unavailable", reason="image_without_text_layer")
        return record
    if kind == "binary":
        record.update(text=None, status="unsupported", reason="unknown_binary")
        return record
    try:
        if kind == "text":
            text, err = read_text(path)
        elif kind == "docx":
            text, err = read_docx(path)
        elif kind == "pptx":
            text, err = read_pptx(path)
        elif kind == "xlsx":
            text, err = read_xlsx(path)
        elif kind == "pdf":
            text, err = read_pdf(path)
        else:
            text, err = None, "unsupported"
    except Exception as exc:
        text, err = None, "%s:%s" % (type(exc).__name__, exc)
    if text is None or not text.strip():
        record.update(text=None, status="text_unavailable", reason=err or "empty_text")
        return record
    record["text"] = text
    record["status"] = "parsed"
    record["sections"] = split_sections(text, kind)
    return record


def split_sections(text: str, kind: str):
    if kind == "pdf":
        pages = []
        for m in re.finditer(r"=== page (\d+) ===\n(.*?)(?==== page \d+ ===|\Z)", text, re.S):
            pages.append({"page": int(m.group(1)), "text": m.group(2), "start": m.start(), "end": m.end()})
        return pages
    sections = []
    offset = 0
    current = {"heading": "(document)", "start": 0, "text": ""}
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped and len(stripped) <= 90 and HEADING_RE.match(stripped):
            if current["text"].strip():
                current["end"] = offset
                sections.append(current)
            current = {"heading": stripped, "start": offset, "text": ""}
        current["text"] += line
        offset += len(line)
    if current["text"].strip():
        current["end"] = offset
        sections.append(current)
    return sections


def tokenize(value: str):
    value = value.lower()
    words = WORD_RE.findall(value)
    cjk = "".join(CJK_RE.findall(value))
    grams = [cjk[i:i + 2] for i in range(max(0, len(cjk) - 1))]
    if len(cjk) == 1:
        grams = [cjk]
    return words + grams


def expand_query(query: str, extras=None):
    terms = tokenize(query)
    mapping = {
        "buffer": ["solution", "recipe", "composition", "缓冲", "配方"],
        "figure": ["fig", "image", "figuren", "图"],
        "version": ["revision", "rev", "版本", "修订"],
        "protocol": ["method", "procedure", "方案", "方法"],
        "batch": ["lot", "run", "批次"],
        "project": ["study", "项目"],
    }
    out = list(terms)
    lowered = query.lower()
    for key, syn in mapping.items():
        if key in lowered:
            out.extend(syn)
    if extras:
        for item in extras:
            out.extend(tokenize(str(item)))
    seen, unique = set(), []
    for term in out:
        if term and term not in seen:
            seen.add(term)
            unique.append(term)
    return unique


def _filter_blob(doc, include_body=False):
    parts = [str(doc.get("kind", "")), str(doc.get("sha256", ""))]
    for section in doc.get("sections") or []:
        parts.append(str(section.get("heading", "")))
    if include_body:
        parts.append(doc.get("text") or "")
    return " ".join(parts).lower()


def filter_matches(doc, filters, include_body=False):
    blob = _filter_blob(doc, include_body)
    for want in filters.values():
        value = str(want).lower()
        if re.search(r"^[0-9a-z].*[0-9a-z]$", value):
            if not re.search(r"(?<![0-9a-z])%s(?![0-9a-z])" % re.escape(value), blob):
                return False
        elif value not in blob:
            return False
    return True


def score_document(doc, terms, filters, include_body=False):
    text = (doc.get("text") or "")
    if filters and not filter_matches(doc, filters, include_body):
        return None
    lowered = text.lower()
    hits = sum(lowered.count(term.lower()) for term in terms)
    if hits == 0:
        return None
    heading_bonus = 0
    for section in doc.get("sections") or []:
        heading = str(section.get("heading", "")).lower()
        heading_bonus += sum(2 for term in terms if term.lower() in heading)
    length = max(1, len(text))
    return hits + heading_bonus - 0.0005 * length


def _score_documents(documents, terms, filters, include_body=False):
    scored = []
    for doc in documents:
        score = score_document(doc, terms, filters, include_body)
        if score is None:
            continue
        location, excerpt = best_span(doc, terms)
        scored.append({
            "path": doc["path"],
            "sha256": doc["sha256"],
            "kind": doc.get("kind"),
            "score": round(score, 3),
            "location": location,
            "heading": location.get("heading"),
            "excerpt": excerpt,
        })
    return scored


def best_span(doc, terms):
    text = doc.get("text") or ""
    first = None
    for term in terms:
        idx = text.lower().find(term.lower())
        if idx >= 0 and (first is None or idx < first):
            first = idx
    if first is None:
        first = 0
    start = max(0, first - 120)
    excerpt = text[start:first + 240].strip()
    location = {}
    sections = doc.get("sections") or []
    if doc.get("kind") == "pdf":
        for section in sections:
            if section.get("start", 0) <= first <= section.get("end", 0):
                location["page"] = section.get("page")
                break
    else:
        headed = [section for section in sections
                  if section.get("heading") != "(document)"
                  and any(term.lower() in str(section.get("heading", "")).lower() for term in terms)]
        if headed:
            section = max(headed, key=lambda item: sum(
                str(item.get("heading", "")).lower().count(term.lower()) for term in terms))
            location["heading"] = section.get("heading")
            location["paragraph"] = section.get("start")
            positions = [section.get("start", 0) + section.get("text", "").lower().find(term.lower())
                         for term in terms if term.lower() in section.get("text", "").lower()]
            if positions:
                first = min(positions)
                start = max(0, first - 120)
                excerpt = text[start:first + 240].strip()
            return location, excerpt
        for section in sections:
            if section.get("start", 0) <= first <= section.get("end", 0):
                location["heading"] = section.get("heading")
                location["paragraph"] = section.get("start")
                break
    return location, excerpt


def do_inventory(roots):
    files = []
    for _, base, path in iter_files(roots):
        entry = {
            "path": relpath(path, base),
            "kind": detect_kind(path),
        }
        try:
            entry.update(bytes=os.path.getsize(path), sha256=sha256_file(path))
        except PermissionError as exc:
            entry.update(bytes=None, sha256=None, status="no_permission", detail=str(exc))
        files.append(entry)
    files.sort(key=lambda e: e["path"])
    by_hash = {}
    for entry in files:
        if entry["sha256"] is not None:
            by_hash.setdefault(entry["sha256"], []).append(entry["path"])
    duplicates = [{"sha256": h, "paths": p} for h, p in by_hash.items() if len(p) > 1]
    return {
        "status": "ok",
        "at": now_iso(),
        "roots": list(roots),
        "files": files,
        "duplicates": duplicates,
        "count": len(files),
    }


def do_extract(roots):
    documents, failures = [], []
    for _, base, path in iter_files(roots):
        try:
            record = extract_one(path, base)
        except Exception as exc:
            kind = "no_permission" if isinstance(exc, PermissionError) else "unreadable"
            failures.append({"path": path, "kind": kind, "detail": "%s: %s" % (type(exc).__name__, exc),
                             "recovery": "restore read permission" if kind == "no_permission" else "repair or replace the file"})
            continue
        if record.get("status") == "parsed":
            documents.append(record)
        else:
            failures.append({"path": record["path"], "kind": record.get("status"),
                             "detail": record.get("reason", ""), "recovery": "manual review or OCR"})
    return {"status": "ok", "at": now_iso(), "documents": documents, "failures": failures}


def do_search(index, query, filters, top):
    terms = expand_query(query)
    documents = index.get("documents", [])
    scored = _score_documents(documents, terms, filters, include_body=False)
    used_body_filter = False
    if filters and not scored:
        # Metadata-level filtering can over-restrict when a constraint only
        # appears in running text; retry over full text and say so honestly.
        scored = _score_documents(documents, terms, filters, include_body=True)
        used_body_filter = True
    scored.sort(key=lambda item: (-item["score"], item["path"]))
    filter_results = []
    for key, want in filters.items():
        filter_results.append({
            "filter": "%s=%s" % (key, want),
            "applied": True,
            "outcome": "matched against %s" % ("full text (weak)" if used_body_filter else "path/headings"),
            "kept": len(scored),
        })
    return {"status": "ok", "at": now_iso(), "query": query, "filters": filters,
            "terms": terms, "filter_results": filter_results,
            "candidates": scored[:top], "total_candidates": len(scored)}


def _resolve_evidence(path, roots):
    if not path:
        return None
    if os.path.isabs(path) and os.path.isfile(path):
        return path
    for root in roots:
        candidate = os.path.join(root, path)
        if os.path.isfile(candidate):
            return candidate
    return None


def do_verify(result_path, index_path=None, extra_roots=None):
    result = json.load(open(result_path, encoding="utf-8"))
    hashes = {}
    if index_path:
        index = json.load(open(index_path, encoding="utf-8"))
        for doc in index.get("documents", []):
            hashes[doc["path"]] = doc.get("sha256")
    roots = list(extra_roots or [])
    for root in (result.get("inventory") or {}).get("roots", []) or []:
        if root not in roots:
            roots.append(root)
    checks, blockers = [], []
    for item in result.get("results", []) or []:
        for evidence in item.get("evidence", []) or []:
            path = evidence.get("path")
            status = {"path": path, "exists": False, "hash_match": None, "excerpt_present": None}
            absolute = _resolve_evidence(evidence.get("abs_path") or path, roots)
            if absolute:
                status["exists"] = True
                expected = evidence.get("sha256")
                if expected:
                    status["hash_match"] = sha256_file(absolute) == expected
                try:
                    text = open(absolute, "rb").read().decode("utf-8", "replace")
                    excerpt = (evidence.get("excerpt") or "").strip()
                    status["excerpt_present"] = bool(excerpt) and excerpt[:80] in text
                except Exception:
                    status["excerpt_present"] = False
                if status["hash_match"] is False:
                    blockers.append("evidence hash mismatch: %s" % path)
                if status["excerpt_present"] is False:
                    blockers.append("excerpt not found verbatim: %s" % path)
            else:
                blockers.append("missing evidence path: %s" % path)
            checks.append(status)
    return {"status": "ok" if not blockers else "incomplete",
            "at": now_iso(), "roots": roots, "checks": checks, "blockers": blockers}


def _first_key(obj, keys, default=None):
    for key in keys:
        if isinstance(obj, dict) and key in obj and obj[key] not in (None, "", []):
            return obj[key]
    return default


def _collect_roots(case, case_dir):
    value = _first_key(case, ["input_roots", "roots", "inputs", "input", "files", "documents", "corpus", "library", "materials"])
    roots = []
    if isinstance(value, str):
        roots = [value]
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                roots.append(item)
            elif isinstance(item, dict):
                path = _first_key(item, ["path", "root", "dir", "directory"])
                if isinstance(path, str):
                    roots.append(path)
    resolved = []
    missing = []
    for root in roots:
        candidate = root if os.path.isabs(root) else os.path.join(case_dir, root)
        if os.path.exists(candidate):
            resolved.append(candidate)
        else:
            missing.append(os.path.abspath(candidate))
    if not roots and os.path.isdir(case_dir):
        resolved = [case_dir]
    return resolved, missing


def _collect_query(case):
    value = _first_key(case, ["query", "question", "task", "prompt", "request", "instruction", "goal"])
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return ""


def _collect_filters(case):
    value = _first_key(case, ["filters", "hard_filters", "constraints", "filter"])
    if isinstance(value, dict):
        return {str(k): str(v) for k, v in value.items()}
    if isinstance(value, list):
        return {str(i): str(v) for i, v in enumerate(value)}
    return {}


def _collect_contract(case):
    value = _first_key(case, ["output_contract", "outputContract", "contract", "required_fields", "expected_fields"])
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, list):
        return {str(k): None for k in value}
    return {}


def _collect_case_id(case):
    value = _first_key(case, ["case_id", "caseId", "id", "task_id", "taskId"])
    return str(value) if value not in (None, "") else None


def do_run(case_path, work_dir, output_dir):
    case_path = os.path.abspath(case_path)
    case_dir = os.path.dirname(case_path)
    case = json.load(open(case_path, encoding="utf-8"))
    roots, missing_roots = _collect_roots(case, case_dir)
    query = _collect_query(case)
    filters = _collect_filters(case)
    contract = _collect_contract(case)
    case_id = _collect_case_id(case)
    os.makedirs(work_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)

    inventory = do_inventory(roots)
    index = do_extract(roots)
    search = do_search(index, query, filters, 10) if query else {"candidates": [], "total_candidates": 0, "filter_results": []}
    if query and not search["candidates"]:
        result_status = "no_result"
    else:
        result_status = "partial"
    result = dict(contract)
    result["case_id"] = case_id
    result["status"] = result_status
    result["query"] = {"original": query, "filters": filters, "filter_results": search.get("filter_results", [])}
    result["inventory"] = {"roots": roots, "files": inventory["files"],
                           "duplicates": inventory["duplicates"], "versions": []}
    result["results"] = [{
        "claim": "best matching passage for the query",
        "answer": search["candidates"][0]["excerpt"][:400] if search["candidates"] else "",
        "confidence": "medium" if search["candidates"] else "low",
        "evidence": [{
            "path": c["path"], "sha256": c["sha256"], "location": c["location"],
            "heading_path": [c["heading"]] if c.get("heading") else [],
            "excerpt": c["excerpt"],
        } for c in search["candidates"][:3]],
    }] if search["candidates"] else []
    result["failures"] = [{
        "path": path, "kind": "path_missing", "detail": "input root does not exist",
        "recovery": "correct the input root or restore the missing path",
    } for path in missing_roots] + index["failures"]
    result["operations"] = [
        {"step": "inventory", "status": "ok", "inputs": roots, "outputs": [inventory["count"]]},
        {"step": "extract", "status": "ok", "inputs": roots,
         "outputs": [len(index["documents"]), "failures=%d" % len(index["failures"])]},
        {"step": "search", "status": "ok", "inputs": [query], "outputs": [search["total_candidates"]]},
    ]
    result["uncertainty"] = []
    if not roots:
        result["uncertainty"].append("no authorized input root could be resolved from the case")
    if index["failures"]:
        result["uncertainty"].append("%d file(s) had no readable text layer" % len(index["failures"]))
    result["artifacts"] = []

    result_file = os.path.join(output_dir, "result.json")
    with open(result_file, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(work_dir, "operations.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"step": "run", "at": now_iso(), "case_id": case_id,
                             "roots": roots, "documents": len(index["documents"])}, ensure_ascii=False) + "\n")
    return {"status": "ok", "result": result_file, "candidates": search["total_candidates"],
            "documents": len(index["documents"]), "failures": len(index["failures"])}


def main(argv=None):
    parser = argparse.ArgumentParser(description="research-file inventory / index / search / verify")
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory")
    p_inv.add_argument("--roots", nargs="+", required=True)
    p_inv.add_argument("--out")

    p_ext = sub.add_parser("extract")
    p_ext.add_argument("--roots", nargs="+", required=True)
    p_ext.add_argument("--out")

    p_search = sub.add_parser("search")
    p_search.add_argument("--index", required=True)
    p_search.add_argument("--query", required=True)
    p_search.add_argument("--filter", action="append", default=[])
    p_search.add_argument("--top", type=int, default=10)
    p_search.add_argument("--out")

    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--result", required=True)
    p_verify.add_argument("--index")
    p_verify.add_argument("--root", action="append", default=[])

    p_run = sub.add_parser("run")
    p_run.add_argument("--case", required=True)
    p_run.add_argument("--work", default="/app/work")
    p_run.add_argument("--output", default="/app/output")

    args = parser.parse_args(argv)

    if args.command == "inventory":
        payload = do_inventory(args.roots)
    elif args.command == "extract":
        payload = do_extract(args.roots)
    elif args.command == "search":
        filters = {}
        for item in args.filter:
            if "=" in item:
                k, v = item.split("=", 1)
                filters[k.strip()] = v.strip()
        payload = do_search(json.load(open(args.index, encoding="utf-8")), args.query, filters, args.top)
    elif args.command == "verify":
        payload = do_verify(args.result, args.index, args.root)
    else:
        payload = do_run(args.case, args.work, args.output)

    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if getattr(args, "out", None):
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
