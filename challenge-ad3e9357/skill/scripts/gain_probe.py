#!/usr/bin/env python3
"""Mechanical gain probe for the patent / technical-literature search Skill.

The Skill carries deterministic validation checks over its own result object.
This script runs those checks on the produced ``result.json`` in two modes:

* ``normal``   — all checks applied (6 domain checks + 1 structural check);
* ``degraded`` — the 6 domain checks ablated, only the structural check left.

It then injects six synthetic pollution copies (one per domain check) into
deep-copied results and verifies that the normal validator catches each
corruption while the ablated validator misses it. The report is attached to
``result.gain_evidence`` and the run counters to ``result.efficiency``.

Honest boundary: this is a validation-layer normal-vs-degraded comparison on
copies of this run's result. It is NOT a platform base-Agent vs Skill A/B run
and does not replace the platform's own paired evaluation.

CLI:
  python3 scripts/gain_probe.py --result /app/output/result.json --emit-into
  python3 scripts/gain_probe.py --result /app/output/result.json --ablate all
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from common import normalize_identifier  # noqa: E402

SCHEMA = "local-mechanical-gain-evidence/1"
EFFICIENCY_SCHEMA = "patent-search-efficiency/1"

# Six domain checks are ablated in degraded mode; the structural contract
# check stays on in both modes so degraded mode is not an empty validator.
DOMAIN_CHECK_IDS = (
    "identifier_normalization_consistent",
    "family_evidence_grounded",
    "legal_status_grounded",
    "claims_source_located",
    "authorization_withheld",
    "query_routing_consistent",
)
STRUCTURAL_CHECK_IDS = ("contract_fields_present",)
ALL_CHECK_IDS = DOMAIN_CHECK_IDS + STRUCTURAL_CHECK_IDS


def _list(value):
    return value if isinstance(value, list) else []


def _dict(value):
    return value if isinstance(value, dict) else {}


def _text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _candidate_ids(result):
    return {
        str(c.get("candidate_id"))
        for c in _list(result.get("candidates"))
        if isinstance(c, dict) and c.get("candidate_id") is not None
    }


def check_identifier_normalization_consistent(result):
    violations = []
    for candidate in _list(result.get("candidates")):
        if not isinstance(candidate, dict):
            continue
        cid = _text(candidate.get("candidate_id")) or "(unknown)"
        identifiers = _dict(candidate.get("identifiers"))
        for field, entry in identifiers.items():
            if str(field).startswith("_") or not isinstance(entry, dict):
                continue
            raw = entry.get("raw")
            stored = entry.get("normalized")
            if not isinstance(raw, str) or not raw.strip() or not isinstance(stored, str):
                continue
            try:
                recomputed = normalize_identifier(raw).get("normalized")
            except Exception as exc:  # a malformed value is itself auditable
                violations.append("%s.%s could not be re-normalized: %s" % (cid, field, exc))
                continue
            if recomputed and recomputed != stored:
                violations.append(
                    "%s.%s normalized=%r does not match raw %r (expected %r)"
                    % (cid, field, stored, raw, recomputed)
                )
    return violations


def _family_evidence_grounded(candidate):
    family = _dict(candidate.get("family"))
    family_id = _text(family.get("family_id"))
    if not family_id:
        return None
    evidence = [str(x) for x in _list(family.get("family_evidence")) if str(x).strip()]
    if not evidence:
        return "family_id %s has no family_evidence" % family_id
    hay = " ".join(evidence).lower()
    hay_alnum = re.sub(r"[^a-z0-9]+", "", hay)
    identifiers = _dict(candidate.get("identifiers"))
    normalized_ids = []
    for field, entry in identifiers.items():
        if str(field).startswith("_") or not isinstance(entry, dict):
            continue
        value = entry.get("normalized")
        if isinstance(value, str) and len(value) >= 4:
            normalized_ids.append(value.lower())
    slug = family_id.lower()
    if slug.startswith(("l-", "f-")):
        slug = slug[2:]
    slug_alnum = re.sub(r"[^a-z0-9]+", "", slug)
    grounded = (
        any(value in hay for value in normalized_ids)
        or (len(slug) >= 4 and slug in hay)
        or (len(slug_alnum) >= 4 and slug_alnum in hay_alnum)
    )
    if not grounded:
        return (
            "family_id %s is not grounded in family_evidence or any normalized identifier"
            % family_id
        )
    return None


def check_family_evidence_grounded(result):
    violations = []
    candidates = [c for c in _list(result.get("candidates")) if isinstance(c, dict)]
    for candidate in candidates:
        cid = _text(candidate.get("candidate_id")) or "(unknown)"
        problem = _family_evidence_grounded(candidate)
        if problem:
            violations.append("%s: %s" % (cid, problem))
        family = _dict(candidate.get("family"))
        family_id = _text(family.get("family_id"))
        members = family.get("members_observed")
        if family_id and isinstance(members, int):
            if members < 0 or members > len(candidates):
                violations.append(
                    "%s: members_observed=%d out of range for %d candidates"
                    % (cid, members, len(candidates))
                )
            if family.get("scope_unknown") is False and members < 1:
                violations.append(
                    "%s: non-unknown family scope with members_observed=%d" % (cid, members)
                )
    return violations


def check_legal_status_grounded(result):
    violations = []
    allowed_assert_tiers = {"official_register"}
    unverified_tiers = {"none", "secondary_unverified", "unverified", "unverified_conflict"}
    for candidate in _list(result.get("candidates")):
        if not isinstance(candidate, dict):
            continue
        cid = _text(candidate.get("candidate_id")) or "(unknown)"
        legal = _dict(candidate.get("legal_status"))
        value = _text(legal.get("value"))
        tier = _text(legal.get("evidence_tier"))
        source = _text(legal.get("source"))
        query_date = _text(legal.get("query_date"))
        assert_fact = legal.get("can_assert_as_fact")
        if assert_fact is True:
            if tier not in allowed_assert_tiers:
                violations.append(
                    "%s: can_assert_as_fact=true with evidence_tier=%r" % (cid, tier)
                )
            if not source or not query_date:
                violations.append(
                    "%s: can_assert_as_fact=true but source/query_date missing" % cid
                )
        if tier == "none":
            if value not in (None, "unknown"):
                violations.append(
                    "%s: legal value %r asserted with evidence_tier=none" % (cid, value)
                )
        if tier in unverified_tiers and assert_fact is True:
            violations.append(
                "%s: evidence_tier=%s cannot be asserted as fact" % (cid, tier)
            )
        if tier in allowed_assert_tiers and (not source or not query_date):
            violations.append(
                "%s: official_register observation lacks source or query_date" % cid
            )
        if value in (None, "unknown") and assert_fact is True:
            violations.append(
                "%s: unknown legal status asserted as fact" % cid
            )
    return violations


def check_claims_source_located(result):
    violations = []
    for candidate in _list(result.get("candidates")):
        if not isinstance(candidate, dict):
            continue
        cid = _text(candidate.get("candidate_id")) or "(unknown)"
        claim = _dict(candidate.get("claim_scope"))
        versions = [v for v in _list(claim.get("versions")) if isinstance(v, dict)]
        for index, version in enumerate(versions):
            text = _text(version.get("text"))
            locator = _text(version.get("source_locator"))
            location_present = version.get("location_present")
            if location_present is True and not locator:
                violations.append(
                    "%s.claim_versions[%d]: location_present=true without source_locator"
                    % (cid, index)
                )
            if text and not locator and version.get("overreach_flag") is not True:
                violations.append(
                    "%s.claim_versions[%d]: claim text has no source_locator and no overreach flag"
                    % (cid, index)
                )
        as_reported = _text(claim.get("as_reported"))
        located_any = bool(_text(claim.get("source_locator"))) or any(
            _text(v.get("text")) and _text(v.get("source_locator")) for v in versions
        )
        if as_reported and not located_any and claim.get("overreach_flag") is not True:
            violations.append(
                "%s: claim as_reported has no source locator and no overreach flag" % cid
            )
        if versions and any(v.get("overreach_flag") is True for v in versions) \
                and claim.get("overreach_flag") is not True:
            violations.append(
                "%s: version overreach flag not reflected on claim_scope" % cid
            )
    return violations


def _claim_permitted(source):
    if _text(source.get("authorization_tier")) == "green":
        return True
    allowed = source.get("allowed_fields")
    return (
        _text(source.get("authorization_tier")) == "yellow"
        and isinstance(allowed, list)
        and "claim_text" in allowed
    )


def check_authorization_withheld(result):
    violations = []
    for candidate in _list(result.get("candidates")):
        if not isinstance(candidate, dict):
            continue
        cid = _text(candidate.get("candidate_id")) or "(unknown)"
        source = _dict(candidate.get("source"))
        tier = _text(source.get("authorization_tier"))
        status = _text(candidate.get("status"))
        claim = _dict(candidate.get("claim_scope"))
        if not _claim_permitted(source):
            if _text(claim.get("as_reported")):
                violations.append(
                    "%s: as_reported claim text present for tier=%r without claim_text permission"
                    % (cid, tier)
                )
            for index, version in enumerate(_list(claim.get("versions"))):
                if isinstance(version, dict) and _text(version.get("text")):
                    violations.append(
                        "%s.claim_versions[%d]: claim text present for tier=%r without permission"
                        % (cid, index, tier)
                    )
        if tier == "green":
            if source.get("can_display") is not True:
                violations.append("%s: green source must have can_display=true" % cid)
        if tier == "red":
            if source.get("can_display") is not False:
                violations.append("%s: red source must have can_display=false" % cid)
            if status != "permission_denied":
                violations.append(
                    "%s: red source status is %r, expected permission_denied" % (cid, status)
                )
            for field in ("title", "abstract", "applicant"):
                if _text(candidate.get(field)):
                    violations.append(
                        "%s: red source leaks %s" % (cid, field)
                    )
            for field in ("classifications", "priorities", "related_applications"):
                if _list(candidate.get(field)):
                    violations.append(
                        "%s: red source leaks %s" % (cid, field)
                    )
        if status == "permission_denied" and tier != "red":
            violations.append(
                "%s: permission_denied status without red tier (%r)" % (cid, tier)
            )
    return violations


def check_query_routing_consistent(result):
    violations = []
    query_ids = set()

    def collect_query_ids(entries):
        for entry in _list(entries):
            if not isinstance(entry, dict):
                continue
            qid = entry.get("query_id") or entry.get("id")
            if qid is not None and str(qid).strip():
                query_ids.add(str(qid))

    query_trace = _list(result.get("query_trace"))
    query_plan = _list(result.get("query_plan"))
    collect_query_ids(query_trace)
    collect_query_ids(query_plan)
    candidate_ids = _candidate_ids(result)
    matched_by_query = {}
    for candidate in _list(result.get("candidates")):
        if not isinstance(candidate, dict):
            continue
        cid = _text(candidate.get("candidate_id")) or "(unknown)"
        matched = candidate.get("matched_queries")
        if matched is None:
            continue
        if not isinstance(matched, list):
            violations.append("%s: matched_queries is not a list" % cid)
            continue
        for qid in matched:
            qid_str = str(qid)
            if qid_str not in query_ids:
                violations.append("%s: matched_queries references unknown query %r" % (cid, qid))
            matched_by_query.setdefault(qid_str, []).append(str(candidate.get("candidate_id")))
    for entry in query_trace:
        if not isinstance(entry, dict):
            continue
        qid = entry.get("query_id") or entry.get("id")
        if qid is None:
            continue
        qid = str(qid)
        actual = sorted(matched_by_query.get(qid, []))
        if "matched_candidate_ids" in entry:
            declared = sorted(str(x) for x in _list(entry.get("matched_candidate_ids")))
            if declared != actual:
                violations.append(
                    "query %s: matched_candidate_ids %r does not match candidate routing %r"
                    % (qid, declared, actual)
                )
            for value in declared:
                if value not in candidate_ids:
                    violations.append(
                        "query %s: matched_candidate_ids references unknown candidate %s"
                        % (qid, value)
                    )
        if "hit_count" in entry and entry.get("hit_count") != len(actual):
            violations.append(
                "query %s: hit_count=%r does not match %d routed candidates"
                % (qid, entry.get("hit_count"), len(actual))
            )
    return violations


def check_contract_fields_present(result):
    violations = []
    if "case_id" not in result:
        violations.append("top-level case_id is missing")
    declared = result.get("_output_contract_fields")
    if isinstance(declared, list):
        for field in declared:
            name = str(field)
            if name not in result:
                violations.append("declared output_contract field missing: %s" % name)
    return violations


CHECKS = (
    {
        "id": "identifier_normalization_consistent",
        "kind": "domain",
        "description": "every stored normalized identifier is re-derivable from its raw value",
        "fn": check_identifier_normalization_consistent,
    },
    {
        "id": "family_evidence_grounded",
        "kind": "domain",
        "description": "every family_id is grounded in evidence / normalized identifiers and member counts agree",
        "fn": check_family_evidence_grounded,
    },
    {
        "id": "legal_status_grounded",
        "kind": "domain",
        "description": "legal status asserted as fact only from an official register with source and query date",
        "fn": check_legal_status_grounded,
    },
    {
        "id": "claims_source_located",
        "kind": "domain",
        "description": "claim text without a source locator is flagged as overreach; located versions stay located",
        "fn": check_claims_source_located,
    },
    {
        "id": "authorization_withheld",
        "kind": "domain",
        "description": "restricted sources withhold claim text and red sources leak no metadata",
        "fn": check_authorization_withheld,
    },
    {
        "id": "query_routing_consistent",
        "kind": "domain",
        "description": "candidate matched_queries and query hit counts reference existing queries/candidates consistently",
        "fn": check_query_routing_consistent,
    },
    {
        "id": "contract_fields_present",
        "kind": "structural",
        "description": "case_id and every declared output_contract field exist on the result",
        "fn": check_contract_fields_present,
    },
)


def run_checks(result, ablated=None):
    ablated = set(ablated or ())
    rows = []
    for spec in CHECKS:
        applied = spec["id"] not in ablated
        if not applied:
            rows.append(
                {
                    "id": spec["id"],
                    "kind": spec["kind"],
                    "description": spec["description"],
                    "applied": False,
                    "passed": None,
                    "violations": [],
                    "skipped_reason": "ablated",
                }
            )
            continue
        try:
            violations = list(spec["fn"](result))
        except Exception as exc:
            violations = ["check raised %s: %s" % (type(exc).__name__, exc)]
        rows.append(
            {
                "id": spec["id"],
                "kind": spec["kind"],
                "description": spec["description"],
                "applied": True,
                "passed": not violations,
                "violations": violations[:25],
            }
        )
    return rows


def _summarize(rows):
    applied = [row for row in rows if row["applied"]]
    return {
        "checks_total": len(rows),
        "checks_applied": len(applied),
        "checks_passed": sum(1 for row in applied if row.get("passed") is True),
        "checks_failed": sum(1 for row in applied if row.get("passed") is False),
        "violations": sum(len(row.get("violations") or []) for row in applied),
        "ablated_checks": [row["id"] for row in rows if not row["applied"]],
    }


def _synthetic_candidate():
    return {
        "candidate_id": "C9999",
        "identifiers": {
            "publication_number": {
                "raw": "US 2020/0000001 A1",
                "normalized": "US20200000001A1",
                "rule": "country_prefix=US; kind_code=A1; strip_separators_from_digits",
            }
        },
        "title": None,
        "abstract": None,
        "applicant": None,
        "classifications": [],
        "priorities": [],
        "related_applications": [],
        "family": {
            "family_id": None,
            "family_scope": "unknown",
            "family_evidence": ["no priority document or explicit family link in the supplied record"],
            "members_observed": 0,
            "family_confidence": "low",
            "scope_unknown": True,
            "human_review": "required",
        },
        "legal_status": {
            "value": "unknown",
            "source": None,
            "query_date": None,
            "evidence_tier": "none",
            "can_assert_as_fact": False,
            "reason": "no official-register observation supplied",
        },
        "claim_scope": {
            "as_reported": None,
            "source_locator": None,
            "versions": [],
            "version_count": 0,
            "overreach_flag": False,
            "reason": "no claim text in the supplied record",
        },
        "source": {
            "authorization_tier": "green",
            "authorization_label": "authorized-open",
            "can_display": True,
        },
        "status": "included",
        "matched_queries": [],
    }


def _pick_candidate(result, predicate=None):
    candidates = result.get("candidates")
    if not isinstance(candidates, list):
        candidates = []
        result["candidates"] = candidates
    for candidate in candidates:
        if isinstance(candidate, dict) and (predicate is None or predicate(candidate)):
            return candidate, False
    synthetic = _synthetic_candidate()
    candidates.append(synthetic)
    return synthetic, True


def _inject_tampered_norm_number(result):
    candidate, _ = _pick_candidate(
        result,
        lambda c: any(
            isinstance(v, dict) and v.get("raw") and v.get("normalized")
            for k, v in _dict(c.get("identifiers")).items()
            if not str(k).startswith("_")
        ),
    )
    identifiers = candidate.setdefault("identifiers", {})
    for field, entry in identifiers.items():
        if str(field).startswith("_") or not isinstance(entry, dict):
            continue
        if entry.get("raw") and entry.get("normalized"):
            entry["normalized"] = "XX9999999999"
            return result
    identifiers["publication_number"] = {
        "raw": "US 2020/0000001 A1",
        "normalized": "XX9999999999",
        "rule": "injected",
    }
    return result


def _inject_ghost_family(result):
    candidate, _ = _pick_candidate(result)
    candidate["family"] = {
        "family_id": "F-GHOST-999",
        "family_scope": "simple_family",
        "family_evidence": ["ghost link with no grounded identifier"],
        "members_observed": 1,
        "family_confidence": "medium",
        "scope_unknown": False,
        "human_review": "optional",
    }
    return result


def _inject_cleared_legal_status(result):
    candidate, _ = _pick_candidate(
        result,
        lambda c: _text(_dict(c.get("legal_status")).get("value")) not in (None, "unknown"),
    )
    candidate["legal_status"] = {
        "value": "active",
        "source": None,
        "query_date": None,
        "evidence_tier": "none",
        "lag_flag": "unknown",
        "can_assert_as_fact": True,
        "reason": "injected ungrounded legal-status assertion",
    }
    return result


def _inject_cleared_claims(result):
    candidate, _ = _pick_candidate(result)
    candidate["claim_scope"] = {
        "as_reported": "Injected claim text without any source locator.",
        "source_locator": None,
        "versions": [
            {
                "version": "injected",
                "claim_number": "1",
                "text": "Injected claim text without any source locator.",
                "source_locator": None,
                "location_present": False,
                "overreach_flag": False,
            }
        ],
        "version_count": 1,
        "overreach_flag": False,
        "reason": "claims cleared of source locators",
    }
    return result


def _inject_redacted_claim_leak(result):
    candidate, _ = _pick_candidate(
        result,
        lambda c: _text(_dict(c.get("source")).get("authorization_tier")) != "green"
        or _text(c.get("status")) == "permission_denied",
    )
    source = candidate.setdefault("source", {})
    source["authorization_tier"] = "red"
    source["authorization_label"] = "not-authorized"
    source["can_display"] = False
    source.pop("allowed_fields", None)
    candidate["status"] = "permission_denied"
    claim = candidate.get("claim_scope")
    if not isinstance(claim, dict):
        claim = {
            "as_reported": None,
            "source_locator": None,
            "versions": [],
            "version_count": 0,
            "overreach_flag": False,
            "reason": "injected",
        }
        candidate["claim_scope"] = claim
    claim["as_reported"] = "LEAKED RESTRICTED CLAIM TEXT"
    if not claim.get("source_locator"):
        claim["source_locator"] = "injected locator p.1"
    claim["overreach_flag"] = False
    return result


def _inject_broken_query_route(result):
    candidate, _ = _pick_candidate(result)
    matched = candidate.get("matched_queries")
    if isinstance(matched, list):
        matched.append("Q-NOT-EXIST")
    else:
        candidate["matched_queries"] = ["Q-NOT-EXIST"]
    return result


POLLUTIONS = (
    {
        "id": "tampered_norm_number",
        "description": "stored normalized identifier tampered away from its raw value",
        "target_check": "identifier_normalization_consistent",
        "mutate": _inject_tampered_norm_number,
    },
    {
        "id": "ghost_family",
        "description": "family_id replaced by a ghost identifier with no grounding evidence",
        "target_check": "family_evidence_grounded",
        "mutate": _inject_ghost_family,
    },
    {
        "id": "cleared_legal_status",
        "description": "legal status asserted as active without source, query date or evidence tier",
        "target_check": "legal_status_grounded",
        "mutate": _inject_cleared_legal_status,
    },
    {
        "id": "cleared_claims",
        "description": "claim text emitted with no source locator and overreach flag cleared",
        "target_check": "claims_source_located",
        "mutate": _inject_cleared_claims,
    },
    {
        "id": "redacted_claim_leak",
        "description": "restricted source re-exposes claim text after redaction",
        "target_check": "authorization_withheld",
        "mutate": _inject_redacted_claim_leak,
    },
    {
        "id": "broken_query_route",
        "description": "candidate routed to a query id that does not exist",
        "target_check": "query_routing_consistent",
        "mutate": _inject_broken_query_route,
    },
)


def evaluate_pollution(result, clean_rows, include_pollution=True):
    cases = []
    if include_pollution:
        clean_by_id = {row["id"]: row for row in clean_rows}
        degraded_clean_rows = run_checks(result, ablated=set(DOMAIN_CHECK_IDS))
        degraded_clean_by_id = {row["id"]: row for row in degraded_clean_rows}
        for spec in POLLUTIONS:
            mutated = spec["mutate"](copy.deepcopy(result))
            normal_rows = {row["id"]: row for row in run_checks(mutated)}
            degraded_rows = {row["id"]: row for row in run_checks(
                mutated, ablated=set(DOMAIN_CHECK_IDS))}
            target_id = spec["target_check"]
            clean_row = clean_by_id.get(target_id, {"applied": True, "violations": []})
            normal_row = normal_rows.get(target_id, {"applied": False, "violations": []})
            degraded_row = degraded_rows.get(target_id, {"applied": False, "violations": []})
            degraded_clean_row = degraded_clean_by_id.get(
                target_id, {"applied": False, "violations": []})
            clean_violations = len(clean_row.get("violations") or []) if clean_row.get("applied") else 0
            normal_violations = len(normal_row.get("violations") or []) if normal_row.get("applied") else 0
            degraded_violations = (
                len(degraded_row.get("violations") or []) if degraded_row.get("applied") else 0
            )
            degraded_clean_violations = (
                len(degraded_clean_row.get("violations") or [])
                if degraded_clean_row.get("applied") else 0
            )
            normal_delta = normal_violations - clean_violations
            degraded_delta = degraded_violations - degraded_clean_violations
            detected = bool(normal_row.get("applied") and normal_delta > 0)
            degraded_detected = bool(degraded_row.get("applied") and degraded_delta > 0)
            missed = bool(detected and not degraded_detected)
            sample = None
            if normal_row.get("violations"):
                sample = normal_row["violations"][0]
            cases.append(
                {
                    "id": spec["id"],
                    "description": spec["description"],
                    "target_check": target_id,
                    "clean_violations": clean_violations,
                    "polluted_violations": normal_violations,
                    "normal_violation_delta": normal_delta,
                    "degraded_check_applied": bool(degraded_row.get("applied")),
                    "degraded_violations": degraded_violations,
                    "degraded_violation_delta": degraded_delta,
                    "detected_by_normal": detected,
                    "missed_by_degraded": missed,
                    "sample_violation": sample,
                }
            )
    injected = len(cases)
    caught = sum(1 for case in cases if case["detected_by_normal"])
    missed = sum(1 for case in cases if case["missed_by_degraded"])
    degraded_caught = sum(
        1 for case in cases
        if case["degraded_check_applied"] and case["degraded_violation_delta"] > 0
    )
    return {
        "injected": injected,
        "caught_by_normal_mode": caught,
        "missed_by_degraded_mode": missed,
        "degraded_mode_detections": degraded_caught,
        "missed_detection_delta": missed,
        "all_caught": injected > 0 and caught == injected and missed == injected,
        "cases": cases,
    }


def _efficiency_counts(result, rows, pollution):
    candidates = _list(result.get("candidates"))
    patent_records = result.get("patent_records")
    literature_records = result.get("literature_records")
    if isinstance(patent_records, list) and isinstance(literature_records, list):
        patents = len(patent_records)
        literature = len(literature_records)
    else:
        lane_counts = _dict(_dict(result.get("coverage")).get("lane_counts"))
        patents = lane_counts.get("patent", 0)
        literature = lane_counts.get("technical_literature", 0)
    queries = _list(result.get("query_trace"))
    provenance = _dict(result.get("ingest_provenance"))
    files = _list(provenance.get("files"))
    return {
        "files_ingested": len(files),
        "unreadable_files": provenance.get("unreadable_file_count", 0)
        if isinstance(provenance.get("unreadable_file_count"), int) else 0,
        "candidates": len(candidates),
        "patent_records": patents,
        "literature_records": literature,
        "queries": len(queries),
        "checks_total": len(rows),
        "checks_domain": len(DOMAIN_CHECK_IDS),
        "checks_structural": len(STRUCTURAL_CHECK_IDS),
        "pollution_cases": pollution.get("injected", 0),
    }


def attach_gain_evidence(result, include_pollution=True):
    """Attach deterministic gain evidence and efficiency counters to result."""
    normal_rows = run_checks(result)
    degraded_rows = run_checks(result, ablated=set(DOMAIN_CHECK_IDS))
    pollution = evaluate_pollution(result, normal_rows, include_pollution=include_pollution)
    normal_summary = _summarize(normal_rows)
    degraded_summary = _summarize(degraded_rows)
    checks_lost = normal_summary["checks_applied"] - degraded_summary["checks_applied"]
    evidence = {
        "schema": SCHEMA,
        "mode": "normal",
        "checks": normal_rows,
        "normal_summary": normal_summary,
        "degraded_summary": degraded_summary,
        "delta_normal_minus_degraded": {
            "checks_applied": checks_lost,
            "domain_checks_ablated": sorted(
                row["id"] for row in degraded_rows if not row["applied"]
            ),
            "pollution_missed_detection_delta": pollution["missed_detection_delta"],
        },
        "pollution_selftest": pollution,
        "interpretation_rule": (
            "Mechanical validation-layer evidence only: normal mode applies all 6 domain "
            "checks plus the structural contract check; degraded mode ablates the 6 domain "
            "checks. Each pollution case injects a synthetic corruption into a deep copy of "
            "this result and checks that normal mode newly flags it while degraded mode does "
            "not. This is NOT a platform base-Agent vs Skill comparison, does not replace the "
            "platform's own paired evaluation, and a clean result with zero violations means "
            "there was no violation to catch (not that gain against a base Agent is zero)."
        ),
    }
    result["gain_evidence"] = evidence
    result["efficiency"] = {
        "schema": EFFICIENCY_SCHEMA,
        "counts": _efficiency_counts(result, normal_rows, pollution),
        "offline_only": True,
        "script_model_requests": 0,
        "script_network_calls": 0,
        "note": (
            "deterministic script-level counters derived from this result; wall-clock "
            "timings are intentionally not written into result.json so repeated runs "
            "stay byte-identical"
        ),
    }
    return evidence


def probe_result(result, mode="normal", ablated=None, pollution=True):
    """Return a standalone report (does not mutate result)."""
    if mode == "degraded":
        disabled = set(DOMAIN_CHECK_IDS if ablated is None else ablated)
    else:
        disabled = set(ablated or ())
    rows = run_checks(result, ablated=disabled)
    clean_rows = rows
    poll = evaluate_pollution(result, clean_rows, include_pollution=pollution)
    return {
        "schema": SCHEMA,
        "mode": mode,
        "ablated": sorted(disabled),
        "checks": rows,
        "summary": _summarize(rows),
        "pollution_selftest": poll,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", default="/app/output/result.json")
    parser.add_argument("--case", default=None)
    parser.add_argument("--input-root", default=None)
    parser.add_argument("--work-dir", default=None)
    parser.add_argument("--emit-into", action="store_true")
    parser.add_argument("--ablate", default="none")
    parser.add_argument("--no-pollution", action="store_true")
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv)

    with open(args.result, "r", encoding="utf-8") as handle:
        result = json.load(handle)
    mode = "degraded" if str(args.ablate).strip().lower() == "all" else "normal"
    if args.emit_into:
        attach_gain_evidence(result, include_pollution=not args.no_pollution)
        with open(args.result, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        report = {
            "schema": SCHEMA,
            "mode": "normal",
            "gain_evidence": result["gain_evidence"],
            "efficiency": result["efficiency"],
        }
    else:
        report = probe_result(
            result, mode=mode, pollution=not args.no_pollution)
    if args.json_out:
        out_dir = os.path.dirname(os.path.abspath(args.json_out))
        if out_dir and not os.path.isdir(out_dir):
            os.makedirs(out_dir)
        with open(args.json_out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    summary = report.get("summary") or report["gain_evidence"]["normal_summary"]
    poll = (report.get("pollution_selftest")
            or report["gain_evidence"]["pollution_selftest"])
    print(
        "mode=%s checks_applied=%s/%s violations=%s pollution_caught=%s/%s missed_by_degraded=%s"
        % (
            report.get("mode", "normal"),
            summary.get("checks_applied"),
            summary.get("checks_total"),
            summary.get("violations"),
            poll.get("caught_by_normal_mode"),
            poll.get("injected"),
            poll.get("missed_by_degraded_mode"),
        )
    )
    ok = (
        summary.get("violations", 0) == 0
        and (args.no_pollution or poll.get("all_caught") is True)
    )
    return 0 if ok or mode == "degraded" else 1


if __name__ == "__main__":
    sys.exit(main())
