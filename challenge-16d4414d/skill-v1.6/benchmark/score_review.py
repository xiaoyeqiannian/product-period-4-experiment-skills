#!/usr/bin/env python3
"""Score a review result.json against the synthetic benchmark rubric.

Usage:
    python3 benchmark/score_review.py RESULT.json --case R-01 [--json]
    python3 benchmark/score_review.py CANDIDATE.json --case R-01 \
        --compare BASELINE.json [--json]

This is a reproducible local pilot for the Skill's review outputs.  The three
cases under benchmark/input are authored synthetic manuscripts (not the
platform's hidden cases); rubric.json holds their expected finding labels.
The grade is evidence-bound: every required finding must match a located
verbatim excerpt, type, severity, and recommendation keywords, and traps /
unverified confirmations reduce correctness.

The same judge can grade any run of an Agent (for example a plain baseline
result and a result produced after loading this Skill) on the same case, so two
conditions can be compared with one command.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import judge  # noqa: E402


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def summarize(case_id, result, rubric):
    gold = rubric["cases"][case_id]
    contract = load_json(ROOT / "input" / case_id / "case.json")
    graded = judge.grade_result(case_id, result, gold, contract)
    details = graded.get("details") or {}
    return {
        "case": case_id,
        "effect": round(graded.get("effect", 0.0), 4),
        "completion": round(graded.get("completion", 0.0), 4),
        "correctness": round(graded.get("correctness", 0.0), 4),
        "completeness": round(graded.get("completeness", 0.0), 4),
        "verifiability": round(graded.get("verifiability", 0.0), 4),
        "matchedRequired": len(details.get("matched") or {}),
        "missingRequired": details.get("missing") or [],
        "trapHits": len(details.get("trapHits") or []),
        "unmatchedConfirmed": len(details.get("unmatched") or []),
        "errors": details.get("errors") or [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Score a result.json on the synthetic benchmark.")
    parser.add_argument("result", help="path to result.json")
    parser.add_argument("--case", required=True, help="benchmark case id (for example R-01)")
    parser.add_argument("--rubric", default=str(ROOT / "rubric.json"), help="path to rubric.json")
    parser.add_argument("--compare", help="optional baseline result.json; prints deltas")
    parser.add_argument("--json", action="store_true", help="print machine-readable JSON")
    args = parser.parse_args()

    rubric = load_json(args.rubric)
    if args.case not in (rubric.get("cases") or {}):
        print(f"ERROR: unknown case {args.case!r}; available: {sorted((rubric.get('cases') or {}).keys())}", file=sys.stderr)
        return 2
    result = load_json(args.result)
    summary = summarize(args.case, result, rubric)
    payload = {"result": summary}
    if args.compare:
        baseline = load_json(args.compare)
        base_summary = summarize(args.case, baseline, rubric)
        payload["baseline"] = base_summary
        payload["delta"] = {
            key: round(summary[key] - base_summary[key], 4)
            for key in ("effect", "completion", "correctness", "completeness", "verifiability")
        }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for label, row in (("result", summary), ("baseline", payload.get("baseline"))):
            if not row:
                continue
            print(
                f"{label}: case={row['case']} effect={row['effect']:.4f} "
                f"completion={row['completion']:.4f} correctness={row['correctness']:.4f} "
                f"completeness={row['completeness']:.4f} verifiability={row['verifiability']:.4f} "
                f"matched={row['matchedRequired']} missing={len(row['missingRequired'])} "
                f"trapHits={row['trapHits']} unmatchedConfirmed={row['unmatchedConfirmed']}"
            )
        if "delta" in payload:
            print("delta: " + " ".join(f"{k}={v:+.4f}" for k, v in payload["delta"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
