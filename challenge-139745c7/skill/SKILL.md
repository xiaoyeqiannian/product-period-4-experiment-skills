---
name: research-file-intelligent-search
description: Inspect an existing research-file library, build a reproducible inventory and version map, then answer cross-file research questions with hard filters, section/page-level localization and verifiable evidence links. Use when files are already supplied in the case workspace and the task asks where a method, buffer, figure, batch, project or revision is documented. Do not use for open-web literature search, literature review, or storage-permission administration.
---

# Research File Intelligent Search

Turn a directory of supplied research files into an auditable answer. Read the
actual files. Never infer content from filenames, labels or the scientific topic
alone. The deliverable is a structured result another agent can reproduce from
the same inputs.

This Skill ships a deterministic toolkit, `scripts/rfs.py` (standard library
only), so the inventory, section index, candidate ranking and evidence checks do
not depend on improvising from scratch. The runtime case remains authoritative;
use the toolkit as the evidence engine and reason on top of it.

## Runtime contract

- Read `/input/case.json` and the task instructions available in the runtime.
  Treat `case.json` as the source of the question, input roots, output contract
  and constraints.
- Work only under `/app/work` for scratch, index and logs. Put final
  deliverables under `/app/output`.
- Emit `/app/output/result.json`. Preserve every field named by the case's
  `output_contract` and include the exact non-placeholder `case_id` from the
  input. Never invent a score, a gold answer, or a missing file.
- If the case requests a PDF, PNG, Office, slide or diagram artifact, create a
  real file and a real rendered preview under `/app/output` and reference both
  from the JSON. A text-only claim is not a preview.
- Keep an operation log and hashes in the result or a linked JSONL file. Record
  skipped, inaccessible, damaged, duplicate, ambiguous and recovered items
  honestly.

## Procedure

### 0. Prefer the shipped toolkit

Run the deterministic engine before writing anything by hand:

```bash
python3 scripts/rfs.py run \
  --case /input/case.json \
  --work /app/work \
  --output /app/output
```

`run` resolves the authorized roots and query from the case, inventories every
file (relative path, size, SHA-256, kind), extracts text, ranks candidates by
concept-level term overlap, and writes a **partial** `/app/output/result.json`
that already carries `case_id`, the inventory, evidence-linked candidates and
the failure list. Then:

1. Read the generated `result.json`.
2. Fill the answer fields the case actually asks for from the cited spans.
3. Verify the evidence (step 8) and correct anything the heuristic ranking got
   wrong. The script is an accelerator and an evidence engine, not an oracle.

Individual stages are available when you need them:

```bash
python3 scripts/rfs.py inventory --roots <dir> --out /app/work/inventory.json
python3 scripts/rfs.py extract   --roots <dir> --out /app/work/index.json
python3 scripts/rfs.py search    --index /app/work/index.json --query "..." \
                                 --filter project=P-12 --top 10 --out /app/work/candidates.json
python3 scripts/rfs.py verify    --result /app/output/result.json --index /app/work/index.json
```

PDF text is read only when `pypdf`, `PyPDF2` or `pdfminer.six` is installed.
DOCX/PPTX/XLSX are parsed with the standard library. When a parser is missing
the file is reported as `text_unavailable`; do not guess its contents. Install a
PDF parser offline if the runtime permits, otherwise hand the file to an
available extraction tool and log which one was used.

### 1. Parse the work order before searching

Read the complete case JSON. Extract the question, required fields, input roots,
hard filters, requested output formats and any stated version or permission
constraints. Convert every explicit constraint into a checklist. A constraint
that cannot be evaluated stays `unknown` and is never silently relaxed.

### 2. Inventory the supplied library

Use the inventory stage. For each file record the path relative to the input
root, basename, extension, byte size, modification time, SHA-256, readable or
parseable status, and detected format. Keep stable ordering by normalized
relative path. Identify aliases and likely duplicates by exact hash first, then
normalized name/size and content fingerprints. Never merge files solely because
names are similar.

### 3. Build a section index

Use the extract stage. For each parseable document retain page/slide/sheet
boundaries and heading-like lines. Keep normalized text for matching while
retaining exact source text for quotation. Capture paragraph or table-row
offsets, page number, heading path and the first sentence. Keep physical page
numbers and printed page labels separate when both exist. Index aliases,
abbreviations, spelling variants, units and common cross-language terms from
the question, but use them to generate candidates only.

### 4. Retrieve candidates across files

Search at concept level across content, headings, tables, captions, metadata and
version notes. Expand the query into exact terms, aliases, abbreviations,
translated terms and nearby scientific entities. Rank candidates in this order:

1. Satisfies all hard filters (project, year, batch, file type, version, permission).
2. Contains the requested entity/action and its distinguishing qualifiers.
3. Section/title match and proximity of related terms.
4. Evidence specificity such as a recipe value, figure number, batch id or explicit revision note.
5. Source reliability and parse completeness.

Do not substitute a merely similar concept when the question asks for a
specific buffer, experiment, figure, project or version. Return multiple
candidates when evidence conflicts or the question is under-specified.

### 5. Apply filters as hard constraints

Apply every stated year, project, batch, file-type, version, permission and
directory constraint after candidate generation and before selecting the
answer. The search stage accepts `--filter key=value`; the result must show each
filter and its outcome. If a filter cannot be checked, mark it `unknown` and
lower confidence. If no candidate satisfies all constraints, return an explicit
empty or partial result with the nearest excluded candidates and the reason each
was excluded. Never widen a filter without saying so.

### 6. Localize to the smallest verifiable span

For every selected claim, locate the smallest span that answers it. Include file
path, file SHA-256, version identifier or inferred version evidence, document
location (PDF physical page and printed page label if available, DOCX heading
and paragraph index, PPTX slide, spreadsheet sheet and cell/range), heading path,
paragraph or row identifier, and the exact excerpt. Include the excerpt's first
sentence and enough surrounding text to disambiguate, without replacing it with
a summary. For figures and tables include figure/table number, caption and
page/slide or sheet/range.

### 7. Reconcile versions and duplicates

Represent version relationships explicitly with `same_content`,
`duplicate_alias`, `revision_of`, `supersedes`, `derived_from` or `conflict`.
Base relationships on hashes, embedded revision/date metadata, administrative
notes and content diffs. If evidence is insufficient use `related/unknown`
rather than asserting chronology. Select the newest or requested version only
when the case asks for it and the evidence supports it. Keep old versions as
traceable evidence.

### 8. Evidence gate before writing

Run the verify stage. A claim is `verified` only when its cited file exists, the
hash matches the inventory, the location is reproducible, and the excerpt is
present in the extracted source. Mark claims `ambiguous`, `partial` or
`unverified` otherwise. Check that every requested sub-question has a result,
including explicit no-result and failure records. Re-open or re-read each
selected source once before finalizing to catch stale offsets.

### 9. Write the result and recovery record

Populate the case's required output contract without deleting required fields.
A stable additive structure (adapt names and nesting to the supplied contract):

```json
{
  "case_id": "<input case id>",
  "status": "complete|partial|no_result|failed",
  "query": {"original": "...", "filters": [], "filter_results": []},
  "inventory": {"roots": [], "files": [], "duplicates": [], "versions": []},
  "results": [{"claim": "...", "answer": "...", "confidence": "high|medium|low",
               "evidence": [{"path": "...", "sha256": "...", "location": {},
                             "heading_path": [], "excerpt": "..."}]}],
  "failures": [{"path": "...", "kind": "unreadable|no_text|no_permission|ambiguous|excluded",
                "detail": "...", "recovery": "..."}],
  "operations": [{"step": "...", "status": "...", "inputs": [], "outputs": [], "timestamp": "..."}],
  "uncertainty": [],
  "artifacts": []
}
```

Keep machine-readable values alongside human-readable summaries. Write an
append-only JSONL operation log with timestamps generated by the execution
environment and include its path. Do not include credentials, hidden test data
or fabricated platform scores.

## Error handling and recovery

- Missing path: record `path_missing`, continue with other roots, and state the exact path checked.
- Permission denied: record `no_permission`; do not retry blindly or claim absence.
- Corrupt/encrypted file: record `unreadable` with the parser error class, continue, and list a human recovery action.
- Scan/no text: record `no_text`; use OCR only when available and log the tool and confidence.
- Duplicate names: distinguish by relative path and hash. Never overwrite one with another.
- Conflicting revisions: return both evidence chains and explain the conflict.
- Empty search: return `no_result` plus query expansions and filtered-out near matches.
- Partial execution or timeout: write the best honest partial result early, mark remaining steps, and make rerun idempotent by reusing existing hashes and logs.

## Minimal invocation example (illustrative only)

Input is the runtime-provided `/input/case.json`; invoke this Skill in the case
workspace. The illustrative output below is not a formal case answer:

```bash
python3 scripts/rfs.py run --case /input/case.json --work /app/work --output /app/output
```

```json
{"case_id":"case-example-123","status":"partial","results":[{"claim":"buffer recipe location","answer":"Located in Methods > Buffer preparation","evidence":[{"path":"docs/protocol_v2.pdf","location":{"page":7},"excerpt":"..."}]}],"uncertainty":["printed page label unavailable"]}
```

## Self-check

Before finishing, verify that every output-contract field exists, `case_id` is
the real case identifier, all cited paths are inside authorized inputs, every
cited hash matches a current file, every excerpt is exact source text, filters
are reported, failures are visible, and any requested preview is a real readable
file. `scripts/rfs.py verify` reports the machine-checkable subset.
