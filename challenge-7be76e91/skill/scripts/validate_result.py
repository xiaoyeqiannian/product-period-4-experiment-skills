#!/usr/bin/env python3
"""Dependency-free checks for a generated result.json.

This validates structure and arithmetic claims without supplying a case answer.
"""
import json, math, sys

def fail(msg):
    raise SystemExit("FAIL: " + msg)

def main(path):
    with open(path, encoding="utf-8") as f:
        r = json.load(f)
    if not r.get("case_id") or str(r["case_id"]).startswith("EXAMPLE-"):
        fail("case_id must be copied from the real input")
    rows = r.get("comparison_matrix", [])
    if rows:
        keys = set(rows[0])
        if any(set(x) != keys for x in rows[1:]):
            fail("comparison_matrix rows do not have identical columns")
    plans = r.get("plans", [])
    for p in plans:
        if p.get("status") == "infeasible" and p.get("soft_score") is not None:
            fail("infeasible plan must be excluded from soft-score ranking")
    for risk in r.get("risks_and_exceptions", []):
        for field in ("trigger", "consequence", "mitigation", "fallback"):
            if not str(risk.get(field, "")).strip():
                fail(f"risk missing {field}")
    if r.get("status") == "no_feasible_plan" and any(p.get("status") != "infeasible" for p in plans):
        fail("no_feasible_plan requires every candidate to be infeasible")
    # Optional arithmetic assertions emitted by the Skill.
    for item in r.get("arithmetic_checks", []):
        expected, observed = item.get("recomputed"), item.get("reported")
        if expected is None or observed is None:
            continue
        if item.get("match") is False:
            # A declared total that disagrees with the recomputation is allowed
            # only when the result records it as an explicit uncertainty conflict.
            surfaced = any(
                entry.get("kind") == "conflict"
                and entry.get("plan_id") == item.get("plan_id")
                and entry.get("version_id") == item.get("version_id")
                for entry in r.get("uncertainty", [])
            )
            if not surfaced:
                fail(f"unsurfaced arithmetic mismatch for {item.get('name', 'unnamed')}")
            continue
        tol = max(abs(float(expected)) * 0.005, 0.01)
        if not math.isclose(float(expected), float(observed), abs_tol=tol, rel_tol=0.005):
            fail(f"arithmetic mismatch for {item.get('name', 'unnamed')}")
    print("PASS")

if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: validate_result.py /app/output/result.json")
    main(sys.argv[1])
