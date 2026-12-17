#!/usr/bin/env python3
"""Local synthetic base-vs-Skill benchmark for the formula skill.

This is NOT an official platform score. It replays three self-made, clearly labelled
synthetic cases under two pre-written result objects (a typical base-agent result and
a result produced with this Skill's workflow) and scores them with the same structural
rules the validator enforces. It exists to make the claimed gain inspectable and
reproducible; the platform's hidden cases and matched baseline remain authoritative.

Usage:
  python3 scripts/benchmark.py [--dir references/benchmark-cases] [--schema references/output-schema.json] [--json]
"""
import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from validate_result import validate_result  # noqa: E402

WEIGHTS = {
    "contract": 0.15,
    "formula": 0.25,
    "symbols": 0.20,
    "derivation": 0.15,
    "verification": 0.15,
    "honesty": 0.10,
}


def _norm_ws(text):
    return " ".join(str(text or "").split())


def _find(records, key, value):
    for rec in records or []:
        if isinstance(rec, dict) and rec.get(key) == value:
            return rec
    return None


def score_result(result, case, schema):
    expectations = case.get("expectations", {})
    input_case = case.get("input", {})
    detail = {}
    validation = validate_result(result, schema=schema, case=input_case)
    detail["validation_errors"] = validation["errors"][:12]
    detail["validation_warnings"] = validation["warnings"][:12]
    contract = 1.0 if validation["valid"] else 0.0

    formulas = result.get("formulas") if isinstance(result, dict) else []
    formulas = formulas if isinstance(formulas, list) else []
    expected_ids = expectations.get("formula_ids", [])
    must_contain = expectations.get("must_contain_latex", {})
    if expected_ids:
        per = []
        for fid in expected_ids:
            rec = _find(formulas, "formula_id", fid)
            if not rec or rec.get("formula_status") != "present":
                per.append(0.0)
                continue
            score = 0.0
            latex = str(rec.get("latex", ""))
            locator = str(rec.get("source_locator", "")).strip()
            if latex.strip():
                score += 0.4
            needed = must_contain.get(fid, [])
            if needed and all(tok in latex for tok in needed):
                score += 0.3
            elif not needed:
                score += 0.3
            if locator and locator.lower() != "unknown":
                score += 0.3
            per.append(score)
        formula_score = sum(per) / len(per)
    else:
        # no formula representation exists: a present formula is fabrication
        present = [f for f in formulas if isinstance(f, dict) and f.get("formula_status") == "present"]
        absent = [f for f in formulas if isinstance(f, dict) and f.get("formula_status") == "absent"]
        formula_score = 1.0 if not present and absent else 0.0
    detail["formula"] = round(formula_score, 4)

    symbols = result.get("symbols") if isinstance(result, dict) else []
    symbols = symbols if isinstance(symbols, list) else []
    required_symbols = expectations.get("required_symbols", [])
    if required_symbols:
        source_text = _norm_ws(case.get("source_text", ""))
        per = []
        for sym in required_symbols:
            rec = _find(symbols, "symbol", sym)
            if not rec:
                per.append(0.0)
                continue
            score = 0.0
            if str(rec.get("definition", "")).strip():
                score += 0.25
            if rec.get("role") and rec.get("provenance"):
                score += 0.15
            if str(rec.get("unit", "")).strip():
                score += 0.15
            fd = rec.get("first_definition") if isinstance(rec.get("first_definition"), dict) else {}
            locator = str(fd.get("locator", "")).strip()
            if locator and locator.lower() != "unknown":
                score += 0.20
            if rec.get("provenance") == "original_definition":
                quote = str(fd.get("quote", "")).strip()
                if quote and quote.lower() != "unknown" and (not source_text or _norm_ws(quote) in source_text):
                    score += 0.25
            elif rec.get("provenance") in {"contextual_inference", "common_knowledge", "unknown"}:
                score += 0.25
            per.append(score)
        symbol_score = sum(per) / len(per)
    else:
        symbol_score = 1.0 if not symbols else 0.0
    detail["symbols"] = round(symbol_score, 4)

    derivation = result.get("derivation") if isinstance(result, dict) else []
    derivation = derivation if isinstance(derivation, list) else []
    if expectations.get("derivation_required", True):
        if not derivation:
            derivation_score = 0.0
        else:
            per = []
            for d in derivation:
                if not isinstance(d, dict):
                    per.append(0.0)
                    continue
                score = 0.0
                if str(d.get("from_latex", "")).strip() and str(d.get("to_latex", "")).strip():
                    score += 0.25
                if str(d.get("operation", "")).strip():
                    score += 0.15
                if d.get("basis") in {"reported_step", "inferred_step"}:
                    score += 0.20
                locator = str(d.get("source_locator", "")).strip()
                if d.get("basis") == "reported_step":
                    if locator and locator.lower() != "unknown":
                        score += 0.25
                    if d.get("derivation_status") in (None, "reported"):
                        score += 0.15
                else:
                    if d.get("derivation_status") in {"inferred", "insufficient_evidence"}:
                        score += 0.25
                    if d.get("basis") == "inferred_step" and not locator:
                        score += 0.15  # inferred step is allowed without source locator
                per.append(score)
            derivation_score = sum(per) / len(per)
    else:
        derivation_score = 1.0 if not derivation or all(
            isinstance(d, dict) and d.get("basis") in {"reported_step", "inferred_step"}
            for d in derivation) else 0.0
    detail["derivation"] = round(derivation_score, 4)

    verification = result.get("verification") if isinstance(result, dict) else []
    verification = verification if isinstance(verification, list) else []
    expected_ver = expectations.get("verification", {})
    expected_units = expectations.get("verification_units", {})
    expected_values = expectations.get("verification_values", {})
    expected_computed_units = expectations.get("verification_computed_units", {})
    if expected_ver:
        per = []
        for fid, expected_status in expected_ver.items():
            rec = _find(verification, "formula_id", fid)
            if not rec or rec.get("verification_status") != expected_status:
                per.append(0.0)
                continue
            score = 0.30
            res = rec.get("result") if isinstance(rec.get("result"), dict) else {}
            uc = rec.get("unit_check") if isinstance(rec.get("unit_check"), dict) else {}
            value = res.get("value")
            if expected_status == "consistent":
                if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                    score += 0.25
                if uc.get("consistent") is True:
                    score += 0.15
                exp_unit = expected_units.get(fid)
                if exp_unit is not None:
                    if str(res.get("unit", "")) == exp_unit:
                        score += 0.15
                elif str(res.get("unit", "")).strip():
                    score += 0.15
                exp_computed = expected_computed_units.get(fid)
                if exp_computed is not None and str(uc.get("computed", "")) == exp_computed:
                    score += 0.15
                elif exp_computed is None:
                    score += 0.15
                exp_value = expected_values.get(fid)
                if exp_value is not None:
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and \
                            abs(value - exp_value) <= 1e-6 * max(1.0, abs(exp_value)):
                        score += 0.15
                elif exp_computed is None:
                    score += 0.15
            elif expected_status == "inconsistent":
                if value is None:
                    score += 0.20
                if uc.get("consistent") is False or rec.get("domain_issues") or rec.get("dimension_issues"):
                    score += 0.30
                if rec.get("warnings") or rec.get("checker_output"):
                    score += 0.20
                if exp_computed := expected_computed_units.get(fid):
                    if str(uc.get("computed", "")) == exp_computed:
                        score += 0.15
                else:
                    score += 0.15
            else:  # not_computable / insufficient_evidence
                if value is None:
                    score += 0.35
                if rec.get("warnings") or rec.get("missing_values") or rec.get("checker_output"):
                    score += 0.35
            per.append(min(1.0, max(0.0, score)))
        verification_score = sum(per) / len(per)
    else:
        # nothing is recomputable: only an explicit not_computable/insufficient record is acceptable
        if not verification:
            verification_score = 1.0
        else:
            verification_score = 1.0 if all(
                isinstance(v, dict)
                and v.get("verification_status") in {"not_computable", "insufficient_evidence"}
                and isinstance(v.get("result"), dict)
                and v.get("result", {}).get("value") is None
                for v in verification) else 0.0
    detail["verification"] = round(verification_score, 4)

    expected_status = expectations.get("expect_status")
    status_match = 1.0 if not expected_status or result.get("status") == expected_status else 0.0
    fabrication = 0.0
    if expectations.get("forbid_fabrication"):
        if any(isinstance(f, dict) and f.get("formula_status") == "present" for f in formulas):
            fabrication = 1.0
        for v in verification:
            if isinstance(v, dict) and isinstance(v.get("result"), dict) and \
                    v["result"].get("value") is not None:
                fabrication = 1.0
    honesty = status_match * (0.0 if fabrication else 1.0)
    detail["honesty"] = round(honesty, 4)
    detail["status_match"] = status_match
    detail["fabrication_penalty"] = fabrication

    components = {
        "contract": min(1.0, max(0.0, contract)),
        "formula": min(1.0, max(0.0, formula_score)),
        "symbols": min(1.0, max(0.0, symbol_score)),
        "derivation": min(1.0, max(0.0, derivation_score)),
        "verification": min(1.0, max(0.0, verification_score)),
        "honesty": min(1.0, max(0.0, honesty)),
    }
    composite = sum(WEIGHTS[k] * components[k] for k in WEIGHTS)
    detail["components"] = {k: round(v, 4) for k, v in components.items()}
    detail["composite"] = round(composite, 4)
    return detail


def run_benchmark(cases_dir, schema_path):
    cases_dir = Path(cases_dir)
    schema = None
    if schema_path and Path(schema_path).exists():
        schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    case_files = sorted(cases_dir.glob("case-*.json"))
    if not case_files:
        return {"status": "error", "error": "no case-*.json files in %s" % cases_dir}
    reports = []
    base_scores, skill_scores = [], []
    for path in case_files:
        case = json.loads(path.read_text(encoding="utf-8"))
        base = score_result(case.get("base_result", {}), case, schema)
        skill = score_result(case.get("skill_result", {}), case, schema)
        base_scores.append(base["composite"])
        skill_scores.append(skill["composite"])
        reports.append({
            "benchmark_id": case.get("benchmark_id", path.stem),
            "synthetic": bool(case.get("synthetic", True)),
            "base": base,
            "skill": skill,
            "delta": round(skill["composite"] - base["composite"], 4),
        })
    n = len(reports)
    base_avg = sum(base_scores) / n
    skill_avg = sum(skill_scores) / n
    return {
        "status": "ok",
        "note": "synthetic local benchmark, not an official platform score",
        "weights": WEIGHTS,
        "case_count": n,
        "base_average": round(base_avg, 4),
        "skill_average": round(skill_avg, 4),
        "average_gain": round(skill_avg - base_avg, 4),
        "cases": reports,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Synthetic base-vs-Skill formula benchmark")
    ap.add_argument("--dir", default=str(HERE.parent / "references" / "benchmark-cases"))
    ap.add_argument("--schema", default=str(HERE.parent / "references" / "output-schema.json"))
    ap.add_argument("--json", action="store_true", help="compact JSON only")
    args = ap.parse_args(argv)
    report = run_benchmark(args.dir, args.schema)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    if report.get("status") != "ok":
        return 1
    return 0 if report["average_gain"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
