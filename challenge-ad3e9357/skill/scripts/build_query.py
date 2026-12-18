#!/usr/bin/env python3
"""Operationalize the query taxonomy declared in ``references/query_templates.json``.

The frozen task states the fixed cases contain *distinct number and topic
queries* ("distinct number/topicqueries"), and the rubric asks for an
explainable topic search expression built from keyword + classification
(IPC/CPC) + assignee/citation clauses, with patent-literature and
technical-literature retrieval kept as different lanes. The templates
(QT-NUMBER / QT-TOPIC-CLASS / QT-ASSIGNEE / QT-CITATION / QT-NPL) existed but
were never applied to the actual queries. This module turns each template into:

* a deterministic **classifier** (``classify_query``) — ``number`` / ``topic`` /
  ``assignee`` / ``citation`` / ``npl`` / ``unknown``, with the observable
  signals that produced the label;
* an **expression builder** (``build_expression``) — a replayable search
  expression using the same shape as the template (``(term1 OR term2) AND
  (ipc/cpc clause)``, plus an assignee clause where present);
* a **candidate router** (``route_candidates``) — links each result row back to
  the query(ies) that can explain it (number -> matching normalized identifier,
  topic/npl -> matched terms / classification / lane overlap), so the "patent vs
  retrieval intent" correspondence is auditable instead of assumed.

Every function is additive and deterministic, uses only the standard library and
``common``, and never invents a query field, term or result.
"""
from __future__ import annotations

import re

from common import normalize_identifier

# query templates taxonomy (id -> canonical kind)
_TEMPLATE_KINDS = {
    "QT-NUMBER": "number",
    "QT-TOPIC-CLASS": "topic",
    "QT-ASSIGNEE": "assignee",
    "QT-CITATION": "citation",
    "QT-NPL": "npl",
}

# Fields that signal each query kind. Read from a query entry's own keys.
_NUMBER_FIELDS = (
    "publication_number", "application_number", "grant_number",
    "priority_number", "patent_number", "document_number", "number",
    "pub_number", "app_number", "grant_no", "publicationnumber",
)
_CITATION_FIELDS = (
    "citations", "cited_by", "citing", "forward_citations",
    "backward_citations", "citation",
)
_ASSIGNEE_FIELDS = ("assignee", "applicant", "pa", "assignees", "applicants")
_TOPIC_FIELDS = (
    "keywords", "query_terms", "terms", "term", "topic", "concept",
    "title", "abstract", "ipc", "cpc", "classification", "classifications",
)
_NPL_LANES = {"npl", "paper", "article", "technical_literature", "non_patent_literature"}

# A bare patent-number query string: leading 2-letter country code followed by
# digits (with common separators), and no boolean operators.
_BOOLEAN_RE = re.compile(r"\b(AND|OR|NOT|NEAR|WITH)\b", re.IGNORECASE)

_MODE_KINDS = {
    "number": "number", "patent_number": "number", "publication": "number",
    "publication_number": "number", "application": "number",
    "application_number": "number", "grant": "number", "grant_number": "number",
    "priority": "number", "priority_number": "number", "identifier": "number",
    "patent": "number", "id": "number", "lookup": "number", "look-up": "number",
    "topic": "topic", "keyword": "topic", "subject": "topic", "search": "topic",
    "assignee": "assignee", "applicant": "assignee", "owner": "assignee",
    "citation": "citation", "citations": "citation", "cited_by": "citation",
    "npl": "npl", "literature": "npl", "paper": "npl", "article": "npl",
    "technical_literature": "npl", "non_patent_literature": "npl",
}


def _query_string(entry):
    for key in ("string", "query", "query_string", "value", "text", "expression"):
        text = _text(entry.get(key))
        if text:
            return text
    return None


def _query_mode(entry):
    for key in ("mode", "type", "query_type", "search_mode", "intent"):
        text = _text(entry.get(key))
        if text:
            low = text.lower().replace("-", "_").replace(" ", "_")
            if low in _MODE_KINDS:
                return _MODE_KINDS[low], text
            if "number" in low or "lookup" in low or "look-up" in low:
                return "number", text
            if "topic" in low or "keyword" in low:
                return "topic", text
            if "assignee" in low or "applicant" in low:
                return "assignee", text
            if "citation" in low:
                return "citation", text
            if "npl" in low or "literature" in low or "paper" in low:
                return "npl", text
    return None, None


def _text(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_list(value):
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [v for v in value if v not in (None, "")]
    return [value]


def _lower_tokens(value):
    out = []
    for item in _as_list(value):
        if isinstance(item, dict):
            for sub in ("term", "keyword", "title", "name"):
                nested = _as_list(item.get(sub))
                out.extend(str(x).lower().strip() for x in nested if str(x).strip())
        else:
            out.append(str(item).lower().strip())
    return [t for t in out if t]


def _number_tokens(entry):
    """Collect normalized number tokens from every number-ish field and any
    patent-number-like string under ``string``. Returns normalized strings only
    (digits + optional kind code), so routing compares like with like."""
    tokens = []
    for key in _NUMBER_FIELDS:
        value = entry.get(key)
        if not value:
            continue
        for raw in _as_list(value):
            norm = normalize_identifier(raw)
            if norm.get("normalized"):
                tokens.append(norm["normalized"])
            elif norm.get("raw"):
                digits = "".join(ch for ch in str(norm["raw"]) if ch.isdigit())
                if digits:
                    tokens.append(digits)
    string = _query_string(entry)
    if _looks_like_number_string(string):
        norm = normalize_identifier(string)
        if norm.get("normalized"):
            tokens.append(norm["normalized"])
    return list(dict.fromkeys(tokens))


def _looks_like_number_string(value):
    """True when a string is essentially a patent number (with separators, kind
    code and OCR-boundary artifacts) rather than prose or an IPC/CPC code. A
    boolean expression is never a number; a bare classification code is never a
    number."""
    s = _text(value)
    if not s:
        return False
    if _BOOLEAN_RE.search(s):
        return False
    compact = re.sub(r"[\s/\-,.()\[\]{}\"]", "", s)
    digits = "".join(ch for ch in compact if ch.isdigit())
    if len(digits) < 5:
        return False
    # leading two-letter country code followed by a digit (WO/EP/US/CN/JP ...),
    # which also covers the WO merged-OCR boundary artifact (WO...PCT/US...)
    if re.match(r"^[A-Za-z]{2}\d", compact):
        return True
    # pure digits with an optional short kind-code suffix (10,123,456 B2)
    if re.match(r"^\d+[A-Za-z]?\d?$", compact):
        return True
    return False


def classify_query(entry):
    """Return ``{kind, basis, reason}`` for one query entry (dict) or string.

    Priority: number > citation > assignee > npl > topic > unknown. A query can
    carry several signals; the kind records the primary intent and ``basis``
    keeps every signal that was observed so no evidence is silently dropped.
    """
    if isinstance(entry, str):
        entry = {"string": entry}
    if not isinstance(entry, dict):
        return {"kind": "unknown", "basis": [], "reason": "query entry is not an object"}
    template = entry.get("template") or entry.get("query_template")
    if template in _TEMPLATE_KINDS:
        return {"kind": _TEMPLATE_KINDS[template], "basis": ["declared-template:%s" % template],
                "reason": "declared query template"}
    mode_kind, mode_raw = _query_mode(entry)
    if mode_kind:
        # A declared mode is authoritative; still keep observable signal basis.
        basis = ["declared-mode:%s" % mode_raw]
        if _looks_like_number_string(_query_string(entry)):
            basis.append("string_is_patent_number")
        return {"kind": mode_kind, "basis": basis,
                "reason": "query declares mode/type %s" % mode_raw}

    string = _query_string(entry)
    basis = []
    if any(_text(entry.get(k)) for k in _NUMBER_FIELDS if k in entry):
        basis.append("number_fields_present")
    if _looks_like_number_string(string):
        basis.append("string_is_patent_number")
    if basis:
        return {"kind": "number", "basis": basis, "reason": "resolves a known patent identifier"}

    if any(_text(entry.get(k)) for k in _CITATION_FIELDS if k in entry):
        return {"kind": "citation", "basis": ["citation_fields_present"],
                "reason": "citation expansion query"}

    if any(_text(entry.get(k)) for k in _ASSIGNEE_FIELDS if k in entry):
        return {"kind": "assignee", "basis": ["assignee_fields_present"],
                "reason": "assignee / applicant query"}

    lane = entry.get("lane") or entry.get("document_lane") or entry.get("document_type")
    lane = _text(lane or entry.get("target_lane"))
    lane_low = (lane or "").strip().lower().replace("-", "_").replace(" ", "_")
    npl_signal = lane_low in _NPL_LANES or bool(entry.get("doi") or entry.get("venue"))
    if npl_signal:
        return {"kind": "npl", "basis": ["non_patent_literature_signal"],
                "reason": "non-patent / technical-literature query"}

    if any(_text(entry.get(k)) for k in _TOPIC_FIELDS if k in entry):
        basis.append("topic_fields_present")
    if string and _BOOLEAN_RE.search(string):
        basis.append("boolean_expression")
    if basis:
        return {"kind": "topic", "basis": basis,
                "reason": "topic search with keyword / classification clauses"}

    return {"kind": "unknown", "basis": ["no_recognized_query_signal"],
            "reason": "query carries no recognized number/topic/citation/assignee/npl signal"}


def _terms_of(entry):
    terms = []
    for key in ("keywords", "query_terms", "terms", "term", "topic", "concept",
                "concepts", "concept_groups", "query_terms_or", "keywords_or"):
        value = entry.get(key)
        if key in ("concepts", "concept_groups") and isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    for sub in ("terms", "term", "keywords", "synonyms", "title", "name"):
                        terms.extend(_lower_tokens(item.get(sub)))
                else:
                    terms.extend(_lower_tokens(item))
        else:
            terms.extend(_lower_tokens(value))
    title = _lower_tokens(entry.get("title"))
    abstract = _lower_tokens(entry.get("abstract"))
    terms.extend(title)
    terms.extend(abstract)
    if not terms:
        raw = _query_string(entry)
        if raw:
            cleaned = re.sub(r"\b(?:AND|OR|NOT|NEAR|WITH)\b", " ", raw, flags=re.I)
            cleaned = re.sub(r"\b[A-Za-z]\d{2}[A-Za-z]\d+(?:/\d+)?\b", " ", cleaned)
            parts = [p.strip(" ()[]\"'") for p in re.split(r"[,;]+|\s{2,}", cleaned) if p.strip(" ()[]\"'")]
            if len(parts) == 1 and len(parts[0].split()) <= 6:
                terms.append(parts[0].lower())
            for part in parts:
                low = part.lower()
                if len(low) >= 3:
                    terms.append(low)
                for word in re.findall(r"[a-z0-9][a-z0-9-]{2,}", low):
                    terms.append(word)
    return [t for t in dict.fromkeys(terms) if t]


def _classification_of(entry):
    classes = []
    for key in ("ipc", "cpc", "classification", "classifications",
                "classification_prefixes", "classification_filters",
                "ipc_prefixes", "cpc_prefixes", "ipc_filters", "cpc_filters"):
        classes.extend(_lower_tokens(entry.get(key)))
    return [c for c in dict.fromkeys(classes) if c]


def _assignee_of(entry):
    assignees = []
    for key in _ASSIGNEE_FIELDS + ("assignee_filters", "applicant_filters"):
        assignees.extend(_lower_tokens(entry.get(key)))
    return [a for a in dict.fromkeys(assignees) if a]


def build_expression(entry, kind=None):
    """Build a replayable search expression in the same shape as
    ``references/query_templates.json``. Returns ``None`` when there is nothing
    observable to expand (never guesses terms)."""
    if isinstance(entry, str):
        entry = {"string": entry}
    if not isinstance(entry, dict):
        return None
    kind = kind or classify_query(entry)["kind"]

    if kind == "number":
        tokens = _number_tokens(entry)
        if tokens:
            return " OR ".join(tokens)
        string = _query_string(entry)
        return ("identifier=%s" % string) if string else None

    terms = _terms_of(entry)
    classes = _classification_of(entry)
    assignees = _assignee_of(entry)

    if kind == "topic":
        if not terms and not classes:
            return None
        parts = []
        if terms:
            parts.append("(%s)" % " OR ".join(terms))
        if classes:
            parts.append("(%s)" % " OR ".join(classes))
        if assignees:
            parts.append("(pa=(%s))" % " OR ".join(assignees))
        return " AND ".join(parts)

    if kind == "assignee":
        if not assignees:
            return None
        parts = ["(pa=(%s))" % " OR ".join(assignees)]
        if terms:
            parts.append("(%s)" % " OR ".join(terms))
        return " AND ".join(parts)

    if kind == "citation":
        string = _query_string(entry)
        citations = _lower_tokens(entry.get("citations") or entry.get("cited_by") or entry.get("citing"))
        seed = (string or None)
        if citations:
            seed = citations[0] if not seed else seed
        return ("citations=(%s)" % seed) if seed else None

    if kind == "npl":
        if not terms:
            terms = _lower_tokens(entry.get("domain") or entry.get("venue"))
        if not terms:
            return None
        return "(non-patent literature) AND (%s)" % " OR ".join(terms)

    # unknown: fall back to the raw string verbatim, nothing synthesized
    return _query_string(entry)


def target_lane_of(kind, entry):
    """Derive the retrieval lane a query targets, without inventing one."""
    lane = entry.get("lane") or entry.get("document_lane") or entry.get("document_type")
    lane_text = _text(lane)
    if lane_text:
        low = lane_text.lower().replace("-", "_").replace(" ", "_")
        if low in ("patent", "patents"):
            return "patent"
        if low in _NPL_LANES:
            return "technical_literature"
    if kind == "npl":
        return "technical_literature"
    if kind in ("number", "topic", "assignee", "citation"):
        return "patent"
    return lane_text


def annotate_query_entries(query_trace):
    """Add ``kind`` / ``expression`` / ``target_lane`` to each query entry and
    return (annotated_entries, query_plan). Pure additive: existing fields and
    ordering are preserved."""
    annotated = []
    plan = []
    for entry in query_trace:
        if not isinstance(entry, dict):
            annotated.append(entry)
            continue
        enriched = dict(entry)
        if enriched.get("query_id") in (None, "") and enriched.get("id") not in (None, ""):
            enriched["query_id"] = enriched["id"]
        kind = classify_query(entry)["kind"]
        expression = build_expression(entry, kind=kind)
        target_lane = target_lane_of(kind, entry)
        enriched["kind"] = kind
        enriched["classification_basis"] = classify_query(entry)["basis"]
        if expression:
            enriched["expression"] = expression
        if target_lane:
            enriched["target_lane"] = target_lane
        annotated.append(enriched)
        plan.append({
            "query_id": entry.get("query_id"),
            "kind": kind,
            "expression": expression,
            "target_lane": target_lane,
            "source": _text(entry.get("source") or entry.get("source_library")
                            or entry.get("library") or entry.get("source_name")),
            "source_version": _text(entry.get("source_version") or entry.get("version")),
            "date": _text(entry.get("date") or entry.get("query_date") or entry.get("observed_on")),
            "basis": classify_query(entry)["basis"],
        })
    return annotated, plan


def _candidate_numbers(candidate):
    ids = candidate.get("identifiers") or {}
    tokens = []
    for key, value in ids.items():
        if key == "_alias_sources" or not isinstance(value, dict):
            continue
        norm = value.get("normalized")
        if norm:
            tokens.append(norm)
    return tokens


def _digits_only(token):
    return "".join(ch for ch in str(token) if ch.isdigit())


def _number_match(query_tokens, candidate_tokens):
    for q in query_tokens:
        qd = _digits_only(q)
        for c in candidate_tokens:
            cd = _digits_only(c)
            if not qd or not cd:
                continue
            if qd == cd or (len(qd) >= 5 and (qd in cd or cd in qd)):
                return True
    return False


def route_candidates(candidates, annotated_queries):
    """Return a list aligned with ``candidates`` of
    ``{query_ids, basis}`` — which query(ies) can explain each row.

    * number query -> candidate identifiers whose normalized digits match;
    * npl query  -> candidate in the technical-literature lane;
    * topic / assignee query -> matched terms / classification overlap, else a
      declared-lane match when the query has no terms (no overlap -> ``[]``).
    """
    route = []
    for candidate in candidates:
        lane = (candidate.get("document_lane") or {}).get("value")
        rel = candidate.get("relevance") or {}
        matched = {str(t).lower() for t in (rel.get("matched_terms") or [])}
        classes = {str(t).lower() for t in (rel.get("classification") or [])}
        cand_nums = _candidate_numbers(candidate)
        query_ids = []
        basis = []
        for q in annotated_queries:
            if not isinstance(q, dict):
                continue
            qid = q.get("query_id")
            kind = q.get("kind") or classify_query(q)["kind"]
            if kind == "number":
                qnums = _number_tokens(q)
                if qnums and _number_match(qnums, cand_nums):
                    query_ids.append(qid)
                    basis.append("number:%s" % qid)
            elif kind == "npl":
                if lane == "technical_literature":
                    query_ids.append(qid)
                    basis.append("npl-lane:%s" % qid)
            elif kind in ("topic", "assignee"):
                terms = {t.lower() for t in _terms_of(q)}
                clazz = {c.lower() for c in _classification_of(q)}
                if terms and (matched & terms):
                    query_ids.append(qid)
                    basis.append("term-overlap:%s" % qid)
                elif clazz and (classes & clazz):
                    query_ids.append(qid)
                    basis.append("classification-overlap:%s" % qid)
                elif not terms and not clazz and q.get("target_lane") and lane == q.get("target_lane"):
                    query_ids.append(qid)
                    basis.append("lane-only:%s" % qid)
            # citation queries are a recall aid, not a result-explainer: no route
        route.append({"query_ids": query_ids, "basis": basis})
    return route


def query_plan_for(query_trace):
    """Convenience: derive annotated entries + plan without changing the trace."""
    annotated, plan = annotate_query_entries(query_trace)
    return annotated, plan