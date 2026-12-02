# Rehearsal fixtures (synthetic, not official case answers)

These files make the constraint checks in `SKILL.md` reproducible with a fixed
sample. They are **not** answers to any official case and contain no hidden-case
data.

- `case.json` — a bounded rehearsal case with 3 candidate versions and an
  `output_contract`. It contains at least one out-of-bounds candidate
  (`plan-B`, 90 C) and one mutual-exclusion candidate (`plan-C`, 75 C + catalyst X).
  It also declares the source-side facts the validator cross-checks:
  `parameter_bounds` (`temperature_C`, `residence_min`), `mutual_exclusions`
  (the temperature rule plus an in-domain heat-transfer rule), and per-candidate
  `source_feasibility` / `source_violated_rule`.
- `materials/device_spec.txt` — the only source material; prospective
  equipment/price/booking values plus one safety sign-off item.
- `result.good.json` — a source-grounded result that must pass. It is also the
  positive control for the recommended-value mutual-exclusion check: its
  recommended `residence_min=10` / `catalyst=none` stays inside every exclusion.
- `result.bad.all-infeasible.json` — a negative fixture that marks every
  candidate infeasible without an `empty_domain_proof`; the validator must fail it
  (anti-shortcut check).
- `result.bad.missed-constraints.json` — a negative fixture that relabels the
  source-infeasible `plan-B` and `plan-C` as `feasible`; the validator must fail
  the source cross-check (`candidate feasibility matches source declaration`).
- `result.bad.recommended-mutex.json` — a negative fixture whose recommended
  values (`residence_min=20` + `catalyst=X`) are all inside `parameter_bounds`
  but hit a source `mutual_exclusions` rule; the validator must fail
  `recommended values respect source mutual exclusions` and nothing else except
  the `validation.passed` reconciliation.
- `result.bad.hypotheses-review.json` — a negative fixture for the
  `hypotheses_review` uniqueness rule. `case.json` does not itself request
  competing hypotheses, so the good result omits that array; this fixture
  simulates a case that did request them and supplies two records with the same
  `check_id` and `observable_field`. The validator must fail
  `hypothesis review fields are unique` and nothing else except the
  `validation.passed` reconciliation.

Run from the package root (the directory that contains `scripts/`):

```sh
python3 scripts/validate_result.py \
  --case references/rehearsal/case.json \
  --result references/rehearsal/result.good.json \
  --root references/rehearsal
# expected: exit 0, no FAIL

python3 scripts/validate_result.py \
  --case references/rehearsal/case.json \
  --result references/rehearsal/result.bad.all-infeasible.json \
  --root references/rehearsal
# expected: exit 1, FAILs include
#   "candidate feasibility matches source declaration" (plan-A relabelled infeasible)
#   "all-infeasible carries empty-domain proof"

python3 scripts/validate_result.py \
  --case references/rehearsal/case.json \
  --result references/rehearsal/result.bad.missed-constraints.json \
  --root references/rehearsal
# expected: exit 1, FAIL "candidate feasibility matches source declaration"

python3 scripts/validate_result.py \
  --case references/rehearsal/case.json \
  --result references/rehearsal/result.bad.recommended-mutex.json \
  --root references/rehearsal
# expected: exit 1, FAIL "recommended values respect source mutual exclusions"

python3 scripts/validate_result.py \
  --case references/rehearsal/case.json \
  --result references/rehearsal/result.bad.hypotheses-review.json \
  --root references/rehearsal
# expected: exit 1, FAIL "hypothesis review fields are unique"
```

These four negative fixtures are the executable counter-tests: the validator is
only trustworthy if it fails a result that violates a source bound, a source
feasibility label, a source mutual exclusion, or the competing-hypothesis
uniqueness rule. If any negative fixture starts passing, the corresponding
constraint check has regressed.

The material hash recorded in the good result is the SHA-256 of
`materials/device_spec.txt`; if you edit the material, recompute the hash in
`result.good.json` before re-running. This is the same rule the Skill applies to
real cases: re-derive every hash at runtime and re-open every locator.
