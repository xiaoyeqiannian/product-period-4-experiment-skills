#!/usr/bin/env python3
"""Deterministic patent-family resolution.

Family scope is only ever derived from identifiers that actually exist in the
case payload. Keyword / title / topic overlap NEVER merges records. Every
assignment carries the evidence string and a confidence tag, and an unresolved
record stays ``unknown`` with a human-review recommendation.

Family vocabulary (documented in references/family_rules.md):
  observed_link   - an explicit link supplied by an authorized source
                    (family id, related application, shared observed
                    application number, family member reference)
  simple_family   - records sharing at least one identical priority document
  extended_family - two or more simple families joined through a shared document
                    carrying multiple priority documents
  unknown         - no defensible relation in the supplied material
"""
from __future__ import annotations

from common import extract_identifiers, normalize_identifier

FAMILY_SCOPES = ("observed_link", "simple_family", "extended_family", "unknown")


def _priority_norm(raw):
    if isinstance(raw, dict):
        raw = raw.get("number") or raw.get("priority_number") or raw.get("document_number") \
            or raw.get("application_number") or raw.get("value")
    if raw in (None, "", [], {}):
        return None
    norm = normalize_identifier(raw, kind_hint="priority")
    if not norm or not norm.get("normalized"):
        return None
    key = norm["normalized"]
    kind = norm.get("kind_code")
    if kind and key.endswith(kind):
        key = key[: -len(kind)]
    return key


def _priority_keys(record, identifiers):
    keys = []
    primary = identifiers.get("priority_number") if isinstance(identifiers, dict) else None
    if isinstance(primary, dict):
        norm = primary.get("normalized")
        if norm:
            kind = primary.get("kind_code")
            if kind and norm.endswith(kind):
                norm = norm[: -len(kind)]
            keys.append(norm)
    if isinstance(record, dict):
        for field in ("priority_numbers", "priorities", "priority_documents"):
            value = record.get(field)
            if isinstance(value, list):
                for raw in value:
                    key = _priority_norm(raw)
                    if key:
                        keys.append(key)
            elif value not in (None, "", [], {}):
                key = _priority_norm(value)
                if key:
                    keys.append(key)
    return list(dict.fromkeys(keys))


def _explicit_link(record):
    for key in ("family_id", "docdb_family_id", "simple_family_id", "family"):
        value = record.get(key) if isinstance(record, dict) else None
        if value not in (None, "", [], {}):
            return str(value), key
    return None, None


def _digits(value):
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def _identifier_tokens(record):
    """Return document/application tokens that can connect observed records."""
    tokens = []
    if not isinstance(record, dict):
        return tokens
    ids = extract_identifiers(record)
    for field in ("application_number", "publication_number", "grant_number"):
        norm = ids.get(field)
        if isinstance(norm, dict) and norm.get("normalized"):
            base = norm["normalized"]
            kind = norm.get("kind_code")
            if kind and base.endswith(kind):
                base = base[: -len(kind)]
            if field == "application_number":
                tokens.append("app:" + base)
            else:
                tokens.append("doc:" + base)
    # Related applications declared by this record connect to any record whose
    # application number matches (observed link, not an official family).
    related = record.get("related_applications")
    if isinstance(related, list):
        for item in related:
            if isinstance(item, dict):
                app = item.get("application_number") or item.get("number")
                relation = item.get("relation")
            else:
                app = item
                relation = None
            norm = normalize_identifier(app, kind_hint="application") if app else None
            if norm and norm.get("normalized"):
                base = norm["normalized"]
                kind = norm.get("kind_code")
                if kind and base.endswith(kind):
                    base = base[: -len(kind)]
                tokens.append("app:" + base)
                tokens.append(("related:" + str(relation or "related") + ":" + base))
    # Family member references (observed document numbers) link to matching records.
    members = record.get("family_members") or record.get("related_documents")
    if isinstance(members, list):
        for item in members:
            raw = item.get("document_number") or item.get("number") or item.get("publication_number") \
                if isinstance(item, dict) else item
            norm = normalize_identifier(raw) if raw else None
            if norm and norm.get("normalized"):
                base = norm["normalized"]
                kind = norm.get("kind_code")
                if kind and base.endswith(kind):
                    base = base[: -len(kind)]
                tokens.append("doc:" + base)
    return tokens


def resolve(records):
    """Return ``(rows, diagnostics)`` for the supplied records."""
    prepared = []
    for index, record in enumerate(records):
        identifiers = extract_identifiers(record)
        explicit_id, explicit_key = _explicit_link(record)
        priority_keys = _priority_keys(record, identifiers)
        prepared.append(
            {
                "index": index,
                "identifiers": identifiers,
                "priority_key": priority_keys[0] if priority_keys else None,
                "priority_keys": priority_keys,
                "explicit_id": explicit_id,
                "explicit_key": explicit_key,
                "observed_tokens": _identifier_tokens(record),
                "record": record,
            }
        )

    # 1. explicit family-id links supplied by an authorized source.
    explicit_groups = {}
    for item in prepared:
        if item["explicit_id"] is not None:
            explicit_groups.setdefault(item["explicit_id"], []).append(item)

    # 1b. observed links via shared/related application or document tokens.
    token_groups = {}
    for item in prepared:
        for token in set(item["observed_tokens"]):
            token_groups.setdefault(token, []).append(item)
    observed_groups = {}
    for token, members in token_groups.items():
        if len({m["index"] for m in members}) < 2:
            continue
        if token.startswith("app:"):
            gid = "app:" + token[4:]
        elif token.startswith("doc:"):
            gid = "doc:" + token[4:]
        else:
            gid = token
        # Collapse related:<relation>:<app> tokens into the same app group.
        if token.startswith("related:"):
            parts = token.split(":", 2)
            gid = "app:" + parts[2] if len(parts) == 3 else token
        observed_groups.setdefault(gid, {})
        for member in members:
            observed_groups[gid][member["index"]] = member
    observed_groups = {k: list(v.values()) for k, v in observed_groups.items()}

    # 2. simple families by identical priority document.
    priority_groups = {}
    for item in prepared:
        for key in item["priority_keys"]:
            priority_groups.setdefault(key, []).append(item)

    # Detect disagreement between an explicit family link and shared priority.
    explicit_priority_conflicts = []
    for item in prepared:
        if item["explicit_id"] is None:
            continue
        for pkey in item["priority_keys"]:
            peers = priority_groups.get(pkey, [])
            explicit_ids = sorted({peer["explicit_id"] for peer in peers if peer["explicit_id"] is not None})
            if len(explicit_ids) > 1:
                explicit_priority_conflicts.append({
                    "record_index": item["index"],
                    "priority_document": pkey,
                    "explicit_family_ids": explicit_ids,
                    "record_explicit_family_id": item["explicit_id"],
                })

    # 3. extended families: join simple families through a document carrying
    #    two or more priority documents (evidence-only union).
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
        prios = item["priority_keys"]
        for key in prios:
            parent.setdefault(key, key)
        if len(prios) >= 2:
            for key in prios[1:]:
                union(prios[0], key)
            multi_priority_joins.append(prios)

    # Members observed in each unioned priority component.
    root_members = {}
    root_keys = {}
    for key in priority_groups:
        root = find(key)
        root_keys.setdefault(root, set()).add(key)
        for member in priority_groups[key]:
            root_members.setdefault(root, {})[member["index"]] = member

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
        elif item["observed_tokens"]:
            # Find the largest observed-link group containing this record.
            best = None
            for gid, members in observed_groups.items():
                indexes = {m["index"] for m in members}
                if item["index"] in indexes:
                    if best is None or len(indexes) > len(best[1]):
                        best = (gid, indexes)
            if best and len(best[1]) >= 2:
                gid, indexes = best
                row["family_id"] = "L-" + _slug(gid)
                row["family_scope"] = "observed_link"
                relation_bits = []
                for member in observed_groups.get(gid, []):
                    for rel in (member["record"].get("related_applications") or []) \
                            if isinstance(member["record"], dict) else []:
                        if isinstance(rel, dict) and rel.get("relation"):
                            relation_bits.append(str(rel.get("relation")))
                row["family_evidence"].append(
                    "observed link from supplied record identifiers: " + gid
                    + (("; related_application relations: " + ", ".join(sorted(set(relation_bits)))) if relation_bits else "")
                )
                row["members_observed"] = len(indexes)
                row["family_confidence"] = "medium"
                row["scope_unknown"] = False
                row["human_review"] = "optional"
            elif item["priority_key"]:
                pass  # fall through to priority logic below
        if row["family_scope"] == "unknown" and item["priority_key"]:
            primary = item["priority_key"]
            root = find(primary)
            group = root_members.get(root, {})
            keys = root_keys.get(root, {primary})
            if len(group) >= 2 or len(keys) > 1:
                scope = "extended_family" if len(keys) > 1 else "simple_family"
                evidence = ["shared priority document: " + primary]
                if len(item["priority_keys"]) > 1:
                    evidence.append(
                        "record carries multiple priority documents: " + ", ".join(item["priority_keys"])
                    )
                if scope == "extended_family":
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
                scope = "unknown"
                evidence = [
                    "unique priority document in the supplied corpus: " + primary,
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
        elif row["family_scope"] == "unknown":
            row["family_evidence"].append(
                "no priority document or explicit family link in the supplied record"
            )
            row["human_review"] = (
                "required: cannot ground a family relation in the supplied source"
            )
        rows.append(row)

    diagnostics = {
        "explicit_link_groups": len(explicit_groups),
        "observed_application_or_document_link_groups": len(observed_groups),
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
