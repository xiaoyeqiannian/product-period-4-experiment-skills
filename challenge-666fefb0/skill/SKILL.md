---
name: evidence-literature-organizer
description: Organize a supplied research-material directory using only observable file content and metadata. Produce a deterministic, idempotent manifest with classification, normalized metadata, duplicate/version relations, and an auditable change log. Use when the task asks to classify, rename, deduplicate, or batch-organize literature files.
---

# Evidence Literature Organizer

For a delivery task, execute the following workflow rather than only describing a plan. Work under `/app/work`, place final results and editable artifacts under `/app/output`, and read `/input/case.json` plus the supplied task instructions before processing. Discover the actual materials from the case/task paths; do not assume `/input/materials` exists.

1. Locate this Skill's installed directory and assign it to `SKILL_DIR` (normally `/skills/weekly-skill`).
2. Run `python3 "$SKILL_DIR/scripts/organize.py" --input <actual-material-directory> --output /app/output --case /input/case.json --apply`. The `--apply` flag is mandatory for final delivery: a dry run is only a preview.
3. Read `/app/output/result.json`. Confirm that `case_id` matches the supplied case, every input has a material and operation record, destinations exist with their recorded hashes, and each original `output_contract` field remains present. Then inspect the full case instructions and populate every contract field according to its meaning; merely preserving the field name with `null` is not a completed workorder. Keep the organizer's existing fields and add only evidence-derived values. Honest missing metadata may stay unresolved, but each requested operation or deliverable must either be completed or have an explicit failure and recovery record.
4. Complete the case-specific workorder before delivery, using the actual files rather than filename assumptions:
   - Put administrative version statements in structured records with `source_path`, an exact supporting excerpt, implicated materials when identifiable, and uncertainty. Do not turn an administrative assertion into a verified publisher fact.
   - Record aliases and restored/recovered links as old/new or source/destination mappings with evidence and hashes. Perform requested filesystem changes instead of only listing them; preserve conflicting targets and source bytes.
   - Answer every requested literal search and question with the original query, a grounded answer or explicit unresolved result, and evidence links to source paths plus matching excerpts. Use `scripts/search.py` for literal searches; inspect the full supplied content when excerpt-only evidence is insufficient.
   - Make the recovery index independently actionable: for every material include its source, actual destination, SHA-256, action, and rollback instruction; verify copied bytes before claiming recovery.
   - Keep all generated lists and indexes under `/app/output`, and make their paths discoverable from `result.json`. If a workorder item remains undone, set `status: partial`, name that item in `failures`, and state how to resume; do not report `complete`.
5. Render any editable Office, slide, or diagram deliverables you add to real PDF and PNG previews using the supplied rendering tools. Inspect the previews and keep them under `/app/output`. Do not claim a preview or conversion succeeded without checking the file.

## Method

The script computes SHA-256 for every file and detects exact duplicates. It extracts conservative metadata from the filename and the first two pages of PDFs using `pdftotext`: `title`, `authors`, `year`, `doi`, `journal`. Text, Markdown, and CSV are read directly. Missing fields remain `null`/`[]` and appear in `uncertainties`; unsupported, empty, encrypted, damaged, or unparseable content is not treated as verified metadata.

Byte-identical copies appear only in `duplicates`, never as version differences. Version relations use DOI first, then normalized `title + authors + year`. Members are typed `retained_version`, `preprint_of`, `supplement_of`, or `alternate_version`, with a retained path and evidence. Without DOI, both authors and year are required; otherwise files remain independent and appear in `ambiguous_versions` with `reason: insufficient_stable_identifiers`.

Files go to `literature/<type>/<year>/`, where type is `journal`, `preprint`, `thesis`, `conference`, `supplement`, `dataset`, `scan`, or `other`. Classification evidence, confidence, and extracted title-word tags are recorded. Journal is never the default for unknown material.

The output includes `materials`, `duplicates`, `versions`, `ambiguous_versions`, `operations`, `conflicts`, `failures`, `uncertainties`, `sources`, `uncertainty`, `recovery`, `summary`, `manifest.csv`, and `operations.jsonl`. The CSV maps every source to its permissions, destination, action, hash, and rollback instruction. `search_index.json` contains each file's metadata and bounded text excerpt; `search_results.json` answers string queries in `case.json` under `search_queries`, `queries`, or `searches`. Run `python3 "$SKILL_DIR/scripts/search.py" --output /app/output --query "<literal terms>" --save` for additional case-insensitive evidence-linked searches; an unmatched query returns an empty list. PDF inputs receive a first-page PNG under `previews/`, checked for a recorded hash. Fields named by the case's `output_contract` are retained even if their honest value is unresolved.

## Recovery and conflicts

Copies are atomic and never delete or overwrite sources. An identical destination records `already_present`; different content at a destination is preserved under a deterministic `<stem>__<sha8><suffix>` name and recorded in `conflicts`. Unreadable files receive material and failure records and force `status: partial`. Re-run with `--apply` (or `--resume`) to resume idempotently. The default without `--apply` is dry-run and is not a completed organization.

## Self-check

Run `python3 "$SKILL_DIR/tests/verify_fixtures.py"`. It checks same-name conflicts, permission failure, DOI and fallback version relations, missing-identifier negative controls, source preservation, repeat-run idempotence, and atomic-copy interruption. These synthetic checks do not replace inspecting actual case results.

## Minimal example (illustrative invocation, not an official result)

`python3 "$SKILL_DIR/scripts/organize.py" --input /input/materials --output /app/output --case /input/case.json --apply`

Dependencies: Python 3 standard library; PDF text extraction and first-page PNG rendering use the supplied Poppler tools `pdftotext` and `pdftoppm`. Offline searches require no additional package. Limits: heuristic metadata and title-word tags are conservative; natural-language question answering is not automatic, and scanned PDFs without a text layer require OCR by the agent and an explicit uncertainty, not fabricated fields. Maintenance consists of updating `scripts/organize.py`, this method description, and the fixture suite together.
