# manuscript-logic-argumentation-review

A pure-instruction Skill for reviewing the logic and argumentation of a scientific manuscript, with a claim ledger, an evidence ledger, six audit passes, false-positive suppression, executable revisions, and an honest coverage record. Version 1.3.0.

## What it does

Given a manuscript (PDF, extracted full text, or supplied text files plus an optional case file), the Skill produces a structured review:

1. **Claim ledger** — extracts claims from abstract, introduction, methods, results, conclusion, and discussion; separates author claims from cited views, quotations, and hypotheses; records population, comparator, outcome, timeframe, and stated certainty.
2. **Evidence ledger** — records what each result, method, table, figure, citation, and limitation actually establishes, with locators and reported uncertainty.
3. **Six audit passes** — claim–evidence fit, method–question fit, reasoning chain, reported-statistics interpretation, cross-section delivery/consistency, and the boundary between factual error, insufficient evidence, logic defect, methodological limitation, reporting inconsistency, and improvement suggestion.
4. **False-positive suppression** — checks intentional controls, labeled assumptions, quotations/paraphrase, acknowledged limitations, subgroup/timepoint differences, and necessary-vs-sufficient contrasts before keeping a finding.
5. **Severity and revision** — four severity levels tied to observable triggers; each finding carries a concrete sentence-level revision and a `revision_cost` bound to the step that resolves it.
6. **Coverage and uncertainty** — per-category states `checked` / `partial` / `待复核` / `未检查`; unavailable citations are `待复核`, never `引用不支持`.

## Inputs and outputs

- Inputs: `/input/case.json` + `/input/task.md` when the case provides them, plus the supplied manuscript/PDF/tables/cited sources. The Skill also supports standalone use (direct manuscript files) without a case file.
- Output: a JSON result at the path named by the task (default `/app/output/result.json`) that preserves every required field of `output_contract` and the exact `case_id`.
- The result shape and contract adaptation rules (restricted vs open contracts, standalone `case_id`, table/figure locators, claim IDs) are in `references/output-contract.md`.

## Files

| Path | Purpose |
|-|-|
| `SKILL.md` | Main instructions: trigger, inputs, procedure A–F, false-positive rules, severity/revision, output contract, failure handling, self-check. |
| `references/review-checklist.md` | Normative six check categories, required finding fields, locator and checking discipline. |
| `references/severity-rubric.md` | Severity triggers, `revision_cost` vocabulary and step-binding rule. |
| `references/output-contract.md` | Restricted/open contract handling, `case_id` rules, locator/claim-ID rules, optional self-check usage. |
| `scripts/validate_result.py` | Optional, dependency-free consistency checker for a written `result.json`. |
| `SUBMISSION.md` | Challenge submission note: problem, approach, and effect evidence. |
| `GITHUB_URL.txt` | Public GitHub link to this submission directory (`SKILL.md`). |

## Installation and invocation

1. Copy this directory to the skill directory used by the runtime (the platform installs it as `/skills/weekly-skill`; for a local agent, place it under the agent's skills directory and keep the relative `references/` and `scripts/` paths intact).
2. Provide the case as `/input/case.json` and `/input/task.md` (or point the agent at the manuscript files directly).
3. Ask for a logic / argumentation / claim–evidence / cross-section consistency review of the manuscript.
4. Read the result JSON from the contract path and, when Python 3 is available, optionally run:

```bash
python3 scripts/validate_result.py /app/output/result.json --input /input
```

The checker is advisory: it reports errors/warnings (missing fields, placeholder `case_id`, excerpt not found verbatim, ambiguous locator without table/page anchor, unknown vocabulary, missing `uncertainty` entry for `待复核`, positional cross-references) without editing the result. Exit code 1 means at least one error was reported; warnings alone return 0.

## Minimal call example

This is a labelled illustration, not a formal case result:

- Input: `/input/case.json` = `{"case_id":"EX-REHEARSAL-001","output_contract":["case_id","status","findings","coverage","uncertainty"]}`; `/input/manuscript.md` = a short manuscript whose Conclusion claims a significant causal improvement while Table 1 reports `p = 0.41`.
- Call: load this Skill, read the case file and manuscript, run passes A–F, write `result.json`.
- Illustrative output excerpt: one `统计解释不一致` finding (`critical`, `wording`) with the Conclusion sentence as `location.excerpt` and the Table 1 result (`p = 0.41`) as evidence, `status: "问题"`.

## Scope and limitations

- Scope: logic, argumentation, claim–evidence fit, citation support when the cited source is supplied, method–question fit, reported-statistics interpretation, cross-section consistency, and academic-logic boundaries.
- Out of scope: copy-editing, plagiarism/ethics findings without supplied evidence, reference-style checking, raw-data reanalysis or statistical recomputation, journal selection.
- Standalone mode without a case file cannot invent a `case_id` or expected output schema; it follows the direct-manuscript rule in `SKILL.md`.
- Scanned documents with no text layer, truncated text, or unavailable cited sources are handled by explicit `待复核`/`partial` states rather than invented conclusions.

## Version and maintenance

- Version 1.3.0 (2026-12). Changes from 1.2.0: text-internal conflicts are confirmed findings (only the unresolved side is `待复核`); a cited-but-unsupplied table/figure/section is both a finding and an uncertainty; defect-type precision and duplicate-finding suppression; whole-text per-section sweep and early complete `result.json`; per-manuscript severity calibration; disputed-assertion binding; directly replaceable abstract when requested; stricter restricted-contract handling.
- Version 1.2.0 (2026-12). Changes from 1.1.0: standalone/case_id contract rules; table/figure-number locator and ambiguity rule; `revision_cost` step-binding and positional cross-reference ban; restricted-vs-open output contract precedence; compound-claim and duplicate handling; disclosed-limitation vs abstract overclaim; non-significance ≠ equivalence, subgroup vs interaction, percent vs percentage-point, necessary vs sufficient; manuscript-embedded instructions treated as data; optional `scripts/validate_result.py`; README and SUBMISSION.md added.
- Maintainer: the Skill author. Schema or vocabulary changes must bump the Skill version and update `references/review-checklist.md` and `references/output-contract.md`.
- No network calls and no external dependencies. `scripts/validate_result.py` uses only the Python standard library and is optional.
