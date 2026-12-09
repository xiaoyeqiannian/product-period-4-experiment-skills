#!/usr/bin/env python3
import argparse
import hashlib
import html
import json
import re
import struct
import subprocess
import sys
import zlib
from collections import defaultdict
from pathlib import Path

FIELDS = ["status", "answer", "evidence", "inventory", "versions", "operations", "failures", "uncertainty", "reproducibility", "sources", "change_records"]
STOP = {"about", "after", "does", "from", "have", "into", "is", "library", "reports", "support", "that", "the", "this", "under", "used", "what", "when", "which", "with", "your", "current", "revision", "value"}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_pdf(path):
    try:
        run = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, timeout=30)
        if run.returncode == 0:
            return run.stdout.decode("utf-8", "replace"), None
        return "", f"PDF text extraction failed: {run.stderr.decode('utf-8', 'replace')[-300:]}"
    except FileNotFoundError:
        return "", "PDF text extraction unavailable; install poppler (pdftotext). OCR was not attempted."
    except Exception as exc:
        return "", f"PDF text extraction failed: {exc}"


def extract(path):
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path)
    try:
        raw = path.read_bytes()
        if b"\0" in raw[:8192]:
            return "", "Binary or unsupported format; no text was extracted."
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        return "", "Not valid UTF-8 text; no compatible extractor was available."
    except PermissionError:
        return "", "Permission denied; grant read permission and rerun."
    except OSError as exc:
        return "", f"Read failed: {exc}"


def query_terms(question):
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]+|[\u4e00-\u9fff]{2,}", question.lower())
    return [w for w in words if w not in STOP and len(w) > 1]


def blocks(path, text):
    rows = []
    page_offset = 0
    for page, page_text in enumerate(text.split("\f"), 1):
        offset = 0
        paragraph = 0
        spans = [(match.start(), match.end()) for match in re.finditer(r"(?:\r?\n\s*){2,}|(?<=\.)\s+(?=[A-Z])", page_text)]
        spans.append((len(page_text), len(page_text)))
        for start, end in spans:
            piece = page_text[offset:start]
            leading = len(piece) - len(piece.lstrip())
            trailing = len(piece.rstrip())
            if piece.strip():
                paragraph += 1
                absolute_start = page_offset + offset + leading
                absolute_end = page_offset + offset + trailing
                rows.append({
                    "path": path,
                    "text": piece.strip(),
                    "page": page,
                    "paragraph": paragraph,
                    "line_start": text[:absolute_start].count("\n") + 1,
                    "line_end": text[:absolute_end].count("\n") + 1,
                    "is_pdf": "\f" in text,
                })
            offset = end
        page_offset += len(page_text) + 1
    return rows


def rank(question, candidates):
    terms = query_terms(question)
    scored = []
    for row in candidates:
        lower = row["text"].lower()
        score = sum(4 if t in lower else 0 for t in terms)
        if question.lower() in lower:
            score += 20
        scored.append((score, row))
    return [row for score, row in sorted(scored, key=lambda x: x[0], reverse=True) if score > 0]


def numeric_answers(rows):
    values = defaultdict(list)
    for row in rows:
        for match in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?\s*(?:%|percent|minutes?|hours?|days?|cells(?:/mL)?|mg|g|mL|°C)?", row["text"], re.I):
            values[match.group(0).strip().lower()].append(row)
    return values


def png(path, inventory):
    width, height = 1200, 630
    pixels = bytearray()
    maximum = max([row["bytes"] for row in inventory] or [1])
    for y in range(height):
        pixels.append(0)
        for x in range(width):
            shade = 255 if 24 < x < width - 24 and 24 < y < height - 24 else 224
            pixels.extend((shade, shade, shade))
    for index, row in enumerate(inventory[:24]):
        top = 40 + index * 23
        end = 80 + int(1000 * row["bytes"] / maximum)
        color = (66, 133, 244) if row["readable"] else (217, 48, 37)
        for y in range(top, min(top + 15, height - 25)):
            start = 1 + y * (width * 3 + 1) + 1
            for x in range(80, end):
                offset = start + x * 3
                pixels[offset:offset + 3] = bytes(color)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(bytes(pixels), 9)) + chunk(b"IEND", b"")
    path.write_bytes(data)


def pdf(path, lines):
    import textwrap
    wrapped = []
    for line in lines:
        clean = line.encode("ascii", "replace").decode("ascii")
        wrapped.extend(textwrap.wrap(clean, width=88, replace_whitespace=False, drop_whitespace=False) or [""])
    pages = [wrapped[start:start + 45] for start in range(0, len(wrapped), 45)] or [[""]]
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{5 + index * 2} 0 R" for index in range(len(pages)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"")
    for page in pages:
        def esc(value):
            return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = ["BT /F1 12 Tf 50 790 Td 16 TL"]
        stream.extend(f"({esc(line)}) Tj T*" for line in page)
        stream.append("ET")
        stream = "\n".join(stream).encode("ascii")
        page_number = len(objects) + 1
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {page_number + 1} 0 R >>".encode())
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    data.extend(b"".join(f"{n:010d} 00000 n \n".encode() for n in offsets[1:]))
    data.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(bytes(data))


def preview(path, inventory):
    try:
        run = subprocess.run(["pdftoppm", "-png", "-singlefile", "-r", "120", str(path), str(path.with_name("inventory"))], capture_output=True, timeout=30)
        if run.returncode == 0 and path.with_name("inventory.png").is_file():
            return
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        pass
    png(path.with_name("inventory.png"), inventory)


def write_csv(path, rows):
    import csv
    fields = ["path", "type", "bytes", "permissions", "sha256", "readable", "location", "source", "duplicate_of", "supersedes"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def case_questions(case):
    raw = next((case[key] for key in ("questions", "queries", "searches") if case.get(key)), None)
    if raw is None:
        raw = case.get("question") or case.get("task") or case.get("query") or ""
    if not isinstance(raw, list):
        raw = [raw]
    questions = []
    for index, item in enumerate(raw, 1):
        if isinstance(item, dict):
            text = item.get("question") or item.get("query") or item.get("text") or item.get("task") or ""
            identifier = str(item.get("id") or item.get("question_id") or f"Q{index}")
        else:
            text, identifier = str(item), f"Q{index}"
        if str(text).strip():
            questions.append({"id": identifier, "question": str(text)})
    return questions or [{"id": "Q1", "question": ""}]


def answer_question(item, extracted, by_path, canonical_paths, superseded_paths, evidence_offset):
    ranked = rank(item["question"], extracted)
    unique_ranked = [row for row in ranked if row["path"] == canonical_paths.get(by_path[row["path"]]["sha256"], row["path"])]
    terms = query_terms(item["question"])
    question = item["question"].lower()
    def relevance(row):
        lower = row["text"].lower()
        return sum(4 for term in terms if term in lower) + (20 if question in lower else 0)
    best_score = max((relevance(row) for row in unique_ranked), default=0)
    top = [row for row in unique_ranked if relevance(row) == best_score][:8]
    current = [row for row in top if row["path"] not in superseded_paths]
    if current:
        top = current
    chosen, uncertainty = top, "insufficient"
    top_paths = {row["path"] for row in top}
    supersedes = [row for row in extracted if row["path"] in top_paths and re.search(r"\bsupersede[sd]?\b", row["text"], re.I)]
    values = numeric_answers(top)
    explicit_no_relation = any(re.search(r"no supersession|not superseded", row["text"], re.I) for row in top)
    absence = any(re.search(r"\bunavailable\b|\bnot stated\b|\bmissing\b|\bno text layer\b|\bno\b.{0,80}\b(?:stated|available)\b|\bUNREADABLE\b", row["text"], re.I) for row in top)
    if absence:
        uncertainty = "insufficient"
    elif supersedes:
        source = supersedes[0]["path"]
        headings = [row for row in extracted if row["path"] == source and row["text"].lstrip().startswith("#")]
        chosen = headings + [row for row in supersedes if row["path"] == source] + [row for row in top if row["path"] == source]
        uncertainty = "supported"
    elif len(values) > 1 and (explicit_no_relation or len({row["path"] for row in top}) > 1):
        uncertainty, chosen = "conflicting", top
    elif top:
        uncertainty = "supported"
    evidence = []
    for index, row in enumerate(chosen, evidence_offset + 1):
        line_range = f"lines {row['line_start']}" if row["line_start"] == row["line_end"] else f"lines {row['line_start']}-{row['line_end']}"
        location = f"paragraph {row['paragraph']}; {line_range}"
        if row["is_pdf"]:
            location = f"page {row['page']}; " + location
        evidence.append({"id": f"E{index}", "question_id": item["id"], "path": row["path"], "sha256": by_path[row["path"]]["sha256"], "location": location, "excerpt": row["text"], "version_sha256": by_path[row["path"]]["sha256"]})
    first = evidence_offset + 1
    if not top:
        answer = "No supported answer was found in the readable materials. The inventory and failures list identify the missing or unreadable evidence."
    elif uncertainty == "conflicting":
        citations = " ".join(f"{row['text']} [E{i}]" for i, row in enumerate(chosen[:4], first))
        answer = "The sources conflict and no authoritative preference is established: " + citations
    elif uncertainty == "insufficient":
        answer = "Insufficient evidence. " + " ".join(f"{row['text']} [E{i}]" for i, row in enumerate(chosen[:3], first)) + " Missing: a readable source explicitly answering the question."
    else:
        answer = " ".join(f"{row['text']} [E{i}]" for i, row in enumerate(chosen[:3], first))
    ids = [row["id"] for row in evidence]
    return {"question_id": item["id"], "question": item["question"], "answer": answer, "uncertainty": uncertainty, "evidence_ids": ids}, evidence


def main():
    parser = argparse.ArgumentParser(description="Create an auditable answer from a real local research library.")
    parser.add_argument("--case", required=True)
    parser.add_argument("--materials")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    case_path = Path(args.case).resolve()
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    case = json.loads(case_path.read_text(encoding="utf-8"))
    root = Path(args.materials).resolve() if args.materials else (case_path.parent / case.get("materials_root", "materials")).resolve()
    questions = case_questions(case)
    raw_contract = case.get("output_contract", FIELDS)
    if isinstance(raw_contract, dict):
        raw_contract = list(raw_contract)
    contract = list(dict.fromkeys(list(raw_contract) + ["case_id"]))
    inventory, extracted, failures, operations = [], [], [], []
    if not root.is_dir():
        failures.append({"type": "missing-directory", "path": str(root), "recovery": "Provide the declared materials directory and rerun."})
    for path in sorted(root.rglob("*")) if root.is_dir() else []:
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        try:
            size, mode, digest = path.stat().st_size, oct(path.stat().st_mode & 0o777), sha256(path)
            text, error = extract(path)
        except (PermissionError, OSError) as exc:
            size, mode, digest, text, error = 0, "unknown", "", "", str(exc)
        row = {"path": relative, "type": path.suffix.lower().lstrip(".") or "unknown", "bytes": size, "permissions": mode, "sha256": digest, "readable": not error, "location": relative, "source": str(case_path)}
        inventory.append(row)
        if error:
            failures.append({"type": "unreadable", "path": relative, "detail": error, "recovery": "Provide a readable authorized copy; rerun to refresh its hash."})
        else:
            extracted.extend(blocks(relative, text))
        if (not text.strip() or re.match(r"UNREADABLE\s*:", text, re.I)) and not error:
            failures.append({"type": "no-text-layer", "path": relative, "recovery": "Supply a text-layer copy or authorized OCR output; do not infer contents."})
    operations.append({"action": "recursive-inventory", "root": str(root), "files_seen": len(inventory), "result": "completed"})
    groups = defaultdict(list)
    for row in inventory:
        if row["sha256"]:
            groups[row["sha256"]].append(row["path"])
    explicit_supersedes = {}
    by_path = {row["path"]: row for row in inventory}
    by_name = defaultdict(list)
    for name in by_path:
        by_name[Path(name).name].append(name)

    def version_path(reference, source):
        direct = Path(reference).as_posix()
        sibling = (Path(source).parent / reference).as_posix()
        for candidate in (sibling, direct):
            if candidate in by_path:
                return candidate
        matches = by_name.get(Path(reference).name, [])
        return matches[0] if len(matches) == 1 else None

    for row in extracted:
        for match in re.finditer(r"([\w./-]+\.[A-Za-z0-9]+)\s+supersedes\s+([\w./-]+\.[A-Za-z0-9]+)", row["text"], re.I):
            newer = version_path(match.group(1), row["path"])
            older = version_path(match.group(2), row["path"])
            if newer and older and newer != older:
                explicit_supersedes[newer] = older
    canonical_paths = {digest: min(paths, key=lambda name: (len(name), name)) for digest, paths in groups.items()}
    document_revisions = {}
    for row in extracted:
        if row["path"] not in document_revisions:
            match = re.search(r"\brevision\s+(\d+)\b", row["text"], re.I)
            if match:
                document_revisions[row["path"]] = match.group(1)
    superseded_paths = set(explicit_supersedes.values())
    for row in extracted:
        for match in re.finditer(r"\b(?:revision\s+\d+|this\s+revision)\s+supersedes\s+revision\s+(\d+)\b", row["text"], re.I):
            superseded_paths.update(path for path, revision in document_revisions.items() if revision == match.group(1))
    versions = []
    for name, row in sorted(by_path.items()):
        if name != canonical_paths[row["sha256"]]:
            continue
        older = explicit_supersedes.get(name)
        superseded_by = next((newer for newer, old in explicit_supersedes.items() if old == name), None)
        relation = "explicit-supersedes" if older else ("explicitly-superseded" if superseded_by else "unknown")
        versions.append({"path": name, "duplicate": False, "sha256": row["sha256"], "supersedes": older, "superseded_by": superseded_by, "relationship": relation, "resolution": "Explicit version statement in extracted text." if relation != "unknown" else "No explicit version relationship; distinct content is not assumed to be newer or older."})
    for digest, paths in groups.items():
        if len(paths) > 1:
            canonical = canonical_paths[digest]
            for name in sorted(paths):
                if name != canonical:
                    versions.append({"path": name, "duplicate": True, "duplicate_of": canonical, "sha256": digest, "resolution": "Same bytes; retained in inventory and deduplicated for ranking."})
    responses, evidence = [], []
    for item in questions:
        response, rows = answer_question(item, extracted, by_path, canonical_paths, superseded_paths, len(evidence))
        response["evidence_ids"] = [row["id"] for row in rows]
        responses.append(response)
        evidence.extend(rows)
    if any(row["uncertainty"] == "insufficient" for row in responses):
        uncertainty = "insufficient"
    elif any(row["uncertainty"] == "conflicting" for row in responses):
        uncertainty = "conflicting"
    else:
        uncertainty = "supported"
    answer = " ".join((f"{row['question_id']}: " if len(responses) > 1 else "") + row["answer"] for row in responses)
    status = "complete" if uncertainty in {"supported", "conflicting"} and not failures else ("partial" if evidence else "failed")
    result = {"case_id": case.get("case_id", case_path.parent.name), "status": status, "question": "\n".join(row["question"] for row in questions), "answer": answer, "answers": responses, "question_results": responses, "evidence": evidence, "inventory": inventory, "versions": versions, "operations": operations, "failures": failures, "uncertainty": uncertainty, "reproducibility": {"command": f"python3 scripts/qa_collect.py --case {case_path.name} --materials materials --output output", "content_identity": "SHA-256 per file; deterministic sort and deduplication", "source_mutations": False}, "sources": [{"path": row["path"], "sha256": row["sha256"], "readable": row["readable"]} for row in inventory], "change_records": [{"target": "output", "before": "absent", "after": "created by this run"}, {"target": "source_materials", "before": "unchanged", "after": "unchanged"}]}
    for field in FIELDS:
        result.setdefault(field, [] if field in {"evidence", "inventory", "versions", "operations", "failures", "sources", "change_records"} else "")
    result = {field: result.get(field, case.get(field)) for field in contract}
    write_csv(out / "inventory.csv", inventory)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "report.html").write_text("<!doctype html><meta charset='utf-8'><title>Research KB QA</title><h1>" + html.escape(result["case_id"]) + "</h1><p>" + html.escape(answer) + "</p>", encoding="utf-8")
    pdf(out / "report.pdf", [f"Case: {result['case_id']}", f"Status: {status}; uncertainty: {uncertainty}", "", answer, "", "Evidence:"] + [f"{row['id']} {row['path']} ({row['location']}): {row['excerpt']}" for row in evidence])
    preview(out / "report.pdf", inventory)
    print(json.dumps({"case_id": result["case_id"], "status": status, "uncertainty": uncertainty, "output": str(out)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
