#!/usr/bin/env python3
import argparse
import hashlib
import json
import posixpath
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def load_json(path):
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def case_identifier(case):
    for key in ("case_id", "id", "task_id"):
        value = case.get(key)
        if isinstance(value, (str, int)) and str(value):
            return str(value)
    return None


def required_contract_fields(case):
    contract = case.get("output_contract", {})
    if not isinstance(contract, dict):
        return []
    required = contract.get("required_fields", contract.get("fields", contract.get("required", [])))
    if isinstance(required, dict):
        return list(required)
    if not isinstance(required, list):
        return []
    fields = []
    for item in required:
        if isinstance(item, str):
            fields.append(item)
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            fields.append(item["name"])
    return fields


def evidence_rows(value):
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and isinstance(value.get("slides"), list):
        return value["slides"]
    return []


def declared_paths(result, output, suffix, errors):
    found = []

    def walk(value):
        if isinstance(value, str) and value.lower().endswith(suffix):
            found.append(value)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key in ("path", "artifact_path", "file", "paths", "artifacts"):
                    walk(item)

    for container in ("artifact_paths", "artifacts", "outputs"):
        walk(result.get(container, []))
    paths = []
    seen = set()
    for value in found:
        if value in seen:
            continue
        seen.add(value)
        relative = Path(value)
        if relative.is_absolute() or ".." in relative.parts:
            errors.append(f"declared artifact escapes output: {value}")
            continue
        path = output / relative
        if not path.is_file():
            errors.append(f"declared artifact is missing: {value}")
        else:
            paths.append(path)
    return paths


def xml_root(archive, name):
    return ElementTree.fromstring(archive.read(name))


def relationships(archive, name):
    if name not in archive.namelist():
        return {}
    root = xml_root(archive, name)
    return {node.attrib.get("Id"): node.attrib for node in root}


def resolved(base, target):
    return posixpath.normpath(posixpath.join(posixpath.dirname(base), target))


def text_of(root):
    return " ".join((node.text or "").strip() for node in root.iter() if node.tag.endswith("}t") and (node.text or "").strip())


def normalized(text):
    return re.sub(r"\W+", "", text, flags=re.UNICODE).lower()


def inspect_deck(deck, output):
    errors = []
    notes_records = []
    slide_count = 0
    try:
        with zipfile.ZipFile(deck) as archive:
            names = set(archive.namelist())
            required = {"[Content_Types].xml", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"}
            if not required.issubset(names):
                return 0, notes_records, [f"PPTX lacks required package parts: {deck.relative_to(output)}"]
            presentation_name = "ppt/presentation.xml"
            presentation = xml_root(archive, presentation_name)
            rels = relationships(archive, "ppt/_rels/presentation.xml.rels")
            slide_ids = [node for node in presentation.iter() if node.tag.endswith("}sldId")]
            for index, slide_id in enumerate(slide_ids, 1):
                relation_id = slide_id.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                relation = rels.get(relation_id, {})
                if not relation.get("Type", "").endswith("/slide"):
                    errors.append(f"slide {index} has no valid presentation relationship")
                    continue
                slide_name = resolved(presentation_name, relation.get("Target", ""))
                if slide_name not in names:
                    errors.append(f"slide {index} target is missing: {slide_name}")
                    continue
                slide_count += 1
                slide = xml_root(archive, slide_name)
                visible_text = text_of(slide)
                if not normalized(visible_text):
                    errors.append(f"slide {index} has no editable visible text")
                slide_rels_name = posixpath.join(posixpath.dirname(slide_name), "_rels", posixpath.basename(slide_name) + ".rels")
                slide_rels = relationships(archive, slide_rels_name)
                notes_relations = [rel for rel in slide_rels.values() if rel.get("Type", "").endswith("/notesSlide")]
                if len(notes_relations) != 1:
                    errors.append(f"slide {index} does not have exactly one notes relationship")
                    continue
                notes_name = resolved(slide_name, notes_relations[0].get("Target", ""))
                if notes_name not in names:
                    errors.append(f"slide {index} notes target is missing: {notes_name}")
                    continue
                notes_text = text_of(xml_root(archive, notes_name))
                comparable_notes = normalized(re.sub(r"^\s*\d+\s*", "", notes_text))
                if not comparable_notes:
                    errors.append(f"slide {index} has empty PPTX speaker notes")
                elif normalized(visible_text) and comparable_notes == normalized(visible_text):
                    errors.append(f"slide {index} PPTX notes repeat visible slide text")
                notes_records.append({"slide_number": index, "text": notes_text})
            if not slide_ids:
                errors.append("PPTX presentation contains no slide IDs")
    except (OSError, zipfile.BadZipFile, ElementTree.ParseError, KeyError) as error:
        errors.append(f"unreadable or invalid PPTX {deck.relative_to(output)}: {error}")
    return slide_count, notes_records, errors


def pdf_pages(path):
    if shutil.which("pdfinfo"):
        completed = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=30)
        if completed.returncode != 0:
            raise ValueError(completed.stderr.strip() or "pdfinfo failed")
        match = re.search(r"^Pages:\s+(\d+)\s*$", completed.stdout, flags=re.MULTILINE)
        if not match:
            raise ValueError("PDF page count unavailable")
        return int(match.group(1))
    data = path.read_bytes()
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
        raise ValueError("invalid PDF header or trailer")
    count = len(re.findall(rb"/Type\s*/Page(?!s)\b", data))
    if not count:
        raise ValueError("no parseable PDF pages; install pdfinfo for compressed PDFs")
    return count


def png_size(path):
    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("invalid PNG")
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def declared_source_ids(result):
    identifiers = set()
    for container_name in ("sources", "input_manifest"):
        container = result.get(container_name, [])
        rows = container if isinstance(container, list) else container.get("sources", container.get("files", [])) if isinstance(container, dict) else []
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, dict):
                for key in ("source_id", "id"):
                    if isinstance(row.get(key), str) and row[key].strip():
                        identifiers.add(row[key].strip())
    return identifiers


def validate(output, case_path):
    errors = []
    warnings = []
    checks = {}
    result_path = output / "result.json"
    evidence_path = output / "slide-evidence.json"
    ledger_path = output / "source-ledger.json"
    layout_path = output / "layout-audit.json"
    render_path = output / "render-report.json"
    for path in (result_path, evidence_path):
        if not path.is_file():
            errors.append(f"missing required file: {path.name}")
    if errors:
        return errors, warnings, checks, None

    result = load_json(result_path)
    case = load_json(case_path)
    complete = result.get("status") == "complete"
    expected_case_id = case_identifier(case)
    checks["case_id"] = bool(expected_case_id and str(result.get("case_id")) == expected_case_id)
    if not checks["case_id"]:
        errors.append("result.json case_id does not match the original case")
    if result.get("status") not in ("complete", "partial", "blocked"):
        errors.append("result.json status must be complete, partial, or blocked")
    for field in required_contract_fields(case):
        if field not in result:
            errors.append(f"missing original output_contract field: {field}")
    checks["original_contract_fields"] = not any("output_contract field" in item for item in errors)

    decks = declared_paths(result, output, ".pptx", errors)
    if not decks:
        errors.append("result.json must declare an existing main PPTX in artifact_paths")
        slide_count, notes_records = 0, []
    else:
        slide_count, notes_records, deck_errors = inspect_deck(decks[0], output)
        errors.extend(deck_errors)
        for extra in decks[1:]:
            if extra != decks[0]:
                warnings.append(f"additional PPTX not used as main deck: {extra.relative_to(output)}")
    checks["editable_pptx_present"] = bool(decks)
    checks["pptx_structure_and_notes"] = slide_count > 0 and not any("PPTX" in item or "slide" in item or "notes" in item for item in errors)

    source_ids = declared_source_ids(result)
    if not source_ids:
        errors.append("result.json sources/input_manifest must declare stable source IDs")
    ledger_by_id = {}
    if ledger_path.is_file():
        ledger = load_json(ledger_path)
        ledger_rows = ledger.get("evidence") if isinstance(ledger, dict) else None
        if not isinstance(ledger_rows, list) or not ledger_rows:
            errors.append("source-ledger.json must contain a non-empty evidence list")
            ledger_rows = []
        for index, item in enumerate(ledger_rows, 1):
            if not isinstance(item, dict):
                errors.append(f"ledger row {index} is not an object")
                continue
            evidence_id = item.get("evidence_id")
            if not isinstance(evidence_id, str) or not evidence_id.strip():
                errors.append(f"ledger row {index} lacks evidence_id")
                continue
            if evidence_id in ledger_by_id:
                errors.append(f"source ledger has duplicate evidence_id: {evidence_id}")
            ledger_by_id[evidence_id] = item
            for field in ("source_id", "locator", "verbatim_quote", "supports"):
                if not isinstance(item.get(field), str) or not item[field].strip():
                    errors.append(f"ledger {evidence_id} lacks {field}")
            if item.get("source_id") not in source_ids:
                errors.append(f"ledger {evidence_id} cites undeclared source_id: {item.get('source_id')}")
            if item.get("attribution") not in ("authors", "cited_work", "supplied_material"):
                errors.append(f"ledger {evidence_id} has invalid attribution")
            if item.get("evidence_type") not in ("text", "figure_data", "table_data", "equation", "schematic", "method"):
                errors.append(f"ledger {evidence_id} has invalid evidence_type")
    elif complete:
        errors.append("complete result is missing source-ledger.json")
    else:
        warnings.append("source-ledger.json is absent")
    checks["source_ledger"] = bool(ledger_by_id) and not any("ledger" in item for item in errors)

    rows = evidence_rows(load_json(evidence_path))
    if not rows:
        errors.append("slide-evidence.json must contain a non-empty slides list")
    numbers = []
    evidence_notes = {}
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            errors.append(f"evidence row {index} is not an object")
            continue
        number = row.get("slide_number", row.get("slide", row.get("number")))
        numbers.append(number)
        if not isinstance(number, int) or number < 1:
            errors.append(f"evidence row {index} has invalid slide_number")
            continue
        if not isinstance(row.get("claim"), str) or not row["claim"].strip():
            errors.append(f"slide {number} has no main claim")
        sources = row.get("sources")
        if not isinstance(sources, list) or not sources:
            errors.append(f"slide {number} has no evidence sources")
            sources = []
        for source_index, source in enumerate(sources, 1):
            if not isinstance(source, dict):
                errors.append(f"slide {number} source {source_index} is not an object")
                continue
            source_id = source.get("source_id")
            if not source_id:
                errors.append(f"slide {number} source {source_index} lacks source_id")
            elif source_ids and source_id not in source_ids:
                errors.append(f"slide {number} cites undeclared source_id: {source_id}")
            if not isinstance(source.get("locator"), str) or not source["locator"].strip():
                errors.append(f"slide {number} source {source_index} lacks precise locator")
            evidence_id = source.get("evidence_id")
            if not isinstance(evidence_id, str) or not evidence_id.strip():
                errors.append(f"slide {number} source {source_index} lacks evidence_id")
            elif evidence_id not in ledger_by_id:
                errors.append(f"slide {number} cites unknown evidence_id: {evidence_id}")
            else:
                ledger_item = ledger_by_id[evidence_id]
                if source_id != ledger_item.get("source_id") or source.get("locator") != ledger_item.get("locator"):
                    errors.append(f"slide {number} source {source_index} does not match ledger {evidence_id}")
        notes = row.get("notes")
        if not isinstance(notes, str) or not notes.strip():
            errors.append(f"slide {number} has no speaker notes")
        else:
            evidence_notes[number] = notes
            if isinstance(row.get("claim"), str) and normalized(notes) == normalized(row["claim"]):
                errors.append(f"slide {number} notes merely repeat the claim")
    if slide_count and sorted(numbers) != list(range(1, slide_count + 1)):
        errors.append(f"evidence slide numbers must be exactly 1..{slide_count}")
    for record in notes_records:
        number = record["slide_number"]
        expected = evidence_notes.get(number)
        if expected and normalized(expected) not in normalized(record["text"]):
            errors.append(f"slide {number} evidence notes do not match PPTX notes")
    checks["page_level_evidence"] = not any(re.search(r"slide|evidence|source", item) for item in errors)

    pdfs = declared_paths(result, output, ".pdf", errors)
    if not pdfs:
        if complete:
            errors.append("complete result must declare its rendered PDF in artifact_paths")
        else:
            warnings.append("no declared PDF; partial result must explain this")
    else:
        try:
            pages = pdf_pages(pdfs[0])
            if slide_count and pages != slide_count:
                errors.append(f"rendered PDF pages ({pages}) do not match PPTX slides ({slide_count})")
            checks["rendered_pdf_pages"] = pages
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            errors.append(f"main PDF is not parseable: {error}")
    preview_dir = output / "previews"
    pngs = sorted(preview_dir.glob("*.png")) if preview_dir.is_dir() else declared_paths(result, output, ".png", errors)
    if complete and len(pngs) != slide_count:
        errors.append(f"complete result needs one PNG preview per slide ({len(pngs)} != {slide_count})")
    for png in pngs:
        try:
            width, height = png_size(png)
            if width < 1 or height < 1:
                errors.append(f"empty PNG preview: {png.relative_to(output)}")
        except (OSError, ValueError) as error:
            errors.append(f"invalid PNG preview {png.relative_to(output)}: {error}")
    checks["png_preview_count"] = len(pngs)
    if layout_path.is_file():
        layout = load_json(layout_path)
        if complete and layout.get("status") != "passed":
            errors.append("complete result does not have a passing native layout-audit status")
        if slide_count and layout.get("slide_count") != slide_count:
            errors.append("layout-audit slide count does not match the main PPTX")
        checks["native_layout_audit"] = layout.get("status") == "passed" and layout.get("slide_count") == slide_count
    elif complete:
        errors.append("complete result is missing layout-audit.json")
        checks["native_layout_audit"] = False
    else:
        warnings.append("layout-audit.json is absent")
        checks["native_layout_audit"] = False
    if render_path.is_file():
        render = load_json(render_path)
        if complete and render.get("status") not in ("passed", "complete", "rendered"):
            errors.append("complete result does not have a passing/rendered render-report status")
    elif complete:
        errors.append("complete result is missing render-report.json")
    else:
        warnings.append("render-report.json is absent")
    if result.get("status") in ("partial", "blocked") and not result.get("uncertainty"):
        errors.append("partial/blocked result must disclose uncertainty")

    checks["artifact_hashes"] = {}
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "validation-report.json":
            checks["artifact_hashes"][str(path.relative_to(output))] = sha256(path)
    return errors, warnings, checks, result


def main():
    parser = argparse.ArgumentParser(description="Validate editable research-presentation deliverables.")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", required=True, type=Path)
    args = parser.parse_args()
    try:
        errors, warnings, checks, result = validate(args.output.resolve(), args.case.resolve())
    except (OSError, ValueError, json.JSONDecodeError) as error:
        errors, warnings, checks, result = [f"validation could not run: {error}"], [], {}, None
    report = {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
        "result_status": result.get("status") if isinstance(result, dict) else None,
        "scope": "Mechanical delivery checks only; scientific quality and visual quality require separate review.",
    }
    report_path = args.output.resolve() / "validation-report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "errors": errors, "warnings": warnings, "report": str(report_path)}, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
