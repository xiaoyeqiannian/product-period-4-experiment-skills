# Experimental protocol template (reusable)

> **What this is.** A directly reusable fill-in template for one executable
> experimental protocol. Replace every `{{…}}` placeholder with content grounded
> in the case materials; delete a row/section only if the case explicitly says it
> does not apply, and say so. A completed template plus `result.json` is what the
> Skill produces as `selected_plan`. It is a **planning artifact**, not a record
> of work already performed, and not a substitute for lab safety/ethics review.

| Field | Value |
|-------|-------|
| `case_id` | `{{copy exactly from /input/case.json}}` |
| Plan version | `{{candidate id, e.g. candidate-2 (revised)}}` |
| Prepared at | `{{ISO timestamp}}` |
| Status | `complete` / `partial` / `failed` |
| Prepared by | Skill (source-grounded), `{{model/runtime if observable}}` |

## 1. Research question and falsifiable hypothesis

- **Objective (verbatim):** `{{the user's stated objective, quoted}}`
- **Operational question:** `{{population/material + intervention + comparator + outcome + time window}}`
- **Hypothesis (falsifiable):** `{{if … then … , with the measurement that would refute it}}`
- **Falsification test:** `{{the observation that would reject the hypothesis}}`
- **Unknowns to resolve:** `{{list; mark `unknown` rather than guessing}}`

## 2. Variables (operational definitions)

For each variable fill one row. A variable that has only a name and no
measurement/unit/range is **not operational** and must be marked incomplete.

| Role | Variable | Operational definition | Measurement method | Unit | Allowed range | Source locator |
|------|----------|------------------------|--------------------|------|---------------|----------------|
| Independent | `{{}}` | `{{intervention and set values}}` | `{{instrument/procedure}}` | `{{}}` | `{{min–max}}` | `{{file:page/section/table}}` |
| Dependent | `{{}}` | `{{what is measured when}}` | `{{}}` | `{{}}` | `{{}}` | `{{}}` |
| Confounder | `{{}}` | `{{how it could bias the outcome}}` | `{{how it is measured/controlled}}` | `{{}}` | `{{}}` | `{{}}` |

## 3. Controls (each mapped to the confounder it removes)

A blank/negative control alone is not sufficient when a positive control exists
in the case. Fill one row per control.

| Control | Type (blank/negative/positive/dose-gradient) | Confounder it removes | Expected result and what an unexpected result means |
|---------|----------------------------------------------|----------------------|-----------------------------------------------------|
| `{{}}` | `{{}}` | `{{}}` | `{{}}` |

## 4. Equipment and materials

| Item | Model / specification | Range or grade | Reagent/catalog | Replaceable? (Y/N + alternative) | Source locator |
|------|-----------------------|----------------|-----------------|----------------------------------|----------------|
| `{{}}` | `{{}}` | `{{}}` | `{{}}` | `{{}}` | `{{}}` |

## 5. Step-by-step SOP

Each step binds quantities, replicates, device/settings, duration, dependencies,
and the acceptance criterion for moving on. Keep the `checkpoint` row for any
step whose failure changes the rest of the plan.

| # | Step | Quantities / replicates | Device / settings | Duration | Depends on | Acceptance criterion |
|---|------|-------------------------|-------------------|----------|------------|----------------------|
| 1 | `{{}}` | `{{}}` | `{{}}` | `{{}} | – | `{{}}` |
| … | `{{checkpoint}}` | `{{}}` | `{{}}` | `{{}}` | `{{}}` | `{{observable threshold}}` |

## 6. Parameter ranges

| Parameter | Unit | Allowed range | Basis (device manual / pilot / literature) | Exceed-range action | Source locator |
|-----------|------|---------------|--------------------------------------------|---------------------|----------------|
| `{{}}` | `{{}}` | `{{min–max}}` | `{{}}` | `{{stop / re-plan / expert}}` | `{{}}` |

## 7. Schedule and cost

- **Total duration:** `{{sum of the critical path, incl. parallel branches}}`
- **Parallel vs serial:** `{{which steps can overlap and which cannot}}`
- **Sample/batch count:** `{{n per group × groups × replicates, with source or `unknown`}}`
- **Itemized cost:** `{{line items}}` → **Total:** `{{}}`  vs **Budget:** `{{}}`  → `within / over (repair required)`
- **Booking windows:** `{{resource + available window + consequence if missed}}`

## 8. Decision rule and analysis

- **Primary endpoint:** `{{}}`
- **Analysis method:** `{{}}`
- **Acceptance / falsification threshold (quantitative):** `{{or `unknown`}}`
- **Replicate type and n:** `{{biological vs technical, n, with source or `unknown`}}`
- **Allocation / randomization / blocking:** `{{}}`
- **Blinding:** `{{applied / not applicable + why}}`
- **Prespecified exclusions:** `{{}}`

## 9. Risks, exceptions, and alternatives

| Failure mode | Observable trigger | Stop point | Owner / escalation | Alternative path |
|--------------|--------------------|------------|--------------------|------------------|
| contamination | `{{}}` | `{{}}` | `{{}}` | `{{}}` |
| no signal | `{{}}` | `{{}}` | `{{}}` | `{{}}` |
| low yield / poor reproducibility | `{{}}` | `{{}}` | `{{}}` | `{{}}` |
| sample shortage | `{{}}` | `{{}}` | `{{}}` | `{{}}` |

## 10. Evidence (source locators and claim type)

| Claim | Type (fact/inference/assumption/unknown) | Source locator | Supporting excerpt or calculation |
|-------|------------------------------------------|----------------|-----------------------------------|
| `{{}}` | `{{}}` | `{{file:page/section/table}}` | `{{quoted or the arithmetic}}` |

## 11. Confirmation items (do not present as completed facts)

- Safety review: `{{pending / not required + basis}}`
- Ethics review: `{{pending / not required + basis}}`
- Equipment availability / booking: `{{pending}}`
- Reagent availability: `{{pending}}`
- Expert confirmation: `{{the specific decision still required}}`