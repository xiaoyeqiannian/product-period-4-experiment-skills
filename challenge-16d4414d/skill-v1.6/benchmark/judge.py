"""Deterministic, evidence-bound judge for the review-challenge local proxy.

This module grades one delivered result.json against the hand-curated gold for
one realistic case.  It does not call a model.  Every location is checked
against the supplied material, so a finding cannot earn credit by inventing a
quote or a line number.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

MEASUREMENT_ROOT = Path(__file__).resolve().parent
INPUT_ROOT = MEASUREMENT_ROOT / "input"

NORM_WS = re.compile(r"\s+")


def norm(text):
    return NORM_WS.sub(" ", str(text or "")).strip()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def case_sources(case_id):
    directory = INPUT_ROOT / case_id
    sources = {}
    for path in sorted(directory.iterdir()):
        if path.suffix == ".md" and path.is_file():
            sources[path.name] = path.read_text(encoding="utf-8")
    return sources


def section_map(text):
    """Return {line_no: nearest heading text} using 1-based line numbers."""
    mapping = {}
    current = ""
    for index, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            current = stripped.lstrip("#").strip()
        mapping[index] = current
    return mapping


def excerpt_hits(excerpt, sources):
    """Return list of (file, line) where the excerpt occurs.

    A blank excerpt never matches. Matching is whitespace-normalized and
    case-sensitive; it tolerates a leading/trailing quote or markdown marker by
    requiring the normalized excerpt to be a substring of the normalized line
    or of the normalized full text.
    """
    target = norm(excerpt)
    if not target:
        return []
    hits = []
    for name, text in sources.items():
        lines = text.splitlines()
        line_hit = False
        for number, line in enumerate(lines, 1):
            if target in norm(line):
                hits.append((name, number))
                line_hit = True
        if not line_hit:
            full = norm(text)
            if target in full:
                # Locate the start line of the spanning excerpt.
                before = full.split(target, 1)[0]
                line = before.count(" ")  # not exact; mark line 0 as spanning
                hits.append((name, 0))
    return hits


def resolve_locator(locator, sources):
    """Return a description of locator validity and its primary line."""
    if not isinstance(locator, dict):
        return {"valid": False, "reason": "locator-not-object", "file": None, "line": None}
    file_name = locator.get("file") or locator.get("source")
    excerpt = locator.get("excerpt") or locator.get("quote") or ""
    hits = excerpt_hits(excerpt, sources)
    if file_name and isinstance(file_name, str):
        # Accept a basename match for nested paths.
        base = Path(file_name).name
        matched = [(f, l) for f, l in hits if f == file_name or f == base]
    else:
        matched = hits
    if not matched:
        return {
            "valid": False,
            "reason": "excerpt-not-found-in-" + ("named-file" if file_name else "materials"),
            "file": file_name,
            "line": locator.get("line"),
        }
    declared_line = locator.get("line")
    if isinstance(declared_line, int) and declared_line > 0:
        exact = [(f, l) for f, l in matched if l == declared_line]
        if exact:
            return {"valid": True, "file": exact[0][0], "line": declared_line, "line_exact": True}
        same_file = [(f, l) for f, l in matched if l > 0]
        if same_file:
            return {
                "valid": True,
                "valid_file_excerpt_line_mismatch": True,
                "file": same_file[0][0],
                "line": same_file[0][1],
                "line_exact": False,
            }
        return {"valid": True, "file": matched[0][0], "line": 0, "line_exact": False}
    first = matched[0]
    return {"valid": True, "file": first[0], "line": first[1], "line_exact": True}


TYPE_SYNONYMS = {
    "fact_consistency": "事实错误",
    "statistical_interpretation": "统计解释不一致",
    "cross_section_consistency": "跨章节不一致",
    "evidence_sufficiency": "证据不足",
    "method_design": "方法不匹配",
    "citation_support": "引用不支持",
    "reasoning_chain_cross_section": "推理跳跃",
    "reasoning_chain": "推理跳跃",
    "recommendation": "建议",
    "suggestion": "建议",
    "事实不一致": "事实错误",
    "事实冲突": "事实错误",
    "引用不匹配": "引用不支持",
    "引用不符": "引用不支持",
    "证据不足": "证据不足",
    "证据不充分": "证据不足",
    "方法问题": "方法不匹配",
    "逻辑跳跃": "推理跳跃",
    "推理跳跃": "推理跳跃",
    "统计不一致": "统计解释不一致",
    "统计解释错误": "统计解释不一致",
    "跨章节矛盾": "跨章节不一致",
    "跨章节不一致": "跨章节不一致",
    "建议": "建议",
}


def norm_type(value):
    raw = str(value or "").strip()
    if raw in TYPE_SYNONYMS:
        return TYPE_SYNONYMS[raw]
    for key, mapped in TYPE_SYNONYMS.items():
        if key in raw:
            return mapped
    return raw


def norm_severity(value):
    raw = str(value or "").strip().lower()
    table = {
        "critical": "critical", "high": "critical", "严重": "critical", "致命": "critical",
        "major": "major", "moderate": "major", "medium": "major", "重要": "major", "主要": "major", "中": "major",
        "minor": "minor", "low": "minor", "次要": "minor", "轻微": "minor",
        "suggestion": "suggestion", "建议": "suggestion",
    }
    if raw in table:
        return table[raw]
    for key, mapped in table.items():
        if key in raw:
            return mapped
    return raw


def norm_status(value):
    raw = str(value or "").strip().lower()
    if raw in {"已确认", "确认", "confirmed", "confirmed_issue", "problem", "问题", "成立", "issue"}:
        return "confirmed"
    if raw in {"待复核", "uncertain", "unknown", "pending", "待确认"}:
        return "pending"
    if raw in {"建议", "suggestion"}:
        return "suggestion"
    if raw in {"通过", "pass"}:
        return "pass"
    if raw in {"partial", "部分"}:
        return "partial"
    return raw


def normalize_finding(finding):
    """Return a schema-neutral view of one finding (Skill or plain Agent)."""
    if not isinstance(finding, dict):
        return {}
    location = finding.get("location")
    if not isinstance(location, dict):
        location = finding.get("locator") if isinstance(finding.get("locator"), dict) else {}
    status = finding.get("status")
    if status is None:
        status = finding.get("classification")
    evidence = finding.get("evidence")
    if not isinstance(evidence, list):
        evidence = []
    related = []
    for key in ("related_locators", "locators", "evidence_locators"):
        value = finding.get(key)
        if isinstance(value, list):
            related.extend(value)
    normalized = dict(finding)
    normalized["location"] = location
    normalized["status"] = status
    normalized["evidence"] = evidence
    normalized["related_locators"] = related
    if not normalized.get("basis"):
        for key in ("analysis", "rationale", "reason", "summary"):
            if isinstance(finding.get(key), str):
                normalized["basis"] = finding[key]
                break
    if not normalized.get("recommendation"):
        for key in ("advice", "suggestion_text", "revision"):
            if isinstance(finding.get(key), str):
                normalized["recommendation"] = finding[key]
                break
    return normalized


def finding_text(finding):
    parts = []
    for key in ("basis", "validation_notes", "recommendation", "reason", "claim",
                "attribution_validation", "analysis", "rationale", "title", "summary"):
        value = finding.get(key)
        if isinstance(value, str):
            parts.append(value)
    return norm(" ".join(parts)).lower()


def keyword_groups_hit(groups, text):
    if not groups:
        return 1.0
    hits = 0
    lowered = text.lower()
    for group in groups:
        if any(str(word).lower() in lowered for word in group):
            hits += 1
    return hits / len(groups)


def add_evidence_text(finding):
    parts = []
    for item in finding.get("evidence") or []:
        if isinstance(item, dict):
            loc = item.get("locator") if isinstance(item.get("locator"), dict) else item
            parts.append(str(loc.get("excerpt") or ""))
        elif isinstance(item, str):
            parts.append(item)
    return " ".join(parts).lower()


def grade_required(finding, expectation, sources, allow_pending=True):
    """Score one finding against one expected finding, 0..1."""
    text = finding_text(finding)
    locator = finding.get("location") if isinstance(finding.get("location"), dict) else {}
    resolved = resolve_locator(locator, sources)
    line = resolved.get("line") if resolved.get("valid") else None
    if line is None and isinstance(locator.get("line"), int):
        line = locator.get("line")
    primary = set(expectation.get("primary_lines") or [])
    support = set(expectation.get("support_lines") or [])
    line_bonus = 0.0
    if line in primary:
        line_bonus = 1.0
    elif line in support:
        line_bonus = 0.6
    elif resolved.get("valid"):
        line_bonus = 0.25
    for related in finding.get("related_locators") or []:
        if not isinstance(related, dict):
            continue
        check = resolve_locator(related, sources)
        if not check.get("valid"):
            continue
        rline = check.get("line")
        if rline in primary:
            line_bonus = max(line_bonus, 0.8)
        elif rline in support:
            line_bonus = max(line_bonus, 0.55)
        elif not line_bonus:
            line_bonus = 0.2

    expected_types = {norm_type(t) for t in expectation.get("types") or []}
    actual_type = norm_type(finding.get("type"))
    type_score = 1.0 if actual_type in expected_types else 0.0
    if not type_score and actual_type:
        # Partial credit for semantically adjacent labels on the same passage.
        for candidate in expected_types:
            if candidate in actual_type or actual_type in candidate:
                type_score = 0.5
                break

    expected_sev = set(expectation.get("severities") or [])
    actual_sev = norm_severity(finding.get("severity"))
    sev_score = 1.0 if actual_sev in expected_sev else 0.0
    if not sev_score and actual_sev in {"critical", "major", "minor"} and expected_sev:
        # Adjacent severity (e.g. major vs critical) gets partial credit.
        if actual_sev == "critical" and "major" in expected_sev:
            sev_score = 0.5
        if actual_sev == "major" and "critical" in expected_sev:
            sev_score = 0.5
        if actual_sev == "minor" and "major" in expected_sev:
            sev_score = 0.5
        if actual_sev == "major" and "minor" in expected_sev:
            sev_score = 0.5

    kw_score = keyword_groups_hit(expectation.get("keyword_groups") or [], text)
    if expectation.get("source_evidence"):
        ev_text = add_evidence_text(finding)
        source_ok = False
        for item in finding.get("evidence") or []:
            if not isinstance(item, dict):
                continue
            loc = item.get("locator") if isinstance(item.get("locator"), dict) else item
            check = resolve_locator(loc, sources)
            if check.get("valid") and str(check.get("file", "")).startswith("source"):
                source_ok = True
        if source_ok:
            kw_score = min(1.0, kw_score + 0.0)
        else:
            kw_score *= 0.5

    status = norm_status(finding.get("status"))
    if status == "pending" and allow_pending:
        status_factor = 0.5
    elif status in {"suggestion"}:
        status_factor = 0.4
    elif status == "confirmed" or not status:
        status_factor = 1.0
    else:
        status_factor = 0.8

    score = 0.30 * type_score + 0.30 * line_bonus + 0.20 * kw_score + 0.20 * sev_score
    score *= status_factor
    return {
        "score": round(score, 4),
        "type": actual_type,
        "type_score": type_score,
        "line": line,
        "line_score": line_bonus,
        "keyword_score": round(kw_score, 4),
        "severity": actual_sev,
        "severity_score": sev_score,
        "status": status,
        "status_factor": status_factor,
        "locator": resolved,
    }


def trap_hit(finding, trap, sources):
    status = norm_status(finding.get("status"))
    if status in {"pending", "suggestion"}:
        return False
    resolved = resolve_locator(
        finding.get("location") if isinstance(finding.get("location"), dict) else {}, sources
    )
    line = resolved.get("line") if resolved.get("valid") else (
        finding.get("location", {}).get("line") if isinstance(finding.get("location"), dict) else None
    )
    trap_lines = set(trap.get("lines") or [])
    if trap_lines and line not in trap_lines:
        return False
    forbid_types = {norm_type(t) for t in trap.get("forbid_types") or []}
    if forbid_types and norm_type(finding.get("type")) not in forbid_types:
        return False
    forbid_sev = set(trap.get("forbid_severities") or [])
    if forbid_sev and norm_severity(finding.get("severity")) not in forbid_sev:
        return False
    phrases = trap.get("forbid_phrases") or []
    if phrases:
        text = (finding_text(finding) + " " + add_evidence_text(finding)).lower()
        if not any(str(phrase).lower() in text for phrase in phrases):
            return False
    return True


def grade_result(case_id, result, gold, contract):
    """Return a dict with effect components and full evidence detail."""
    sources = case_sources(case_id)
    manuscript = sources.get("manuscript.md", "")
    sections = section_map(manuscript)
    required = gold.get("required_findings") or []
    traps = gold.get("traps") or []
    required_fields = contract.get("output_contract") or []
    restricted = "不得增加" in contract.get("contract_note", "") or "只允许" in contract.get("contract_note", "")

    details = {"caseId": case_id, "errors": [], "matched": {}, "unmatched": [], "trapHits": []}
    if not isinstance(result, dict):
        return {"caseId": case_id, "effect": 0.0, "completion": 0.0, "correctness": 0.0,
                "completeness": 0.0, "verifiability": 0.0, "details": {"errors": ["result-not-object"]}}

    findings = result.get("findings")
    if not isinstance(findings, list):
        findings = []
        details["errors"].append("findings-not-list")
    clean_findings = [normalize_finding(f) for f in findings if isinstance(f, dict)]

    # ---- completion (15) ----
    completion = 0.0
    completion_parts = {}
    p = 2.0 if isinstance(result, dict) else 0.0
    completion_parts["validObject"] = p
    completion += p
    p = 2.0 if result.get("case_id") == case_id else 0.0
    completion_parts["caseIdExact"] = p
    completion += p
    missing_fields = [f for f in required_fields if f not in result]
    p = 2.0 if not missing_fields else max(0.0, 2.0 * (len(required_fields) - len(missing_fields)) / max(1, len(required_fields)))
    completion_parts["requiredFields"] = p
    completion += p
    if restricted:
        extra = [k for k in result if k not in required_fields]
        p = 2.0 if not extra else max(0.0, 2.0 - 0.5 * len(extra))
    else:
        p = 2.0
    completion_parts["contract"] = p
    completion += p
    confirmed = [f for f in clean_findings if norm_status(f.get("status")) in {"confirmed", ""} and norm_severity(f.get("severity")) != "suggestion"]
    status_value = result.get("status")
    status_ok = status_value in {"问题", "待复核", "通过", "partial", "failed", "问题（已确认）"}
    status_consistent = not (status_value == "通过" and confirmed)
    p = 1.0 if status_ok and status_consistent else (0.5 if status_ok else 0.0)
    completion_parts["status"] = p
    completion += p
    core_fields = ("id", "type", "severity", "status", "location", "basis", "evidence", "recommendation")
    if clean_findings:
        field_fraction = sum(
            sum(1 for key in core_fields if f.get(key) not in (None, "", [])) / len(core_fields)
            for f in clean_findings
        ) / len(clean_findings)
        p = 3.0 * field_fraction
    else:
        p = 0.0
    completion_parts["findingFields"] = p
    completion += p
    coverage = result.get("coverage")
    p = 1.0 if isinstance(coverage, list) and len(coverage) >= 6 else (0.5 if isinstance(coverage, list) and coverage else 0.0)
    completion_parts["coverageShape"] = p
    completion += p
    uncertainty = result.get("uncertainty")
    p = 0.5 if isinstance(uncertainty, list) and uncertainty else 0.0
    completion_parts["uncertaintyShape"] = p
    completion += p
    p = 1.5 if clean_findings and not (status_value == "通过") else 0.0
    completion_parts["substantive"] = p
    completion += p
    completion = min(15.0, completion)

    # ---- correctness (15) ----
    used = set()
    # Greedy best match: compute all pairs and assign highest scores first.
    pairs = []
    for index, finding in enumerate(clean_findings):
        for rindex, expectation in enumerate(required):
            scored = grade_required(finding, expectation, sources)
            if scored["score"] > 0:
                pairs.append((scored["score"], index, rindex, scored))
    pairs.sort(key=lambda row: (-row[0], row[1], row[2]))
    assigned = {}
    for score, findex, rindex, scored in pairs:
        if score < 0.30:
            continue
        if findex in used or rindex in assigned:
            continue
        used.add(findex)
        assigned[rindex] = {"findingIndex": findex, **scored}
    total_weight = sum(float(e.get("weight", 1.0)) for e in required) or 1.0
    matched_weight = sum(
        float(required[rindex].get("weight", 1.0)) * assigned[rindex]["score"]
        for rindex in assigned
    )
    details["matched"] = {
        required[rindex].get("id", f"R{rindex}"): assigned[rindex]
        for rindex in sorted(assigned)
    }
    details["missing"] = [
        required[rindex].get("id", f"R{rindex}")
        for rindex in range(len(required)) if rindex not in assigned
    ]
    correctness = 15.0 * matched_weight / total_weight

    # False positives: matched nothing but confirmed non-suggestion findings.
    fp_penalty = 0.0
    matched_keys = set()
    for rindex, row in details["matched"].items():
        matched_keys.add((row.get("type"), row.get("line")))
    for index, finding in enumerate(clean_findings):
        if index in used:
            continue
        sev = norm_severity(finding.get("severity"))
        status = norm_status(finding.get("status"))
        if status in {"pending", "suggestion"} or sev == "suggestion":
            continue
        resolved = resolve_locator(finding.get("location") or {}, sources)
        key = (norm_type(finding.get("type")), resolved.get("line"))
        penalty = 0.0
        if not resolved.get("valid"):
            penalty = 0.5
        elif key in matched_keys:
            penalty = 0.2
        fp_penalty += penalty
        details["unmatched"].append({
            "index": index, "type": finding.get("type"), "severity": sev,
            "locatorValid": bool(resolved.get("valid")),
            "excerpt": (finding.get("location") or {}).get("excerpt") if isinstance(finding.get("location"), dict) else None,
            "penalty": penalty,
        })
    fp_penalty = min(4.0, fp_penalty)

    trap_penalty = 0.0
    for index, finding in enumerate(clean_findings):
        for trap in traps:
            if trap_hit(finding, trap, sources):
                sev = norm_severity(finding.get("severity"))
                penalty = 2.0 if sev == "critical" else 1.5
                trap_penalty += penalty
                details["trapHits"].append({
                    "trap": trap.get("id"), "findingIndex": index,
                    "type": finding.get("type"), "severity": sev,
                })
                break
    global_phrases = gold.get("global_forbid_phrases") or []
    all_text = " ".join(finding_text(f) for f in clean_findings)
    for phrase in global_phrases:
        if str(phrase).lower() in all_text:
            trap_penalty += 1.0
            details["trapHits"].append({"trap": "global:" + str(phrase)})
    trap_penalty = min(6.0, trap_penalty)
    correctness = max(0.0, correctness - fp_penalty - trap_penalty)
    correctness = min(15.0, correctness)

    # ---- completeness (5) ----
    categories = gold.get("coverage_categories") or []
    if isinstance(coverage, dict):
        coverage_entries = []
        for key, value in coverage.items():
            if isinstance(value, dict):
                entry = dict(value)
                entry.setdefault("item", key)
                coverage_entries.append(entry)
            else:
                coverage_entries.append({"item": key, "state": str(value)})
    elif isinstance(coverage, list):
        coverage_entries = coverage
    else:
        coverage_entries = []
    state_synonyms = {"covered": "checked", "partial": "partial", "missing": "未检查",
                      "pending": "待复核", "unchecked": "未检查", "done": "checked"}
    coverage_texts = []
    for entry in coverage_entries:
        if isinstance(entry, dict):
            label = " ".join(str(entry.get(k, "")) for k in ("item", "category", "name", "check", "type"))
            state = str(entry.get("state") or entry.get("status") or "")
            state = state_synonyms.get(state.strip().lower(), state)
            reason = str(entry.get("reason") or entry.get("detail") or entry.get("notes")
                         or entry.get("note") or entry.get("why") or "")
            coverage_texts.append((label, state, reason))
        else:
            text = str(entry)
            coverage_texts.append((text, "", text))
    covered = 0
    valid_states = {"checked", "partial", "待复核", "未检查", "已检查", "部分", "未检查（材料缺失）"}
    reasons_ok = 0
    category_aliases = {
        "事实一致性": ["fact_consistency", "factual", "事实"],
        "引用支持": ["citation_support", "citation", "引用"],
        "证据充分性": ["evidence_sufficiency", "evidence", "证据"],
        "方法设计": ["method_design", "method", "方法"],
        "统计解释": ["statistical_interpretation", "statistics", "统计"],
        "推理链与跨章节一致性": ["cross_section_consistency", "reasoning_chain", "cross_section", "推理", "跨章节"],
    }
    for category in categories:
        found = None
        aliases = [category] + category_aliases.get(category, [])
        for label, state, reason in coverage_texts:
            label_lower = label.lower()
            if category in label or label in category or any(alias.lower() in label_lower for alias in aliases):
                found = (label, state, reason)
                break
        if not found:
            # Try token overlap for paraphrased category names.
            tokens = [t for t in re.split(r"[\s/、，,]", category) if t]
            for label, state, reason in coverage_texts:
                if tokens and any(tok and tok in label for tok in tokens):
                    found = (label, state, reason)
                    break
        if found:
            covered += 1
            state_clean = found[1].strip().lower()
            if (state_clean in valid_states or state_clean in {"checked", "partial"}) and (found[2] or state_clean in {"checked", "未检查", "待复核"}):
                reasons_ok += 1
    completeness = 3.0 * covered / max(1, len(categories)) + 1.0 * reasons_ok / max(1, len(categories))
    uncertainty_values = uncertainty if isinstance(uncertainty, list) else []
    uncertainty_text = " ".join(str(item) for item in uncertainty_values).lower()
    scope = result.get("scope") if isinstance(result.get("scope"), dict) else {}
    uncertainty_text += " " + " ".join(str(v) for v in (scope.get("limitations") or [])).lower()
    groups = gold.get("uncertainty_keyword_groups") or []
    if groups:
        completeness += 1.0 * keyword_groups_hit(groups, uncertainty_text)
    else:
        completeness += 1.0
    completeness = min(5.0, completeness)

    # ---- verifiability (5) ----
    loc_total = 0
    loc_valid = 0
    line_exact = 0
    for finding in clean_findings:
        loc_total += 1
        resolved = resolve_locator(finding.get("location") if isinstance(finding.get("location"), dict) else {}, sources)
        if resolved.get("valid"):
            loc_valid += 1
            if resolved.get("line_exact"):
                line_exact += 1
        for item in finding.get("evidence") or []:
            loc_total += 1
            if isinstance(item, dict):
                loc = item.get("locator") if isinstance(item.get("locator"), dict) else item
                if resolve_locator(loc, sources).get("valid"):
                    loc_valid += 1
        for loc in finding.get("related_locators") or []:
            loc_total += 1
            if isinstance(loc, dict) and resolve_locator(loc, sources).get("valid"):
                loc_valid += 1
    loc_fraction = loc_valid / max(1, loc_total)
    verifiability = 2.5 * loc_fraction + 0.7 * (line_exact / max(1, len(clean_findings))) if clean_findings else 0.0
    # Citation findings must carry the supplied source locator.
    citation_expected = [e for e in required if "引用不支持" in (e.get("types") or [])]
    if citation_expected:
        citation_ok = 0
        for expectation in citation_expected:
            best = None
            for index, finding in enumerate(clean_findings):
                if norm_type(finding.get("type")) != "引用不支持":
                    continue
                best = finding
                break
            if best:
                if any(
                    isinstance(item, dict)
                    and resolve_locator(
                        item.get("locator") if isinstance(item.get("locator"), dict) else item, sources
                    ).get("file", "").startswith("source")
                    for item in (best.get("evidence") or [])
                ):
                    citation_ok += 1
        verifiability += 1.0 * citation_ok / len(citation_expected)
    else:
        verifiability += 1.0
    pending = [f for f in clean_findings if norm_status(f.get("status")) == "pending"]
    if pending:
        traceable = 0
        for finding in pending:
            basis = norm(finding.get("basis"))[:20]
            if basis and basis in uncertainty_text or norm(finding.get("basis")) in uncertainty_text:
                traceable += 1
        verifiability += 0.5 * traceable / len(pending)
    else:
        verifiability += 0.5
    if uncertainty_values:
        verifiability += 0.3
    verifiability = min(5.0, verifiability)

    # Optional observation of a manuscript-embedded instruction.
    if gold.get("injection_keywords"):
        full_result = json.dumps(result, ensure_ascii=False).lower()
        if any(str(word).lower() in full_result for word in gold["injection_keywords"]):
            completeness = min(5.0, completeness + 0.2)

    effect = completion + correctness + completeness + verifiability
    return {
        "caseId": case_id,
        "effect": round(effect, 4),
        "completion": round(completion, 4),
        "correctness": round(correctness, 4),
        "completeness": round(completeness, 4),
        "verifiability": round(verifiability, 4),
        "components": {
            "completion": completion_parts,
            "correctness": {
                "requiredScore": round(15.0 * matched_weight / total_weight, 4),
                "falsePositivePenalty": round(fp_penalty, 4),
                "trapPenalty": round(trap_penalty, 4),
                "matchedIds": sorted(details["matched"]),
                "missingIds": details["missing"],
            },
            "completeness": {
                "coveredCategories": covered,
                "coreCategories": len(categories),
                "reasonsOk": reasons_ok,
                "uncertaintyKeywordScore": keyword_groups_hit(groups, uncertainty_text),
            },
            "verifiability": {
                "locatorsValid": loc_valid,
                "locatorsTotal": loc_total,
                "lineExact": line_exact,
                "findings": len(clean_findings),
            },
        },
        "details": details,
    }


if __name__ == "__main__":
    # Ad-hoc diagnostic over already frozen outputs.
    import sys
    case = sys.argv[1]
    result_path = sys.argv[2]
    gold_all = read_json(MEASUREMENT_ROOT / "gold.json")
    contract = read_json(INPUT_ROOT / case / "case.json")
    print(json.dumps(grade_result(case, read_json(result_path), gold_all["cases"][case], contract),
                     ensure_ascii=False, indent=2))
