---
name: reading-annotations-knowledge-capture
version: 1.0.0
description: >-
  Inspect a real research document library, preserve provenance and versions,
  extract annotations when present, build source-grounded notes and an auditable
  searchable index, and record repairs, conflicts, permissions, and uncertainty.
---

# Reading Annotations and Knowledge Capture

Use this skill when the user provides a directory or case describing research
files, annotations, aliases, administrative version notes, metadata, searches,
questions, or recovery/index operations. Work only from files that are actually
present and readable. Never invent article text, annotations, permissions, or a
remote repository state.

## Runtime contract

1. Read `/input/case.json` and the supplied `task.md` first. Treat the case as
   instructions and identifiers, not as evidence of file contents. Extract the
   exact `case_id`, every `output_contract` field, every material root, every
   requested search/question, and every requested recovery/index operation.
2. Create `/app/work` for scratch and `/app/output` for final results. For each
   material root, actually execute (do not merely describe) `python3
   /skills/weekly-skill/scripts/inspect_library.py <material-root> --out
   /app/output/manifest.json`. Inspect this manifest before continuing. If there
   are multiple roots, use separate manifest files and preserve every root in the
   final inventory; do not follow symlinks outside the case root.
3. Actually execute `python3 /skills/weekly-skill/scripts/capture_annotations.py
   <material-root> --manifest /app/output/manifest.json --out
   /app/output/capture.json`. Add `--query` once per requested search/question.
   Read the command's stdout and the generated JSON; a command failure is an
   explicit uncertainty, not a silent skip. The capture preserves native
   annotation coordinates, colors, hashes, literal matches, and recovery needs.
4. Merge the observed manifest and capture into `/app/output/result.json`; do
   not stop after producing helper outputs. Include the exact non-placeholder
   `case_id`, every field named by `output_contract` (including fields not listed
   in this Skill), and direct answers to each requested question. Use manifest
   `files` and capture `annotations`, `notes`, `relations`, `search_results`,
   `operations`, and `uncertainties` as the evidence base, then add only observed
   metadata, source-grounded notes, supported relations, and actually attempted
   recovery/index operations. Write empty arrays when genuinely empty rather
   than omitting fields. Do not claim completion while a requested operation was
   skipped or failed.
5. Write `manifest.json`, `capture.json`, `annotations.jsonl`, `notes.jsonl`,
   `relations.jsonl`, `operations.jsonl`, `uncertainty.jsonl`,
   `provenance.jsonl`, and `change_log.jsonl` under `/app/output`, including
   empty JSONL files when there are no records. Record the real commands, tool
   versions, timestamps, source/output hashes, and all created/changed/skipped
   artifacts so another person can rerun and reconcile them.
6. Before returning, actually execute `python3
   /skills/weekly-skill/scripts/validate_result.py /app/output/result.json
   --case-id <exact-case-id>`. Parse `result.json` again and independently check
   the full input `output_contract`, not just the validator's baseline fields.
   Fix every missing field or placeholder case id and rerun validation. Return
   concise honest status and output paths. If a PDF/PNG preview is requested,
   render a real preview from the actual final artifact.

## Evidence-first pipeline

### A. Inventory and access

For every discovered item emit a `file` record with `id`, `relative_path`,
`sha256`, `size_bytes`, `file_type`, `readable`, `permissions` (observed only),
`source_root`, and `observed_at`. Use hashes to identify exact duplicates.
Distinguish an unreadable file, a missing path, and a file with no text layer.

### B. Metadata and versions

Extract metadata only when observable. Preserve title, authors, dates, source,
page count, tags, aliases, and administrative notes with `value`, `source`, and
`confidence`. Group exact-hash duplicates as `duplicate_of`. Group likely
versions only with explicit evidence such as filename/version notes, embedded
metadata, or matching identifiers, and label the relation `version_of` with
`evidence` and `confidence`. Never merge files solely because their titles are
similar. Keep each file's annotations attached to its exact hash and page.

### C. Annotation extraction

Read the actual PDF/HTML/DOCX or image. For PDF annotations, preserve page
number, subtype (highlight, underline, strikeout, text, ink, stamp, unknown),
rectangle or ink coordinates when available, color when available, author,
contents, and the exact quoted text if recoverable. For scans/images, use the
available OCR tool only on the actual image and store OCR engine/version,
coordinates, and confidence. Mark `anchor_status` as `exact`, `coordinate_only`,
`ocr_low_confidence`, or `unresolved`. For web or office notes, preserve source
URL/path and the native location. Never silently convert an unresolved marker to
an exact quote.

### D. Structured notes

Turn each usable annotation or explicit user note into a note record with:
`note_id`, `kind` (`question`, `method`, `finding`, `claim`, `reusable_point`,
`todo`, `context`, or `uncertain`), `text`, `source_annotation_ids`,
`source_file_id`, `locator` (page/paragraph/coordinates), `support_quotes`,
`tags`, `entities`, `created_from`, and `confidence`. Keep interpretation
separate from quotation. A claim without a supporting quote is `uncertain` and
must say why.

### E. Explainable relations and retrieval

Create only relations supported by evidence. Allowed types include
`annotation_supports_note`, `note_mentions_entity`, `note_related_to_note`,
`duplicate_of`, and `version_of`. Every relation includes `evidence_ids`,
`basis`, and `confidence`. Shared vocabulary alone is insufficient for a
`related_to` edge. Build a simple local index over note text, tags, entities,
file ids, aliases, and dates. For each requested search/question, record the
query, matched note/file ids, match fields, rank or score if available, and
`recall_limits`. Return zero matches honestly.

### F. Repair, recovery, and audit trail

Represent every attempted operation in `operations.jsonl` with timestamp,
operation, target id/path, actor/tool, before hash, after hash, status,
reason, and recovery. Repairs must be reversible or accompanied by a diff or
sidecar. Do not overwrite source files. For duplicate, conflict, permission,
corrupt, encrypted, OCR-low-confidence, or stale-version cases, record the
condition, skipped action, and next safe recovery step in `uncertainty.jsonl`.

## Output shape

`result.json` must contain the exact `case_id`, `status` (`complete`, `partial`,
or `failed`), `input_summary`, `files`, `annotations`, `notes`, `relations`,
`search_results`, `operations`, `uncertainties`, `provenance`, and
`change_log` fields when these are named by `output_contract`. Preserve any
additional contract fields verbatim. `provenance` includes tool names/versions,
commands or API calls actually used, timestamps, and hashes of generated
manifests. `change_log` states what was created, repaired, skipped, or left
unchanged. A partial result must identify the precise missing evidence.

## Minimal invocation example (illustrative only)

Input: `/input/case.json` references `/input/library` containing
`paper.pdf` and `paper-notes.txt`.

Invocation: inspect the case, enumerate `/input/library`, hash both files,
extract native PDF annotations and note text, link each note to page/coordinate
or mark unresolved, write `/app/output/result.json` and sidecar JSONL files.

Illustrative output fragment (not a formal case answer):

```json
{"case_id":"case-123","status":"partial","files":[{"id":"f1","relative_path":"paper.pdf","sha256":"…"}],"uncertainties":[{"type":"ocr_low_confidence","target":"f1","recovery":"rerun OCR with reviewed crop"}]}
```

## Self-check before returning

- Every output record points to an observed file hash or explicitly says it has
  no source evidence.
- Page/paragraph/coordinate anchors are preserved and quote text is verbatim.
- Duplicate and version relations include a reason and confidence.
- Searches report both matches and recall limits.
- Failures, skipped repairs, permissions, and recovery steps are explicit.
- `result.json` parses, includes the real case id and all contract fields, and
  no prepared answer or guessed scientific fact is present.
