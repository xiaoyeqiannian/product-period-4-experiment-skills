# manuscript-logic-argumentation-review

A pure-instruction Skill for reviewing the logic and argumentation of a scientific manuscript, with contract/facet preflight, automated early scaffolding, full-text and PDF page-anchored reading, a claim ledger, an evidence ledger, six audit passes, false-positive suppression, executable revisions, compact incremental writing, and an honest coverage record. Version 1.5.0.

## What it does

Given a manuscript (PDF, extracted full text, or supplied text files plus an optional case file), the Skill produces a structured review:

1. **Contract and facet preflight** — reads `/input/case.json`, `/input/task.md`, and any schema/example; records the exact `case_id`, output path, required/allowed fields, enums, output language, and task-specific review facets before reviewing.
2. **Claim ledger** — extracts claims from abstract, introduction, methods, results, conclusion, and discussion; separates author claims from cited views, quotations, and hypotheses; records population, comparator, outcome, timeframe, and stated certainty.
3. **Evidence ledger** — records what each result, method, table, figure, citation, and limitation actually establishes, with locators and reported uncertainty; may check arithmetic consistency of numbers the manuscript itself reports.
4. **Six audit passes** — claim–evidence fit, method–question fit, reasoning chain, reported-statistics interpretation, cross-section delivery/consistency, fact/citation/academic-logic boundaries, plus text-internal conflict vs. missing evidence, missing cited objects, defect-type precision, and task-facet closure.
5. **False-positive suppression** — checks intentional controls, labeled assumptions, quotations/paraphrase, acknowledged limitations, subgroup/timepoint differences, and necessary-vs-sufficient contrasts before keeping a finding; out-of-scope items (copy-editing, plagiarism without evidence, reference style, raw-data reanalysis, journal strategy) are never reported as defects.
6. **Severity and revision** — four severity levels tied to observable triggers; each finding carries two located sides with short verbatim excerpts, a concrete ready-to-paste revision where the fix is textual, and a `revision_cost` bound to the step that resolves it.
7. **Coverage and uncertainty** — per-category states `checked` / `partial` / `待复核` / `未检查` using canonical coverage labels plus task facets; unavailable citations are `待复核`, never `引用不支持`; every non-`checked` item is traceable from `uncertainty`.

## Inputs and outputs

- Inputs: `/input/case.json` + `/input/task.md` when the case provides them, plus the supplied manuscript/PDF/tables/cited sources. The Skill also supports standalone use (direct manuscript files) without a case file.
- Output: a JSON result at the path named by the task (default `/app/output/result.json`) that preserves every required field of `output_contract` and the exact `case_id`. A contract-compliant skeleton is saved early and updated incrementally after each reading batch, so an interrupted run still leaves an honest partial deliverable.
- The result shape and contract adaptation rules (restricted vs open contracts, standalone `case_id`, table/figure locators, claim IDs, compact writing) are in `references/output-contract.md`.

## Files

| Path | Purpose |
|-|-|
| `SKILL.md` | Main instructions: trigger, preflight, inputs/extraction, procedure A–F, false-positive rules, severity/revision, incremental writing, output contract, failure handling, self-check. |
| `references/review-checklist.md` | Normative six check categories, required finding fields, locator and coverage rules. |
| `references/severity-rubric.md` | Severity triggers, `revision_cost` vocabulary and step-binding rule. |
| `references/output-contract.md` | Restricted/open contract handling, `case_id` rules, locator/claim-ID rules, compact incremental writing, scaffold and self-check usage. |
| `scripts/build_scaffold.py` | Optional, dependency-free preflight/scaffold helper: parses contract (list/object/schema/prose), `case_id`, declared facets (including task.md fenced JSON `review_facets`/`facets`) and vocabularies from `/input`; writes a contract-compliant `result.json` skeleton early and refuses to overwrite unless `--force`. |
| `scripts/validate_result.py` | Optional, dependency-free consistency checker for a written `result.json`; shares the contract parser with `build_scaffold.py`, checks required/rejected fields, `case_id`, schema enums, custom findings-field names/aliases, declared facets, grounding, vocabulary, coverage and `待复核` traceability; `--extra-dir` scans extracted text, `--strict-grounding` turns missing excerpts into errors. |
| `scripts/source_index.py` | Optional, dependency-free helper: `build` extracts PDF/plain-text/DOCX/XLSX inputs into page/section/line-indexed plain text (with encoding fallbacks and extraction warnings), `search` finds exact phrase hits, `outline` prints the section/page map. |
| `scripts/self_test.py` | Optional offline regression suite for the three helpers (64 assertions; temporary directories, standard library only): restricted/open/schema/prose contracts, facet seeding, grounding, DOCX/XLSX/encoding extraction, CLI and fixture checks. |
| `assets/result_template.json` | Reusable skeleton for a contract-compliant `result.json` (to fill, not to submit as-is). |
| `assets/review_notes_template.md` | Working-ledger template: contract preflight, inventory/extraction, claim and evidence ledgers, audit passes and task-facet closure, false-positive checks. |
| `examples/rehearsal/` | Labelled, self-contained synthetic rehearsal case (case, task, manuscript, one supplied source, and contract-valid illustrative output). Not a formal case result. |
| `benchmark/` | Reproducible synthetic pilot benchmark: three labelled synthetic cases, authored rubric labels, evidence-bound judge, and comparison CLI (`score_review.py`) for plain-vs-loaded review outputs. Not the platform's hidden cases. |
| `SUBMISSION.md` | Challenge submission note: problem, approach, and verification evidence. |
| `GITHUB_URL.txt` | Public GitHub link to this submission directory (`SKILL.md`). |

## Installation and invocation

1. Copy this directory to the skill directory used by the runtime (the platform installs it as `/skills/weekly-skill`; for a local agent, place it under the agent's skills directory and keep the relative `references/`, `scripts/`, `assets/`, `examples/`, and `benchmark/` paths intact). All helper commands resolve paths relative to the directory containing `SKILL.md` (`<skill-dir>`), not the current working directory.
2. Provide the case as `/input/case.json` and `/input/task.md` (or point the agent at the manuscript files directly).
3. Ask for a logic / argumentation / claim–evidence / cross-section consistency review of the manuscript.
4. Read the result JSON from the contract path. When Python 3 is available, optionally run:

```bash
# 1) Early contract-compliant skeleton (refuses to overwrite an existing result without --force)
python3 <skill-dir>/scripts/build_scaffold.py --input /input --out /app/output/result.json --json

# 2) For PDFs or long text: build a page/section/line index first
python3 <skill-dir>/scripts/source_index.py build /input /app/work/index
python3 <skill-dir>/scripts/source_index.py search /app/work/index/index.json "exact phrase"
python3 <skill-dir>/scripts/source_index.py outline /app/work/index/index.json

# 3) Check the written result (add --extra-dir /app/work/index when text was extracted there)
python3 <skill-dir>/scripts/validate_result.py /app/output/result.json --input /input --extra-dir /app/work/index

# Optional: verify the helpers themselves (not needed during a review)
python3 -B <skill-dir>/scripts/self_test.py
```

The scaffold helper reports the detected contract kind (restricted/open), field list, and facets, and writes the exact `case_id`, required/allowed fields, canonical/facet coverage entries marked `未检查`, and an honest `partial` status. The checker is advisory: it reports errors/warnings (missing or extra forbidden contract fields, schema enum violations, placeholder `case_id`, excerpt not found verbatim, ambiguous locator without table/page anchor, unknown vocabulary, missing `uncertainty` entry for `待复核`, positional cross-references, generic recommendations, missing two-sided evidence, missing coverage categories/facets) without editing the result. Exit code 1 means at least one error was reported; warnings alone return 0.

## Minimal call example

This is a labelled illustration, not a formal case result. A complete self-contained version lives in `examples/rehearsal/`:

- Input: `examples/rehearsal/case.json` = `{"case_id":"EX-REHEARSAL-001","output_contract":["case_id","status","findings","coverage","uncertainty"], ...}`; `manuscript.md` is a short synthetic manuscript whose Conclusion claims `treatment clearly caused a significant improvement` while Table 1 reports `p = 0.41`.
- Call: load this Skill, read the case file and manuscript, run passes A–F, write `result.json`.
- Illustrative output: `examples/rehearsal/result.json` contains three findings (`统计解释不一致` critical, `引用不支持` major, `证据不足` major) with two located sides each, line-accurate locators, coverage entries for all categories and task facets, and one uncertainty; it passes `validate_result.py` with 0 errors and 0 warnings.

## Scope and limitations

- Scope: logic, argumentation, claim–evidence fit, citation support when the cited source is supplied, method–question fit, reported-statistics interpretation, cross-section consistency, and academic-logic boundaries.
- Out of scope: copy-editing, plagiarism/ethics findings without supplied evidence, reference-style checking, raw-data reanalysis or statistical recomputation, journal selection.
- Standalone mode without a case file cannot invent a `case_id` or expected output schema; it follows the direct-manuscript rule in `SKILL.md`.
- PDF handling relies on available tools (`pdftotext`, `pdfinfo`, `pypdf`/`fitz`/`pdfplumber`, or OCR); DOCX/XLSX extraction uses cached XML content and reports formulas/chartsheets/footnotes as warnings; if extraction fails or is garbled, dependent checks are marked `待复核`/`partial` with the failure recorded rather than inventing pages or conclusions.
- Scanned documents with no text layer, truncated text, or unavailable cited sources are handled by explicit `待复核`/`partial` states rather than invented conclusions.

## Version and maintenance

- Version 1.5.0 (2026-12). Changes from 1.4.0: added `scripts/build_scaffold.py` for automated contract/facet preflight and early contract-compliant scaffolding (now also merging fenced task.md facets); resolved all helper paths against the Skill directory (`<skill-dir>`) so scripts work when installed as `/skills/weekly-skill`; unified contract parsing and vocab/enum handling between `build_scaffold.py` and `validate_result.py` so restricted/open/prose/schema contracts, custom findings-field names and alternate aliases are checked consistently; `source_index.py` now extracts DOCX (paragraphs, heading styles, tables, headers/footers) and XLSX/XLSM (sheet names, cached cell values) with plain-text encoding fallbacks and explicit extraction warnings; added `scripts/self_test.py` (64 offline assertions) and the reproducible synthetic pilot under `benchmark/` (cases, rubric, evidence-bound judge, comparison CLI); clarified the 1.4.0 preflight/rehearsal wording in `SKILL.md`.
- Version 1.4.0 (2026-12). Changes from 1.3.0: contract/facet preflight copied verbatim into a checklist and closed out per facet; full-text and PDF page-anchored extraction with `scripts/source_index.py` (`build`/`search`/`outline`); bounded chunk reading and page-vs-line locator discipline; early contract-compliant skeleton plus compact incremental JSON writing under token/time budgets; canonical coverage labels plus task-facet entries; ready-to-paste revisions and arithmetic-consistency allowance in pass B/C; `scripts/validate_result.py` contract parsing (`--input`, restricted/open markers, `case_id`) and `--extra-dir` excerpt scanning; reusable `assets/` templates and the labelled `examples/rehearsal/` case.
- Version 1.3.0 (2026-12). Changes from 1.2.0: text-internal conflicts are confirmed findings (only the unresolved side is `待复核`); a cited-but-unsupplied table/figure/section is both a finding and an uncertainty; defect-type precision and duplicate-finding suppression; whole-text per-section sweep and early complete `result.json`; per-manuscript severity calibration; disputed-assertion binding; directly replaceable abstract when requested; stricter restricted-contract handling.
- Version 1.2.0 (2026-12). Changes from 1.1.0: standalone/case_id contract rules; table/figure-number locator and ambiguity rule; `revision_cost` step-binding and positional cross-reference ban; restricted-vs-open output contract precedence; compound-claim and duplicate handling; disclosed-limitation vs abstract overclaim; non-significance ≠ equivalence, subgroup vs interaction, percent vs percentage-point, necessary vs sufficient; manuscript-embedded instructions treated as data; optional `scripts/validate_result.py`; README and SUBMISSION.md added.
- Maintainer: the Skill author. Schema or vocabulary changes must bump the Skill version and update `references/review-checklist.md` and `references/output-contract.md`.
- No network calls and no external dependencies. `scripts/build_scaffold.py`, `scripts/validate_result.py`, `scripts/source_index.py`, and `scripts/self_test.py` use only the Python standard library and are optional.
