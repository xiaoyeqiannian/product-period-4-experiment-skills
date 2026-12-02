#!/usr/bin/env python3
"""Mechanically check a bounded-experimental-parameter-optimizer result.json.

This is the executable form of the "Machine-checkable acceptance rules" in
SKILL.md. It is stdlib-only, reads files, never writes to the input tree, and
never touches the network. It degrades a check to UNKNOWN instead of crashing
when a case schema is absent.

Usage:
    python3 scripts/validate_result.py \
        --case /input/case.json \
        --result /app/output/result.json \
        [--root /input] \
        [--report /app/output/validation_report.json]

Exit code: 0 when no check FAILs; 1 when any check FAILs; 2 on usage error.

Conventions (all overridable because case schemas vary):
  * candidate plans live under case["candidate_plans"] / case["candidates"]
    / case["plans"]; each entry may have "id"/"name"/"version".
  * parameter bounds live under plan["parameter_table"][i]["feasible_range"].
This script reports UNKNOWN rather than guessing when a convention misses.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys

PLACEHOLDER_CASE_IDS = {"", "example-case", "runtime-assigned", "placeholder"}
PLACEHOLDER_RE = re.compile(r"^(EXAMPLE|example)-", )
ALLOWED_EVIDENCE_STATUS = {"supported", "conditional", "insufficient",
                           "conflicting", "unreadable"}


def sha256_file(path: str) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def load_json(path: str):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return list(value.keys())
    return [value]


def contract_field_names(case: dict) -> list[str]:
    contract = case.get("output_contract")
    if contract is None:
        return []
    if isinstance(contract, list):
        return [str(x) for x in contract]
    if isinstance(contract, dict):
        # Either {"fields": {...}} or a flat mapping of field -> spec.
        if isinstance(contract.get("fields"), (dict, list)):
            return as_list(contract["fields"])
        return [str(k) for k in contract.keys() if k not in {"required", "optional"}]
    return []


def source_candidate_plans(case: dict) -> list:
    """Normalize candidate containers while preserving candidate objects."""
    plans = case.get("candidate_plans") or case.get("candidates") or case.get("plans") or []
    if isinstance(plans, dict):
        return list(plans.values())
    return plans if isinstance(plans, list) else []


def case_candidate_ids(case: dict) -> list[str]:
    plans = source_candidate_plans(case)
    ids = []
    for item in plans if isinstance(plans, list) else []:
        if isinstance(item, dict):
            for key in ("id", "name", "candidate_id", "version"):
                if item.get(key) is not None:
                    ids.append(str(item[key]))
                    break
        else:
            ids.append(str(item))
    return ids


def check(name: str, ok: bool | None, detail: str) -> dict:
    status = "UNKNOWN" if ok is None else ("PASS" if ok else "FAIL")
    return {"check": name, "status": status, "detail": detail}


def candidate_key(item) -> str | None:
    if isinstance(item, dict):
        for key in ("id", "name", "candidate_id", "version"):
            if item.get(key) is not None:
                return str(item[key])
    elif item is not None:
        return str(item)
    return None


def case_candidate_feasibility(case: dict) -> dict:
    """Source-declared feasibility per candidate, when the case supplies it.

    Convention: a candidate entry may carry ``source_feasibility``
    ("feasible"|"infeasible") and optionally ``source_violated_rule``. When the
    case does not declare this, the cross-check degrades to UNKNOWN rather than
    trusting the result's self-declared label."""
    plans = source_candidate_plans(case)
    out: dict[str, tuple[str, str | None]] = {}
    for item in plans if isinstance(plans, list) else []:
        if not isinstance(item, dict):
            continue
        cid = candidate_key(item)
        sf = item.get("source_feasibility")
        if cid and sf is not None:
            rule = item.get("source_violated_rule") or item.get("violated_rule")
            out[cid] = (str(sf), rule)
    return out


def case_parameter_bounds(case: dict) -> dict:
    """Source-declared parameter bounds, when the case supplies them.

    Accepts ``case["parameter_bounds"] = {name: [lo, hi]}`` or
    ``case["constraints"]["parameters"]`` with ``[lo, hi]`` or
    ``{"min":..,"max":..}`` values."""
    pb = case.get("parameter_bounds")
    if not isinstance(pb, dict):
        cons = case.get("constraints")
        if isinstance(cons, dict):
            pb = cons.get("parameters") or cons.get("parameter_bounds")
    out: dict[str, tuple] = {}
    if isinstance(pb, dict):
        for k, v in pb.items():
            if isinstance(v, (list, tuple)) and len(v) == 2:
                out[str(k)] = (v[0], v[1])
            elif isinstance(v, dict):
                lo = v.get("min", v.get("lower"))
                hi = v.get("max", v.get("upper"))
                # A bounds object with neither a lower nor an upper bound is
                # not a usable declaration: recording (None, None) would make
                # the later range test a vacuous PASS. Skip it so the check
                # degrades to UNKNOWN instead.
                if lo is not None or hi is not None:
                    out[str(k)] = (lo, hi)
    return out


def case_mutual_exclusions(case: dict) -> list:
    """Source-declared mutual-exclusion rules, when the case supplies them."""
    exclusions = case.get("mutual_exclusions")
    if exclusions is None:
        cons = case.get("constraints")
        if isinstance(cons, dict):
            exclusions = cons.get("mutual_exclusions")
    return exclusions if isinstance(exclusions, list) else []


def parameter_table_values(table) -> dict:
    """Recommended value per parameter name from plan.parameter_table."""
    values: dict = {}
    for item in table if isinstance(table, list) else []:
        if isinstance(item, dict) and item.get("name") is not None:
            values[str(item["name"])] = item.get("value")
    return values


def candidate_source_violations(case: dict, item: dict) -> list[str]:
    """Return violations that can be evaluated from explicit case facts.

    Candidate parameter values are optional.  When present, bounds and simple
    pairwise exclusions are checked against the source case, never against the
    result's self-declared feasible range.
    """
    values = item.get("parameter_values") or item.get("parameters")
    if not isinstance(values, dict):
        return []
    violations: list[str] = []
    for name, (lo, hi) in case_parameter_bounds(case).items():
        if name not in values or not isinstance(values[name], (int, float)):
            continue
        value = values[name]
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            violations.append(f"{name}={value} outside source bounds [{lo}, {hi}]")
    exclusions = case_mutual_exclusions(case)
    if isinstance(exclusions, list):
        for rule in exclusions:
            if not isinstance(rule, dict):
                continue
            when = rule.get("when") or rule.get("if")
            if not isinstance(when, dict):
                continue
            if all(values.get(k) == v for k, v in when.items()):
                violations.append(str(rule.get("rule") or rule.get("description") or "mutual exclusion"))
    return violations


def result_candidate_feasible(c: dict) -> bool:
    return c.get("feasibility") == "feasible" or c.get("feasible") is True


def resolve_rel(root: str, rel: str) -> str | None:
    """Resolve a relative path under root without escaping root."""
    if not rel:
        return None
    root_abs = os.path.abspath(root)
    cand = os.path.abspath(os.path.join(root_abs, rel))
    if cand != root_abs and not cand.startswith(root_abs + os.sep):
        return None
    return cand


TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".tsv", ".log", ".py",
             ".yaml", ".yml", ".xml", ".html", ".rst", ".tex"}


def is_text_like(path: str) -> bool:
    """True only when the file can be byte-verified as text.

    PDF/office/image sources return False so that a page/section citation on a
    compressed or binary source degrades to UNKNOWN instead of FAILing."""
    if os.path.splitext(path)[1].lower() in TEXT_EXTS:
        return True
    try:
        with open(path, "rb") as fh:
            head = fh.read(4096)
    except OSError:
        return False
    if head.startswith(b"%PDF") or head.startswith(b"PK\x03\x04") or b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def excerpt_resolves(path: str, locator, excerpt: str) -> bool | None:
    """Return True/False for verifiable text; None when the source is binary
    (PDF/office/image) or unreadable, so the check becomes UNKNOWN instead of
    FAILing a legitimate page/section citation."""
    if not excerpt:
        return None
    if not is_text_like(path):
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return None
    needle = excerpt.strip()
    if needle in text:
        return True
    # Try to honor a page/section/line locator for text already extracted.
    if isinstance(locator, dict):
        line = locator.get("line")
        if isinstance(line, int) and 1 <= line <= len(text.splitlines()):
            if needle in text.splitlines()[line - 1]:
                return True
    return False


def metric_uncertainty(metric) -> str | None:
    """Uncertainty may sit beside the model or nested inside it (the shape
    shown in references/result-schema.md). Accept both so the template and the
    validator cannot disagree."""
    if not isinstance(metric, dict):
        return None
    unc = metric.get("uncertainty") or metric.get("response_uncertainty")
    model = metric.get("response_model")
    if isinstance(model, dict):
        unc = unc or model.get("uncertainty") or model.get("response_uncertainty")
    return unc


def finite_caps(result: dict, plan: dict, ss: dict) -> list:
    """Collect declared finite numeric caps from the places the schema allows."""
    caps: list = []
    candidates = [
        ss.get("budget_cap") if isinstance(ss, dict) else None,
        plan.get("budget_cap"),
        (plan.get("cost_model") or {}).get("budget_cap")
        if isinstance(plan.get("cost_model"), dict) else None,
    ]
    for src in candidates:
        if isinstance(src, (int, float)) and not isinstance(src, bool):
            caps.append(src)
        elif isinstance(src, dict):
            for key in ("value", "cap", "max", "limit"):
                v = src.get(key)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    caps.append(v)
    for src in (plan, ss):
        if not isinstance(src, dict):
            continue
        for key in ("budget_cap", "max_runs", "round_limit", "max_rounds", "run_limit"):
            v = src.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                caps.append(v)
    return caps


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--root", default=None, help="input root for relative paths")
    ap.add_argument("--report", default=None)
    args = ap.parse_args()

    root = args.root or os.path.dirname(os.path.abspath(args.case)) or "."
    checks: list[dict] = []

    try:
        result = load_json(args.result)
    except (OSError, json.JSONDecodeError) as exc:
        checks.append(check("result.json parses", False, f"{type(exc).__name__}: {exc}"))
        return finish(checks, args.report, True)

    try:
        case = load_json(args.case)
    except (OSError, json.JSONDecodeError) as exc:
        case = {}
        checks.append(check("case.json parses", False, f"{type(exc).__name__}: {exc}"))

    # 1. case_id copied and not a placeholder.
    cid = result.get("case_id")
    bad = (not isinstance(cid, str)) or cid in PLACEHOLDER_CASE_IDS or bool(PLACEHOLDER_RE.match(cid or ""))
    if isinstance(cid, str) and cid.startswith("EXAMPLE-"):
        bad = True
    detail = f"case_id={cid!r}"
    if case.get("case_id") is not None:
        detail += f", case.case_id={case['case_id']!r}"
        if cid != case["case_id"]:
            bad = True
            detail += " (mismatch)"
    checks.append(check("case_id present and non-placeholder", not bad, detail))

    # 2. output_contract fields present.
    fields = contract_field_names(case)
    if fields:
        missing = [f for f in fields if f not in result]
        checks.append(check("output_contract fields present", not missing,
                            f"missing={missing}" if missing else f"all {len(fields)} present"))
    else:
        checks.append(check("output_contract fields present", None,
                            "no output_contract in case.json"))

    # 3. evidence: hash recomputation + locator resolution.
    evidence = result.get("evidence") or []
    if isinstance(evidence, dict):
        evidence = list(evidence.values())
    if not evidence:
        checks.append(check("evidence hash recomputation", None, "evidence empty or absent"))
        checks.append(check("evidence locator resolves to excerpt", None, "evidence empty or absent"))
    else:
        hash_bad, loc_bad, loc_unknown = [], [], []
        for i, ev in enumerate(evidence):
            if not isinstance(ev, dict):
                hash_bad.append(f"[{i}] not an object")
                continue
            rel = ev.get("path") or ev.get("relative_path") or ev.get("source")
            raw_hash = ev.get("hash") or ev.get("sha256") or ""
            recorded = raw_hash.lower() if isinstance(raw_hash, str) else ""
            locator = ev.get("locator") or ev.get("location")
            excerpt = ev.get("excerpt") or ev.get("quote") or ""
            file_path = resolve_rel(root, rel) if rel else None
            if not file_path or not os.path.isfile(file_path):
                hash_bad.append(f"[{i}] unresolved path={rel!r}")
                continue
            actual = sha256_file(file_path)
            if not recorded:
                hash_bad.append(f"[{i}] no recorded hash")
            elif actual != recorded:
                hash_bad.append(f"[{i}] {rel}: recorded {recorded[:12]}… != actual {actual[:12]}…")
            res = excerpt_resolves(file_path, locator, excerpt)
            if res is False:
                loc_bad.append(f"[{i}] {rel}")
            elif res is None:
                loc_unknown.append(f"[{i}]")
        checks.append(check("evidence hash recomputation", not hash_bad,
                            "; ".join(hash_bad) if hash_bad else f"{len(evidence)} entries matched"))
        if loc_bad:
            checks.append(check("evidence locator resolves to excerpt", False, "; ".join(loc_bad)))
        elif loc_unknown:
            checks.append(check("evidence locator resolves to excerpt", None,
                                f"{len(loc_unknown)} entries lack a checkable excerpt"))
        else:
            checks.append(check("evidence locator resolves to excerpt", True, f"{len(evidence)} entries"))

        # SKILL.md requires the runtime to perform and record both the hash
        # recomputation and locator re-check.  Passing the checks above while
        # leaving this flag false would make the machine gate weaker than the
        # documented contract.
        recomputed = (result.get("validation") or {}).get("recomputed_at_runtime")
        checks.append(check("validation records runtime evidence recomputation",
                            recomputed is True,
                            f"recomputed_at_runtime={recomputed!r}"))

    # 3b. evidence_status vocabulary must use exactly the declared five tokens.
    es_tokens: list[str] = []
    raw_es = result.get("evidence_status")
    if isinstance(raw_es, list):
        for entry in raw_es:
            if isinstance(entry, str):
                es_tokens.append(entry)
            elif isinstance(entry, dict) and entry.get("status"):
                es_tokens.append(str(entry["status"]))
    for ev in evidence if isinstance(evidence, list) else []:
        if isinstance(ev, dict) and ev.get("evidence_status"):
            es_tokens.append(str(ev["evidence_status"]))
    if es_tokens:
        bad_es = sorted({t for t in es_tokens if t not in ALLOWED_EVIDENCE_STATUS})
        checks.append(check("evidence_status tokens are from the allowed set",
                            not bad_es,
                            f"unexpected tokens={bad_es}" if bad_es
                            else f"{len(es_tokens)} token(s) valid"))
    else:
        checks.append(check("evidence_status tokens are from the allowed set", None,
                            "no evidence_status recorded"))

    # 3c. Competing hypotheses must remain independently falsifiable.  If a
    # result supplies a review record, duplicate check ids or observable
    # fields collapse two hypotheses into the same test and are rejected.
    hypotheses = result.get("hypotheses") or []
    review = result.get("hypothesis_review") or result.get("hypotheses_review") or []
    review_items = review if isinstance(review, list) else ([review] if isinstance(review, dict) else [])
    if review_items:
        ids_seen, fields_seen, dup = [], [], []
        missing_review = []
        required_review_fields = ("hypothesis_id", "check_id", "observable_field",
                                  "falsifier", "verification_method", "revision_if_failed")
        if len(review_items) > 3:
            missing_review.append(f"too_many_items={len(review_items)}")
        for item in review_items:
            if not isinstance(item, dict):
                missing_review.append("non_object_item")
                continue
            missing_review.extend(f"missing:{field}" for field in required_review_fields
                                  if not item.get(field))
            cid = item.get("check_id")
            field = item.get("observable_field")
            if cid is not None:
                ids_seen.append(str(cid))
            if field is not None:
                fields_seen.append(str(field))
        dup.extend(f"check_id={x}" for x in sorted({x for x in ids_seen if ids_seen.count(x) > 1}))
        dup.extend(f"observable_field={x}" for x in sorted({x for x in fields_seen if fields_seen.count(x) > 1}))
        problems = dup + missing_review
        checks.append(check("hypothesis review fields are unique", not problems,
                            "; ".join(problems) if problems
                            else f"{len(review_items)} review item(s) are complete and distinct"))
    elif hypotheses:
        checks.append(check("hypothesis review fields are unique", None,
                            "hypotheses supplied without hypothesis_review"))

    # 4. comparison covers every supplied candidate exactly once.
    comp = result.get("comparison")
    comp_list = comp if isinstance(comp, list) else (list(comp.values()) if isinstance(comp, dict) else [])
    ids = case_candidate_ids(case)
    if ids and comp_list:
        seen = []
        for c in comp_list:
            if isinstance(c, dict):
                for key in ("id", "name", "candidate_id", "version"):
                    if c.get(key) is not None:
                        seen.append(str(c[key]))
                        break
            else:
                seen.append(str(c))
        dup = sorted({x for x in seen if seen.count(x) > 1})
        missing_c = [x for x in ids if x not in seen]
        checks.append(check("comparison covers candidate plans once",
                            not dup and not missing_c,
                            f"duplicates={dup} missing={missing_c}"))
        unnamed = [c for c in comp_list if isinstance(c, dict)
                   and c.get("feasibility") == "infeasible" and not c.get("violated_rule")
                   and not c.get("failing_rule") and not c.get("violations")]
        checks.append(check("infeasible candidates name failing rule", not unnamed,
                            f"{len(unnamed)} infeasible candidate(s) without a named rule"))

        # 4a. Cross-check each candidate label against the source-declared
        #     feasibility. Without this, a candidate that truly violates a
        #     bound or exclusion can be relabelled "feasible" and still pass.
        src_feas = case_candidate_feasibility(case)
        if src_feas:
            mism = []
            missing_src = []
            result_ids = {candidate_key(c) for c in comp_list if candidate_key(c) is not None}
            for c in comp_list:
                cid = candidate_key(c)
                if cid in src_feas:
                    want, rule = src_feas[cid]
                    got = "feasible" if result_candidate_feasible(c) else "infeasible"
                    if got != want:
                        mism.append(f"{cid}: result={got} source={want}"
                                    + (f" ({rule})" if rule else ""))
            missing_src = sorted(k for k in src_feas if k not in result_ids)
            if missing_src:
                mism.append("missing source candidates: " + ", ".join(missing_src))
            checks.append(check("candidate feasibility matches source declaration",
                                not mism,
                                "; ".join(mism) if mism else f"{len(src_feas)} candidate(s) matched"))
        else:
            checks.append(check("candidate feasibility matches source declaration", None,
                                "case declares no source_feasibility; cross-check UNKNOWN"))
        explicit_violations = []
        for c in comp_list:
            if not isinstance(c, dict):
                continue
            cid = candidate_key(c)
            source_item = next((p for p in source_candidate_plans(case)
                                if isinstance(p, dict) and candidate_key(p) == cid), None)
            if source_item:
                violations = candidate_source_violations(case, source_item)
                marked_infeasible = not result_candidate_feasible(c)
                if violations and not marked_infeasible:
                    explicit_violations.append(f"{cid}: source violations relabelled feasible ({'; '.join(violations)})")
                if violations and marked_infeasible and not (c.get("violated_rule") or c.get("failing_rule") or c.get("violations")):
                    explicit_violations.append(f"{cid}: source violation lacks named failing rule")
        if any(isinstance(p, dict) and (p.get("parameter_values") or p.get("parameters"))
               for p in source_candidate_plans(case)):
            checks.append(check("explicit candidate bounds and exclusions are respected",
                                not explicit_violations,
                                "; ".join(explicit_violations) if explicit_violations else "all explicit source constraints respected"))
        # A bounded candidate case without source-side feasibility facts cannot
        # be promoted to a complete result.  UNKNOWN is useful for diagnosis,
        # but it must remain visible as an unresolved constraint input.
        has_source_constraints = bool(case_parameter_bounds(case) or case_candidate_feasibility(case)
                                      or case.get("mutual_exclusions")
                                      or (isinstance(case.get("constraints"), dict)
                                          and ((case["constraints"].get("parameters"))
                                               or (case["constraints"].get("mutual_exclusions")))))
        if not has_source_constraints:
            checks.append(check("source constraint declarations resolved",
                                result.get("status") != "complete" and (result.get("validation") or {}).get("passed") is not True,
                                "case has candidate plans but no source bounds, exclusions, or source feasibility declarations"))
    else:
        checks.append(check("comparison covers candidate plans once", None,
                            "no candidate list in case.json or comparison empty"))
        checks.append(check("infeasible candidates name failing rule", None, "not checkable"))
        checks.append(check("candidate feasibility matches source declaration", None,
                            "not checkable"))

    # 5. recommended values inside feasible ranges.
    plan = result.get("plan") if isinstance(result.get("plan"), dict) else {}

    # 4b. Do not pass by marking every candidate infeasible unless the source
    #     truly admits none and each candidate carries an empty-domain proof.
    if comp_list:
        def _is_feasible(c) -> bool:
            return isinstance(c, dict) and (c.get("feasibility") == "feasible" or c.get("feasible") is True)

        n_feasible = sum(1 for c in comp_list if _is_feasible(c))
        if n_feasible == 0:
            proof = result.get("empty_domain_proof") or plan.get("empty_domain_proof")
            comp_ids = [candidate_key(c) for c in comp_list if candidate_key(c) is not None]
            reasons = []
            if not isinstance(proof, dict):
                reasons.append("empty_domain_proof absent or not an object")
            if result.get("status") != "partial":
                reasons.append("status != partial")
            covered: dict = {}
            if isinstance(proof, dict):
                for key in ("per_candidate", "conflicts", "eliminations"):
                    block = proof.get(key)
                    if isinstance(block, dict):
                        covered.update({str(k): block[k] for k in block})
                    elif isinstance(block, list):
                        for entry in block:
                            if isinstance(entry, dict):
                                cid = entry.get("id") or entry.get("candidate") or entry.get("candidate_id")
                                if cid is not None:
                                    covered[str(cid)] = (entry.get("reason") or entry.get("conflict")
                                                         or entry.get("rule"))
                missing = [c for c in comp_ids if c not in covered or not covered[c]]
                if missing:
                    reasons.append("no per-candidate eliminating constraint for " + ", ".join(missing))
            checks.append(check("all-infeasible carries empty-domain proof", not reasons,
                                "; ".join(reasons) if reasons
                                else f"empty-domain proof covers {len(comp_ids)} candidate(s)"))
        else:
            checks.append(check("at least one feasible candidate present", True,
                                f"{n_feasible} feasible candidate(s)"))

    table = plan.get("parameter_table") or []
    oob = []
    for item in table if isinstance(table, list) else []:
        if not isinstance(item, dict):
            continue
        rng = item.get("feasible_range")
        val = item.get("value")
        if isinstance(rng, (list, tuple)) and len(rng) == 2 and isinstance(val, (int, float)):
            lo, hi = rng
            if not (lo <= val <= hi):
                oob.append(f"{item.get('name', '?')}={val} outside {rng}")
    if table:
        checks.append(check("recommended values inside feasible ranges", not oob,
                            "; ".join(oob) if oob else f"{len(table)} parameter(s) checked"))
    else:
        checks.append(check("recommended values inside feasible ranges", None, "no parameter_table"))

    # 5b. Cross-check recommended values against source-declared bounds. The
    #     self-declared feasible_range above is only an internal consistency
    #     check; a wider self-declared range must not silently pass.
    src_bounds = case_parameter_bounds(case)
    if table and src_bounds:
        src_oob = []
        src_missing = []
        table_names = {str(item.get("name", "")) for item in table
                       if isinstance(item, dict)}
        for name in sorted(set(src_bounds) - table_names):
            src_missing.append(f"{name}: missing from parameter_table")
        for item in table if isinstance(table, list) else []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", ""))
            val = item.get("value")
            if name in src_bounds and not isinstance(val, (int, float)):
                src_missing.append(f"{name}: missing/non-numeric recommended value")
            elif name in src_bounds:
                lo, hi = src_bounds[name]
                if (lo is not None and val < lo) or (hi is not None and val > hi):
                    src_oob.append(f"{name}={val} outside source bounds [{lo}, {hi}]")
        checks.append(check("recommended values within source-declared bounds", not (src_oob or src_missing),
                            "; ".join(src_oob + src_missing) if (src_oob or src_missing)
                            else f"{len(table)} parameter(s) cross-checked"))
    elif table:
        checks.append(check("recommended values within source-declared bounds", None,
                            "case declares no parameter_bounds; source cross-check UNKNOWN"))

    # 5b-2. Recommended values must also respect source mutual exclusions, not
    #       only candidate parameter_values. SKILL.md L67 requires every
    #       recommended value to satisfy every exclusion rule.
    exclusions = case_mutual_exclusions(case)
    if table and exclusions:
        tvals = parameter_table_values(table)
        rec_excl = []
        for rule in exclusions:
            if not isinstance(rule, dict):
                continue
            when = rule.get("when") or rule.get("if")
            if not isinstance(when, dict):
                continue
            if all(tvals.get(k) == v for k, v in when.items()):
                rec_excl.append(str(rule.get("rule") or rule.get("description") or "mutual exclusion"))
        checks.append(check("recommended values respect source mutual exclusions", not rec_excl,
                            "; ".join(rec_excl) if rec_excl
                            else "no recommended value hits a declared exclusion"))

    # 5c. Responses must be labelled or calculated, never a bare asserted number.
    bad_resp = []
    for c in comp_list if isinstance(comp_list, list) else []:
        if not isinstance(c, dict):
            continue
        cid = candidate_key(c)
        if "response" not in c:
            bad_resp.append(f"{cid}: no response field")
        elif isinstance(c["response"], (int, float)) and not c.get("calculation"):
            bad_resp.append(f"{cid}: numeric response without a calculation reference")
    if comp_list:
        checks.append(check("comparison responses labelled or calculated", not bad_resp,
                            "; ".join(bad_resp) if bad_resp else f"{len(comp_list)} response(s) labelled"))
    else:
        checks.append(check("comparison responses labelled or calculated", None, "no comparison"))

    rm = plan.get("response_metrics") or []
    if rm and isinstance(rm, list):
        miss_rm = [i for i, m in enumerate(rm)
                   if not isinstance(m, dict) or not m.get("response_model")
                   or not metric_uncertainty(m)]
        checks.append(check("response metrics declare a response_model", not miss_rm,
                            f"{len(miss_rm)} metric(s) without response_model/uncertainty" if miss_rm
                            else f"{len(rm)} metric(s) declared"))
        miss_unit = [i for i, m in enumerate(rm)
                     if not isinstance(m, dict)
                     or not (m.get("unit") or m.get("measurement_unit"))]
        miss_method = [i for i, m in enumerate(rm)
                       if not isinstance(m, dict)
                       or not (m.get("measurement_method") or m.get("method"))]
        checks.append(check("response metrics declare unit and measurement method",
                            not (miss_unit or miss_method),
                            f"missing_unit={miss_unit} missing_method={miss_method}"
                            if (miss_unit or miss_method)
                            else f"{len(rm)} metric(s) carry unit+method"))
    else:
        checks.append(check("response metrics declare a response_model", None,
                            "no response_metrics"))
        checks.append(check("response metrics declare unit and measurement method", None,
                            "no response_metrics"))

    # 6. non-empty domain requires lexicographic rule, stop_criteria, next_experiment.
    ss = result.get("search_strategy") if isinstance(result.get("search_strategy"), dict) else {}
    domain_empty = result.get("status") == "partial" and not table and plan.get("feasible_domain") == "empty"
    if table and not domain_empty:
        req = {
            "lexicographic selection rule": bool(plan.get("selection_rule") or plan.get("lexicographic_rule")
                                                 or result.get("selection_rule")),
            "stop_criteria": bool(plan.get("stop_criteria")),
            "next_experiment": bool(plan.get("next_experiment") or plan.get("next_sequential_experiment")),
            "search budget cap": bool(ss.get("budget_cap") or plan.get("budget_cap")
                                      or plan.get("cost_model")),
        }
        missing_req = [k for k, v in req.items() if not v]
        checks.append(check("non-empty domain required fields", not missing_req,
                            f"missing={missing_req}" if missing_req else "all present"))
        caps = finite_caps(result, plan, ss)
        stop_txt = plan.get("stop_criteria")
        has_stop = bool(stop_txt)
        checks.append(check("stop_criteria binds to a finite budget/round cap",
                            bool(has_stop and caps),
                            f"stop_criteria={stop_txt!r}, finite_caps={caps}"
                            if not (has_stop and caps)
                            else f"stop_criteria bounded by finite_caps={caps}"))
    else:
        checks.append(check("non-empty domain required fields", None, "empty or unverifiable domain"))
        checks.append(check("stop_criteria binds to a finite budget/round cap", None,
                            "empty or unverifiable domain"))

    # 7. validation.passed consistency with this run.
    v = result.get("validation") if isinstance(result.get("validation"), dict) else {}
    failed = [c["check"] for c in checks if c["status"] == "FAIL"]
    if failed:
        consistent = v.get("passed") is False
        checks.append(check("validation.passed reflects failures", consistent,
                            f"failed checks={failed}, validation.passed={v.get('passed')!r}"))
    else:
        checks.append(check("validation.passed reflects failures", None, "no FAILs to reconcile"))

    return finish(checks, args.report, any(c["status"] == "FAIL" for c in checks))


def finish(checks: list[dict], report_path: str | None, failed: bool) -> int:
    summary = {
        "generated_by": "scripts/validate_result.py",
        "failed": failed,
        "counts": {s: sum(1 for c in checks if c["status"] == s) for s in ("PASS", "FAIL", "UNKNOWN")},
        "checks": checks,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if report_path:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
            with open(report_path, "w", encoding="utf-8") as fh:
                json.dump(summary, fh, ensure_ascii=False, indent=2)
        except OSError as exc:
            print(f"warning: could not write report: {exc}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
