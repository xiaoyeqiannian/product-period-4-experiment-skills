#!/usr/bin/env python3
"""Extract supplied inputs into page/section/line-indexed text and search it.

Usage:
    python3 scripts/source_index.py build INPUT_DIR OUTPUT_DIR
    python3 scripts/source_index.py search INDEX_JSON "<phrase>" [--max N] [--json]
    python3 scripts/source_index.py outline INDEX_JSON [--file FILE]

Only the Python standard library is used. PDF extraction prefers
`pdftotext -layout -enc UTF-8` (form-feed page boundaries) with `pdfinfo` for
the page count; when unavailable it tries pypdf/PyPDF2, PyMuPDF (fitz),
pdfplumber, and pdfminer. Page numbers are 1-based original PDF pages.
Non-paginated text files record page=null so no page number is invented.

Section detection is heuristic (markdown/numbered/named headings and short
all-caps lines); always confirm a section name against the extracted text.
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

TEXT_EXTS = {
    ".md", ".markdown", ".txt", ".text", ".rst", ".tex", ".json", ".csv",
    ".tsv", ".jsonl", ".yaml", ".yml", ".xml", ".html", ".htm", ".log",
}
PDF_EXTS = {".pdf"}
MAX_FILE_BYTES = 100 * 1024 * 1024

NAMED_HEADING = re.compile(
    r"^(abstract|summary|摘\s*要|introduction|引\s*言|背\s*景|"
    r"methods?|materials?\s+and\s+methods?|methodology|方\s*法|资料与方法|"
    r"results?|结\s*果|discussion|讨\s*论|conclusions?|结\s*论|"
    r"references|bibliography|参考文献|acknowledge?ments?|致\s*谢|"
    r"appendix(?:\s+[A-Z0-9]+)?|附\s*录(?:\s*[A-Z0-9一二三四五六七八九十]+)?|"
    r"supplementary\s+(?:material|information|methods|results|tables|figures))$",
    re.I,
)
MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
NUM_HEADING = re.compile(
    r"^(\d+(?:\.\d+)*)[.)]?\s+([A-Z][A-Za-z&:\-]*(?:\s+[A-Za-z&:\-]+){0,8})$"
)
CN_NUM_HEADING = re.compile(r"^(\d+(?:\.\d+)*)[.)、]?\s+([\u4e00-\u9fff][^。！？；，]{0,36})$")
CN_ORDINAL_HEADING = re.compile(r"^([一二三四五六七八九十]+)[、.]\s*(\S.{0,36})$")
CAPTION_START = re.compile(r"^(table|figure|fig\.?|表|图)\s*[\dA-Z一二三四五六七八九十]", re.I)


def collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def split_form_feeds(raw: str) -> list:
    parts = raw.split("\f")
    if len(parts) > 1 and parts[-1].strip() == "":
        parts = parts[:-1]
    return parts or [""]


def _run(cmd: list, timeout: int = 180):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout)
    except Exception:  # noqa: BLE001
        return None


def pdf_page_count(path: Path):
    exe = shutil.which("pdfinfo")
    if not exe:
        return None
    proc = _run([exe, str(path)])
    if proc is None or proc.returncode != 0:
        return None
    match = re.search(rb"^Pages:\s+(\d+)", proc.stdout, re.M)
    return int(match.group(1)) if match else None


def _pdf_with_pdftotext(path: Path, errors: list):
    exe = shutil.which("pdftotext")
    if not exe:
        return None
    proc = _run([exe, "-layout", "-enc", "UTF-8", str(path), "-"])
    if proc is None:
        errors.append("pdftotext could not be executed")
        return None
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip().replace("\n", " ")
        errors.append(f"pdftotext failed: {err[:160]}")
        return None
    text = proc.stdout.decode("utf-8", errors="replace")
    if not text.strip():
        errors.append("pdftotext returned empty text")
        return None
    pages = split_form_feeds(text)
    expected = pdf_page_count(path)
    if expected and len(pages) > expected:
        pages = pages[:expected]
    return pages, "pdftotext -layout -enc UTF-8", expected


def _pdf_with_pypdf(path: Path, errors: list):
    reader_cls = None
    try:
        from pypdf import PdfReader as reader_cls  # type: ignore
    except Exception:  # noqa: BLE001
        try:
            from PyPDF2 import PdfReader as reader_cls  # type: ignore
        except Exception:  # noqa: BLE001
            return None
    try:
        reader = reader_cls(str(path))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # noqa: BLE001
        errors.append(f"pypdf failed: {str(exc)[:120]}")
        return None
    if not any(page.strip() for page in pages):
        errors.append("pypdf returned empty text")
        return None
    return pages, "pypdf", len(pages)


def _pdf_with_fitz(path: Path, errors: list):
    try:
        import fitz  # type: ignore
    except Exception:  # noqa: BLE001
        return None
    try:
        doc = fitz.open(str(path))
        pages = [(page.get_text("text") or "") for page in doc]
        doc.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"fitz failed: {str(exc)[:120]}")
        return None
    if not any(page.strip() for page in pages):
        errors.append("fitz returned empty text")
        return None
    return pages, "PyMuPDF", len(pages)


def _pdf_with_pdfplumber(path: Path, errors: list):
    try:
        import pdfplumber  # type: ignore
    except Exception:  # noqa: BLE001
        return None
    try:
        with pdfplumber.open(str(path)) as pdf:
            pages = [(page.extract_text() or "") for page in pdf.pages]
    except Exception as exc:  # noqa: BLE001
        errors.append(f"pdfplumber failed: {str(exc)[:120]}")
        return None
    if not any(page.strip() for page in pages):
        errors.append("pdfplumber returned empty text")
        return None
    return pages, "pdfplumber", len(pages)


def _pdf_with_pdfminer(path: Path, errors: list):
    try:
        from pdfminer.high_level import extract_text  # type: ignore
    except Exception:  # noqa: BLE001
        return None
    try:
        text = extract_text(str(path))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"pdfminer failed: {str(exc)[:120]}")
        return None
    if not text.strip():
        errors.append("pdfminer returned empty text")
        return None
    pages = split_form_feeds(text)
    return pages, "pdfminer", len(pages)


def extract_pdf(path: Path):
    errors: list = []
    for extractor in (
        _pdf_with_pdftotext,
        _pdf_with_pypdf,
        _pdf_with_fitz,
        _pdf_with_pdfplumber,
        _pdf_with_pdfminer,
    ):
        result = extractor(path, errors)
        if result:
            pages, name, page_count = result
            return {
                "pages": pages,
                "extractor": name,
                "page_count": page_count or len(pages),
                "error": None,
                "errors": errors,
            }
    return {
        "pages": None,
        "extractor": None,
        "page_count": pdf_page_count(path),
        "error": "; ".join(errors) or "no PDF text extractor available",
        "errors": errors,
    }


def heading_of(line: str):
    stripped = line.strip().replace("\t", " ")
    if not stripped or len(stripped) > 120:
        return None
    match = MD_HEADING.match(stripped)
    if match:
        return collapse_ws(match.group(2))
    if NAMED_HEADING.match(stripped):
        return collapse_ws(stripped)
    match = NUM_HEADING.match(stripped)
    if match and len(stripped) <= 90 and not stripped.endswith((".", "。", "?", "！", "!", ";")):
        return collapse_ws(stripped)
    match = CN_NUM_HEADING.match(stripped)
    if match and len(stripped) <= 60:
        return collapse_ws(stripped)
    match = CN_ORDINAL_HEADING.match(stripped)
    if match and len(stripped) <= 50 and not stripped.endswith(("。", "；")):
        return collapse_ws(stripped)
    if CAPTION_START.match(stripped):
        return None
    if 3 <= len(stripped) <= 80 and re.search(r"[A-Za-z]", stripped):
        letters = [ch for ch in stripped if ch.isalpha()]
        words = stripped.split()
        if (
            letters
            and sum(1 for ch in letters if ch.isupper()) / len(letters) >= 0.85
            and len(words) <= 10
            and not stripped.endswith((".", ",", ";"))
        ):
            return collapse_ws(stripped)
    return None


def safe_text_name(rel: str, used: set) -> str:
    base = re.sub(r"[^\w.-]+", "_", rel, flags=re.UNICODE).strip("._") or "file"
    name = base + ".txt"
    if name in used:
        digest = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:6]
        name = f"{base}-{digest}.txt"
    used.add(name)
    return name


def iter_input_files(input_dir: Path, output_dir: Path):
    out_resolved = output_dir.resolve()
    for dirpath, dirs, files in os.walk(input_dir):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
        current = Path(dirpath)
        if current.resolve() == out_resolved or out_resolved in current.resolve().parents:
            dirs[:] = []
            continue
        for name in sorted(files):
            if name.startswith("."):
                continue
            path = current / name
            if path.is_symlink() or not path.is_file():
                continue
            yield path, path.relative_to(input_dir).as_posix()


def build(input_dir: Path, output_dir: Path) -> int:
    if not input_dir.is_dir():
        print(f"ERROR: input directory not found: {input_dir}", file=sys.stderr)
        return 2
    output_dir.mkdir(parents=True, exist_ok=True)
    text_dir = output_dir / "text"
    text_dir.mkdir(parents=True, exist_ok=True)
    used_names: set = set()

    files_meta: dict = {}
    sections: list = []
    errors: list = []
    line_records: list = []

    for path, rel in iter_input_files(input_dir, output_dir):
        ext = path.suffix.lower()
        if ext not in PDF_EXTS and ext not in TEXT_EXTS:
            continue
        try:
            size = path.stat().st_size
        except OSError as exc:
            files_meta[rel] = {
                "kind": "pdf" if ext in PDF_EXTS else "text",
                "extractor": None,
                "page_count": None,
                "paginated": ext in PDF_EXTS,
                "chars": 0,
                "line_count": 0,
                "text_path": None,
                "error": f"cannot stat: {exc}",
            }
            errors.append(f"{rel}: cannot stat: {exc}")
            continue
        if size > MAX_FILE_BYTES:
            files_meta[rel] = {
                "kind": "pdf" if ext in PDF_EXTS else "text",
                "extractor": None,
                "page_count": None,
                "paginated": ext in PDF_EXTS,
                "chars": 0,
                "line_count": 0,
                "text_path": None,
                "error": f"file too large ({size} bytes)",
            }
            errors.append(f"{rel}: file too large ({size} bytes)")
            continue

        if ext in PDF_EXTS:
            extracted = extract_pdf(path)
            pages = extracted["pages"]
            extractor = extracted["extractor"]
            page_count = extracted["page_count"]
            error = extracted["error"]
            paginated = True
            if error or pages is None:
                files_meta[rel] = {
                    "kind": "pdf",
                    "extractor": extractor,
                    "page_count": page_count,
                    "paginated": True,
                    "chars": 0,
                    "line_count": 0,
                    "text_path": None,
                    "error": error,
                }
                errors.append(f"{rel}: {error}")
                continue
            kind = "pdf"
        else:
            try:
                raw = path.read_bytes().decode("utf-8-sig", errors="replace")
            except OSError as exc:
                files_meta[rel] = {
                    "kind": "text",
                    "extractor": None,
                    "page_count": None,
                    "paginated": False,
                    "chars": 0,
                    "line_count": 0,
                    "text_path": None,
                    "error": f"cannot read: {exc}",
                }
                errors.append(f"{rel}: cannot read: {exc}")
                continue
            paginated = "\f" in raw
            pages = split_form_feeds(raw) if paginated else [raw]
            extractor = "text"
            page_count = len(pages) if paginated else None
            error = None
            kind = "text"

        text_name = safe_text_name(rel, used_names)
        text_rel = f"text/{text_name}"
        extracted_text = "\f".join(pages)
        try:
            (text_dir / text_name).write_text(extracted_text, encoding="utf-8")
        except OSError as exc:
            errors.append(f"{rel}: cannot write extracted text: {exc}")
            files_meta[rel] = {
                "kind": kind,
                "extractor": extractor,
                "page_count": page_count,
                "paginated": paginated,
                "chars": len(extracted_text),
                "line_count": 0,
                "text_path": None,
                "error": f"cannot write extracted text: {exc}",
            }
            continue

        current_section = ""
        line_no = 0
        file_line_count = 0
        for page_index, page_text in enumerate(pages, start=1):
            page_value = page_index if paginated else None
            for raw_line in page_text.splitlines():
                line_no += 1
                file_line_count += 1
                line = raw_line.rstrip()
                heading = heading_of(line) if line.strip() else None
                if heading:
                    current_section = heading
                    sections.append(
                        {
                            "file": rel,
                            "section": heading,
                            "page": page_value,
                            "line": line_no,
                        }
                    )
                if line.strip():
                    line_records.append(
                        {
                            "file": rel,
                            "line": line_no,
                            "page": page_value,
                            "section": current_section,
                            "text": line,
                        }
                    )

        files_meta[rel] = {
            "kind": kind,
            "extractor": extractor,
            "page_count": page_count,
            "paginated": paginated,
            "chars": len(extracted_text),
            "line_count": file_line_count,
            "text_path": text_rel,
            "error": None,
        }

    lines_path = output_dir / "lines.jsonl"
    with lines_path.open("w", encoding="utf-8") as handle:
        for record in line_records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    index = {
        "schema": "source-index/v1",
        "input_dir": str(input_dir),
        "files": files_meta,
        "sections": sections,
        "errors": errors,
        "lines_path": "lines.jsonl",
        "text_dir": "text",
        "line_count": len(line_records),
    }
    index_path = output_dir / "index.json"
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"indexed files: {len(files_meta)}  lines: {len(line_records)}  errors: {len(errors)}")
    print(f"index: {index_path}")
    for rel, meta in files_meta.items():
        if meta["error"]:
            print(f"WARN: {rel}: {meta['error']}")
        else:
            detail = f"pages={meta['page_count']}" if meta["kind"] == "pdf" else f"lines={meta['line_count']}"
            print(f"  {rel}: {meta['kind']} {detail} chars={meta['chars']} via {meta['extractor']}")
    return 0


def _load_lines(index_path: Path, index: dict) -> list:
    lines_path = index_path.parent / index.get("lines_path", "lines.jsonl")
    records = []
    with lines_path.open("r", encoding="utf-8") as handle:
        for raw in handle:
            raw = raw.strip()
            if raw:
                records.append(json.loads(raw))
    return records


def _find_all(haystack: str, needle: str, limit: int):
    hits = []
    start = 0
    while len(hits) < limit:
        pos = haystack.find(needle, start)
        if pos < 0:
            break
        hits.append(pos)
        start = pos + max(1, len(needle))
    return hits


def _hit_from_span(records: list, start_index: int, end_index: int, mode: str) -> dict:
    start_rec = records[start_index]
    end_rec = records[end_index]
    excerpt = collapse_ws(" ".join(rec["text"] for rec in records[start_index : end_index + 1]))
    page = start_rec.get("page")
    end_page = end_rec.get("page")
    if page is not None and end_page is not None and end_page != page:
        page_label = f"{page}-{end_page}"
    else:
        page_label = page
    section = start_rec.get("section") or None
    return {
        "file": start_rec["file"],
        "line": start_rec["line"],
        "end_line": end_rec["line"],
        "page": page_label,
        "section": section,
        "mode": mode,
        "excerpt": excerpt,
    }


def search(index_path: Path, phrase: str, max_hits: int, as_json: bool = False) -> int:
    if not index_path.is_file():
        print(f"ERROR: index not found: {index_path}", file=sys.stderr)
        return 2
    query = collapse_ws(phrase)
    if not query:
        print("ERROR: empty search phrase", file=sys.stderr)
        return 2
    index = json.loads(index_path.read_text(encoding="utf-8"))
    records = _load_lines(index_path, index)

    by_file: dict = {}
    for record in records:
        by_file.setdefault(record["file"], []).append(record)

    results: list = []
    limit = max(1, max_hits)

    for rel in sorted(by_file):
        recs = by_file[rel]
        texts = [collapse_ws(rec["text"]) for rec in recs]
        line_starts = []
        pos = 0
        for text in texts:
            line_starts.append(pos)
            pos += len(text) + 1
        joined = " ".join(texts)

        exact_positions = _find_all(joined, query, limit - len(results))
        if exact_positions:
            for position in exact_positions:
                start_idx = bisect.bisect_right(line_starts, position) - 1
                end_idx = bisect.bisect_right(line_starts, position + len(query) - 1) - 1
                start_idx = max(0, min(start_idx, len(recs) - 1))
                end_idx = max(start_idx, min(end_idx, len(recs) - 1))
                results.append(_hit_from_span(recs, start_idx, end_idx, "exact"))
            if len(results) >= limit:
                break
            continue

        folded_parts = []
        folded_lines = []
        for index_in_file, text in enumerate(texts):
            folded = fold(text)
            folded_parts.append(folded)
            folded_lines.extend([index_in_file] * len(folded))
            folded_parts.append(" ")
            folded_lines.append(index_in_file)
        folded_joined = "".join(folded_parts)
        folded_query = fold(query)
        folded_positions = _find_all(folded_joined, folded_query, limit - len(results))
        mode = "case-insensitive"
        positions = folded_positions

        if not positions:
            compact_chars = []
            compact_lines = []
            for index_in_file, text in enumerate(texts):
                folded = fold(text)
                for ch in folded:
                    if not ch.isspace():
                        compact_chars.append(ch)
                        compact_lines.append(index_in_file)
            compact_joined = "".join(compact_chars)
            compact_query = "".join(ch for ch in folded_query if not ch.isspace())
            if compact_query:
                compact_positions = _find_all(compact_joined, compact_query, limit - len(results))
                if compact_positions:
                    mode = "whitespace-insensitive"
                    for position in compact_positions:
                        start_idx = compact_lines[position]
                        end_idx = compact_lines[position + len(compact_query) - 1]
                        results.append(_hit_from_span(recs, start_idx, end_idx, mode))
            if len(results) >= limit:
                break
            continue

        for position in positions:
            start_idx = folded_lines[position]
            end_idx = folded_lines[position + len(folded_query) - 1]
            results.append(_hit_from_span(recs, start_idx, end_idx, mode))
        if len(results) >= limit:
            break

    if not results:
        print(f'no matches for "{phrase}" in {index_path}')
        return 0

    if as_json:
        print(json.dumps({"query": phrase, "hits": results}, ensure_ascii=False, indent=2))
        return 0

    print(f"{len(results)} hit(s) for \"{phrase}\":")
    for hit in results:
        line_label = str(hit["line"])
        if hit["end_line"] != hit["line"]:
            line_label += f"-{hit['end_line']}"
        anchors = []
        if hit["page"] is not None:
            anchors.append(f"p.{hit['page']}")
        if hit["section"]:
            anchors.append(hit["section"])
        if hit["mode"] != "exact":
            anchors.append(hit["mode"])
        suffix = f"  ({', '.join(anchors)})" if anchors else ""
        print(f"{hit['file']}:{line_label}{suffix}")
        snippet = hit["excerpt"]
        if len(snippet) > 500:
            snippet = snippet[:500] + " ..."
        print(f"  {snippet}")
    return 0


def outline(index_path: Path, file_filter: str | None) -> int:
    if not index_path.is_file():
        print(f"ERROR: index not found: {index_path}", file=sys.stderr)
        return 2
    index = json.loads(index_path.read_text(encoding="utf-8"))
    print(f"index: {index.get('schema', 'unknown')}  input: {index.get('input_dir')}")
    print("files:")
    for rel, meta in index.get("files", {}).items():
        if file_filter and rel != file_filter:
            continue
        if meta.get("error"):
            print(f"  {rel}: ERROR {meta['error']}")
            continue
        if meta.get("kind") == "pdf":
            detail = f"pages={meta.get('page_count')} extractor={meta.get('extractor')}"
        else:
            detail = f"lines={meta.get('line_count')} paginated={'yes' if meta.get('paginated') else 'no'}"
        print(f"  {rel}: {detail} chars={meta.get('chars')} text={meta.get('text_path')}")
    print("sections:")
    sections = index.get("sections", [])
    if file_filter:
        sections = [s for s in sections if s.get("file") == file_filter]
    if not sections:
        print("  (none detected)")
    for section in sections:
        page = f" p.{section['page']}" if section.get("page") is not None else ""
        print(f"  {section['file']}:{section['line']}{page}  {section['section']}")
    if index.get("errors"):
        print("errors:")
        for error in index["errors"]:
            print(f"  {error}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract and search supplied input texts with page/section anchors.")
    sub = parser.add_subparsers(dest="command", required=True)

    build_parser = sub.add_parser("build", help="extract INPUT_DIR into OUTPUT_DIR with an index")
    build_parser.add_argument("input_dir")
    build_parser.add_argument("output_dir")

    search_parser = sub.add_parser("search", help="search an exact phrase in a built index")
    search_parser.add_argument("index_json")
    search_parser.add_argument("phrase")
    search_parser.add_argument("--max", type=int, default=20)
    search_parser.add_argument("--json", action="store_true")

    outline_parser = sub.add_parser("outline", help="show files, pages/lines, sections, and errors")
    outline_parser.add_argument("index_json")
    outline_parser.add_argument("--file")

    args = parser.parse_args()
    if args.command == "build":
        return build(Path(args.input_dir), Path(args.output_dir))
    if args.command == "search":
        return search(Path(args.index_json), args.phrase, args.max, args.json)
    if args.command == "outline":
        return outline(Path(args.index_json), args.file)
    return 2


if __name__ == "__main__":
    sys.exit(main())
