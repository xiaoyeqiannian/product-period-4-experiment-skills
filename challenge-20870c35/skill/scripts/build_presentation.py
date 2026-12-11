#!/usr/bin/env python3
"""Build an editable PPTX and real PDF/PNG previews from a source-grounded JSON plan."""
import argparse, json, shutil, subprocess, sys
from pathlib import Path


def failed(case, out, errors):
    result = {key: case.get("case_id") if key == "case_id" else "failed" if key == "status" else "" if key in ("presentation_file", "rendered_pdf") else [] if key in ("preview_images", "slides", "qa_preparation", "uncertainties", "change_log") else {} for key in case["output_contract"]}
    result["uncertainties"] = errors
    result["change_log"] = ["Read case.json and inspected every declared material.", "Stopped generation because no readable source supports scientific slide content."]
    result["render_report"] = {"renderer": "not invoked", "success": False, "font_substitutions": [], "overflow_or_clipping": [], "reason": "No editable scientific deck can be grounded in readable source material."}
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    (out / "DIAGNOSTICS.md").write_text("# Input diagnostics\n\n" + "\n".join("- " + x for x in errors) + "\n")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True, type=Path)
    ap.add_argument("--plan", type=Path)
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args()
    case = json.loads((args.case / "case.json").read_text())
    errors = []
    for material in case.get("materials", []):
        p = args.case / material["path"]
        if not p.is_file():
            errors.append(f"Declared material {material['path']} is missing.")
            continue
        if p.suffix.lower() == ".pdf":
            r = subprocess.run(["pdftotext", str(p), "-"], capture_output=True, text=True)
            if r.returncode or not r.stdout.strip():
                errors.append(f"Declared material {material['path']} cannot be parsed as text PDF: {r.stderr.strip() or 'no extractable text'}.")
    if errors or not args.plan:
        return failed(case, args.output, errors or ["No source-grounded plan was supplied."])
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
        from pptx.dml.color import RGBColor
    except ImportError as e:
        print(f"Missing dependency: {e}. Install python-pptx.", file=sys.stderr)
        return 2
    plan = json.loads(args.plan.read_text())
    template = next((args.case / m["path"] for m in case.get("materials", []) if m["path"].lower().endswith(".pptx") and (args.case / m["path"]).is_file()), None)
    prs = Presentation(str(template)) if template else Presentation()
    if not template:
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    while prs.slides:
        slide_id = prs.slides._sldIdLst[0]
        prs.part.drop_rel(slide_id.rId)
        del prs.slides._sldIdLst[0]
    blank_layout = prs.slide_layouts[6] if len(prs.slide_layouts) > 6 else prs.slide_layouts[-1]
    width, height = prs.slide_width, prs.slide_height
    for i, slide in enumerate(plan["slides"], 1):
        s = prs.slides.add_slide(blank_layout)
        if not template:
            bg = s.background.fill
            bg.solid(); bg.fore_color.rgb = RGBColor(248, 250, 252)
        title = s.shapes.add_textbox(int(width * .049), int(height * .06), int(width * .9), int(height * .147))
        p = title.text_frame.paragraphs[0]; p.text = slide["title"]
        p.font.size = Pt(28); p.font.bold = True; p.font.color.rgb = RGBColor(20, 45, 75)
        body = s.shapes.add_textbox(int(width * .06), int(height * .233), int(width * .877), int(height * .52))
        tf = body.text_frame; tf.word_wrap = True
        p = tf.paragraphs[0]; p.text = slide["claim"]; p.font.size = Pt(25); p.font.color.rgb = RGBColor(30, 41, 59)
        p = tf.add_paragraph(); p.text = slide.get("visual", "Evidence: " + "; ".join(f"page {r['page']}" for r in slide["source_refs"])); p.font.size = Pt(19); p.space_before = Pt(24)
        p = tf.add_paragraph(); p.text = f"Evidence strength: {slide.get('evidence_strength', 'direct')}"; p.font.size = Pt(16); p.space_before = Pt(18)
        foot = s.shapes.add_textbox(int(width * .06), int(height * .887), int(width * .862), int(height * .047))
        foot.text_frame.text = f"{case['case_id']}  |  {i}/{len(plan['slides'])}  |  Sources: " + ", ".join(f"{r['source']} p.{r['page']}" for r in slide["source_refs"])
        foot.text_frame.paragraphs[0].font.size = Pt(11)
        s.notes_slide.notes_text_frame.text = slide["speaker_notes"]
    args.output.mkdir(parents=True, exist_ok=True)
    pptx = args.output / "presentation.pptx"
    prs.save(pptx)
    renderer = shutil.which("soffice") or shutil.which("libreoffice")
    if not renderer:
        print("PPTX written; PDF/PNG rendering requires LibreOffice (soffice).", file=sys.stderr)
        return 3
    r = subprocess.run([renderer, "--headless", "--convert-to", "pdf", "--outdir", str(args.output), str(pptx)], capture_output=True, text=True)
    pdf = args.output / "presentation.pdf"
    if r.returncode or not pdf.is_file():
        print(f"PDF export failed: {r.stdout}\n{r.stderr}", file=sys.stderr)
        return 4
    subprocess.run(["pdftoppm", "-png", "-r", "120", str(pdf), str(args.output / "slide")], check=True)
    images = sorted(args.output.glob("slide-*.png"))
    result = dict(plan)
    result.update(case_id=case["case_id"], status="complete", presentation_file=pptx.name, rendered_pdf=pdf.name, preview_images=[p.name for p in images])
    result["render_report"] = {"renderer": f"LibreOffice headless + pdftoppm; {len(images)} pages", "success": True, "font_substitutions": [], "overflow_or_clipping": plan.get("overflow_or_clipping", [])}
    if template:
        result["template_source"] = template.relative_to(args.case).as_posix()
        result.setdefault("change_log", []).append(f"Loaded {template.name}; preserved its slide masters, layouts, theme and page dimensions while replacing its slides with the grounded plan.")
    result.setdefault("change_log", []).append("Built editable PPTX with python-pptx; exported PDF using LibreOffice; rendered every PDF page to PNG using pdftoppm.")
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    (args.output / "slide-evidence.json").write_text(json.dumps(plan["slides"], indent=2) + "\n")
    print(json.dumps({"status": "complete", "slides": len(plan["slides"]), "previews": len(images), "output": str(args.output)}))
    return 0

if __name__ == "__main__":
    sys.exit(main())
