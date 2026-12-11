#!/usr/bin/env python3
"""Dependency-free delivery-format checker for a finished presentation run.

Usage:
    python3 check_deliverable_formats.py <result.json> [--case /input/case.json]
                                         [--outputs /app/output]

Checks, without third-party libraries:
  * `case_id` in result.json is a real id, not a placeholder such as `runtime-assigned`;
  * when --case is given, every key declared under `output_contract` also appears in
    `result.json` (same name), so no contract field is silently dropped;
  * every artifact path named in result.json resolves under --outputs (or is absolute
    and exists), and its declared format is checked by content:
      - `.pdf`  -> `%PDF` header and a `/Type /Page` page object;
      - `.pptx`/`.docx`/`.xlsx` -> real ZIP with `[Content_Types].xml` and a core part;
      - `.png`  -> PNG signature and a non-zero IHDR width/height;
      - `.json` -> parses as JSON;
      - `.md`/`.txt` -> non-empty UTF-8 text.

Exits 0 only if every check passes; prints every violation otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import zipfile

PLACEHOLDERS = {"runtime-assigned", "case", "case_id", "unknown", "todo", "tbd", "placeholder"}
OOXML_CORE = {
    ".pptx": "ppt/presentation.xml",
    ".docx": "word/document.xml",
    ".xlsx": "xl/workbook.xml",
}


def walk_paths(value, prefix=""):
    """Yield (dotted_path, string_value) for every string in a nested JSON value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from walk_paths(item, f"{prefix}.{key}" if prefix else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from walk_paths(item, f"{prefix}[{index}]")
    elif isinstance(value, str):
        yield prefix, value


def check_pdf(path):
    with open(path, "rb") as handle:
        head = handle.read(5)
        body = handle.read()
    if head != b"%PDF-":
        return "not a PDF (missing %PDF- header)"
    if b"/Type /Page" not in body and b"/Type/Page" not in body:
        return "PDF has no page object (/Type /Page)"
    return None


def check_png(path):
    with open(path, "rb") as handle:
        data = handle.read(33)
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return "not a PNG (bad signature)"
    if len(data) < 24 or data[12:16] != b"IHDR":
        return "PNG missing IHDR chunk"
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    if width == 0 or height == 0:
        return "PNG has zero dimensions"
    return None


def check_ooxml(path, ext):
    if not zipfile.is_zipfile(path):
        return f"{ext} is not a real OOXML zip package"
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
    if "[Content_Types].xml" not in names:
        return f"{ext} zip is missing [Content_Types].xml"
    core = OOXML_CORE.get(ext)
    if core and core not in names:
        return f"{ext} zip is missing its core part {core}"
    return None


def check_artifact(path, ext):
    if ext == ".pdf":
        return check_pdf(path)
    if ext == ".png":
        return check_png(path)
    if ext in OOXML_CORE:
        return check_ooxml(path, ext)
    if ext == ".json":
        try:
            with open(path, "r", encoding="utf-8") as handle:
                json.load(handle)
        except (OSError, ValueError) as error:
            return f"invalid JSON: {error}"
        return None
    if ext in (".md", ".txt", ".csv"):
        try:
            text = open(path, "r", encoding="utf-8").read()
        except (OSError, UnicodeDecodeError) as error:
            return f"unreadable text: {error}"
        return None if text.strip() else "text artifact is empty"
    return None


def candidate_artifacts(result, outputs):
    """Collect (path, declared_ext) from files/artifacts maps and path-like strings."""
    found = {}
    for holder in ("artifacts", "outputs", "files", "deliverables"):
        block = result.get(holder)
        if isinstance(block, dict):
            for key, value in block.items():
                if isinstance(value, str):
                    found[value] = os.path.splitext(value)[1].lower() or os.path.splitext(key)[1].lower()
    for _, value in walk_paths(result):
        ext = os.path.splitext(value)[1].lower()
        if ext in {".pdf", ".png", ".pptx", ".docx", ".xlsx", ".json"} and (
            os.sep in value or value.startswith(".")
        ):
            found.setdefault(value, ext)
    return found


def resolve(path, outputs):
    if os.path.isabs(path):
        return path
    return os.path.join(outputs, path.lstrip("./"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result")
    parser.add_argument("--case", default=None)
    parser.add_argument("--outputs", default=None)
    args = parser.parse_args(argv)

    outputs = os.path.abspath(args.outputs or os.path.dirname(os.path.abspath(args.result)))
    errors = []

    try:
        with open(args.result, "r", encoding="utf-8") as handle:
            result = json.load(handle)
    except (OSError, ValueError) as error:
        print(f"FAIL: cannot read result.json: {error}")
        return 1
    if not isinstance(result, dict):
        print("FAIL: result.json must be a JSON object")
        return 1

    case_id = str(result.get("case_id") or "").strip()
    if not case_id:
        errors.append("result.json: case_id is missing")
    elif case_id.lower() in PLACEHOLDERS:
        errors.append(f"result.json: case_id {case_id!r} is a placeholder, not a real case id")

    if args.case:
        try:
            with open(args.case, "r", encoding="utf-8") as handle:
                case = json.load(handle)
        except (OSError, ValueError) as error:
            errors.append(f"cannot read --case {args.case}: {error}")
            case = {}
        contract = case.get("output_contract") if isinstance(case, dict) else None
        if isinstance(contract, dict):
            for key in contract:
                if key not in result:
                    errors.append(f"result.json: output_contract field '{key}' is missing")

    artifacts = candidate_artifacts(result, outputs)
    for path, ext in artifacts.items():
        full = resolve(path, outputs)
        if not os.path.isfile(full):
            errors.append(f"artifact listed but missing: {path}")
            continue
        problem = check_artifact(full, ext)
        if problem:
            errors.append(f"artifact {path}: {problem}")

    if errors:
        print(f"FAIL: {len(errors)} delivery violation(s) in {args.result}")
        for error in errors:
            print(f"  - {error}")
        return 1
    print(f"OK: case_id={case_id}, {len(artifacts)} artifact(s), contract covered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
