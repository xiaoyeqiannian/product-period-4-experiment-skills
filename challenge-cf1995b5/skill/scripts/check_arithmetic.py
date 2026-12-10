#!/usr/bin/env python3
"""Deterministic arithmetic / feasibility checker for experimental protocols.

Companion to ``scripts/validate_plan.py``. The structural validator checks
shape; this script checks *derived quantities* that a protocol must get right
to be executable: dilution algebra, sample/replicate totals, per-step and
total time, itemized cost vs declared total, and instrument capacity vs the
booking the case allows.

It never invents a value. When the case or the candidate omits a needed input,
the affected check is reported as ``not_verifiable`` rather than guessed, so a
missing input cannot silently pass.

Usage:
    python3 scripts/check_arithmetic.py --case case.json --plan result.json
    python3 scripts/check_arithmetic.py --case case.json --plan result.json --out check-arith.json

Exit status:
    0  no hard check failed (some checks may be ``not_verifiable``)
    1  at least one hard check failed
    2  malformed arguments or unreadable input
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

REL_TOL = 1e-6


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"error: file not found: {path}")
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"error: cannot parse {path}: {exc}")


def num(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def close(a, b, tol=REL_TOL):
    if a is None or b is None:
        return False
    if a == b:
        return True
    return abs(a - b) <= tol * max(abs(a), abs(b), 1.0)


def check(cid, status, detail, evidence=""):
    return {"id": cid, "status": status, "detail": detail, "evidence": evidence}


def sum_steps(candidate):
    """Sum declared numeric durations/costs across steps, tolerating mixed shapes."""
    steps = candidate.get("steps")
    total = None
    if isinstance(steps, list):
        for s in steps:
            if not isinstance(s, dict):
                continue
            for key in ("duration_minutes", "duration", "minutes", "time_min"):
                v = num(s.get(key))
                if v is not None:
                    total = (total or 0.0) + v
    return total


def itemized_cost(candidate):
    """Sum cost x quantity across steps and resources, tolerating mixed shapes."""
    total = None
    for key in ("resources", "steps"):
        rows = candidate.get(key)
        if not isinstance(rows, list):
            continue
        for r in rows:
            if not isinstance(r, dict):
                continue
            c = num(r.get("cost", r.get("unit_cost", r.get("price"))))
            q = num(r.get("quantity", r.get("qty", r.get("units"))))
            if c is not None:
                q = q if q is not None else 1.0
                total = (total or 0.0) + c * q
    return total


def declared_samples(candidate):
    for key in ("sample_count", "n_samples", "total_samples", "samples"):
        v = num(candidate.get(key))
        if v is not None:
            return v
    return None


def derived_samples(candidate):
    """Sum samples x replicates across steps."""
    steps = candidate.get("steps")
    derived = None
    if isinstance(steps, list):
        for s in steps:
            if not isinstance(s, dict):
                continue
            n = num(s.get("samples", s.get("sample_count", s.get("n"))))
            r = num(s.get("replicates", s.get("reps")))
            if n is not None:
                r = r if r is not None else 1.0
                derived = (derived or 0.0) + n * r
    return derived


def samples_checks(case, candidate, tag):
    out = []
    expected = num(case.get("sample_count", case.get("n_samples"))) if isinstance(case, dict) else None
    declared = declared_samples(candidate)
    derived = derived_samples(candidate)
    if declared is None and derived is None:
        out.append(check(f"{tag}.samples", "not_verifiable", "no sample count declared or derivable"))
    elif declared is not None and derived is not None and not close(declared, derived):
        out.append(check(f"{tag}.samples", "fail",
                         f"declared sample count {declared} != steps-derived {derived}",
                         evidence="candidate.sample_count vs sum(steps.samples*replicates)"))
    elif expected is not None and declared is not None and not close(declared, expected):
        out.append(check(f"{tag}.samples", "fail",
                         f"declared sample count {declared} != case-required {expected}",
                         evidence="case.sample_count"))
    else:
        detail = f"sample count {declared if declared is not None else derived}"
        if derived is not None:
            detail += f" (steps-derived {derived})"
        out.append(check(f"{tag}.samples", "pass", detail))
    return out


def dilution_checks(candidate, tag):
    out = []
    steps = candidate.get("steps")
    if not isinstance(steps, list):
        out.append(check(f"{tag}.dilution", "not_verifiable", "no steps[] to inspect"))
        return out
    checked = 0
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            continue
        c1 = num(s.get("stock_concentration", s.get("c1")))
        v1 = num(s.get("stock_volume", s.get("v1")))
        c2 = num(s.get("target_concentration", s.get("c2")))
        v2 = num(s.get("target_volume", s.get("v2")))
        if c1 is None or c2 is None or v1 is None or v2 is None:
            continue
        checked += 1
        # C1*V1 = C2*V2
        lhs = c1 * v1
        rhs = c2 * v2
        if not close(lhs, rhs):
            out.append(check(f"{tag}.dilution[{i}]", "fail",
                             f"C1*V1 = {lhs} != C2*V2 = {rhs}",
                             evidence="steps[i] stock/target concentration and volume"))
        else:
            out.append(check(f"{tag}.dilution[{i}]", "pass",
                             f"C1*V1 = C2*V2 = {lhs}"))
    if checked == 0:
        out.append(check(f"{tag}.dilution", "not_verifiable", "no complete dilution step declared"))
    return out


def time_checks(case, candidate, tag):
    out = []
    budget = num(case.get("time_budget_minutes", case.get("time_budget", case.get("booking_minutes")))) if isinstance(case, dict) else None
    declared = None
    for key in ("total_minutes", "total_time_min", "duration_minutes", "minutes"):
        if isinstance(candidate.get("schedule"), dict):
            v = num(candidate["schedule"].get(key))
            if v is not None:
                declared = v
                break
    if declared is None:
        v = num(candidate.get("total_minutes"))
        if v is not None:
            declared = v
    derived = sum_steps(candidate)
    if declared is None and derived is None:
        out.append(check(f"{tag}.time", "not_verifiable", "no total time declared or derivable"))
        return out
    if declared is not None and derived is not None and derived > declared + REL_TOL:
        out.append(check(f"{tag}.time", "fail",
                         f"step-sum {derived} exceeds declared total {declared}",
                         evidence="sum(steps.duration) vs schedule.total"))
    elif budget is not None and declared is not None and declared > budget + REL_TOL:
        out.append(check(f"{tag}.time", "fail",
                         f"declared total {declared} exceeds case budget {budget}",
                         evidence="case.time_budget"))
    else:
        out.append(check(f"{tag}.time", "pass",
                         f"total time {declared if declared is not None else derived} within budget {budget}"))
    return out


def cost_checks(case, candidate, tag):
    out = []
    budget = num(case.get("budget", case.get("cost_limit"))) if isinstance(case, dict) else None
    cost = candidate.get("cost")
    declared = num(cost.get("total", cost.get("total_cost"))) if isinstance(cost, dict) else num(cost)
    itemized = itemized_cost(candidate)
    if declared is None and itemized is None:
        out.append(check(f"{tag}.cost", "not_verifiable", "no cost total declared or itemizable"))
        return out
    if declared is not None and itemized is not None and not close(declared, itemized):
        out.append(check(f"{tag}.cost", "fail",
                         f"declared total {declared} != itemized sum {itemized}",
                         evidence="candidate.cost.total vs sum(resources.cost*quantity)"))
    elif budget is not None and declared is not None and declared > budget + REL_TOL:
        out.append(check(f"{tag}.cost", "fail",
                         f"cost {declared} exceeds budget {budget}",
                         evidence="case.budget"))
    else:
        out.append(check(f"{tag}.cost", "pass",
                         f"cost {declared if declared is not None else itemized} within budget {budget}"))
    return out


def capacity_checks(case, candidate, tag):
    out = []
    if not isinstance(case, dict):
        return out
    capacity = num(case.get("capacity", case.get("instrument_capacity", case.get("samples_per_run"))))
    runs = num(case.get("booked_runs", case.get("runs")))
    samples = declared_samples(candidate)
    if samples is None:
        samples = derived_samples(candidate)
    if capacity is None or samples is None:
        out.append(check(f"{tag}.capacity", "not_verifiable", "capacity or sample count not supplied by case"))
        return out
    needed = math.ceil(samples / capacity)
    if runs is not None and needed > runs:
        out.append(check(f"{tag}.capacity", "fail",
                         f"needs {needed} runs for {samples} samples at capacity {capacity} but only {runs} booked",
                         evidence="case.capacity/booked_runs"))
    else:
        out.append(check(f"{tag}.capacity", "pass",
                         f"{samples} samples need {needed} runs at capacity {capacity}"))
    return out


def validate(case, plan):
    checks = []
    candidates = plan.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        checks.append(check("candidates", "fail", "no candidates[] list in result"))
        return checks
    for index, candidate in enumerate(candidates):
        tag = f"candidate[{index}]"
        if not isinstance(candidate, dict):
            checks.append(check(f"{tag}.structure", "fail", "candidate is not an object"))
            continue
        checks.extend(samples_checks(case, candidate, tag))
        checks.extend(dilution_checks(candidate, tag))
        checks.extend(time_checks(case, candidate, tag))
        checks.extend(cost_checks(case, candidate, tag))
        checks.extend(capacity_checks(case, candidate, tag))
    return checks


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check derived arithmetic of a generated protocol result.")
    parser.add_argument("--case", required=True, type=Path, help="path to the runtime case JSON")
    parser.add_argument("--plan", required=True, type=Path, help="path to the generated result.json")
    parser.add_argument("--out", type=Path, default=None, help="optional path for the JSON check report")
    args = parser.parse_args(argv)

    case = load_json(args.case)
    plan = load_json(args.plan)
    checks = validate(case, plan)
    failed = [c for c in checks if c["status"] == "fail"]
    report = {
        "checker": "scripts/check_arithmetic.py",
        "case_path": str(args.case),
        "plan_path": str(args.plan),
        "summary": {
            "pass": sum(1 for c in checks if c["status"] == "pass"),
            "fail": len(failed),
            "not_verifiable": sum(1 for c in checks if c["status"] == "not_verifiable"),
            "total": len(checks),
        },
        "status": "fail" if failed else "pass",
        "checks": checks,
    }
    body = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(body + "\n", encoding="utf-8")
    print(body)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
