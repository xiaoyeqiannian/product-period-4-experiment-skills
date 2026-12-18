# Tool selection (declared-tool-first)

The harness lists the preinstalled tools it provides in
`environment/resources.yaml` (per the challenge statement: "Provided resources
and preinstalled tools are listed in `environment/resources.yaml`"; the
challenge's `resources` array names `pdf-text-tool`, `ocr-tool`,
`pdf-render-tool`, `latex-compiler`, `office-renderer`, `browser-automation`,
`font-discovery`, `scientific-python`).

`scripts/ingest_files.py` therefore does **not** pick extraction engines from a
hard-coded order alone. It reads `environment/resources.yaml`, resolves each
declared abstract tool to a concrete engine, records which declared tool drove
the choice, and keeps a canonical fallback so nothing regresses when a declared
tool has no live binary.

## Resolution table

| abstract tool | concrete engine order | behavior when declared |
|-|-|-|
| `ocr-tool` | `ocr-tool` (literal) → `tesseract` | image-only fax OCR uses the environment's own OCR tool first |
| `pdf-text-tool` | `pdf-text-tool` (literal) → `pdftotext` → `pypdf`/`PyPDF2` | text-layer extraction honors the declared text tool first |
| `pdf-render-tool` | `pdf-render-tool` (literal) → `pdftoppm` → `pdftocairo` → `gs` | image-only fax PDF pages are rendered to page images before OCR |

When nothing is declared, the pre-declaration order is kept for zero regression:

- text-layer PDF: `pypdf` / `PyPDF2` → `pdftotext`;
- OCR: `tesseract` → literal `ocr-tool` (an extra fallback, never a regression);
- rendering: only tried as a fallback after direct OCR fails
  (`pdftoppm` → `pdftocairo` → `gs`).

## Image-only fax path

A scanned USPTO facsimile PDF has no text layer, but OCR engines generally
accept page images, not PDFs. When `pdf-render-tool` is declared, the PDF is
rendered page-by-page to images first and the declared `ocr-tool` OCRs each
image; the resulting page texts are joined in order. The direct PDF-to-OCR
attempt is still kept as a fallback, as is render-then-OCR when no render tool
is declared. For each rendered file the entry records `render_engine`,
`rendered_pages` and `render_detail` alongside the existing extraction fields.

Every file entry in `result.json`'s `_file_ingest.files[]` records four facts so
a reviewer can replay the extraction choice:

- `extraction_engine` — the concrete engine actually used;
- `extraction_detail` — tool version or an error string;
- `declared_tool` — the abstract tool that drove the choice (or `null`);
- `engine_selection_basis` — a prose reason ("environment/resources.yaml declares
  ocr-tool; resolved to executable tesseract", "no declared pdf-text-tool;
  python library pypdf", …).

It also aggregates `_file_ingest.declared_tools_used` and announces
`engine_selection_policy: declared-tool-first`.

## Failure honesty

If a tool is declared but no concrete engine is available, the file is still
left `unreadable` with the exact reason in `engine_selection_basis` — never
guessed, never back-filled. An executable whose interface differs from the
covered argument shapes is retried across common shapes
(`[exe input outbase]` then `[exe input]` for OCR; `[exe input]` /
`[exe -layout input -]` / `[exe input -]` for PDF text) before the next engine
is attempted.