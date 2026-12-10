#!/usr/bin/env python3
"""Self-contained smoke test for the bundled protocol checkers.

This test exercises the *exit-code contract* of the two shipped checkers on
synthetic fixtures:

- a well-formed plan must pass both checkers (exit 0 for the structural
  validator, exit 0 for the arithmetic checker);
- a structurally empty candidate must fail the structural validator (exit 1);
- a dilution step that violates C1*V1 = C2*V2 must fail the arithmetic checker
  (exit 1);
- a missing input file must be rejected as a usage error (exit 2).

The fixtures are labelled synthetic and are NOT platform test cases, whiteboards,
or pre-written answers. They exist only to prove the bundled scripts actually run
and flag defects. Prints a JSON summary and exits non-zero if any check fails.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VALIDATE = ROOT / "scripts" / "validate_plan.py"
CHECK_ARITH = ROOT / "scripts" / "check_arithmetic.py"

# A minimal synthetic case. output_contract is satisfied by the good plan.
GOOD_CASE = {
    "case_id": "syn-case-001",
    "output_contract": ["case_id", "status", "candidates", "selected_plan"],
    "budget": 200,
    "finite_domains": {
        "parameters": [
            {"name": "incubation_temp", "unit": "C", "min": 20, "max": 80},
        ]
    },
}

DESIGN = {
    "primary_endpoint": "endpoint",
    "replicate_type_and_n_with_source_or_unknown": "technical, n=2 (synthetic)",
    "allocation_randomization_blocking": "blocked by plate",
    "blinding_or_not_applicable": "not applicable (synthetic)",
    "exclusion_rules": "none",
    "analysis_method": "t-test",
    "acceptance_and_falsification_thresholds": "p<0.05",
}

GOOD_CANDIDATE = {
    "hypothesis": "H0: no effect",
    "variables": [
        {"name": "readout", "measurement": "absorbance", "unit": "AU"},
    ],
    "controls": [
        {"name": "negative", "confounder": "baseline signal"},
    ],
    "steps": [
        {
            "name": "dilute",
            "stock_concentration": 10.0, "stock_volume": 1.0,
            "target_concentration": 5.0, "target_volume": 2.0,
            "duration_minutes": 10,
            "samples": 2, "replicates": 2,
        }
    ],
    "parameters": [
        {"name": "incubation_temp", "value": 37, "unit": "C", "min": 20, "max": 80},
    ],
    "resources": [
        {"name": "reagent", "cost": 50, "quantity": 2},
    ],
    "schedule": {"total_minutes": 60},
    "cost": {"total": 100},
    "risks": ["contamination"],
    "exceptions": ["abort if contamination"],
    "sample_count": 4,
    "design_analysis": dict(DESIGN),
}

GOOD_PLAN = {
    "case_id": "syn-case-001",
    "status": "complete",
    "candidates": [dict(GOOD_CANDIDATE)],
    "selected_plan": dict(GOOD_CANDIDATE),
    "change_record": [{"candidate": "c1", "before": 0, "after": 1, "reason": "synthetic"}],
}

CONSISTENT_ARITH = dict(GOOD_CANDIDATE)  # C1*V1=10*1=10 == C2*V2=5*2=10; samples 2*2=4

BROKEN_DILUTION = dict(GOOD_CANDIDATE)
BROKEN_DILUTION["steps"] = [
    {
        "name": "dilute",
        "stock_concentration": 10.0, "stock_volume": 1.0,
        "target_concentration": 5.0, "target_volume": 1.0,  # 10 != 5 -> fail
        "duration_minutes": 10,
        "samples": 2, "replicates": 2,
    }
]


def run(script: Path, case: dict, plan: dict) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        case_path = Path(tmp) / "case.json"
        plan_path = Path(tmp) / "plan.json"
        case_path.write_text(json.dumps(case), encoding="utf-8")
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(script), "--case", str(case_path), "--plan", str(plan_path)],
            capture_output=True, text=True,
        )


def main() -> int:
    results = []
    ok = True

    def record(name: str, expected: int, proc: subprocess.CompletedProcess) -> None:
        nonlocal ok
        passed = proc.returncode == expected
        ok = ok and passed
        results.append({
            "name": name,
            "expected_exit": expected,
            "actual_exit": proc.returncode,
            "passed": passed,
            "detail": (proc.stdout or proc.stderr or "").strip()[-200:],
        })

    # 1. missing required CLI arguments -> argparse usage error (exit 2)
    no_args = subprocess.run(
        [sys.executable, str(VALIDATE)],
        capture_output=True, text=True,
    )
    record("validate_missing_args_is_usage_error", 2, no_args)

    # 2. empty candidate -> structural fail (exit 1)
    empty_plan = {"case_id": "syn-case-001", "candidates": [{}]}
    record("validate_empty_candidate_fails", 1, run(VALIDATE, GOOD_CASE, empty_plan))

    # 3. well-formed plan -> both checkers pass (exit 0)
    record("validate_good_plan_passes", 0, run(VALIDATE, GOOD_CASE, GOOD_PLAN))
    arith_plan = {"case_id": "syn-case-001", "candidates": [CONSISTENT_ARITH]}
    record("check_arithmetic_consistent_passes", 0, run(CHECK_ARITH, GOOD_CASE, arith_plan))

    # 4. C1*V1 != C2*V2 -> arithmetic fail (exit 1)
    broken_plan = {"case_id": "syn-case-001", "candidates": [BROKEN_DILUTION]}
    record("check_arithmetic_dilution_mismatch_fails", 1, run(CHECK_ARITH, GOOD_CASE, broken_plan))

    summary = {"selftest": "tests/run_selftest.py", "passed": ok, "results": results}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())