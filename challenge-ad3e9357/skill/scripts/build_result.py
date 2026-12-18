#!/usr/bin/env python3
"""Build the structured, traceable result for one case (H3 evidence matrix).

Never fabricates a record, identifier, family relation, legal status, relevance
score or claim scope. Missing evidence becomes an explicit ``null`` plus an
uncertainty entry; unauthorized sources become ``permission_denied`` rows and
are never fetched or displayed.

CLI:
  python3 scripts/build_result.py --input /input/case.json \
      --output /app/output/result.json [--measured-at ISO8601]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys

from common import (
    AUTHORIZATION_TIERS,
    SCHEMA_VERSION,
    classify_source,
    discover_case_id,
    discover_output_contract,
    discover_records,
    dump_json,
    evaluate_legal_status,
    extract_identifiers,
    load_json,
    normalize_identifier,
)
from build_query import annotate_query_entries, route_candidates  # noqa: E402
from resolve_family import resolve

# Output-contract field -> value produced by this Skill.
CONTRACT_MAP = {
    "case_id": "case_id",
    "candidates": "candidates",
    "candidate_set": "candidates",
    "results": "candidates",
    "documents": "candidates",
    "evidence": "evidence",
    "evidence_records": "evidence",
    "query_trace": "query_trace",
    "queries": "query_trace",
    "status": "status",
    "uncertainty": "uncertainty",
    "limits": "limits",
    "change_log": "change_log",
    "sources": "source_authorization",
    "source_authorization": "source_authorization",
    "family": "family_diagnostics",
    "families": "family_diagnostics",
    "risk_summary": "risk_summary",
    "risk": "risk_summary",
    "citation_relations": "citation_diagnostics",
    "citation_diagnostics": "citation_diagnostics",
    "ingest_provenance": "ingest_provenance",
}


def _text(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_list(value):
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _looks_like_query(record):
    keys = ("query", "query_string", "search_query", "query_terms", "keywords")
    return any(record.get(k) for k in keys) if isinstance(record, dict) else False


def _query_from_record(record, index):
    if not isinstance(record, dict):
        return None
    string = None
    for key in ("query_string", "search_query", "query", "query_terms"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            string = value.strip()
            break
        if isinstance(value, list) and value:
            string = " ".join(str(v) for v in value)
            break
        if isinstance(value, dict):
            nested = value
            string = nested.get("string") or nested.get("query_string")
            fields = nested.get("fields") or nested.get("query_fields")
            filters = nested.get("filters") or nested.get("query_filters")
            if string or fields or filters:
                return {
                    "query_id": _text(nested.get("query_id")) or "Q%03d" % (index + 1),
                    "string": _text(string),
                    "fields": _as_list(fields),
                    "filters": filters if isinstance(filters, dict) else ({"raw": filters} if filters else None),
                    "sort": _text(nested.get("sort") or nested.get("ranking")),
                    "requires_login": nested.get("requires_login"),
                    "paywalled": nested.get("paywalled"),
                    "open_access": nested.get("open_access"),
                }
    fields = record.get("query_fields") or record.get("fields")
    filters = record.get("filters") or record.get("query_filters")
    if string is None and not fields and not filters:
        return None
    return {
        "query_id": _text(record.get("query_id")) or "Q%03d" % (index + 1),
        "string": string,
        "fields": _as_list(fields),
        "filters": filters if isinstance(filters, dict) else ({"raw": filters} if filters else None),
        "sort": _text(record.get("sort") or record.get("ranking")),
        "date": _text(record.get("query_date") or record.get("searched_at")),
        "source": _text(record.get("source_library") or record.get("library")),
    }


def _document_lane(record):
    """Return an explicit patent/technical-literature lane without guessing."""
    if not isinstance(record, dict):
        return {"value": "unknown", "basis": "record is not an object"}
    raw = record.get("document_type") or record.get("literature_type") or record.get("lane") or record.get("type")
    if isinstance(raw, str):
        value = raw.strip().lower().replace("-", "_").replace(" ", "_")
        if value in ("patent", "patent_document", "patent_literature"):
            return {"value": "patent", "basis": "explicit document type"}
        if value in ("paper", "article", "technical_literature", "non_patent_literature", "npl"):
            return {"value": "technical_literature", "basis": "explicit document type"}
    if record.get("doi") or record.get("venue"):
        return {"value": "technical_literature", "basis": "doi/venue metadata"}
    if any(record.get(k) for k in ("publication_number", "application_number", "grant_number", "priority_number")):
        return {"value": "patent", "basis": "patent identifier metadata"}
    return {"value": "unknown", "basis": "no explicit lane metadata"}

def _claim_versions(record, fallback_locator=None):
    """Normalize every claim shape into one list of located claim-version entries.

    Handles the frozen "source-located claim versions" shape (``claim_versions``
    as a list of entries or a mapping keyed by version), a list-of-dicts
    ``claims``, and the legacy single-text fields (``claim_text`` / ``claims`` /
    ``claim_1`` / ``independent_claim``). Each entry keeps its own version,
    claim number, text and source locator; a version is never collapsed into
    another and a claim text without a locator is flagged overreach.
    """
    versions = []
    seen = set()

    def add(version, claim_number, text, locator):
        if not isinstance(text, str) or not text.strip():
            return
        text = text.strip()
        key = (str(version), str(claim_number), text[:80], str(locator))
        if key in seen:
            return
        seen.add(key)
        has_loc = bool(locator)
        versions.append({
            "version": version,
            "claim_number": claim_number,
            "text": text,
            "source_locator": locator,
            "location_present": has_loc,
            "overreach_flag": not has_loc,
        })

    def entry_fields(entry, default_version=None):
        version = _text(entry.get("version") or entry.get("claim_version")
                        or entry.get("set") or entry.get("stage")) or default_version
        claim_number = _text(entry.get("claim_number") or entry.get("claim_no")
                             or entry.get("number") or entry.get("claim"))
        text = _text(entry.get("text") or entry.get("claim_text") or entry.get("body"))
        if not text and isinstance(entry.get("claims"), list):
            text = "\n".join(str(x) for x in entry["claims"] if str(x).strip())
        locator = _text(entry.get("locator") or entry.get("source_locator")
                        or entry.get("source_location") or entry.get("location")
                        or entry.get("page_line") or entry.get("paragraph"))
        if not locator and isinstance(entry.get("source"), str):
            locator = _text(entry["source"])
        return version, claim_number, text, locator

    cv = record.get("claim_versions") or record.get("claimVersions") \
        or record.get("claims_versions")
    if isinstance(cv, list) and cv:
        for entry in cv:
            if isinstance(entry, str):
                add(None, None, entry, None)
            elif isinstance(entry, dict):
                add(*entry_fields(entry))
    elif isinstance(cv, dict) and cv:
        for version, entry in cv.items():
            if isinstance(entry, str):
                add(version, None, entry, None)
            elif isinstance(entry, dict):
                add(*entry_fields(entry, default_version=version))
            elif isinstance(entry, list):
                text = "\n\n".join(str(x) for x in entry)
                add(version, None, text, None)

    # A list-of-dict ``claims`` (each dict one claim with number/text/locator) is
    # a versionless located-claims shape; keep it instead of piling into one blob.
    if not versions and isinstance(record.get("claims"), list) \
            and all(isinstance(x, dict) for x in record["claims"]):
        for entry in record["claims"]:
            add(*entry_fields(entry))

    # Legacy single-text fallback (backward-compatible with H37..H39).
    if not versions:
        claim = None
        for key in ("claim_text", "claims", "claim_1", "independent_claim"):
            value = record.get(key)
            if isinstance(value, str) and value.strip():
                claim = value.strip()
                break
            if isinstance(value, list) and value:
                claim = "\n\n".join(str(v) for v in value)
                break
        if claim:
            loc = _text(record.get("claim_locator") or record.get("claim_source_locator")) \
                or fallback_locator
            add(None, None, claim, loc)

    return versions


def _claim_scope(record, source, locator):
    if not isinstance(record, dict):
        return {
            "as_reported": None,
            "source_locator": None,
            "versions": [],
            "version_count": 0,
            "overreach_flag": False,
            "reason": "no claim material supplied",
        }
    versions = _claim_versions(record, fallback_locator=locator)
    if not versions:
        return {
            "as_reported": None,
            "source_locator": None,
            "versions": [],
            "version_count": 0,
            "overreach_flag": False,
            "reason": "no claim text in the supplied record",
        }
    joined = "\n\n".join(v["text"] for v in versions if v.get("text"))
    first_locator = next((v["source_locator"] for v in versions if v.get("source_locator")), None)
    without_location = [v for v in versions if v.get("text") and not v.get("source_locator")]
    overreach = any(v["overreach_flag"] for v in versions)
    distinct = sorted({(v["version"] or "(none)") for v in versions if v.get("text")})
    return {
        "as_reported": joined[:4000] if joined else None,
        "source_locator": first_locator,
        "versions": versions,
        "version_count": len(distinct),
        "distinct_versions": distinct,
        "without_location_count": len(without_location),
        "overreach_flag": overreach,
        "reason": (
            "claim versions retained with their source locators; no scope interpretation is made"
            if not overreach
            else "%d claim text entry(ies) lack a source locator; flagged as potential overreach"
            % len(without_location)
        ),
    }


def _relevance(record, index):
    if not isinstance(record, dict):
        return {
            "rationale": None,
            "matched_terms": [],
            "classification": [],
            "screening_basis": "no record evidence supplied",
        }
    rationale = _text(
        record.get("relevance")
        or record.get("relevance_rationale")
        or record.get("why_relevant")
    )
    matched = _as_list(record.get("matched_terms") or record.get("matched_keywords"))
    classification = _as_list(record.get("ipc") or record.get("cpc") or record.get("classification"))
    if rationale is None and (matched or classification):
        rationale = "case-supplied match on %s" % (
            ", ".join([str(m) for m in matched] + [str(c) for c in classification])
        )
    citation_context = _text(record.get("citation_context") or record.get("citation_sentence") or record.get("cited_for"))
    citation_context_status = "present" if citation_context else "missing"
    return {
        "rationale": rationale,
        "matched_terms": matched,
        "classification": classification,
        "citation_context": citation_context,
        "citation_context_status": citation_context_status,
        "screening_basis": (
            "observable case evidence only; no generated similarity score"
            if (matched or classification or rationale)
            else "no relevance evidence supplied"
        ),
    }


def _risk_assessment(status, source, identifiers, family, legal, relevance, claim):
    """Deterministic, evidence-derived review-priority grade for one candidate.

    The grade never decides relevance or replaces human judgment; it only
    surfaces, in a stable order, which checks a reviewer should perform first.
    """
    factors = []

    def add(code, severity, detail):
        factors.append({"code": code, "severity": severity, "detail": detail})

    if status == "permission_denied":
        add("source_permission_denied", "high",
            "record comes from a source without display authorization; not fetched or displayed")
    if claim.get("overreach_flag"):
        add("claim_without_locator", "high",
            "claim text lacks a source locator; flag as potential scope overreach before reliance")
    has_identifier = any(
        isinstance(identifiers.get(field), dict)
        for field in ("publication_number", "application_number", "grant_number", "priority_number")
    )
    if not has_identifier:
        add("no_identifier", "high",
            "no publication/application/grant/priority identifier found in the supplied record")
    if legal.get("value") == "conflict":
        add("legal_status_conflict", "high",
            "supplied legal-status observations conflict; resolve against the official register")
    elif legal.get("evidence_tier") == "secondary_unverified":
        add("legal_status_secondary_only", "medium",
            "legal status comes from a secondary source and is not assertable as fact")
    elif legal.get("value") == "unknown":
        add("legal_status_not_confirmed", "low",
            "official legal status is not confirmed in the supplied evidence")
    tier = source.get("authorization_tier")
    if tier == "unknown":
        add("source_authorization_unknown", "medium",
            "source authorization is unknown; fail-closed review required")
    elif tier == "yellow":
        add("source_field_scope_limited", "medium",
            "source is restricted; only explicitly licensed fields may be displayed")
    elif tier == "red":
        add("source_authorization_denied", "high", source.get("tier_reason") or "source not authorized")
    if family.get("scope_unknown"):
        add("family_scope_unknown", "medium",
            "family membership is not resolved beyond observed links; verify on official register")
    for field, norm in identifiers.items():
        if field == "_alias_sources" or not isinstance(norm, dict):
            continue
        if norm.get("flags"):
            add("identifier_flag_" + field, "medium",
                "%s flagged: %s" % (field, ", ".join(str(f) for f in norm["flags"])))
    if source.get("library") is None:
        add("source_library_missing", "medium", "source library not identified in the supplied record")
    if source.get("query_date") is None:
        add("query_date_missing", "medium", "query date missing; result cannot be time-anchored")
    if relevance.get("rationale") is None:
        add("relevance_rationale_missing", "medium", "no relevance rationale supplied")
    if (claim.get("version_count") or 0) > 1:
        add("multiple_claim_versions", "low",
            "multiple claim versions retained separately (%d versions)" % claim.get("version_count"))

    if any(f["severity"] == "high" for f in factors):
        grade = "high"
    elif any(f["severity"] == "medium" for f in factors):
        grade = "medium"
    else:
        grade = "low"

    actions = []
    seen_actions = set()

    def action(text):
        if text not in seen_actions:
            seen_actions.add(text)
            actions.append(text)

    code_set = {f["code"] for f in factors}
    if "source_permission_denied" in code_set or "source_authorization_denied" in code_set:
        action("do not fetch or display this source; confirm authorization before any use")
    if "claim_without_locator" in code_set:
        action("verify claim text against its original source locator before relying on claim scope")
    if "no_identifier" in code_set:
        action("read the original document to confirm publication/application/grant/priority numbers")
    if "legal_status_conflict" in code_set:
        action("resolve the conflicting legal-status observations against the official register")
    if "legal_status_secondary_only" in code_set or "legal_status_not_confirmed" in code_set:
        action("confirm current legal status on the official register (not asserted here)")
    if "source_authorization_unknown" in code_set:
        action("confirm source authorization basis before displaying fields")
    if "source_field_scope_limited" in code_set:
        action("check licensed field scope; restricted claim/citation text stays withheld unless permitted")
    if "family_scope_unknown" in code_set:
        action("verify family membership and equal-scope assumptions on the official register")
    if any(str(c).startswith("identifier_flag_") for c in code_set):
        action("verify identifier characters against the original facsimile/document (preserve OCR boundary flags)")
    if "source_library_missing" in code_set or "query_date_missing" in code_set:
        action("complete source library/version/query-date provenance before citing")
    if "relevance_rationale_missing" in code_set:
        action("record an observable relevance rationale before inclusion")
    return {
        "risk_grade": grade,
        "risk_factors": factors,
        "human_review_recommended": grade in ("high", "medium"),
        "review_actions": actions,
    }


_DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s\"'<>]+", re.IGNORECASE)
_CITATION_OUT_KEYS = (
    "references", "cited_references", "backward_citations", "citations",
    "citation_references",
)
_CITATION_IN_KEYS = (
    "cited_by", "forward_citations", "citing", "citing_documents",
    "citation_of_this",
)


def _citation_direction(key, entry):
    if isinstance(entry, dict):
        declared = _text(entry.get("direction") or entry.get("relation") or entry.get("type"))
        if declared:
            declared_l = declared.lower()
            if declared_l in ("cited_by", "cited-by", "forward", "forward_citation", "citing"):
                return "cited_by"
            if declared_l in ("cites", "cite", "backward", "backward_citation", "reference"):
                return "cites"
    return "cited_by" if key in _CITATION_IN_KEYS else "cites"


def _citation_target(entry):
    if isinstance(entry, str):
        raw = entry.strip()
        return {"raw": raw} if raw else None
    if isinstance(entry, dict):
        raw = _text(
            entry.get("publication_number") or entry.get("number") or entry.get("identifier")
            or entry.get("id") or entry.get("doi") or entry.get("target") or entry.get("locator")
            or entry.get("url")
        )
        if not raw:
            return None
        return {
            "raw": raw,
            "title": _text(entry.get("title")),
            "locator": _text(entry.get("locator") or entry.get("url")),
            "context": _text(entry.get("context") or entry.get("sentence") or entry.get("cited_for")
                             or entry.get("notes")),
            "declared_relation": _text(entry.get("document_type") or entry.get("lane")
                                       or entry.get("target_lane")),
        }
    return None


def _normalize_citation_target(raw):
    """Classify a citation target as patent number or DOI/technical literature."""
    text = str(raw).strip()
    doi_match = _DOI_RE.search(text)
    if doi_match:
        doi = doi_match.group(0).rstrip(".,;:]) ").lower()
        return doi, "technical_literature"
    if text.lower().startswith("https://doi.org/") or text.lower().startswith("http://doi.org/"):
        return text.rstrip("/").rsplit("/", 1)[-1].lower(), "technical_literature"
    if re.match(r"^\s*(?:WO|US|EP|JP|CN|KR|GB|DE|FR|CA|AU|IN|RU|BR|TW)\s*[0-9]", text, re.IGNORECASE):
        norm = normalize_identifier(text)
        if norm.get("normalized") and "unparseable_identifier" not in (norm.get("flags") or []):
            return norm["normalized"], "patent"
        return text, "patent"
    norm = normalize_identifier(text)
    if norm.get("normalized") and "unparseable_identifier" not in (norm.get("flags") or []):
        return norm["normalized"], "patent"
    return text.lower(), "unknown"


def _candidate_match_index(records, candidates):
    """Map normalized identifiers / DOIs to candidate ids for citation matching."""
    index = {}
    for record, candidate in zip(records, candidates):
        cid = candidate["candidate_id"]
        ids = candidate.get("identifiers") or {}
        for field, norm in ids.items():
            if field == "_alias_sources" or not isinstance(norm, dict):
                continue
            if norm.get("normalized"):
                index.setdefault(norm["normalized"], cid)
        if isinstance(record, dict):
            for key in ("doi", "locator", "url"):
                val = _text(record.get(key))
                if not val:
                    continue
                m = _DOI_RE.search(val)
                if m:
                    index.setdefault(m.group(0).rstrip(".,;:]) ").lower(), cid)
                index.setdefault(val.rstrip("/").lower(), cid)
    return index


def _citation_relations(record, match_index):
    """Extract citation relations explicitly reported by the supplied record.

    Only evidence already present in the record is surfaced; no external
    citation graph is queried and non-observed links are marked as such.
    """
    relations = []
    if not isinstance(record, dict):
        return relations
    for key in _CITATION_OUT_KEYS + _CITATION_IN_KEYS:
        value = record.get(key)
        if value is None:
            continue
        entries = value if isinstance(value, list) else [value]
        for entry in entries:
            target = _citation_target(entry)
            if not target:
                continue
            direction = _citation_direction(key, entry)
            norm, lane = _normalize_citation_target(target["raw"])
            matched = match_index.get(norm)
            relations.append({
                "relation": direction,
                "target_identifier": target["raw"],
                "target_normalized": norm,
                "target_lane": lane,
                "target_title": target.get("title"),
                "target_locator": target.get("locator"),
                "evidence_context": target.get("context"),
                "observed_in_supplied_corpus": bool(matched),
                "matched_candidate_id": matched,
                "source_field": key,
            })
    return relations


def _risk_summary(candidates):
    counts = {"high": 0, "medium": 0, "low": 0}
    by_grade = {"high": [], "medium": [], "low": []}
    for candidate in candidates:
        grade = candidate.get("risk_grade", "low")
        counts[grade] = counts.get(grade, 0) + 1
        by_grade.setdefault(grade, []).append(candidate["candidate_id"])
    return {
        "counts": counts,
        "by_grade": by_grade,
        "human_review_recommended": [
            c["candidate_id"] for c in candidates if c.get("human_review_recommended")
        ],
        "basis": "deterministic per-candidate review priority derived only from recorded evidence; grades flag review effort, not relevance or legal conclusions",
    }


def _citation_diagnostics(candidates):
    relation_count = 0
    by_relation = {"cites": 0, "cited_by": 0}
    candidates_with = []
    unresolved = []
    for candidate in candidates:
        relations = candidate.get("citation_relations") or []
        if relations:
            candidates_with.append(candidate["candidate_id"])
        for rel in relations:
            relation_count += 1
            by_relation[rel["relation"]] = by_relation.get(rel["relation"], 0) + 1
            if not rel.get("observed_in_supplied_corpus"):
                if rel["target_identifier"] not in unresolved:
                    unresolved.append(rel["target_identifier"])
    return {
        "relation_count": relation_count,
        "by_relation": by_relation,
        "candidates_with_relations": candidates_with,
        "unresolved_targets": unresolved,
        "note": "citation links reflect only relations explicitly reported by supplied records; no external citation graph was queried and forward/backward coverage is not exhaustive",
    }


def _ingest_provenance(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("_file_ingest"), dict):
        return None
    fi = payload["_file_ingest"]
    resources = fi.get("resources") if isinstance(fi.get("resources"), dict) else {}
    files = []
    for entry in fi.get("files") or []:
        if not isinstance(entry, dict):
            continue
        files.append({
            "path": entry.get("path"),
            "referenced_as": entry.get("referenced_as"),
            "role": entry.get("role"),
            "discovered_by": entry.get("discovered_by"),
            "byte_size": entry.get("byte_size"),
            "extraction_engine": entry.get("extraction_engine"),
            "extraction_detail": entry.get("extraction_detail"),
            "declared_tool": entry.get("declared_tool"),
            "engine_selection_basis": entry.get("engine_selection_basis"),
            "render_engine": entry.get("render_engine"),
            "rendered_pages": entry.get("rendered_pages"),
            "text_chars": entry.get("text_chars"),
            "unreadable": entry.get("unreadable"),
            "parsed_record_count": entry.get("parsed_record_count"),
            "parsed_record": entry.get("parsed_record") if isinstance(entry.get("parsed_record"), dict) else None,
        })
    return {
        "schema": fi.get("schema"),
        "resources_yaml_found": bool(resources.get("found")),
        "resources_yaml_path": resources.get("path"),
        "declared_tools": resources.get("tool_mentions") or [],
        "files": files,
        "file_record_count": fi.get("file_record_count"),
        "inline_record_count": fi.get("inline_record_count"),
        "inline_record_path": fi.get("inline_record_path"),
        "merged_file_record_count": fi.get("merged_file_record_count", 0),
        "unreadable_file_count": fi.get("unreadable_file_count"),
        "unlisted_file_count": fi.get("unlisted_file_count", 0),
        "corpus_file_count": fi.get("corpus_file_count", 0),
        "declared_tools_used": fi.get("declared_tools_used") or [],
        "engine_selection_policy": fi.get("engine_selection_policy"),
        "discovery_policy": fi.get("discovery_policy"),
    }


def build_candidate(index, record, family_row, payload):
    identifiers = extract_identifiers(record)
    locator = _text(record.get("locator") or record.get("source_locator") or record.get("url"))
    source_raw = record.get("source") if isinstance(record.get("source"), dict) else {
        "name": record.get("source_library") or record.get("library") or record.get("source_name"),
        "version": record.get("source_version") or record.get("version"),
        "query_date": record.get("query_date"),
        "authorization_tier": record.get("authorization_tier") or record.get("tier"),
        "requires_login": record.get("requires_login"),
        "paywalled": record.get("paywalled"),
        "open_access": record.get("open_access"),
    }
    tier, tier_reason = classify_source(source_raw)
    source = {
        "library": _text(source_raw.get("name") or source_raw.get("library") or source_raw.get("source")),
        "version": _text(source_raw.get("version")),
        "query_date": _text(source_raw.get("query_date") or source_raw.get("date")),
        "locator": locator,
        "authorization_tier": tier,
        "authorization_label": AUTHORIZATION_TIERS[tier]["label"],
        "tier_reason": tier_reason,
        "can_display": AUTHORIZATION_TIERS[tier]["can_display"],
        "fallback": AUTHORIZATION_TIERS[tier]["fallback"],
    }
    query = _query_from_record(record, index)
    # When the case supplies exactly one top-level query and a record has no
    # record-local query fields, retain the explicit provenance link on every
    # candidate. This makes the evidence row directly replayable without
    # inventing a query for cases that have multiple possible queries.
    if query is None and isinstance(payload, dict):
        top_queries = _as_list(payload.get("queries") or payload.get("query_trace"))
        if len(top_queries) == 1:
            top_query = top_queries[0]
            if isinstance(top_query, dict):
                query = dict(top_query)
                query.setdefault("query_id", "Q001")
            elif isinstance(top_query, str) and top_query.strip():
                query = {"query_id": "Q001", "string": top_query.strip()}
    legal = evaluate_legal_status(record)
    claim = _claim_scope(record, source, locator)
    relevance = _relevance(record, index)
    # Apply display permissions before JSON, CSV and preview generation.
    fields = source_raw.get("allowed_fields")
    permitted = fields if tier == "yellow" and isinstance(fields, list) else []
    if tier != "green":
        if "claim_text" not in permitted and claim["versions"]:
            claim["as_reported"] = None
            for version in claim["versions"]:
                version["text"] = None
            claim["reason"] = "Claim text withheld by source permissions. " + claim["reason"]
        if "citation_context" not in permitted and relevance["citation_context"]:
            relevance["citation_context"] = None
            relevance["citation_context_status"] = "withheld"
    lane = _document_lane(record)

    uncertainty = []
    if source["library"] is None:
        uncertainty.append("source library not identified in the supplied record")
    if source["query_date"] is None:
        uncertainty.append("query date missing; result cannot be time-anchored")
    if identifiers.get("publication_number") is None and identifiers.get("application_number") is None \
            and identifiers.get("grant_number") is None and identifiers.get("priority_number") is None:
        uncertainty.append("no patent identifier found in the supplied record")
    for field, norm in identifiers.items():
        if field == "_alias_sources":
            continue
        if norm and norm.get("flags"):
            uncertainty.append(
                "%s flagged: %s" % (field, ", ".join(norm["flags"]))
            )
    if family_row["scope_unknown"]:
        uncertainty.append("family scope unresolved; human review required")
    if not legal["can_assert_as_fact"]:
        uncertainty.append("legal status is not asserted as fact: " + legal["reason"])
    if claim["overreach_flag"]:
        uncertainty.append("claim text lacks a source locator; potential overreach")
    if relevance["rationale"] is None:
        uncertainty.append("no relevance rationale supplied")
    uncertainty = sorted(set(uncertainty))

    if tier == "red":
        status = "permission_denied"
        decision = "excluded"
        reasons = ["source is not authorized; not fetched or displayed"]
    elif tier in ("yellow", "unknown"):
        status = "needs_review" if tier == "unknown" else "included"
        decision = "needs_review" if tier == "unknown" else "include_with_field_scope"
        reasons = [tier_reason]
    else:
        status = "included"
        decision = "include"
        reasons = ["source tier is authorized-open"]

    family_block = {
        "family_id": family_row["family_id"],
        "family_scope": family_row["family_scope"],
        "family_evidence": family_row["family_evidence"],
        "members_observed": family_row["members_observed"],
        "family_confidence": family_row["family_confidence"],
        "scope_unknown": family_row["scope_unknown"],
        "human_review": family_row["human_review"],
    }
    risk = _risk_assessment(status, source, identifiers, family_block, legal, relevance, claim)

    return {
        "candidate_id": "C%04d" % (index + 1),
        "record_locator": "%s[%d]" % ("records", index),
        "identifiers": identifiers,
        "attached_file_evidence": record.get("_attached_files") or [],
        "source": source,
        "query": query,
        "relevance": relevance,
        "document_lane": lane,
        "family": family_block,
        "legal_status": legal,
        "claim_scope": claim,
        "risk_grade": risk["risk_grade"],
        "risk_factors": risk["risk_factors"],
        "human_review_recommended": risk["human_review_recommended"],
        "review_actions": risk["review_actions"],
        "citation_relations": [],
        "screening": {"decision": decision, "reasons": reasons},
        "status": status,
        "uncertainty": uncertainty,
    }


def _coverage(candidates, query_trace):
    """Account for result lanes and explicitly declared query-lane coverage."""
    lane_counts = {"patent": 0, "technical_literature": 0, "unknown": 0}
    for candidate in candidates:
        lane = (candidate.get("document_lane") or {}).get("value", "unknown")
        lane_counts[lane] = lane_counts.get(lane, 0) + 1
    missing_lanes = [lane for lane in ("patent", "technical_literature") if lane_counts.get(lane, 0) == 0]
    query_lane_counts = {"patent": 0, "technical_literature": 0, "unknown": 0}
    for query in query_trace:
        lane = query.get("lane") or query.get("document_lane") or query.get("document_type") or query.get("target_lane")
        if isinstance(lane, dict):
            lane = lane.get("value")
        if lane in ("paper", "article", "npl", "non_patent_literature", "technical_literature"):
            lane = "technical_literature"
        if lane not in query_lane_counts:
            lane = "unknown"
        query_lane_counts[lane] += 1
    missing_query_lanes = [lane for lane in ("patent", "technical_literature") if query_lane_counts[lane] == 0]
    query_provenance_missing = []
    for entry in query_trace:
        missing = [field for field in ("source", "date", "fields") if not entry.get(field)]
        if missing:
            query_provenance_missing.append({"query_id": entry.get("query_id"), "fields": missing})
    technical_literature_gap = []
    if lane_counts["technical_literature"] == 0:
        technical_literature_gap.append("no technical-literature record with DOI/venue or explicit non-patent type was supplied")
    elif query_lane_counts["technical_literature"] == 0:
        technical_literature_gap.append("technical-literature records exist but no technical-literature query is explicitly tagged")
    return {"lane_counts": lane_counts, "query_lane_counts": query_lane_counts,
            "query_count": len(query_trace), "missing_lanes": missing_lanes,
            "missing_query_lanes": missing_query_lanes,
            "query_provenance_missing": query_provenance_missing,
            "technical_literature_gap": technical_literature_gap,
            "coverage_basis": "result lanes and query lanes are counted only from explicit supplied metadata; absent lanes and incomplete query provenance are reported"}

def build_result(payload, measured_at=None):
    records, record_path = discover_records(payload)
    case_id, case_id_state = discover_case_id(payload)
    contract_fields = discover_output_contract(payload)
    family_rows, family_diag = resolve(records)

    candidates = [
        build_candidate(i, record, family_rows[i], payload)
        for i, record in enumerate(records)
    ]

    # Query trace: explicit case queries first, then per-record query evidence.
    query_trace = []
    if isinstance(payload, dict):
        for i, q in enumerate(_as_list(payload.get("queries") or payload.get("query_trace"))):
            if isinstance(q, str):
                query_trace.append({"query_id": "Q%03d" % (i + 1), "string": q})
            elif isinstance(q, dict):
                entry = dict(q)
                entry.setdefault("query_id", "Q%03d" % (i + 1))
                query_trace.append(entry)
    # Candidate-level query evidence is useful when a payload omits top-level
    # queries, but repeated records must not look like repeated searches. Keep
    # first-seen order while deduplicating by the complete normalized query.
    seen_queries = set()
    deduped_query_trace = []
    for entry in query_trace:
        key = json.dumps(entry, sort_keys=True, ensure_ascii=False)
        if key not in seen_queries:
            seen_queries.add(key)
            deduped_query_trace.append(entry)
    for candidate in candidates:
        if candidate["query"]:
            entry = dict(candidate["query"])
            key = json.dumps(entry, sort_keys=True, ensure_ascii=False)
            if key not in seen_queries:
                seen_queries.add(key)
                deduped_query_trace.append(entry)
    query_trace = deduped_query_trace

    # Operationalize the number/topic query taxonomy (additive enrichment): each
    # query gets a kind + a replayable expression, and each candidate is routed
    # back to the query(ies) that can explain it (number -> identifier match,
    # npl -> technical-literature lane, topic/assignee -> term/classification
    # overlap). Existing fields and ordering are untouched.
    query_trace, query_plan = annotate_query_entries(query_trace)
    matches = route_candidates(candidates, query_trace)
    for candidate, route in zip(candidates, matches):
        candidate["matched_queries"] = route["query_ids"]
        candidate["query_match_basis"] = route["basis"]

    # Citation relations explicitly reported by the supplied records (never an
    # external citation graph; unobserved targets are marked as such).
    match_index = _candidate_match_index(records, candidates)
    for candidate, record in zip(candidates, records):
        candidate["citation_relations"] = _citation_relations(record, match_index)
    risk_summary = _risk_summary(candidates)
    citation_diagnostics = _citation_diagnostics(candidates)
    ingest_provenance = _ingest_provenance(payload)

    evidence = []
    for candidate in candidates:
        evidence.append(
            {
                "candidate_id": candidate["candidate_id"],
                "record_locator": candidate["record_locator"],
                "source_library": candidate["source"]["library"],
                "source_version": candidate["source"]["version"],
                "query_date": candidate["source"]["query_date"],
                "source_locator": candidate["source"]["locator"],
                "authorization_tier": candidate["source"]["authorization_tier"],
                "identifier_extraction_rule": {
                    k: v["rule"]
                    for k, v in candidate["identifiers"].items()
                    if k != "_alias_sources" and isinstance(v, dict)
                },
                "family_evidence": candidate["family"]["family_evidence"],
                "legal_status_evidence_tier": candidate["legal_status"]["evidence_tier"],
                "risk_grade": candidate["risk_grade"],
                "citation_relation_count": len(candidate.get("citation_relations") or []),
                "uncertainty": candidate["uncertainty"],
            }
        )

    permission_denied = [c["candidate_id"] for c in candidates if c["status"] == "permission_denied"]
    needs_review = [c["candidate_id"] for c in candidates if c["status"] == "needs_review"]

    if not records:
        state = "empty"
        reason = "no candidate records were supplied by the case payload"
    elif permission_denied and len(permission_denied) == len(candidates):
        state = "blocked"
        reason = "every supplied record came from a source without display authorization"
    else:
        state = "partial"
        reason = (
            "structured retrieval and evidence matrix produced for the supplied corpus; "
            "current official legal status remains unknown in the frozen scope and the "
            "observed family links are not exhaustive"
        )

    uncertainty = sorted({u for c in candidates for u in c["uncertainty"]})
    # Carry forward ingest-level uncertainty (e.g. an unreadable material file
    # left null rather than guessed) so the top-level record states it too.
    payload_uncertainty = payload.get("uncertainty") if isinstance(payload, dict) else None
    if isinstance(payload_uncertainty, list):
        uncertainty.extend(str(u) for u in payload_uncertainty if u)
    if case_id_state != "provided":
        uncertainty.append("case_id " + case_id_state)
    if not query_trace:
        uncertainty.append("no query trace supplied or derivable; retrieval cannot be replayed from this payload alone")

    source_authorization = {
        "tiers_seen": sorted({c["source"]["authorization_tier"] for c in candidates}) or ["none"],
        "tier_definitions": AUTHORIZATION_TIERS,
        "permission_denied": permission_denied,
        "not_fetched": permission_denied,
    }

    result = {
        "schema_version": SCHEMA_VERSION,
        "case_id": case_id,
        "case_id_status": case_id_state,
        "generated_at": _text(measured_at) or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "records_path": record_path,
        "status": {
            "state": state,
            "reason": reason,
            "completed": [
                "identified candidate records from the supplied payload",
                "normalized publication/application/grant/priority identifiers with raw values preserved",
                "labelled family scope with deterministic, evidence-only rules",
                "evaluated legal-status evidence without asserting unknown status as fact",
                "produced a per-candidate evidence matrix",
                "assigned deterministic evidence-derived risk grades and review actions",
                "recorded citation relations only where explicitly reported by supplied records",
            ],
            "not_completed": [
                "no new retrieval was performed against an external database by this offline builder",
                "official legal status not confirmed (frozen scope declares it unknown)",
                "family membership beyond the supplied corpus not resolved",
            ],
            "permission_denied": permission_denied,
            "needs_review": needs_review,
        },
        "candidates": candidates,
        "coverage": _coverage(candidates, query_trace),
        "evidence": evidence,
        "query_trace": query_trace,
        "query_plan": query_plan,
        "family_diagnostics": family_diag,
        "risk_summary": risk_summary,
        "citation_diagnostics": citation_diagnostics,
        "ingest_provenance": ingest_provenance,
        "source_authorization": source_authorization,
        "uncertainty": uncertainty,
        "change_log": [
            "initial structured result produced by build_result.py",
            "query trace deduplicated by complete query record while preserving first-seen order",
            "deterministic per-candidate risk_grade/review_actions derived only from recorded evidence",
            "citation relations extracted only from relations explicitly reported by supplied records",
            "no field fabricated; missing evidence recorded as null plus uncertainty",
        ],
        "limits": [
            "the frozen source scope is a finite corpus; completeness is bounded by the supplied records",
            "observed family links are not exhaustive and do not establish equal claim scope",
            "current official legal status is unknown unless an official-register observation is supplied",
            "the WO merged-OCR boundary, if present, is preserved and not silently cleaned",
        ],
    }

    if family_diag.get("explicit_priority_conflicts"):
        uncertainty.append("explicit family links conflict with shared priority evidence; family scope requires human review")
        needs_review.append("family-explicit-priority-conflict")

    if result["coverage"]["missing_lanes"]:
        uncertainty.append("retrieval lane missing from supplied corpus: " + ", ".join(result["coverage"]["missing_lanes"]))
    if result["coverage"]["missing_query_lanes"]:
        uncertainty.append("query lane not explicitly represented: " + ", ".join(result["coverage"]["missing_query_lanes"]))
    if result["coverage"]["query_provenance_missing"]:
        uncertainty.append("query provenance incomplete for: " + ", ".join(str(x.get("query_id")) for x in result["coverage"]["query_provenance_missing"]))
    result["uncertainty"] = sorted(set(uncertainty))

    # Preserve every declared output_contract field. Known fields are filled from
    # this result; unknown ones stay explicit null with a recorded reason.
    contract_fill = {}
    unfilled = []
    for field in contract_fields:
        key = str(field)
        if key in result:
            contract_fill[key] = "native"
            continue
        target = CONTRACT_MAP.get(key.lower())
        if target and target in result:
            result[key] = result[target]
            contract_fill[key] = "mapped->" + target
        else:
            result[key] = None
            contract_fill[key] = "unfilled"
            unfilled.append(key)
    result["_output_contract_fill"] = contract_fill
    result["_output_contract_fields"] = [str(f) for f in contract_fields]
    if unfilled:
        result["uncertainty"] = sorted(
            set(result["uncertainty"] + ["output_contract fields left null: " + ", ".join(unfilled)])
        )
    return result


def write_csv(result, path):
    import csv

    columns = [
        "candidate_id",
        "status",
        "decision",
        "publication_number",
        "application_number",
        "grant_number",
        "priority_number",
        "family_id",
        "family_scope",
        "family_confidence",
        "legal_status",
        "legal_status_tier",
        "source_library",
        "source_version",
        "query_date",
        "source_locator",
        "authorization_tier",
        "relevance_rationale",
        "uncertainty_count",
    ]
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for c in result["candidates"]:
            ids = c["identifiers"]
            writer.writerow(
                {
                    "candidate_id": c["candidate_id"],
                    "status": c["status"],
                    "decision": c["screening"]["decision"],
                    "publication_number": _idn(ids.get("publication_number")),
                    "application_number": _idn(ids.get("application_number")),
                    "grant_number": _idn(ids.get("grant_number")),
                    "priority_number": _idn(ids.get("priority_number")),
                    "family_id": c["family"]["family_id"],
                    "family_scope": c["family"]["family_scope"],
                    "family_confidence": c["family"]["family_confidence"],
                    "legal_status": c["legal_status"]["value"],
                    "legal_status_tier": c["legal_status"]["evidence_tier"],
                    "source_library": c["source"]["library"],
                    "source_version": c["source"]["version"],
                    "query_date": c["source"]["query_date"],
                    "source_locator": c["source"]["locator"],
                    "authorization_tier": c["source"]["authorization_tier"],
                    "relevance_rationale": c["relevance"]["rationale"],
                    "uncertainty_count": len(c["uncertainty"]),
                }
            )


def _idn(entry):
    if not entry:
        return None
    return entry.get("normalized") or entry.get("raw")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--csv", default=None)
    parser.add_argument("--measured-at", default=None)
    args = parser.parse_args(argv)

    payload = load_json(args.input)
    result = build_result(payload, measured_at=args.measured_at)
    dump_json(result, args.output)
    if args.csv:
        write_csv(result, args.csv)
    print(
        "wrote %s (case_id=%s state=%s candidates=%d)"
        % (args.output, result["case_id"], result["status"]["state"], len(result["candidates"]))
    )
    return 0 if result["case_id"] else 2


if __name__ == "__main__":
    sys.exit(main())
