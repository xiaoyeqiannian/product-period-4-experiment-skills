#!/usr/bin/env python3
import argparse
import json
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def template_details(archive):
    layouts = []
    for name in sorted(archive.namelist()):
        if not name.startswith("ppt/slideLayouts/slideLayout") or not name.endswith(".xml"):
            continue
        root = ElementTree.fromstring(archive.read(name))
        placeholders = []
        for shape in root.iter():
            if local_name(shape.tag) != "sp":
                continue
            placeholder = next((node for node in shape.iter() if local_name(node.tag) == "ph"), None)
            if placeholder is not None:
                placeholders.append(placeholder.attrib.get("type", "body"))
        content = [kind for kind in placeholders if kind not in ("title", "ctrTitle", "sldNum", "ftr", "dt", "hdr")]
        layouts.append({"path": name, "placeholders": placeholders, "content_placeholders": len(content)})
    return layouts


def declared_fonts(archive):
    fonts = set()
    for name in archive.namelist():
        if not name.startswith("ppt/") or not name.endswith(".xml"):
            continue
        try:
            root = ElementTree.fromstring(archive.read(name))
        except ElementTree.ParseError:
            continue
        for node in root.iter():
            if local_name(node.tag) in ("latin", "ea", "cs") and node.attrib.get("typeface"):
                fonts.add(node.attrib["typeface"].strip())
    return sorted(font for font in fonts if font and not font.startswith(("+", "-")))


def installed_fonts():
    command = shutil.which("fc-list")
    if not command:
        return command, None
    run = subprocess.run([command, ":", "family"], capture_output=True, text=True, timeout=30)
    if run.returncode != 0:
        return command, None
    families = set()
    for line in run.stdout.splitlines():
        for family in line.split(","):
            normalized = " ".join(family.strip().lower().split())
            if normalized:
                families.add(normalized)
    return command, families


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    findings = []
    papers = []
    for path in sorted(args.input.rglob("*.pdf")):
        data = path.read_bytes()
        encrypted = b"/Encrypt" in data
        text = ""
        if shutil.which("pdftotext") and not encrypted:
            run = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, timeout=60)
            text = run.stdout.strip()
        state = "blocked" if encrypted else "degraded" if not text else "ok"
        papers.append({"path": str(path), "encrypted": encrypted, "text_layer": bool(text), "status": state})
        if state != "ok":
            findings.append(f"{path.name}: {state} PDF input")
    templates = []
    font_command, families = installed_fonts()
    for path in sorted(args.input.rglob("*.pptx")):
        try:
            with zipfile.ZipFile(path) as archive:
                layouts = template_details(archive)
                fonts = declared_fonts(archive)
            usable = sum(item["content_placeholders"] for item in layouts)
            status = "ok" if layouts and usable else "degraded"
            font_records = []
            for font in fonts:
                installed = None if families is None else " ".join(font.lower().split()) in families
                font_records.append({"name": font, "installed": installed})
                if installed is False:
                    findings.append(f"{path.name}: declared font not installed: {font}")
            if not usable:
                findings.append(f"{path.name}: no usable content placeholder; preserve the theme and add editable content shapes")
            if families is None and fonts:
                findings.append(f"{path.name}: font availability not verified because fc-list is unavailable or failed")
            if any(item["installed"] is False for item in font_records) or families is None and fonts:
                status = "degraded"
            templates.append({"path": str(path), "layouts": len(layouts), "layout_details": layouts,
                              "usable_content_placeholders": usable, "declared_fonts": font_records, "status": status})
        except (OSError, zipfile.BadZipFile, ElementTree.ParseError):
            templates.append({"path": str(path), "status": "blocked"})
            findings.append(f"{path.name}: unreadable template")
    renderer = shutil.which("soffice") or shutil.which("libreoffice")
    if not renderer:
        findings.append("renderer unavailable: retain editable PPTX and mark render not_verified")
    blocked = any(p["status"] == "blocked" for p in papers + templates)
    degraded = bool(findings) or any(p["status"] == "degraded" for p in papers + templates)
    report = {"status": "blocked" if blocked else "degraded" if degraded else "ok",
              "papers": papers, "templates": templates, "renderer": renderer,
              "fonts_command_available": bool(font_command), "findings": findings,
              "fallback": "report every unresolved condition; never fabricate a successful export"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "output": str(args.output)}))
    return 1 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())
