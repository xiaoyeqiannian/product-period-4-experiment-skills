# Severity and revision rubric (normative)

| Severity | Observable trigger | Typical revision_cost |
|-|-|-|
| `critical` | reverses or invalidates a central conclusion; main inference uninterpretable; reproducibility impossible from what is reported | `wording` (claim reversal) or `new data` |
| `major` | materially weakens a central claim; a key objective goes unanswered; a consequential method/evidence mismatch | `additional analysis` or `citation/source` |
| `minor` | localized, does not change the central conclusion, repairable by clarification or bounded wording | `wording` |
| `suggestion` | strengthening with no demonstrated defect; never reported as an error | `wording` or `unknown` |

`revision_cost` vocabulary: `wording` · `citation/source` · `additional analysis` · `new data` · `unknown`.

## revision_cost binding

`revision_cost` names the primary step that resolves the finding, not the cheapest incidental edit:

- `wording`: rewrite or downgrade the claim sentence; the evidence already exists.
- `citation/source`: supply the correct citation, or replace/edit the citation-dependent sentence using a source that is identified.
- `additional analysis`: run a new analysis on existing data (for example an interaction test, sensitivity analysis, or corrected estimate).
- `new data`: collect or generate data not available in the manuscript.
- `unknown`: the needed evidence or effort cannot be determined from the supplied material.

If a recommendation contains multiple steps (for example reword a conclusion and add a new analysis), name the steps in `recommendation` and bind the cost label to the step the finding depends on. Never label a finding `wording` when the claim itself needs new data or a new analysis to stand, and never label it `new data` when only the sentence wording is unsupported.

## What a revision must contain

- `wording`: quote or clearly mark the ready-to-paste replacement sentence/paragraph in the task's output language; it must remove the unsupported claim strength while keeping every still-supported conclusion. When a revised abstract/summary is requested, provide the complete replaceable text in a permitted field.
- `citation/source`: name the claim that needs support and what the cited source must actually show; if the correct source is already supplied, point to its locator.
- `additional analysis`: name the exact analysis (comparison, outcome, model/test, sensitivity or interaction check) and what result would resolve the finding; do not run it yourself.
- `new data`: name the data item or measurement needed and why existing reported numbers cannot settle the claim.
- `unknown`: state what must be checked first to choose among the above.

Do not introduce a new number unless it appears in the supplied material or is clearly marked as illustrative phrasing.

## Rules

- Severity follows the defect's impact on the argument, not its position in the paper; do not downgrade because the sentence appears in a secondary-looking section, or upgrade just because it is prominence.
- Do not label every finding `major`; if two findings share a severity, they must still share the same trigger class above.
- A finding that cannot be located in the manuscript is downgraded to `待复核`, not raised in severity.
- An intentionally labelled control, assumption, quotation, or already-acknowledged limitation is not a defect by itself. A disclosed limitation does not excuse an overclaim in the abstract or conclusion; check that claim separately.
- A single severe defect may be the only finding; output need not fill every severity level.
