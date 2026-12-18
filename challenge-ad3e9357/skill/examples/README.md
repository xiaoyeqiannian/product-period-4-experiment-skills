# Minimal invocation example (illustrative only)

These files demonstrate the Skill interface end to end. They are **examples**,
not formal challenge cases and not case answers. `minimal_output.json` is the
actual output of running the pipeline on `minimal_input.json`; it is regenerated
by `scripts/selftest.py` and must stay in sync.

Run the pipeline on the example:

```bash
cd <skill-root>
python3 scripts/run_pipeline.py \
    --input examples/minimal_input.json \
    --output /tmp/patent-skill-example/result.json \
    --csv /tmp/patent-skill-example/evidence_matrix.csv \
    --preview-dir /tmp/patent-skill-example/run/output \
    --measured-at 2026-01-15T00:00:00Z
```

What the example demonstrates:

1. A publication number and an application number are normalized separately and
   the raw strings are preserved (`identifiers`).
2. Two records sharing `US 62/123,456` form one `simple_family`; the third record
   has the same keywords but a different priority, so it is not merged and its
   unique priority keeps its family scope `unknown` (`family_rules.md` rules 1
   and 3).
3. The paywalled record becomes `permission_denied`: it is not fetched, not
   displayed and its legal status is not asserted as fact.
4. The official-register observation on candidate C0001 has
   `can_assert_as_fact: true`; the aggregator observation on C0004 has
   `legal_status.evidence_tier: secondary_unverified`.
5. `output_contract` fields are preserved in the result, and real PDF/PNG
   previews are rendered under `run/output/`.

The example uses fabricated `.invalid` hosts and a `SYNTHETIC-DEMO-0001` case id
on purpose, so it can never be mistaken for a formal case result.

## Fax / paper fixture (`fax_case.json`)

`fax_case.json` is a second synthetic fixture that exercises the actual-file
reading behavior (`references/pdf_fax_extraction.md`) without shipping a real
fax or paper:

1. A `publication_number` that reproduces a WO merged-OCR boundary
   (`WO 2020/123456PCT/US2020`) is flagged `possible_merged_ocr_boundary` and its
   raw `boundary_context` is retained instead of being silently cleaned; the
   clean number `WO 2020/123456 A1` is not flagged.
2. A granted US patent with a `grant_number` keeps a `grant` kind.
3. A scientific comparison paper with a DOI is classified `technical_literature`
   and never merged into a patent family.
4. No official-register observation is supplied, so `legal_status` stays
   `unknown` and is never asserted as fact.

Run it with the same pipeline command, substituting
`--input examples/fax_case.json`.

## Actual-file ingestion (`scripts/ingest_files.py`)

`fax_case.json` carries an inline `candidates` list plus a `files` list. The
real-*file* path — opening actual PDF bytes, not the inline list — is exercised
by `scripts/ingest_files.py` and the `selftest.py`:
`test_file_ingest_facsimile_and_paper` writes a real text-layer facsimile PDF
(with a glued `WO 2020/123456PCT/US2020` number) and a real paper PDF (with a
DOI), then runs `ingest()` and the pipeline and asserts: two file records are
produced, the glued WO number is flagged `possible_merged_ocr_boundary`, the
paper is classified `technical_literature` with its DOI locator, and every file
carries byte-size + extraction-engine provenance. An image-only fax with no OCR
tool available is reported honestly (`unreadable` + uncertainty), never guessed.

Manual replay of the executable read:

```bash
python3 scripts/ingest_files.py \
    --input examples/fax_case.json --files-root /tmp/fax-root \
    --work /tmp/fax-work --out /tmp/fax-work/ingested_case.json
```
