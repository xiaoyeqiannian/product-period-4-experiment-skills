#!/usr/bin/env python3
import argparse
import json
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches, Pt


def add_table(slide, rows, left, top, width, height):
    old = [shape for shape in slide.shapes if getattr(shape, "has_table", False)]
    for shape in old:
        shape._element.getparent().remove(shape._element)
    table = slide.shapes.add_table(len(rows), 2, left, top, width, height).table
    for row_index, row in enumerate(rows):
        table.cell(row_index, 0).text = f"{row.get('label', '')} {row.get('value', '')}".strip()
        table.cell(row_index, 1).text = str(row.get('unit', ''))
    for row in table.rows:
        for cell in row.cells:
            for paragraph in cell.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(16)
    return table


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--deck", required=True, type=Path)
    parser.add_argument("--results-json", required=True, type=Path)
    parser.add_argument("--results-slide", type=int, default=3)
    parser.add_argument("--figure", type=Path)
    parser.add_argument("--figure-slide", type=int, default=2)
    parser.add_argument("--figure-reference", default="")
    args = parser.parse_args()
    rows = json.loads(args.results_json.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows or any(not str(row.get("label", "")).strip() or not str(row.get("value", "")).strip() for row in rows):
        raise SystemExit("results must be nonempty rows with source-verified label and value")
    presentation = Presentation(args.deck)
    slide = presentation.slides[args.results_slide - 1]
    add_table(slide, rows, Inches(0.7), Inches(3.8), Inches(11.9), Inches(2.3))
    if args.figure:
        figure_slide = presentation.slides[args.figure_slide - 1]
        picture = figure_slide.shapes.add_picture(str(args.figure), Inches(5.5), Inches(1.4), width=Inches(6.7))
        picture._element.nvPicPr.cNvPr.set("descr", f"Source figure from supplied paper. {args.figure_reference}")
        reference = figure_slide.shapes.add_textbox(Inches(5.5), Inches(6.7), Inches(6.7), Inches(0.4))
        reference.text_frame.text = args.figure_reference
    presentation.save(args.deck)
    print(json.dumps({"deck": str(args.deck), "results_rows": len(rows), "figure_embedded": bool(args.figure)}))


if __name__ == "__main__":
    main()
