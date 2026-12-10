# Experimental results interpretation and anomaly analysis

A mountable Agent **Skill** that turns a folder of raw experimental results — tables,
curves, workbook sheets, PDF papers, MATLAB exports — into a **provenance-preserving
five-segment interpretation**. It reads the actual files under `/input`, never a
pre-extracted answer layer, and returns, per case:

1. **Trend** — direction, baseline/reference, absolute & relative change, turning
   points, plateaus, deviation from comparator.
2. **Anomaly** — located to the exact dimension present (sample / batch / channel /
   well / time / instrument run / replicate / trace), with observed value, reference,
   robust-z, relative deviation, threshold, and rule.
3. **Possible cause** — a **ranked, testable hypothesis menu** (data-handling first),
   each with supporting evidence, counter-evidence, confounders, `causation_risk`,
   `exclusion_evidence`, and a `discriminating_check` naming the exact record to read.
4. **Verification** — numbered checks another person can execute, naming the exact
   file/field/log, expected observation, pass/fail rule and owner.
5. **Next experiment** — tied to an unresolved hypothesis, with factor/levels,
   controls, repeats, readout, resources, stopping rule and falsification criterion.

It ships no prepared answers and no test cases. The same input to a base agent and to
the Skill-attached agent is the platform's job; this repo only carries the Skill and
its resources.

## Default deterministic method

The engine is deterministic and source-grounded; the model only confirms or refines
drafts against verbatim excerpts.

- **Anomaly rule** (default, tunable without editing code): `robust_z = 0.6745 * (x -
  median(reference)) / MAD(reference)` with flag threshold `|robust_z| >= 3.5`,
  combined with a relative-deviation gate `|x - median| / max(|median|, 1e-9) >= 0.01`
  so a tiny absolute deviation inside a near-constant reference is normal
  fluctuation, not an anomaly. Both constants live in `scripts/thresholds.json`.
- **Reference sufficiency**: an anomaly is only assessed when at least 3 independent
  reference observations remain after excluding missing / flagged / quarantined /
  censored values; otherwise `status: not_assessable` with the exact reason and a
  `recovery_plan` entry.
- **Zero-MAD reference**: a constant reference is not refused — any value differing
  from the constant center is localized as a descriptive deviation
  (`confidence: constant_reference_deviation`, `robust_z: null`).
- **Saturation / over-range**: a reading at or above a declared `saturation_limit`
  is marked `censored/over_range`, excluded from the MAD reference, and reported in
  `anomaly_assessments[].censored` plus a `recovery_plan` entry, without masking a
  genuine sub-limit anomaly.
- **Cause promotion is candidate-specific**: only a mechanism that literally supports
  the particular hypothesis raises it to `confidence: confidence_grounded` / still-a-
  hypothesis. A mechanism elsewhere in the same excerpt does not promote every menu
  item. Explicit refutation demotes the candidate and is retained as counterevidence.
  Recovery advice and bare deviation labels keep `confidence: unknown`.

## Typical interpretation patterns (morphologies it recognizes)

`extract.py` detects the source's structure and adapts reference grouping, so the
interpretation is per-case rather than a fixed template:

| Morphology | Structural signal | What it changes |
|-|-|-|
| `trace_cohort` | many series keyed by a trace/curve ID, reference `["cohort"]` | a cohort of raw bending/force traces is compared trace-vs-cohort |
| `fold_grouped` | series carry a `group` (fold/estimator) key with per-group reference | grouped accuracy matrices are referenced within fold/estimator, not pooled |
| `sheet_pooled` | series carry a `sheet` locator and an `.xlsx`/`.xls` source | a multi-sheet workbook is read per sheet; when a co-located paper's text/caption literally names a sheet, `evidence` records a bounded source-quoted text-level sheet↔paper correspondence (both locators), while table/figure-number mapping stays unknown and unmatched sheets remain `unknown` |

## Reusing the resources

- **Tune thresholds** without touching code: edit `scripts/thresholds.json`
  (`robust_z_threshold`, `min_relative_deviation`). `interpret.py` loads them at
  startup and reflects them in every emitted `threshold`/`rule`/
  `relative_deviation_rule` string, so a re-tune is self-documenting.
- **Cause-hypothesis menu**: `references/cause-hypotheses.md` is the
  morphology-appropriate prior used by `interpret.py`; add a new shape by extending
  the morphology table and its structural signal in `extract.py`.
- **Output contract**: `references/output-schema.md` is the full field reference for
  `result.json` and `interpretation.md`; use it to add a consumer or to audit a
  rendered result.
- **Entry point**: `scripts/run.py --input /input/case.json --output
  /app/output/result.json` (see the "Minimal invocation example" in `SKILL.md`). It
  reuses `interpret.py` and `extract.py`, so a case shipping a workbook or `.mat`
  export is read end-to-end, and it also writes deterministic preview files
  (`preview.pdf` + `preview.png` + `preview_anomalies.json`) so the conclusions can
  be inspected and machine-checked without re-running the numbers.
- **Regress locally**: `scripts/self_test.py` (deterministic engine) and
  `scripts/extract_self_test.py` (extractor) both exit non-zero on any failed check.
- **Fair base-vs-skill A/B**: `references/base-vs-skill-ab.md` quantifies, against the
  three local same-structure cases, a naive single-peak pooled robust-z vs this Skill on
  spike recall / whole-class false positives / rework items. Both arm definitions and
  the self-contained recompute recipe live in that file (shipped scripts only).
- **Reusable scoring rubric**: `references/scoring-rubric.md` grades the five segments
  (trend / anomaly / cause / verification / next-experiment) against the same pinned
  numbers the engine uses, so a third party can score an interpretation without
  re-deriving the method.
- **Reusable review checklist**: `references/verification-checklist-template.md` is a
  fill-in-per-case checklist that turns "can a second person re-verify the conclusions"
  into a mechanical, repeatable task (one row per executable `result.json` field).

## Files

```
SKILL.md                            # operating contract, output quality gate, invocation
scripts/interpret.py                # deterministic trend / anomaly / cause / verification engine
scripts/extract.py                  # CSV/TSV/JSON/xlsx/MATLAB/.m/PDF reader (schema-agnostic)
scripts/run.py                      # end-to-end entry point (/input -> /app/output)
scripts/render_preview.py           # deterministic PDF/PNG (+SVG fallback) preview renderer
scripts/thresholds.json             # robust_z_threshold, min_relative_deviation
scripts/self_test.py                # engine self-test
scripts/extract_self_test.py        # extractor self-test
references/output-schema.md         # result.json + interpretation.md field reference
references/cause-hypotheses.md      # ranked cause-hypothesis menus per morphology
references/worked-example.md        # annotated end-to-end walkthrough (illustrative, engine-generated)
references/base-vs-skill-ab.md      # digital naive-vs-skill A/B (recall / false positives / rework)
references/scoring-rubric.md        # five-segment scoring table + gold-standard calibration
references/verification-checklist-template.md # reusable per-case review checklist
examples/illustrative-case/case.json # shipped illustrative input (not an official case)
README.md                           # this file
GITHUB_URL.txt                      # public repository link (first line)
```

## Dependencies

- **Runtime**: Python **3.9+**, standard library only for the deterministic engine
  (`interpret.py`, `run.py`, `render_preview.py`, `self_test.py`).
- **Extractor / preview (optional readers, used only when installed and degrade
  gracefully with the actual reader recorded in `extraction_method` / `degraded`)**:
  `pandas` + `openpyxl` (xlsx/xls displayed values), `numpy`/`scipy`
  (MATLAB `.mat`), `pypdf`/`fitz`/`pdfplumber` (PDF text), `matplotlib`
  (PDF/PNG preview rendering). When a reader is absent, the source is read by a
  stdlib fallback where possible, and the report says which reader produced the text,
  never assuming a reader by filename or label.

## Limitations (stated honestly in every output)

- The deterministic engine analyzes **numeric series**; a PDF is read as a source
  document for verbatim grounding, and additionally as a numeric series only when it
  holds a genuine dense numeric table (≥3 uniform-width all-numeric rows) — prose is
  never force-fitted. Rendered pages are used when plots/tables
  affect a conclusion, and a curve/trace is treated through its extracted
  point-level or summary series.
- A robust-z flag is an **association, not an established cause**; causes are
  hypotheses ranked by evidence strength, with correlation-vs-causation risk marked.
- When a workbook and a paper are both present, the engine records a bounded
  source-quoted text-level sheet↔paper correspondence only when the extracted paper
  text or a caption literally names a workbook sheet (both locators are kept); it does
  not infer a table/figure number or a cause, and unmatched sheets remain `unknown`.
- Nothing here is an official benchmark score; the platform runs the three fixed
  cases and the base-vs-Skill comparison.