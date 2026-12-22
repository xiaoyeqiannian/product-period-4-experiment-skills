#!/usr/bin/env python3
"""Consistency and contract checker for a manuscript-review result.json.

Usage:
    python3 <skill-dir>/scripts/validate_result.py RESULT.json [--input /input]
        [--case /input/case.json] [--task /input/task.md]
        [--extra-dir /app/work/index] [--strict-grounding] [--json]

The checker is advisory and read-only: it never edits the result. Exit code is
0 when no errors were found, 1 when errors were found (warnings alone do not
fail). It uses only the Python standard library and tolerates missing fields so
it can run on any output contract.

Contract awareness:
- It reads the contract from /input/case.json (output_contract/output_schema/
  contract), fenced JSON blocks in /input/task.md, and schema-like JSON files
  under /input. The same contract parser as build_scaffold.py is used when that
  file is present next to this script, so both helpers agree on restricted vs
  open contracts, required fields, review facets, and declared vocabularies.
- Required top-level fields, restricted extra fields, case_id, schema enums and
  declared review facets are enforced. Prose-only field lists inferred by
  heuristic are reported as warnings rather than errors.
- Built-in finding checks cover the default review vocabulary (id/type/
  severity/status/location/basis/evidence/validation_notes/recommendation and
  Chinese review categories). When the contract declares its own findings schema,
  that schema drives the required keys and enum checks; alternate names from
  the task prose (issues/problems/review_items, quote/excerpt, explanation/
  rationale, suggested_revision/fix, ...) are also recognized so the checker
  never invents rules that contradict the runtime contract.

Grounding:
- Excerpts and quoted evidence are checked against the supplied input text
  (UTF-8 text files, PDF text via source_index.py when available, and DOCX/XLSX
  text from the same helper). Missing excerpts are warnings by default and
  errors with --strict-grounding, because extraction order or whitespace can
  differ between PDF tools.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

TYPES = {
    "事实错误", "证据不足", "引用不支持", "方法不匹配", "推理跳跃",
    "统计解释不一致", "跨章节不一致", "建议",
}
SEVERITIES = {"critical", "major", "minor", "suggestion"}
SEVERITY_ALIASES = SEVERITIES | {
    "high", "medium", "low", "info", "warning", "blocker", "none",
    "trivial", "serious", "critical/major", "严重", "中等", "轻微", "高", "中", "低",
}
STATUSES = {"问题", "待复核", "已确认"}
STATUS_ALIASES = STATUSES | {
    "confirmed", "pending", "resolved", "open", "uncertain", "partial",
    "checked", "unchecked", "已解决", "未解决", "确认", "问题（已确认）",
}
COSTS = {"wording", "citation/source", "additional analysis", "new data", "unknown"}
CONFIDENCES = {"high", "medium", "low"} | {"高", "中", "低"}
COVERAGE_STATES = {"checked", "partial", "待复核", "未检查"} | {
    "covered", "pending", "unchecked", "done", "missing", "unreviewed",
    "not_checked", "not checked", "notchecked", "reviewed", "in_progress",
    "todo", "skipped", "complete", "completed", "n/a", "not applicable",
}
PARTIAL_COVERAGE_STATES = {
    "partial", "待复核", "pending", "unchecked", "未检查", "unreviewed",
    "not_checked", "not checked", "notchecked", "todo", "in_progress", "skipped",
}
UNCHECKED_STATES = {"未检查", "pending", "unchecked", "not_checked", "not checked",
                    "notchecked", "todo", "not_started", "待复核", "unreviewed"}
PENDING_FINDING_STATUSES = {"待复核", "pending", "uncertain", "open", "unresolved", "未解决"}

INPUT_EXTS = {".md", ".txt", ".json", ".csv", ".jsonl", ".tsv", ".yaml", ".yml",
              ".tex", ".rst", ".html", ".htm"}
OFFICE_EXTS = {".docx", ".xlsx", ".xlsm"}
EXTRA_EXTS = {".md", ".txt", ".json", ".csv", ".tsv", ".yaml", ".yml"}
FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
GENERIC_REC = re.compile(
    r"^(请|建议|应当|需要)?(加强|强化|完善|深化|提升|优化|补充)(一下)?"
    r"(论文|文章|研究|本文)?(的)?(论证|逻辑|分析|讨论|内容|表述|写作|证据|说明|描述|结构)"
    r"(的)?(严谨性|充分性|完整性|深刻性|深度|力度)?[。.!！;；]*$"
)
PLACEHOLDER_IDS = {"", "null", "none", "unknown", "n/a", "na", "tbd", "todo",
                   "<case_id>", "case_id", "unknown_case", "未知", "无"}

FINDINGS_NAMES = ("findings", "issues", "problems", "review_items", "items")
COVERAGE_NAMES = ("coverage", "facet_reviews", "facets", "checks", "review_facets")
ID_FIELDS = ("id", "finding_id", "issue_id", "item_id")
TYPE_FIELDS = ("type", "issue_type", "finding_type", "kind", "category")
SEVERITY_FIELDS = ("severity", "severity_level", "level", "priority")
STATUS_FIELDS = ("status", "state", "finding_status")
LOCATION_FIELDS = ("location", "locator", "source", "source_location")
EXCERPT_FIELDS = ("excerpt", "quote", "text", "passage", "evidence_quote")
BASIS_FIELDS = ("basis", "reason", "rationale", "judgment", "explanation", "analysis", "why")
REC_FIELDS = ("recommendation", "revision", "suggested_revision", "suggestion", "fix",
              "fix_action", "required_change", "edit")
EVIDENCE_FIELDS = ("evidence", "supporting_evidence", "evidence_items")
VALIDATION_FIELDS = ("validation_notes", "validation", "verification_notes", "verification")

try:  # both helpers ship in the same Skill scripts directory
    import build_scaffold as _scaffold  # type: ignore
except Exception:  # noqa: BLE001
    _scaffold = None

try:
    import source_index as _source_index  # type: ignore
except Exception:  # noqa: BLE001
    _source_index = None


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def _get_first(mapping: dict, names):
    if not isinstance(mapping, dict):
        return None, None
    for key in names:
        if key in mapping and mapping.get(key) not in (None, ""):
            return key, mapping.get(key)
    return None, None


def _present(mapping: dict, names) -> bool:
    if not isinstance(mapping, dict):
        return False
    for key in names:
        value = mapping.get(key)
        if value not in (None, "", [], {}):
            return True
    return False


def _enum_ok(value, allowed) -> bool:
    if not isinstance(allowed, (list, tuple, set)):
        return True
    if value is None:
        return False
    text = str(value).strip()
    return any(text == str(item) or text.casefold() == str(item).casefold() for item in allowed)


def _office_text(path: Path):
    if _source_index is None:
        return None
    suffix = path.suffix.lower()
    try:
        if suffix == ".docx" and hasattr(_source_index, "extract_docx_text"):
            text, _warnings = _source_index.extract_docx_text(path)
            return text
        if suffix in (".xlsx", ".xlsm") and hasattr(_source_index, "extract_xlsx_text"):
            text, _warnings = _source_index.extract_xlsx_text(path)
            return text
    except Exception:  # noqa: BLE001
        return None
    return None


def collect_text(input_dir: Path | None, extra_dirs=None) -> dict:
    """Map source paths/names -> normalized text for readable files."""
    out: dict = {}
    roots = []
    if input_dir and Path(input_dir).exists():
        roots.append((Path(input_dir), INPUT_EXTS | OFFICE_EXTS, True))
    for extra in extra_dirs or []:
        if extra and Path(extra).exists():
            roots.append((Path(extra), EXTRA_EXTS, False))
    for root, exts, alias_by_name in roots:
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                path = Path(dirpath) / name
                suffix = path.suffix.lower()
                if suffix not in exts:
                    continue
                text_raw = None
                if suffix in OFFICE_EXTS:
                    text_raw = _office_text(path)
                else:
                    try:
                        text_raw = path.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                if not text_raw:
                    continue
                text = norm(text_raw)
                out[str(path)] = text
                if alias_by_name:
                    out.setdefault(name, text)
    return out


def _identifier_list(value):
    if not isinstance(value, list):
        return None
    items = [item.strip() for item in value if isinstance(item, str) and item.strip()]
    if not items or not all(FIELD_NAME.match(item) for item in items):
        return None
    return items


def _contract_spec(contract_raw):
    """Return {'required': [...], 'allowed': [...], 'schema': dict|None}."""
    if isinstance(contract_raw, list):
        fields = _identifier_list(contract_raw)
        return {"required": fields, "allowed": fields, "schema": None} if fields else None
    if isinstance(contract_raw, dict):
        schema = contract_raw if (
            "properties" in contract_raw or "$schema" in contract_raw
            or contract_raw.get("type") == "object"
        ) else None
        required = _identifier_list(contract_raw.get("required"))
        allowed = None
        properties = contract_raw.get("properties")
        if isinstance(properties, dict) and properties:
            candidates = [k for k in properties if isinstance(k, str) and FIELD_NAME.match(k)]
            if candidates:
                allowed = candidates
        for key in ("fields", "allowed_fields", "top_level_fields", "output_fields"):
            candidates = _identifier_list(contract_raw.get(key))
            if candidates:
                if required is None:
                    required = candidates
                if allowed is None:
                    allowed = candidates
        if required is None and allowed is not None:
            required = allowed
        if allowed is None and required is not None:
            allowed = required
        if required is not None or allowed is not None:
            return {"required": required or [], "allowed": allowed or required or [],
                    "schema": schema}
    return None


def _match_by_markers(text: str, markers) -> bool:
    lowered = str(text).lower()
    return any(marker in lowered for marker in markers)


def _dedupe(items) -> list:
    out, seen = [], set()
    for item in items or []:
        key = norm(item)
        if key and key not in seen:
            seen.add(key)
            out.append(str(item))
    return out


def _find_findings_field(schema_props: dict, result: dict | None = None):
    if isinstance(schema_props, dict) and schema_props:
        for key in schema_props:
            if key in FINDINGS_NAMES:
                return key
        for key, spec in schema_props.items():
            if not isinstance(spec, dict) or spec.get("type") != "array":
                continue
            if key == "coverage" or key in COVERAGE_NAMES:
                continue
            items = spec.get("items")
            if isinstance(items, dict) and isinstance(items.get("properties"), dict):
                sub = set(items["properties"])
                if sub & (set(EXCERPT_FIELDS) | set(SEVERITY_FIELDS) | set(TYPE_FIELDS)
                          | set(LOCATION_FIELDS) | set(ID_FIELDS)):
                    return key
    if isinstance(result, dict):
        for key in FINDINGS_NAMES:
            if key in result:
                return key
    return "findings"


def _find_coverage_field(schema_props: dict, result: dict | None = None):
    if isinstance(result, dict):
        for key in COVERAGE_NAMES:
            if key in result:
                return key
    if isinstance(schema_props, dict):
        for key in COVERAGE_NAMES:
            if key in schema_props:
                return key
    return "coverage"


def _load_contract_fallback(input_dir: Path | None, case_path: Path | None,
                            task_path: Path | None):
    """Minimal standalone fallback when build_scaffold.py is not importable."""
    if input_dir:
        if case_path is None:
            candidate = Path(input_dir) / "case.json"
            case_path = candidate if candidate.is_file() else None
        if task_path is None:
            candidate = Path(input_dir) / "task.md"
            task_path = candidate if candidate.is_file() else None
    if not case_path or not case_path.is_file():
        return None
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(case, dict):
        return None
    raw = None
    source = None
    for key in ("output_contract", "output_schema", "contract", "result_contract"):
        if case.get(key) is not None:
            raw, source = case[key], f"case.{key}"
            break
    notes = []
    for key in ("contract_note", "output_contract_note", "note", "notes"):
        value = case.get(key)
        if isinstance(value, str):
            notes.append(value)
    if isinstance(raw, dict):
        for key in ("note", "contract_note", "description"):
            value = raw.get(key)
            if isinstance(value, str):
                notes.append(value)
    note_text = " ".join(notes)
    restricted = False
    has_open = _match_by_markers(note_text, (
        "开放契约", "允许追加", "可追加", "允许增加", "允许额外", "允许附加",
        "open contract", "extra fields are allowed", "additional fields are allowed",
        "may include extra", "may add extra", "extra fields optional",
        "additional fields optional",
    ))
    has_restricted = _match_by_markers(note_text, (
        "受限契约", "只允许", "仅允许", "只输出", "仅输出", "不得增加", "不得添加",
        "不得包含", "不得出现", "不允许", "禁止增加", "禁止添加", "不要增加",
        "不要添加", "不要输出其他", "no extra fields", "no additional fields",
        "no other fields", "do not add", "must not add", "must not include",
        "not allowed", "forbidden", "restricted contract", "only these fields",
        "only the following fields", "nothing else", "strict output contract",
    ))
    if isinstance(raw, dict):
        if raw.get("additionalProperties") is False:
            has_restricted = True
        if raw.get("additionalProperties") is True:
            has_open = True
    if has_restricted:
        restricted = True
    elif isinstance(raw, list) and not has_open:
        restricted = True
    spec = _contract_spec(raw)
    schema_props = {}
    if spec and isinstance(spec.get("schema"), dict):
        schema_props = spec["schema"].get("properties") or {}
    findings_field = _find_findings_field(schema_props)
    coverage_field = _find_coverage_field(schema_props)
    return {
        "case_id": case.get("case_id"),
        "spec": spec,
        "restricted": restricted,
        "schema": spec.get("schema") if spec else None,
        "schema_props": schema_props,
        "vocab": {},
        "facets_declared": [],
        "facets_heuristic": [],
        "findings_field": findings_field,
        "coverage_field": coverage_field,
        "prose_inferred": False,
        "contract_source": source or "case.json",
        "task_text": "",
        "case": case,
    }


def load_contract(input_dir: Path | None, case_path: Path | None = None,
                  task_path: Path | None = None):
    """Read runtime contract metadata from case.json, task.md and /input JSON."""
    if _scaffold is not None:
        if case_path is None and input_dir:
            candidate = Path(input_dir) / "case.json"
            case_path = candidate if candidate.is_file() else None
        if task_path is None and input_dir:
            candidate = Path(input_dir) / "task.md"
            task_path = candidate if candidate.is_file() else None
        try:
            (case, task_text, task_contracts, task_facets, task_heuristic,
             task_meta, schema_files) = _scaffold.collect_inputs(
                Path(input_dir) if input_dir else None,
                Path(case_path) if case_path else None,
                Path(task_path) if task_path else None,
            )
        except Exception:  # noqa: BLE001
            return _load_contract_fallback(input_dir, case_path, task_path)
        case = case if isinstance(case, dict) else {}
        raw = None
        source = None
        for key in ("output_contract", "output_schema", "contract", "result_contract"):
            if case.get(key) is not None:
                raw, source = case[key], f"case.{key}"
                break
        if raw is None and task_contracts:
            raw = task_contracts[0].get("raw")
            source = f"task.md:{task_contracts[0].get('source', 'fenced-json')}"
        if raw is None and schema_files:
            raw = schema_files[0].get("raw")
            source = f"schema:{schema_files[0].get('name', 'input.json')}"
        extra_dicts = []
        for container in task_contracts:
            block = container.get("extra")
            if isinstance(block, dict):
                extra_dicts.append(block)
        for item in schema_files:
            block = item.get("raw")
            if isinstance(block, dict):
                extra_dicts.append(block)
        if isinstance(raw, dict):
            extra_dicts.append(raw)
        if isinstance(task_meta, dict):
            extra_dicts.append(task_meta)
        spec = _contract_spec(raw) if raw is not None else None
        prose_inferred = False
        if spec is None or not (spec.get("allowed") or []):
            prose_sources = []
            if task_text:
                prose_sources.append(task_text)
            if case:
                prose_sources.append(json.dumps(case, ensure_ascii=False))
            try:
                prose_fields = _scaffold._prose_contract_fields("\n".join(prose_sources))
            except Exception:  # noqa: BLE001
                prose_fields = []
            if prose_fields:
                spec = {"required": prose_fields, "allowed": prose_fields, "schema": None}
                prose_inferred = True
                if source is None:
                    source = "prose-fields"
        try:
            restricted = _scaffold.restricted_contract(case, extra_dicts, task_text, raw)
        except Exception:  # noqa: BLE001
            restricted = False
        vocab = {}
        try:
            vocab = _scaffold.collect_vocab(case, extra_dicts)
            if isinstance(raw, dict):
                _scaffold.collect_schema_enums(raw, vocab)
        except Exception:  # noqa: BLE001
            vocab = {}
        declared = []
        try:
            declared = _dedupe(
                list(_scaffold.collect_facets(case, extra_dicts))
                + list(task_facets or [])
            )
        except Exception:  # noqa: BLE001
            declared = _dedupe(task_facets or [])
        heuristic = _dedupe(task_heuristic or [])
        schema = spec.get("schema") if spec else None
        schema_props = {}
        if isinstance(schema, dict) and isinstance(schema.get("properties"), dict):
            schema_props = schema["properties"]
        elif isinstance(raw, dict) and isinstance(raw.get("properties"), dict):
            schema_props = raw["properties"]
        findings_field = _find_findings_field(schema_props)
        coverage_field = _find_coverage_field(schema_props)
        return {
            "case_id": case.get("case_id"),
            "spec": spec,
            "restricted": restricted,
            "schema": schema if isinstance(schema, dict) else (
                raw if isinstance(raw, dict) and ("properties" in raw or "$schema" in raw)
                else None
            ),
            "schema_props": schema_props,
            "vocab": vocab,
            "facets_declared": declared,
            "facets_heuristic": heuristic,
            "findings_field": findings_field,
            "coverage_field": coverage_field,
            "prose_inferred": prose_inferred,
            "contract_source": source or "none",
            "task_text": task_text or "",
            "case": case,
        }
    return _load_contract_fallback(input_dir, case_path, task_path)


def check_contract(result: dict, contract, errors: list, warnings: list) -> None:
    if not contract or not isinstance(result, dict):
        return
    result_keys = [str(key) for key in result.keys()]
    result_key_set = set(result_keys)
    expected_id = contract.get("case_id")
    spec = contract.get("spec")
    required = set(spec.get("required") or []) if spec else set()
    allowed = set(spec.get("allowed") or []) if spec else set()
    prose_inferred = bool(contract.get("prose_inferred"))

    if expected_id is not None:
        if "case_id" in result_key_set:
            if str(result.get("case_id")) != str(expected_id):
                errors.append(
                    f"case_id {result.get('case_id')!r} does not match /input/case.json case_id {expected_id!r}"
                )
        elif "case_id" not in required:
            warnings.append(f"case_id missing although /input/case.json declares case_id {expected_id!r}")

    if spec:
        for field in sorted(required):
            if field not in result_key_set:
                message = f"missing required top-level field {field!r} from output_contract"
                (warnings if prose_inferred else errors).append(message)
        if contract.get("restricted") and allowed:
            for extra in sorted(key for key in result_keys if key not in allowed):
                message = (
                    f"extra top-level field {extra!r} is not allowed by the restricted output contract"
                )
                (warnings if prose_inferred else errors).append(message)

    # Schema-level top-level enum checks (e.g. status/verdict values).
    schema = contract.get("schema")
    props = contract.get("schema_props") or {}
    if isinstance(schema, dict) and isinstance(props, dict):
        for field, spec_field in props.items():
            if field not in result_key_set or not isinstance(spec_field, dict):
                continue
            enum = spec_field.get("enum")
            if isinstance(enum, list) and enum and not _enum_ok(result.get(field), enum):
                errors.append(
                    f"top-level field {field!r} value {result.get(field)!r} is not in schema enum {enum}"
                )
            required_nested = spec_field.get("required")
            if isinstance(required_nested, list) and isinstance(result.get(field), dict):
                for sub in required_nested:
                    if sub not in result[field]:
                        errors.append(f"field {field!r} is missing required key {sub!r}")


def _check_schema_object(obj, schema, where: str, errors: list) -> None:
    """Validate an object against a JSON-schema-like dict (required/enums/nesting)."""
    if not isinstance(obj, dict) or not isinstance(schema, dict):
        return
    for req in schema.get("required") or []:
        if req not in obj:
            errors.append(f"{where}: missing required key {req!r} from contract schema")
    props = schema.get("properties")
    if isinstance(props, dict):
        if schema.get("additionalProperties") is False:
            for extra in obj:
                if extra not in props:
                    errors.append(f"{where}: extra key {extra!r} is not allowed by the contract schema")
        for key, value in obj.items():
            spec = props.get(key)
            if not isinstance(spec, dict):
                continue
            enum = spec.get("enum")
            if isinstance(enum, list) and enum and not _enum_ok(value, enum):
                errors.append(f"{where}.{key}: value {value!r} is not in schema enum {enum}")
            if spec.get("type") == "object" and isinstance(value, dict):
                _check_schema_object(value, spec, f"{where}.{key}", errors)
            if spec.get("type") == "array" and isinstance(value, list):
                items = spec.get("items")
                if isinstance(items, dict):
                    for index, item in enumerate(value):
                        if isinstance(item, dict):
                            _check_schema_object(item, items, f"{where}.{key}[{index}]", errors)


def _facet_key(text) -> str:
    return re.sub(r"[\s\W_]+", "", str(text).casefold())


def _facet_present(result_text_key: str, coverage_entries: list, facet: str) -> bool:
    facet_key = _facet_key(facet)
    if not facet_key:
        return True
    if facet_key in result_text_key:
        return True
    for entry in coverage_entries:
        if not isinstance(entry, dict):
            continue
        for key in ("item", "facet", "name", "question", "check", "dimension", "category", "type"):
            value = entry.get(key)
            if not isinstance(value, str):
                continue
            entry_key = _facet_key(value)
            if not entry_key:
                continue
            if entry_key in facet_key or facet_key in entry_key:
                return True
            if len(entry_key) >= 4 and len(facet_key) >= 12 and entry_key[:12] in facet_key:
                return True
    return False


def _collect_finding_excerpts(finding: dict) -> list:
    """Return (text, anchor) pairs for excerpts anywhere in a finding."""
    out = []
    for key in EXCERPT_FIELDS:
        value = finding.get(key)
        if isinstance(value, str) and value.strip():
            out.append((value, finding))
    for key in LOCATION_FIELDS:
        value = finding.get(key)
        if isinstance(value, dict):
            for sub in EXCERPT_FIELDS:
                text = value.get(sub)
                if isinstance(text, str) and text.strip():
                    out.append((text, value))
    # Nested evidence locators.
    for key in EVIDENCE_FIELDS:
        value = finding.get(key)
        if isinstance(value, list):
            for item in value:
                if not isinstance(item, dict):
                    continue
                locator = item.get("locator") if isinstance(item.get("locator"), dict) else item
                for sub in EXCERPT_FIELDS:
                    text = locator.get(sub)
                    if isinstance(text, str) and text.strip():
                        out.append((text, locator))
    # Deduplicate by normalized text.
    seen, unique = set(), []
    for text, anchor in out:
        key = norm(text)
        if key and key not in seen:
            seen.add(key)
            unique.append((text, anchor))
    return unique


def check(result: dict, sources: dict, contract=None,
          strict_grounding: bool = False) -> tuple[list, list]:
    errors: list = []
    warnings: list = []
    excerpt_checks = 0

    if not isinstance(result, dict):
        return ["result is not a JSON object"], warnings

    check_contract(result, contract, errors, warnings)
    contract = contract or {}
    vocab = contract.get("vocab") or {}
    findings_field = contract.get("findings_field") or "findings"
    coverage_field = contract.get("coverage_field") or "coverage"
    schema = contract.get("schema")
    schema_props = contract.get("schema_props") or {}
    finding_schema_props = {}
    finding_schema = None
    if isinstance(schema_props, dict) and findings_field in schema_props:
        fs = schema_props.get(findings_field)
        if isinstance(fs, dict):
            items = fs.get("items")
            if isinstance(items, dict):
                finding_schema = items
                if isinstance(items.get("properties"), dict):
                    finding_schema_props = items["properties"]
            if isinstance(fs.get("properties"), dict) and not finding_schema_props:
                finding_schema_props = fs["properties"]
    if findings_field not in result:
        for alias in FINDINGS_NAMES:
            if alias in result:
                findings_field = alias
                break
    if coverage_field not in result:
        for alias in COVERAGE_NAMES:
            if alias in result:
                coverage_field = alias
                break

    if result.get("case_id") is not None and str(result.get("case_id")).strip().lower() in PLACEHOLDER_IDS:
        expected = contract.get("case_id")
        if expected is not None:
            errors.append(f"case_id {result.get('case_id')!r} is a placeholder, not {expected!r}")
        else:
            warnings.append(f"case_id {result.get('case_id')!r} looks like a placeholder")

    findings = result.get(findings_field)
    if findings is None:
        warnings.append(f"no {findings_field!r} field found in result")
        findings = []
    if not isinstance(findings, list):
        errors.append(f"{findings_field} must be a list")
        findings = []

    valid_severity_vocab = vocab.get("severity") or []
    has_contract = bool(contract.get("spec") or contract.get("case_id") is not None)
    has_custom_findings_schema = bool(finding_schema_props)

    # Pre-scan pending/uncertainty and claim ids.
    pending_ids = []
    claim_ids = []
    for index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            continue
        _key, status = _get_first(finding, STATUS_FIELDS)
        id_key, fid = _get_first(finding, ID_FIELDS)
        if str(status or "").casefold() in {s.casefold() for s in PENDING_FINDING_STATUSES}:
            if fid not in (None, ""):
                pending_ids.append(str(fid))
        claim_id = finding.get("claim_id")
        if claim_id not in (None, ""):
            claim_ids.append((index, str(claim_id)))

    # Grounding helper.
    source_texts = set(sources.values()) if sources else set()

    def ground(text: str, where: str, anchor: dict | None = None) -> None:
        nonlocal excerpt_checks
        needle = norm(text)
        if not needle or len(needle) < 2 or not source_texts:
            return
        excerpt_checks += 1
        if not any(needle in haystack for haystack in source_texts):
            message = f"{where}: excerpt not found verbatim in supplied input text"
            (errors if strict_grounding else warnings).append(message)
            return
        hits = sum(1 for haystack in source_texts if needle in haystack)
        if hits > 1 and isinstance(anchor, dict):
            anchor_keys = ("page", "table", "figure", "paragraph", "line")
            if not any(anchor.get(k) not in (None, "") for k in anchor_keys):
                warnings.append(
                    f"{where}: excerpt matches multiple sources but location has no "
                    "page/table/figure/paragraph/line anchor"
                )

    for index, finding in enumerate(findings):
        where = f"{findings_field}[{index}]"
        if not isinstance(finding, dict):
            errors.append(f"{where} is not an object")
            continue

        if has_custom_findings_schema:
            item_schema = finding_schema if isinstance(finding_schema, dict) else {
                "properties": finding_schema_props
            }
            _check_schema_object(finding, item_schema, where, errors)
            # Ground all excerpts found in the finding regardless of its schema.
            for text, anchor in _collect_finding_excerpts(finding):
                ground(text, where, anchor)
            _key, rec_value = _get_first(finding, REC_FIELDS)
            if isinstance(rec_value, str) and GENERIC_REC.match(rec_value.strip()):
                warnings.append(f"{where}: recommendation is generic and not actionable: {rec_value!r}")
            for status_key in ("status", "finding_status", "state"):
                if isinstance(finding.get(status_key), str):
                    allowed = vocab.get(status_key) or vocab.get("status")
                    if allowed and not _enum_ok(finding.get(status_key), allowed):
                        errors.append(
                            f"{where}.{status_key}: value {finding.get(status_key)!r} "
                            f"is not in contract vocabulary {allowed}"
                        )
            continue

        # ---- default review shape ----
        _id_key, fid = _get_first(finding, ID_FIELDS)
        if fid in (None, ""):
            message = f"{where}: missing finding id"
            (warnings if has_contract else errors).append(message)
        elif str(fid).strip().lower() in PLACEHOLDER_IDS:
            warnings.append(f"{where}: finding id {fid!r} looks like a placeholder")

        type_key, ftype = _get_first(finding, TYPE_FIELDS)
        if ftype in (None, ""):
            warnings.append(f"{where}: missing finding type")
        else:
            allowed_types = (vocab.get(type_key or "type") or vocab.get("type") or TYPES)
            if not _enum_ok(ftype, allowed_types) and str(ftype) not in TYPES:
                warnings.append(f"{where}: type {ftype!r} is not in the review type vocabulary")

        sev_key, severity = _get_first(finding, SEVERITY_FIELDS)
        if severity in (None, ""):
            errors.append(f"{where}: missing severity")
        else:
            allowed_sev = (valid_severity_vocab if sev_key == "severity" else
                           vocab.get(sev_key or "severity") or valid_severity_vocab)
            if allowed_sev:
                if not _enum_ok(severity, allowed_sev):
                    errors.append(
                        f"{where}: severity {severity!r} is not in contract vocabulary {allowed_sev}"
                    )
            elif str(severity) not in SEVERITY_ALIASES:
                warnings.append(f"{where}: severity {severity!r} is not a recognized level")

        _status_key, status = _get_first(finding, STATUS_FIELDS)
        if status not in (None, ""):
            allowed_status = vocab.get("status") or vocab.get("finding_status")
            if allowed_status:
                if not _enum_ok(status, allowed_status):
                    errors.append(
                        f"{where}: status {status!r} is not in contract vocabulary {allowed_status}"
                    )
            elif str(status) not in STATUS_ALIASES:
                warnings.append(f"{where}: status {status!r} is not a recognized status")

        if "revision_cost" in finding and finding.get("revision_cost") not in (None, ""):
            allowed_cost = vocab.get("revision_cost")
            if allowed_cost and not _enum_ok(finding.get("revision_cost"), allowed_cost):
                errors.append(
                    f"{where}: revision_cost {finding.get('revision_cost')!r} "
                    f"is not in contract vocabulary {allowed_cost}"
                )
            elif not allowed_cost and str(finding.get("revision_cost")) not in COSTS:
                warnings.append(
                    f"{where}: revision_cost {finding.get('revision_cost')!r} is not a recognized cost"
                )

        if "confidence" in finding and finding.get("confidence") not in (None, ""):
            allowed_conf = vocab.get("confidence")
            if allowed_conf and not _enum_ok(finding.get("confidence"), allowed_conf):
                errors.append(
                    f"{where}: confidence {finding.get('confidence')!r} "
                    f"is not in contract vocabulary {allowed_conf}"
                )
            elif not allowed_conf and str(finding.get("confidence")) not in CONFIDENCES:
                warnings.append(
                    f"{where}: confidence {finding.get('confidence')!r} is not a recognized level"
                )

        _loc_key, location = _get_first(finding, LOCATION_FIELDS)
        if not isinstance(location, dict):
            flat_keys = ("file", "page", "section", "line", "table", "figure",
                         "paragraph", "column", "row") + EXCERPT_FIELDS
            if any(key in finding for key in flat_keys):
                location = {key: finding[key] for key in flat_keys if key in finding}
            else:
                location = None
        if location is None:
            message = f"{where}: missing location"
            (warnings if has_contract else errors).append(message)
        else:
            _anchor_key, anchor_file = _get_first(location, ("file", "source", "document", "path"))
            if anchor_file in (None, ""):
                message = f"{where}: location is missing file/source"
                (warnings if has_contract else errors).append(message)
            _excerpt_key, excerpt = _get_first(location, EXCERPT_FIELDS)
            if excerpt in (None, ""):
                _excerpt_key, excerpt = _get_first(finding, EXCERPT_FIELDS)
            if excerpt in (None, ""):
                message = f"{where}: location is missing excerpt"
                (warnings if has_contract else errors).append(message)
            else:
                ground(str(excerpt), where, location)
            if not any(location.get(k) not in (None, "") for k in ("section", "page", "line",
                                                                    "table", "figure", "paragraph")):
                warnings.append(f"{where}: location has no section/page/line/table/figure anchor")

        if not _present(finding, BASIS_FIELDS):
            warnings.append(f"{where}: missing basis/reason")
        if not _present(finding, ("claim_id",)):
            warnings.append(f"{where}: missing claim_id linking the finding to a claim")
        if str(severity or "").casefold() != "suggestion":
            if not _present(finding, EVIDENCE_FIELDS):
                warnings.append(f"{where}: non-suggestion finding has no evidence")
            if not _present(finding, VALIDATION_FIELDS):
                warnings.append(f"{where}: non-suggestion finding has no validation_notes")
        if not _present(finding, REC_FIELDS):
            warnings.append(f"{where}: missing recommendation/revision")

        # Findings fields required by the review contract (when no schema).
        evidence = finding.get("evidence")
        if evidence is not None and not isinstance(evidence, list):
            errors.append(f"{where}: evidence must be a list")
            evidence = []
        for eindex, item in enumerate(evidence or []):
            ewhere = f"{where}.evidence[{eindex}]"
            if not isinstance(item, dict):
                errors.append(f"{ewhere} is not an object")
                continue
            locator = item.get("locator")
            if isinstance(locator, dict):
                loc = locator
            elif any(key in item for key in ("file", "source", "document", "path")
                     + EXCERPT_FIELDS):
                loc = item
            else:
                warnings.append(f"{ewhere} has no locator/file field")
                loc = item
            if not any(loc.get(k) not in (None, "") for k in ("file", "source", "document", "path")):
                warnings.append(f"{ewhere}: missing file/source")
            e_excerpt_key, e_excerpt = _get_first(loc, EXCERPT_FIELDS)
            if e_excerpt in (None, ""):
                warnings.append(f"{ewhere}: missing excerpt")
            else:
                ground(str(e_excerpt), ewhere, loc)

        recommendation_key, recommendation = _get_first(finding, REC_FIELDS)
        if isinstance(recommendation, str) and GENERIC_REC.match(recommendation.strip()):
            warnings.append(f"{where}: recommendation is generic and not actionable: {recommendation!r}")
        if isinstance(recommendation, str):
            for match in re.finditer(r"(?:见|参见|按|同|如|sec|Section)?\s*(?:finding|发现|条目|问题)\s*#?(\d+)",
                                     recommendation):
                if int(match.group(1)) != index + 1:
                    warnings.append(
                        f"{where}: recommendation references finding number {match.group(1)} "
                        f"but appears on finding index {index + 1}"
                    )

    # Claim evidence matrix (when present) should cover every claim_id used.
    matrix = result.get("claim_evidence_matrix")
    if isinstance(matrix, list) and matrix and claim_ids:
        covered = set()
        for row in matrix:
            if isinstance(row, dict):
                for key in ("claim_id", "id", "claim"):
                    if row.get(key) not in (None, ""):
                        covered.add(str(row.get(key)))
                        break
        for index, claim_id in claim_ids:
            if claim_id not in covered:
                warnings.append(
                    f"{findings_field}[{index}]: claim_id {claim_id!r} is not in claim_evidence_matrix"
                )

    # Top-level status vs confirmed findings.
    top_status = result.get("status")
    if isinstance(top_status, str) and top_status.strip() == "问题" and findings:
        confirmed = any(
            isinstance(f, dict)
            and str(_get_first(f, STATUS_FIELDS)[1] or "confirmed").casefold()
            in {"confirmed", "已确认", "问题", "问题（已确认）", "open", "resolved"}
            and str(_get_first(f, SEVERITY_FIELDS)[1] or "").casefold() != "suggestion"
            for f in findings
        )
        if not confirmed:
            warnings.append("top-level status is '问题' but no confirmed finding exists")

    # Coverage entries.
    coverage = result.get(coverage_field)
    if coverage is None:
        for alias in COVERAGE_NAMES:
            if alias in result:
                coverage = result.get(alias)
                coverage_field = alias
                break
    if coverage is None:
        warnings.append(f"no {coverage_field!r} field found in result")
        coverage_entries = []
    elif isinstance(coverage, dict):
        coverage_entries = []
        for item_key, value in coverage.items():
            if isinstance(value, dict):
                entry = dict(value)
                entry.setdefault("item", item_key)
                coverage_entries.append(entry)
            else:
                coverage_entries.append({"item": item_key, "state": str(value)})
        warnings.append(
            f"{coverage_field} is an object; a list of coverage entries with states is preferred"
        )
    elif isinstance(coverage, list):
        coverage_entries = coverage
    else:
        errors.append(f"{coverage_field} must be a list or object")
        coverage_entries = []

    state_synonyms = {
        "covered": "checked", "partial": "partial", "missing": "未检查",
        "pending": "待复核", "unchecked": "未检查", "done": "checked",
        "complete": "checked", "completed": "checked", "reviewed": "checked",
        "not_checked": "未检查", "not checked": "未检查", "notchecked": "未检查",
        "todo": "未检查", "not_started": "未检查", "unreviewed": "未检查",
        "in_progress": "partial", "skipped": "未检查",
    }
    allowed_states_vocab = vocab.get("state") or vocab.get("coverage_state") or vocab.get("status")
    for index, entry in enumerate(coverage_entries):
        cwhere = f"{coverage_field}[{index}]"
        if not isinstance(entry, dict):
            warnings.append(f"{cwhere} is not an object")
            continue
        labels = " ".join(str(entry.get(k, "")) for k in
                          ("item", "category", "name", "check", "type", "facet"))
        if not labels.strip():
            warnings.append(f"{cwhere} has no item/category name")
        raw_state = entry.get("state")
        if raw_state in (None, ""):
            raw_state = entry.get("status")
        if raw_state in (None, ""):
            warnings.append(f"{cwhere}: missing state")
            continue
        state_text = str(raw_state).strip()
        state_norm = state_synonyms.get(state_text.lower(), state_text)
        if allowed_states_vocab:
            canonical_ok = _enum_ok(state_text, allowed_states_vocab) or _enum_ok(
                state_norm, allowed_states_vocab
            )
            if not canonical_ok:
                warnings.append(
                    f"{cwhere}: state {state_text!r} is not in contract vocabulary {allowed_states_vocab}"
                )
        elif state_norm not in COVERAGE_STATES and state_norm.lower() not in COVERAGE_STATES:
            warnings.append(f"{cwhere}: state {state_text!r} is not a recognized coverage state")
        if state_norm in PARTIAL_COVERAGE_STATES or state_text.lower() in PARTIAL_COVERAGE_STATES:
            reason = any(entry.get(k) not in (None, "") for k in
                         ("reason", "detail", "notes", "note", "why", "outcome", "explanation"))
            if not reason:
                warnings.append(f"{cwhere}: incomplete state {state_text!r} has no reason/note")

    # Declared review facets must each be addressed somewhere in the result.
    result_text_key = _facet_key(json.dumps(result, ensure_ascii=False))
    for facet in contract.get("facets_declared") or []:
        if not _facet_present(result_text_key, coverage_entries, facet):
            errors.append(f"declared review facet is not answered anywhere in result: {facet!r}")
    for facet in contract.get("facets_heuristic") or []:
        if not _facet_present(result_text_key, coverage_entries, facet):
            warnings.append(f"review facet from task prose may be unaddressed: {facet!r}")

    # Pending findings must be traceable in uncertainty.
    uncertainty = result.get("uncertainty")
    uncertainty_text = json.dumps(uncertainty, ensure_ascii=False) if uncertainty is not None else ""
    if not uncertainty_text:
        uncertainty_text = json.dumps(result.get("limitations"), ensure_ascii=False) \
            if result.get("limitations") is not None else ""
    for fid in pending_ids:
        if fid and str(fid) not in uncertainty_text:
            warnings.append(f"pending finding {fid!r} is not mentioned in uncertainty")
    if pending_ids and not isinstance(uncertainty, list) and not uncertainty_text:
        warnings.append("pending findings exist but uncertainty list is missing")

    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check a manuscript-review result.json for contract and consistency issues."
    )
    parser.add_argument("result", help="path to result.json")
    parser.add_argument("--input", default=None, help="runtime input directory (e.g. /input)")
    parser.add_argument("--case", default=None, help="explicit case.json path")
    parser.add_argument("--task", default=None, help="explicit task.md path")
    parser.add_argument("--extra-dir", action="append", default=None,
                        help="extra directory of extracted text to scan (repeatable)")
    parser.add_argument("--strict-grounding", action="store_true",
                        help="treat excerpts not found in supplied input text as errors")
    parser.add_argument("--json", action="store_true", help="print only a JSON report")
    args = parser.parse_args()

    try:
        result = json.loads(Path(args.result).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        report = {"ok": False, "errors": [f"cannot read result JSON: {exc}"], "warnings": []}
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(report["errors"][0])
        return 1

    input_dir = Path(args.input) if args.input else None
    case_path = Path(args.case) if args.case else None
    task_path = Path(args.task) if args.task else None
    sources = collect_text(input_dir, extra_dirs=args.extra_dir)
    contract = load_contract(input_dir, case_path, task_path)
    errors, warnings = check(result, sources, contract, strict_grounding=args.strict_grounding)
    report = {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "sources_scanned": len(sources),
        "strict_grounding": bool(args.strict_grounding),
    }
    if contract:
        report["contract_checked"] = bool(
            contract.get("spec") or contract.get("case_id") is not None
        )
        report["contract_source"] = contract.get("contract_source")
        report["contract_kind"] = (
            "restricted" if contract.get("restricted") else
            ("open" if contract.get("spec") else "unknown")
        )
        report["facets_declared"] = list(contract.get("facets_declared") or [])
        report["facets_heuristic"] = list(contract.get("facets_heuristic") or [])
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"errors: {len(errors)}  warnings: {len(warnings)}  sources_scanned: {len(sources)}")
        for message in errors:
            print(f"ERROR: {message}")
        for message in warnings:
            print(f"WARN: {message}")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
