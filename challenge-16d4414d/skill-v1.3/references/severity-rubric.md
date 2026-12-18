# Severity and revision rubric (normative)

| Severity | Observable trigger | Typical revision_cost |
|-|-|-|
| `critical` | reverses or invalidates a central conclusion; main inference uninterpretable; reproducibility impossible from what is reported | `wording` (claim reversal) or `new data` |
| `major` | materially weakens a central claim; a key objective goes unanswered; a consequential method/evidence mismatch | `additional analysis` or `citation/source` |
| `minor` | localized, does not change the central conclusion, repairable by clarification or bounded wording | `wording` |
| `suggestion` | strengthening with no demonstrated defect; never reported as an error | `wording` or `unknown` |

`revision_cost` vocabulary: `wording` · `citation/source` · `additional analysis` · `new data` · `unknown`.

Rules:
- Do not label every finding `major`; if two findings share a severity, they must still share the same trigger class above.
- A finding that cannot be located in the manuscript is downgraded to `待复核`, not raised in severity.
- An intentionally labelled control, assumption, quotation, or already-acknowledged limitation is not a defect.
