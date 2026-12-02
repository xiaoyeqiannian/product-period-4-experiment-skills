#!/usr/bin/env python3
"""Adversarial self-test for the aligned plan comparator.

Applies four independent mutations to a supplied case JSON -- equipment
unavailable, consumables over budget, parameter domain conflict, and all plans
infeasible -- runs ``compare_plans.py`` on each mutant, and asserts that the
mutant hits the corresponding hard gate, keeps the decision honest, and that
the four mutants produce four distinct (status, decision, failed-gate) outcomes.

This script only constructs synthetic mutations of the caller's own input; it
does not invent organizer data and it does not submit anything.

Usage:
    python3 adversarial_selftest.py --case /input/case.json \
        --script scripts/compare_plans.py --out /tmp/adversarial
"""
import argparse
import copy
import json
import os
import subprocess
import sys

KINDS = ("equipment_unavailable", "consumables_over_budget",
         "parameter_domain_conflict", "all_infeasible")
WANTED_GATE = {
    "equipment_unavailable": "equipment",
    "consumables_over_budget": "budget",
    "parameter_domain_conflict": "parameter_domain",
}


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def equipment_of(case):
    return {item.get("id"): item for item in (case.get("resources") or {}).get("equipment", [])}


def consumables_of(case):
    return {item.get("id"): item for item in (case.get("resources") or {}).get("consumables", [])}


def versions(case):
    for plan in case.get("plans") or []:
        for version in plan.get("versions") or [plan]:
            yield plan, version


def cost_of(case, version):
    requirements = version.get("requirements") or {}
    total = 0.0
    for eq_id, hours in (requirements.get("equipment_hours") or {}).items():
        spec = equipment_of(case).get(eq_id)
        if spec and spec.get("hourly_rate") is not None:
            total += float(hours) * float(spec["hourly_rate"])
    for con_id, req in (requirements.get("consumables") or {}).items():
        spec = consumables_of(case).get(con_id)
        if spec and spec.get("unit_price") is not None:
            total += float((req or {}).get("quantity") or 0) * float(spec["unit_price"])
    labor = (case.get("resources") or {}).get("labor") or {}
    if requirements.get("labor_days") is not None and labor.get("rate_per_day") is not None:
        total += float(requirements["labor_days"]) * float(labor["rate_per_day"])
    return round(total, 4)


def find_plan(case, plan_id):
    for plan in case.get("plans") or []:
        if plan.get("plan_id") == plan_id:
            return plan
    return None


def mutate(case, kind, target_plan_id):
    mutated = copy.deepcopy(case)
    if kind == "all_infeasible":
        for constraint in mutated.get("hard_constraints") or []:
            if constraint.get("kind") == "budget":
                constraint["limit"] = -1.0
                return mutated, {"budget_limit": -1.0}
        mutated.setdefault("hard_constraints", []).append({
            "id": "MUT-BUDGET-NONE", "kind": "budget", "operator": "<=", "limit": -1.0,
            "unit": "CNY", "locator": "adversarial#all_infeasible"})
        return mutated, {"budget_limit": -1.0}
    plan = find_plan(mutated, target_plan_id)
    if plan is None:
        return None, None
    version = (plan.get("versions") or [plan])[0]
    if kind == "equipment_unavailable":
        eq_ids = list((version.get("requirements") or {}).get("equipment_hours") or {})
        if not eq_ids:
            return None, None
        eq_id = eq_ids[0]
        for spec in (mutated.get("resources") or {}).get("equipment") or []:
            if spec.get("id") == eq_id:
                spec["available"] = False
                return mutated, {"equipment_id": eq_id}
        return None, None
    if kind == "consumables_over_budget":
        budget = next((float(c["limit"]) for c in mutated.get("hard_constraints") or []
                       if c.get("kind") == "budget"), None)
        requirements = (version.get("requirements") or {}).get("consumables") or {}
        if budget is None or not requirements:
            return None, None
        spec_map = consumables_of(mutated)
        con_id = max(requirements, key=lambda cid: float((requirements[cid] or {}).get("quantity") or 0)
                     * float((spec_map.get(cid) or {}).get("unit_price") or 0))
        spec = spec_map.get(con_id)
        old = float(spec["unit_price"])
        quantity = float(requirements[con_id]["quantity"])
        other = cost_of(mutated, version) - quantity * old
        spec["unit_price"] = round(max(old * 2.0, (budget * 1.05 - other) / quantity), 4)
        for _, record in versions(mutated):
            declared = record.get("declared_totals")
            if isinstance(declared, dict) and declared.get("cost_cny") is not None:
                declared["cost_cny"] = cost_of(mutated, record)
        return mutated, {"consumable_id": con_id, "old_unit_price": old,
                         "new_unit_price": spec["unit_price"]}
    if kind == "parameter_domain_conflict":
        all_rows = list(versions(mutated))
        parameter = next((p for p in (version.get("parameters") or {})
                          if all(p in (v.get("parameters") or {}) for _, v in all_rows)), None)
        parameter = parameter or next(iter((version.get("parameters") or {})), None)
        if parameter is None:
            return None, None
        value = float(version["parameters"][parameter]["value"])
        others = [float(v["parameters"][parameter]["value"]) for p, v in all_rows
                  if p.get("plan_id") != target_plan_id
                  and (v.get("parameters") or {}).get(parameter, {}).get("value") is not None]
        if others:
            anchor = min(others, key=lambda item: abs(item - value))
            half = max(abs(anchor - value) / 4.0, 0.5)
            low, high = anchor - half, anchor + half
        else:
            span = max(abs(value) * 0.1, 1.0)
            low, high = value + span, value + span + 1.0
        if low <= value <= high:
            low, high = high, high + max(abs(value) * 0.1, 1.0)
        mutated.setdefault("hard_constraints", []).append({
            "id": "MUT-PARAM-%s" % parameter, "kind": "parameter_domain",
            "parameter": parameter, "operator": "within", "limit": [low, high],
            "unit": version["parameters"][parameter].get("unit") or "",
            "locator": "adversarial#parameter_domain_conflict"})
        return mutated, {"parameter": parameter, "new_limit": [low, high]}
    return None, None


def run(script, case_path, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    completed = subprocess.run([sys.executable, script, "--input", case_path,
                                "--output", out_dir, "--quiet"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    result_path = os.path.join(out_dir, "result.json")
    if not os.path.exists(result_path):
        return None, completed
    return load(result_path), completed


def signature(result):
    failed = []
    for row in result.get("comparison_matrix") or []:
        failed.extend(row.get("failed_constraints") or [])
    return (result.get("status"),
            (result.get("decision") or {}).get("selected_plan_id"),
            tuple(sorted(str(item) for item in failed)))


def inspect(kind, target, result):
    issues = []
    records = {plan.get("plan_id"): plan for plan in result.get("plans") or []}
    if kind == "all_infeasible":
        if result.get("status") != "no_feasible_plan":
            issues.append("expected no_feasible_plan, got %s" % result.get("status"))
        if any(record.get("hard_pass") for record in result.get("plans") or []):
            issues.append("expected every plan infeasible")
        return issues
    record = records.get(target)
    if record is None:
        return ["target plan missing from result"]
    wanted = WANTED_GATE[kind]
    hits = [gate for gate in record.get("feasibility_gates") or []
            if gate.get("kind") == wanted and gate.get("pass") is False]
    if kind == "parameter_domain_conflict":
        hits = [gate for gate in hits if str(gate.get("constraint_id", "")).startswith("MUT-PARAM")]
    if not hits:
        issues.append("target %s did not fail the expected %s gate" % (target, wanted))
    if (result.get("decision") or {}).get("selected_plan_id") == target:
        issues.append("knocked-out target was still selected")
    return issues


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--script", default=os.path.join(os.path.dirname(__file__), "compare_plans.py"))
    parser.add_argument("--out", default="/tmp/adversarial-selftest")
    parser.add_argument("--layer", default=None)
    args = parser.parse_args(argv)
    case = load(args.case)
    plan_ids = [plan.get("plan_id") for plan in case.get("plans") or []]
    chosen = {}
    signatures = {}
    for kind in KINDS:
        options = []
        targets = [None] if kind == "all_infeasible" else plan_ids
        for target in targets:
            mutated, provenance = mutate(case, kind, target)
            if mutated is None:
                continue
            mutant_path = os.path.join(args.out, "%s-%s.json" % (kind, target))
            os.makedirs(args.out, exist_ok=True)
            with open(mutant_path, "w", encoding="utf-8") as handle:
                json.dump(mutated, handle, ensure_ascii=False, indent=2)
            command = [sys.executable, args.script, "--input", mutant_path,
                       "--output", os.path.join(args.out, "%s-%s" % (kind, target)), "--quiet"]
            if args.layer:
                command.extend(["--layer", args.layer])
            completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            result_path = os.path.join(args.out, "%s-%s" % (kind, target), "result.json")
            if not os.path.exists(result_path):
                options.append({"target_plan_id": target, "issues": ["no result: %s" % completed.stderr[-300:]],
                                "result_path": None})
                continue
            result = load(result_path)
            options.append({"target_plan_id": target, "provenance": provenance,
                            "issues": inspect(kind, target, result),
                            "signature": signature(result), "result_path": result_path})
        valid = [option for option in options if not option["issues"]]
        chosen[kind] = valid[0] if valid else (options[0] if options else None)
    for kind, option in chosen.items():
        if option and "signature" in option:
            signatures[kind] = option["signature"]
    unique = len(set(signatures.values()))
    all_hit = all(option and not option["issues"] for option in chosen.values())
    report = {
        "case": os.path.abspath(args.case),
        "kinds": {kind: chosen[kind] for kind in KINDS},
        "mutations_run": sum(1 for option in chosen.values() if option),
        "all_hit_expected_gate": all_hit,
        "distinct_outcomes": unique,
        "distinctness_ok": unique == len(KINDS),
        "passed": all_hit and unique == len(KINDS),
    }
    with open(os.path.join(args.out, "adversarial_report.json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps({key: report[key] for key in
                      ("mutations_run", "all_hit_expected_gate", "distinct_outcomes",
                       "distinctness_ok", "passed")}, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
