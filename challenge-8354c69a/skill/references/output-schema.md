# Output schema (runtime guidance)

`result.json` preserves every key in the input `output_contract` and adds the fields listed in `SKILL.md`. The following shapes make claims independently checkable.

- `case_id` is copied exactly from the input case and must be a real identifier. Reject placeholders such as `EXAMPLE-*` and `runtime-assigned`.

- `anomalies[]`: `{anomaly_id, dimensions, observed, reference, threshold, rule, deviation, evidence_locators, confidence, status}`. Use `status=not_assessable` with `reason` when fewer than 3 reference observations exist, MAD is zero, or no control/repeat is available.
- Replicate sufficiency is reproducible: report the independent reference count after excluding missing/flagged values, and treat counts below 3 as insufficient for robust anomaly assessment.
- `cause_analysis[]`: `{rank, candidate, category, support, counterevidence, confounders, causation_risk, exclusion_evidence, confidence, discriminating_check}`.
- `verification_plan[]`: `{id, source_locator, expected_observation, pass_fail_rule, owner_or_expertise, follow_up}`.
- `recovery_plan[]`: `{request, exact_locator_or_command, expected_observation, fallback, owner, stop_condition}`.
- `risks[]`: `{risk_type, evidence, impact, mitigation, owner, residual_uncertainty}`.
- `next_experiments[]`: `{hypothesis, factors_levels, controls, repeats, timing, readout, resources, stopping_rule, falsification_criterion}`.
- `experimental_plan[]`: `{hypothesis, variables, controls, steps, parameters, resources, interpretation_standard}`. `steps` is ordered and each parameter retains its source unit and locator. Use an empty list plus a recovery reason when the supplied case cannot support an executable plan.

Every numeric value carries its source unit and locator. Missing values remain missing. Status values are `complete`, `partial`, or `failed` at the result level.
