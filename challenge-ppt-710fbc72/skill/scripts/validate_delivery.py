#!/usr/bin/env python3
"""Structural delivery checks; this is not an official quality scorer."""
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

LOCATOR = re.compile(
    r"^\s*(?:pp?\s*[.(\[]\s*\d+(?:\s*[-–]\s*\d+)?\s*[)\]]?|"
    r"(?:section|sec|chapter|ch|figure|fig|table|tab|equation|eq|paragraph|para|appendix)"
    r"(?:\s*[.(\[]\s*|\s+|\s*(?=(?-i:[A-Z0-9])))[A-Za-z0-9.()_-]+)",
    re.IGNORECASE,
)


def load(path, failures, label):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, (dict, list)):
            raise ValueError("must be an object or array")
        return value
    except Exception as exc:
        failures.append(f"{label}: {exc}")
        return {}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit_pptx(path, failures):
    try:
        with zipfile.ZipFile(path) as deck:
            names = set(deck.namelist())
            slides = sorted(n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
            if not slides:
                failures.append("pptx: no slides")
            for slide in slides:
                number = re.search(r"(\d+)", Path(slide).stem).group(1)
                rel = f"ppt/slides/_rels/slide{number}.xml.rels"
                if rel not in names or "slideLayout" not in deck.read(rel).decode("utf-8", "replace"):
                    failures.append(f"pptx: slide {number} has no layout relationship")
            if not any(n.startswith("ppt/slideMasters/") and n.endswith(".xml") for n in names):
                failures.append("pptx: no slide master")
            if not any(n.startswith("ppt/theme/") and n.endswith(".xml") for n in names):
                failures.append("pptx: no theme")
            return len(slides)
    except Exception as exc:
        failures.append(f"pptx: {exc}")
        return 0


def rows(value, key, failures):
    if not isinstance(value, dict) or not isinstance(value.get(key), list):
        failures.append(f"missing array: {key}")
        return []
    return value[key]


def main(root):
    failures = []
    result_path = root / "result.json"
    result = load(result_path, failures, "result.json")
    case_id = result.get("case_id") if isinstance(result, dict) else None
    if not isinstance(case_id, str) or not case_id.strip() or case_id.startswith("EXAMPLE-"):
        failures.append("result.case_id")
    if result.get("status") not in {"complete", "partial", "failed"}:
        failures.append("result.status")
    for key in ("sources", "uncertainties", "change_records"):
        if not isinstance(result.get(key), list):
            failures.append(f"result.{key}")
    if result.get("status") == "partial" and not result.get("partial_explanation"):
        failures.append("result.partial_explanation")

    files = []
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() == ".pptx":
            files.append(path)
    if len(files) != 1:
        failures.append("delivery must contain exactly one pptx")
    slide_count = audit_pptx(files[0], failures) if files else 0
    pdfs = list(root.rglob("*.pdf"))
    pngs = [p for p in root.rglob("*.png") if p.is_file() and p.stat().st_size > 100]
    if len(pdfs) != 1:
        failures.append("delivery must contain exactly one pdf")
    if slide_count and len(pngs) != slide_count:
        failures.append(f"preview count {len(pngs)} != slide count {slide_count}")

    evidence = load(root / "evidence-map.json", failures, "evidence-map.json")
    for index, page in enumerate(rows(evidence, "slides", failures), 1):
        if not isinstance(page, dict):
            failures.append(f"evidence slide {index}: invalid row")
            continue
        notes = page.get("speaker_notes", "")
        if not isinstance(notes, str) or len(notes.strip()) < 20:
            failures.append(f"evidence slide {index}: speaker_notes")
        sources = page.get("sources")
        if not isinstance(sources, list) or not sources:
            failures.append(f"evidence slide {index}: sources")
            continue
        for source in sources:
            if not isinstance(source, dict) or not source.get("source") or not isinstance(source.get("locator"), str) or not LOCATOR.match(source["locator"]):
                failures.append(f"evidence slide {index}: invalid locator")

    template = load(root / "template-audit.json", failures, "template-audit.json")
    for page in rows(template, "slides", failures):
        if not isinstance(page, dict) or not all(page.get(k) for k in ("layout", "master", "theme", "status")):
            failures.append("template inheritance row incomplete")

    figures = load(root / "figure-metrics.json", failures, "figure-metrics.json")
    for figure in rows(figures, "figures", failures):
        try:
            if abs(float(figure["aspect_ratio_error"])) > 0.001 and not figure.get("crop"):
                failures.append("unintended figure aspect-ratio change")
        except Exception:
            failures.append("invalid figure aspect_ratio_error")

    fonts = load(root / "font-availability.json", failures, "font-availability.json")
    for font in rows(fonts, "fonts", failures):
        if not isinstance(font, dict) or not isinstance(font.get("available"), bool) or not font.get("requested"):
            failures.append("font availability row incomplete")
        elif not font["available"] and (not font.get("resolved") or not font.get("fallback_reason")):
            failures.append("font fallback is not recorded")

    export = load(root / "export_status.json", failures, "export_status.json")
    if export.get("status") not in {"complete", "partial", "failed"}:
        failures.append("export_status.status")
    if export.get("status") != "complete" and not export.get("artifact_paths"):
        failures.append("export_status recoverable artifact_paths")

    batch = load(root / "batch-consistency.json", failures, "batch-consistency.json")
    if not rows(batch, "slides", failures) and slide_count:
        failures.append("batch consistency has no slide observations")

    report = {"ok": not failures, "failed": failures, "pptx_sha256": sha256(files[0]) if files else None, "slides": slide_count, "previews": len(pngs)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    try:
        target = Path(sys.argv[1] if len(sys.argv) > 1 else "/app/output").resolve()
        sys.exit(main(target))
    except Exception as exc:
        print(json.dumps({"ok": False, "failed": [f"checker: {exc}"]}, ensure_ascii=False))
        sys.exit(1)
