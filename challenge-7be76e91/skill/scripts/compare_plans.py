#!/usr/bin/env python3
"""Deterministic aligned-plan comparator.

Reads the runtime case JSON (default /input/case.json), expands every versioned
candidate plan, evaluates every supplied hard constraint, builds a source-linked
arithmetic ledger, scores feasible plans, perturbs decision inputs by +/-20%, and
writes a contract-complete result.json.

The script never invents a numeric value: every operand in the ledger points at
a JSON location in the case input or a locator string supplied by that input.
Missing values stay null and are reported under uncertainty.

Usage:
    python3 compare_plans.py --input /input/case.json --output /app/output \
        [--task /input/task.md] [--quiet]
"""
import argparse
import hashlib
import json
import os
import sys

# Feature layers. The integrated Skill enables all of them; the ablation layers
# let the same independent scorer attribute each hypothesis separately.
LAYER_H1 = "h1"       # deterministic extraction + hard gates + arithmetic ledger
LAYER_H1H2 = "h1h2"   # + explicit selection rule and +/-20% sensitivity
LAYER_FULL = "full"   # + categorised confirmations and risk-field validation
LAYERS = (LAYER_H1, LAYER_H1H2, LAYER_FULL)
LAYER = LAYER_FULL
ENABLE_SENSITIVITY = True
ENABLE_CATEGORISED_CONFIRMATIONS = True
ENABLE_RISK_VALIDATION = True

TOLERANCE_REL = 0.005
TOLERANCE_ABS = 0.01
PERTURBATION = 0.20
SELECTION_RULE = (
    "Hard constraints are gates: any failed gate excludes the plan before scoring. "
    "Remaining plans are ranked by the weight-normalised 0-5 soft score; ties break on "
    "lower recomputed cost, then shorter calendar time. Every weight and every priced "
    "resource is then perturbed by +/-20% one at a time and the winner is re-derived."
)
SELECTION_RULE_BASIC = (
    "Hard constraints are gates: any failed gate excludes the plan before scoring. "
    "Remaining plans are ranked by the weight-normalised 0-5 soft score; ties break on "
    "lower recomputed cost, then shorter calendar time. No sensitivity perturbation "
    "is run in this layer."
)
ROW_FIELDS = [
    "plan_id", "version_id", "label", "status", "hard_pass", "failed_constraints",
    "total_cost_cny", "calendar_days", "longest_lead_time_days", "equipment_hours",
    "temperature_ok", "weighted_score", "evidence_strength",
]
PLAN_KEYS = ("plans", "candidate_plans", "candidates", "protocols")
CONSTRAINT_KEYS = ("hard_constraints", "constraints", "hard_limits", "gates")
WEIGHT_KEYS = ("weights", "scoring_weights", "soft_weights", "criteria_weights")
RESOURCE_KEYS = ("resources", "resource_contracts", "lab_resources")
CONTRACT_KEYS = ("output_contract", "outputContract", "required_output_fields")
_KEY_ALIAS = {}


class CaseError(Exception):
    pass


def load_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        raise CaseError("input file not found: %s" % path)
    except json.JSONDecodeError as exc:
        raise CaseError("input is not valid JSON: %s (%s)" % (path, exc))


def sha256_file(path):
    if not path or not os.path.exists(path):
        return None
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pointer(*parts):
    out = "case.json#"
    for part in parts:
        if isinstance(part, int):
            out += "/%d" % part
        else:
            actual = _KEY_ALIAS.get(str(part), str(part))
            out += "/" + actual.replace("~", "~0").replace("/", "~1")
    return out


def set_layer(name):
    """Select which independently testable feature layer this run implements."""
    global LAYER, ENABLE_SENSITIVITY, ENABLE_CATEGORISED_CONFIRMATIONS
    global ENABLE_RISK_VALIDATION, SELECTION_RULE
    if name not in LAYERS:
        raise CaseError("unknown layer %s (expected one of %s)" % (name, ", ".join(LAYERS)))
    LAYER = name
    ENABLE_SENSITIVITY = name in (LAYER_H1H2, LAYER_FULL)
    ENABLE_CATEGORISED_CONFIRMATIONS = name == LAYER_FULL
    ENABLE_RISK_VALIDATION = name == LAYER_FULL
    SELECTION_RULE = SELECTION_RULE if ENABLE_SENSITIVITY else SELECTION_RULE_BASIC


def contract_fields(contract):
    """Return the field names a result must expose for the supplied contract."""
    fields = []

    def add(item):
        if isinstance(item, str):
            fields.append(item)
        elif isinstance(item, dict):
            for key in ("field", "name", "id"):
                if item.get(key):
                    fields.append(str(item[key]))
                    break

    if isinstance(contract, dict):
        for key, value in contract.items():
            if key in ("fields", "required_fields", "output_fields") and isinstance(value, list):
                for item in value:
                    add(item)
            else:
                fields.append(str(key))
    elif isinstance(contract, list):
        for item in contract:
            add(item)
    return fields


def validate_risks(rows):
    """Return one entry per risk record that lacks an executable field chain."""
    required = ("trigger", "consequence", "mitigation", "fallback")
    issues = []
    for row in rows:
        for index, risk in enumerate(row["version"].get("risks") or []):
            missing = [field for field in required
                       if not str((risk or {}).get(field, "") or "").strip()]
            if missing:
                issues.append({
                    "plan_id": row["plan_id"],
                    "version_id": row["version_id"],
                    "risk_index": index,
                    "missing_fields": missing,
                })
    return issues


def _first_key(case, keys):
    for key in keys:
        if key in case and case[key] not in (None, "", [], {}):
            return key
    return None


def normalize_case(case):
    """Tolerate common schema spellings without inventing any scientific value.

    The original key names are remembered so generated locators point at the
    actual input document rather than at the normalised alias.
    """
    global _KEY_ALIAS
    alias = dict(case.get("_normalization") or {})
    plan_key = _first_key(case, PLAN_KEYS)
    if plan_key and plan_key != "plans":
        case["plans"] = case[plan_key]
        alias["plans"] = plan_key
    plans = case.get("plans")
    if isinstance(plans, dict):
        case["plans"] = [plans[key] for key in sorted(plans)]
        alias["plans"] = alias.get("plans", "plans")
    for plan in case.get("plans") or []:
        if not isinstance(plan, dict):
            continue
        versions = plan.get("versions")
        if isinstance(versions, dict):
            plan["versions"] = [versions[key] for key in sorted(versions)]
        elif versions is None:
            # A bare candidate object is treated as a one-version plan; the
            # original object is kept so field pointers still resolve.
            plan["versions"] = [plan]

    constraint_key = _first_key(case, CONSTRAINT_KEYS)
    if constraint_key and constraint_key != "hard_constraints":
        value = case[constraint_key]
        if isinstance(value, dict):
            value = value.get("hard") or value.get("hard_constraints") or value.get("constraints") or []
        if value:
            case["hard_constraints"] = value
            alias["hard_constraints"] = constraint_key

    resource_key = _first_key(case, RESOURCE_KEYS)
    if resource_key and resource_key != "resources":
        value = case[resource_key]
        if isinstance(value, dict):
            case["resources"] = value
            alias["resources"] = resource_key
    if not isinstance(case.get("resources"), dict):
        collected = {}
        for key in ("equipment", "consumables", "labor", "labor_rate"):
            if key in case:
                collected[key] = case[key]
        if collected:
            if "labor_rate" in collected and "labor" not in collected:
                collected["labor"] = collected.pop("labor_rate")
            case["resources"] = collected
            alias["resources"] = "top_level_resources"

    weight_key = _first_key(case, WEIGHT_KEYS)
    if weight_key and weight_key != "weights":
        case["weights"] = case[weight_key]
        alias["weights"] = weight_key

    contract_key = _first_key(case, CONTRACT_KEYS)
    if contract_key and contract_key != "output_contract":
        case["output_contract"] = case[contract_key]
        alias["output_contract"] = contract_key

    case["_normalization"] = alias
    _KEY_ALIAS = alias
    return case


def flatten_versions(case):
    plans = case.get("plans") or []
    if not plans:
        raise CaseError("case.plans is missing or empty")
    rows = []
    for p_index, plan in enumerate(plans):
        versions = plan.get("versions")
        if not versions:
            raise CaseError("plan %s has no versions" % plan.get("plan_id", p_index))
        for v_index, version in enumerate(versions):
            rows.append({
                "plan": plan,
                "version": version,
                "plan_index": p_index,
                "version_index": v_index,
                "plan_id": str(plan.get("plan_id", "P%d" % (p_index + 1))),
                "version_id": str(version.get("version_id", "v%d" % (v_index + 1))),
                "source": pointer("plans", p_index, "versions", v_index),
            })
    return rows


def equipment_map(case):
    return {item.get("id"): item for item in (case.get("resources") or {}).get("equipment", [])}


def consumable_map(case):
    return {item.get("id"): item for item in (case.get("resources") or {}).get("consumables", [])}


def labor_spec(case):
    return (case.get("resources") or {}).get("labor") or {}


def cost_ledger(case, row):
    """Return (total, components, missing) with one source-linked entry per component."""
    version = row["version"]
    requirements = version.get("requirements") or {}
    equipment = equipment_map(case)
    consumables = consumable_map(case)
    labor = labor_spec(case)
    components = []
    missing = []
    total = 0.0
    equip_hours = requirements.get("equipment_hours") or {}
    for eq_id, hours in equip_hours.items():
        spec = equipment.get(eq_id)
        loc = pointer("plans", row["plan_index"], "versions", row["version_index"],
                      "requirements", "equipment_hours", eq_id)
        if not spec or spec.get("hourly_rate") is None:
            missing.append("no hourly rate for equipment %s" % eq_id)
            continue
        amount = float(hours) * float(spec["hourly_rate"])
        total += amount
        components.append({
            "name": "%s equipment time" % eq_id,
            "formula": "hours * hourly_rate",
            "operands": [
                {"name": "hours", "value": hours, "unit": spec.get("unit", "h"), "locator": loc},
                {"name": "hourly_rate", "value": spec["hourly_rate"],
                 "unit": "%s/%s" % (spec.get("currency", "CNY"), spec.get("unit", "h")),
                 "locator": spec.get("locator") or pointer("resources", "equipment")},
            ],
            "recomputed": round(amount, 4),
            "unit": spec.get("currency", "CNY"),
            "locator": loc,
        })
    for con_id, spec_req in (requirements.get("consumables") or {}).items():
        spec = consumables.get(con_id)
        quantity = (spec_req or {}).get("quantity")
        loc = pointer("plans", row["plan_index"], "versions", row["version_index"],
                      "requirements", "consumables", con_id, "quantity")
        if not spec or spec.get("unit_price") is None or quantity is None:
            missing.append("no unit price or quantity for consumable %s" % con_id)
            continue
        amount = float(quantity) * float(spec["unit_price"])
        total += amount
        components.append({
            "name": "%s consumable" % con_id,
            "formula": "quantity * unit_price",
            "operands": [
                {"name": "quantity", "value": quantity, "unit": spec_req.get("unit", spec.get("unit")),
                 "locator": loc},
                {"name": "unit_price", "value": spec["unit_price"],
                 "unit": "%s/%s" % (spec.get("currency", "CNY"), spec.get("unit", "each")),
                 "locator": spec.get("locator") or pointer("resources", "consumables")},
            ],
            "recomputed": round(amount, 4),
            "unit": spec.get("currency", "CNY"),
            "locator": loc,
        })
    labor_days = requirements.get("labor_days")
    if labor_days is None or labor.get("rate_per_day") is None:
        missing.append("no labor days or labor rate")
    else:
        amount = float(labor_days) * float(labor["rate_per_day"])
        total += amount
        components.append({
            "name": "labor",
            "formula": "labor_days * rate_per_day",
            "operands": [
                {"name": "labor_days", "value": labor_days, "unit": "person-day",
                 "locator": pointer("plans", row["plan_index"], "versions",
                                    row["version_index"], "requirements", "labor_days")},
                {"name": "rate_per_day", "value": labor["rate_per_day"],
                 "unit": "%s/person-day" % labor.get("currency", "CNY"),
                 "locator": labor.get("locator") or pointer("resources", "labor")},
            ],
            "recomputed": round(amount, 4),
            "unit": labor.get("currency", "CNY"),
            "locator": pointer("plans", row["plan_index"], "versions",
                               row["version_index"], "requirements", "labor_days"),
        })
    return round(total, 4), components, missing


def time_ledger(row):
    parts = row["version"].get("time_components") or {}
    components = []
    total = 0.0
    for name, days in parts.items():
        total += float(days)
        components.append({
            "name": name,
            "formula": "days",
            "operands": [{"name": "days", "value": days, "unit": "days",
                          "locator": pointer("plans", row["plan_index"], "versions",
                                             row["version_index"], "time_components", name)}],
            "recomputed": round(float(days), 4),
            "unit": "days",
            "locator": pointer("plans", row["plan_index"], "versions",
                               row["version_index"], "time_components", name),
        })
    return round(total, 4), components


def longest_lead_time(case, row, missing):
    consumables = consumable_map(case)
    required = (row["version"].get("requirements") or {}).get("consumables") or {}
    leads = []
    for con_id in required:
        spec = consumables.get(con_id)
        if not spec or spec.get("lead_time_days") is None:
            missing.append("no lead time for consumable %s" % con_id)
            continue
        leads.append(float(spec["lead_time_days"]))
    return max(leads) if leads else None


def total_equipment_hours(row):
    hours = (row["version"].get("requirements") or {}).get("equipment_hours") or {}
    return round(sum(float(value) for value in hours.values()), 4)


def evaluate_gates(case, row, total_cost, lead_time):
    """Evaluate every supplied hard constraint and preserve observed/limit/unit/locator."""
    version = row["version"]
    requirements = version.get("requirements") or {}
    equipment = equipment_map(case)
    gates = []
    missing = []
    for c_index, constraint in enumerate(case.get("hard_constraints") or []):
        kind = constraint.get("kind")
        gate = {
            "constraint_id": constraint.get("id"),
            "kind": kind,
            "label": constraint.get("label", ""),
            "observed": None,
            "limit": constraint.get("limit"),
            "unit": constraint.get("unit"),
            "pass": None,
            "locator": constraint.get("locator") or pointer("hard_constraints", c_index),
            "detail": "",
        }
        if kind == "budget":
            gate["observed"] = total_cost
            gate["pass"] = total_cost <= float(constraint["limit"])
            gate["detail"] = "recomputed total %.2f %s vs limit %.2f %s" % (
                total_cost, constraint.get("unit", "CNY"),
                float(constraint["limit"]), constraint.get("unit", "CNY"))
        elif kind == "equipment":
            eq_id = constraint.get("equipment_id")
            spec = equipment.get(eq_id)
            required_hours = float((requirements.get("equipment_hours") or {}).get(eq_id, 0))
            if spec is None:
                gate["observed"] = None
                gate["pass"] = False
                gate["detail"] = "equipment %s is not declared in resources" % eq_id
                missing.append("equipment %s missing from resources" % eq_id)
            else:
                installed = bool(spec.get("available"))
                enough = (spec.get("available_hours") is None
                          or required_hours <= float(spec["available_hours"]))
                gate["observed"] = {
                    "available": installed,
                    "hours_required": required_hours,
                    "hours_available": spec.get("available_hours"),
                }
                gate["unit"] = "boolean+hours"
                gate["pass"] = installed and enough
                gate["detail"] = "%s available=%s; %.1f h required vs %s h listed" % (
                    eq_id, installed, required_hours, spec.get("available_hours"))
                gate["locator"] = spec.get("locator") or gate["locator"]
        elif kind == "lead_time":
            gate["observed"] = lead_time
            if lead_time is None:
                gate["pass"] = False
                gate["detail"] = "lead time unavailable"
            else:
                gate["pass"] = lead_time <= float(constraint["limit"])
                gate["detail"] = "longest lead %.0f days vs limit %.0f days" % (
                    lead_time, float(constraint["limit"]))
        elif kind == "parameter_domain":
            param = constraint.get("parameter")
            spec = (version.get("parameters") or {}).get(param)
            low, high = constraint["limit"]
            if spec is None or spec.get("value") is None:
                gate["observed"] = None
                gate["pass"] = False
                gate["detail"] = "parameter %s missing" % param
                missing.append("parameter %s missing" % param)
            else:
                value = float(spec["value"])
                gate["observed"] = value
                gate["unit"] = spec.get("unit", constraint.get("unit"))
                gate["pass"] = low <= value <= high
                gate["detail"] = "%s=%.3f %s vs domain [%s, %s]" % (
                    param, value, gate["unit"], low, high)
                gate["locator"] = spec.get("locator") or gate["locator"]
        else:
            gate["pass"] = None
            gate["detail"] = "unsupported constraint kind; not silently passed"
            missing.append("unsupported constraint kind %s" % kind)
        gates.append(gate)
    return gates, missing


def soft_weights(case):
    weights = case.get("weights") or {}
    if not weights:
        return None
    return {key: float(value) for key, value in weights.items()}


def weighted_score(row, weights):
    scores = row["version"].get("soft_scores") or {}
    if not weights:
        return None, "no weights supplied"
    missing = [key for key in weights if scores.get(key) is None]
    if missing:
        return None, "missing soft scores: %s" % ", ".join(sorted(missing))
    total_weight = sum(weights.values())
    if total_weight <= 0:
        return None, "weights sum to zero"
    value = sum(weights[key] * float(scores[key]) / 5.0 for key in weights) / total_weight
    return round(value * 100.0, 2), None


def rank_rows(rows, weights):
    scored = []
    for row in rows:
        if not row.get("feasible"):
            continue
        score, _ = weighted_score(row, weights)
        if score is None:
            continue
        scored.append((score, row["total_cost"], row["calendar_days"], row["plan_id"],
                       row["version_id"], row))
    scored.sort(key=lambda item: (-item[0], item[1], item[2], item[3], item[4]))
    return scored


def perturb_weights(weights, key, factor):
    adjusted = dict(weights)
    adjusted[key] = weights[key] * factor
    return adjusted


def selection_from(scored):
    if not scored:
        return None
    return scored[0][5]


def sensitivity(case, rows, weights):
    if not ENABLE_SENSITIVITY:
        return {"method": "not_run", "entries": [], "winner_flips": 0,
                "summary": "sensitivity layer disabled in this candidate"}
    entries = []
    if not weights:
        return {"method": "not_run", "entries": [], "winner_flips": 0,
                "summary": "no weights supplied"}
    base_winner = selection_from(rank_rows(rows, weights))
    base_id = base_winner["plan_id"] if base_winner else None
    for key in weights:
        for factor in (1.0 + PERTURBATION, 1.0 - PERTURBATION):
            adjusted = perturb_weights(weights, key, factor)
            ranked = rank_rows(rows, adjusted)
            winner = selection_from(ranked)
            winner_id = winner["plan_id"] if winner else None
            entries.append({
                "perturbation_type": "weight",
                "target": key,
                "factor": round(factor, 4),
                "base_winner": base_id,
                "winner_after": winner_id,
                "ranking": [item[3] for item in ranked],
                "flipped": winner_id != base_id,
                "feasibility_changed": False,
                "method": "other weights fixed; weighted score recomputed on the same feasible set",
            })
    resources = case.get("resources") or {}
    rate_targets = []
    for index, spec in enumerate(resources.get("equipment") or []):
        if spec.get("hourly_rate") is not None:
            rate_targets.append(("equipment_rate", spec.get("id"), index,
                                 spec.get("locator") or pointer("resources", "equipment", index)))
    for index, spec in enumerate(resources.get("consumables") or []):
        if spec.get("unit_price") is not None:
            rate_targets.append(("consumable_price", spec.get("id"), index,
                                 spec.get("locator") or pointer("resources", "consumables", index)))
    for kind, target, index, locator in rate_targets:
        for factor in (1.0 + PERTURBATION, 1.0 - PERTURBATION):
            mutated = json.loads(json.dumps(case))
            collection = "equipment" if kind == "equipment_rate" else "consumables"
            field = "hourly_rate" if kind == "equipment_rate" else "unit_price"
            mutated["resources"][collection][index][field] = (
                float(mutated["resources"][collection][index][field]) * factor)
            recomputed = rebuild_rows(mutated)
            ranked = rank_rows(recomputed, weights)
            winner = selection_from(ranked)
            winner_id = winner["plan_id"] if winner else None
            before_feasible = {row["plan_id"] for row in rows if row.get("feasible")}
            after_feasible = {row["plan_id"] for row in recomputed if row.get("feasible")}
            entries.append({
                "perturbation_type": kind,
                "target": target,
                "factor": round(factor, 4),
                "base_winner": base_id,
                "winner_after": winner_id,
                "ranking": [item[3] for item in ranked],
                "flipped": winner_id != base_id,
                "feasibility_changed": before_feasible != after_feasible,
                "locator": locator,
                "method": "single resource price or rate changed; costs, budget gate and ranking recomputed",
            })
    flips = sum(1 for entry in entries if entry["flipped"])
    return {
        "method": "+/-20% single-factor perturbation; weights renormalised implicitly; "
                  "costs, gates and ranking recomputed from source operands",
        "base_winner": base_id,
        "entries": entries,
        "winner_flips": flips,
        "summary": "%d of %d perturbations changed the winning plan" % (flips, len(entries)),
    }


def confirmation_items(case, rows):
    items = []
    seen = set()
    def add(item, source_plan=None):
        if not isinstance(item, dict):
            item = {"item": str(item), "status": "unconfirmed"}
        category = str(item.get("category") or "expert").strip().lower()
        if ENABLE_CATEGORISED_CONFIRMATIONS:
            aliases = {"safety": "safety", "ethics": "ethics", "equipment": "equipment",
                       "expert": "expert", "vendor": "equipment", "booking": "equipment"}
            category = aliases.get(category, "expert")
        entry = {
            "category": category,
            "item": item.get("item") or item.get("description") or "",
            "status": item.get("status") or "unconfirmed",
            "locator": item.get("locator"),
        }
        if source_plan:
            entry["plan_id"] = source_plan
        key = (entry["category"], entry["item"], entry["status"])
        if entry["item"] and key not in seen:
            seen.add(key)
            items.append(entry)
    for item in case.get("confirmation_items") or []:
        add(item)
    for row in rows:
        for item in row["version"].get("confirmation_items") or []:
            add(item, row["plan_id"])
    return items


def build_result(case, task_path=None, mutation_provenance=None):
    rows = flatten_versions(case)
    weights = soft_weights(case)
    missing = []
    uncertainty = []
    arithmetic = []
    for row in rows:
        total, components, cost_missing = cost_ledger(case, row)
        calendar, time_components = time_ledger(row)
        lead = longest_lead_time(case, row, cost_missing)
        gates, gate_missing = evaluate_gates(case, row, total, lead)
        declared = (row["version"].get("declared_totals") or {}).get("cost_cny")
        tolerance = max(abs(total) * TOLERANCE_REL, TOLERANCE_ABS)
        if declared is None:
            match = None
            uncertainty.append({
                "plan_id": row["plan_id"], "version_id": row["version_id"],
                "field": "declared_total.cost_cny", "kind": "missing",
                "detail": "source supplied no declared total; recomputed value is reported alone",
            })
        else:
            match = abs(float(declared) - total) <= tolerance
            if not match:
                uncertainty.append({
                    "plan_id": row["plan_id"], "version_id": row["version_id"],
                    "field": "declared_total.cost_cny", "kind": "conflict",
                    "detail": "declared %.2f %s differs from recomputed %.2f %s beyond tolerance %.2f" % (
                        float(declared), "CNY", total, "CNY", tolerance),
                })
        arithmetic.append({
            "name": "%s:%s:total_cost" % (row["plan_id"], row["version_id"]),
            "plan_id": row["plan_id"], "version_id": row["version_id"],
            "formula": "sum(component recomputed values)",
            "operands": [
                {"name": comp["name"], "value": comp["recomputed"],
                 "unit": comp["unit"], "locator": comp["locator"]}
                for comp in components
            ],
            "recomputed": total,
            "reported": declared,
            "unit": "CNY",
            "tolerance": {"abs": round(tolerance, 4), "rel": TOLERANCE_REL},
            "match": match,
            "components": components,
        })
        arithmetic.append({
            "name": "%s:%s:calendar_days" % (row["plan_id"], row["version_id"]),
            "plan_id": row["plan_id"], "version_id": row["version_id"],
            "formula": "sum(time components)",
            "operands": [
                {"name": comp["name"], "value": comp["recomputed"],
                 "unit": "days", "locator": comp["locator"]}
                for comp in time_components
            ],
            "recomputed": calendar,
            "reported": (row["version"].get("declared_totals") or {}).get("calendar_days"),
            "unit": "days",
            "tolerance": {"abs": 0.0, "rel": 0.0},
            "match": ((row["version"].get("declared_totals") or {}).get("calendar_days") is None
                      or float((row["version"].get("declared_totals") or {})["calendar_days"]) == calendar),
        })
        score, score_issue = weighted_score(row, weights)
        if score_issue:
            uncertainty.append({
                "plan_id": row["plan_id"], "version_id": row["version_id"],
                "field": "soft_scores", "kind": "incomplete",
                "detail": score_issue,
            })
        failed = [gate["constraint_id"] for gate in gates if gate["pass"] is False]
        unknown = [gate["constraint_id"] for gate in gates if gate["pass"] is None]
        row.update({
            "total_cost": total,
            "calendar_days": calendar,
            "lead_time": lead,
            "equipment_hours": total_equipment_hours(row),
            "gates": gates,
            "feasible": not failed and not unknown,
            "failed_constraints": failed,
            "unknown_constraints": unknown,
            "weighted_score": score,
            "score_issue": score_issue,
            "arithmetic_mismatch": match is False,
        })
        missing.extend(["%s:%s %s" % (row["plan_id"], row["version_id"], item)
                        for item in cost_missing + gate_missing])

    ranked = rank_rows(rows, weights)
    selected = selection_from(ranked)
    selected_id = selected["plan_id"] if selected else None
    if ranked:
        top = ranked[0]
        runner = ranked[1] if len(ranked) > 1 else None
        margin = round(top[0] - runner[0], 2) if runner else None
        decisive = {
            "type": "weighted_margin" if runner else "only_feasible_plan",
            "value": margin,
            "unit": "points (0-100 weighted score)",
            "relative_margin": round(margin / top[0], 4) if (runner and top[0]) else None,
            "explanation": ("selected plan leads the runner-up by %s weighted points"
                            % margin) if runner else "only one plan passed every hard gate",
        }
    else:
        decisive = {
            "type": "hard_gate",
            "value": None,
            "unit": "points (0-100 weighted score)",
            "relative_margin": None,
            "explanation": "no candidate passed every hard gate; the blocking constraints are listed per plan",
        }

    rejected = []
    for row in rows:
        if selected and row is selected:
            continue
        if not row["feasible"]:
            reason = "failed hard constraint(s): " + ", ".join(row["failed_constraints"]) if row["failed_constraints"] \
                else "constraint status unknown: " + ", ".join(row["unknown_constraints"])
        else:
            delta = round((selected["weighted_score"] - row["weighted_score"]), 2) if selected else None
            reason = "lower weighted score by %s points" % delta
        rejected.append({
            "plan_id": row["plan_id"], "version_id": row["version_id"],
            "reason": reason,
            "failed_constraints": row["failed_constraints"],
            "weighted_score": row["weighted_score"],
        })

    matrix = []
    for row in rows:
        parameter_gates = {}
        for gate in row["gates"]:
            if gate["kind"] == "parameter_domain":
                parameter_gates[str(gate.get("constraint_id"))] = gate["pass"]
        temp_gate = next((gate for gate in row["gates"]
                          if gate["kind"] == "parameter_domain"
                          and "temp" in str(gate.get("constraint_id", "")).lower()), None)
        matrix.append({
            "plan_id": row["plan_id"],
            "version_id": row["version_id"],
            "label": row["plan"].get("label", ""),
            "status": "feasible" if row["feasible"] else "infeasible",
            "hard_pass": row["feasible"],
            "failed_constraints": row["failed_constraints"],
            "total_cost_cny": row["total_cost"],
            "calendar_days": row["calendar_days"],
            "longest_lead_time_days": row["lead_time"],
            "equipment_hours": row["equipment_hours"],
            "temperature_ok": None if temp_gate is None else temp_gate["pass"],
            "parameter_gates": parameter_gates,
            "weighted_score": row["weighted_score"] if row["feasible"] else None,
            "evidence_strength": (row["version"].get("soft_scores") or {}).get("evidence_strength"),
        })

    plan_records = []
    for row in rows:
        plan_records.append({
            "plan_id": row["plan_id"],
            "version_id": row["version_id"],
            "label": row["plan"].get("label", ""),
            "status": "feasible" if row["feasible"] else "infeasible",
            "hard_pass": row["feasible"],
            "soft_score": row["weighted_score"] if row["feasible"] else None,
            "recomputed_total_cost": row["total_cost"],
            "recomputed_calendar_days": row["calendar_days"],
            "feasibility_gates": row["gates"],
            "arithmetic_ledger": [item for item in arithmetic
                                  if item["plan_id"] == row["plan_id"]
                                  and item["version_id"] == row["version_id"]],
        })

    evidence = []
    seen_evidence = set()
    for row in rows:
        for item in row["version"].get("evidence") or []:
            entry = {
                "claim": item.get("claim"),
                "source": item.get("source"),
                "locator": item.get("locator"),
                "plan_id": row["plan_id"],
                "version_id": row["version_id"],
            }
            key = (entry["claim"], entry["source"], entry["locator"])
            if key not in seen_evidence:
                seen_evidence.add(key)
                evidence.append(entry)
    for constraint in case.get("hard_constraints") or []:
        evidence.append({
            "claim": constraint.get("label", constraint.get("id")),
            "source": "case input hard_constraints",
            "locator": constraint.get("locator") or "case.json#/hard_constraints",
        })

    risks = []
    for row in rows:
        for risk in row["version"].get("risks") or []:
            entry = dict(risk)
            entry["plan_id"] = row["plan_id"]
            entry["version_id"] = row["version_id"]
            risks.append(entry)

    risk_issues = validate_risks(rows) if ENABLE_RISK_VALIDATION else []
    if risk_issues:
        for issue in risk_issues:
            uncertainty.append({
                "plan_id": issue["plan_id"], "version_id": issue["version_id"],
                "field": "risks[%d]" % issue["risk_index"], "kind": "incomplete",
                "detail": "risk record is missing executable fields: %s" % ", ".join(issue["missing_fields"]),
            })

    mismatch = any(row["arithmetic_mismatch"] for row in rows)
    if not rows:
        status = "blocked"
    elif not ranked:
        status = "no_feasible_plan"
    elif mismatch or missing or risk_issues:
        status = "partial"
    else:
        status = "complete"

    confirmations = confirmation_items(case, rows)
    result = {
        "case_id": case.get("case_id"),
        "status": status,
        "decision": {
            "selected_plan_id": selected_id,
            "selected_version_id": selected["version_id"] if selected else None,
            "runner_up_plan_id": ranked[1][3] if len(ranked) > 1 else None,
            "runner_up_version_id": ranked[1][4] if len(ranked) > 1 else None,
            "selection_rule": SELECTION_RULE,
            "decisive_gap": decisive,
            "rejected": rejected,
        },
        "comparison_matrix": matrix,
        "plans": plan_records,
        "evidence": evidence,
        "risks_and_exceptions": risks,
        "confirmation_items": confirmations,
        "uncertainty": uncertainty + [
            {"kind": "assumption", "detail": item} for item in (case.get("assumptions") or [])
        ],
        "change_log": [
            {"version": "1.0", "action": "extracted every plan version from the input; no plan silently dropped"},
            {"version": "1.0", "action": "validated hard constraints before soft scoring"},
            {"version": "1.0", "action": "recomputed cost and calendar time from source operands; tolerance max(0.5%, 0.01)"},
            {"version": "1.0", "action": "applied +/-20% single-factor sensitivity to weights and priced resources"},
            {"version": "1.0", "action": "kept safety/ethics/equipment/expert confirmations separated and unconfirmed unless sourced"},
        ],
        "arithmetic_checks": arithmetic,
        "sensitivity": sensitivity(case, rows, weights),
        "input_binding": {
            "case_sha256": mutation_provenance.get("base_case_sha256") if mutation_provenance else None,
            "task_sha256": sha256_file(task_path),
            "generated_by": "aligned-experiment-plan-comparator",
        },
    }
    if mutation_provenance:
        result["mutation_provenance"] = mutation_provenance
    result["feature_layer"] = LAYER
    if ENABLE_CATEGORISED_CONFIRMATIONS:
        categories = {}
        for item in confirmations:
            categories[item["category"]] = categories.get(item["category"], 0) + 1
        result["confirmation_summary"] = {
            "required_categories": ["safety", "ethics", "equipment", "expert"],
            "counts": categories,
            "all_categories_present": all(cat in categories for cat in
                                          ("safety", "ethics", "equipment", "expert")),
        }
    if ENABLE_RISK_VALIDATION:
        result["risk_validation"] = {
            "required_fields": ["trigger", "consequence", "mitigation", "fallback"],
            "records": len(risks),
            "issues": risk_issues,
            "all_complete": not risk_issues,
        }
    for field in contract_fields(case.get("output_contract")):
        result.setdefault(field, None)
    return result


def rebuild_rows(case):
    """Re-evaluate every plan version under a mutated case without writing output."""
    rows = flatten_versions(case)
    for row in rows:
        total, _components, cost_missing = cost_ledger(case, row)
        calendar, _time = time_ledger(row)
        lead = longest_lead_time(case, row, cost_missing)
        gates, gate_missing = evaluate_gates(case, row, total, lead)
        failed = [gate["constraint_id"] for gate in gates if gate["pass"] is False]
        unknown = [gate["constraint_id"] for gate in gates if gate["pass"] is None]
        row.update({
            "total_cost": total,
            "calendar_days": calendar,
            "lead_time": lead,
            "equipment_hours": total_equipment_hours(row),
            "gates": gates,
            "feasible": not failed and not unknown,
            "failed_constraints": failed,
            "unknown_constraints": unknown,
        })
        row["weighted_score"] = None
    return rows


def summary_markdown(result):
    lines = ["# Plan comparison: %s" % result.get("case_id"),
             "",
             "Status: **%s**" % result.get("status"),
             ""]
    decision = result.get("decision") or {}
    lines.append("Selected: **%s / %s**; runner-up: %s" % (
        decision.get("selected_plan_id"), decision.get("selected_version_id"),
        decision.get("runner_up_plan_id")))
    lines.append("")
    lines.append("| plan | version | status | cost CNY | days | weighted | failed gates |")
    lines.append("|-|-|-|-|-|-|-|")
    for row in result.get("comparison_matrix") or []:
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            row["plan_id"], row["version_id"], row["status"], row["total_cost_cny"],
            row["calendar_days"], row["weighted_score"],
            ", ".join(row["failed_constraints"]) or "-"))
    sensitivity = result.get("sensitivity") or {}
    lines.append("")
    lines.append("Sensitivity: %s" % sensitivity.get("summary"))
    gaps = [item for item in result.get("uncertainty") or [] if item.get("kind") in ("conflict", "missing")]
    if gaps:
        lines.append("")
        lines.append("Uncertainty: " + "; ".join(item.get("detail", "") for item in gaps))
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="/input/case.json")
    parser.add_argument("--task", default=None)
    parser.add_argument("--output", default="/app/output")
    parser.add_argument("--layer", default=LAYER, choices=LAYERS,
                        help="feature ablation layer; defaults to this candidate's layer")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    try:
        set_layer(args.layer)
        case = normalize_case(load_json(args.input))
        result = build_result(case, task_path=args.task)
    except Exception as exc:
        os.makedirs(args.output, exist_ok=True)
        blocked = {
            "case_id": None, "status": "blocked",
            "decision": {"selected_plan_id": None, "selection_rule": SELECTION_RULE,
                         "decisive_gap": {"type": "hard_gate", "value": None,
                                          "explanation": str(exc)}},
            "comparison_matrix": [], "plans": [], "evidence": [],
            "risks_and_exceptions": [], "confirmation_items": [],
            "uncertainty": [{"kind": "blocked", "detail": str(exc)}],
            "change_log": [{"version": "1.0", "action": "blocked before comparison"}],
            "arithmetic_checks": [],
            "sensitivity": {"method": "not_run", "entries": [], "winner_flips": 0,
                            "summary": "input unavailable"},
        }
        with open(os.path.join(args.output, "result.json"), "w", encoding="utf-8") as handle:
            json.dump(blocked, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        if not args.quiet:
            print("BLOCKED: %s" % exc, file=sys.stderr)
        return 2
    os.makedirs(args.output, exist_ok=True)
    result_path = os.path.join(args.output, "result.json")
    with open(result_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    with open(os.path.join(args.output, "summary.md"), "w", encoding="utf-8") as handle:
        handle.write(summary_markdown(result))
    if not args.quiet:
        print("wrote %s (status=%s, selected=%s)" % (
            result_path, result["status"],
            (result.get("decision") or {}).get("selected_plan_id")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
