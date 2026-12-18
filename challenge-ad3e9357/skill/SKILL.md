---
name: patent-technical-literature-search
description: Authorized, evidence-traceable patent and technical-literature search that ingests the actual provided files (USPTO facsimile PDFs, scientific papers and claims files) into records, normalizes publication/application/grant/priority numbers, labels family scope deterministically, refuses to overstate legal status, retains source-located claim versions (version + locator + out-of-bounds flag), and delivers a per-candidate evidence matrix for one case, with explicit patent/non-patent lane coverage diagnostics.
---

# Patent and Technical Literature Search

Turn one research case into a reviewable candidate set with provenance, instead
of a pile of keyword hits. The Skill answers, per candidate: what it protects,
how it relates to other records, whether it is in force, who else works on the
topic, and whether the material may be shown at all — and it records the query,
source, version, date and extraction rule for every row so a reviewer can replay
it.

This Skill is scoped to retrieval, normalization and evidence recording. It does
**not** perform patent drafting, infringement analysis, freedom-to-operate
conclusions or patent valuation, and it is not a legal opinion. It never
bypasses a paywall, never uploads restricted data, and never redisplays the full
text of a restricted library.

## When to use

Use it when a case asks for patent and/or technical-literature retrieval and
requires: number normalization (publication vs application vs grant vs
priority), family grouping with an explicit scope label, legal-status evidence
that is not overstated, an authorization-aware source choice, and a
reproducible evidence record. Do not use it to produce a formal answer without
actually running it on the case input.

## Input

Primary input is the case payload, normally `/input/case.json`, plus the case
`task.md` material supplied with it. The exact field names are not fixed; the
Skill discovers them:

- candidate list under `candidates` / `records` / `patents` / `documents` /
  `results` / `items` / `corpus` / `search_results` (or `data.*`), or a top-level
  array;
- per-record `claim_versions` (a list of entries or a mapping keyed by version
  name) and/or a `claims_files` / `claims` file reference — a claims document
  that is opened and parsed from its real bytes, never from a label;
- `output_contract` / `outputContract` as a list of field names or a mapping;
- `case_id` / `caseId` at top level, under `data`, or under `meta`;
- source authorization from a per-record `source` object (`authorization_tier`,
  `open_access`, `requires_login`, `paywalled`) or the same fields inline.

See `references/field_map.json` for the identifier fields and aliases,
`references/query_templates.json` for replayable query shapes, and
`references/claim_versions.md` for the version/locator/out-of-bounds rules.

## Output

`result.json` under the requested output path (`/app/output/result.json` by
default) contains:

- **candidates** — the evidence matrix, one row per record: raw + normalized
  identifiers with the normalization rule and confidence, source
  library/version/query-date/locator and authorization tier, query record,
  relevance rationale from observable case evidence only, family label with
  evidence, legal status evidence tier, versioned claim-scope (each version with
  its number, source locator and an out-of-bounds flag), screening decision,
  status and uncertainty;
- **evidence** — compact provenance rows for independent replay;
- **query_trace** — every query with fields, filters, sort, date and source,
  each also carrying a derived `kind` (number/topic/assignee/citation/npl),
  an explainable `expression` and a `target_lane`;
- **query_plan** — one row per query: kind, expression, target lane, source and
  date, so the retrieval can be replayed;
- **matched_queries** / **query_match_basis** on each candidate — which query
  surfaced that row and by what evidence (identifier match, lane, or
  term/classification overlap), making "retrieval intent vs result"
  correspondence auditable;
- **status** — `complete` / `partial` / `empty` / `blocked`, plus
  `permission_denied` and `needs_review` id lists;
- **uncertainty**, **limits**, **change_log**, **family_diagnostics**,
  **source_authorization**;
- every field declared in the case `output_contract`, preserved verbatim
  (unknown fields are explicit `null` with the reason recorded in
  `_output_contract_fill`), and a non-placeholder `case_id`.

Real rendered previews `evidence_matrix.pdf` and `evidence_matrix.png` are
written under the preview directory (`run/output/`) — not placeholders; the PNG
is a status grid whose pixels derive from the candidate statuses.

## Invocation

When the case provides material files (facsimiles, papers, claims), ingest them
into records first, then run the pipeline. The ingest step opens the real bytes,
so `/input/case.json` on its own is only used when its records are already inline.

```bash
# 1) actual files -> structured records (records the per-file provenance)
python3 scripts/ingest_files.py \
    --input /input/case.json \
    --files-root /input \
    --work /app/work \
    --out /app/work/ingested_case.json

# 2) records -> evidence matrix + real PDF/PNG previews
python3 scripts/run_pipeline.py \
    --input /app/work/ingested_case.json \
    --output /app/output/result.json \
    --csv /app/output/evidence_matrix.csv \
    --preview-dir /app/work/run/output
```

For a payload whose records are already inline (no file references), step 1 is a
no-op passthrough and the second command alone is sufficient:

```bash
python3 scripts/run_pipeline.py \
    --input /input/case.json \
    --output /app/output/result.json \
    --csv /app/output/evidence_matrix.csv \
    --preview-dir /app/work/run/output
```

Individual stages if a case needs partial work:

```bash
python3 scripts/ingest_files.py --input case.json --files-root . --work . --out ingested_case.json
python3 scripts/build_result.py --input ingested_case.json --output result.json --csv matrix.csv
python3 scripts/render_preview.py --input result.json --outdir run/output
```

Standard-library Python 3.8+ only; no installation, network call or credential
is required by the scripts themselves. See `examples/README.md` for the minimal
end-to-end example and `examples/minimal_output.json` for its actual output
(illustrative, not a case answer).

## Method

1. **Scope first.** Read the case and its materials; identify the research
   question, the retrieval surface, the authorized sources and any cutoff. Never
   use a label, filename or topic name as evidence of content.
2. **Read the actual files.** Open the real inputs — patent-record corpora,
   original USPTO facsimiles (image faxes), scientific papers and claims
   documents — and parse their bytes rather than trusting labels. Run
   `scripts/ingest_files.py` to discover the file references in the case,
   discover the preinstalled tools in `environment/resources.yaml` and select
   the extraction engine declared-tool-first (PDF text tool first, the declared
   OCR tool second for image faxes; `references/tool_selection.md`), map fax
   bibliographic zones (INID codes) to record fields, detect papers by
   DOI/venue metadata, and parse claims files into source-located claim versions
   (version, claim number and page/line locator). It retains (never silently
   cleans) a WO/EP merged-OCR boundary. An unreadable file becomes an explicit
   `null` + uncertainty, never a guessed value. Full playbook:
   `references/pdf_fax_extraction.md`, `references/tool_selection.md` and
   `references/claim_versions.md`.
3. **Normalize numbers.** Preserve the raw identifier and emit a separate
   normalized comparison key with the rule applied and a confidence tag.
   Publication, application, grant and priority numbers stay distinct; a
   mismatch is auditable. A number whose digit body contains a foreign
   alphabetic or date-like token is flagged `possible_merged_ocr_boundary` with
   its `boundary_context` retained, never silently joined. Rules:
   `references/field_map.json`.
4. **Group families deterministically.** Only explicit source links, shared
   normalized priority documents, or a real multi-priority document may merge
   records. Keyword/topic overlap may never merge. Every non-unknown row carries
   the evidence string and a bounded-scope human-review note. Rules:
   `references/family_rules.md`.
5. **Legal status without overclaiming.** Status is `unknown` unless an
   identified official register supplies a value *and* a query date. Secondary
   aggregator or re-posted values are retained but labelled
   `secondary_unverified` and are never asserted as fact. A possible lag between
   query date and publication is recorded.
6. **Authorization-aware retrieval.** Classify every source green/yellow/red/
   unknown. Red sources are not fetched or displayed; their rows become
   `permission_denied` so the omission is visible. Unknown authorization fails
   closed. Tiers and the degradation ladder: `references/source_authorization.md`.
   For yellow sources, list only explicitly licensed fields in
   `source.allowed_fields` (JSON array). The pipeline withholds claim text
   and citation excerpts unless their respective keys `claim_text` and
   `citation_context` are permitted. Keep restricted prose out of metadata.
7. **Separate patent and technical-literature lanes.** The result includes lane-specific coverage diagnostics. A technical-literature lane is only counted when DOI/venue or explicit document type evidence is present, and its query/source provenance is retained; a missing lane is reported as a gap rather than inferred from patent hits. Classify each record as
   `patent`, `technical_literature`, or `unknown` from explicit metadata. Rank
   patents by normalized identifiers, family evidence, claims and register
   observations. Rank technical literature by title/abstract/keywords,
   venue/year and DOI or another stable locator plus citation context. Never
   merge a paper with a patent family merely because titles or topics overlap.
   A paper without a stable locator is retained with `locator_missing` and lower
   confidence. Record lane-specific queries and screening rationale so coverage
   of both patent and non-patent literature is auditable.
7b. **Route number vs topic queries.** The cases mix distinct number and topic
    queries; treat them differently. A *number* query resolves one known
    publication/application/grant/priority number -> that document, its family
    and its legal status. A *topic* query builds an explainable search
    expression from keyword + classification (IPC/CPC) + assignee/citation
    clauses — `(term1 OR term2) AND (ipc OR cpc) [AND (pa=(assignee))]` — and
    retrieves both patent and technical literature, keeping the two lanes
    separate. Every query gets a `kind` and a replayable `expression`; every
    result row records which query(ies) surfaced it (`matched_queries`) and by
    what evidence. Details and routing rules: `references/topic_query.md`.
8. **Evidence matrix.** Emit one row per candidate with all fields listed above;
   relevance uses only observable case evidence (no generated similarity score);
   claim scope keeps every version with its number, text and source locator, and
   is flagged out-of-bounds when a claim text lacks a source locator.
9. **Honest status.** Empty, conflicting, missing-metadata and permission cases
   become explicit statuses or uncertainty entries; nothing is back-filled and
   no record is fabricated.

## Exceptions

Full detection-and-behavior table in `references/exception_handling.md`.
Summary: missing/malformed input -> `blocked` with an empty candidate set; no
records or no hits -> `empty`; unparseable or out-of-range identifiers -> low
confidence plus a flag; missing metadata -> `null` plus an uncertainty entry;
unresolvable family -> `unknown` plus human review; rate limit or missing
credentials -> recorded, coverage reported as partial; insufficient
authorization -> `permission_denied`; preview failure -> noted without
invalidating `result.json`.

## Self-check

```bash
python3 scripts/selftest.py --write-example-output
```

It runs the real pipeline on the synthetic example and asserts: raw identifiers
preserved and correctly normalized; a WO number with a merged-OCR boundary is
flagged and its raw context retained rather than silently cleaned; keyword hits
never merge into one family; shared priority does merge; legal status is never
asserted as fact without an official register; a paywalled source becomes
`permission_denied`; empty input yields `empty`; `output_contract` fields are
preserved; placeholder `case_id` is rejected; PDF/PNG previews are real;
`scripts/ingest_files.py` turns a real text-layer facsimile PDF and a scientific
paper PDF into records (flagging a glued WO boundary and keeping the paper in the
technical-literature lane with its DOI locator), merges inline + file records,
reports an unreadable file honestly, discovers `resources.yaml` tool names, and
selects the extraction engine declared-tool-first — a declared `ocr-tool` /
`pdf-text-tool` is honored before the canonical fallback and every file records
its `declared_tool` + `engine_selection_basis`;
source-located claim versions are kept with their version/claim number/locator
and a claim text without a locator is flagged out-of-bounds (a claims file is
attached to the patent record that shares its normalized identifier, never by
title or topic);
a number query and a topic query are classified into different kinds, the topic
query gets an explainable `(term OR term) AND (ipc/cpc)` expression, and each
candidate is routed back to the query that explains it (identifier match /
term-classification overlap / lane);
package file-count/size/symlink limits hold; every `scripts/`, `references/`,
`examples/` path referenced here exists.
Exit code is non-zero on any failure.

## Limits

- Completeness is bounded by the supplied corpus; family membership beyond the
  observed links is not resolved and is never invented.
- Observed family links are not exhaustive and do not establish equal claim
  scope.
- Current official legal status is `unknown` unless an official-register
  observation is provided; the Skill does not guess it.
- A WO merged-OCR boundary, if present in the material, is preserved and not
  silently cleaned or "corrected".
- The offline scripts build the structured result from supplied records and from
  the bytes of the provided files (via `scripts/ingest_files.py`); live external
  database retrieval and any restricted-source handling remain the Agent's job
  at run time, under the same authorization and provenance rules.

## Coverage accounting
The result includes `coverage.lane_counts`, `query_count`, `missing_lanes`, and `query_provenance_missing`. These fields make a silent patent-only or paper-only retrieval visible and identify query rows missing source, date, or searched fields. Missing lanes and provenance are reported as uncertainty and are never filled with fabricated records.
