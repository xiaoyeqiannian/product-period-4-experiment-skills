#!/usr/bin/env python3
"""Structural delivery checks; this is not an official quality scorer.

Stdlib-only (Python 3). Beyond the shallow "a layout relationship exists" check,
this verifies template inheritance the way the challenge actually judges it:
per slide it re-derives the real OOXML chain slide -> slideLayout -> slideMaster
-> theme from the relationship files, checks that every placeholder used on the
slide is actually provided by its layout (by idx, then by type), and cross-checks
the declarations in template-audit.json against the real chain instead of
trusting non-empty fields.
"""
import hashlib
import json
import re
import sys
import zipfile
import zlib
import xml.etree.ElementTree as ET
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


def _basename(target):
    if not target:
        return None
    return target.replace("\\", "/").rstrip("/").split("/")[-1]


def _rel_targets(rels_bytes, reltype_fragment):
    """Return Target values of relationships whose Type contains the fragment."""
    try:
        root = ET.fromstring(rels_bytes)
    except Exception:
        return []
    out = []
    for el in root.iter():
        if el.tag.endswith("Relationship"):
            t = el.get("Type") or ""
            if reltype_fragment in t:
                out.append(el.get("Target") or "")
    return out


def _ph_pairs(xml_bytes):
    """Return [(type, idx), ...] for every <p:ph> element, stdlib-parsed."""
    try:
        root = ET.fromstring(xml_bytes)
    except Exception:
        return []
    pairs = []
    for el in root.iter():
        if el.tag.endswith("ph"):
            pairs.append((el.get("type") or "", el.get("idx") or ""))
    return pairs


def _placeholder_in(slide_ph, layout_phs):
    """Does layout provide slide_ph? Match by idx first, then by type."""
    stype, sidx = slide_ph
    if sidx:
        for lt, li in layout_phs:
            if li == sidx:
                # slot matches by idx; conflicting types are a mismatch
                if stype and lt and stype != lt:
                    return False
                return True
        return False
    if stype:
        return any(lt == stype for lt, _ in layout_phs)
    # neither type nor idx — nothing objective to match on, accept
    return True


def pdf_base_fonts(path):
    """Extract BaseFont names embedded in a PDF using stdlib only (regex + zlib).

    Never raises; returns the set of raw names, or an empty set on any error.
    Subset prefixes (e.g. 'BAAAAA+' from TrueType embedding) are kept here and
    normalized by font_family_key()."""
    try:
        data = path.read_bytes()
    except Exception:
        return set()
    names = set()
    needle = rb"/BaseFont\s*/([^\s/<>\[\]()]+)"
    for m in re.finditer(needle, data):
        names.add(m.group(1).decode("latin1", "replace"))
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        try:
            decoded = zlib.decompress(m.group(1))
        except Exception:
            continue
        for mm in re.finditer(needle, decoded):
            names.add(mm.group(1).decode("latin1", "replace"))
    return names


def font_family_key(name):
    """Normalize a font name to a comparable family key.

    Strips TrueType subset prefixes like 'BAAAAA+' and style suffixes like
    '-Bold' / '-Italic', then lowercases and removes non-alphanumerics, so
    'Georgia', 'Georgia-Bold' and 'Trebuchet MS' -> 'trebuchetms' compare
    correctly. Returns '' when nothing remains."""
    core = str(name)
    if "+" in core:
        prefix, _, rest = core.partition("+")
        if re.fullmatch(r"[A-Z0-9]{6}", prefix):
            core = rest
    core = core.split("-")[0]
    key = re.sub(r"[^a-z0-9]", "", core.lower())
    return key


def audit_inheritance(path, failures):
    """Deep OOXML walk slide -> slideLayout -> slideMaster -> theme, per slide,
    plus a placeholder subset check against the real layout.

    Returns (slide_count, facts). Never raises; appends to failures for any
    broken link, missing master/theme, or slide placeholder that its layout does
    not actually provide."""
    facts = []
    try:
        deck = zipfile.ZipFile(path)
    except Exception as exc:
        failures.append(f"pptx: {exc}")
        return 0, facts
    with deck:
        names = set(deck.namelist())
        read = deck.read
        slides = sorted(n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
        if not slides:
            failures.append("pptx: no slides")
        for slide in slides:
            num = re.search(r"(\d+)", Path(slide).stem).group(1)
            fact = {
                "slide_number": int(num),
                "layout": None,
                "master": None,
                "theme": None,
                "slide_placeholders": [],
                "layout_placeholders": [],
                "unmatched": [],
            }
            # 1) slide -> slideLayout
            srels = f"ppt/slides/_rels/slide{num}.xml.rels"
            layout = None
            if srels in names:
                targets = _rel_targets(read(srels), "/slideLayout")
                layout = _basename(targets[0]) if targets else None
            if not layout:
                failures.append(f"pptx: slide {num} has no slideLayout relationship")
            fact["layout"] = layout

            # 2) slideLayout -> slideMaster
            master = None
            if layout and f"ppt/slideLayouts/{layout}" in names:
                lrels = f"ppt/slideLayouts/_rels/{Path(layout).stem}.xml.rels"
                if lrels in names:
                    targets = _rel_targets(read(lrels), "/slideMaster")
                    master = _basename(targets[0]) if targets else None
            if not master:
                failures.append(f"pptx: slide {num} layout does not resolve a slideMaster")
            fact["master"] = master

            # 3) slideMaster -> theme
            theme = None
            if master and f"ppt/slideMasters/{master}" in names:
                mrels = f"ppt/slideMasters/_rels/{Path(master).stem}.xml.rels"
                if mrels in names:
                    targets = _rel_targets(read(mrels), "/theme")
                    theme = _basename(targets[0]) if targets else None
            if not theme:
                failures.append(f"pptx: slide {num} master does not resolve a theme")
            fact["theme"] = theme

            # 4) placeholder subset check (slide placeholders vs real layout)
            slide_phs = _ph_pairs(read(slide))
            layout_phs = []
            if layout and f"ppt/slideLayouts/{layout}" in names:
                layout_phs = _ph_pairs(read(f"ppt/slideLayouts/{layout}"))
            fact["slide_placeholders"] = [list(p) for p in slide_phs]
            fact["layout_placeholders"] = [list(p) for p in layout_phs]
            unmatched = []
            if layout_phs:
                for p in slide_phs:
                    if not _placeholder_in(p, layout_phs):
                        unmatched.append(list(p))
            fact["unmatched"] = unmatched
            if unmatched:
                failures.append(
                    f"pptx: slide {num} uses placeholder {unmatched} not provided by layout {layout}"
                )
            facts.append(fact)
    return len(slides), facts


def rows(value, key, failures):
    if not isinstance(value, dict) or not isinstance(value.get(key), list):
        failures.append(f"missing array: {key}")
        return []
    return value[key]


def _decl_matches(declared, actual):
    a = _basename(declared) if declared else None
    b = _basename(actual) if actual else None
    return a == b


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
    slide_count, inheritance = audit_inheritance(files[0], failures) if files else (0, [])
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
    actual_by_num = {f["slide_number"]: f for f in inheritance}
    for page in rows(template, "slides", failures):
        if not isinstance(page, dict):
            failures.append("template inheritance row incomplete")
            continue
        if not all(page.get(k) for k in ("layout", "master", "theme", "status")):
            failures.append("template inheritance row incomplete")
        num = page.get("slide_number")
        actual = actual_by_num.get(num)
        if actual is None:
            failures.append(f"template-audit slide {num} has no matching slide in the pptx")
            continue
        for field in ("layout", "master", "theme"):
            if not _decl_matches(page.get(field), actual.get(field)):
                failures.append(
                    f"template-audit slide {num} declares {field}={page.get(field)!r} "
                    f"but the real OOXML chain resolves {actual.get(field)!r}"
                )

    figures = load(root / "figure-metrics.json", failures, "figure-metrics.json")
    for figure in rows(figures, "figures", failures):
        try:
            if abs(float(figure["aspect_ratio_error"])) > 0.001 and not figure.get("crop"):
                failures.append("unintended figure aspect-ratio change")
        except Exception:
            failures.append("invalid figure aspect_ratio_error")

    fonts = load(root / "font-availability.json", failures, "font-availability.json")
    embedded = set()
    for pdf in pdfs:
        if pdf.is_file():
            embedded |= pdf_base_fonts(pdf)
    embedded_keys = {font_family_key(name) for name in embedded}
    embedded_keys.discard("")
    for font in rows(fonts, "fonts", failures):
        if not isinstance(font, dict) or not isinstance(font.get("available"), bool) or not font.get("requested"):
            failures.append("font availability row incomplete")
            continue
        requested_key = font_family_key(font["requested"])
        if font["available"]:
            # PDF-layer closure: a font declared available must actually be
            # embedded in the exported PDF; otherwise record the substitution.
            if requested_key and embedded_keys and requested_key not in embedded_keys:
                if not font.get("fallback_reason"):
                    failures.append(f"font {font['requested']}: absent from exported PDF but fallback not recorded")
        else:
            if not font.get("resolved") or not font.get("fallback_reason"):
                failures.append("font fallback is not recorded")

    export = load(root / "export_status.json", failures, "export_status.json")
    if export.get("status") not in {"complete", "partial", "failed"}:
        failures.append("export_status.status")
    if export.get("status") != "complete" and not export.get("artifact_paths"):
        failures.append("export_status recoverable artifact_paths")

    batch = load(root / "batch-consistency.json", failures, "batch-consistency.json")
    if not rows(batch, "slides", failures) and slide_count:
        failures.append("batch consistency has no slide observations")

    report = {
        "ok": not failures,
        "failed": failures,
        "pptx_sha256": sha256(files[0]) if files else None,
        "slides": slide_count,
        "previews": len(pngs),
        "template_inheritance": inheritance,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    try:
        target = Path(sys.argv[1] if len(sys.argv) > 1 else "/app/output").resolve()
        sys.exit(main(target))
    except Exception as exc:
        print(json.dumps({"ok": False, "failed": [f"checker: {exc}"]}, ensure_ascii=False))
        sys.exit(1)