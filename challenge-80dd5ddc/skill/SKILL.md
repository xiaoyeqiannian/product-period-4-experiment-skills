---
name: research-knowledge-base-qa
version: 2.2.0
description: Inventory real research libraries and answer questions with file/version/paragraph/line citations, duplicate detection, explicit uncertainty, and reproducible recovery records.
---

# Research knowledge-base QA

Use when a case asks about one or more local research files, aliases, versions, metadata, recovery, or an index handle. Never infer a scientific answer from names or domain labels.

## Required runtime procedure

1. Read `/input/case.json` and `/input/task.md`. Preserve the exact `case_id`, every `output_contract` field, questions, declared material roots, and requested operations. Do not overwrite input materials or access private/external sources.
2. Immediately run the bundled collector, substituting the actual case/material paths. Work under `/app/work`; write final artifacts under `/app/output`:

   ```sh
   python3 /skills/weekly-skill/scripts/qa_collect.py --case /input/case.json --materials /input/materials --output /app/output
   ```

   Resolve the materials path from the case/input layout rather than assuming the illustrative path exists. Python 3 is required; PDF extraction and preview rendering use installed `pdftotext` and `pdftoppm`. No install or network is otherwise needed.
3. Inspect `result.json`, `inventory.csv`, `report.pdf`, and `inventory.png`. Verify exit code, source paths, SHA-256 values, and excerpts against the actual files. The collector recursively inventories files, hashes exact bytes, groups identical copies, separates different versions, extracts text, ranks passages independently for every question, detects explicit supersession/conflicts, and emits untruncated verbatim claim evidence. When `answers` or `question_results` is requested, each item has its own `question_id`, `answer`, `uncertainty`, and `evidence_ids`; global evidence IDs remain unique. One missing answer does not borrow evidence from another question. Text coordinates include paragraph and line numbers; PDF coordinates additionally include the page. The PDF wraps the full response and evidence across pages; the PNG renders its first page, with a file-size/readability chart as fallback.
4. Explain the result to the user in `result.json`. Every material sentence in `answer` must carry `[E#]` tied to a complete verbatim excerpt, path, hash/version and page/paragraph/line coordinate. Review each per-question result, not merely the aggregate. Do not truncate an evidence excerpt while retaining the omitted text in the answer. If several sources retain incompatible values without authoritative supersession, report all of them as `conflicting`, not a guessed consensus. If evidence is absent or unreadable, say what is missing and how to recover.
5. Execute each explicitly requested recovery/index operation from the case workorder only within the authorized paths. For every request record its identifier, target, before/after hashes or addresses, result, and verification in `operations` and `change_records`; if an alias or index handle is supplied, resolve and validate it rather than inventing a path. Never treat the collector's read-only inventory as completion of a requested mutation. Record skipped, ambiguous, unauthorized or failed operations in `failures`, explain recovery, and use `partial` unless every required operation and response is complete. Preserve source backups when the workorder requests repair.
6. Preserve all requested contract fields, `sources`, `change_records`, `uncertainty`, `reproducibility`, and honest `status` (`complete`, `partial`, or `failed`). Extend rather than delete collector records when doing additional case-specific analysis. Keep all response artifacts below `/app/output`; intermediary work belongs below `/app/work`. PDF and PNG previews accompany the editable output so the run is inspectable.

## Input and output

Input: the supplied case JSON, task instructions and actual local materials. Output: `/app/output/result.json`, editable `inventory.csv`/`report.html`, real `report.pdf` and `inventory.png` previews. Inventory covers type, relative path, byte size, permissions, SHA-256, source and read status; version groups retain duplicates separately from content changes. No claim of success is allowed without the output that confirms it.

## Failure and uncertainty

Continue across individual failures. Distinguish `supported`, `conflicting`, `insufficient`, unreadable files, permission limits, missing directories, no-text-layer documents, and requested-operation failure. Record each affected path and a bounded recovery step in `failures`; do not fabricate OCR, contents, hashes, writes or benchmark scores. Different hashes mean different versions until explicit notes establish a relationship. Duplicate hashes are never counted as independent corroboration.

## Minimal invocation example

Illustrative input only: `{"case_id":"DEMO-1","question":"Which revision reports the value?","materials_root":"materials","output_contract":["status","answer","evidence"]}`. Run `python3 scripts/qa_collect.py --case case.json --materials materials --output output`. Illustrative output (not an official answer): `{"case_id":"DEMO-1","status":"complete","answer":"Revision 2 reports 3.2 units [E1].","evidence":[{"id":"E1","path":"report-v2.md","location":"paragraph 1","sha256":"…"}]}`.

## Boundaries and maintenance

Only standard-library Python plus optional `pdftotext` is used. The lexical passage ranker is a deterministic first pass, not semantic proof; the Agent must review it for domain meaning. This skill does not replace OCR, proprietary-format converters, permissions, or human adjudication of conflicting experiments. Test changes on unrelated supported, conflict, missing-evidence and unreadable-file cases; compare byte-stable reruns and verify every citation before delivery.
