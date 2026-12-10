#!/usr/bin/env python3
"""Deterministic validator for source-grounded experimental protocols.

This script is a *checker*, not a planner. It never invents values: when the
case does not supply a threshold or a finite domain, the corresponding check is
reported as ``not_verifiable`` instead of guessed. Run it after the candidate
plans exist and before a plan is selected.

Usage:
    python3 scripts/validate_plan.py --case /input/case.json --plan /app/output/result.json
    python3 scripts/validate_plan.py --case case.json --plan result.json --out check-report.json

Exit status:
    0  no hard check failed (some checks may be ``not_verifiable``)
    1  at least one hard check failed
    2  malformed arguments or unreadable input
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PLACEHOLDER_IDS = {"", "runtime-assigned", "example", "example-1", "tbd", "placeholder", "case_id"}

REQUIRED_ELEMENTS = (
    "hypothesis",
    "variables",
    "controls",
    "steps",
    "parameters",
    "resources",
    "schedule",
    "cost",
    "risks",
    "exceptions",
)

DOMAIN_KEYS = ("finite_domains", "parameter_domains", "domains", "allowed_values")
CONTRACT_KEYS = ("output_contract", "outputContract", "required_fields", "required_fields_contract")


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemExit(f"error: file not found: {path}")
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"error: cannot parse {path}: {exc}")


def walk(node, predicate, path=""):
    """Yield (path, value) for every subtree satisfying ``predicate``."""
    if isinstance(node, dict):
        if predicate(node):
            yield path, node
        for key, value in node.items():
            yield from walk(value, predicate, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk(value, predicate, f"{path}[{index}]")


def collect_domains(case):
    """Collect finite parameter domains declared anywhere in the case.

    Recognised shapes (the case is authoritative and may nest them freely)::

        {"name": "temperature", "unit": "C", "min": 20, "max": 80}
        {"parameter": "pH", "allowed": [6.0, 6.5, 7.0]}
        {"name": "volume", "values": [10, 20, 50], "unit": "uL"}
    """
    domains = {}
    for _, section in walk(case, lambda n: any(k in n for k in DOMAIN_KEYS)):
        for key in DOMAIN_KEYS:
            if key not in section:
                continue
            entries = section[key]
            if isinstance(entries, dict):
                entries = [dict(v, name=k) if isinstance(v, dict) else {"name": k, "values": v}
                           for k, v in entries.items()]
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("name") or entry.get("parameter") or entry.get("id")
                if not name:
                    continue
                domains[str(name).strip().lower()] = entry
    return domains


def match_domain(name, unit, domains):
    key = str(name).strip().lower()
    if key in domains:
        return domains[key]
    for candidate, entry in domains.items():
        if candidate == key:
            return entry
    return None


def numeric(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def check(cid, status, detail, evidence=""):
    return {"id": cid, "status": status, "detail": detail, "evidence": evidence}


def contract_keys(plan):
    for key in CONTRACT_KEYS:
        value = plan.get(key)
        if isinstance(value, list):
            return [str(v) for v in value]
        if isinstance(value, dict):
            for nested_key in ("required_fields", "required"):
                nested = value.get(nested_key)
                if isinstance(nested, list):
                    return [str(v) for v in nested]
            for nested_key in ("fields", "properties"):
                nested = value.get(nested_key)
                if isinstance(nested, dict):
                    return [str(v) for v in nested]
    return []


def validate(case, plan):
    checks = []

    # 1. Case identity -------------------------------------------------------
    case_id = plan.get("case_id") or plan.get("caseId")
    if case_id is None:
        checks.append(check("case_id", "fail", "result.json has no case_id"))
    elif str(case_id).strip().lower() in PLACEHOLDER_IDS:
        checks.append(check("case_id", "fail", f"case_id '{case_id}' is a placeholder"))
    else:
        expected = case.get("case_id") or case.get("caseId") if isinstance(case, dict) else None
        if expected is not None and str(case_id) != str(expected):
            checks.append(check("case_id", "fail", f"case_id '{case_id}' != input case '{expected}'"))
        else:
            checks.append(check("case_id", "pass", f"case_id '{case_id}' preserved"))

    # 2. Output contract -----------------------------------------------------
    keys = contract_keys(plan) or contract_keys(case)
    if not keys:
        checks.append(check("output_contract", "not_verifiable", "no output_contract declared by case or result"))
    else:
        missing = [k for k in keys if k not in plan]
        status = "fail" if missing else "pass"
        checks.append(check("output_contract", status,
                            "all contract fields present" if not missing else f"missing contract fields: {missing}",
                            evidence="result.json"))

    # 3. Candidate structure -------------------------------------------------
    candidates = plan.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        checks.append(check("candidates", "fail", "no candidates[] list in result"))
        return checks
    checks.append(check("candidates", "pass", f"{len(candidates)} candidate plan(s) present"))
    design_keys = (
        "primary_endpoint", "replicate_type_and_n_with_source_or_unknown",
        "allocation_randomization_blocking", "blinding_or_not_applicable",
        "exclusion_rules", "analysis_method", "acceptance_and_falsification_thresholds",
    )
    for index, candidate in enumerate(candidates):
        tag = f"candidate[{index}]"
        if not isinstance(candidate, dict):
            checks.append(check(f"{tag}.structure", "fail", "candidate is not an object"))
            continue
        missing = [key for key in REQUIRED_ELEMENTS if key not in candidate]
        checks.append(check(f"{tag}.elements",
                            "fail" if missing else "pass",
                            f"missing required elements: {missing}" if missing else "six-element coverage present"))
        design = candidate.get("design_analysis")
        if design is not None:
            design_missing = [] if isinstance(design, dict) else design_keys
            if isinstance(design, dict):
                design_missing = [key for key in design_keys if key not in design]
            checks.append(check(f"{tag}.design_analysis",
                                "fail" if design_missing else "pass",
                                f"missing design fields: {list(design_missing)}" if design_missing else
                                "all design fields present"))

        variables = candidate.get("variables")
        if not isinstance(variables, list) or not variables:
            checks.append(check(f"{tag}.variables", "fail", "no operational variables"))
        else:
            bad = [v.get("name", f"#{i}") if isinstance(v, dict) else f"#{i}"
                   for i, v in enumerate(variables)
                   if not isinstance(v, dict)
                   or not (v.get("measurement") or v.get("measure"))
                   or not (v.get("unit") or v.get("units"))]
            checks.append(check(f"{tag}.variables",
                                "fail" if bad else "pass",
                                f"variables lacking measurement/unit: {bad}" if bad else "all variables have measurement and unit"))

        controls = candidate.get("controls")
        if isinstance(controls, list) and controls:
            bad = [c.get("name", f"#{i}") for i, c in enumerate(controls)
                   if isinstance(c, dict) and not c.get("confounder") and not c.get("addresses")]
            checks.append(check(f"{tag}.controls",
                                "fail" if bad else "pass",
                                f"controls without a mapped confounder: {bad}" if bad else "controls map to confounders"))
        else:
            checks.append(check(f"{tag}.controls", "fail", "no controls declared"))

        # 4. Finite-domain / parameter bounds --------------------------------
        domains = collect_domains(case) if isinstance(case, dict) else {}
        parameters = candidate.get("parameters")
        if not isinstance(parameters, list) or not parameters:
            checks.append(check(f"{tag}.parameters", "not_verifiable", "no parameters[] to check"))
        else:
            for pindex, param in enumerate(parameters):
                if not isinstance(param, dict):
                    continue
                name = param.get("name") or param.get("parameter")
                ptag = f"{tag}.parameters[{name or pindex}]"
                value = numeric(param.get("value"))
                lo = numeric(param.get("min") if param.get("min") is not None else param.get("minimum"))
                hi = numeric(param.get("max") if param.get("max") is not None else param.get("maximum"))
                if value is None:
                    checks.append(check(ptag, "not_verifiable", "parameter has no numeric value"))
                    continue
                if lo is not None and value < lo:
                    checks.append(check(ptag, "fail", f"value {value} below declared min {lo}"))
                elif hi is not None and value > hi:
                    checks.append(check(ptag, "fail", f"value {value} above declared max {hi}"))
                else:
                    checks.append(check(ptag, "pass", f"value {value} within [{lo}, {hi}]"))
                domain = match_domain(name, param.get("unit"), domains) if name else None
                if domain is None:
                    continue
                allowed = domain.get("allowed", domain.get("values"))
                dlo = numeric(domain.get("min", domain.get("minimum")))
                dhi = numeric(domain.get("max", domain.get("maximum")))
                if isinstance(allowed, list) and allowed:
                    if value in [numeric(a) for a in allowed]:
                        checks.append(check(ptag + ".domain", "pass", f"value {value} in case domain {allowed}"))
                    else:
                        checks.append(check(ptag + ".domain", "fail", f"value {value} not in case domain {allowed}"))
                elif dlo is not None or dhi is not None:
                    if (dlo is None or value >= dlo) and (dhi is None or value <= dhi):
                        checks.append(check(ptag + ".domain", "pass", f"value {value} within case domain [{dlo}, {dhi}]"))
                    else:
                        checks.append(check(ptag + ".domain", "fail", f"value {value} outside case domain [{dlo}, {dhi}]"))

        # 5. Cost / budget arithmetic ----------------------------------------
        budget = None
        if isinstance(case, dict):
            budget = numeric(case.get("budget", case.get("cost_limit")))
        cost = candidate.get("cost")
        total = None
        if isinstance(cost, dict):
            total = numeric(cost.get("total", cost.get("total_cost")))
        elif isinstance(cost, (int, float)) and not isinstance(cost, bool):
            total = float(cost)
        if budget is None:
            checks.append(check(f"{tag}.budget", "not_verifiable", "case declares no budget"))
        elif total is None:
            checks.append(check(f"{tag}.budget", "not_verifiable", "candidate declares no numeric cost total"))
        elif total > budget:
            checks.append(check(f"{tag}.budget", "fail", f"cost {total} exceeds budget {budget}"))
        else:
            checks.append(check(f"{tag}.budget", "pass", f"cost {total} within budget {budget}"))

    # 6. Selected plan + revision trace --------------------------------------
    selected = plan.get("selected_plan")
    if not isinstance(selected, dict):
        checks.append(check("selected_plan", "fail",
                            "selected_plan must be a standalone plan object, not an alias or diff"))
    else:
        checks.append(check("selected_plan", "pass", "standalone selected plan object present"))
        design = selected.get("design_analysis")
        if isinstance(design, dict):
            design_missing = [key for key in design_keys if key not in design]
            checks.append(check("selected_plan.design_analysis", "fail" if design_missing else "pass",
                                f"missing design fields: {design_missing}" if design_missing
                                else "all design fields present"))
    change = plan.get("change_record")
    if not change:
        checks.append(check("change_record", "not_verifiable", "no change_record provided"))
    else:
        checks.append(check("change_record", "pass", "revision/change record present"))
    return checks


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate a generated experimental protocol result.")
    parser.add_argument("--case", required=True, type=Path, help="path to the runtime case JSON")
    parser.add_argument("--plan", required=True, type=Path, help="path to the generated result.json")
    parser.add_argument("--out", type=Path, default=None, help="optional path for the JSON check report")
    args = parser.parse_args(argv)

    case = load_json(args.case)
    plan = load_json(args.plan)
    checks = validate(case, plan)
    failed = [c for c in checks if c["status"] == "fail"]
    report = {
        "validator": "scripts/validate_plan.py",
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
