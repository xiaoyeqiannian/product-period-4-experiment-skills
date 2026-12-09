# Verification checklist template (reusable)

Copy this checklist into `/app/output/` alongside any `result.json` +
`interpretation.md` you produce, and fill every box. Each row maps to an executable
field in the result, so a second person (or a rubric-scoring agent) can verify the
interpretation without re-running the numbers. Leave a check box unticked only with a
written reason in the "Evidence / locator" column; "check data quality" is never an
acceptable evidence entry — quote the actual file, field, value, threshold, and
analyzer version.

Fill-in header (per case): `case_id = ______ · analyzer_version = ______ ·
source files read = ______ (count) · renderer = ______`

## 1. Provenance

- [ ] Every file under `/input` is listed in `sources[]` with a relative path, `sha256`
  (when computable), and `access_status`; readable vs unreadable files are separated.
  Evidence: ______
- [ ] `case_id` is copied exactly from `/input/case.json`; placeholders
  (`EXAMPLE-*`, `runtime-assigned`) are rejected. Evidence: ______
- [ ] `input_summary` states objective, analysis population, comparator, outcomes, time
  window, and the falsification test. Evidence: ______

## 2. Units and ledger

- [ ] Every numeric value in `measurement_ledger` carries `source_file`, `unit`, and an
  exact sheet/page/section/table/figure/row/column or variable locator. Evidence: ______
- [ ] Any unit conversion shows both units and the formula; no silent conversion.
  Evidence: ______
- [ ] Missing values remain `null`/missing and are not imputed; exclusion counts are
  recorded. Evidence: ______

## 3. Trend

- [ ] `direction`/`baseline`/`final` re-compute from the raw endpoints.
  Evidence: ______
- [ ] `change_points[]` and `monotonic_segments[]` cite exact observation indices.
  Evidence: ______
- [ ] Ordered series carry `fit` (OLS `slope` + `R²`); unordered series carry
  `fit: null` with the "no verified axis" reason. Evidence: ______
- [ ] `trend_synthesis.cohort_reference` is a median of per-series medians over the
  same outcome/unit/series (or an explicitly shared cohort), never a cross-metric
  percentage. Evidence: ______

## 4. Anomaly

- [ ] Each flag states the rule and both gates: `|robust_z| ≥ 3.5` AND
  `|x − median| / max(|median|, 1e-9) ≥ 0.01`, with `threshold`/`rule` echoing
  `scripts/thresholds.json`. Evidence: ______
- [ ] ≥ 3 independent reference observations remain after exclusions, else
  `status: not_assessable` with a reason. Evidence: ______
- [ ] Constant reference (MAD = 0) → `robust_z: null`, `confidence:
  constant_reference_deviation`, not refused. Evidence: ______
- [ ] `x ≥ saturation_limit` → `status: censored/over_range`, excluded from the MAD
  population, plus a `recovery_plan` entry; a genuine sub-limit anomaly is never masked.
  Evidence: ______
- [ ] `anomalies_mismatched` in `previews` is 0 (or each mismatch is explained).
  Evidence: ______

## 5. Cause

- [ ] Every candidate has `support`, `counterevidence`, `confounders`,
  `causation_risk`, `exclusion_evidence`, and a `discriminating_check`.
  Evidence: ______
- [ ] Ordering is evidence-strength first: source-grounded before deviation-only
  before refuted; `confidence` is never asserted beyond the source.
  Evidence: ______
- [ ] `source_grounding` quotes the verbatim excerpt with `file`/`locator`/`matched_term`
  matched to the flagged object's own sheet/group/source-file terms.
  Evidence: ______

## 6. Verification plan (self-review)

- [ ] Every `verification_plan[]` entry has `source_locator`, `expected_observation`,
  `pass_fail_rule`, `owner_or_expertise`, and `follow_up`. Evidence: ______
- [ ] `V0` recompute uses the canonical `/input/case.json` locator. Evidence: ______

## 7. Next experiments

- [ ] Every `next_experiments[]` entry has a `falsification_criterion` and
  `stopping_rule`, and names the hypothesis/gap it closes. Evidence: ______
- [ ] Resource/safety availability is `unknown` unless the case proves it.
  Evidence: ______

## 8. Uncertainty and recovery

- [ ] Every unresolved item appears in `gaps[]` with a reason. Evidence: ______
- [ ] Every blocked claim has a `recovery_plan[]` entry with `exact_locator_or_command`,
  `expected_observation`, `fallback`, and `stop_condition`. Evidence: ______

## 9. Output integrity

- [ ] `result.json` parses; every `output_contract` field is preserved; `status` is
  `complete`/`partial`/`failed` honestly. Evidence: ______
- [ ] `interpretation.md` mirrors the JSON evidence chain (no claim appears only in one
  file). Evidence: ______
- [ ] No fabricated measurement, replicate count, citation, threshold, approval,
  score, or completed laboratory action. Evidence: ______

## Verdict

`□ pass-all-gates  □ partial (list gaps: ______)  □ failed (list blockers: ______)`

Reviewer: ______ · reviewed against: `references/scoring-rubric.md` · date: ______

This template is a reusable resource (生态贡献—资源可复用性): the same copy is
filled per case, which makes "can a second person re-verify the conclusions" a
mechanical, repeatable task instead of a judgment call.