# Cause-hypothesis menus (morphology-appropriate priors)

`scripts/interpret.py` never asserts a cause it has not read. Instead of shipping a
non-committal `cause_not_yet_determined`, it detects the extractor's structural
morphology and, for each flagged object, emits a **ranked, testable cause-hypothesis
menu**. Every candidate is a hypothesis — `confidence: unknown`,
`status: hypothesis_requires_source_confirmation` — ordered data-handling-first, with
`support` (numeric fact + morphologic signature), `counterevidence`, `confounders`,
`causation_risk`, `exclusion_evidence`, and a `discriminating_check` that names the
exact record to read to confirm or refute it.

The runtime model takes this menu, reads `/app/output/source_evidence.md` and the
shipped files, then **promotes** the source-supported candidates (citing the exact
sheet/table/figure/section/page) and **demotes** the rest. It never leaves
`cause_not_yet_determined` when the source provides context, and never promotes a
candidate the source does not state.

The deterministic engine adds one bounded, honest promotion before the model ever
runs: when a candidate's `source_grounding` excerpt literally contains a
mechanism/cause phrase ("caused by", "due to", "failure", "contamination",
"misrecording", "artifact", …), it sets
`support_tier: "source_states_a_cause"` and raises `confidence` to
`"confidence_grounded"` / `status` to `"source_supported_hypothesis"` — still a
hypothesis, never an asserted cause. A bare deviation label ("outlier"/"spike"/
"drop"/"drift"/…) does **not** promote: it sets `deviation_stated: true` and keeps
`support_tier: "source_confirms_non_trivial_deviation_only"` with `confidence:
"unknown"`. When the excerpt merely mentions the flagged object (no mechanism and
no deviation term), it also stays `source_confirms_non_trivial_deviation_only` /
unknown. This distinguishes "the source states why this object's deviation
occurred" from "the source only says it looks wrong (outlier/spike/…)" from "the
source only names this object", without ever reading meaning into text the source
does not state.

## Morphology signal (structural only)

| Morphology | Structural signal (set by `extract.py`) | Example domain shapes it fits |
|-|-|-|
| `trace_cohort` | multiple series each keyed by trace/curve ID, `reference_ids == ["cohort"]` | a cohort of raw bending/force traces |
| `fold_grouped` | series carry a `group` key (fold/estimator) with per-group `reference_ids` | a 5-split / 2-estimator computational experiment |
| `sheet_pooled` | series carry a `sheet` locator and an `.xlsx`/`.xls` `source_file` | a multi-sheet workbook bound to a paper |
| `generic` | none of the above | any single-series / unstructured numeric case |

The detector reads only these structural keys — never a domain sample name or a
numeric value — so no case-specific answer is hard-coded.

## Menus (data-handling-first ordering)

### trace_cohort
1. **data_handling_or_recording_artifact** — single-trace deviation with neighbours at baseline. Check: raw trace + acquisition/instrument log; does the value appear in the raw acquisition with neighbours normal?
2. **specimen_level_variation** — geometry/preparation/material difference. Check: specimen metadata + independent re-measurement of the same specimen.
3. **run_or_calibration_drift** — run-order/calibration shift. Check: run order + calibration/QC record; do run-order neighbours share the shift?

### fold_grouped
1. **data_leakage_or_split_artifact** — train/test overlap or per-fold class imbalance. Check: split definition + per-fold class distribution.
2. **fold_intrinsic_difficulty** — the fold is genuinely harder. Check: per-class error in the flagged fold vs others.
3. **estimator_configuration_difference** — estimator/seed difference. Check: estimator config/seed + matched re-run.
4. **labeling_or_preprocessing_error** — mislabeled / inconsistently preprocessed samples. Check: fold samples/labels + preprocessing steps.

### sheet_pooled
1. **per_sheet_condition_or_timepoint_effect** — a sheet-bound condition/timepoint. Check: paper figure/table + sheet header labels.
2. **per_sheet_recording_or_provenance_error** — formula-vs-displayed or lineage error. Check: raw cell + sample/condition labels.
3. **instrument_or_run_drift** — assay/instrument run drift. Check: instrument/run log + run order.

### generic
1. **data_handling_or_recording_artifact** — single-observation artifact. Check: raw value/unit/neighbours.
2. **genuine_between_group_effect** — a real group/condition difference. Check: source text/table for the flagged group.
3. **run_or_batch_drift** — run/batch order drift. Check: run/batch order + neighbours.

`verification_plan` mirrors each menu with a per-morphology provenance confirmation
step, and `next_experiments` / `experimental_plan` propose the corresponding
discriminating re-measurement or re-run. All three remain honest: resources, safety,
and approval are marked `unknown` unless the source proves them.