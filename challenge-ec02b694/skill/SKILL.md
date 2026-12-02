---
name: bounded-experimental-parameter-optimizer
version: 1.4.2
description: Turn a supplied experimental-parameter optimization case into an auditable, constraint-checked parameter plan with explicit response metrics, a cost-aware search strategy, feasibility bounds, risks, and uncertainty. Use when /input/case.json or a task supplies a bounded experimental-parameter problem with device, material, safety, resource, price, or booking constraints and candidate plans; matches Chinese requests such as 实验参数优化建议 / 实验方案设计 / 参数可行域 / 搜索策略 / 实验成本预算. Do not use for pure literature review, unconstrained curve fitting, or when no material is provided to ground numeric values.
---

# Bounded Experimental Parameter Optimizer

## When to use / when not to use (适用条件与不适用情况)

Use this skill when:

- The task supplies a case file (`/input/case.json`) and supporting materials that describe an experimental-parameter decision.
- Numeric bounds, resources, prices, bookings, material limits, safety thresholds, candidate plans, and/or required arithmetic are (at least partly) present in the materials.
- The wanted deliverable is an executable plan: key parameters, recommended values, allowable ranges, response metrics, search strategy, cost/time budget, risks, and confirmation items.

Do not use this skill when:

- There is no case or material to ground numbers. Do not invent values; return `status: failed` or `partial` and name the missing input.
- The request is a generic "what values are typical" question with no device/material context.
- The request asks for a measured future response or a safety/ethics approval. Treat these as confirmation items, never as asserted facts.

## Inputs

- `/input/case.json` — authoritative case object. Copy `case_id` and `output_contract` verbatim. `case_id` must never be a placeholder such as `EXAMPLE-*` or `runtime-assigned`.
- `/input/task.md`, or the supplied task instructions — scoring and delivery expectations.
- Any material root named by the case (PDF, office, text, table, figure files). Inventory everything recursively.

## Outputs

- `/app/output/result.json` — required; valid JSON; contains every field named by the case `output_contract` plus `case_id`.
- Optional `/app/output/audit_report.md` (editable). When a report, diagram, or office artifact is produced, also render a real `/app/output/preview.pdf` or `/app/output/preview.png`.

## Dependencies and environment

- No author-specific scripts or private files are required beyond this package. Bundled resources (reference by these exact relative paths):
  - `scripts/validate_result.py` — version 1.1.5, stdlib-only (Python 3.9+), **no install step and no network**; source: authored for this skill (SHA-256 is recomputed at runtime for reproducibility). Use: `python3 scripts/validate_result.py --case <case.json> --result <result.json> --root <input-root>`. v1.1.0 adds source-anchored feasibility and bounds checks. v1.1.4 additionally fails when any source-declared candidate or parameter bound is omitted from the result, preventing omission-based false passes. v1.1.5 checks recommended values against source mutual exclusions and requires an empty-domain proof to name an eliminating constraint for every candidate. It also enforces hypothesis-review cardinality and required fields, finite stop budgets, response metric units/methods/uncertainty, allowed evidence-status tokens, and rejects bare numeric responses without calculation references.
  - `references/result-schema.md` — version 1.0.0, plain-text field template; source: authored for this skill. Use: copy the JSON skeleton and replace every value with source-grounded or explicitly calculated content.
  - `references/rehearsal/README.md` plus its sibling fixtures — version 1.0.0, synthetic fixtures (not official case answers): `references/rehearsal/case.json` (one out-of-bounds and one mutual-exclusion candidate, plus source-declared `parameter_bounds`, `mutual_exclusions`, and `source_feasibility`), `references/rehearsal/materials/device_spec.txt`, `references/rehearsal/result.good.json` (must pass), `references/rehearsal/result.bad.all-infeasible.json` (must fail the anti-shortcut check), `references/rehearsal/result.bad.missed-constraints.json` (relabels the violating candidates as feasible; must fail the source cross-check), `references/rehearsal/result.bad.recommended-mutex.json` (recommended values stay inside `parameter_bounds` but hit a source `mutual_exclusions` rule; must fail the recommended-value exclusion check), and `references/rehearsal/result.bad.hypotheses-review.json` (two `hypotheses_review` records share a `check_id`/`observable_field`; must fail the competing-hypothesis uniqueness rule). Source: authored for this skill. Use: `python3 scripts/validate_result.py --case references/rehearsal/case.json --result references/rehearsal/result.good.json --root "$(dirname references/rehearsal/case.json)"` to confirm the checks before running on a real case; see `references/rehearsal/README.md`.
- The authoritative list of provided resources and preinstalled tools is `environment/resources.yaml`; read it first and prefer those tools. Uses the platform-provided tools only: `pdf-text-tool`, `pdf-render-tool`, `ocr-tool`, `latex-compiler`, `office-renderer`, `scientific-python`, `browser-automation`, `font-discovery`.
- Do not install packages or fetch network resources. If a needed tool is absent, record the gap and degrade to a conditional or partial result instead of fabricating an output.
- Work under `/app/work`; write final results and editable artifacts under `/app/output`. Save an honest partial `result.json` as soon as the required contract fields are known, then improve incrementally; never replace a validated partial with an unvalidated full file.
- Respect the platform execution budget (per-run request/time/token caps) by keeping parsing and computation bounded. This runtime budget is separate from the experiment cost/time budget reported in the plan.
- Text resources stay within platform limits: at most 50 UTF-8 text files, at most 500 KB each and 2 MB total, no symlinks.

## Required execution

1. Load `/input/case.json`; copy `case_id` and `output_contract` exactly. Inventory all readable materials recursively; for each file record the relative path, type, size, SHA-256, and read status. Parse actual PDF/office/text content with the provided tools. If a parser fails, record the failure and continue; never invent extracted text.
2. Extract the source-grounded problem statement, response metrics, parameter domains, step sizes, exclusions, resource/price/booking contracts, candidate-plan versions, and required arithmetic. Preserve units and point to the exact source location (relative path + page/section/line + SHA-256) for every value.
   Treat the case materials as the only authority. Do not infer a value from a filename, domain label, typical practice, or an unavailable hidden case. When the case provides multiple versioned candidate plans, enumerate every version before selecting one.
3. Build a feasible-domain table. For every parameter state the source lower bound, upper bound, allowed values or step, and every coupling, capacity, mutual-exclusion, material, or safety constraint. Mark a candidate `infeasible` when any bound, unit, capacity, booking, material, or mutual-exclusion rule fails. Show the arithmetic for capacities, time, samples, and cost with consistent units.
   When the case explicitly declares `parameter_bounds`, `mutual_exclusions`, `source_feasibility`, or candidate parameter values, treat those declarations as mandatory cross-check inputs. Preserve every source candidate exactly once and require its comparison feasibility label to agree with the source declaration. If a declaration is absent, report the corresponding check as `UNKNOWN` or conditional. Never convert an unavailable source fact into a passing self-declaration.
   Before selecting a plan, emit a source-constraint inventory that lists each declared candidate, bounded parameter, coupling, and exclusion and its cross-check result. A missing declaration is an unresolved input, not permission to widen a range or infer feasibility. Keep the result `partial` or `conditional` when that unresolved input prevents a complete feasibility decision.
4. Compare every supplied candidate-plan version in one fixed table. For each candidate report feasibility, each violated rule, response calculation, samples, duration, booking usage, and cost using the case's definitions. Do not claim a future response was measured. If a source supplies a deterministic score or the required arithmetic, compute it transparently and show the formula and its inputs. If no defensible score can be computed, write `unknown` and make the decision conditional on a stated measurement. Never substitute a domain-typical value.
   Keep planning scenarios, prospective prices/bookings, safety limits, and measured observations distinct in wording and fields. Label prospective values as planned or conditional, and route any safety, equipment-availability, ethics, or expert sign-off decision to `confirmation_items`.
   For every predicted response, state a `response_model`: whether the prediction comes from a historical fit, a surrogate model, or an explicit empirical rule, and disclose its uncertainty (range, confidence, or residual). If the basis is an empirical rule rather than data, say so explicitly.
   When the task asks for competing hypotheses, keep at most three and assign each a different falsifier. Use this fixed separation: (a) evidence provenance is falsified by a missing, stale, or unresolved source locator; (b) feasible-domain integrity is falsified by a source-bound, coupling, or mutual-exclusion violation; (c) selection and stopping are falsified by a candidate chosen without the declared lexicographic rule, finite budget, or stop trigger. For each hypothesis record the observable field, the exact check or fixture that can fail, and the resulting revision. Do not count a restatement of the same field-level check as a separate hypothesis. In the review record, give each hypothesis a distinct `check_id` and distinct observable field. Reject the set if two hypotheses share either value, even when their prose differs. Emit this review as `hypotheses_review`, an array of at most three objects with `hypothesis_id`, `check_id`, `observable_field`, `falsifier`, `verification_method`, and `revision_if_failed`; omit the array when the task does not request competing hypotheses.
5. Choose a search strategy and state it explicitly: initial points, how many points per round, how the next points use previous results, the adaptation/stopping rule, and the budget cap. Grid, sequential design, Bayesian optimization, and staged screening are all acceptable when the choice is justified by the case's dimensionality, cost, and measurement noise.
6. Select a plan with a reproducible rule: lexicographic feasibility first, then the case's objective and budget. For multiple objectives, report the weights or Pareto rule and a sensitivity check. When the budget binds, state how much response degradation is acceptable (for example the maximum tolerable drop from the unconstrained optimum) and why the selected plan stays within it. Give the recommended value and allowable range for each key parameter, the baseline/control, replication and sampling schedule, resources, duration, cost, response measurement method, acceptance threshold, stopping rule, and the next sequential experiment if the first run is inconclusive.
7. Run the final self-check below. Distinguish `supported`, `conditional`, `insufficient`, `conflicting`, and `unreadable` claims. Mark any safety, ethics, equipment-availability, or expert sign-off as a confirmation item, never as a completed fact. Recompute the selected plan from recorded inputs and fail validation if any required field, citation, unit, or feasibility assertion is not traceable to a source or explicit calculation.
8. Run `python3 scripts/validate_result.py --case /input/case.json --result /app/output/result.json --root /input` and keep `validation.passed` consistent with its output. The script is the executable form of the acceptance rules below; a reported FAIL may not be hand-waved into `passed: true`. A check it reports as `UNKNOWN` because the case schema is absent must be resolved by hand or recorded as a limitation.

## Machine-checkable acceptance rules

Apply these rules to the generated `result.json`, independent of prose quality:

- Every recommended parameter value must be inside its recorded feasible range and satisfy every coupling, capacity, material, safety, and mutual-exclusion rule. Count any out-of-range recommendation or missed violated rule as a validation failure. When the case declares `parameter_bounds` (or `constraints.parameters`) for a parameter, the recommended value must also lie inside those **source** bounds; a wider self-declared `feasible_range` does not excuse an out-of-source-bound value. When the case declares `mutual_exclusions` (or `constraints.mutual_exclusions`), the recommended value set must not satisfy any rule's `when`/`if` condition; the validator re-checks both source bounds and exclusions against `plan.parameter_table`, not only against the self-declared range or the candidate list.
- Every supplied candidate-plan version must occur exactly once in `comparison`. A candidate that fails a constraint must have `feasibility: "infeasible"` and name the failing rule. When the case declares per-candidate `source_feasibility` (optionally with `source_violated_rule`), the `comparison` label must match it; relabelling a source-infeasible candidate as `feasible`, or a source-feasible candidate as `infeasible` without an empty-domain proof, is a validation failure. If the case does not declare source feasibility, mark the result conditional or insufficient and name the missing source rule instead of treating the self-declared label as verified. A candidate without a defensible response calculation must use `response: "unknown"` or an explicitly conditional value.
- When the case declares source candidate feasibility or parameter bounds, every declared candidate and every bounded parameter must be represented in `comparison` or `plan.parameter_table` respectively. Omitting a source item is a validation failure.
- If a case provides candidate plans but no machine-readable source bounds, exclusions, or source feasibility declarations, the result must remain `partial` or `failed` with `evidence_status: insufficient` or `conditional` and name the unresolved source rule. It must not claim `status: complete` or `validation.passed: true` from a self-declared feasible range alone.
- Every `comparison[*].response` must be `"unknown"`, an explicitly conditional value, or a number accompanied by a `calculation` reference; a bare asserted number is a validation failure. Every `response_metrics[*]` entry must declare a non-empty `response_model` with its uncertainty. This is the executable form of "do not write a planning value as a measured value".
- Do not mark every candidate infeasible as a shortcut. When the source bounds admit at least one candidate, at least one comparison row must be explicitly `feasibility: "feasible"` and enter the selection. An all-infeasible `comparison` is valid only when the source bounds truly admit no candidate. In that case set `status: "partial"`, provide an `empty_domain_proof` object, and name the pairwise conflicting constraints or rule set that eliminates each supplied candidate. The proof must be an object whose `per_candidate` map (or a `conflicts`/`eliminations` list of `{id|candidate|candidate_id, reason|conflict|rule}` objects) carries a non-empty eliminating reason for **every** candidate id in `comparison`; a bare present key, an empty value, or a non-object proof is a validation failure.
- Every numeric claim in `plan`, `comparison`, or `search_strategy` must point to an evidence locator or an explicit calculation with named inputs and units. Future responses, prices, bookings, and approvals must be labelled planned or conditional, never measured or approved by implication.
- Every `evidence` entry must be re-derived, not merely copied. Recompute each recorded SHA-256 from the actual referenced file and open the locator to confirm it contains the quoted excerpt or calculation reference. A recorded hash that differs from the recomputation, or a locator that does not resolve to the quoted excerpt, is a validation failure and sets `validation.passed` to `false`. Set `validation.recomputed_at_runtime` to `true` only when this recomputation and locator re-check were actually performed. For binary sources (PDF/office/image) whose text is not UTF-8-extractable, verify the locator against the parsed text layer or record it as `UNKNOWN`; a binary locator is not by itself a failure. A text sidecar (`*.txt`) produced by the parser may be cited instead, with its own recomputed hash.
- A non-empty feasible domain requires an explicit lexicographic selection rule, `stop_criteria`, `next_experiment`, response metric units and measurement method, and a cost/time budget. An empty feasible domain requires `status: "partial"`, the conflicting constraints, and the smallest relaxation or expert decision needed.
- A non-empty-domain `stop_criteria` must bind to a finite declared budget cap or finite round/run limit. For an empty domain, the conflict record must identify the eliminating constraint pair or rule set for each supplied candidate before proposing a relaxation.
- Set `validation.passed` to `false` if any rule above, any output-contract field, any source hash/locator, or runtime recomputation is missing. Do not upgrade `status` to `complete` while `validation.passed` is false.

## Output schema

Write `/app/output/result.json` as valid JSON containing every field named by the case `output_contract`, plus `case_id`. It must include at least:

- `status`: `complete` only when all required fields and source checks are present; otherwise `partial` or `failed`.
- `input_identity`: case id, source/material inventory, and hashes.
- `plan`: research question, hypothesis, independent/dependent/control variables, chosen plan, parameter table (value, unit, feasible range, step, rationale), procedure, resources, schedule, cost model/budget, acceptable response degradation when the budget binds, response metrics with units and measurement method, `response_model` with uncertainty, acceptance threshold, stop criteria, and next sequential experiment.
- `search_strategy`: method, initial points, per-round points, adaptation rule, stopping rule, budget cap.
- `comparison`: candidate plans and explicit feasibility/cost/response calculations.
- `evidence`: claim-level source citations with relative path, hash, page/section/line, and a short excerpt or calculation reference.
- `evidence_status`: claim-level status using exactly `supported`, `conditional`, `insufficient`, `conflicting`, or `unreadable`.
- `risks_and_exceptions`: constraint conflicts, missing data, equipment errors, metric disagreement, insufficient permission or authorization, and the exact downgrade, pause, or expert-escalation action.
- `confirmation_items`, `uncertainty`, `assumptions`, `change_log`, `failures`, and `reproducibility`.
- `validation`: `passed` boolean, named check outcomes, and `recomputed_at_runtime` boolean.
- `hypotheses_review` (when present): at most three records. `check_id` and `observable_field` must each be unique across records, and every record must name a concrete fixture, source check, or runtime field that can falsify it.

Keep all paths relative to the supplied input root. If a report or office artifact is produced, also render a real PDF or PNG preview. Do not include pre-written answers for hidden cases or claim official scores.

## Self-check before returning

- `case_id` copied exactly and not a placeholder; all `output_contract` fields present.
- Every numeric value traces to a source location or an explicit arithmetic step; nothing is inferred from a filename or topic label.
- Every `evidence` hash equals a fresh recomputation of the file it names, and every locator resolves to the excerpt or calculation it claims to support (binary PDF/office locators verified against the parsed text layer or recorded `UNKNOWN`, not auto-failed).
- Every candidate either passes all bounds or is labelled `infeasible` with the failing rule named; where the case declares `source_feasibility`, the label matches it. If source bounds or feasibility declarations are absent, the corresponding check remains unresolved and must be reported as `UNKNOWN`/conditional rather than converted into a PASS.
- Recommended values lie inside both the declared `feasible_range` and any source-declared `parameter_bounds`.
- Every supplied candidate-plan version appears exactly once in `comparison`, including versions that are infeasible or lack a defensible response score.
- Response metrics carry a unit, a measurement method, an acceptance threshold, and a `response_model` with disclosed uncertainty; no unmeasured response is asserted, and no `comparison` response is a bare number without a `calculation` reference.
- Missing material, an undecidable judgement, and a runtime/parser failure are reported as distinct outcomes (`partial` with the missing input named, `conditional`/`insufficient` with what would resolve it, `failed` with the preserved error), not collapsed into one status.
- The search strategy states initial points, per-round points, adaptation, and stopping; the cost/time budget is explicit.
- Risks and confirmation items cover an empty feasible set, conflicting constraints, missing data, device errors, and metric disagreement.
- The JSON parses; if a PDF/PNG preview is claimed, the file exists and is a real rendered file.
- `validation.passed` is false whenever a required contract field, source citation, unit, or recomputation is missing.
- `scripts/validate_result.py` was run with the case and result paths and reports no FAIL; any `UNKNOWN` is either resolved by hand or named as a limitation in `uncertainty`.

## Failure handling

If the feasible set is empty, return `status: partial`, list the conflicting constraints and the smallest relaxation or human decision needed. If data are missing, return a conditional plan and identify the exact measurement that would resolve it. If a device or parser fails, preserve the error and continue only with verified data. Never silently substitute a generic parameter, source, price, safety limit, or measured result.

Route the three failure kinds separately: missing/unreadable material → `partial` with the exact missing input named; cannot judge from available evidence → `conditional` or `insufficient` with the measurement or expert decision that would resolve it; runtime/parser failure → `failed` with the preserved error in `failures`. Do not claim `complete` while any of these is unresolved.

## Minimal illustrative invocation (not a formal case answer)

Illustrative input: `/input/case.json` with `case_id: "example-case"`, a parameter `temperature_C` bounded `[20, 80]`, a material limit of `60 C`, and a budget of 12 runs.

Invocation: run this skill with the case and materials under `/input`.

Illustrative output shape (example only; every value below is a placeholder — replace it entirely with real values and citations from the actual case). It shows all top-level `output_contract` fields so the interface is visible in one place:

```json
{
  "case_id": "example-case",
  "status": "partial",
  "input_identity": {"case_id": "example-case", "materials": [{"path": "materials/example_spec.txt", "type": "text", "bytes": 0, "sha256": "example"}]},
  "plan": {
    "research_question": "example only",
    "hypothesis": "example only",
    "variables": {"independent": ["temperature_C"], "dependent": ["conversion_pct"], "control": ["reactor R1"]},
    "selection_rule": "lexicographic: feasible first, then cost, then predicted response",
    "parameter_table": [
      {"name": "temperature_C", "value": 60, "unit": "C", "feasible_range": [20, 60], "step": 5, "rationale": "example: material limit"}
    ],
    "procedure": ["example step"],
    "resources": ["reactor R1"],
    "schedule": "example",
    "cost_model": {"unit": "cost-unit", "planned": 0},
    "budget_cap": {"value": 12, "unit": "cost-unit"},
    "acceptable_response_degradation": "example only",
    "response_metrics": [
      {"name": "conversion_pct", "unit": "%", "method": "GC, one reading per run", "acceptance_threshold": ">= 70", "response_model": "empirical rule (no historical fit supplied)", "uncertainty": "unknown"}
    ],
    "acceptance_threshold": "conversion >= 70% at n=3",
    "stop_criteria": "stop after 2 rounds without improvement or when the budget cap is reached",
    "next_experiment": "example only"
  },
  "search_strategy": {"method": "staged screening", "initial_points": ["60 C"], "per_round_points": 1, "adaptation_rule": "example only", "stopping_rule": "example only", "budget_cap": {"value": 12, "unit": "cost-unit"}},
  "comparison": [{"id": "plan-A", "feasibility": "feasible", "violated_rule": null, "response": "unknown", "response_model": "unknown", "samples": 3, "duration_min": 30, "cost": 9}],
  "evidence": [{"claim": "example only", "path": "materials/example_spec.txt", "hash": "example", "locator": {"line": 1}, "excerpt": "example only", "evidence_status": "supported"}],
  "evidence_status": ["supported"],
  "risks_and_exceptions": [{"kind": "constraint_conflict", "detail": "example only", "action": "example only"}],
  "confirmation_items": [{"item": "example sign-off", "type": "safety/equipment sign-off", "status": "unconfirmed", "source": "materials/example_spec.txt line 1"}],
  "uncertainty": "insufficient",
  "assumptions": ["example only"],
  "change_log": ["example only"],
  "failures": [],
  "reproducibility": {"validator": "scripts/validate_result.py", "command": "python3 scripts/validate_result.py --case /input/case.json --result /app/output/result.json --root /input"},
  "validation": {"passed": false, "recomputed_at_runtime": false, "checks": "example only; run scripts/validate_result.py to reproduce"}
}
```

Input, invocation, and expected shape are deliberately minimal; the authoritative field list is always the case `output_contract` plus `case_id`. This block is a format illustration, not a formal case result.
