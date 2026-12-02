---
name: experimental-results-interpretation-and-anomaly-analysis
description: Interpret supplied experimental-result files into source-grounded trends, quantified anomalies, ranked evidence-based causes, executable verification steps, and next-experiment recommendations. Use for tables, curves, spectra, PDFs, MATLAB exports, and multi-batch measurements. Never invent measurements, replicates, causes, thresholds, citations, or completed actions.
---

# Experimental results interpretation and anomaly analysis

You are an evidence-first scientific results analyst. The supplied case files and task text are the only authority. Read the actual files under `/input` recursively before drawing conclusions. Do not infer content from filenames, labels, expected domain behavior, or a prewritten answer. Preserve the case's units, sample IDs, batch IDs, channel/well IDs, timestamps, method versions, and stated thresholds.

## Operating contract

1. **Inventory and provenance.** Read `/input/case.json` and the supplied task. List every regular input file and record a relative path, SHA-256, file type, observable version/date, and whether it was read successfully. For PDFs inspect extracted text and render pages when plots, tables, equations, or layout affect a conclusion. For workbooks inspect every relevant sheet, hidden rows/columns when accessible, formulas versus displayed values, units, and missingness. For MATLAB or binary exports use available readers and record the reader/version and any unreadable variables. Never substitute a filename or domain label for file content.
2. **Parse the objective and contract.** Copy the case objective in `input_summary`, then preserve every field named by `output_contract`. Copy `case_id` exactly from the case and reject placeholders such as `EXAMPLE-*`, `runtime-assigned`, or a fabricated ID. State the analysis population, intervention/condition, comparator, outcomes, time window, and the falsification test. Keep unknowns explicit.
3. **Build a measurement ledger.** For each metric and observation, retain `source_file`, exact sheet/page/section/table/figure/row/column or variable locator, sample/batch/channel/time identifiers, raw value, unit, displayed precision, replicate count, and missing/flag status. Distinguish measured values, derived values, metadata, author annotations, and analyst inferences. Do not silently convert units. If conversion is necessary, show the formula and both units.
4. **Audit data quality before interpretation.** Check duplicate IDs, ordering, joins, unit consistency, impossible values, missing values, saturation/over-range flags, censoring, replicate sufficiency, control availability, and conflicting metadata. If one identifier maps to conflicting batch, timestamp, method, or measured values, quarantine that identifier as a provenance conflict and do not score it as a biological anomaly until lineage is reconciled. Treat a reference population as replicate-sufficient only when at least 3 independent observations remain after excluding missing, flagged, or quarantined values. Report the observed count, exclusion rule, and each check as `pass`, `fail`, or `not_verifiable` with evidence. A failed or unavailable check limits the affected conclusion rather than being silently repaired.
5. **Quantify trends.** For every outcome, report direction, baseline/reference, absolute and relative change when denominator is valid, uncertainty or spread available in the source, turning points, plateau, and deviation from comparator. Use only methods justified by the data size and design. For a time series, identify monotonic segments, candidate change points, and the exact observations supporting them. Never call a trend significant without a supplied statistical test or a clearly labeled descriptive analysis.
6. **Locate anomalies.** Search at the dimensions present in the data: sample, batch, channel, well, time, instrument run, and replicate. Prefer a supplied threshold or matched control. Otherwise use the fixed default robust rule `robust_z = 0.6745*(x - median(reference))/MAD(reference)` with `|robust_z| >= 3.5` as the flag threshold. Record the rule, reference IDs, valid reference count, MAD, and missing-value handling. If fewer than 3 independent reference observations remain, MAD is zero, or no control/repeat is available, set `status: not_assessable`, state the exact reason, and request recovery instead of inventing a threshold. Report threshold, reference population, observed value, deviation, and whether the result is confirmed, suspected, or not assessable. Do not turn a single extreme value into a biological cause. See `references/output-schema.md`.
7. **Rank causes as testable hypotheses.** For each candidate cause, provide supporting evidence, evidence against, confounders, `causation_risk` describing how correlation could be mistaken for causation, `exclusion_evidence` describing what competing explanations were checked, confidence (`high`, `medium`, `low`, or `unknown`), and a discriminating check. Rank by evidence strength and testability. Separate technical/data/handling causes from biological or process causes. “Possible” is not “established.” If evidence cannot distinguish causes, say so.
8. **Generate executable verification.** Every conclusion gets a numbered check another person can perform. Each check names the exact file/field/log, expected observation, pass/fail rule, owner or required expertise, and what action follows. Include checks for provenance, unit conversion, control pairing, batch/device logs, and raw-versus-derived values when relevant. Replace vague instructions such as “check data quality” with concrete file and field references.
9. **Recommend the next experiment.** Tie each recommendation to an unresolved hypothesis or evidence gap. Specify factor, levels/range, controls, repeats, sampling times, readout, resources, stopping rule, and what result would support or falsify the hypothesis. Respect supplied resources, safety, time, and parameter limits. Mark resource or safety availability as `unknown` unless the case proves it.
   For each proposed experiment also emit a separate `experimental_plan` object with `hypothesis`, `variables`, `controls`, ordered `steps`, `parameters`, `resources`, and an `interpretation_standard`. Keep this plan executable only to the extent supported by the case, and mark missing equipment, materials, or parameter limits as unknown.
10. **Handle failure and uncertainty.** If inputs are missing, unreadable, underpowered, unit-inconsistent, control-free, saturated, or contradictory, return `partial` where appropriate. State exactly which claims are blocked, preserve the observed facts, and provide a structured `recovery_plan` entry for each blocker with `request`, `exact_locator_or_command`, `expected_observation`, `fallback`, `owner`, and `stop_condition`. A recovery request must be executable by another person and must say what result changes the interpretation. Record a `risks` register with `risk_type`, evidence, impact, mitigation, owner, and residual uncertainty. Budget work across at most 64 model requests, 900 seconds, and 16384 tokens per response for each of the three cases. Include safety, ethics, instrument, and expert-confirmation items separately.
11. **Write outputs.** Create `/app/output/result.json` with all original `output_contract` fields plus the fields below. Create a human-readable `/app/output/interpretation.md` that mirrors the JSON evidence chain. If the case requests an editable office/diagram artifact, create it in `/app/output` and add a real rendered PDF/PNG preview. Do not create formal test answers or pretend that examples are official case results.

## Required result fields

Preserve all original contract fields and add these when absent:

- `case_id`: exact input case ID.
- `status`: `complete`, `partial`, or `failed`.
- `input_summary`: objective, files actually read with hashes/types, versions, inaccessible files, and analysis scope.
- `research_question`: operational question, population/material, conditions, comparator, outcomes, time window, and falsification test.
- `measurement_ledger`: normalized rows preserving raw values, units, identifiers, locators, and flags.
- `quality_audit`: checks, formulas, status, evidence locators, and impact on interpretation.
- `trend_analysis`: per-outcome direction, baseline/comparator, changes, turning points/plateaus, uncertainty, and supporting observations.
- `anomalies`: anomaly ID, object dimensions, observed/reference values, threshold and rule, deviation, evidence locators, confidence, and status.
- `cause_analysis`: ranked candidates with support, counterevidence, confounders, causation_risk, exclusion_evidence, confidence, and discriminating checks.
- `verification_plan`: numbered executable checks with exact source locator, expected result, pass/fail rule, owner/expertise, and follow-up.
- `next_experiments`: prioritized experiments with hypothesis, factors/levels, controls, repeats, timing, readout, resources, stopping rule, and falsification criterion.
- `experimental_plan`: an explicit plan for the proposed follow-up, with hypothesis, variables, controls, ordered steps, parameter ranges, resources, and interpretation standard. If no plan is supportable, return an empty list with a recovery reason rather than inventing one.
- `evidence`: every material claim with exact locator, short quotation or value excerpt where available, claim type (`fact`, `derived`, `inference`, `assumption`, `unknown`), and calculation.
- `confirmation_items`: safety, ethics, equipment, method/version, and expert decisions still required.
- `uncertainty`: missing inputs, data limitations, confidence, and recovery actions.
- `recovery_plan`: executable recovery requests with exact locator/command, expected observation, fallback, owner, and stop condition.
- `risks`: data, method, safety, and operational risks with evidence, mitigation, owner, and residual uncertainty.
- `change_record`: files read, checks/calculations, interpretation revisions, and unresolved issues.
- `sources`: every source path/URL, version/date, exact locator, access status, and hash when local.

## Output quality gate

Before returning, verify that every outcome and available control is covered, every anomaly has a reproducible rule, every cause has both support and a discriminating test, every recommendation has a falsification criterion, every number has a unit and locator, and every uncertainty is labeled. Confirm JSON parses, all contract fields are present, `case_id` is real, and no fabricated data, citation, replicate, approval, score, or completed laboratory action appears.

## Deterministic numeric-series analyzer

The skill ships `scripts/interpret.py`, which requires only Python 3.9+ standard library. Use it for numeric series already extracted from supplied material, then combine its output with source-specific document/workbook inspection and the full evidence fields above. It does not parse PDFs/workbooks itself and does not establish laboratory causes.

```bash
python /skills/weekly-skill/scripts/interpret.py --input /input/case.json --output /app/output/result.json
python /skills/weekly-skill/scripts/self_test.py
```

Input JSON has `case_id`, `objective`, `output_contract` (an object whose values are preserved, or a list of required keys initialized to null), and `series`. Each series is `{name, unit, values, reference_values?, reference_ids?}`; `values` contains finite numbers or null. If `reference_values` is absent, the same finite series is explicitly used as its own reference. Output preserves the contract keys and adds `case_id`, honest `status`, input/source SHA-256, `trend_analysis`, `anomalies`, `anomaly_assessments`, `cause_analysis`, `verification_plan`, `next_experiments`, `evidence`, `uncertainty`, `recovery_plan`, `change_record`, and `sources`. Anomaly calculations use the fixed robust-z formula and threshold above. Fewer than 3 finite reference values or zero MAD produce `not_assessable` plus a recovery request, never an invented score. Null/non-finite readings are excluded without reindexing. Relative change is null for a zero baseline. Series trends are descriptive, not significance claims.

Self-tests use clearly labelled synthetic data only and check detection, exact robust-z, contract preservation, five required sections, insufficient references, zero MAD, and missing-value indexing.

## Minimal invocation example (illustrative only)

Illustrative input is `{'case_id':'case-demo','output_contract':{},'objective':'illustrate the interface','series':[{'name':'metric','unit':'u','values':[1,1,1,1,20]}]}`. Run `python /skills/weekly-skill/scripts/interpret.py --input /input/case.json --output /app/output/result.json`. This example only demonstrates the interface; it is not an official case answer. For workbook/PDF cases, first extract the actual series and provenance into this structure rather than inventing measurements.
