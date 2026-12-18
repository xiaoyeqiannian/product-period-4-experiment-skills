# Reading actual files: fax PDFs, facsimiles and scientific papers

The fixed cases provide real files — finite patent-record corpora, original
USPTO facsimiles (image faxes) and actual scientific comparison papers. The
runtime contract states PDF parsing receives the actual PDF **without a
pre-extracted answer layer**, and the actual input files are the factual basis.
Never assume content from a filename, label or topic name: read the bytes.

## 0. Execute (do not just describe) the read

The ingest stage is executable, not prose: `scripts/ingest_files.py` does the
"locate → extract → map → record" loop below and writes an `ingested_case.json`
for the pipeline. Run it first whenever the case references files:

```bash
python3 scripts/ingest_files.py --input /input/case.json \
    --files-root /input --work /app/work --out /app/work/ingested_case.json
```

It records, per file, the resolved path, byte size, extraction engine/tool and
the parsed record or an honest `unreadable` mark. The sections below are the
rules the script (and the Agent, when a manual step is needed) follows.

## 1. Locate the files before parsing

1. Read `environment/resources.yaml` first to learn which PDF/OCR tools are
   preinstalled (e.g. `pdftotext`, `tesseract`, Python `pypdf`/`pdfminer.six`).
2. List `/input/` and inspect `case.json` for references under `files`,
   `attachments`, `materials`, `pdf`, `facsimile`, `facsimiles`, `paper`,
   `papers`, `claims` or a `data.files` object. Resolve real paths; do not reuse
   the case prose in place of the file contents.
3. Record, for every parsed file, its path, byte size and tool used — these go
   into the per-record `source`/`query_trace` provenance so a reviewer can rerun
   the extraction.

## 2. Text layer first, OCR second

- **Text-layer first.** Run the PDF text extractor (`pdftotext -layout`, or the
  Python library named in `resources.yaml`) and inspect the output.
- **Image fax fallback.** If the extracted text is empty or clearly garbled (a
  scanned fax has no text layer), run OCR. Keep the raw OCR lines verbatim in a
  working file under `/app/work/`; record the OCR tool, version, language and
  page range.
- **Never silently clean.** Do not hand-edit digits, do not rejoin or re-split
  numbers to make them "look right". If a value is unreadable, keep the raw
  extraction and mark the field `null` plus an uncertainty entry.

## 3. WO / EP merged-OCR boundary

A fax or two-column scan can merge text across a column or line boundary, gluing
a foreign token onto a number (e.g. `WO 2020/123456` next to `PCT/US2020` merged
into `WO 2020/123456PCT/US2020`). The frozen task requires this boundary to be
**retained**, not silently cleaned.

- Pass every extracted number through `scripts/common.py:normalize_identifier`.
  It flags an alphabetic or date-like token inside the digit body as
  `possible_merged_ocr_boundary`, keeps the raw string, and exposes the exact
  `boundary_context` (the suspicious residue) for review.
- When a flag is raised, keep the raw extraction in the record, record the raw
  OCR line context as evidence, and lower the identifier confidence to `low`.
  Do **not** present the joined digits as a confirmed register value.
- If a number is split across a line break (year+serial separated), keep the two
  fragments with their line numbers in the raw evidence and mark the field
  uncertain — do not concatenate them into a fabricated number.

## 4. Facsimile bibliographic mapping (INID codes)

Map the OCR-extracted zones to record fields; keep each value's `locator`
(e.g. the fax page/zone) as the source location:

| INID | Field | Record key |
|-|-|-|
| (21) | Application number | `application_number` |
| (22) | Filing date | `filing_date` |
| (30)+(31)(32)(33) | Priority number / date / country | `priority_number` |
| (45) | Publication / grant date | `publication_date` |
| (51) | IPC / CPC classification | `ipc` / `cpc` |
| (54) | Title | `title` |
| (57) | Abstract | `abstract` |
| (71) | Applicant | `applicant` |
| (72) | Inventor | `inventor` |
| (86) | PCT (WO) publication number | `publication_number` |

A value that cannot be read with confidence is left `null` with an uncertainty
entry; it is never guessed from a neighbouring zone.

## 5. Scientific papers (non-patent literature)

- Detect a paper by explicit metadata — `doi`, `venue`/journal, `article`,
  `paper`, `authors`, year — rather than by filename.
- Extract title, DOI (stable locator), venue, year, authors and abstract from
  the parsed text. A paper with a DOI is `technical_literature`; a paper without
  a stable locator is retained with `locator_missing` and lower confidence.
- Never merge a paper into a patent family merely because titles or topics
  overlap; family rules (`references/family_rules.md`) apply to patents only.

## 6. Honesty on unreadable content

- Unreadable or ambiguous OCR → `null` value + uncertainty entry; never invent.
- Conflicting extractions across pages → record both, mark the field
  `unverified`/`conflict`, and recommend human review — do not pick a winner.
- The raw scan artifacts (columns merged, rotated pages, fax noise) are preserved
  as evidence and reported in `uncertainty`/`limits`, not silently removed.