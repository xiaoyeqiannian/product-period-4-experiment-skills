# result.json field template (for `bounded-experimental-parameter-optimizer`)

This is a copy-ready skeleton, not a case answer. Every value must be replaced
with source-grounded or explicitly calculated content. Field names marked
`(contract)` come from the case's `output_contract` and must be copied verbatim;
the rest are the named checks that `scripts/validate_result.py` enforces.

```json
{
  "case_id": "copied from /input/case.json, never EXAMPLE-* or runtime-assigned",
  "status": "complete | partial | failed",
  "input_identity": {
    "case_id": "...",
    "materials": [
      {"path": "relative/path.pdf", "type": "pdf", "size_bytes": 12345,
       "sha256": "recomputed value, not a memory or planning value", "read_status": "parsed|failed|unsupported"}
    ]
  },
  "plan": {
    "research_question": "...",
    "hypothesis": "...",
    "variables": {"independent": [], "dependent": [], "control": []},
    "parameter_table": [
      {"name": "temperature_C", "value": 60, "unit": "C",
       "feasible_range": [20, 60], "step": 5, "rationale": "...",
       "evidence_ref": "evidence[0]"}
    ],
    "selection_rule": "lexicographic: feasibility, then case objective, then budget",
    "procedure": ["..."],
    "resources": {"equipment": [], "materials": [], "samples": 0},
    "schedule": {"rounds": 2, "duration": "..."},
    "cost_model": {"unit_prices": {}, "budget_cap": 12, "currency": "..."},
    "acceptable_response_degradation": "max 5% drop from unconstrained optimum, justified by budget cap",
    "response_metrics": [
      {"name": "conversion", "unit": "%", "measurement_method": "GC, one reading per run",
       "acceptance_threshold": ">= 70% at n=3",
       "response_model": "historical_fit | surrogate | empirical_rule",
       "uncertainty": "range/confidence/residual; say so explicitly when the basis is an empirical rule"}
    ],
    "stop_criteria": "must bind to a finite declared budget cap or round limit",
    "next_experiment": "exact next point if the first run is inconclusive"
  },
  "search_strategy": {
    "method": "grid | sequential | bayesian | staged_screening",
    "justification": "...",
    "initial_points": [], "points_per_round": 3,
    "adaptation_rule": "...", "stopping_rule": "...", "budget_cap": 12
  },
  "comparison": [
    {"id": "must match a supplied candidate-plan version",
     "feasibility": "feasible | infeasible",
     "violated_rule": "required when infeasible",
     "response": "number | unknown | conditional: ...",
     "calculation": "formula + named inputs + units",
     "samples": 0, "duration": "...", "booking_usage": "...", "cost": 0}
  ],
  "evidence": [
    {"claim": "...", "path": "relative/path", "hash": "freshly recomputed sha256",
     "locator": {"page": 1, "section": "...", "line": 12},
     "excerpt": "text that the locator actually contains"}
  ],
  "evidence_status": [{"claim": "...", "status": "supported|conditional|insufficient|conflicting|unreadable"}],
  "risks_and_exceptions": [
    {"kind": "empty_domain|conflict|missing_data|device_error|metric_disagreement|insufficient_permission",
     "detected": true, "action": "downgrade|pause|escalate|stop", "detail": "..."}
  ],
  "confirmation_items": [{"item": "safety/equipment/ethics/expert sign-off", "status": "pending", "why": "..."}],
  "uncertainty": "...",
  "assumptions": ["..."],
  "change_log": [{"at": "...", "change": "..."}],
  "failures": [{"kind": "parser|device|runtime", "preserved_error": "..."}],
  "reproducibility": {"command": "...", "inputs_hash": "...", "rerun_notes": "..."},
  "validation": {"passed": false, "recomputed_at_runtime": false, "checks": ["..."]},
  "empty_domain_proof": {
    "per_candidate": {
      "plan-A": "temperature 90 C violates the device 20-80 C bound",
      "plan-B": "catalyst X at residence 20 min violates the mutual-exclusion rule",
      "plan-C": "pairwise conflict: target 70 C vs M2 limit 60 C"
    }
  }
}
```

## Hard rules the validator enforces

1. `case_id` equals the case's id and is not a placeholder.
2. Every `output_contract` field exists.
3. Each `evidence.hash` equals a fresh SHA-256 of the file at `evidence.path`
   (resolved under the input root), and `locator` resolves to `excerpt`.
4. Every supplied candidate version appears exactly once in `comparison`;
   infeasible candidates name the violated rule.
5. Every `parameter_table[*].value` lies inside its `feasible_range`, and — when
   the case declares `parameter_bounds` (or `constraints.parameters`) — inside
   those source bounds too. A wider self-declared range is not sufficient.
   When the case declares `mutual_exclusions` (or
   `constraints.mutual_exclusions`), no recommended value may satisfy a rule's
   `when`/`if` condition either; the same exclusions are checked against
   `plan.parameter_table`, not only against candidate `parameter_values`.
6. When the case declares per-candidate `source_feasibility`, the `comparison`
   label matches it; relabelling a source-infeasible candidate as `feasible` is a
   failure.
7. Every `comparison[*].response` is `unknown`, conditional, or a number with a
   `calculation` reference; every `response_metrics[*]` has a `response_model`
   plus a unit, a measurement method, and an uncertainty (the latter may sit
   beside `response_model` or nested inside it as an object).
8. A non-empty domain has a lexicographic `selection_rule`, `stop_criteria`,
   `next_experiment`, and a numeric finite `budget_cap` (or max-runs/round
   limit). `stop_criteria` must be paired with that finite cap or the check
   fails; a prose-only stop rule with no numeric cap is not accepted.
9. `evidence_status` tokens come only from `supported`, `conditional`,
   `insufficient`, `conflicting`, `unreadable`.
10. If any check FAILs, `validation.passed` must be `false`.

## All-infeasible anti-shortcut

An all-infeasible `comparison` is valid **only** when the source bounds admit no
candidate, and each candidate must name the pairwise conflicting constraints
that eliminate it. Provide `empty_domain_proof` as an **object** whose
`per_candidate` map (or a `conflicts`/`eliminations` list of objects carrying
`id`, `candidate`, or `candidate_id` plus `reason`/`conflict`/`rule`) gives a
non-empty eliminating reason for **every** candidate id in `comparison`; the
presence of the key alone, or a non-object string, is a validation failure. At
least one genuinely feasible candidate must be marked `feasible` whenever the
domain is non-empty. Prefer an honest `partial` with the smallest relaxation
over a fabricated feasible point.
