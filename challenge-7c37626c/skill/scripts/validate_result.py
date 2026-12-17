#!/usr/bin/env python3
"""Validate a contract-complete formula result.json before finishing a run.

Usage:
  python3 scripts/validate_result.py --result /app/output/result.json \
      [--schema references/output-schema.json] [--case /input/case.json]

Checks performed:
  * strict JSON (NaN / Infinity are rejected)
  * case_id copied exactly from case.json (when --case is supplied)
  * every output_contract field present
  * required core fields and nested record shapes
  * enums for status / formula_status / role / provenance / basis / verification_status
  * status vs coverage: no "complete" while an object is absent, unreadable, ambiguous,
    insufficient_evidence, not_computable, or unverified
  * non-empty latex for present formulas, unique ids, locators present
  * verification result values are finite numbers or null (never a fabricated zero)
  * optional JSON Schema validation when jsonschema is installed

Exit code 0 = valid, 1 = problems found (printed as JSON).
"""
import argparse
import json
import math
import sys
from pathlib import Path

CORE_FIELDS = [
    "case_id", "status", "formulas", "symbols", "derivation", "verification",
    "coverage", "uncertainty", "change_records",
]
STATUS = {"complete", "partial", "insufficient_evidence", "input_error"}
FORMULA_STATUS = {"present", "absent", "unreadable", "ambiguous"}
ROLES = {"variable", "parameter", "operator", "index", "constant"}
PROVENANCE = {"original_definition", "contextual_inference", "common_knowledge", "unknown"}
BASIS = {"reported_step", "inferred_step"}
DERIVATION_STATUS = {"reported", "inferred", "insufficient_evidence"}
VERIFICATION_STATUS = {"consistent", "inconsistent", "not_computable", "insufficient_evidence"}


class StrictJSONError(ValueError):
    pass


def _reject_constant(value):
    raise StrictJSONError("non-finite JSON constant %r is not allowed" % value)


def strict_load(path):
    text = Path(path).read_text(encoding="utf-8")
    return json.loads(text, parse_constant=_reject_constant)


def contract_fields_from_case(case):
    fields = []
    contract = case.get("output_contract") if isinstance(case, dict) else None
    if isinstance(contract, list):
        fields = [str(x) for x in contract if isinstance(x, str)]
    elif isinstance(contract, dict):
        fields.extend(str(k) for k in contract.keys())
        for key in ("required", "fields"):
            value = contract.get(key)
            if isinstance(value, list):
                fields.extend(str(x) for x in value if isinstance(x, str))
            elif isinstance(value, dict):
                fields.extend(str(k) for k in value.keys())
                for sub in value.values():
                    if isinstance(sub, list):
                        fields.extend(str(x) for x in sub if isinstance(x, str))
    elif isinstance(contract, str):
        fields = [contract]
    # de-duplicate, preserving order
    out = []
    for f in fields:
        if f not in out:
            out.append(f)
    return out


def _is_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def validate_result(result, schema=None, case=None):
    errors, warnings, checks = [], [], {}

    def err(msg):
        errors.append(msg)

    def warn(msg):
        warnings.append(msg)

    if not isinstance(result, dict):
        return {"valid": False, "errors": ["top-level result must be a JSON object"],
                "warnings": [], "checks": {}}

    # --- core fields -------------------------------------------------------
    for field in CORE_FIELDS:
        if field not in result:
            err("missing required core field: %s" % field)
    checks["core_fields_present"] = all(f in result for f in CORE_FIELDS)

    # --- case_id / contract ------------------------------------------------
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        err("case_id must be a non-empty string")
    elif case_id.strip().lower() in {"unknown", "null", "none"}:
        err("case_id is a placeholder: %r" % case_id)
    if isinstance(case, dict):
        expected_id = case.get("case_id")
        if expected_id is not None and case_id != expected_id:
            err("case_id %r does not match case.json %r" % (case_id, expected_id))
        contract_fields = contract_fields_from_case(case)
        missing_contract = [f for f in contract_fields if f not in result]
        if missing_contract:
            err("output_contract fields missing from result: %s" % ", ".join(missing_contract))
        checks["contract_fields"] = contract_fields
    else:
        checks["contract_fields"] = []

    # --- status ------------------------------------------------------------
    status = result.get("status")
    if status not in STATUS:
        err("status %r not in %s" % (status, sorted(STATUS)))

    # --- formulas ----------------------------------------------------------
    formulas = result.get("formulas")
    formula_ids = set()
    if not isinstance(formulas, list):
        err("formulas must be an array")
        formulas = []
    for i, f in enumerate(formulas):
        where = "formulas[%d]" % i
        if not isinstance(f, dict):
            err("%s must be an object" % where)
            continue
        for key in ("formula_id", "latex", "source_locator", "formula_status"):
            if key not in f:
                err("%s missing %s" % (where, key))
        fid = f.get("formula_id")
        if not isinstance(fid, str) or not fid.strip():
            err("%s.formula_id must be a non-empty string" % where)
        elif fid in formula_ids:
            err("%s duplicate formula_id %r" % (where, fid))
        else:
            formula_ids.add(fid)
        fstatus = f.get("formula_status")
        if fstatus not in FORMULA_STATUS:
            err("%s.formula_status %r invalid" % (where, fstatus))
        if fstatus == "present":
            if not isinstance(f.get("latex"), str) or not f.get("latex").strip():
                err("%s present formula has empty latex" % where)
            if not isinstance(f.get("source_locator"), str) or not f.get("source_locator").strip():
                err("%s present formula has empty source_locator" % where)
            elif f.get("source_locator", "").strip().lower() == "unknown":
                err("%s present formula has placeholder locator 'unknown'" % where)

    # --- symbols -----------------------------------------------------------
    symbols = result.get("symbols")
    if not isinstance(symbols, list):
        err("symbols must be an array")
        symbols = []
    seen_symbols = set()
    for i, s in enumerate(symbols):
        where = "symbols[%d]" % i
        if not isinstance(s, dict):
            err("%s must be an object" % where)
            continue
        for key in ("symbol", "role", "definition", "unit", "provenance", "first_definition"):
            if key not in s:
                err("%s missing %s" % (where, key))
        sym = s.get("symbol")
        if not isinstance(sym, str) or not sym.strip():
            err("%s.symbol must be a non-empty string" % where)
        elif sym in seen_symbols:
            warn("%s duplicate symbol %r in ledger" % (where, sym))
        else:
            seen_symbols.add(sym)
        if s.get("role") not in ROLES:
            err("%s.role %r invalid" % (where, s.get("role")))
        if s.get("provenance") not in PROVENANCE:
            err("%s.provenance %r invalid" % (where, s.get("provenance")))
        if not isinstance(s.get("definition"), str) or not s.get("definition").strip():
            err("%s.definition must be a non-empty string" % where)
        fd = s.get("first_definition")
        if not isinstance(fd, dict):
            err("%s.first_definition must be an object" % where)
        else:
            if not isinstance(fd.get("locator"), str) or not fd.get("locator").strip():
                err("%s.first_definition.locator must be a non-empty string" % where)
            if s.get("provenance") == "original_definition":
                quote = fd.get("quote")
                if not isinstance(quote, str) or not quote.strip() or quote.strip().lower() == "unknown":
                    err("%s original_definition requires a non-empty verbatim quote" % where)

    # --- derivation --------------------------------------------------------
    derivation = result.get("derivation")
    if not isinstance(derivation, list):
        err("derivation must be an array")
        derivation = []
    step_ids = set()
    for i, d in enumerate(derivation):
        where = "derivation[%d]" % i
        if not isinstance(d, dict):
            err("%s must be an object" % where)
            continue
        for key in ("step_id", "from_latex", "to_latex", "operation", "basis", "dependencies"):
            if key not in d:
                err("%s missing %s" % (where, key))
        sid = d.get("step_id")
        if not isinstance(sid, str) or not sid.strip():
            err("%s.step_id must be a non-empty string" % where)
        elif sid in step_ids:
            err("%s duplicate step_id %r" % (where, sid))
        else:
            step_ids.add(sid)
        if d.get("basis") not in BASIS:
            err("%s.basis %r invalid" % (where, d.get("basis")))
        if "derivation_status" in d and d.get("derivation_status") not in DERIVATION_STATUS:
            err("%s.derivation_status %r invalid" % (where, d.get("derivation_status")))
        locator = d.get("source_locator")
        if d.get("basis") == "reported_step" and (
                not isinstance(locator, str) or not locator.strip()
                or locator.strip().lower() == "unknown"):
            err("%s is a reported_step but has no real source_locator" % where)
        if d.get("basis") == "inferred_step" and d.get("derivation_status") not in {
                "inferred", "insufficient_evidence"}:
            err("%s is an inferred_step but lacks derivation_status inferred/insufficient_evidence"
                % where)
        if not isinstance(d.get("dependencies"), list):
            err("%s.dependencies must be an array" % where)
        for key in ("assumptions", "approximations", "boundary_conditions"):
            if key in d and not isinstance(d.get(key), list):
                err("%s.%s must be an array" % (where, key))

    # --- verification ------------------------------------------------------
    verification = result.get("verification")
    if not isinstance(verification, list):
        err("verification must be an array")
        verification = []
    for i, v in enumerate(verification):
        where = "verification[%d]" % i
        if not isinstance(v, dict):
            err("%s must be an object" % where)
            continue
        for key in ("formula_id", "verification_status", "expression", "substitutions",
                    "unit_check", "result"):
            if key not in v:
                err("%s missing %s" % (where, key))
        if v.get("verification_status") not in VERIFICATION_STATUS:
            err("%s.verification_status %r invalid" % (where, v.get("verification_status")))
        fid = v.get("formula_id")
        if formula_ids and fid not in formula_ids and fid != "unknown":
            warn("%s.formula_id %r is not in formulas[]" % (where, fid))
        if not isinstance(v.get("substitutions"), list):
            err("%s.substitutions must be an array" % where)
        else:
            for j, sub in enumerate(v.get("substitutions")):
                if not isinstance(sub, dict):
                    err("%s.substitutions[%d] must be an object" % (where, j))
                    continue
                for key in ("symbol", "value", "unit", "source"):
                    if key not in sub:
                        err("%s.substitutions[%d] missing %s" % (where, j, key))
        uc = v.get("unit_check")
        if not isinstance(uc, dict):
            err("%s.unit_check must be an object" % where)
        else:
            for key in ("expected", "computed", "consistent"):
                if key not in uc:
                    err("%s.unit_check missing %s" % (where, key))
            if "consistent" in uc and uc.get("consistent") not in (True, False, None):
                err("%s.unit_check.consistent must be boolean or null" % where)
        res = v.get("result")
        if not isinstance(res, dict):
            err("%s.result must be an object" % where)
        else:
            for key in ("value", "unit"):
                if key not in res:
                    err("%s.result missing %s" % (where, key))
            value = res.get("value")
            if value is not None and not _is_number(value):
                err("%s.result.value must be a finite number or null" % where)
            if v.get("verification_status") == "consistent":
                if value is None:
                    err("%s is 'consistent' but result.value is null" % where)
                if uc.get("consistent") is False:
                    err("%s is 'consistent' but unit_check.consistent is false" % where)
        if v.get("verification_status") == "not_computable":
            # a missing value must never be rendered as 0
            if isinstance(res, dict) and res.get("value") == 0:
                err("%s is 'not_computable' but result.value is 0 (unknown must not be filled with 0)"
                    % where)

    # --- coverage ----------------------------------------------------------
    coverage = result.get("coverage")
    if not isinstance(coverage, dict):
        err("coverage must be an object")
        coverage = {}
    else:
        for key in ("artifacts_read", "present", "absent", "unreadable", "ambiguous"):
            if key not in coverage:
                err("coverage missing %s" % key)
            elif not isinstance(coverage.get(key), list):
                err("coverage.%s must be an array" % key)
        if not isinstance(coverage.get("reason"), str):
            err("coverage.reason must be a string")

    uncertainty = result.get("uncertainty")
    if not isinstance(uncertainty, list) or not all(isinstance(x, str) for x in uncertainty):
        err("uncertainty must be an array of strings")
    change_records = result.get("change_records")
    if not isinstance(change_records, list):
        err("change_records must be an array")
    else:
        for i, rec in enumerate(change_records):
            if not isinstance(rec, dict):
                err("change_records[%d] must be an object" % i)
                continue
            for key in ("at", "change"):
                if key not in rec:
                    err("change_records[%d] missing %s" % (i, key))

    # --- status consistency ------------------------------------------------
    if status == "complete":
        if coverage:
            for key in ("absent", "unreadable", "ambiguous"):
                if coverage.get(key):
                    err("status is 'complete' but coverage.%s is non-empty: %r"
                        % (key, coverage.get(key)))
        if any(isinstance(f, dict) and f.get("formula_status") != "present" for f in formulas):
            err("status is 'complete' but a formula is not 'present'")
        if any(isinstance(d, dict) and d.get("derivation_status") == "insufficient_evidence"
               for d in derivation):
            err("status is 'complete' but a derivation step is 'insufficient_evidence'")
        if any(isinstance(v, dict) and v.get("verification_status") in
               {"not_computable", "insufficient_evidence"} for v in verification):
            err("status is 'complete' but a verification is not_computable/insufficient_evidence")
        if uncertainty and any(("missing" in u.lower() or "absent" in u.lower()) for u in uncertainty):
            warn("status is 'complete' while uncertainty mentions missing/absent material")
    elif status == "insufficient_evidence":
        if not coverage.get("absent") and not coverage.get("unreadable") and \
                not any(isinstance(v, dict) and v.get("verification_status") == "insufficient_evidence"
                        for v in verification):
            warn("status is 'insufficient_evidence' but coverage has no absent/unreadable item "
                 "and no verification is insufficient_evidence")
        if not (isinstance(coverage.get("reason"), str) and coverage.get("reason").strip()):
            warn("status is 'insufficient_evidence' but coverage.reason is empty")

    # --- JSON Schema (optional) -------------------------------------------
    if schema is not None:
        try:
            import jsonschema
            validator = jsonschema.Draft7Validator(schema)
            schema_errors = sorted(validator.iter_errors(result), key=lambda e: list(e.path))
            for e in schema_errors:
                loc = "/".join(str(p) for p in e.path) or "<root>"
                err("schema: %s: %s" % (loc, e.message))
            checks["jsonschema"] = "available" if not schema_errors else "errors"
        except ImportError:
            warn("jsonschema is not installed; structural checks ran without schema validation")
            checks["jsonschema"] = "unavailable"
        except Exception as exc:
            warn("jsonschema validation could not run: %s" % exc)
            checks["jsonschema"] = "failed"

    checks["formula_count"] = len(formulas)
    checks["symbol_count"] = len(symbols)
    checks["derivation_count"] = len(derivation)
    checks["verification_count"] = len(verification)
    checks["status"] = status

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validate a formula result.json")
    ap.add_argument("--result", required=True)
    ap.add_argument("--schema", default=None)
    ap.add_argument("--case", default=None)
    args = ap.parse_args(argv)
    try:
        result = strict_load(args.result)
    except Exception as exc:
        print(json.dumps({"valid": False, "errors": ["cannot read result JSON strictly: %s" % exc],
                          "warnings": [], "checks": {}}, ensure_ascii=False, indent=2))
        return 1
    schema = None
    warnings = []
    if args.schema:
        try:
            schema = json.loads(Path(args.schema).read_text(encoding="utf-8"))
        except Exception as exc:
            warnings.append("cannot read schema: %s" % exc)
    case = None
    if args.case:
        try:
            case = json.loads(Path(args.case).read_text(encoding="utf-8"))
        except Exception as exc:
            warnings.append("cannot read case.json: %s" % exc)
    report = validate_result(result, schema=schema, case=case)
    report["warnings"] = warnings + report["warnings"]
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
