# Worked example (illustrative only)

> **示意示例，不是任何正式案例的答案。** This page walks one small synthetic
> input through the shipped Skill end-to-end so a reviewer or another Agent can see
> exactly what each of the five segments — trend, anomaly, cause, verification,
> next-experiment — looks like in the real output, and how every number traces back
> to a locator. The output below was produced by the shipped `interpret.py` (the
> current version is pinned in `scripts/interpret.py` `VERSION`); it is an interface
> demonstration, not an official fixed-case result, and it is generated on demand by
> the engine rather than hand-written.

The same Skill is invoked identically on the platform's three fixed cases; only the
content of `/input` differs.

## 1. Input

`examples/illustrative-case/case.json` declares one numeric series `readout` with a
near-constant baseline, one injected spike (`41.7`), and one saturated reading
(`105.0` against `saturation_limit: 100.0`). The saturation limit turns the
over-range value into a censored finding instead of a false anomaly.

```json
{
  "case_id": "illustrative-readout",
  "objective": "Illustrative worked example for the interpretation Skill (not an official fixed case).",
  "output_contract": {
    "case_id": null, "status": null, "trend_analysis": null, "anomalies": null,
    "cause_analysis": null, "verification_plan": null, "next_experiments": null
  },
  "series": [
    {
      "name": "readout", "unit": "a.u.", "saturation_limit": 100.0,
      "values": [10.1, 10.3, 9.9, 10.0, 10.2, 9.8, 10.4, 10.1, 10.0, 9.9, 10.2, 41.7, 10.0, 9.9, 10.3, 105.0, 10.1, 10.2]
    }
  ]
}
```

When a case instead ships material files (CSV/TSV/JSON, an `.xlsx` workbook, a
`.mat`/`.m` MATLAB export, or a PDF paper), omit `series`: `run.py` scans `/input`
recursively and `extract.py` parses the actual files into numeric series (and keeps
a PDF as noun text for narrative grounding), so the entry point is the same.

## 2. Invocation

```bash
SKILL_DIR="$(dirname "$(find /skills -maxdepth 3 -name run.py -path '*/scripts/run.py' 2>/dev/null | head -1)")"
python "$SKILL_DIR/run.py" --input examples/illustrative-case/case.json --output /app/output/result.json
python "$SKILL_DIR/self_test.py"          # engine unit checks (63 checks)
python "$SKILL_DIR/extract_self_test.py"  # extractor unit checks
```

`run.py` writes, next to `--output`, three artifacts: `result.json` (the structured,
contract-complete result), `interpretation.md` (a human-readable mirror of the same
evidence chain), and `source_evidence.md` (verbatim source text for grounding).

## 3. Output, segment by segment

### 3.1 Trend

`result.json → trend_analysis[0]` reports direction, baseline/final, absolute and
relative change, monotonic segments, change points and plateaus — each as a
descriptive descriptor, never a significance claim:

```json
{
  "outcome": "readout", "unit": "a.u.", "status": "complete",
  "direction": "increasing",
  "direction_annotation": "endpoint direction; the flagged observation(s) … dominate the local change",
  "baseline": {"index": 0, "value": 10.1},
  "final": {"index": 17, "value": 10.2},
  "change_points": [ …, {"at_index": 11, "from_direction": "increasing", "step_change": 31.5, "to_direction": "decreasing"}, … ],
  "analysis": "descriptive endpoints, adjacent differences, monotonic segments, change points and plateaus; no significance test"
}
```

Notice the engine flags that the endpoint direction is *dominated by the flagged
observation* — it does not silently report "increasing" as a clean trend.

### 3.2 Anomaly

`result.json → anomalies[0]` localises the single spike to `readout[11]` with the full
rule, threshold, reference, and deviation — everything a second person needs to
recompute it:

```json
{
  "anomaly_id": "readout[11]",
  "observed": 41.7, "reference": 10.1,
  "robust_z": 213.142, "threshold": 3.5,
  "relative_deviation": 3.129,
  "relative_deviation_rule": "|robust_z| >= 3.5 AND |value - median|/max(|median|,1e-9) >= 0.01",
  "status": "suspected", "confidence": "statistical_flag_only_not_causal",
  "evidence_locators": ["series:readout;values[11]", "reference_values", "object:readout[11]"]
}
```

The saturated reading `105.0` is **not** emitted as an anomaly; it appears under
`anomaly_assessments[].censored` with `status: "censored/over_range"` and the
`recovery_plan` entry quoted in §3.6, because `x >= saturation_limit` is excluded
from the MAD reference population. A near-constant reference with a tiny MAD does
not throw `robust_z` (which would trigger via the relative-deviation gate); a
true zero-MAD reference is localised as a `constant_reference_deviation` instead of
refusing, and a fully constant series yields no findings.

### 3.3 Cause (ranked, honest hypotheses)

`result.json → cause_analysis` ranks three candidates data-handling-first, each with
`support`, `counterevidence`, `confounders`, `causation_risk`, `exclusion_evidence`,
`confidence`, and a `discriminating_check`. Because this illustrative case supplies
no source document, the engine honestly keeps `confidence: "unknown"` and
`source_grounding.status: "no_source_text_extracted"` — it does not invent a cause:

```json
{
  "rank": 1, "candidate": "data_handling_or_recording_artifact", "category": "data handling",
  "confidence": "unknown", "status": "hypothesis_requires_source_confirmation",
  "support": "readout[11] observes 41.7 against a reference median 10.1 (…), a deviation of +31.6, ~4.129x the reference median. The deviation is confined to a single observation; an acquisition, transcription, or unit-recording artifact is the first candidate to rule out.",
  "causation_risk": "A single outlier is association, not causation.",
  "discriminating_check": "Re-open the source record for this observation and confirm the raw value, unit, and neighbouring values before interpreting it as a process effect.",
  "source_grounded_draft": "readout[11] observes 41.7 … No source excerpt matches this object's locator terms, so the cause is not yet determined …"
}
```

When a case does ship a paper/workbook, the quoted `source_grounding.excerpts`
(field `file`/`locator`/`text`) are matched to the flagged object's own source-file
terms, and only a mechanism/cause phrase that is *literally present* in the excerpt
promotes the candidate above `unknown` — a bare `outlier`/`spike` label does not.

### 3.4 Verification

`result.json → verification_plan` is a numbered list another person can execute. `V0`
is the deterministic recompute, and per-object checks name the exact locator:

```
V0  source=/input/case.json  pass/fail="Run interpret.py on the same SHA-256 input and compare JSON"  owner=data analyst
V1  source=the source file -> readout[11]  expected="Raw value 41.7 … no saturation/annotation flag at readout[11]" …
V2  source=the source file -> observation locator  follow_up="Promote the source-supported cause candidate and demote the rest; re-rank by evidence"  owner=domain expert
```

### 3.5 Next experiments + plan

`result.json → next_experiments[]` and `experimental_plan[]` propose a re-measurement
tied to the unresolved hypothesis, with factors/levels, controls, repeats, timing,
readout, resources (honestly `unknown` unless the source proves them), a stopping
rule and a falsification criterion:

```json
{
  "hypothesis": "…determine whether the flagged deviation(s) readout[11]=41.7 reproduce as real effects rather than record-specific artifacts.",
  "controls": "Parallel sheets/samples measured in the same run; the matched reference population.",
  "repeats": "At least 3 independent reference observations per object.",
  "resources": "unknown (not specified by input)",
  "falsification_criterion": "The flagged object does not reproduce its deviation under matched controls and independent repeats."
}
```

### 3.6 Risks / gaps / recovery

```json
{
  "risks": [
    {"risk_type": "false-positive anomaly", "mitigation": "Confirm against the matched reference population and independent repeats before acting."}
  ],
  "gaps": [
    {"item": "cause attribution", "reason": "Flagged deviations are localised statistically; the technical versus process cause is not established without source evidence."}
  ],
  "recovery_plan": [
    {"request": "Verify the instrument upper range and re-measure the value in the linear range.",
     "exact_locator_or_command": "series:readout;values[15]",
     "stop_condition": "Do not interpret a censored value as a genuine anomaly."}
  ]
}
```

## 4. How to reproduce / audit

- **Recompute V0**: `python scripts/interpret.py` on the same input; the emitted
  `sources[].sha256` pins the exact bytes read.
- **Engine units**: `python scripts/self_test.py` (trend, robust-z, MAD,
  constant-reference, saturation censoring, subpopulation re-basing, cause promotion).
- **Extractor units**: `python scripts/extract_self_test.py` (CSV sniff, xlsx
  pandas/openpyxl/stdlib fallback, MATLAB `.mat`/`.m`, PDF-as-source).
- **Re-tune without editing code**: edit `scripts/thresholds.json`
  (`robust_z_threshold`, `min_relative_deviation`); every emitted `threshold`/`rule`
  string reflects the re-tune, so a changed cut-off is self-documenting.

## 5. Reading the output like a reviewer (判读经验)

1. **Trends are descriptive, not significance claims** — the engine never writes
   "significant" without a supplied test, and it annotates when a flagged point
   dominates the endpoint direction.
2. **An anomaly carries its full rule and locator** — `robust_z`, threshold,
   reference median/MAD/count, relative deviation, and `series:…;values[i]`, so the
   flag is recomputable, not asserted.
3. **Saturation and censoring are separated from anomalies** — an over-range
   reading is `censored/over_range`, never a biological/process anomaly.
4. **Causes start as ranked, testable hypotheses** — confidence stays `unknown`
   until the source text states a mechanism; `discriminating_check` names the exact
   record to read to confirm/refute.
5. **Every recommendation has a falsification criterion and honest `unknown`
   resources/safety** — nothing is presented as an established wet-lab cause,
   replicate count, or citation the input does not contain.