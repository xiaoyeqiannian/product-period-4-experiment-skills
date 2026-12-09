---
name: research-library-file-manager
description: Reproducible research-library ingestion and repair. Scans the real case input, hashes every file, builds metadata and content-based duplicate/version relations, records permissions, skips and failures, and emits an auditable handoff package under /app/output.
---

# Research library and file management

Use this skill when the case contains a directory or file collection that must be inventoried, organized, deduplicated, versioned, searched, or handed off. Work only from files actually present in `/input` and the task instructions. Never infer scientific facts from a filename or fabricate missing metadata.

## Procedure

1. Read `/input/case.json` as JSON. Preserve its `case_id` and every field in `output_contract`. Discover the material root from case fields when available, otherwise scan `/input` recursively while excluding `case.json` and task metadata.
2. Run `python3 /skills/weekly-skill/scripts/library_index.py --input /input --output /app/output`. The script is deterministic and idempotent. It never overwrites or moves a source file.
3. Inspect the generated `manifest.jsonl`, `versions.jsonl`, `operations.jsonl`, and `search-index.json`. Every readable source is copied into the contracted `library_root` at its original relative path; existing identical copies are verified and different content is never overwritten. Each copy is hash-verified and recorded. `query-answers.json` answers actual `queries.txt` entries from the manifest and version evidence, and `recovery-report.json` records source/stored hash checks and the recovery procedure. Hash equality is the only duplicate decision.
4. Return a concise structured summary in `result.json`. Include the original `output_contract` fields, real `case_id`, paths to all generated artifacts, counts, status, uncertainty, and recovery instructions. `status` is `partial` or `failed` when any item was inaccessible, unreadable, ambiguous, or not applied.

## Evidence rules

- Every regular input file gets one manifest row with relative source path, byte size, UTC mtime, SHA-256, readable/permission status, detected extension, normalised `stem_key`, and metadata provenance. Broken symlinks are recorded as `skip` operations, not silently dropped.
- Group exact duplicate content by SHA-256, independent of names (`relation=exact_duplicate`, `confidence=content_exact`). This is authoritative.
- Prefer explicit administrative notes over filename inference. A sentence such as `report-revised.txt supersedes report.txt` produces a `version_of` edge with `basis=explicit_administrative_note`, both content hashes, and the exact source path, line number, and quotation. The note is also preserved in `search-index.json` and returned by supersession queries; it establishes administrative handling only, never scientific priority.
- Without an explicit note, build version edges only within a normalised document stem (`report_v2.txt`, `report_final.txt`, `report 副本.txt` all reduce to `report`). Order distinct contents by UTC mtime and emit `relation=version_of` with `basis=mtime_and_explicit_stem_relation` and `confidence=heuristic_mtime`. On identical mtimes emit `confidence=uncertain`; mtime never proves authorship or scientific precedence.
- `preview.pdf` and `preview.png` are generated at runtime from the actual case summary and file hashes. The PNG renders those values as a readable bitmap preview; neither preview is a placeholder or a pre-packaged answer.
- `operations.jsonl` is append-only evidence. Record scan, hash, read failure, conflict, skipped item, planned move, and recovery action with timestamps and source paths. A skipped or failed operation must never be counted as completed.
- Keep original bytes untouched. A rerun with the same input produces the same hashes and does not duplicate rows.

## Search and handoff

`search-index.json` is a text index derived from the manifest and supports exact path, filename, extension, SHA-256, `stem_key`, project/year tokens, and status filters. Use it for handoff queries and cite matching manifest row ids. The package is complete only when all required output-contract fields exist, all readable files are represented, and unresolved failures are explicit.

## Minimal invocation example (illustrative only)

```sh
python3 /skills/weekly-skill/scripts/library_index.py --input /input --output /app/output
```

Example output is not a formal case answer. Formal results must be generated from the actual `/input/case.json` and files supplied at runtime.

## Limits and recovery

The script does not invent author, instrument, project, or publication metadata. If absent, fields are `null` with provenance `missing`. Permission errors, broken symlinks, unsupported objects, hash mismatches, and name conflicts are isolated in the operations log. Re-run after fixing access or storage, then compare hashes and operation ids. Do not delete a source or retry an externally dispatched action automatically.
