# Experimental Protocol Generation and Optimization (Skill)

Source-grounded experimental-design planner: turns a fixed research goal into a
runnable, reviewable experimental protocol. It reads the real case materials
(`/input/case.json`, task text, and any referenced PDFs/tables) and produces
three versioned candidate plans, validates them against the case's finite
domains and arithmetic, selects one, and records the evidence and assumptions
behind every claim.

## What it does

For each supplied case the Skill produces a structured `result.json` containing:

- `case_id`, `input_summary`, `research_question`
- `constraint_ledger` — every material/instrument/budget/booking limit with a source locator
- `candidates` — exactly three versioned plans, each covering hypothesis and
  operational variables, matched controls, equipment/materials, schedule/cost,
  parameter ranges with units and bounds, and risks/exception handling, plus a
  `design_analysis` block (endpoint, replicate type and n, allocation, blinding,
  exclusions, analysis, acceptance thresholds)
- `comparison` — a reproducible ranking with the rubric and weighted scores
- `selected_plan` — a standalone, complete plan (not an alias or diff)
- `evidence`, `sources`, `confirmation_items`, `uncertainty`, `change_record`

It never invents measurements, vendor availability, safety approvals, or
citations. Missing inputs are reported as `unknown` / `not_verifiable` rather
than guessed.

## Inputs

| Input | Path | Description |
|-------|------|-------------|
| Case | `/input/case.json` | Research objective, materials, `output_contract`, finite parameter domains, resource/price/booking contracts |
| Task | `/input/task.md` (when present) | Task text and submission contract |
| Materials | as referenced by the case | PDFs/tables are read from their actual content (text + rendered pages), not inferred from names |

## Output shape

The deliverable is `/app/output/result.json`. It preserves the original
`output_contract` fields verbatim and adds the fields above. The exact contract
shape (list vs `required_fields` vs `fields`) is taken from the case; see
`references/output-schema.md` for the normative guidance.

## Usage

The Skill is installed under `/skills/weekly-skill` by the evaluator and invoked
by an Agent. Inside the Skill the bundled checkers are run from the package
root:

```bash
python3 scripts/validate_plan.py --case /input/case.json --plan /app/output/result.json --out /app/output/check-report.json
python3 scripts/check_arithmetic.py --case /input/case.json --plan /app/output/result.json --out /app/output/check-arith.json
```

Exit codes: `0` no hard check failed, `1` at least one hard check failed,
`2` malformed arguments or unreadable input. Any hard failure must be repaired
or explicitly documented before a plan is selected.

## Bundled resources

- `SKILL.md` — the full execution protocol and self-check contract
- `scripts/validate_plan.py` — structural/completeness validator
- `scripts/check_arithmetic.py` — dilution, sample/replicate, time, cost, and
  instrument-capacity checker
- `references/output-schema.md` — output contract guidance
- `references/validation-checklist.md` — final self-check checklist (control checklist + revision trace)
- `templates/protocol-template.md` — reusable protocol template (six elements + SOP + decision rule + evidence + confirmation items)
- `templates/parameter-table-template.md` — reusable parameter-table template (markdown + CSV + derived-quantity ledger)
- `templates/scoring-anchors.md` — reusable scoring anchors (per-dimension strong/acceptable/failure-mode lens + six-element anchors)
- `examples/minimal-call-example.md` — minimal input → call → output example (synthetic)
- `examples/worked-case-example.md` — worked, filled `result.json`/`selected_plan` example on a synthetic case (synthetic)
- `tests/run_selftest.py` — self-contained smoke test of the two checkers (see below)
- `GITHUB_URL.txt` — the public作品 link for this submission

All scripts are standard-library Python 3 only; no third-party dependencies.
The templates and examples are markdown resources for reuse and review; they do
not affect the deterministic checkers.

## Self-test

```bash
python3 tests/run_selftest.py
```

The self-test exercises the two checkers' exit-code contract on synthetic
fixtures (a well-formed plan must pass, a structurally empty plan must fail,
and a dilution that violates C1·V1 = C2·V2 must fail). It is labelled synthetic
and is not a platform test case or a pre-written answer.

## Limits and assumptions

- The Skill is a planner, not a substitute for laboratory safety or ethics review.
- Organizer resource/price/booking contracts are treated as prospective planning
  inputs, not as proof that the work was performed.
- A partial result identifies its limits rather than fabricating missing state.
- Planning scenarios are not claimed to be actual lab/vendor quotes, safety
  approvals, or measured future responses.

## Maintenance

When the candidate changes, re-run `tests/run_selftest.py` and confirm the
checkers still return the documented exit codes. Keep `SKILL.md`, the scripts,
and the references in sync; the checkers are the machine-decidable checks, while
`SKILL.md` is the exact prompt the running Agent follows.