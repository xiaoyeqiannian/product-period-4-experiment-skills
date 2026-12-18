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
from datetime import date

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
    "document_number": "publication_number",
    "doc_number": "publication_number",
    "documentnumber": "publication_number",
    "application_locator": "application_number",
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


_RECORD_CONTAINER_LANES = {
    "patents": "patent",
    "patent_records": "patent",
    "patent_corpus": "patent",
    "patent_documents": "patent",
    "literature": "technical_literature",
    "literature_records": "technical_literature",
    "papers": "technical_literature",
    "paper_records": "technical_literature",
    "technical_literature": "technical_literature",
    "technical_literature_records": "technical_literature",
    "npl": "technical_literature",
    "non_patent_literature": "technical_literature",
    "articles": "technical_literature",
    "candidates": None,
    "records": None,
    "documents": None,
    "results": None,
    "items": None,
    "corpus": None,
    "search_results": None,
    "hits": None,
    "entries": None,
    "docs": None,
}


def _record_identity_keys(record):
    if not isinstance(record, dict):
        return []
    keys = []
    rid = _clean(record.get("record_id") or record.get("id") or record.get("document_id"))
    if rid:
        keys.append("record:" + rid.lower())
    for name, norm in extract_identifiers(record).items():
        if name in ("_alias_sources", "priority_number") or not isinstance(norm, dict):
            continue
        if norm.get("normalized"):
            keys.append("%s:%s" % (name, norm["normalized"]))
    doi = _clean(record.get("doi"))
    if doi:
        keys.append("doi:" + doi.lower())
    return keys


def _collect_record_lists(payload):
    """Return ``[(container_path, lane_hint, [record, ...]), ...]``.

    Handles unified ``records`` corpora, separate ``patents``/``literature``
    containers, aliases such as ``patent_records``/``papers``/``npl``, nested
    ``data``/``catalog`` wrappers, and one level of ``<key>_list`` containers.
    """
    found = []

    def walk(node, path, depth):
        if depth > 5 or not isinstance(node, dict):
            return
        for key, value in node.items():
            low = str(key).lower()
            lane = _RECORD_CONTAINER_LANES.get(low)
            is_container = low in _RECORD_CONTAINER_LANES or low.endswith("_list") and (
                "patent" in low or "literature" in low or "paper" in low or "record" in low
            )
            if is_container and isinstance(value, list) and all(isinstance(x, dict) for x in value):
                if lane is None:
                    if "patent" in low:
                        lane = "patent"
                    elif any(w in low for w in ("literature", "paper", "npl", "article")):
                        lane = "technical_literature"
                found.append(("%s.%s" % (path, key) if path else key, lane, value))
                continue
            if isinstance(value, dict) and low in ("data", "catalog", "case", "input", "payload", "materials", "dataset", "job"):
                walk(value, "%s.%s" % (path, key) if path else key, depth + 1)
            elif isinstance(value, dict) and depth < 3:
                # Bounded look inside wrapper objects that hold one record list.
                inner = []
                for subkey, subval in value.items():
                    sublow = str(subkey).lower()
                    if sublow in _RECORD_CONTAINER_LANES and isinstance(subval, list) and all(isinstance(x, dict) for x in subval):
                        inner.append((subkey, subval))
                if inner:
                    walk(value, "%s.%s" % (path, key) if path else key, depth + 1)

    if isinstance(payload, list):
        return [("$", None, [x for x in payload if isinstance(x, dict)])]
    if not isinstance(payload, dict):
        return []
    walk(payload, "", 0)
    if found:
        return found
    # Last-resort: find any list of record-like dicts anywhere bounded.
    def find_recordish(node, path, depth):
        if depth > 4:
            return
        if isinstance(node, list) and node and all(isinstance(x, dict) for x in node):
            recordish = ("publication_number", "document_number", "application_number",
                         "grant_number", "priority_number", "doi", "title",
                         "source_id", "record_id", "claims", "status_observations")
            if any(any(k in x for k in recordish) for x in node):
                found.append((path or "$", None, node))
                return
        if isinstance(node, dict):
            for k, v in node.items():
                if k in ("queries", "sources", "output_contract", "outputContract", "_scoring", "_file_ingest"):
                    continue
                if isinstance(v, (dict, list)):
                    find_recordish(v, "%s.%s" % (path, k) if path else k, depth + 1)
    find_recordish(payload, "", 0)
    return found


def _source_map(payload):
    """Map source ids/names to source descriptors declared by the case."""
    sources = payload.get("sources") if isinstance(payload, dict) else None
    mapping = {}
    rows = []
    if isinstance(sources, dict):
        for key, value in sources.items():
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault("id", key)
                rows.append(row)
            elif isinstance(value, str):
                rows.append({"id": key, "name": value})
    elif isinstance(sources, list):
        for value in sources:
            if isinstance(value, dict):
                rows.append(value)
            elif isinstance(value, str):
                rows.append({"name": value})
    for row in rows:
        for key in (row.get("id"), row.get("source_id"), row.get("name"), row.get("library")):
            text = _clean(key)
            if text:
                mapping.setdefault(text, row)
                mapping.setdefault(text.lower(), row)
    return mapping, rows


def canonical_locator(value):
    """Render a locator object/string into a stable, auditable string.

    Structured locators (``{"json_pointer": "/patents/0"}``,
    ``{"page": 2, "lines": "12-18"}``) are kept verbatim under
    ``locator_raw`` by callers; this helper gives a deterministic string form.
    """
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        if not value:
            return None
        ordered_keys = ("path", "file", "url", "page", "lines", "line", "paragraph",
                        "column", "section", "json_pointer", "pointer", "anchor")
        parts = []
        seen = set()
        for key in ordered_keys:
            if key in value and value[key] not in (None, "", [], {}):
                parts.append("%s=%s" % (key, value[key]))
                seen.add(key)
        for key in sorted(value):
            if key not in seen and value[key] not in (None, "", [], {}):
                parts.append("%s=%s" % (key, value[key]))
        return "; ".join(parts) or json.dumps(value, sort_keys=True, ensure_ascii=False)
    if isinstance(value, list):
        return "; ".join(str(canonical_locator(x)) for x in value if canonical_locator(x)) or None
    return _clean(value)


def _normalize_source(row, payload):
    if not isinstance(row, dict):
        return row
    out = dict(row)
    aliases = {
        "library": "name",
        "source_name": "name",
        "authorization_tier": "tier",
        "access": "tier",
        "access_level": "tier",
        "license": "tier",
        "retrieved_on": "query_date",
        "retrieved_at": "query_date",
        "date": "query_date",
        "allowed_fields": "allowed_fields",
    }
    for src, dst in aliases.items():
        if src in out and dst not in out and out.get(src) not in (None, "", [], {}):
            out[dst] = out[src]
    tier = out.get("tier")
    if isinstance(tier, str):
        low = tier.strip().lower()
        tier_map = {
            "open": "green", "public": "green", "authorized-open": "green",
            "authorized_open": "green", "green": "green", "open_access": "green",
            "limited": "yellow", "authorized-limited": "yellow", "authorized_limited": "yellow",
            "yellow": "yellow", "locator_only": "yellow", "restricted": "red",
            "paywalled": "red", "closed": "red", "red": "red", "blocked": "red",
        }
        if low in tier_map:
            out["tier"] = tier_map[low]
    if out.get("tier") not in ("green", "yellow", "red"):
        if out.get("open_access") is True:
            out["tier"] = "green"
        elif out.get("requires_login") is True or out.get("paywalled") is True or out.get("state") == "blocked":
            out["tier"] = "red"
    if out.get("query_date") is None:
        out["query_date"] = _clean(payload.get("as_of") if isinstance(payload, dict) else None)
    return out


def _normalize_record(record, payload, lane_hint, sources_map, rows, seen_keys):
    if not isinstance(record, dict):
        return None
    out = dict(record)
    # Resolve source_id -> declared source descriptor, then overlay record-local
    # source fields (record-local values win only when they are non-empty).
    source_ref = out.get("source_id") or out.get("sourceId")
    if isinstance(source_ref, str) and source_ref in sources_map:
        base = dict(sources_map[source_ref])
        for key, value in base.items():
            if key not in out or out.get(key) in (None, "", [], {}):
                out[key] = value
    if isinstance(out.get("source"), str):
        resolved = sources_map.get(out["source"]) or sources_map.get(out["source"].lower())
        if resolved:
            merged = dict(resolved)
            out["source"] = merged
    elif isinstance(out.get("source"), dict):
        merged = {}
        ref = out["source"].get("id") or out["source"].get("source_id") or out["source"].get("name")
        if ref and (sources_map.get(ref) or sources_map.get(str(ref).lower())):
            merged.update(sources_map.get(ref) or sources_map.get(str(ref).lower()))
        merged.update(out["source"])
        out["source"] = merged
    else:
        out["source"] = {}
    if isinstance(out.get("source"), dict):
        src = dict(out["source"])
        # Pull top-level/declared source fields into the record source descriptor.
        for key in ("name", "source_id", "source_library", "source_name", "library", "version",
                    "query_date", "date", "authorization_tier", "tier", "open_access",
                    "requires_login", "paywalled", "allowed_fields", "field_scope",
                    "display_fields", "terms", "retention", "url", "path", "kind",
                    "state", "retrieved_on", "page_count"):
            if src.get(key) in (None, "", [], {}) and out.get(key) not in (None, "", [], {}):
                src[key] = out[key]
        if src.get("query_date") in (None, ""):
            src["query_date"] = _clean(payload.get("as_of")) if isinstance(payload, dict) else None
        if src.get("name") in (None, "") and source_ref:
            src["name"] = str(source_ref)
        out["source"] = src
    # Field aliases used by normalized catalog schemas.
    aliases = {
        "document_number": "publication_number",
        "doc_number": "publication_number",
        "abstract_summary": "abstract",
        "classifications": "ipc",
        "applicant": "assignee",
    }
    for src_key, dst_key in aliases.items():
        if out.get(dst_key) in (None, "", [], {}) and out.get(src_key) not in (None, "", [], {}):
            out[dst_key] = out[src_key]
    if isinstance(out.get("classifications"), list) and not isinstance(out.get("ipc"), list):
        out["ipc"] = out["classifications"]
    # Normalize locator fields to stable strings while retaining raw objects.
    for key in ("locator", "source_locator", "url", "application_locator"):
        if isinstance(out.get(key), (dict, list)):
            out[key + "_raw"] = out[key]
            out[key] = canonical_locator(out[key])
    # Priorities / related applications are retained verbatim and surfaced as
    # explicit fields; the first observed priority becomes primary if none set.
    priorities = out.get("priorities")
    if isinstance(priorities, list):
        pnums = []
        cleaned_priorities = []
        for item in priorities:
            if isinstance(item, dict):
                item = dict(item)
                num = item.get("number") or item.get("priority_number") or item.get("document_number")
                if isinstance(item.get("locator"), (dict, list)):
                    item["locator_raw"] = item["locator"]
                    item["locator"] = canonical_locator(item["locator"])
                cleaned_priorities.append(item)
            else:
                num = item
                cleaned_priorities.append(item)
            if num:
                pnums.append(num)
        out["priorities"] = cleaned_priorities
        out["priority_numbers"] = pnums
        if out.get("priority_number") in (None, "") and pnums:
            out["priority_number"] = pnums[0]
    elif out.get("priority_numbers") and out.get("priority_number") in (None, ""):
        out["priority_number"] = out["priority_numbers"][0]
    related = out.get("related_applications")
    if isinstance(related, list):
        cleaned = []
        for item in related:
            if isinstance(item, dict):
                item = dict(item)
                if isinstance(item.get("locator"), (dict, list)):
                    item["locator_raw"] = item["locator"]
                    item["locator"] = canonical_locator(item["locator"])
                cleaned.append(item)
            elif item:
                cleaned.append({"application_number": item})
        out["related_applications"] = cleaned
    # Claims may carry structured locators; keep raw and canonical forms.
    claims = out.get("claims")
    if isinstance(claims, list):
        normalized_claims = []
        for item in claims:
            if isinstance(item, dict):
                item = dict(item)
                for key in ("locator", "source_locator"):
                    if isinstance(item.get(key), (dict, list)):
                        item[key + "_raw"] = item[key]
                        item[key] = canonical_locator(item[key])
                normalized_claims.append(item)
            else:
                normalized_claims.append(item)
        out["claims"] = normalized_claims
    cv = out.get("claim_versions")
    if isinstance(cv, list):
        normalized_cv = []
        for item in cv:
            if isinstance(item, dict):
                item = dict(item)
                for key in ("locator", "source_locator"):
                    if isinstance(item.get(key), (dict, list)):
                        item[key + "_raw"] = item[key]
                        item[key] = canonical_locator(item[key])
                normalized_cv.append(item)
            else:
                normalized_cv.append(item)
        out["claim_versions"] = normalized_cv
    # Status observations carry structured locators too.
    obs = out.get("status_observations")
    if isinstance(obs, list):
        normalized_obs = []
        for item in obs:
            if isinstance(item, dict):
                item = dict(item)
                if isinstance(item.get("locator"), (dict, list)):
                    item["locator_raw"] = item["locator"]
                    item["locator"] = canonical_locator(item["locator"])
                ref = item.get("source_id") or item.get("sourceId")
                if ref and (sources_map.get(ref) or sources_map.get(str(ref).lower())):
                    src = _normalize_source(sources_map.get(ref) or sources_map.get(str(ref).lower()), payload)
                    if item.get("source") in (None, "") and src.get("name"):
                        item["source"] = src.get("name")
                    if item.get("source_kind") in (None, "") and src.get("kind"):
                        item["source_kind"] = src.get("kind")
                    if item.get("source_tier") in (None, "") and src.get("tier"):
                        item["source_tier"] = src.get("tier")
                normalized_obs.append(item)
            else:
                normalized_obs.append(item)
        out["status_observations"] = normalized_obs
    # Attach lane hint only when the record has no explicit lane metadata.
    if lane_hint and not any(out.get(k) for k in ("document_type", "document_lane", "lane", "type")):
        out["_container_lane"] = lane_hint
    if isinstance(payload, dict) and "official_register_allowed" in payload:
        out["_official_register_allowed"] = payload.get("official_register_allowed") is True
    if isinstance(payload, dict) and _clean(payload.get("as_of")):
        out["_as_of"] = _clean(payload.get("as_of"))
    return out


def discover_records(payload):
    """Best-effort locate and normalize the candidate list in a case schema.

    Combines separate patent/literature containers instead of silently taking
    only the first list. Returns ``(records, path)``; never synthesises records
    out of labels or prose.
    """
    lists = _collect_record_lists(payload)
    if not lists:
        return [], None
    sources_map, source_rows = _source_map(payload if isinstance(payload, dict) else {})
    combined = []
    seen = set()
    paths = []
    for path, lane, rows in lists:
        paths.append(path)
        for record in rows:
            keys = _record_identity_keys(record)
            # If a record has no identity at all, dedupe by canonical JSON.
            if not keys:
                keys = ["json:" + json.dumps(record, sort_keys=True, ensure_ascii=False)]
            duplicate = any(k in seen for k in keys)
            if duplicate:
                continue
            normalized = _normalize_record(record, payload if isinstance(payload, dict) else {},
                                           lane, sources_map, source_rows, seen)
            if normalized is None:
                continue
            for k in _record_identity_keys(normalized) or keys:
                seen.add(k)
            combined.append(normalized)
    return combined, ",".join(paths) if paths else None


def prepare_payload(payload):
    """Normalize a case payload in place-safe fashion before the pipeline.

    - resolves ``sources``/``source_id`` references and source tiers;
    - collects separate patent/literature record containers into ``records``;
    - normalizes query aliases (``id``/``mode``/``value``/``concepts``);
    - propagates case-level ``as_of`` and ``official_register_allowed``.
    """
    if not isinstance(payload, dict):
        return payload
    out = dict(payload)
    records, path = discover_records(out)
    if records:
        for key in list(out.keys()):
            low = str(key).lower()
            if key == "records" or low not in _RECORD_CONTAINER_LANES:
                continue
            if isinstance(out.get(key), list) and all(isinstance(x, dict) for x in out[key]):
                out.pop(key, None)
        out["records"] = records
        out["_record_discovery_path"] = path
    sources_map, source_rows = _source_map(out)
    out["_resolved_sources"] = [ _normalize_source(r, out) for r in source_rows ]
    # Query normalization (keeps original fields; adds canonical aliases).
    queries = out.get("queries")
    if isinstance(queries, list):
        normalized_queries = []
        for index, q in enumerate(queries):
            if isinstance(q, str):
                q = {"string": q}
            if not isinstance(q, dict):
                normalized_queries.append(q)
                continue
            q = dict(q)
            if q.get("query_id") in (None, "") and q.get("id") not in (None, ""):
                q["query_id"] = q["id"]
            if q.get("query_id") in (None, ""):
                q["query_id"] = "Q%03d" % (index + 1)
            if q.get("string") in (None, "") and q.get("value") not in (None, ""):
                q["string"] = q["value"]
            if q.get("mode") not in (None, "") and q.get("type") in (None, ""):
                q["type"] = q["mode"]
            if q.get("date") in (None, "") and out.get("as_of"):
                q["date"] = out["as_of"]
            if q.get("source") in (None, ""):
                ref = q.get("source_id") or q.get("sourceId")
                if ref and ref in sources_map:
                    src = _normalize_source(sources_map[ref], out)
                    q["source"] = src.get("name") or ref
                    if q.get("source_version") in (None, ""):
                        q["source_version"] = src.get("version")
                elif isinstance(out.get("sources"), list) and len(out["sources"]) == 1 and isinstance(out["sources"][0], dict):
                    src = _normalize_source(out["sources"][0], out)
                    if src.get("name"):
                        q["source"] = src.get("name")
                    if q.get("source_version") in (None, ""):
                        q["source_version"] = src.get("version")
                elif any(q.get(k) not in (None, "", [], {}) for k in (
                        "value", "string", "query", "concepts", "concept_groups",
                        "keywords", "terms", "classification_prefixes")):
                    q["source"] = "case payload (case-supplied query)"
                    if q.get("source_version") in (None, ""):
                        q["source_version"] = out.get("version") or out.get("as_of")
            normalized_queries.append(q)
        out["queries"] = normalized_queries
    return out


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
        if isinstance(contract.get("schema"), dict):
            contract = contract["schema"]
        if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
            return [str(k) for k in contract["properties"].keys()]
        fields = contract.get("fields", contract)
        if isinstance(fields, list):
            names = []
            for item in fields:
                if isinstance(item, str):
                    names.append(item)
                elif isinstance(item, dict) and item.get("name"):
                    names.append(str(item["name"]))
            return names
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


def discover_output_contract_specs(payload):
    """Return an ordered mapping field-name -> declared type/description.

    Supports list-of-names, list-of-{name,...}, mapping field->type,
    ``{"fields": ...}``, and JSON-Schema-like ``{"properties": ...}`` or
    ``{"schema": {...}}`` wrappers. Missing -> ``{}``.
    """
    if not isinstance(payload, dict):
        return {}
    contract = payload.get("output_contract")
    if contract is None:
        contract = payload.get("outputContract")
    if contract is None and isinstance(payload.get("data"), dict):
        contract = payload["data"].get("output_contract")
        if contract is None:
            contract = payload["data"].get("outputContract")
    if contract is None:
        return {}
    if isinstance(contract, dict):
        if isinstance(contract.get("schema"), dict):
            contract = contract["schema"]
        if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
            props = contract["properties"]
            return {str(k): v for k, v in props.items()}
        fields = contract.get("fields", contract)
        if isinstance(fields, list):
            specs = {}
            for item in fields:
                if isinstance(item, str):
                    specs[item] = None
                elif isinstance(item, dict) and item.get("name"):
                    specs[str(item["name"])] = {k: v for k, v in item.items() if k != "name"}
            return specs
        if isinstance(fields, dict):
            return {str(k): v for k, v in fields.items()}
        return {}
    if isinstance(contract, list):
        specs = {}
        for item in contract:
            if isinstance(item, str):
                specs[item] = None
            elif isinstance(item, dict) and item.get("name"):
                specs[str(item["name"])] = {k: v for k, v in item.items() if k != "name"}
        return specs
    return {}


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
    raw_tier = _clean(source.get("authorization_tier") or source.get("tier")
                      or source.get("access_level") or source.get("access")
                      or source.get("license"))
    tier = None
    if raw_tier:
        low = raw_tier.lower()
        if low in AUTHORIZATION_TIERS:
            tier = low
        elif low in ("open", "public", "open_access", "authorized-open", "authorized_open"):
            tier = "green"
        elif low in ("limited", "locator_only", "authorized-limited", "authorized_limited"):
            tier = "yellow"
        elif low in ("restricted", "paywalled", "closed", "blocked"):
            tier = "red"
    if tier:
        return tier, "declared in case payload"
    if source.get("open_access") is True:
        return "green", "declared open_access"
    if source.get("requires_login") is True or source.get("paywalled") is True \
            or source.get("state") == "blocked":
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


def _status_value(row):
    if isinstance(row, dict):
        return _clean(row.get("value") or row.get("status") or row.get("current")
                      or row.get("state"))
    return _clean(row)


def _status_date(row):
    if not isinstance(row, dict):
        return None
    return _clean(row.get("query_date") or row.get("observed_on") or row.get("observed_at")
                  or row.get("date") or row.get("as_of"))


def _iso_date(value):
    """Accept only a strict ISO calendar date (YYYY-MM-DD)."""
    text = _clean(value)
    if not text:
        return None
    try:
        return text if date.fromisoformat(text).isoformat() == text else None
    except ValueError:
        return None


def _record_document_context(record):
    """Return (normalized_document_id, office) for the record's document number."""
    if not isinstance(record, dict):
        return None, None
    ident = extract_identifiers(record)
    pub = ident.get("publication_number") if isinstance(ident, dict) else None
    if not isinstance(pub, dict):
        return None, None
    doc_id = _clean(pub.get("normalized"))
    office = (_clean(pub.get("country")) or "").upper() or None
    kind_code = _clean(pub.get("kind_code"))
    if not doc_id or not office or not kind_code:
        return None, office
    return doc_id, office


def _observation_failures(row, allowed, as_of, record_doc, office):
    """Return the list of failed acceptance checks for one status observation.

    Mirrors the frozen reference scope: an official-register assertion needs
    explicit case authorization, an ``official_register`` source kind, a
    document-matching jurisdiction that is not the WO merged-OCR office,
    ``verified_current`` strictly true, ``observed_on`` equal to the case
    ``as_of``, and an ISO ``effective_on`` not after ``as_of``.
    """
    failures = []
    if allowed is not True:
        failures.append("official_register_allowed is not true")
    if str(row.get("source_kind") or "").strip().lower() != "official_register":
        failures.append("source kind is not official_register")
    if row.get("verified_current") is not True:
        failures.append("verified_current is not true")
    if as_of is None:
        failures.append("case as_of is missing or not an ISO date")
    elif row.get("observed_on") != as_of:
        failures.append("observed_on does not equal case as_of")
    if not record_doc or not office:
        failures.append("record document number could not be normalized")
    elif office == "WO":
        failures.append("WO publication is not a national office register document")
    elif not row.get("jurisdiction") or row["jurisdiction"].upper() != office:
        failures.append("jurisdiction does not match the record office")
    obs_doc = normalize_identifier(row.get("document_id")) if row.get("document_id") else None
    obs_doc_norm = obs_doc.get("normalized") if isinstance(obs_doc, dict) else None
    if not obs_doc_norm or obs_doc_norm != record_doc:
        failures.append("observation document_id does not match the record")
    effective = _iso_date(row.get("effective_on"))
    if effective is None:
        failures.append("effective_on is missing or not an ISO date")
    elif as_of is not None and effective > as_of:
        failures.append("effective_on is after case as_of")
    return failures


def evaluate_legal_status(record):
    """Return a legal-status row that never overstates its evidence.

    Rules (frozen scope: current official legal status is unknown):
      * official register + observed value + query date -> use it, tier=official
        (only when the case explicitly authorizes ``official_register_allowed``,
        the source kind is ``official_register``, ``verified_current`` is true,
        the observation matches the record document/jurisdiction/office and its
        ``observed_on``/``effective_on`` dates match the case ``as_of``)
      * secondary aggregator / re-post -> keep value but mark unverified
      * conflicting observations -> conflict, never pick one silently
      * anything else -> ``unknown`` with an explicit reason
    """
    if not isinstance(record, dict):
        return {"value": "unknown", "source": None, "query_date": None,
                "evidence_tier": "none", "lag_flag": "unknown",
                "can_assert_as_fact": False,
                "reason": "record is not an object"}
    allowed = record.get("_official_register_allowed")
    # Status observations list (normalized catalog schema): preserve every row.
    observations = record.get("status_observations")
    if isinstance(observations, list) and observations:
        rows = []
        for obs in observations:
            if not isinstance(obs, dict):
                continue
            value = _status_value(obs)
            if not value:
                continue
            source = obs.get("source")
            if isinstance(source, dict):
                source = source.get("name")
            source = _clean(source or obs.get("source_name") or obs.get("source_library")
                            or obs.get("source_id"))
            source_kind = _clean(obs.get("source_kind") or obs.get("kind"))
            date = _status_date(obs)
            rows.append({"value": value.lower(), "source": source, "source_kind": source_kind,
                         "date": date, "observed_on": _clean(obs.get("observed_on")),
                         "verified_current": obs.get("verified_current"),
                         "jurisdiction": _clean(obs.get("jurisdiction")),
                         "effective_on": _clean(obs.get("effective_on")),
                         "document_id": _clean(obs.get("document_id"))})
        if rows:
            if len({r["value"] for r in rows}) > 1:
                return {"value": "conflict", "source": "multiple supplied observations",
                        "query_date": None, "evidence_tier": "unverified_conflict",
                        "lag_flag": "unknown", "can_assert_as_fact": False,
                        "reason": "conflicting legal-status observations supplied; human review required",
                        "observations": rows}
            as_of = _iso_date(record.get("_as_of"))
            record_doc, office = _record_document_context(record)
            accepted = []
            failures = []
            for row in rows:
                row_failures = _observation_failures(row, allowed, as_of, record_doc, office)
                if row_failures:
                    failures.extend(row_failures)
                else:
                    accepted.append(row)
            if accepted:
                states = {(r["value"], r.get("effective_on")) for r in accepted}
                if len(states) == 1:
                    row = accepted[0]
                    return {"value": row["value"], "source": row["source"],
                            "query_date": row["date"] or row["observed_on"],
                            "effective_on": row.get("effective_on"),
                            "evidence_tier": "official_register",
                            "lag_flag": "possible_lag_between_query_date_and_publication",
                            "can_assert_as_fact": True,
                            "reason": "observed on an identified official register with a query date",
                            "observations": rows}
                return {"value": "conflict", "source": "multiple supplied observations",
                        "query_date": None, "evidence_tier": "unverified_conflict",
                        "lag_flag": "unknown", "can_assert_as_fact": False,
                        "reason": "conflicting official-register legal-status observations supplied; human review required",
                        "observations": rows}
            first = rows[0]
            if any(r["source"] and _SECONDARY_SOURCE_RE.search(r["source"]) for r in rows):
                return {"value": first["value"], "source": first["source"],
                        "query_date": first["date"], "evidence_tier": "secondary_unverified",
                        "lag_flag": "unknown", "can_assert_as_fact": False,
                        "reason": "secondary/aggregator source; not a register observation",
                        "observations": rows}
            if allowed is False:
                reason = "official-register assertion not authorized by case scope"
            elif allowed is not True:
                reason = ("case scope did not explicitly authorize official-register assertions "
                          "(official_register_allowed is not true)")
            else:
                reason = "no observation is a verified-current official register record"
            if failures:
                reason += ": " + "; ".join(sorted(set(failures)))
            return {"value": first["value"] or "unknown", "source": first["source"],
                    "query_date": first["date"], "evidence_tier": "unverified",
                    "lag_flag": "unknown", "can_assert_as_fact": False,
                    "reason": reason, "observations": rows}
    # Preserve conflicting observations instead of selecting the first source.
    source_rows = record.get("legal_status_sources") or record.get("status_sources")
    if isinstance(source_rows, list) and source_rows:
        values = []
        for row in source_rows:
            value = _status_value(row)
            if value:
                values.append(value.lower())
        if len(set(values)) > 1:
            return {"value": "conflict", "source": "multiple supplied observations",
                    "query_date": None, "evidence_tier": "unverified_conflict",
                    "lag_flag": "unknown", "can_assert_as_fact": False,
                    "reason": "conflicting legal-status observations supplied; human review required"}
    provided = None
    for key in ("legal_status", "legalStatus", "status", "legal_state"):
        if key in record and record[key] not in (None, "", [], {}):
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
    value = _status_value(provided)
    source = provided.get("source")
    if isinstance(source, dict):
        source = source.get("name")
    source = _clean(source)
    query_date = _status_date(provided)
    verified = provided.get("verified_current")
    if value and source and query_date and _OFFICIAL_SOURCE_RE.search(source) \
            and verified is not False and allowed is not False:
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
    reason = "source is not an identified official register"
    if value and source and query_date and _OFFICIAL_SOURCE_RE.search(source):
        if allowed is False:
            reason = "official-register assertion not authorized by case scope"
        elif verified is False:
            reason = "observation is not verified current"
    return {
        "value": value or "unknown",
        "source": source,
        "query_date": query_date,
        "evidence_tier": "unverified",
        "lag_flag": "unknown",
        "can_assert_as_fact": False,
        "reason": reason,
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
