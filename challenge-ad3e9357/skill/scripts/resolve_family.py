#!/usr/bin/env python3
"""Deterministic patent-family resolution.

Family scope is only ever derived from identifiers that actually exist in the
case payload. Keyword / title / topic overlap NEVER merges records. Every
assignment carries the evidence string and a confidence tag, and an unresolved
record stays ``unknown`` with a human-review recommendation.

Family vocabulary (documented in references/family_rules.md):
  observed_link   - an explicit link supplied by an authorized source
  simple_family   - records sharing at least one identical priority document
  extended_family - two or more simple families joined through a shared document
  unknown         - no defensible relation in the supplied material
"""
from __future__ import annotations

from common import extract_identifiers

FAMILY_SCOPES = ("observed_link", "simple_family", "extended_family", "unknown")


def _priority_key(identifiers):
    prio = identifiers.get("priority_number")
    if not prio or not prio.get("normalized"):
        return None
    # A priority key ignores the trailing kind code (A1/B1 is not part of the
    # priority document identity).
    norm = prio["normalized"]
    kind = prio.get("kind_code")
    if kind and norm.endswith(kind):
        norm = norm[: -len(kind)]
    return norm


def _explicit_link(record):
    for key in ("family_id", "docdb_family_id", "simple_family_id", "family"):
        value = record.get(key) if isinstance(record, dict) else None
        if value not in (None, "", [], {}):
            return str(value), key
    return None, None


def resolve(records):
    """Return ``(rows, diagnostics)`` for the supplied records.

    ``rows`` is one dict per input record with keys:
      index, family_id, family_scope, family_evidence, members_observed,
      family_confidence, scope_unknown, human_review.
    """
    prepared = []
    for index, record in enumerate(records):
        identifiers = extract_identifiers(record)
        explicit_id, explicit_key = _explicit_link(record)
        prepared.append(
            {
                "index": index,
                "identifiers": identifiers,
                "priority_key": _priority_key(identifiers),
                "explicit_id": explicit_id,
                "explicit_key": explicit_key,
                "record": record,
            }
        )

    # 1. explicit links supplied by an authorized source (highest confidence)
    explicit_groups = {}
    for item in prepared:
        if item["explicit_id"] is not None:
            explicit_groups.setdefault(item["explicit_id"], []).append(item)

    # 2. simple families by identical priority document
    priority_groups = {}
    for item in prepared:
        if item["priority_key"]:
            priority_groups.setdefault(item["priority_key"], []).append(item)

    # Detect disagreement between an explicit family link and shared priority.
    # Keep row-level evidence unchanged, but surface the conflict for review.
    explicit_priority_conflicts = []
    for item in prepared:
        if item["explicit_id"] is None or item["priority_key"] is None:
            continue
        peers = priority_groups.get(item["priority_key"], [])
        explicit_ids = sorted({peer["explicit_id"] for peer in peers if peer["explicit_id"] is not None})
        if len(explicit_ids) > 1:
            explicit_priority_conflicts.append({
                "record_index": item["index"],
                "priority_document": item["priority_key"],
                "explicit_family_ids": explicit_ids,
                "record_explicit_family_id": item["explicit_id"],
            })

    # 3. extended families: join simple families through a document that carries
    #    two or more priority documents (real INPADOC-style union, evidence only).
    parent = {}

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for key in priority_groups:
        parent.setdefault(key, key)
    multi_priority_joins = []
    for item in prepared:
        record = item["record"]
        prios = []
        if isinstance(record, dict):
            for field in ("priority_numbers", "priorities", "priority_documents"):
                value = record.get(field)
                if isinstance(value, list):
                    for raw in value:
                        from common import normalize_identifier

                        norm = normalize_identifier(raw, kind_hint="priority")
                        if norm and norm["normalized"]:
                            key = norm["normalized"]
                            kind = norm.get("kind_code")
                            if kind and key.endswith(kind):
                                key = key[: -len(kind)]
                            prios.append(key)
        if len(prios) >= 2:
            union(prios[0], prios[1])
            multi_priority_joins.append(prios)

    rows = []
    for item in prepared:
        row = {
            "index": item["index"],
            "family_id": None,
            "family_scope": "unknown",
            "family_evidence": [],
            "members_observed": 0,
            "family_confidence": "low",
            "scope_unknown": True,
            "human_review": "recommended",
        }
        if item["explicit_id"] is not None:
            group = explicit_groups[item["explicit_id"]]
            row["family_id"] = "L-" + _slug(item["explicit_id"])
            row["family_scope"] = "observed_link"
            row["family_evidence"].append(
                "explicit %s from case payload: %s" % (item["explicit_key"], item["explicit_id"])
            )
            row["members_observed"] = len(group)
            row["family_confidence"] = "medium"
            row["scope_unknown"] = False
            row["human_review"] = "optional"
        elif item["priority_key"]:
            root = find(item["priority_key"])
            group = priority_groups[item["priority_key"]]
            if len(group) >= 2 or root != item["priority_key"]:
                scope = "simple_family"
                evidence = ["shared priority document: " + item["priority_key"]]
                if root != item["priority_key"]:
                    scope = "extended_family"
                    evidence.append(
                        "joined to extended family via a document carrying multiple priority documents"
                    )
                confidence = "medium"
                unknown = False
                review = (
                    "recommended: observed links are not an exhaustive family and do "
                    "not prove equal claim scope"
                )
            else:
                # A unique priority document proves nothing about family scope;
                # fail closed instead of implying a family that was not observed.
                scope = "unknown"
                evidence = [
                    "unique priority document in the supplied corpus: " + item["priority_key"],
                    "no other member observed; family scope not established",
                ]
                confidence = "low"
                unknown = True
                review = (
                    "required: only one record carries this priority; a family cannot "
                    "be grounded in the supplied source"
                )
            row["family_id"] = "F-" + _slug(root)
            row["family_scope"] = scope
            row["family_evidence"] = evidence
            row["members_observed"] = len(group)
            row["family_confidence"] = confidence
            row["scope_unknown"] = unknown
            row["human_review"] = review
        else:
            row["family_evidence"].append(
                "no priority document or explicit family link in the supplied record"
            )
            row["human_review"] = (
                "required: cannot ground a family relation in the supplied source"
            )
        rows.append(row)

    diagnostics = {
        "explicit_link_groups": len(explicit_groups),
        "simple_family_groups": len(priority_groups),
        "extended_family_joins": len(multi_priority_joins),
        "explicit_priority_conflicts": explicit_priority_conflicts,
        "unresolved_records": sum(1 for r in rows if r["family_scope"] == "unknown"),
        "note": (
            "Counts are over the supplied corpus only. The frozen scope states that "
            "observed links are not exhaustive families and not equal claim scope; "
            "members not present in the corpus are never invented."
        ),
    }
    return rows, diagnostics


def _slug(value):
    return "".join(ch for ch in str(value) if ch.isalnum()).upper() or "UNKNOWN"
