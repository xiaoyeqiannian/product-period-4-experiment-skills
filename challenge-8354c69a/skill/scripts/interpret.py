#!/usr/bin/env python3
"""Deterministic, standard-library experimental series interpreter."""
import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path

VERSION = "1.0.0"
RULE = "robust_z = 0.6745*(x-median(reference))/MAD(reference); |robust_z| >= 3.5"


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def median(values):
    return statistics.median(values)


def robust_assessment(series):
    values = series.get("values", [])
    observations = [v for v in values if finite_number(v)]
    supplied_reference = series.get("reference_values")
    reference = supplied_reference if supplied_reference is not None else observations
    reference = [v for v in reference if finite_number(v)]
    base = {
        "series": series.get("name", "outcome"),
        "unit": series.get("unit", "unspecified"),
        "rule": RULE,
        "reference_ids": series.get("reference_ids", []),
        "valid_reference_count": len(reference),
        "reference_source": "supplied reference_values" if supplied_reference is not None else "same series (no separate control supplied)",
        "missing_value_handling": "Non-finite and null values excluded; observed indices retained.",
    }
    if len(reference) < 3:
        return {**base, "status": "not_assessable", "reason": "Fewer than 3 independent finite reference observations."}
    center = median(reference)
    mad = median([abs(v - center) for v in reference])
    base.update({"reference_median": center, "reference_MAD": mad, "threshold": 3.5})
    if mad == 0:
        return {**base, "status": "not_assessable", "reason": "Reference MAD is zero; robust_z is undefined."}
    findings = []
    for index, value in enumerate(values):
        if not finite_number(value):
            continue
        robust_z = 0.6745 * (value - center) / mad
        if abs(robust_z) >= 3.5:
            findings.append({
                "anomaly_id": f"{base['series']}[{index}]",
                "dimensions": {"series": base["series"], "observation_index": index},
                "observed": value,
                "reference": center,
                "robust_z": robust_z,
                "deviation": value - center,
                "threshold": 3.5,
                "rule": RULE,
                "evidence_locators": [f"series:{base['series']};values[{index}]", "reference_values"],
                "confidence": "statistical_flag_only_not_causal",
                "status": "suspected",
            })
    return {**base, "status": "assessed", "findings": findings}


def trend(series):
    values = series.get("values", [])
    observations = [(i, v) for i, v in enumerate(values) if finite_number(v)]
    item = {
        "outcome": series.get("name", "outcome"),
        "unit": series.get("unit", "unspecified"),
        "evidence_locators": [f"series:{series.get('name', 'outcome')};values"],
        "analysis": "descriptive endpoints and adjacent differences; no significance test",
    }
    if len(observations) < 2:
        return {**item, "status": "not_assessable", "reason": "Fewer than 2 finite observations."}
    first, last = observations[0], observations[-1]
    delta = last[1] - first[1]
    turning = max(zip(observations, observations[1:]), key=lambda pair: abs(pair[1][1] - pair[0][1]))
    return {
        **item,
        "status": "assessed",
        "direction": "increasing" if delta > 0 else "decreasing" if delta < 0 else "flat_net_change",
        "baseline": {"index": first[0], "value": first[1]},
        "final": {"index": last[0], "value": last[1]},
        "absolute_change": delta,
        "relative_change": delta / first[1] if first[1] != 0 else None,
        "largest_adjacent_change": {
            "from_index": turning[0][0], "to_index": turning[1][0],
            "from_value": turning[0][1], "to_value": turning[1][1],
            "absolute_change": turning[1][1] - turning[0][1],
        },
        "valid_observation_count": len(observations),
        "missing_or_nonfinite_count": len(values) - len(observations),
    }


def contract_defaults(contract):
    if isinstance(contract, dict):
        return {key: value for key, value in contract.items()}
    if isinstance(contract, list):
        return {key: None for key in contract}
    return {}


def interpret(case, input_path):
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id or case_id.startswith("EXAMPLE-") or case_id == "runtime-assigned":
        raise ValueError("case_id must be a non-placeholder string")
    series = case.get("series")
    if not isinstance(series, list):
        raise ValueError("series must be a list")
    assessments = [robust_assessment(item) for item in series]
    findings = [finding for assessment in assessments for finding in assessment.get("findings", [])]
    unassessable = [a for a in assessments if a["status"] == "not_assessable"]
    result = contract_defaults(case.get("output_contract"))
    result.update({
        "case_id": case_id,
        "status": "partial" if unassessable or not series else "complete",
        "input_summary": {
            "objective": case.get("objective", "not supplied"),
            "files_read": [{"path": input_path.name, "sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(), "type": "application/json"}],
            "analysis_scope": "numeric series only; cause and wet-lab actions are not inferred",
        },
        "trend_analysis": [trend(item) for item in series],
        "anomalies": findings,
        "anomaly_assessments": assessments,
        "cause_analysis": [] if not findings else [{
            "rank": 1, "candidate": "technical, handling, or process deviation", "category": "unresolved",
            "support": "Observations cross the declared robust statistical threshold.",
            "counterevidence": "No source evidence separates technical from process causes.",
            "confounders": ["sampling", "batch", "instrument", "data lineage"],
            "causation_risk": "A robust-z flag is association with spread, not evidence of causation.",
            "exclusion_evidence": "none supplied", "confidence": "unknown",
            "discriminating_check": "Inspect the source and matched controls before assigning a cause.",
        }],
        "verification_plan": [
            {"id": "V1", "source_locator": str(input_path), "expected_observation": "Recomputed medians, MAD and robust-z match this result.",
             "pass_fail_rule": "Run interpret.py on the same SHA-256 input and compare JSON.", "owner_or_expertise": "data analyst", "follow_up": "Investigate any mismatch as a version or provenance issue."},
        ],
        "next_experiments": [{
            "hypothesis": "Flagged deviations are reproducible rather than record-specific errors.",
            "factors_levels": "not specified by input", "controls": "matched controls required",
            "repeats": "at least 3 independent reference observations; exact design requires domain review",
            "timing": "unknown", "readout": [a["series"] for a in assessments], "resources": "unknown",
            "stopping_rule": "Stop if source lineage is unresolved or required safety approval is absent.",
            "falsification_criterion": "Independent repeats and controls do not reproduce the flagged deviation.",
        }] if findings else [],
        "evidence": [{"claim": "Anomaly assessments use the fixed robust-z rule.", "locator": "anomaly_assessments", "claim_type": "derived", "calculation": RULE}],
        "uncertainty": [{"item": a["series"], "reason": a["reason"]} for a in unassessable],
        "recovery_plan": [{
            "request": "Supply at least 3 independent finite reference values with non-zero MAD, or a valid supplied threshold/control.",
            "exact_locator_or_command": f"series:{a['series']};reference_values",
            "expected_observation": "Reference count >=3 and MAD >0.", "fallback": "Keep anomaly judgement not_assessable.",
            "owner": "data steward", "stop_condition": "Do not infer an anomaly until the reference population is adequate.",
        } for a in unassessable],
        "change_record": [{"analyzer_version": VERSION, "input": str(input_path), "action": "deterministic trend and robust-z analysis"}],
        "sources": [{"path": str(input_path), "access_status": "read", "sha256": hashlib.sha256(input_path.read_bytes()).hexdigest()}],
    })
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="case.json containing case_id, output_contract, objective and series")
    parser.add_argument("--output", required=True, type=Path, help="result.json destination")
    args = parser.parse_args()
    result = interpret(json.loads(args.input.read_text(encoding="utf-8")), args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
