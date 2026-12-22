#!/usr/bin/env python3
"""Consistency checker for a manuscript-review result.json.

Usage:
    python3 scripts/validate_result.py RESULT.json [--input /input]
        [--extra-dir /app/work/index] [--json]

The checker is advisory and read-only: it never edits the result. Exit code is
0 when no errors were found, 1 when errors were found (warnings alone do not
fail). It uses only the Python standard library and tolerates missing fields so
it can run on any output contract. It skips checks whose data is unavailable
(for example when the source manuscript text cannot be located).

When /input/case.json declares an `output_contract` (a list of field names or
an object with `required`/`properties`/`fields`), the checker also verifies the
`case_id` and required top-level fields. When the contract is restricted
(explicit allowed-field list plus a note that extra fields are forbidden), it
reports extra top-level fields as errors. Unknown or prose-only contracts are
not enforced so the checker never invents contract rules.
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
STATUSES = {"问题", "待复核", "已确认"}
COSTS = {"wording", "citation/source", "additional analysis", "new data", "unknown"}
CONFIDENCES = {"high", "medium", "low"}
COVERAGE_STATES = {"checked", "partial", "待复核", "未检查"}

INPUT_EXTS = {".md", ".txt", ".json", ".csv", ".jsonl", ".tsv", ".yaml", ".yml"}
EXTRA_EXTS = {".md", ".txt"}
FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
GENERIC_REC = re.compile(
    r"^(请|建议|应当|需要)?(加强|强化|完善|深化|提升|优化|补充)(一下)?"
    r"(论文|文章|研究|本文)?(的)?(论证|逻辑|分析|讨论|内容|表述|写作|证据|说明|描述|结构)"
    r"(的)?(严谨性|充分性|完整性|深刻性|深度|力度)?[。.!！;；]*$"
)
OPEN_MARKERS = (
    "开放契约", "允许追加", "可追加", "允许增加", "可以追加", "允许额外",
    "open contract", "extra fields are allowed", "additional fields are allowed",
    "may include extra", "may add extra",
)
RESTRICTED_MARKERS = (
    "受限契约", "只允许", "仅允许", "不得增加", "不得添加", "不得包含", "不允许",
    "不允许多余", "禁止增加", "禁止额外", "no extra fields", "do not add",
    "must not add", "not allowed", "forbidden", "restricted contract",
)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def collect_text(input_dir: Path | None, extra_dirs=None) -> dict:
    """Map source paths/names -> normalized text for readable files."""
    out: dict = {}
    roots = []
    if input_dir and Path(input_dir).exists():
        roots.append((Path(input_dir), INPUT_EXTS, True))
    for extra in extra_dirs or []:
        if extra and Path(extra).exists():
            roots.append((Path(extra), EXTRA_EXTS, False))
    for root, exts, alias_by_name in roots:
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                path = Path(dirpath) / name
                if path.suffix.lower() not in exts:
                    continue
                try:
                    raw = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                text = norm(raw)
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
    """Return {'required': [...], 'allowed': [...]} when confidently parseable."""
    if isinstance(contract_raw, list):
        fields = _identifier_list(contract_raw)
        return {"required": fields, "allowed": fields} if fields else None
    if isinstance(contract_raw, dict):
        required = _identifier_list(contract_raw.get("required"))
        allowed = None
        properties = contract_raw.get("properties")
        if isinstance(properties, dict) and properties:
            candidates = [key for key in properties if isinstance(key, str) and FIELD_NAME.match(key)]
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
            return {"required": required or [], "allowed": allowed or required or []}
    return None


def load_contract(input_dir: Path | None):
    """Read /input/case.json contract metadata when available."""
    if not input_dir:
        return None
    case_path = Path(input_dir) / "case.json"
    if not case_path.is_file():
        return None
    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(case, dict):
        return None
    contract_raw = case.get("output_contract")
    if contract_raw is None:
        for key in ("output_schema", "contract", "result_contract"):
            if key in case:
                contract_raw = case[key]
                break
    note_parts = []
    for key in ("contract_note", "output_contract_note", "note", "notes", "output_contract_note"):
        value = case.get(key)
        if isinstance(value, str):
            note_parts.append(value)
    if isinstance(contract_raw, dict):
        for key in ("note", "contract_note", "description"):
            value = contract_raw.get(key)
            if isinstance(value, str):
                note_parts.append(value)
    note = " ".join(note_parts)
    lowered_note = note.lower()
    whole_case = json.dumps(case, ensure_ascii=False).lower()
    restricted = False
    has_open = any(marker in lowered_note for marker in OPEN_MARKERS)
    has_restricted = any(marker in lowered_note for marker in RESTRICTED_MARKERS)
    if not has_open and not has_restricted:
        has_open = "开放契约" in whole_case or "open contract" in whole_case
        has_restricted = "受限契约" in whole_case or "restricted contract" in whole_case
    if isinstance(contract_raw, dict):
        if contract_raw.get("additionalProperties") is False:
            has_restricted = True
        if contract_raw.get("additionalProperties") is True:
            has_open = True
    if has_restricted and not has_open:
        restricted = True
    spec = _contract_spec(contract_raw)
    if spec is None and contract_raw is not None and not isinstance(contract_raw, (str, int, float, bool)):
        return {"case_id": case.get("case_id"), "spec": None, "restricted": restricted}
    return {
        "case_id": case.get("case_id"),
        "spec": spec,
        "restricted": restricted,
    }


def check_contract(result: dict, contract) -> tuple[list, list]:
    errors: list = []
    warnings: list = []
    if not contract:
        return errors, warnings
    result_keys = [str(key) for key in result.keys()]
    result_key_set = set(result_keys)
    expected_id = contract.get("case_id")
    spec = contract.get("spec")
    required = set(spec.get("required") or []) if spec else set()
    allowed = set(spec.get("allowed") or []) if spec else set()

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
                errors.append(f"missing required top-level field {field!r} from output_contract")
        if contract.get("restricted") and allowed:
            for extra in sorted(key for key in result_keys if key not in allowed):
                errors.append(f"extra top-level field {extra!r} is not allowed by the restricted output contract")
    return errors, warnings


def check(result: dict, sources: dict, contract=None) -> tuple[list, list]:
    errors: list = []
    warnings: list = []

    if not isinstance(result, dict):
        return ["result is not a JSON object"], warnings

    contract_errors, contract_warnings = check_contract(result, contract)
    errors.extend(contract_errors)
    warnings.extend(contract_warnings)

    case_id = result.get("case_id")
    if case_id is None:
        if not (contract and contract.get("case_id") is not None):
            warnings.append("case_id is missing/null (allowed only when no case file supplied)")
    elif isinstance(case_id, str) and case_id.strip().lower() in {
        "runtime-assigned", "runtime_assigned", "unknown", "placeholder", "tbd", "example", "sample",
    }:
        errors.append(f"case_id looks like a placeholder: {case_id!r}")

    findings = result.get("findings")
    if findings is None:
        warnings.append("findings field is missing")
        findings = []
    if not isinstance(findings, list):
        errors.append("findings must be a list")
        findings = []

    seen_ids = set()
    pending_ids = set()
    referenced_claims = set()
    matrix_text = json.dumps(result.get("claim_evidence_matrix", []), ensure_ascii=False)

    for index, finding in enumerate(findings):
        where = f"findings[{index}]"
        if not isinstance(finding, dict):
            errors.append(f"{where} is not an object")
            continue
        fid = finding.get("id")
        if not fid:
            errors.append(f"{where}: missing id")
        elif fid in seen_ids:
            errors.append(f"{where}: duplicate finding id {fid}")
        else:
            seen_ids.add(fid)
            where = f"{where}({fid})"
        ftype = finding.get("type")
        if ftype not in TYPES:
            warnings.append(f"{where}: type {ftype!r} not in known vocabulary")
        severity = finding.get("severity")
        if severity not in SEVERITIES:
            errors.append(f"{where}: severity {severity!r} not in {sorted(SEVERITIES)}")
        status = finding.get("status")
        if status is not None and status not in STATUSES:
            warnings.append(f"{where}: status {status!r} not in {sorted(STATUSES)}")
        cost = finding.get("revision_cost")
        if cost not in COSTS:
            warnings.append(f"{where}: revision_cost {cost!r} not in {sorted(COSTS)}")
        confidence = finding.get("confidence")
        if confidence is not None and confidence not in CONFIDENCES:
            warnings.append(f"{where}: confidence {confidence!r} not in {sorted(CONFIDENCES)}")

        for field in ("location", "basis", "evidence", "validation_notes", "recommendation"):
            if field not in finding or finding.get(field) in (None, "", []):
                if field in {"evidence", "validation_notes", "recommendation"} and severity == "suggestion":
                    continue
                warnings.append(f"{where}: missing or empty {field}")

        loc = finding.get("location")
        claim_excerpt = ""
        if isinstance(loc, dict):
            if not loc.get("file"):
                errors.append(f"{where}: location.file missing")
            if not loc.get("excerpt"):
                errors.append(f"{where}: location.excerpt missing")
            if not loc.get("section"):
                warnings.append(f"{where}: location.section missing")
            excerpt = str(loc.get("excerpt") or "")
            claim_excerpt = norm(excerpt)
            if excerpt and sources:
                needle = norm(excerpt)
                haystacks = list(sources.values())
                if not any(needle in text for text in haystacks):
                    warnings.append(f"{where}: location.excerpt not found verbatim in supplied input text")
                else:
                    hits = sum(1 for text in set(haystacks) if needle in text)
                    if hits > 1 and not any(loc.get(k) for k in ("page", "table", "figure", "paragraph", "line")):
                        warnings.append(f"{where}: excerpt is ambiguous ({hits} matching files) and has no page/table/figure/paragraph anchor")
        else:
            errors.append(f"{where}: location must be an object")

        evidence = finding.get("evidence")
        if severity != "suggestion" and (not isinstance(evidence, list) or len(evidence) == 0):
            warnings.append(f"{where}: non-suggestion finding has no evidence locator")
        if isinstance(evidence, list):
            for e_index, item in enumerate(evidence):
                if not isinstance(item, dict) or not isinstance(item.get("locator"), dict):
                    errors.append(f"{where}.evidence[{e_index}]: needs a locator object")
                    continue
                locator = item.get("locator") or {}
                if not locator.get("file"):
                    warnings.append(f"{where}.evidence[{e_index}]: locator.file missing")
                if not locator.get("excerpt"):
                    warnings.append(f"{where}.evidence[{e_index}]: locator.excerpt missing")
                else:
                    needle = norm(str(locator.get("excerpt")))
                    if sources and needle and not any(needle in text for text in sources.values()):
                        warnings.append(f"{where}.evidence[{e_index}]: excerpt not found verbatim in supplied input text")
                    if needle and claim_excerpt and needle == claim_excerpt:
                        warnings.append(
                            f"{where}.evidence[{e_index}]: excerpt duplicates the claim location excerpt; "
                            "cite an independent passage"
                        )

        if status == "待复核":
            pending_ids.add(fid or where)
        claim_id = finding.get("claim_id")
        if claim_id:
            referenced_claims.add(str(claim_id))
            if "claim_evidence_matrix" not in result:
                # Without a matrix the claim must at least be described by a locator.
                if not (isinstance(loc, dict) and loc.get("excerpt")):
                    warnings.append(f"{where}: claim_id {claim_id} has no matrix and no claim locator")

        rec = str(finding.get("recommendation") or "")
        if rec and re.search(r"(上一条|下一条|见上文|见下文|as above|next finding|previous finding)", rec, re.I):
            warnings.append(f"{where}: recommendation uses a positional cross-reference; cite the finding id instead")
        if rec:
            rec_compact = re.sub(r"\s+", "", rec)
            if GENERIC_REC.match(rec_compact) or (
                len(rec_compact) <= 20
                and re.search(r"(加强|完善|深化|提升|补充)(论证|逻辑|分析|讨论|证据|表述)", rec_compact)
                and not re.search(r"[：:，,；;]", rec_compact)
            ):
                warnings.append(
                    f"{where}: recommendation looks generic; name the sentence/evidence/analysis/wording change"
                )

    for claim_id in sorted(referenced_claims):
        if result.get("claim_evidence_matrix") and claim_id not in matrix_text:
            warnings.append(f"claim_id {claim_id} referenced by a finding but absent from claim_evidence_matrix")

    uncertainty_text = json.dumps(
        result.get("uncertainty") or result.get("remaining_uncertainty") or [], ensure_ascii=False
    )
    for fid in sorted(pending_ids):
        if fid not in uncertainty_text:
            warnings.append(f"待复核 finding {fid} is not listed in uncertainty")

    for c_index, item in enumerate(result.get("coverage") or []):
        if not isinstance(item, dict):
            warnings.append(f"coverage[{c_index}] is not an object")
            continue
        state = item.get("state")
        if state not in COVERAGE_STATES:
            warnings.append(f"coverage[{c_index}]: state {state!r} not in {sorted(COVERAGE_STATES)}")
        if state in {"partial", "待复核", "未检查"} and not (item.get("reason") or item.get("note")):
            warnings.append(f"coverage[{c_index}]: state {state} without a reason")

    top_status = result.get("status")
    if top_status == "问题" and not any(
        isinstance(f, dict) and f.get("severity") != "suggestion" and f.get("status") != "待复核"
        for f in findings
    ):
        warnings.append("status is 问题 but no confirmed non-suggestion finding exists")
    return errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description="Check a manuscript review result.json for consistency.")
    parser.add_argument("result", help="path to result.json")
    parser.add_argument("--input", default="/input", help="input directory containing the manuscript/case (default /input)")
    parser.add_argument(
        "--extra-dir",
        action="append",
        default=[],
        help="additional directory of extracted text (for example /app/work/index); may be repeated",
    )
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    args = parser.parse_args()

    path = Path(args.result)
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        report = {"ok": False, "errors": [f"cannot read result JSON: {exc}"], "warnings": []}
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else report["errors"][0])
        return 1

    input_dir = Path(args.input) if args.input else None
    sources = collect_text(input_dir, extra_dirs=args.extra_dir)
    contract = load_contract(input_dir)
    errors, warnings = check(result, sources, contract)
    report = {"ok": not errors, "errors": errors, "warnings": warnings, "sources_scanned": len(sources)}
    if contract:
        report["contract_checked"] = bool(contract.get("spec") or contract.get("case_id") is not None)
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
