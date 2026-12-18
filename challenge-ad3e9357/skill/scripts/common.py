#!/usr/bin/env python3
"""Shared helpers for the patent / technical-literature search Skill.

Standard library only. Every helper is deterministic and never invents a
record, identifier, family relation or legal-status value: unsupported values
are emitted as ``None`` plus an explicit uncertainty note.
"""
from __future__ import annotations

import json
import os
import re

SCHEMA_VERSION = "patent-search-skill/1.0"

# ---------------------------------------------------------------------------
# Identifier model
# ---------------------------------------------------------------------------

# Fields that carry a patent identifier. Each entry:
#   canonical field name -> (kind_hint, human label)
IDENTIFIER_FIELDS = {
    "publication_number": ("publication", "publication"),
    "application_number": ("application", "application"),
    "grant_number": ("grant", "grant"),
    "priority_number": ("priority", "priority"),
}

# Common aliases seen in real case payloads -> canonical field name.
IDENTIFIER_ALIASES = {
    "pub_number": "publication_number",
    "publication_no": "publication_number",
    "publicationnumber": "publication_number",
    "app_number": "application_number",
    "application_no": "application_number",
    "applicationnumber": "application_number",
    "serial_number": "application_number",
    "patent_number": "grant_number",
    "grant_no": "grant_number",
    "grantnumber": "grant_number",
    "priority_no": "priority_number",
    "prioritynumber": "priority_number",
}

_CC_RE = re.compile(r"^\s*([A-Za-z]{2})")
_KIND_RE = re.compile(r"(?<=[\d\s/\-,])([A-Za-z]\d?)\s*$")
_DIGITS_RE = re.compile(r"\d")


def _clean(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def normalize_identifier(value, kind_hint=None):
    """Return a normalization record for one identifier string.

    The raw string is always preserved. The canonical form is a best-effort
    comparison key with an explicit ``rule`` and ``confidence``; it is never
    presented as an official register value.
    """
    raw = _clean(value)
    if raw is None:
        return None

    rule_bits = []
    cc = None
    m = _CC_RE.match(raw)
    if m:
        cc = m.group(1).upper()
        rule_bits.append("country_prefix=" + cc)

    # Trailing kind code (A1, B2, U, ...), kept separate from the number body.
    kind_code = None
    body = raw
    km = _KIND_RE.search(raw)
    if km:
        kind_code = km.group(1).upper()
        # Exclude the kind code from the digit body: US 2020/0123456 A1 must
        # normalize to US20200123456A1, not ...4561A1.
        body = raw[: km.start()]
        rule_bits.append("kind_code=" + kind_code)

    digits = "".join(ch for ch in body if ch.isdigit())
    if not digits:
        return {
            "raw": raw,
            "normalized": None,
            "kind": kind_hint or "unknown",
            "kind_code": kind_code,
            "country": cc,
            "rule": "; ".join(rule_bits + ["no_digits_found"]),
            "confidence": "low",
            "flags": ["unparseable_identifier"],
        }
    rule_bits.append("strip_separators_from_digits")

    # OCR-boundary detection (WO merged-OCR boundary and other fax artifacts).
    # An alphabetic token or a date-like token inside the digit body means the
    # OCR merged two text columns or glued a foreign token. It is flagged and the
    # raw residue is retained instead of being silently cleaned into a confident
    # number. The frozen task states the WO merged-OCR boundary must be retained.
    residue = body
    if cc:
        rm = re.match(r"^\s*[A-Za-z]{2}", residue)
        if rm:
            residue = residue[rm.end():]
    stripped_residue = re.sub(r"[\s,/\-()\[\]{}]", "", residue)
    boundary_flags = []
    boundary_context = None
    if re.search(r"[A-Za-z]", stripped_residue):
        boundary_flags.append("possible_merged_ocr_boundary")
        boundary_context = (residue.strip() or None)
    elif re.search(r"\d{2,4}\.\d{2}(\.\d{2,4})?", stripped_residue):
        boundary_flags.append("possible_merged_ocr_boundary")
        boundary_context = (residue.strip() or None)
    if boundary_flags:
        rule_bits.extend(boundary_flags)

    # Infer document kind only from an explicit hint or an unambiguous kind code.
    kind = kind_hint
    if kind is None:
        if kind_code and kind_code[0] == "A":
            kind = "publication"
        elif kind_code and kind_code[0] == "B":
            kind = "grant"
        else:
            kind = "unknown"

    normalized = (cc or "") + digits + (kind_code or "")
    flags = list(boundary_flags)
    # Loose sanity bounds per kind; outside them we stay parseable but flag it.
    bounds = {
        "publication": (8, 13),
        "application": (6, 14),
        "grant": (5, 10),
        "priority": (6, 14),
        "unknown": (5, 14),
    }
    lo, hi = bounds.get(kind, (5, 14))
    if not (lo <= len(digits) <= hi):
        flags.append("digit_length_outside_expected_range")

    confidence = "high"
    if kind == "unknown":
        confidence = "medium"
    if flags:
        confidence = "low"

    result = {
        "raw": raw,
        "normalized": normalized,
        "kind": kind,
        "kind_code": kind_code,
        "country": cc,
        "rule": "; ".join(rule_bits),
        "confidence": confidence,
        "flags": flags,
    }
    if boundary_context is not None:
        result["boundary_context"] = boundary_context
    return result


def extract_identifiers(record):
    """Pull every known identifier field (plus aliases) out of a record.

    Returns an ordered mapping canonical-name -> normalization record. Aliases
    that point at an already-seen canonical field are recorded under
    ``_alias_sources`` so the original spelling is not lost.
    """
    out = {}
    if not isinstance(record, dict):
        return out
    alias_sources = {}
    for key, value in record.items():
        canonical = IDENTIFIER_ALIASES.get(str(key).lower())
        if canonical is None and key in IDENTIFIER_FIELDS:
            canonical = key
        if canonical is None:
            continue
        if canonical in out:
            alias_sources.setdefault(canonical, []).append(key)
            continue
        kind_hint = IDENTIFIER_FIELDS[canonical][0]
        out[canonical] = normalize_identifier(value, kind_hint=kind_hint)
    if alias_sources:
        out["_alias_sources"] = alias_sources
    return out


# ---------------------------------------------------------------------------
# Record discovery (input schema is not fixed by the frozen task)
# ---------------------------------------------------------------------------

_RECORD_KEYS = (
    "candidates",
    "records",
    "patents",
    "documents",
    "results",
    "items",
    "corpus",
    "search_results",
)


def discover_records(payload):
    """Best-effort locate the candidate list inside an unknown case schema.

    Returns ``(records, path)`` where ``path`` names where they were found, or
    ``([], None)`` when the payload has no list of records. Never synthesises
    records from labels or prose.
    """
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)], "$"
    if not isinstance(payload, dict):
        return [], None
    for key in _RECORD_KEYS:
        value = payload.get(key)
        if isinstance(value, list) and all(
            isinstance(x, dict) for x in value
        ):
            return value, key
    nested = payload.get("data")
    if isinstance(nested, dict):
        inner, inner_path = discover_records(nested)
        if inner:
            return inner, ("data." + inner_path if inner_path else "data")
    return [], None


def discover_output_contract(payload):
    """Return the declared output_contract as an ordered list of field names.

    Accepts a list of names, a mapping of name->description, or a nested
    ``output_contract``/``outputContract`` entry. Missing -> ``[]``.
    """
    if not isinstance(payload, dict):
        return []
    contract = payload.get("output_contract")
    if contract is None:
        contract = payload.get("outputContract")
    if contract is None and isinstance(payload.get("data"), dict):
        contract = payload["data"].get("output_contract")
        if contract is None:
            contract = payload["data"].get("outputContract")
    if contract is None:
        return []
    if isinstance(contract, dict):
        fields = contract.get("fields", contract)
        if isinstance(fields, list):
            return [str(x) for x in fields]
        return [str(k) for k in fields.keys()]
    if isinstance(contract, list):
        names = []
        for item in contract:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and item.get("name"):
                names.append(str(item["name"]))
        return names
    return []


def discover_case_id(payload):
    """Locate a usable case_id; reject obvious placeholders."""
    if not isinstance(payload, dict):
        return None, "no_payload"
    candidates = [payload.get("case_id"), payload.get("caseId")]
    if isinstance(payload.get("data"), dict):
        candidates += [payload["data"].get("case_id"), payload["data"].get("caseId")]
    if isinstance(payload.get("meta"), dict):
        candidates += [payload["meta"].get("case_id"), payload["meta"].get("caseId")]
    for value in candidates:
        text = _clean(value)
        if text and not re.match(r"(?i)^(example|sample|runtime-assigned|todo|unknown|placeholder)", text):
            return text, "provided"
    for value in candidates:
        if _clean(value):
            return None, "placeholder_rejected:" + str(value).strip()
    return None, "missing"


# ---------------------------------------------------------------------------
# Source authorization
# ---------------------------------------------------------------------------

AUTHORIZATION_TIERS = {
    "green": {
        "label": "authorized-open",
        "can_display": True,
        "can_retain": True,
        "fallback": "none-needed",
    },
    "yellow": {
        "label": "authorized-limited",
        "can_display": "field-scoped only; see references/source_authorization.md",
        "can_retain": "query metadata and derived evidence only",
        "fallback": "drop restricted fields, keep locator + derived conclusion",
    },
    "red": {
        "label": "not-authorized",
        "can_display": False,
        "can_retain": False,
        "fallback": "record permission_denied status; do not fetch or display",
    },
    "unknown": {
        "label": "authorization-unverified",
        "can_display": False,
        "can_retain": False,
        "fallback": "record not_authorized_unknown status; request human confirmation",
    },
}


def classify_source(source):
    """Map a source descriptor to a green/yellow/red/unknown tier.

    Only explicit authorization metadata is trusted. Anything unrecognised is
    ``unknown`` (fail closed), never silently treated as green.
    """
    if source is None:
        return "unknown", "no source descriptor"
    if isinstance(source, str):
        source = {"name": source}
    if not isinstance(source, dict):
        return "unknown", "source descriptor is not an object"
    tier = _clean(source.get("authorization_tier") or source.get("tier"))
    if tier in AUTHORIZATION_TIERS:
        return tier, "declared in case payload"
    if source.get("open_access") is True:
        return "green", "declared open_access"
    if source.get("requires_login") is True or source.get("paywalled") is True:
        return "red", "declared restricted"
    return "unknown", "no explicit authorization metadata"


# ---------------------------------------------------------------------------
# Legal status
# ---------------------------------------------------------------------------

_OFFICIAL_SOURCE_RE = re.compile(
    r"(?i)(uspto|epo|espacenet|wipo|patentscope|dpma|jpo|kipo|cnipa|inpi|ip australia|official register|register)"
)
_SECONDARY_SOURCE_RE = re.compile(
    r"(?i)(patentscope aggregator|patentguru|justia|patents\.google|freepatentsonline|secondary|blog|repost|aggregator)"
)


def evaluate_legal_status(record):
    """Return a legal-status row that never overstates its evidence.

    Rules (frozen scope: current official legal status is unknown):
      * official register + observed value + query date -> use it, tier=official
      * secondary aggregator / re-post -> keep value but mark unverified
      * anything else -> ``unknown`` with an explicit reason
    """
    # Preserve conflicting observations instead of selecting the first source.
    # Cases may provide a list under legal_status_sources or status_sources.
    source_rows = None
    if isinstance(record, dict):
        source_rows = record.get("legal_status_sources") or record.get("status_sources")
    if isinstance(source_rows, list) and source_rows:
        values = []
        for row in source_rows:
            if isinstance(row, dict) and _clean(row.get("value")):
                values.append(_clean(row.get("value")).lower())
        if len(set(values)) > 1:
            return {"value": "conflict", "source": "multiple supplied observations",
                    "query_date": None, "evidence_tier": "unverified_conflict",
                    "lag_flag": "unknown", "can_assert_as_fact": False,
                    "reason": "conflicting legal-status observations supplied; human review required"}
    provided = None
    for key in ("legal_status", "legalStatus", "status", "legal_state"):
        if isinstance(record, dict) and key in record and record[key] not in (None, "", [], {}):
            provided = record[key]
            break
    if provided is None:
        return {
            "value": "unknown",
            "source": None,
            "query_date": None,
            "evidence_tier": "none",
            "lag_flag": "unknown",
            "can_assert_as_fact": False,
            "reason": "no official-register observation supplied with the case",
        }
    if isinstance(provided, str):
        provided = {"value": provided}
    if not isinstance(provided, dict):
        return {
            "value": "unknown",
            "source": None,
            "query_date": None,
            "evidence_tier": "none",
            "lag_flag": "unknown",
            "can_assert_as_fact": False,
            "reason": "legal-status payload was not an object",
        }
    value = _clean(provided.get("value"))
    source = _clean(provided.get("source"))
    query_date = _clean(provided.get("query_date") or provided.get("observed_at"))
    if value and source and query_date and _OFFICIAL_SOURCE_RE.search(source):
        return {
            "value": value,
            "source": source,
            "query_date": query_date,
            "evidence_tier": "official_register",
            "lag_flag": "possible_lag_between_query_date_and_publication",
            "can_assert_as_fact": True,
            "reason": "observed on an identified official register with a query date",
        }
    if value and source and _SECONDARY_SOURCE_RE.search(source):
        return {
            "value": value,
            "source": source,
            "query_date": query_date,
            "evidence_tier": "secondary_unverified",
            "lag_flag": "unknown",
            "can_assert_as_fact": False,
            "reason": "secondary/aggregator source; not a register observation",
        }
    return {
        "value": value or "unknown",
        "source": source,
        "query_date": query_date,
        "evidence_tier": "unverified",
        "lag_flag": "unknown",
        "can_assert_as_fact": False,
        "reason": "source is not an identified official register",
    }


# ---------------------------------------------------------------------------
# JSON IO
# ---------------------------------------------------------------------------

def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def dump_json(obj, path):
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(obj, handle, ensure_ascii=False, indent=2, sort_keys=False)
        handle.write("\n")
