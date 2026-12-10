# Parameter table template (reusable)

> **What this is.** A directly reusable parameter table for an experimental plan.
> Fill one row per critical parameter. The `Range` and `Basis` columns are the
> minimum that makes a parameter *actionable*; without a unit and a range a
> parameter is a name, not a spec. `Over-range action` is what the plan does when
> a value falls outside the allowed range. Mark any missing value `unknown`/`not
> verifiable` instead of guessing a default.

Canonical markdown form:

| # | Parameter | Unit | Allowed range | Basis (manual / pilot / literature) | Source locator | Over-range action | Status |
|---|-----------|------|---------------|-------------------------------------|----------------|-------------------|--------|
| 1 | `{{name}}` | `{{unit}}` | `{{min–max}}` | `{{basis}}` | `{{file:page/section/table}}` | `{{stop / re-plan / expert}}` | `known` / `unknown` |

Equivalent CSV form (for tooling / batch import):

```csv
id,parameter,unit,min,max,basis,source_locator,over_range_action,status
1,{{name}},{{unit}},{{min}},{{max}},{{basis}},{{file:page/section/table}},{{stop|re-plan|expert}},known
```

## Columns explained

- **Parameter** — the named quantity (e.g. concentration, volume, temperature,
  incubation time, dose, sample size, budget, instrument capacity). A parameter
  with no operational meaning (only a label) is incomplete.
- **Unit** — SI or the unit given by the source. Never omit; "a.u." is acceptable
  only when the source itself is unitless.
- **Allowed range / min–max** — the finite domain from the case's `finite_domains`
  or the device/reagent specification. When the case gives no bound, write
  `unknown` and treat the parameter as `not_verifiable` for hard decisions.
- **Basis** — where the bound comes from: **device manual**, **pilot/pre-experiment**,
  **literature**, or **organizer contract**. This is the "参数依据" the rubric asks
  to be explicit about.
- **Source locator** — an exact `file:page/section/table` pointer, never a topic label.
- **Over-range action** — the concrete behavior when a planned value exceeds the
  domain: `stop` (disqualify), `re-plan` (choose a value inside the domain), or
  `expert` (forward to a human/ethics gate). This is the "超出区间的处置" the rubric
  asks for.
- **Status** — `known` (bound grounded in a source) or `unknown` (bound missing;
  harvested from nowhere).

## Derived-quantity ledger (arithmetic)

For any quantity derived from the parameter table, record the formula and the
recomputation so a reviewer can reproduce it independently:

| Derived quantity | Formula | Inputs (with units) | Result | Checker status (pass/fail/not_verifiable) |
|------------------|---------|---------------------|--------|-------------------------------------------|
| `{{e.g. dilution}}` | `{{C1·V1 = C2·V2}}` | `{{C1, V1, C2, V2}}` | `{{}}` | `{{}}` |
| `{{e.g. total samples}}` | `{{n × groups × replicates}}` | `{{}}` | `{{}}` | `{{}}` |
| `{{e.g. total duration}}` | `{{critical path incl. parallel}}` | `{{}}` | `{{}}` | `{{}}` |
| `{{e.g. total cost}}` | `{{Σ line items}}` | `{{}}` | `{{}}` | `{{}}` |
| `{{e.g. instrument capacity}}` | `{{runs × capacity per run}}` | `{{}}` | `{{}}` | `{{}}` |

The bundled `scripts/check_arithmetic.py` recomputes these same quantities; its
output goes to `/app/output/check-arith.json` and a `fail` must be repaired or
must disqualify the candidate. This template is the human-readable mirror of
that deterministic check, not a replacement for it.