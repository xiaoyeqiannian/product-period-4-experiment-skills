#!/usr/bin/env python3
"""Consistency checker for a manuscript-review result.json.

Usage:
    python3 scripts/validate_result.py RESULT.json [--input /input] [--json]

The checker is advisory and read-only: it never edits the result. Exit code is
0 when no errors were found, 1 when errors were found (warnings alone do not
fail). It uses only the Python standard library and tolerates missing fields so
it can run on any output contract. It skips checks whose data is unavailable
(for example when the source manuscript text cannot be located).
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


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def collect_text(input_dir: Path | None) -> dict:
    """Map basename -> normalized text for readable files under the input dir."""
    out: dict = {}
    if not input_dir or not input_dir.exists():
        return out
    for root in (input_dir,):
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                path = Path(dirpath) / name
                if path.suffix.lower() in {".md", ".txt", ".json", ".csv", ".jsonl"}:
                    try:
                        raw = path.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    out[str(path)] = norm(raw)
                    out.setdefault(name, norm(raw))
    return out


def check(result: dict, sources: dict) -> tuple[list, list]:
    errors: list = []
    warnings: list = []

    if not isinstance(result, dict):
        return ["result is not a JSON object"], warnings

    case_id = result.get("case_id")
    if case_id is None:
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
        if isinstance(loc, dict):
            if not loc.get("file"):
                errors.append(f"{where}: location.file missing")
            if not loc.get("excerpt"):
                errors.append(f"{where}: location.excerpt missing")
            if not loc.get("section"):
                warnings.append(f"{where}: location.section missing")
            excerpt = str(loc.get("excerpt") or "")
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
    parser.add_argument("--json", action="store_true", help="print a JSON report")
    args = parser.parse_args()

    path = Path(args.result)
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        report = {"ok": False, "errors": [f"cannot read result JSON: {exc}"], "warnings": []}
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else report["errors"][0])
        return 1

    sources = collect_text(Path(args.input)) if args.input else {}
    errors, warnings = check(result, sources)
    report = {"ok": not errors, "errors": errors, "warnings": warnings, "sources_scanned": len(sources)}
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
