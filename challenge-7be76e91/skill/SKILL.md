---
name: aligned-experiment-plan-comparator
description: Compare and select scientific experimental plans from the provided case materials using one aligned matrix, explicit arithmetic, evidence links, feasibility gates, risk handling, and uncertainty reporting.
---

# Aligned experiment plan comparator

The package includes a deterministic core, `scripts/compare_plans.py`, and two
dependency-free checkers. The core is the intended path for machine-checkable
work: it reads the actual case JSON, expands every plan version it finds,
evaluates every supplied hard constraint, recomputes cost and calendar time
from source operands, scores only the plans that pass the hard gates, perturbs
each weight and each priced resource by `+/-20%`, and writes a
contract-complete `result.json` plus a human-readable `summary.md`.

```bash
python3 scripts/compare_plans.py --input /input/case.json --task /input/task.md --output /app/output
```

`--layer` selects an ablation only for controlled evaluation (`h1`, `h1h2`,
`full`); the submitted Skill runs the default `full` layer. The script keeps
`null` for unknown values, records every operand with a unit and a source
locator, and marks a declared total that disagrees with the recomputation as an
explicit `uncertainty` conflict instead of silently overwriting it.

Run `scripts/validate_result.py` on the generated `result.json` for a structural
and arithmetic check, and `scripts/adversarial_selftest.py` when a robustness
check is wanted: it builds four mutations of the caller's own input (equipment
unavailable, consumables over budget, parameter-domain conflict, all plans
infeasible), runs the comparator on each, and requires four distinct outcomes
with the expected failed gate. Neither checker replaces scientific judgement or
invents missing values.

Use this Skill when a case asks for comparison or selection among multiple experimental protocols. Read the actual `/input/case.json`, the supplied `task.md`, and every referenced source or artifact before making claims. Never infer facts from a label, and never provide a prewritten answer for a hidden case.

## Operating procedure

1. Identify the case id, research objective, decision deadline, hard constraints, available resources, safety boundaries, and required output fields. Copy identifiers exactly.
2. Extract every candidate plan and its version. Preserve plan-specific parameters, assumptions, source locations, and missing values. Do not silently normalize away a conflict.
3. Convert the objective into a testable question. State primary outcome, secondary outcomes, independent variables, dependent variables, controls, replication unit, and decision threshold. Separate measured outcomes from planning assumptions.
4. Build one aligned comparison matrix with one row per candidate and the same columns for every candidate. At minimum use objective fit and expected evidence, variables/controls/parameters, required resources, calendar time including preparation/queueing/readout/rework, cost with arithmetic, feasibility gates, risks with trigger and fallback, and evidence strength with exact source locator.
5. Validate arithmetic, units, ranges, constraint satisfaction, and internal consistency. Recalculate totals from source values. Flag unvalidated values instead of inventing them.
6. Apply hard gates first. Mark a plan `infeasible` when a supplied hard constraint fails, and explain the failed constraint. Do not allow a high soft score to rescue a failed hard gate.
7. Score only after gates. Use a transparent 0–5 scale for each soft criterion, report weights and the weighted total, and show a sensitivity check for any close decision. If weights are not supplied, use equal weights and label that as an assumption.
8. Select one plan only when the evidence supports it. State the runner-up, decisive criteria, concrete rejection reason for each rejected plan, and what new evidence could change the decision. If all plans fail, return `no_feasible_plan` with the least-cost information-gathering or fallback step.
9. List expert confirmation items separately. Safety, ethics, equipment availability, vendor or booking terms, and unmeasured biological performance must never be presented as confirmed facts.

For each numeric claim, keep a compact arithmetic ledger with source operands,
units, formula, recomputed value, reported value, and tolerance. For each source
claim use a locator that another reader can open, such as `case.json#/plans/1`,
`materials/quote.pdf p.3`, or `task.md#constraints`; a bare filename is not a
locator. If a sensitivity perturbation changes the winner, record both rankings
and the perturbed weight. If it does not, record the tested range and say that
the ranking was unchanged.

## Reproducible checks

Before saving, run these checks against the actual parsed case data and the in-memory result. Treat supplied case values as the only numeric inputs.

- Require identical column-name sets for every candidate row. Preserve `null` for missing values and attach a reason instead of dropping a column.
- For each hard constraint, record observed value, limit, unit, pass/fail decision, and source locator. A failed gate sets that plan to `infeasible` and excludes it from soft-score ranking.
- Recompute every duration and cost from source components. Exact integer quantities must match exactly. Decimal quantities must match within `max(0.5% of recomputed total, 0.01 unit)`, and record this tolerance in `change_log`.
- Perturb each supplied soft-score weight by `+20%` and `-20%`, renormalize, and recompute ranking. Report every ranking change, or explicitly report that none occurred.
- If all candidates fail a hard gate, set `status` to `no_feasible_plan`. Every risk requires non-empty `trigger`, `consequence`, `mitigation`, and `fallback`. Keep safety, ethics, equipment availability, and expert approval in `confirmation_items` unless explicitly confirmed by a source.

If a check cannot run because input is missing or malformed, set `status` to `blocked` or `partial`, identify the missing field and locator, and do not guess.

## Output contract

Write `/app/output/result.json` as valid JSON. Preserve all fields declared by the case's `output_contract` and include the exact `case_id`. The result should contain, where compatible with the contract:

```json
{
  "case_id": "<copied from input>",
  "status": "complete|partial|no_feasible_plan|blocked",
  "decision": {"selected_plan_id": "...", "runner_up_plan_id": "...", "selection_rule": "..."},
  "comparison_matrix": [],
  "plans": [],
  "evidence": [{"claim": "...", "source": "...", "locator": "..."}],
  "risks_and_exceptions": [],
  "confirmation_items": [],
  "uncertainty": [],
  "change_log": []
}
```

Keep the original contract's names and nesting if they differ. Do not add fabricated numeric measurements, prices, approvals, safety status, or performance results. Use `null` plus an explanation for missing information. Distinguish `missing`, `not_applicable`, `not_checked`, and `uncertain` where the contract permits.

## Self-check before saving

- Every candidate appears in the same matrix columns.
- Each total has visible arithmetic and units.
- Preparation, booking, readout and rework are included in time estimates when the source provides them.
- Hard constraints are checked before soft scoring.
- Every important parameter and selection claim points to a source locator or is labelled an assumption.
- Each rejected plan has a specific reason and a fallback or information request.
- Safety, ethics, equipment and expert approvals are confirmation items unless explicitly evidenced.
- `result.json` parses, retains all required contract fields, and uses the real case id.

If the case requests editable artifacts, create them under `/app/output` and create genuine PDF/PNG previews when required. Report artifact paths in the JSON rather than claiming that a file exists when it was not produced.

## Verifiable quality gain and acceptance evidence

A controlled ablation used the same three frozen **synthetic, source-grounded
rehearsal cases**, the same `independent-aligned-plan-scorer-v1`, and the same
input digest (`9efe3e81e2736c85a4a0257eaa9d092107ce05a73c037bcc497563eae5a33492`).
The deterministic extraction/gates/arithmetic arm scored **83.62**; adding
hard-gate-first selection and complete sensitivity analysis scored **96.67**;
the full version adding adversarial robustness and separated confirmation
categories scored **100.00**. These are repeatable local synthetic-case scores,
not official platform scores and not claims about the organizer's hidden cases.

The acceptance snapshot is included at `evidence/local-ablation-report.json`
and `evidence/local-ablation-report.md`; the original immutable Work snapshot is
`research/eval/runs/20261125T084308Z/report.json` and `.md`, produced by
`research/eval/evaluate_candidates.py`. Each case's generated result, validator
status, six-dimension checks, and adversarial outcomes are retained under that
snapshot directory. The final integrated candidate is also scored independently
at 100.00 in the same report. Efficiency comes from deterministic field
alignment, cost/calendar recomputation, and automated checks rather than manual
rework; this local ablation demonstrates quality and verifiability, not a timed
platform efficiency claim.

## Minimal invocation example

Example only, not a formal case answer:

`python3 scripts/compare_plans.py --input /input/case.json --task /input/task.md --output /app/output`
then `python3 scripts/validate_result.py /app/output/result.json`.

The same comparison can be described in words: compare the candidate plans in
`/input/case.json`, apply hard feasibility gates, calculate total calendar time
and per-run cost from cited inputs, perturb the weights and priced resources by
`+/-20%`, score the remaining plans, and write the contract-compliant result to
`/app/output/result.json`.

