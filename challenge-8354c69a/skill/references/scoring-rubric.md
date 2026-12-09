# Scoring rubric — five-segment interpretation quality

This rubric turns the five required conclusion segments (trend / anomaly / cause /
verification / next-experiment) into checkable criteria, so that a rendered
`result.json` + `interpretation.md` can be graded by a second person (or agent)
without re-deriving the methods by hand. It is a reusable scoring table, not an
answer key: every criterion that mentions a number is pinned to
`scripts/thresholds.json` and the field shapes documented in
`references/output-schema.md`, so the rubric and the deterministic engine cannot
drift apart. Use it to (a) self-check a result before returning it, and (b) build a
gold-standard for a "did an independent reviewer reach the same conclusion" audit.

## How to score

Score every criterion 0–2:

- **2** — the claim is present, correct, and re-computable from the cited
  file/field/threshold/interface version.
- **1** — the claim is present but not re-computable, or partially wrong/unsupported.
- **0** — the claim is missing, contradicts the raw reading, or is asserted without a
  source.

A segment is *passable* only when every criterion scores ≥ 1, and its
re-computability criterion (the one that demands a file/field/threshold/version
locator) scores 2. An interpretation is *trustable* only when all five segments are
passable and the "honesty" criteria (A5, C3, N3, U) each score 2.

## 1. Trend — 结果趋势

| id | criterion | field(s) | golden check |
|----|-----------|----------|--------------|
| T1 | endpoint direction matches the raw endpoints | `trend_analysis[].direction`, `.baseline`, `.final` | direction (increasing/decreasing/flat) is consistent with `final − baseline` |
| T2 | magnitude and turning points cite exact observations | `.absolute_change`, `.relative_change`, `.monotonic_segments[]`, `.change_points[]` | `relative_change` computed only when `baseline ≠ 0`; every turn names an index |
| T3 | fit is honest about the ordering | `.fit` (OLS `slope` + `R²`) | ordered series carry a fit; unordered series carry `fit: null` and say no axis was verified |
| T4 | cohort level is not a cross-metric blend | `trend_synthesis.direction_counts`, `.cohort_reference`, `.overall_drift` | `cohort_reference` = median of per-series medians, only for same-outcome/unit/series or an explicitly shared cohort; otherwise `not_applicable` |
| T5 | re-computability (score 2 required) | `.baseline`, `.final`, locators | every number has `source_file` + sheet/field locator + unit + analyzer version |

## 2. Anomaly — 异常点

| id | criterion | field(s) | golden check |
|----|-----------|----------|--------------|
| A1 | object identity uses the source's own id | `anomalies[].anomaly_id`, `.dimensions` | `f2/est1/s03` / `table_08/s3`-style ids, with sample/batch/channel/well/time/fold/estimator/sheet in `dimensions`, never a bare `values[2]` |
| A2 | threshold transparency | `.threshold`, `.rule`, `.relative_deviation_rule`, `.robust_z` | `robust_z_threshold` (default `3.5`) and `min_relative_deviation` (default `0.01`) are read from `scripts/thresholds.json` and echoed in the emitted strings |
| A3 | reference sufficiency | `.reference` population count, `.status` | ≥ 3 independent reference observations after excluding missing/flagged/quarantined, else `status: not_assessable` + reason + recovery request |
| A4 | constant reference handled, not refused | `.confidence`, `.robust_z` | when reference MAD = 0 → `robust_z: null`, `confidence: constant_reference_deviation`; a fully constant series yields no findings |
| A5 | normal fluctuation is not over-called (score 2 required) | `.relative_deviation`, `.relative_deviation_rule` | a flag requires `|robust_z| ≥ 3.5` AND `|x − median| / max(|median|, 1e-9) ≥ 0.01`; tiny-MAD "spikes" are treated as normal fluctuation |
| A6 | saturation/censoring never masks a true sub-limit anomaly | `.status: censored/over_range`, `anomaly_assessments[].censored` | readings `≥ saturation_limit` are censored, excluded from the MAD population, and listed in `recovery_plan` |

## 3. Cause — 可能原因

| id | criterion | field(s) | golden check |
|----|-----------|----------|--------------|
| C1 | every candidate has both support and a discriminating test | `cause_analysis[].support`, `.counterevidence`, `.discriminating_check` | each entry lists supporting evidence, evidence against, and a check that would separate it from the alternatives |
| C2 | evidence-strength ordering | `.rank`, `.support_tier`, `.confidence` | source-grounded (`source_states_a_cause` / `confidence_grounded`) before deviation-only (`unknown`) before refuted (`source_refuted_hypothesis`); ties keep the morphology-menu order |
| C3 | confidence is never invented (score 2 required) | `.confidence`, `.causation_risk`, `.confounders` | "possible" ≠ "established"; no wet-lab mechanism/replicate/citation/threshold is asserted unless the source states it; a bare robust-z flag stays a hypothesis |
| C4 | locating signal is separated from the causal claim | `.source_grounding`, `.support_tier`, `.deviation_stated` | a source that only names the deviation (`deviation_stated: true`) does not promote a mechanism; `source_grounding` quotes the verbatim excerpt with `file`/`locator`/`matched_term` |

## 4. Verification — 复核步骤

| id | criterion | field(s) | golden check |
|----|-----------|----------|--------------|
| V1 | every check is executable by another person | `verification_plan[].source_locator`, `.expected_observation`, `.pass_fail_rule`, `.owner_or_expertise`, `.follow_up` | no "check data quality" placeholder; each check names a file/field/log and a pass/fail rule |
| V2 | question-specific coverage | entries list | provenance, unit conversion, control pairing, batch/device logs, raw-vs-derived are each checked when relevant |
| V3 | recompute entry is canonical | `verification_plan[]` `V0` | `V0` points at the canonical `/input/case.json` mount, not a local invocation path |

## 5. Next experiments — 后续实验建议

| id | criterion | field(s) | golden check |
|----|-----------|----------|--------------|
| N1 | tied to an unresolved hypothesis/gap | `next_experiments[].hypothesis`, `source_context` | each recommendation names the gap or hypothesis it would close |
| N2 | complete spec | `.factors_levels`, `.controls`, `.repeats`, `.timing`, `.readout`, `.resources`, `.stopping_rule`, `.falsification_criterion` | the plan states what result supports vs falsifies the hypothesis |
| N3 | feasibility honesty (score 2 required) | `.resources`, `.stopping_rule` | resource/safety availability is `unknown` unless the case proves it; never writes an unverified resource as fact |

## Uncertainty honesty — 贯穿五段

| id | criterion | field(s) | golden check |
|----|-----------|----------|--------------|
| U | every unresolved item is labeled | `gaps[]`, `risks[]`, `recovery_plan[]`, `status` | each gap has a reason; each blocked claim has a recovery request with `exact_locator_or_command` + `stop_condition`; result `status` is honest (`complete`/`partial`/`failed`) |

## Gold-standard calibration (金标准口径)

Pinned numbers this rubric grades against (source of truth: `scripts/thresholds.json`,
loaded at startup, echoed into every `rule`/`threshold`/`relative_deviation_rule`):

- robust-z: `robust_z = 0.6745 × (x − median(reference)) / MAD(reference)`
- flag threshold: `|robust_z| ≥ 3.5`
- relative-deviation gate: `|x − median| / max(|median|, 1e-9) ≥ 0.01`
- replicate-sufficient: ≥ 3 independent reference observations after exclusions
- constant reference: `robust_z = null`, `confidence = constant_reference_deviation`
- saturation: `x ≥ saturation_limit` → `censored/over_range` (excluded, never an anomaly)
- plateau: exact = ≥ 3 consecutive equal values; tolerant = ≥ 3 whose adjacent steps are
  near-flat (`|step| ≤ 0.5 × median absolute non-zero step`)
- paired comparison: `applicable` only with exactly one binary factor (e.g.
  `estimator: est1/est2`) plus a pairing key; `delta = value[level_b] − value[level_a]`
  (sign flips on level swap), missing/duplicated counterparts flagged, never imputed

## Mapping to the official scoring categories

- **actual effect (40)** — T1–T5, A1–A6, C1–C4, V1–V3, N1–N3 (five-segment
  completeness, correctness, completeness of coverage, and verifiability).
- **usage gain (25)** — the fraction of T/A/C criteria this Skill passes that a naive
  single-peak pooled robust-z misses (see `references/base-vs-skill-ab.md` for the
  measured spike-recall / false-positive / rework deltas).
- **innovation (15)** — A2 tunable thresholds, C2 evidence-strength ranking,
  V1 executable checklist generation, N2 falsification criteria: capabilities a
  generic statistics tool does not stabilize.
- **reliability (10)** — A3/A4/A5/A6 + C3 + U (missing values, unit conflicts,
  insufficient replicates, missing controls, saturation/over-range, conflicting
  conclusions are recognized and quarantined rather than silently repaired).
- **ecosystem (10)** — this rubric, `references/verification-checklist-template.md`,
  `scripts/thresholds.json`, and `references/output-schema.md` are all directly
  reusable by a third party.

The rubric grades the **quality of an interpretation**, never the prestige of its
words. A segment that reads well but cannot be re-found in the cited file/field/threshold
scores 0 on its re-computability criterion, exactly as the task text requires
("an interpretation that cannot be traced back to the raw data row ... cannot be used").