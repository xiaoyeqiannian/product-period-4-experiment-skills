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


def case(values, reference=None):
    series = {"name": "synthetic_metric", "unit": "u", "values": values}
    if reference is not None:
        series["reference_values"] = reference
    return {"case_id": "synthetic-self-test", "output_contract": {"required_note": "preserved"}, "series": [series]}


with tempfile.TemporaryDirectory() as directory:
    input_path = Path(directory) / "case.json"
    input_path.write_text(json.dumps(case([1, 1, 1, 1, 20])), encoding="utf-8")
    detected = module.interpret(case([1, 2, 3, 4, 20], [1, 2, 3, 4, 5]), input_path)
    assert detected["anomalies"][0]["observed"] == 20
    assert abs(detected["anomalies"][0]["robust_z"] - 11.4665) < 1e-9
    assert detected["required_note"] == "preserved"
    assert set(("trend_analysis", "anomalies", "cause_analysis", "verification_plan", "next_experiments")) <= set(detected)

    insufficient = module.interpret(case([1, 8], [1, 2]), input_path)
    assert insufficient["anomaly_assessments"][0]["status"] == "not_assessable"
    assert insufficient["recovery_plan"]

    zero_mad = module.interpret(case([1, 1, 1, 8], [1, 1, 1, 1]), input_path)
    assert zero_mad["anomaly_assessments"][0]["reason"].startswith("Reference MAD is zero")
    assert zero_mad["anomalies"] == []

    missing = module.interpret(case([1, None, 2, 3, 20], [1, 2, 3, 4, 5]), input_path)
    assert missing["trend_analysis"][0]["missing_or_nonfinite_count"] == 1
    assert missing["anomalies"][0]["dimensions"]["observation_index"] == 4

print(json.dumps({"ok": True, "checks": 10, "scope": "synthetic deterministic unit checks; not an official score"}, indent=2))
