#!/usr/bin/env python3
import argparse
import json
import posixpath
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def normalized(value):
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def compact(value):
    return re.sub(r"\s+", "", normalized(value))


def xml_root(archive, name):
    return ElementTree.fromstring(archive.read(name))


def visible_slide_texts(deck):
    texts = {}
    with zipfile.ZipFile(deck) as archive:
        presentation_name = "ppt/presentation.xml"
        presentation = xml_root(archive, presentation_name)
        rels_name = "ppt/_rels/presentation.xml.rels"
        rels = {node.attrib.get("Id"): node.attrib for node in xml_root(archive, rels_name)}
        slide_ids = [node for node in presentation.iter() if node.tag.endswith("}sldId")]
        for number, slide_id in enumerate(slide_ids, 1):
            relation_id = slide_id.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            relation = rels.get(relation_id, {})
            if not relation.get("Type", "").endswith("/slide"):
                raise ValueError(f"slide {number} has no valid presentation relationship")
            target = relation.get("Target", "")
            slide_name = posixpath.normpath(posixpath.join(posixpath.dirname(presentation_name), target))
            slide = xml_root(archive, slide_name)
            texts[number] = " ".join(
                (node.text or "").strip()
                for node in slide.iter()
                if node.tag.endswith("}t") and (node.text or "").strip()
            )
    return texts


def speaker_notes_texts(deck):
    texts = {}
    with zipfile.ZipFile(deck) as archive:
        presentation_name = "ppt/presentation.xml"
        presentation = xml_root(archive, presentation_name)
        rels = {node.attrib.get("Id"): node.attrib for node in xml_root(archive, "ppt/_rels/presentation.xml.rels")}
        slide_ids = [node for node in presentation.iter() if node.tag.endswith("}sldId")]
        for number, slide_id in enumerate(slide_ids, 1):
            relation_id = slide_id.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            relation = rels.get(relation_id, {})
            slide_name = posixpath.normpath(posixpath.join(posixpath.dirname(presentation_name), relation.get("Target", "")))
            slide_rels_name = posixpath.join(posixpath.dirname(slide_name), "_rels", posixpath.basename(slide_name) + ".rels")
            texts[number] = ""
            if slide_rels_name not in archive.namelist():
                continue
            slide_rels = xml_root(archive, slide_rels_name)
            notes_relation = next((node for node in slide_rels if node.attrib.get("Type", "").endswith("/notesSlide")), None)
            if notes_relation is None:
                continue
            notes_name = posixpath.normpath(posixpath.join(posixpath.dirname(slide_name), notes_relation.attrib.get("Target", "")))
            notes = xml_root(archive, notes_name)
            texts[number] = " ".join(
                (node.text or "").strip()
                for node in notes.iter()
                if node.tag.endswith("}t") and (node.text or "").strip()
            )
    return texts


def rows(value):
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("slides", "evidence", "items", "evidence_units"):
            if isinstance(value.get(key), list):
                return value[key]
    return []


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--deck", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    ledger = rows(json.loads(args.ledger.read_text()))
    evidence = rows(json.loads(args.evidence.read_text()))
    try:
        visible_texts = visible_slide_texts(args.deck)
        notes_texts = speaker_notes_texts(args.deck)
        deck_error = None
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError, ValueError) as error:
        visible_texts = {}
        notes_texts = {}
        deck_error = str(error)
    ledger_by_id = {str(row.get("evidence_id")): row for row in ledger if isinstance(row, dict) and row.get("evidence_id") is not None}
    findings = []
    if deck_error:
        findings.append({"error": "visible PPTX text could not be read", "detail": deck_error})
    checked = 0
    for slide in evidence:
        if not isinstance(slide, dict):
            continue
        sources = slide.get("sources", [])
        sources = sources if isinstance(sources, list) else [sources]
        linked = [ledger_by_id.get(str(source.get("evidence_id"))) for source in sources if isinstance(source, dict)]
        linked = [row for row in linked if row]
        if not linked:
            findings.append({"slide": slide.get("slide_number", slide.get("slide")), "error": "no linked ledger evidence"})
            continue
        checked += 1
        number = slide.get("slide_number", slide.get("slide"))
        visible = visible_texts.get(number)
        if visible is None:
            findings.append({"slide": number, "error": "evidence row has no corresponding visible PPTX slide"})
            continue
        notes = slide.get("notes")
        native_notes = notes_texts.get(number, "")
        if not notes or not normalized(notes):
            findings.append({"slide": number, "error": "speaker notes missing from slide evidence"})
        elif not normalized(native_notes):
            findings.append({"slide": number, "error": "speaker notes missing from native PPTX notes part"})
        elif compact(notes) not in compact(native_notes):
            findings.append({"slide": number, "error": "slide evidence notes not represented in native PPTX notes"})
        elif len(compact(visible)) >= 40 and compact(visible) in compact(native_notes):
            findings.append({"slide": number, "error": "native speaker notes repeat the full visible slide text"})
        for row in linked:
            value = row.get("value")
            unit = row.get("unit")
            comparison = row.get("comparison")
            method_name = row.get("method_name", row.get("method"))
            asset_identities = []
            for kind in ("figure", "table"):
                identity = row.get(kind)
                if identity is not None and str(identity).strip():
                    identity = normalized(identity)
                    asset_identities.append(identity if identity.startswith(kind) else f"{kind} {identity}")
            attribution = normalized(row.get("attribution"))
            attribution_cue = row.get("attribution_cue")
            evidence_id = row.get("evidence_id")
            slide_json = json.dumps(slide, ensure_ascii=False)
            if attribution and attribution not in {"authors", "author", "this paper", "this work"}:
                if not attribution_cue:
                    findings.append({"slide": number, "evidence_id": evidence_id, "error": "non-author evidence has no attribution_cue"})
                else:
                    if compact(attribution_cue) not in compact(slide_json):
                        findings.append({"slide": number, "evidence_id": evidence_id, "error": "attribution cue not represented in slide evidence"})
                    if compact(attribution_cue) not in compact(visible):
                        findings.append({"slide": number, "evidence_id": evidence_id, "error": "attribution cue not represented in visible PPTX text"})
            if value is not None and normalized(value) not in normalized(json.dumps(slide, ensure_ascii=False)):
                findings.append({"slide": number, "evidence_id": evidence_id, "error": "value not represented in slide evidence"})
            if unit and normalized(unit) not in normalized(json.dumps(slide, ensure_ascii=False)):
                findings.append({"slide": number, "evidence_id": evidence_id, "error": "unit not represented in slide evidence"})
            if value is not None and compact(value) not in compact(visible):
                findings.append({"slide": number, "evidence_id": evidence_id, "error": "value not represented in visible PPTX text"})
            if unit and compact(unit) not in compact(visible):
                findings.append({"slide": number, "evidence_id": evidence_id, "error": "unit not represented in visible PPTX text"})
            if comparison and compact(comparison) not in compact(visible):
                findings.append({"slide": number, "evidence_id": evidence_id, "error": "comparison not represented in visible PPTX text"})
            if isinstance(method_name, str) and method_name.strip():
                if compact(method_name) not in compact(slide_json):
                    findings.append({"slide": number, "evidence_id": evidence_id, "error": "method name not represented in slide evidence"})
                if compact(method_name) not in compact(visible):
                    findings.append({"slide": number, "evidence_id": evidence_id, "error": "method name not represented in visible PPTX text"})
            for identity in asset_identities:
                if compact(identity) not in compact(slide_json):
                    findings.append({"slide": number, "evidence_id": evidence_id, "error": f"{identity} not represented in slide evidence"})
                if compact(identity) not in compact(visible):
                    findings.append({"slide": number, "evidence_id": evidence_id, "error": f"{identity} not represented in visible PPTX text"})
    report = {"status": "pass" if evidence and not findings else "fail", "slides_checked": checked,
              "visible_slides_checked": len(visible_texts), "findings": findings,
              "scope": "structured evidence and visible PPTX fidelity; paper comparison and visual review remain required"}
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "findings": len(findings)}))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
