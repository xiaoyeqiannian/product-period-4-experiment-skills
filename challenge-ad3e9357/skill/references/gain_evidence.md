# Mechanical gain probe (`scripts/gain_probe.py`)

Every pipeline run attaches `gain_evidence` and `efficiency` to `result.json`.
The probe is pure standard-library, offline, deterministic in its check counts,
and never calls a model or the network.

## Checks (7 total: 6 domain + 1 structural)

| id | kind | what it enforces |
|-|-|-|
| `identifier_normalization_consistent` | domain | every stored `normalized` identifier equals the value re-derived from its `raw` value |
| `family_evidence_grounded` | domain | every non-null `family_id` is grounded in its `family_evidence` or a normalized identifier, and `members_observed` is in range |
| `legal_status_grounded` | domain | legal status may be asserted as fact only with `evidence_tier: official_register` plus source and query date; `tier: none` cannot carry a non-unknown value |
| `claims_source_located` | domain | claim text without a source locator carries an `overreach_flag`; `location_present: true` always has a locator; version overreach is reflected at `claim_scope` level |
| `authorization_withheld` | domain | non-green sources without `claim_text` permission expose no claim text; red sources become `permission_denied`, have `can_display: false`, and leak no title/abstract/applicant/classifications/priorities/relations |
| `query_routing_consistent` | domain | every `matched_queries` entry references an existing query; `matched_candidate_ids` and `hit_count` agree with candidate routing |
| `contract_fields_present` | structural | `case_id` and every declared `_output_contract_fields` name exist on the result |

## Normal vs degraded

- **normal** — all 7 checks applied (`normal_summary.checks_applied == 7`).
- **degraded** — the 6 domain checks are ablated, only
  `contract_fields_present` remains (`degraded_summary.checks_applied == 1`);
  `delta_normal_minus_degraded.checks_applied == 6`.
- Each clean check reports `passed: true` and zero violations. A clean result
  with a real violation reports it honestly in `checks[].violations` and
  `normal_summary.violations` (never silently hidden).

## Pollution counterexamples (6, one per domain check)

On six deep copies of the same result, one synthetic corruption is injected per
domain check:

1. `tampered_norm_number` — a stored normalized identifier changed to a value
   that no longer matches its raw value;
2. `ghost_family` — a family id with no grounding evidence;
3. `cleared_legal_status` — an active legal status asserted without source,
   query date or evidence tier;
4. `cleared_claims` — claim text emitted with no source locator and no
   overreach flag;
5. `redacted_claim_leak` — claim text re-exposed on a restricted source;
6. `broken_query_route` — a candidate routed to a non-existent query id.

For each case the report records `clean_violations`, `polluted_violations`,
`normal_violation_delta`, `degraded_check_applied`, `degraded_violations`,
`detected_by_normal` and `missed_by_degraded`. In normal operation
`caught_by_normal_mode == injected == 6`,
`missed_by_degraded_mode == 6` and `all_caught: true`.

## Efficiency block

`result.efficiency` records deterministic script-level `counts`
(`files_ingested`, `unreadable_files`, `candidates`, `patent_records`,
`literature_records`, `queries`, `checks_total`, `checks_domain`,
`checks_structural`, `pollution_cases`), plus `offline_only: true`,
`script_model_requests: 0`, `script_network_calls: 0`. Wall-clock timings are
intentionally not written into `result.json` so repeated runs stay
byte-identical.

## Honest boundary

This is a **validation-layer** normal-vs-degraded comparison on copies of this
run's result and synthetic pollution copies. It is **not** a platform
"base Agent vs 参赛 Skill" comparison, does not replace the platform's own paired
evaluation, and a clean result with zero violations means there was no
violation to catch — not that gain against a base Agent is zero. The platform
evaluation remains the only source of official scores.

## Standalone invocation

`run_pipeline.py` and `build_result.py` attach the probe automatically, so the
single command is enough. To inspect or recompute later:

```bash
python3 scripts/gain_probe.py --result /app/output/result.json --emit-into
python3 scripts/gain_probe.py --result /app/output/result.json --ablate all
```

`--ablate all` reports the degraded-mode view only (exit 0 diagnostic), while
normal mode exits non-zero if a clean violation remains or a pollution case was
not caught by the normal validator.
