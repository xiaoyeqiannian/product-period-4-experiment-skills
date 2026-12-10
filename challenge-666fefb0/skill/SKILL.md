---
name: evidence-literature-organizer
description: Organize a supplied research-material directory using only observable file content and metadata. Produce a deterministic, idempotent manifest with classification, normalized metadata, duplicate/version relations, and an auditable change log. Use when the task asks to classify, rename, deduplicate, or batch-organize literature files.
---

# Evidence Literature Organizer

Run `python3 scripts/organize.py --input <directory> --output <directory> [--apply]`.
The default is a dry run. `--apply` copies files into deterministic folders and never deletes or overwrites the source. Re-running against the same input and output is idempotent.

The script reads actual files. It extracts conservative metadata from the filename and, when available, the first pages of PDFs using installed `pdftotext`: `title`, `authors`, `year`, `doi`, `journal`. Missing fields remain `null`/`[]` and are listed in `uncertainties`; nothing is fabricated. It computes SHA-256 for every file and detects exact duplicates.

Version relations use a two-level key: DOI first, then normalized `title + authors + year`. Members of one work are typed as `retained_version`, `preprint_of`, `supplement_of`, or `alternate_version`, with an explicit `retained_path` and an `evidence` list. Distinct works are never merged. Without a DOI, the fallback key is only treated as a verified work identity when **both** `authors` and `year` are present (at least two stable fields); otherwise the grouping is not asserted: the files stay independent nodes and are listed in `ambiguous_versions` with `reason: insufficient_stable_identifiers` (previously `title_only_no_author_or_year` for the both-empty case).

Classification uses explicit evidence. Files are assigned to `literature/<type>/<year>/`, where type is `journal`, `preprint`, `thesis`, `conference`, `supplement`, `dataset`, `scan`, or `other`. The manifest stores the evidence strings, tags and confidence. No inferred DOI, author, year, or scientific claim is fabricated.

The result includes `case_id` from `/input/case.json` when present, otherwise a stable hash of the input path for rehearsal. It contains `materials`, `duplicates`, `versions`, `ambiguous_versions`, `operations`, `conflicts`, `failures`, `uncertainties`, `recovery`, `summary` and `status`. A partial run is explicitly marked `partial`.

## Recovery and conflict handling

Copies are atomic (write to `*.part`, then `os.replace`). If a destination already has the same SHA-256 the operation is recorded as `already_present`. If a destination exists with different content — including same-name/different-source files that map to one path — the file is written to a deterministic `<stem>__<sha8><suffix>` name and the event is recorded in `conflicts`; the input is never overwritten or dropped. Unreadable/permission-denied files produce a material record with `sha256: null`, an `unreadable` uncertainty, and a `failures` entry, and force `status: partial`. Source files are never removed. Re-running with `--apply` (or `--resume`, an alias) is idempotent and safe to resume.

## Self-check

`python3 tests/verify_fixtures.py` runs an offline falsification suite over generated fixtures (same-name conflict, permission failure, preprint/formal/supplement DOI relations, title/author/year fallback, title-only false-merge guard, re-run idempotence) and exits non-zero on any failure.

## Minimal example

`python3 scripts/organize.py --input /input/materials --output /app/output --apply`

The output is an example invocation only. Official cases are supplied by the evaluator.
