#!/usr/bin/env python3
"""Write an early, contract-compliant scaffold for a manuscript-review result.json.

Usage:
    python3 <skill-dir>/scripts/build_scaffold.py --input /input \
        --out /app/output/result.json [--force] [--json]

Resolve <skill-dir> to the directory that contains SKILL.md (commonly
/skills/weekly-skill). Without --out the script detects output_path/result_path
in case.json or a /app|/workspace|/tmp json path in task.md, else uses
/app/output/result.json.

The scaffold is an honest starting point, not a review: it copies the exact
case_id, keeps every field required by the runtime output_contract (read from
/input/case.json, fenced JSON blocks in /input/task.md, and schema-like JSON
files under /input), seeds coverage entries for declared review facets as
"not checked", records the files seen, and writes an uncertainty/change note
where the contract permits. It refuses to overwrite an existing parseable
result.json unless --force is passed, so later work is never clobbered by an
accidental re-run.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
FENCE_RE = re.compile(r"```(?:json|jsonc)?\s*\n(.*?)```", re.S | re.I)
PATH_RE = re.compile(r"(/(?:app|workspace|tmp)/[A-Za-z0-9_./-]+\.json)")
FACET_HEADING = re.compile(
    r"(review\s+facets?|review\s+questions?|required\s+checks?|task[- ]specific\s+facets?|"
    r"facet\s+questions?|please\s+(answer|check|review)|must\s+answer|"
    r"审查面|审查维度|审查要点|审查问题|检查项|检查要点|需要覆盖|必须覆盖|"
    r"需要回答|请回答|请检查|请重点|重点审查|重点检查|特别检查)",
    re.I,
)
BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)、]|[（(]\d+[)）])\s+(.+?)\s*$")
OPEN_MARKERS = (
    "开放契约", "允许追加", "可追加", "允许增加", "可以追加", "允许额外",
    "允许额外字段", "可以包含额外字段", "可包含额外字段", "允许附加字段",
    "允许自行添加", "可自行添加字段", "支持额外字段", "额外字段可选", "附加字段可选",
    "open contract", "extra fields are allowed", "additional fields are allowed",
    "may include extra", "may add extra", "additional fields permitted",
    "extra fields permitted", "additional fields may be included",
    "extra fields optional", "additional fields optional",
)
RESTRICTED_MARKERS = (
    "受限契约", "只允许", "仅允许", "只输出", "仅输出", "只需输出", "仅需输出",
    "不得增加", "不得添加", "不得加入", "不得扩展", "不得包含", "不得出现",
    "不得有额外", "不得有其他", "不允许", "不允许多余", "不允许额外",
    "禁止增加", "禁止添加", "禁止额外", "禁止出现", "不要增加", "不要添加",
    "不要输出其他", "不要包含其他", "不要有额外", "不要多余", "不要附带",
    "不可增加", "不可添加", "不可包含", "不能增加", "不能添加", "不能包含",
    "no extra fields", "no additional fields", "no other fields", "no extra keys",
    "no additional keys", "do not add", "must not add", "must not include",
    "must not contain", "not allowed", "forbidden", "restricted contract",
    "only these fields", "only the following fields", "only the listed fields",
    "only these top-level", "restricted to these fields", "nothing else",
    "strict output contract",
)

STANDARD_OPEN_FIELDS = [
    "case_id", "status", "scope", "source_inventory", "findings",
    "claim_evidence_matrix", "section_delivery_matrix", "coverage",
    "uncertainty", "change_log",
]
CANONICAL_COVERAGE = [
    "事实核验", "引用支持", "方法设计", "统计报告", "论证链",
    "学术规范/章节衔接", "跨章节主张—证据对应",
]
FACET_KEYS = (
    "review_facets", "facets", "review_questions", "required_checks",
    "required_facets", "checks", "task_facets",
)
FINDINGS_NAMES = ("findings", "issues", "problems", "review_items", "items")
COVERAGE_NAMES = ("coverage", "facet_reviews", "facets", "checks", "review_facets")
STATUS_NAMES = ("status", "verdict", "overall_status", "review_status")
PARTIAL_TOKENS = ("partial", "pending", "in_progress", "in-progress", "draft", "todo", "待复核", "未检查", "partially_complete")
UNCHECKED_TOKENS = ("未检查", "pending", "unchecked", "not_checked", "notchecked", "todo", "not_started", "待复核", "unreviewed")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().casefold()


def clean_facet(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    return re.sub(r"\s+", " ", text).strip(" \t-:：;；,，")


def _identifier_list(value):
    if not isinstance(value, list):
        return None
    items = [item.strip() for item in value if isinstance(item, str) and item.strip()]
    if not items or not all(FIELD_NAME.match(item) for item in items):
        return None
    return items


def _contract_spec(raw):
    """Return {'required': [...], 'allowed': [...], 'schema': dict|None} when parseable."""
    if isinstance(raw, list):
        fields = _identifier_list(raw)
        return {"required": fields, "allowed": fields, "schema": None} if fields else None
    if not isinstance(raw, dict):
        return None
    schema = raw if ("properties" in raw or "$schema" in raw or raw.get("type") == "object") else None
    required = _identifier_list(raw.get("required"))
    allowed = None
    properties = raw.get("properties")
    if isinstance(properties, dict) and properties:
        candidates = [key for key in properties if isinstance(key, str) and FIELD_NAME.match(key)]
        if candidates:
            allowed = candidates
    for key in ("fields", "allowed_fields", "top_level_fields", "output_fields"):
        candidates = _identifier_list(raw.get(key))
        if candidates:
            if required is None:
                required = candidates
            if allowed is None:
                allowed = candidates
    if required is None and allowed is not None:
        required = allowed
    if allowed is None and required is not None:
        allowed = required
    if required is None and allowed is None:
        return None
    return {"required": required or [], "allowed": allowed or required or [], "schema": schema}


KNOWN_CONTRACT_FIELDS = {
    "case_id", "id", "status", "verdict", "overall_status", "review_status",
    "scope", "source_inventory", "findings", "issues", "problems", "review_items",
    "items", "claim_evidence_matrix", "section_delivery_matrix", "coverage",
    "checks", "facet_reviews", "facets", "review_facets", "uncertainty",
    "limitations", "limits", "change_log", "summary", "report", "review",
    "notes", "note", "answer", "answers", "conclusion", "overall", "results",
    "references", "sources", "method", "methods", "evidence", "tasks", "questions",
}
CORE_RESTRICTED_FIELDS = ["case_id", "status", "findings", "coverage", "uncertainty"]


def _prose_contract_fields(text):
    """Extract a contiguous top-level field list from prose.

    Prose contracts usually list the field names in one sentence or line (for
    example "fields: case_id, status, findings, coverage, uncertainty").  Scan
    sentence/line-sized segments and keep the segment with the most known field
    names, so ordinary words such as "review" in the task sentence are not
    mistaken for top-level fields.
    """
    if not text:
        return []
    import re as _re

    segments = [seg.strip() for seg in _re.split(r"[\n。;；]|(?<=[.!?])\s+", text) if seg.strip()]
    best = []
    best_score = 0
    for segment in segments:
        found = []
        seen = set()
        for token in _re.findall(r"[A-Za-z_][A-Za-z0-9_]*", segment):
            if token in KNOWN_CONTRACT_FIELDS and token not in seen:
                seen.add(token)
                found.append(token)
        # Prefer segments that explicitly talk about fields/keys/输出契约.
        bonus = 1 if _re.search(r"(field|key|contract|字段|输出|返回|result)", segment, _re.I) else 0
        score = len(found) + bonus
        if len(found) >= 2 and (set(found) & set(CORE_RESTRICTED_FIELDS)) and score > best_score:
            best = found
            best_score = score
    return best


def _notes_from(obj) -> list:
    notes = []
    if isinstance(obj, dict):
        for key in ("contract_note", "output_contract_note", "note", "notes", "description"):
            value = obj.get(key)
            if isinstance(value, str):
                notes.append(value)
    return notes


def _parse_contract_block(block):
    """Return (contract_raw, note, extra_dict) if a fenced JSON value is a contract."""
    if isinstance(block, dict) and "output_contract" in block:
        return block["output_contract"], " ".join(_notes_from(block)), block
    if isinstance(block, dict):
        keys = {str(k) for k in block.keys()}
        if keys & {"properties", "required", "fields", "allowed_fields", "top_level_fields", "output_fields", "output_schema"}:
            return block, " ".join(_notes_from(block)), block
    if isinstance(block, list) and _identifier_list(block):
        return block, "", None
    return None, "", None


def parse_task_markdown(text: str):
    """Find contract-like fenced JSON blocks and heuristic facet lists in task.md."""
    contract_candidates = []
    facets = []
    meta = {}
    for match in FENCE_RE.finditer(text or ""):
        raw = match.group(1).strip()
        try:
            block = json.loads(raw)
        except Exception:  # noqa: BLE001
            continue
        before = text[max(0, match.start() - 300):match.start()].lower()
        parsed, note, extra = _parse_contract_block(block)
        if parsed is not None and (
            "output_contract" in before
            or "output contract" in before
            or "输出字段" in before
            or "输出契约" in before
            or isinstance(block, dict) and "output_contract" in block
            or isinstance(block, dict) and ("properties" in block or "fields" in block)
        ):
            contract_candidates.append({"raw": parsed, "note": note, "source": "task.md"})
        container = extra if isinstance(extra, dict) else block if isinstance(block, dict) else None
        if isinstance(container, dict):
            for key in FACET_KEYS:
                value = container.get(key)
                if isinstance(value, list):
                    items = [clean_facet(item) for item in value if isinstance(item, str) and item.strip()]
                    if items:
                        facets.extend(items)
            for key in ("finding_types", "issue_types", "types", "severity_levels", "severities", "status_values", "statuses", "coverage_states"):
                if isinstance(container.get(key), list):
                    meta.setdefault(key, container[key])

    heuristic = []
    lines = (text or "").splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        stripped = line.lstrip("#").strip().strip("*").strip()
        if stripped and FACET_HEADING.search(stripped) and len(stripped) <= 120:
            cursor = index + 1
            collected = []
            while cursor < len(lines):
                candidate = lines[cursor]
                if not candidate.strip():
                    if collected:
                        break
                    cursor += 1
                    continue
                if candidate.lstrip().startswith(("#", "```")):
                    break
                bullet = BULLET_RE.match(candidate)
                if bullet:
                    item = clean_facet(bullet.group(1))
                    if item and len(item) <= 240:
                        collected.append(item)
                    cursor += 1
                    continue
                if collected:
                    break
                cursor += 1
            if collected:
                heuristic.extend(collected)
                index = cursor
                continue
        index += 1
    seen = set()
    declarative = []
    for item in facets:
        key = norm(item)
        if key and key not in seen:
            seen.add(key)
            declarative.append(item)
    heur = []
    for item in heuristic:
        key = norm(item)
        if key and key not in seen:
            seen.add(key)
            heur.append(item)
    return contract_candidates, declarative, heur, meta


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _is_schema_contract(obj) -> bool:
    if not isinstance(obj, dict):
        return False
    properties = obj.get("properties")
    if not isinstance(properties, dict) or not properties:
        return False
    if "$schema" in obj or obj.get("type") == "object":
        return True
    keys = {str(k) for k in properties}
    return bool(keys & {"case_id", "findings", "issues", "coverage", "status"})


def collect_inputs(input_dir: Path, case_path: Path | None, task_path: Path | None):
    case = _load_json(case_path) if case_path and case_path.is_file() else None
    if not isinstance(case, dict):
        case = {}
    task_text = ""
    if task_path and task_path.is_file():
        try:
            task_text = task_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            task_text = ""
    task_contracts, task_facets, task_heuristic, task_meta = parse_task_markdown(task_text)
    schema_files = []
    seen_paths = {p.resolve() for p in (case_path, task_path) if p}
    if input_dir and input_dir.is_dir():
        for path in sorted(input_dir.rglob("*.json")):
            if not path.is_file() or path.resolve() in seen_paths:
                continue
            name = path.name.lower()
            obj = _load_json(path)
            if _is_schema_contract(obj) or ("schema" in name or "contract" in name) and isinstance(obj, dict) and obj.get("properties"):
                schema_files.append({"raw": obj, "source": path.relative_to(input_dir).as_posix()})
    return case, task_text, task_contracts, task_facets, task_heuristic, task_meta, schema_files


def collect_facets(case: dict, extra_dicts: list) -> list:
    found = []
    for container in [case] + [d for d in extra_dicts if isinstance(d, dict)]:
        for key in FACET_KEYS:
            value = container.get(key)
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and item.strip():
                        found.append(clean_facet(item))
    # schema property named facets/facet_reviews with enum items can declare facets
    for container in [case] + [d for d in extra_dicts if isinstance(d, dict)]:
        props = container.get("properties") if isinstance(container, dict) else None
        if not isinstance(props, dict):
            continue
        for key in ("facet_reviews", "facets", "review_facets"):
            prop = props.get(key)
            if not isinstance(prop, dict):
                continue
            items = prop.get("items")
            if isinstance(items, dict) and isinstance(items.get("properties"), dict):
                for sub in items["properties"].values():
                    if isinstance(sub, dict) and isinstance(sub.get("enum"), list) and len(sub.get("enum", [])) <= 12:
                        for candidate in sub["enum"]:
                            if isinstance(candidate, str) and len(candidate) <= 120 and not FIELD_NAME.match(candidate):
                                found.append(clean_facet(candidate))
    out = []
    seen = set()
    for item in found:
        key = norm(item)
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def collect_vocab(case: dict, extra_dicts: list) -> dict:
    vocab = {}
    for container in [case] + [d for d in extra_dicts if isinstance(d, dict)]:
        if not isinstance(container, dict):
            continue
        for key, targets in (
            ("finding_types", ("type", "issue_type", "finding_type")),
            ("issue_types", ("type", "issue_type", "finding_type")),
            ("types", ("type", "issue_type", "finding_type")),
            ("severity_levels", ("severity",)),
            ("severities", ("severity",)),
            ("status_values", ("status",)),
            ("statuses", ("status",)),
            ("finding_statuses", ("status",)),
            ("coverage_states", ("state",)),
        ):
            value = container.get(key)
            if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
                for target in targets:
                    vocab.setdefault(target, value)
    return vocab


def collect_schema_enums(schema, vocab: dict):
    if not isinstance(schema, dict):
        return
    props = schema.get("properties")
    if not isinstance(props, dict):
        return
    for name, spec in props.items():
        if not isinstance(spec, dict):
            continue
        enum = spec.get("enum")
        if isinstance(enum, list) and enum:
            vocab.setdefault(str(name), [v for v in enum if isinstance(v, (str, int, float, bool))])
        if spec.get("type") == "array" and isinstance(spec.get("items"), dict):
            item_props = spec["items"].get("properties")
            if isinstance(item_props, dict):
                for sub_name, sub_spec in item_props.items():
                    if isinstance(sub_spec, dict) and isinstance(sub_spec.get("enum"), list):
                        vocab.setdefault(str(sub_name), list(sub_spec["enum"]))


def restricted_contract(case: dict, extra_dicts: list, task_text: str, raw_contract) -> bool:
    notes = []
    notes.extend(_notes_from(case))
    for container in extra_dicts:
        notes.extend(_notes_from(container))
        if isinstance(container, dict) and container.get("additionalProperties") is False:
            return True
        if isinstance(container, dict) and container.get("additionalProperties") is True:
            return False
    if isinstance(raw_contract, dict):
        if raw_contract.get("additionalProperties") is False:
            return True
        if raw_contract.get("additionalProperties") is True:
            return False
    for value in (case.get("contract_note"), case.get("output_contract_note"), task_text or ""):
        if isinstance(value, str):
            notes.append(value)
    joined = " ".join(notes)
    lowered = joined.lower()
    has_open = any(marker in lowered for marker in OPEN_MARKERS)
    has_restricted = any(marker in lowered for marker in RESTRICTED_MARKERS)
    whole_case = json.dumps(case, ensure_ascii=False).lower() if case else ""
    if not has_open and not has_restricted:
        has_open = any(m in whole_case for m in ("开放契约", "open contract"))
        has_restricted = any(m in whole_case for m in ("受限契约", "restricted contract"))
    # Restriction markers are negation phrases ("不得增加额外字段"); when a
    # note contains both a permissive and a restrictive phrase, fail safe to
    # the restricted interpretation. Only an explicit additionalProperties:
    # true schema (handled above) overrides it.
    if has_restricted:
        return True
    if isinstance(raw_contract, list) and not has_open:
        return True
    return False


def _pick_string(enum, preferred):
    for token in preferred:
        for value in enum:
            if isinstance(value, str) and value.casefold() == token.casefold():
                return value
    return enum[0] if enum else ""


def _minimal_value(name: str, spec, vocab: dict, case_id):
    spec = spec if isinstance(spec, dict) else {}
    if "default" in spec:
        return spec["default"]
    enum = spec.get("enum")
    if isinstance(enum, list) and enum:
        if name in ("status", "verdict", "overall_status", "review_status"):
            return _pick_string(enum, PARTIAL_TOKENS)
        return enum[0]
    if name in vocab and vocab[name]:
        if name in ("type", "issue_type", "finding_type"):
            return vocab[name][0]
        if name in ("severity",):
            return vocab[name][0]
    prop_type = spec.get("type")
    if isinstance(prop_type, list):
        prop_type = next((t for t in prop_type if t != "null"), "null")
    if name == "case_id":
        return case_id if case_id is not None else ""
    if name in STATUS_NAMES:
        if name in vocab and vocab[name]:
            return _pick_string(vocab[name], PARTIAL_TOKENS)
        return "partial"
    if prop_type == "array":
        return []
    if prop_type == "object":
        out = {}
        sub_required = spec.get("required") or []
        sub_props = spec.get("properties") or {}
        for sub in sub_required:
            out[sub] = _minimal_value(sub, sub_props.get(sub, {}), vocab, case_id)
        return out
    if prop_type == "string":
        return ""
    if prop_type in ("integer", "number"):
        return 0
    if prop_type == "boolean":
        return False
    if prop_type == "null":
        return None
    if name in FINDINGS_NAMES:
        return []
    if name in ("scope",):
        return {"files": [], "sections": [], "limitations": []}
    if name in ("uncertainty", "limitations", "limits"):
        return []
    # Unknown bare-list field whose type is not declared: a string is the
    # safest placeholder for narrative fields and still valid JSON.
    return ""


def _facet_entry(facet: str, item_spec, vocab: dict) -> dict:
    entry = {}
    spec = item_spec if isinstance(item_spec, dict) else {}
    props = spec.get("properties") if isinstance(spec.get("properties"), dict) else {}
    prop_names = list(props.keys()) if props else ["item", "state", "reason"]
    facet_field = next((key for key in prop_names if key.lower() in {"item", "facet", "name", "question", "check", "dimension"}), prop_names[0] if prop_names else "item")
    state_field = next((key for key in prop_names if key.lower() in {"state", "status"}), None)
    reason_field = next((key for key in prop_names if key.lower() in {"reason", "note", "notes", "outcome", "details"}), None)
    entry[facet_field] = facet
    if state_field:
        state_spec = props.get(state_field, {}) if isinstance(props.get(state_field), dict) else {}
        enum = state_spec.get("enum") if isinstance(state_spec.get("enum"), list) else vocab.get("state")
        if enum:
            entry[state_field] = _pick_string(enum, UNCHECKED_TOKENS)
        else:
            entry[state_field] = "未检查"
    if reason_field:
        entry[reason_field] = "Initial scaffold: not yet checked."
    if not props:
        entry.setdefault("state", "未检查")
        entry.setdefault("reason", "Initial scaffold: not yet checked.")
    for required in spec.get("required") or []:
        if required not in entry:
            entry[required] = ""
    return entry


def build_scaffold(input_dir: Path, out_path: Path | None, force: bool = False, json_only: bool = False):
    case_path = input_dir / "case.json" if input_dir else None
    task_path = input_dir / "task.md" if input_dir else None
    case, task_text, task_contracts, task_facets, task_heuristic, task_meta, schema_files = collect_inputs(
        input_dir, case_path, task_path
    )
    case_id = case.get("case_id") if isinstance(case, dict) else None

    primary = None
    primary_source = None
    case_raw = None
    if isinstance(case, dict):
        for key in ("output_contract", "output_schema", "contract", "result_contract"):
            if case.get(key) is not None:
                case_raw = case[key]
                break
    if case_raw is not None:
        spec = _contract_spec(case_raw)
        if spec is not None or isinstance(case_raw, dict):
            primary = {"raw": case_raw, "spec": spec, "extra": case, "source": "case.json"}
    if primary is None and task_contracts:
        item = task_contracts[0]
        primary = {"raw": item["raw"], "spec": _contract_spec(item["raw"]), "extra": None, "source": "task.md"}
    if primary is None and schema_files:
        item = schema_files[0]
        primary = {"raw": item["raw"], "spec": _contract_spec(item["raw"]), "extra": item["raw"], "source": item["source"]}

    extra_dicts = [case] + [c.get("extra") for c in task_contracts if isinstance(c.get("extra"), dict)]
    for item in schema_files:
        extra_dicts.append(item["raw"])
    if primary and isinstance(primary.get("raw"), dict):
        extra_dicts.append(primary["raw"])

    vocab = collect_vocab(case, extra_dicts + [task_meta])
    if primary and primary.get("spec") and primary["spec"].get("schema"):
        collect_schema_enums(primary["spec"]["schema"], vocab)
    facets = collect_facets(case, extra_dicts + [task_meta])
    for item in task_facets or []:
        cleaned = clean_facet(item) if isinstance(item, str) else ""
        if cleaned:
            facets.append(cleaned)
    seen_facets = set()
    deduped_facets = []
    for item in facets:
        key = norm(item)
        if key and key not in seen_facets:
            seen_facets.add(key)
            deduped_facets.append(item)
    facets = deduped_facets
    heuristic_facets = []
    for item in task_heuristic or []:
        key = norm(item)
        if key and key not in seen_facets:
            seen_facets.add(key)
            heuristic_facets.append(item)

    spec = primary["spec"] if primary else None
    schema = spec.get("schema") if spec else None
    restricted = restricted_contract(case, extra_dicts, task_text, primary.get("raw") if primary else None)
    prose_fields = []
    if primary is None or not (spec and spec.get("allowed")):
        prose_sources = [task_text]
        if isinstance(case, dict):
            prose_sources.append(json.dumps(case, ensure_ascii=False))
        prose_fields = _prose_contract_fields("\n".join(prose_sources))
    if restricted and spec and spec.get("allowed"):
        fields = list(spec["allowed"])
        for field in spec.get("required") or []:
            if field not in fields:
                fields.append(field)
    elif restricted and prose_fields:
        fields = list(prose_fields)
    elif restricted:
        fields = list(CORE_RESTRICTED_FIELDS)
    elif spec and spec.get("allowed"):
        fields = list(spec["allowed"])
        for field in STANDARD_OPEN_FIELDS:
            if field not in fields:
                fields.append(field)
        for field in spec.get("required") or []:
            if field not in fields:
                fields.append(field)
    elif schema and isinstance(schema.get("properties"), dict):
        fields = [k for k in schema["properties"] if isinstance(k, str)]
    elif prose_fields:
        fields = list(prose_fields)
        for field in STANDARD_OPEN_FIELDS:
            if field not in fields:
                fields.append(field)
    else:
        fields = list(STANDARD_OPEN_FIELDS)

    if out_path is None:
        detected = None
        for key in ("output_path", "result_path", "output_file"):
            value = case.get(key)
            if isinstance(value, str) and value.strip().endswith(".json"):
                detected = value.strip()
                break
        if not detected and task_text:
            match = PATH_RE.search(task_text)
            if match:
                detected = match.group(1)
        out_path = Path(detected) if detected else Path("/app/output/result.json")

    if out_path.is_file() and not force:
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            existing = None
        if isinstance(existing, dict):
            if not json_only:
                print(f"scaffold: existing valid result kept at {out_path} (use --force to overwrite)")
            return {"out": str(out_path), "written": False, "reason": "existing_valid_result"}

    files_seen = []
    if input_dir and input_dir.is_dir():
        for dirpath, dirs, files in os.walk(input_dir):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
            for name in sorted(files):
                if name.startswith("."):
                    continue
                path = Path(dirpath) / name
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    size = path.stat().st_size
                except OSError:
                    size = 0
                files_seen.append({"path": path.relative_to(input_dir).as_posix(), "bytes": size})

    result = {}
    schema_props = schema.get("properties") if isinstance(schema, dict) and isinstance(schema.get("properties"), dict) else {}
    for field in fields:
        prop_spec = schema_props.get(field, {}) if isinstance(schema_props.get(field), dict) else {}
        if field == "case_id":
            result[field] = case_id if case_id is not None else ""
        elif field in STATUS_NAMES:
            result[field] = _minimal_value(field, prop_spec, vocab, case_id)
        elif field in FINDINGS_NAMES:
            prop_type = prop_spec.get("type")
            result[field] = [] if prop_type in (None, "array") or not isinstance(prop_type, list) else _minimal_value(field, prop_spec, vocab, case_id)
        elif field in COVERAGE_NAMES:
            prop_type = prop_spec.get("type")
            items_spec = prop_spec.get("items") if isinstance(prop_spec.get("items"), dict) else {}
            if prop_type == "object":
                result[field] = _minimal_value(field, prop_spec, vocab, case_id)
            elif prop_type == "array" or field == "coverage" or facets or heuristic_facets:
                labels = facets or (heuristic_facets if field in ("facets", "review_facets") else [])
                if not labels and field in ("coverage", "facet_reviews"):
                    labels = CANONICAL_COVERAGE
                result[field] = [_facet_entry(label, items_spec, vocab) for label in labels]
            else:
                result[field] = []
        elif field == "scope":
            result[field] = {
                "files": [item["path"] for item in files_seen],
                "sections": [],
                "limitations": ["Initial scaffold: review not yet performed."],
            }
        elif field == "source_inventory":
            results_files = []
            for item in files_seen:
                ext = Path(item["path"]).suffix.lower()
                kind = (
                    "pdf" if ext == ".pdf" else "docx" if ext == ".docx"
                    else "xlsx" if ext in (".xlsx", ".xlsm") else "text"
                )
                results_files.append({"path": item["path"], "bytes": item["bytes"], "kind": kind, "status": "present"})
            result[field] = results_files
        elif field in ("claim_evidence_matrix", "section_delivery_matrix"):
            result[field] = []
        elif field in ("uncertainty", "limitations", "limits"):
            notes = ["Initial scaffold: review not yet performed."]
            if case_id is None:
                notes.append("case_id was not present in /input/case.json; no identifier was invented.")
            result[field] = notes if prop_spec.get("type") in (None, "array") else _minimal_value(field, prop_spec, vocab, case_id)
        elif field == "change_log":
            result[field] = [{
                "step": "scaffold",
                "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "note": "initial contract-compliant skeleton; review not yet performed",
                "files_seen": len(files_seen),
            }] if prop_spec.get("type") in (None, "array") else _minimal_value(field, prop_spec, vocab, case_id)
        else:
            result[field] = _minimal_value(field, prop_spec, vocab, case_id)

    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: cannot write scaffold to {out_path}: {exc}", file=sys.stderr)
        return None

    summary = {
        "out": str(out_path),
        "written": True,
        "case_id": case_id,
        "contract_source": primary["source"] if primary else None,
        "contract_kind": "restricted" if restricted else "open",
        "fields": fields,
        "declared_facets": len(facets),
        "heuristic_facets": len(heuristic_facets),
        "files_seen": len(files_seen),
        "note": (
            "contract parsed; scaffold matches required/allowed fields"
            if primary and (spec and spec.get("allowed"))
            else ("restricted prose contract; field list inferred from task/case text" if restricted and prose_fields
                  else ("restricted prose contract; wrote the minimal core field set" if restricted
                        else ("open prose contract; field list inferred from task/case text" if prose_fields
                              else "no machine-readable output_contract found; wrote the standard open-contract scaffold")))
        ),
    }
    if not primary:
        if restricted:
            summary["warning"] = (
                "output_contract is prose-only and restricted; fields inferred from the text ("
                + ", ".join(fields) + "). Confirm required/allowed fields manually."
            )
        else:
            summary["warning"] = "output_contract not found in case.json/task.md/schema; confirm required fields manually"
    if not json_only:
        print(
            f"scaffold written: {out_path}  case_id={case_id!r}  contract={summary['contract_kind']}"
            f" ({summary['contract_source'] or 'none'})  fields={len(fields)}  facets={len(facets)}/{len(heuristic_facets)}"
            f"  files={len(files_seen)}"
        )
        if summary.get("warning"):
            print(f"WARN: {summary['warning']}")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Write an early contract-compliant review result scaffold.")
    parser.add_argument("--input", default="/input", help="runtime input directory (default /input)")
    parser.add_argument("--out", help="output result.json path (default detected from case/task, else /app/output/result.json)")
    parser.add_argument("--force", action="store_true", help="overwrite an existing parseable result.json")
    parser.add_argument("--json", action="store_true", help="print only the summary as JSON")
    args = parser.parse_args()
    result = build_scaffold(Path(args.input), Path(args.out) if args.out else None, args.force, json_only=args.json)
    if result is None:
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
