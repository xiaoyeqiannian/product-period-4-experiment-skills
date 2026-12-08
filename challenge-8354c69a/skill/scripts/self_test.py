#!/usr/bin/env python3
"""Synthetic unit checks only; these are not official cases or prepared answers."""
import importlib.util
import json
import tempfile
from pathlib import Path

MODULE_PATH = Path(__file__).with_name("interpret.py")
spec = importlib.util.spec_from_file_location("interpret", MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


# Threshold externalisation: documented defaults are the fixed values, an override
# file is honoured, and a missing / non-numeric / non-positive entry falls back to
# the documented default so the engine stays deterministic without the config file.
assert module.ROBUST_Z_THRESHOLD == 3.5
assert module.MIN_RELATIVE_DEVIATION == 0.01
with tempfile.TemporaryDirectory() as _threshold_td:
    _threshold_path = Path(_threshold_td) / "thresholds.json"
    _threshold_path.write_text('{"robust_z_threshold": 3.0, "min_relative_deviation": 0.02}', encoding="utf-8")
    assert module.load_thresholds(str(_threshold_path)) == {
        "robust_z_threshold": 3.0, "min_relative_deviation": 0.02}
    _threshold_path.write_text('{"robust_z_threshold": -1, "min_relative_deviation": "x"}', encoding="utf-8")
    assert module.load_thresholds(str(_threshold_path)) == dict(module.DEFAULT_THRESHOLD_CONFIG)
    assert module.load_thresholds(str(Path(_threshold_td) / "absent.json")) == dict(module.DEFAULT_THRESHOLD_CONFIG)


def case(values, reference=None, saturation=None):
    series = {"name": "synthetic_metric", "unit": "u", "values": values}
    if reference is not None:
        series["reference_values"] = reference
    if saturation is not None:
        series["saturation_limit"] = saturation
    return {"case_id": "synthetic-self-test", "output_contract": {"required_note": "preserved"}, "series": [series]}


with tempfile.TemporaryDirectory() as directory:
    input_path = Path(directory) / "case.json"
    input_path.write_text(json.dumps(case([1, 1, 1, 1, 20])), encoding="utf-8")
    detected = module.interpret(case([1, 2, 3, 4, 20], [1, 2, 3, 4, 5]), input_path)
    assert detected["anomalies"][0]["observed"] == 20
    assert abs(detected["anomalies"][0]["robust_z"] - 11.4665) < 1e-9
    assert detected["required_note"] == "preserved"
    assert set(("trend_analysis", "anomalies", "cause_analysis", "verification_plan", "next_experiments")) <= set(detected)
    # cause_analysis is a ranked hypothesis menu, never a non-committal abstention
    assert detected["cause_analysis"], "cause_analysis must emit a hypothesis menu"
    assert all(c["candidate"] != "cause_not_yet_determined" for c in detected["cause_analysis"])
    assert all(c["status"] == "hypothesis_requires_source_confirmation" for c in detected["cause_analysis"])
    assert all(c["confidence"] == "unknown" for c in detected["cause_analysis"])
    assert detected["narrative_grounding"]["status"] == "source_grounded_drafts"
    assert detected["narrative_grounding"].get("morphology") == "generic"
    # every cause candidate now carries a ready-to-ship source_grounded_draft (honest
    # "not yet determined" branch when no source text was supplied)
    assert all(isinstance(c.get("source_grounded_draft"), str) and c["source_grounded_draft"]
               for c in detected["cause_analysis"])
    assert all("not yet determined" in c["source_grounded_draft"] for c in detected["cause_analysis"])
    # per-object verification steps and next_experiments carry a grounded draft too
    assert any(isinstance(v.get("source_grounded_draft"), str) for v in detected["verification_plan"])
    assert isinstance(detected["next_experiments"][0].get("source_grounded_draft"), str)
    assert isinstance(detected["next_experiments"][0].get("target_grounding"), list)

    insufficient = module.interpret(case([1, 8], [1, 2]), input_path)
    assert insufficient["anomaly_assessments"][0]["status"] == "not_assessable"
    assert insufficient["recovery_plan"]

    # constant reference (MAD=0): localise the deviant instead of refusing
    zero_mad = module.interpret(case([1, 1, 1, 8], [1, 1, 1, 1]), input_path)
    assert zero_mad["anomaly_assessments"][0]["status"] == "assessed"
    assert zero_mad["anomaly_assessments"][0]["degenerate_reference"].startswith("Reference MAD is zero")
    assert [a["dimensions"]["observation_index"] for a in zero_mad["anomalies"]] == [3]
    assert zero_mad["anomalies"][0]["robust_z"] is None
    assert zero_mad["anomalies"][0]["confidence"] == "constant_reference_deviation"

    # single dominant outlier with NO separate control and zero MAD: still localised
    single = module.interpret(case([3, 3, 3, 3, 3, 3, 3, 3, 3, 50]), input_path)
    assert single["anomaly_assessments"][0]["status"] == "assessed"
    assert [a["dimensions"]["observation_index"] for a in single["anomalies"]] == [9]

    # fully constant series (no deviation) yields an assessment with no findings
    flat = module.interpret(case([5, 5, 5, 5], [5, 5, 5, 5]), input_path)
    assert flat["anomaly_assessments"][0]["status"] == "assessed"
    assert flat["anomalies"] == []

    # trend structure: monotonic segments, change points, plateau on a bending-like curve
    bend = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 9, 9, 10, 11, 12, 13, 14, 15, 14, 13]
    bend_result = module.interpret(case(bend), input_path)
    trend0 = bend_result["trend_analysis"][0]
    assert trend0["direction"] == "increasing"
    assert any(s["direction"] == "decreasing" for s in trend0["monotonic_segments"])
    assert trend0["change_points"], "expected a turning point at the peak"
    assert any(p["value"] == 9 and p["length"] == 5 for p in trend0["plateaus"])

    missing = module.interpret(case([1, None, 2, 3, 20], [1, 2, 3, 4, 5]), input_path)
    assert missing["trend_analysis"][0]["missing_or_nonfinite_count"] == 1
    assert missing["anomalies"][0]["dimensions"]["observation_index"] == 4

    # saturation: value at/above limit is censored, never flagged as a biological anomaly
    sat = module.interpret(case([1, 1, 1, 1, 50], saturation=50), input_path)
    assert sat["anomaly_assessments"][0]["censored"][0]["observation_index"] == 4
    assert sat["anomaly_assessments"][0]["censored"][0]["status"] == "censored/over_range"
    assert sat["anomalies"] == []
    assert sat["recovery_plan"]

    # true sub-limit anomaly is NOT masked by a declared saturation limit
    true_under = module.interpret(case([1, 1, 1, 1, 20], [1, 2, 3, 4, 5], saturation=100), input_path)
    assert true_under["anomalies"][0]["dimensions"]["observation_index"] == 4

    # boundary: value equal to saturation_limit is censored
    boundary = module.interpret(case([1, 2, 3, 4, 10], saturation=10), input_path)
    assert boundary["anomaly_assessments"][0]["censored"][0]["observation_index"] == 4

    # just below the limit is not censored
    below = module.interpret(case([1, 2, 3, 4, 9], saturation=10), input_path)
    assert below["anomaly_assessments"][0]["censored"] == []

    # no-saturation regression: without saturation_limit, behaviour is unchanged
    regression = module.interpret(case([1, 1, 1, 1, 20], [1, 2, 3, 4, 5]), input_path)
    assert regression["anomaly_assessments"][0]["saturation_limit"] is None
    assert regression["anomaly_assessments"][0]["censored"] == []
    assert regression["anomalies"][0]["dimensions"]["observation_index"] == 4

    # output completeness: experimental_plan / risks / gaps / sources are always present
    assert isinstance(detected.get("experimental_plan"), list) and detected.get("experimental_plan")
    assert isinstance(detected.get("risks"), list) and detected.get("risks")
    assert isinstance(detected.get("gaps"), list) and detected.get("gaps")
    assert isinstance(detected.get("sources"), list) and detected.get("sources")
    # full Required-result-field coverage (SKILL.md): research_question / measurement_ledger
    # / quality_audit / confirmation_items must also be present, not only the v3-checked four
    assert isinstance(detected.get("research_question"), dict) and detected["research_question"].get("question")
    assert isinstance(detected.get("measurement_ledger"), list) and detected.get("measurement_ledger")
    assert isinstance(detected.get("quality_audit"), list) and detected.get("quality_audit")
    assert isinstance(detected.get("confirmation_items"), list) and detected.get("confirmation_items")
    # a case with no findings still carries risks/gaps and an empty experimental_plan
    flat2 = module.interpret(case([5, 5, 5, 5], [5, 5, 5, 5]), input_path)
    assert flat2.get("experimental_plan") == []
    assert isinstance(flat2.get("risks"), list) and flat2.get("risks")
    assert isinstance(flat2.get("gaps"), list) and flat2.get("gaps")
    assert isinstance(flat2.get("measurement_ledger"), list) and flat2.get("measurement_ledger")
    assert isinstance(flat2.get("confirmation_items"), list) and flat2.get("confirmation_items")

    # honest sheet<->paper adjacency: never fabricate an "is bound" assertion
    binding_series = [
        {"name": "sheet_metric", "unit": "u", "values": [1, 2, 3],
         "source_file": "wb.xlsx", "sheet": "table_01"},
        {"name": "paper_metric", "unit": "u", "values": [1, 2, 3],
         "source_file": "paper.pdf"},
    ]
    binding = module._paper_sheet_binding_evidence(binding_series)
    assert len(binding) == 1, "one workbook x one paper yields one adjacency entry"
    e0 = binding[0]
    assert "is bound to its corresponding" not in e0["claim"], "must not fabricate a binding assertion"
    assert e0["claim_type"] == "unknown"
    assert "not established" in e0["claim"]
    assert "wb.xlsx" in e0["locator"] and "paper.pdf" in e0["locator"]

    # relative-deviation gate: a robust-z hit whose absolute deviation is < 1% of the
    # reference level is normal fluctuation inside a tight reference (tiny MAD), not an
    # anomaly (正常波动被当成异常). fold f2-shaped: center ~0.947, two high-robust-z
    # values at +0.65% (0.9528/0.953) must NOT flag; the -26% drop (0.7) must flag.
    f2 = module.interpret(case([0.95099, 0.953, 0.7, 0.94536, 0.94663, 0.94767,
                                0.94636, 0.94607, 0.94696, 0.9528]), input_path)
    f2_flagged = [a["dimensions"]["observation_index"] for a in f2["anomalies"]]
    assert f2_flagged == [2], f"expected only the -26% drop flagged, got {f2_flagged}"
    assert all(a["observed"] != 0.953 and a["observed"] != 0.9528 for a in f2["anomalies"])
    kept = next(a for a in f2["anomalies"] if a["observed"] == 0.7)
    assert kept["relative_deviation"] > 0.01
    assert "relative_deviation_rule" in kept

    # grouped-reference attribution: two groups share series name "accuracy" (f1 low
    # baseline, f2 normal ~0.947). The flagged value sits in f2, so cause_analysis
    # and verification_plan must quote f2's OWN median (~0.9468), never the first-
    # listed f1 median (0.6); 0.7 vs 0.947 is a <-26% drop, so fold_change < 1.0.
    grouped = module.interpret({
        "case_id": "synthetic-grouped-reference",
        "series": [
            {"name": "accuracy", "unit": "u", "group": {"fold": "f1"},
             "values": [0.60, 0.60, 0.60, 0.60, 0.60]},
            {"name": "accuracy", "unit": "u", "group": {"fold": "f2"},
             "values": [0.95099, 0.953, 0.7, 0.94536, 0.94663, 0.94767,
                        0.94636, 0.94607, 0.94696, 0.9528]},
        ],
    }, input_path)
    assert grouped["anomalies"], "f2 group must flag its -26% drop"
    cause_ref = grouped["cause_analysis"][0]["reference_median"]
    assert abs(cause_ref - 0.946795) < 1e-6, f"cause must quote the flagged f2 median, got {cause_ref}"
    assert grouped["cause_analysis"][0]["fold_change_vs_reference"] < 1.0, (
        "0.7 vs 0.947 is a drop, not a rise")

# source-grounding: when extracted source text is threaded in, each flagged
    # object's cause candidates carry verbatim excerpts matched to its sheet term,
    # and a non-matching sheet reports the absence honestly (never quotes nothing
    # loudly and never invents a quote).
    grounded = module.interpret({
        "case_id": "synthetic-grounded",
        "series": [{"name": "assay", "unit": "u", "values": [1, 1, 1, 1, 40],
                    "source_file": "wb.xlsx", "sheet": "table_08"}],
    }, input_path, [{"file": "wb.xlsx", "format": "xlsx",
                     "sheets": [{"name": "table_08", "header": ["sample", "readout"],
                                 "text_cells": ["aberrant readout", "re-measure below saturation"]}]}])
    g0 = grounded["cause_analysis"][0]
    assert g0["source_grounding"]["status"] == "matched", g0["source_grounding"]
    assert any("table_08" in (e.get("locator") or "") for e in g0["source_grounding"]["excerpts"])
    assert any("aberrant" in (e.get("text") or "").lower() for e in g0["source_grounding"]["excerpts"])
    # Recovery advice is not a stated mechanism: no candidate may be promoted merely
    # because the excerpt recommends re-measurement.
    assert isinstance(g0["source_grounded_draft"], str)
    assert all(c["confidence"] == "unknown" for c in grounded["cause_analysis"])
    discriminating = module.interpret({
        "case_id": "synthetic-candidate-specific-grounding",
        "series": [{"name": "assay", "unit": "u", "values": [1, 1, 1, 1, 40],
                    "source_file": "wb.xlsx", "sheet": "table_08"}],
    }, input_path, [{"file": "wb.xlsx", "format": "xlsx",
                     "sheets": [{"name": "table_08", "header": [], "text_cells": [
                         "The reading was misrecorded during transcription. Instrument drift was ruled out."]}]}])
    by_candidate = {c["candidate"]: c for c in discriminating["cause_analysis"]}
    assert by_candidate["per_sheet_recording_or_provenance_error"]["support_tier"] == "source_states_a_cause"
    assert by_candidate["per_sheet_recording_or_provenance_error"]["confidence"] == "confidence_grounded"
    assert by_candidate["instrument_or_run_drift"]["support_tier"] == "source_explicitly_refutes_candidate"
    assert by_candidate["instrument_or_run_drift"]["status"] == "source_refuted_hypothesis"
    assert "ruled out" in by_candidate["instrument_or_run_drift"]["counterevidence"]
    assert by_candidate["per_sheet_condition_or_timepoint_effect"]["confidence"] == "unknown"
    assert by_candidate["per_sheet_condition_or_timepoint_effect"]["support_tier"] == "source_states_a_different_or_unbound_cause"
    assert "not bound" in by_candidate["per_sheet_condition_or_timepoint_effect"]["source_grounded_draft"]
    nomatch = module.interpret({
        "case_id": "synthetic-ground-miss",
        "series": [{"name": "assay", "unit": "u", "values": [1, 1, 1, 1, 40],
                    "source_file": "other.xlsx", "sheet": "table_99"}],
    }, input_path, [{"file": "wb.xlsx", "format": "xlsx",
                     "sheets": [{"name": "table_08", "header": [], "text_cells": ["aberrant"]}]}])
    assert nomatch["cause_analysis"][0]["source_grounding"]["status"] == "no_matching_source_excerpt"

print(json.dumps({"ok": True, "checks": 68, "scope": "synthetic deterministic unit checks; not an official score"}, indent=2))