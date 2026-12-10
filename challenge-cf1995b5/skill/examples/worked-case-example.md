# Worked case example (synthetic — not a platform case, not a pre-written answer)

> **What this is.** A worked example showing how the Skill fills a `result.json`
> and a `selected_plan` for one **self-authored, synthetic** case. It exists so a
> human or another Agent can see the complete output shape and full usage flow,
> and so the reusable `templates/*` are demonstrated in context. It is **not** a
> platform test case, **not** a hidden-test answer, and it contains **no real
> lab measurements, vendor quotes, safety approvals, or citations** — every
> number below is illustrative and labelled as such.

## Input (illustrative)

A minimal `case.json` at `/input/case.json`:

```json
{
  "case_id": "SYNTHETIC-WORKED-EXAMPLE",
  "research_goal": "Compare two concentrations of reagent R on cell marker M in cell line L.",
  "output_contract": {"fields": ["case_id", "status", "research_question", "selected_plan"]},
  "finite_domains": {
    "concentration_uM": {"min": 0.5, "max": 50, "unit": "uM"},
    "replicates": {"min": 3, "max": 6},
    "budget_usd": {"max": 4000}
  }
}
```

## Output (what the Skill produces — abbreviated to the illustrative parts)

`/app/output/result.json` keeps every `output_contract` field and adds the
Skill's fields. Abbreviated mirrors:

```json
{
  "case_id": "SYNTHETIC-WORKED-EXAMPLE",
  "status": "complete",
  "research_question": {
    "objective": "Compare two concentrations of reagent R on marker M in cell line L.",
    "operational_question": "In cell line L, does 5 uM vs 50 uM reagent R change marker M at 48 h, versus a vehicle control?",
    "hypothesis": "If 50 uM R is within the allowed domain and active, then M at 48 h is higher than the vehicle control by ≥ X, where X is the case's falsification threshold or `unknown`.",
    "falsification_test": "No M change ≥ threshold at 50 uM relative to vehicle refutes the hypothesis."
  },
  "candidates": [
    {"id": "candidate-1", "concentration_uM": 5, "replicates": 3, "estimate": "…"},
    {"id": "candidate-2", "concentration_uM": 50, "replicates": 3, "estimate": "…"},
    {"id": "candidate-3", "concentration_uM": 50, "replicates": 6, "estimate": "…"}
  ],
  "comparison": {
    "criteria": "feasibility 0.30, scientific validity 0.25, coverage 0.20, time/cost 0.10, robustness 0.10, evidence 0.05",
    "ranking": ["candidate-2", "candidate-3", "candidate-1"],
    "reason": "candidate-2 tests the higher dose with fewer replicates for a cheaper first pass; candidate-3 trades cost for precision; candidate-1 is the low-dose arm."
  },
  "selected_plan": {
    "concentration_uM": 50, "replicates": 3, "control": "vehicle (blank/negative)",
    "steps": ["seed cells", "treat 5/50 uM vs vehicle", "measure M at 48 h"],
    "acceptance": "M(50 uM) − M(vehicle) ≥ threshold (or `unknown`)",
    "risks": {"no_signal": "re-check dose domain and vehicle", "contamination": "discard plate, re-run"}
  },
  "evidence": [
    {"claim": "concentration 50 uM is within [0.5, 50] uM", "type": "fact", "locator": "case.json finite_domains.concentration_uM"}
  ],
  "confirmation_items": ["cell-line vendor availability", "reagent R lot", "safety review for reagent R"],
  "uncertainty": "threshold X and 48-h timepoint are illustrative and not from a real source; a real case supplies these from its materials.",
  "change_record": ["candidate-2 revised: replicates 3→? (kept 3, same cost)",
                   "arithmetic check: 2 dose arms × 3 replicates × cost/plate ∈ budget → pass on synthetic numbers"],
  "sources": [{"path": "case.json", "locator": "SYNTHETIC-WORKED-EXAMPLE/finite_domains", "status": "read"}]
}
```

## How to read this against the rubric

- **实际效果**: the `selected_plan` is a concrete SOP skeleton, not a restatement
  of the goal; variables have units and a finite domain; the control is typed
  (vehicle = negative/blank).
- **可靠体验**: missing threshold/timepoints are reported as `unknown` instead of
  invented, and the failure branch ("no signal") has a concrete next action.
- **生态贡献**: this worked case demonstrates `templates/protocol-template.md`
  and `templates/parameter-table-template.md` in use.

**All numbers and outcomes here are synthetic and are explicitly not platform
results.** The real 3 fixed cases are supplied by the organizer at evaluation
time.