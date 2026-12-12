#!/usr/bin/env python3
import argparse
import json
import posixpath
import zipfile
from pathlib import Path
from xml.etree import ElementTree


RELATIONSHIP_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def root(archive, name):
    return ElementTree.fromstring(archive.read(name))


def relationships(archive, name):
    if name not in archive.namelist():
        return {}
    return {node.attrib.get("Id"): node.attrib for node in root(archive, name)}


def resolved(base, target):
    return posixpath.normpath(posixpath.join(posixpath.dirname(base), target))


def slide_paths(archive):
    presentation_name = "ppt/presentation.xml"
    presentation = root(archive, presentation_name)
    rels = relationships(archive, "ppt/_rels/presentation.xml.rels")
    paths = []
    for node in presentation.iter():
        if local_name(node.tag) != "sldId":
            continue
        relation = rels.get(node.attrib.get(RELATIONSHIP_ID), {})
        if relation.get("Type", "").endswith("/slide"):
            paths.append(resolved(presentation_name, relation.get("Target", "")))
    return presentation, paths


def child(node, name):
    for item in node:
        if local_name(item.tag) == name:
            return item
    return None


def shape_geometry(shape):
    for node in shape.iter():
        if local_name(node.tag) != "xfrm":
            continue
        offset = child(node, "off")
        extent = child(node, "ext")
        if offset is None or extent is None:
            continue
        try:
            return {
                "x": int(offset.attrib["x"]),
                "y": int(offset.attrib["y"]),
                "cx": int(extent.attrib["cx"]),
                "cy": int(extent.attrib["cy"]),
            }
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("shape has non-integer or missing geometry") from error
    return None


def shape_name(shape):
    for node in shape.iter():
        if local_name(node.tag) == "cNvPr":
            return node.attrib.get("name") or node.attrib.get("id") or "unnamed"
    return "unnamed"


def shape_text(shape):
    return " ".join(
        (node.text or "").strip()
        for node in shape.iter()
        if local_name(node.tag) == "t" and (node.text or "").strip()
    )


def audit(deck, min_font_pt, max_autofit_shrink_percent):
    errors = []
    warnings = []
    slide_records = []
    with zipfile.ZipFile(deck) as archive:
        names = set(archive.namelist())
        required = {"[Content_Types].xml", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"}
        missing = sorted(required - names)
        if missing:
            raise ValueError(f"PPTX lacks required package parts: {', '.join(missing)}")
        presentation, paths = slide_paths(archive)
        size = next((node for node in presentation.iter() if local_name(node.tag) == "sldSz"), None)
        if size is None:
            raise ValueError("PPTX presentation has no slide size")
        try:
            slide_width = int(size.attrib["cx"])
            slide_height = int(size.attrib["cy"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("PPTX slide size is invalid") from error
        if slide_width <= 0 or slide_height <= 0:
            raise ValueError("PPTX slide size must be positive")
        if not paths:
            raise ValueError("PPTX presentation contains no slides")

        for number, path in enumerate(paths, 1):
            if path not in names:
                errors.append(f"slide {number}: relationship target is missing: {path}")
                continue
            slide = root(archive, path)
            record = {"slide_number": number, "path": path, "text_shapes": 0, "issues": []}
            for shape in slide.iter():
                kind = local_name(shape.tag)
                if kind not in ("sp", "pic", "graphicFrame"):
                    continue
                text = shape_text(shape)
                if kind == "sp" and not text:
                    continue
                name = shape_name(shape)
                if text:
                    record["text_shapes"] += 1
                geometry = shape_geometry(shape)
                if geometry is not None:
                    x, y = geometry["x"], geometry["y"]
                    right = x + geometry["cx"]
                    bottom = y + geometry["cy"]
                    outside = x < 0 or y < 0 or right > slide_width or bottom > slide_height
                    nonpositive = geometry["cx"] <= 0 or geometry["cy"] <= 0
                    if outside or nonpositive:
                        detail = (
                            f"slide {number}: {kind} '{name}' has out-of-bounds/invalid geometry "
                            f"x={x}, y={y}, right={right}, bottom={bottom}, "
                            f"slide={slide_width}x{slide_height} EMU"
                        )
                        if text:
                            errors.append(detail)
                            record["issues"].append(detail)
                        else:
                            warnings.append(detail + "; non-text object may be an intentional crop")
                for node in shape.iter():
                    if local_name(node.tag) in ("rPr", "defRPr") and node.attrib.get("sz"):
                        try:
                            size_pt = int(node.attrib["sz"]) / 100
                        except ValueError:
                            errors.append(f"slide {number}: '{name}' has a non-numeric font size")
                            continue
                        if size_pt < min_font_pt:
                            detail = f"slide {number}: '{name}' has explicit {size_pt:g} pt text below {min_font_pt:g} pt"
                            errors.append(detail)
                            record["issues"].append(detail)
                    if local_name(node.tag) == "normAutofit" and node.attrib.get("fontScale"):
                        try:
                            scale = int(node.attrib["fontScale"]) / 1000
                        except ValueError:
                            errors.append(f"slide {number}: '{name}' has a non-numeric autofit scale")
                            continue
                        if scale < 100 - max_autofit_shrink_percent:
                            detail = (
                                f"slide {number}: '{name}' autofit shrinks text to {scale:g}%, "
                                f"below the allowed {100 - max_autofit_shrink_percent:g}%"
                            )
                            errors.append(detail)
                            record["issues"].append(detail)
            slide_records.append(record)
    return {
        "status": "passed" if not errors else "failed",
        "deck": deck.name,
        "slide_count": len(slide_records),
        "slide_size_emu": {"cx": slide_width, "cy": slide_height},
        "min_font_pt": min_font_pt,
        "max_autofit_shrink_percent": max_autofit_shrink_percent,
        "errors": errors,
        "warnings": warnings,
        "slides": slide_records,
        "scope": "Native OOXML geometry, explicit font-size, and autofit checks. Inherited sizes, text overflow, scientific accuracy, and visual quality still require rendering and review.",
    }


def main():
    parser = argparse.ArgumentParser(description="Audit native PPTX text geometry, explicit font sizes, and autofit shrinkage.")
    parser.add_argument("--deck", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--min-font-pt", type=float, default=12)
    parser.add_argument("--max-autofit-shrink-percent", type=float, default=30)
    args = parser.parse_args()
    try:
        if not 0 < args.min_font_pt <= 72:
            raise ValueError("min font size must be in (0, 72] pt")
        if not 0 <= args.max_autofit_shrink_percent < 100:
            raise ValueError("maximum autofit shrink must be in [0, 100) percent")
        report = audit(args.deck.resolve(), args.min_font_pt, args.max_autofit_shrink_percent)
    except (OSError, ValueError, zipfile.BadZipFile, ElementTree.ParseError, KeyError) as error:
        report = {"status": "failed", "deck": args.deck.name, "errors": [f"layout audit could not run: {error}"], "warnings": []}
    report_path = args.report.resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "errors": report["errors"], "warnings": report["warnings"], "report": str(report_path)}, ensure_ascii=False))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())