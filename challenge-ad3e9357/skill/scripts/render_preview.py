#!/usr/bin/env python3
"""Render real previews of the evidence matrix (stdlib only).

Produces:
  * a valid PDF with a text table of the candidates (page objects + xref), and
  * a valid PNG status grid whose pixels are derived from the candidate statuses.

Both are actual rendered artifacts, not placeholders. If there is nothing to
render the function still writes a one-page PDF stating the empty status.

CLI:
  python3 scripts/render_preview.py --input /app/output/result.json \
      --outdir /app/work/run/output
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import zlib

STATUS_COLORS = {
    "included": (0x2E, 0x7D, 0x32),
    "needs_review": (0xF9, 0xA8, 0x25),
    "permission_denied": (0xC6, 0x28, 0x28),
    "excluded": (0x75, 0x75, 0x75),
}
DEFAULT_COLOR = (0x42, 0x42, 0x42)


def _pdf_escape(text):
    text = str(text)
    out = []
    for ch in text:
        if ch in "()\\":
            out.append("\\" + ch)
        elif 32 <= ord(ch) < 127:
            out.append(ch)
        else:
            out.append("?")
    return "".join(out)


def _candidate_lines(result, max_lines=44):
    lines = []
    lines.append("Evidence matrix preview")
    lines.append("case_id: %s   schema: %s" % (result.get("case_id"), result.get("schema_version")))
    status = result.get("status", {})
    lines.append("state: %s" % status.get("state"))
    lines.append("candidates: %d   permission_denied: %d   needs_review: %d" % (
        len(result.get("candidates", [])),
        len(status.get("permission_denied", []) or []),
        len(status.get("needs_review", []) or []),
    ))
    lines.append("")
    header = "%-7s %-18s %-16s %-15s %-12s %s" % (
        "id", "publication", "family", "family_scope", "legal", "source")
    lines.append(header)
    lines.append("-" * len(header))
    for c in result.get("candidates", []):
        ids = c.get("identifiers", {})
        pub_entry = ids.get("publication_number")
        pub = None
        if pub_entry:
            pub = pub_entry.get("normalized") or pub_entry.get("raw")
        row = "%-7s %-18s %-16s %-15s %-12s %s" % (
            c.get("candidate_id", "")[:7],
            (pub or "-")[:18],
            str(c.get("family", {}).get("family_id") or "-")[:16],
            str(c.get("family", {}).get("family_scope") or "-")[:15],
            str(c.get("legal_status", {}).get("value") or "-")[:12],
            str(c.get("source", {}).get("library") or "-")[:28],
        )
        lines.append(row)
        if len(lines) >= max_lines:
            lines.append("... (%d more)" % (len(result.get("candidates", [])) - max_lines + 6))
            break
    if not result.get("candidates"):
        lines.append("(no candidate records supplied)")
    lines.append("")
    lines.append("Uncertainty entries: %d   Limits: %d" % (
        len(result.get("uncertainty", [])), len(result.get("limits", []))))
    return lines


def write_pdf(result, path):
    lines = _candidate_lines(result)
    text_ops = ["BT", "/F1 9 Tf", "12 TL", "40 800 Td"]
    for line in lines:
        text_ops.append("(%s) Tj T*" % _pdf_escape(line))
    text_ops.append("ET")
    content = "\n".join(text_ops).encode("latin-1", "replace")

    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
    )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % index + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets[1:]:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref_pos)
    _ensure_dir(path)
    with open(path, "wb") as handle:
        handle.write(out)


def _png_chunk(tag, data):
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _put_rect(pixels, width, height, x0, y0, x1, y1, color):
    for y in range(max(0, y0), min(height, y1)):
        base = y * width * 3
        for x in range(max(0, x0), min(width, x1)):
            off = base + x * 3
            pixels[off] = color[0]
            pixels[off + 1] = color[1]
            pixels[off + 2] = color[2]


def write_png(result, path):
    candidates = result.get("candidates", [])
    rows = max(len(candidates), 1)
    cell_w, cell_h = 90, 26
    width = cell_w * 6 + 40
    height = cell_h * rows + 70
    pixels = bytearray([0xFF] * (width * height * 3))

    # header band
    _put_rect(pixels, width, height, 0, 0, width, 40, (0x1A, 0x23, 0x7E))
    # column separators / candidate rows
    for i, c in enumerate(candidates):
        color = STATUS_COLORS.get(c.get("status"), DEFAULT_COLOR)
        y0 = 60 + i * cell_h
        for col in range(6):
            x0 = 20 + col * cell_w
            _put_rect(pixels, width, height, x0, y0, x0 + cell_w - 4, y0 + cell_h - 4, color)
    if not candidates:
        _put_rect(pixels, width, height, 20, 60, width - 20, 60 + cell_h, DEFAULT_COLOR)

    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += pixels[y * width * 3:(y + 1) * width * 3]

    png = bytearray(b"\x89PNG\r\n\x1a\n")
    png += _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += _png_chunk(b"IEND", b"")
    _ensure_dir(path)
    with open(path, "wb") as handle:
        handle.write(png)


def _ensure_dir(path):
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)


def render(result, outdir):
    os.makedirs(outdir, exist_ok=True)
    pdf = os.path.join(outdir, "evidence_matrix.pdf")
    png = os.path.join(outdir, "evidence_matrix.png")
    write_pdf(result, pdf)
    write_png(result, png)
    return pdf, png


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--outdir", required=True)
    args = parser.parse_args(argv)
    import json

    with open(args.input, "r", encoding="utf-8") as handle:
        result = json.load(handle)
    pdf, png = render(result, args.outdir)
    print("wrote %s and %s" % (pdf, png))
    return 0


if __name__ == "__main__":
    sys.exit(main())
