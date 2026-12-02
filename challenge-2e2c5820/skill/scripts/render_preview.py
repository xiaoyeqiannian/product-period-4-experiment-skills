#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_preview.py — 把 result.json 渲染成可检查的 PNG/PDF 预览。

用法:
  python3 scripts/render_preview.py --result run/output/result.json \
      --png run/output/preview.png --pdf run/output/preview.pdf
"""
import argparse
import json
import os

from PIL import Image, ImageDraw

W, H = 1100, 720
COLORS = {"satisfied": "#1a7f37", "partial": "#9a6700", "missing": "#cf222e",
          "needs_confirmation": "#8250df"}


def wrap(draw, text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render(result, png_path, pdf_path):
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    d.text((24, 20), "Experimental Protocol Feasibility — Review Preview", fill="black")
    d.text((24, 44), "case_id: %s   status: %s   verdict: %s"
           % (result.get("case_id"), result.get("status"), result.get("feasibility_verdict")),
           fill="#333333")
    cov = result.get("coverage", {})
    d.text((24, 70), "coverage: %s/%s categories satisfied   unknowns: %d   generated: %s"
           % (cov.get("categories_satisfied"), cov.get("categories_total"),
              len(result.get("unknowns", [])), result.get("generated_at", "")),
           fill="#333333")

    y = 100
    d.text((24, y), "Seven-category check", fill="black")
    y += 20
    for c in result.get("constraints", []):
        st = c.get("status", "?")
        d.rectangle([24, y, 36, y + 12], fill=COLORS.get(st, "#888888"))
        d.text((44, y - 2), "%-14s %-18s evidence=%d %s"
               % (c.get("category", ""), st, len(c.get("evidence", [])),
                  (c.get("findings") or [""])[0][:70]), fill="#111111")
        y += 20

    y += 10
    d.text((24, y), "Arithmetic", fill="black")
    y += 20
    for k, v in (result.get("arithmetic", {}).get("totals", {}) or {}).items():
        d.text((44, y), "%s = %s" % (k, v), fill="#111111")
        y += 18
    for u in result.get("arithmetic", {}).get("unknowns", []):
        d.text((44, y), "unknown: %s" % u[:100], fill="#cf222e")
        y += 18

    y += 10
    d.text((24, y), "Parameter domains / violations: %d"
           % len(result.get("parameter_domains", {}).get("violations", [])), fill="black")
    y += 20
    eth = result.get("risk_and_ethics", {})
    d.text((24, y), "Risk & ethics: %s"
           % ", ".join("%s(%s)" % (f.get("flag"), f.get("status"))
                       for f in eth.get("flags", [])), fill="black")
    y += 22
    for cond in result.get("conditions", []):
        for line in wrap(d, "- " + cond, None, W - 60):
            d.text((30, y), line, fill="#8250df")
            y += 18
            if y > H - 20:
                break

    d.text((24, H - 20), "REHEARSAL rendering of result.json — not an official platform case result.",
           fill="#cf222e")

    os.makedirs(os.path.dirname(os.path.abspath(png_path)), exist_ok=True)
    img.save(png_path)
    img.save(pdf_path, "PDF")
    print("wrote %s and %s" % (png_path, pdf_path))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True)
    ap.add_argument("--png", required=True)
    ap.add_argument("--pdf", required=True)
    a = ap.parse_args()
    render(json.load(open(a.result, encoding="utf-8")), a.png, a.pdf)


if __name__ == "__main__":
    main()
