#!/usr/bin/env python3
"""Offline regression tests for the Skill helper scripts.

Run from anywhere:
    python3 scripts/self_test.py

Uses only the Python standard library and temporary directories. It exercises
build_scaffold, validate_result (including its standalone fallback), and
source_index (DOCX/XLSX/encoding paths), plus the shipped rehearsal/benchmark
fixtures when present. Exit code 0 means every assertion passed.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_scaffold  # noqa: E402
import source_index  # noqa: E402
import validate_result  # noqa: E402

PASSED = 0
FAILED = 0


def check(condition, message):
    global PASSED, FAILED
    if condition:
        PASSED += 1
    else:
        FAILED += 1
        print(f"FAIL: {message}")


def write_input(root: Path, case: dict | None, task_text: str, files: dict) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if case is not None:
        (root / "case.json").write_text(
            json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if task_text is not None:
        (root / "task.md").write_text(task_text, encoding="utf-8")
    for name, content in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return root


def run_scaffold(input_dir: Path, out_path: Path):
    return build_scaffold.build_scaffold(input_dir, out_path, force=True, json_only=True)


def load_result(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate(input_dir: Path, result_path: Path, strict: bool = False):
    contract = validate_result.load_contract(input_dir)
    sources = validate_result.collect_text(input_dir)
    result = load_result(result_path)
    return validate_result.check(result, sources, contract, strict_grounding=strict)


def test_restricted_scaffold(tmp: Path):
    input_dir = write_input(
        tmp / "restricted",
        {
            "case_id": "T-01",
            "materials": ["manuscript.md"],
            "output_contract": ["case_id", "status", "findings", "coverage", "uncertainty"],
            "contract_note": "受限契约：只允许这五个顶层字段，不得增加 scope、matrix 等额外字段。",
        },
        "请审查 manuscript.md。",
        {"manuscript.md": "1 Introduction\n\nWe claim X because Y. The result is Z [1].\n"},
    )
    out = input_dir / "result.json"
    summary = run_scaffold(input_dir, out)
    check(summary is not None, "restricted: scaffold returned a summary")
    check(summary["contract_kind"] == "restricted", "restricted: contract kind detected")
    check(summary["fields"] == ["case_id", "status", "findings", "coverage", "uncertainty"],
          f"restricted: fields are exact five, got {summary['fields']}")
    result = load_result(out)
    check(list(result.keys()) == summary["fields"], "restricted: scaffold wrote exact fields")
    errors, _warnings = validate(input_dir, out)
    check(not errors, f"restricted: clean scaffold validates, errors={errors}")
    # Missing required field.
    broken = dict(result)
    broken.pop("uncertainty")
    errors, _ = validate_result.check(
        broken, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(any("missing required top-level field" in item and "uncertainty" in item for item in errors),
          "restricted: missing required field is an error")
    # Extra top-level field.
    extra = dict(result)
    extra["scope"] = {"note": "extra"}
    errors, _ = validate_result.check(
        extra, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(any("extra top-level field" in item and "scope" in item for item in errors),
          "restricted: extra field is an error")
    # Wrong case_id.
    wrong = dict(result)
    wrong["case_id"] = "T-999"
    errors, _ = validate_result.check(
        wrong, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(any("does not match" in item for item in errors), "restricted: wrong case_id is an error")


def test_open_scaffold(tmp: Path):
    input_dir = write_input(
        tmp / "open",
        {
            "case_id": "T-02",
            "output_contract": ["case_id", "status", "findings", "coverage", "uncertainty", "scope"],
            "contract_note": "开放契约：允许追加 claim_evidence_matrix、change_log 等辅助字段。",
        },
        "请审查 manuscript.md。",
        {"manuscript.md": "1 Introduction\n\nClaim [1].\n"},
    )
    out = input_dir / "result.json"
    summary = run_scaffold(input_dir, out)
    check(summary["contract_kind"] == "open", "open: contract kind detected")
    result = load_result(out)
    for field in ("scope", "claim_evidence_matrix", "change_log", "source_inventory"):
        check(field in result, f"open: scaffold includes {field}")
    errors, _warnings = validate(input_dir, out)
    check(not errors, f"open: scaffold validates, errors={errors}")
    extra = dict(result)
    extra["arbitrary_extra"] = {"ok": True}
    errors, _ = validate_result.check(
        extra, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(not errors, f"open: extra fields are allowed, errors={errors}")


def test_schema_contract(tmp: Path):
    schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "additionalProperties": False,
        "required": ["case_id", "verdict", "issues", "coverage"],
        "properties": {
            "case_id": {"type": "string"},
            "verdict": {"type": "string", "enum": ["问题", "通过"]},
            "issues": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["issue_id", "verdict", "quote", "explanation", "fix"],
                    "additionalProperties": False,
                    "properties": {
                        "issue_id": {"type": "string"},
                        "verdict": {"type": "string", "enum": ["confirmed", "uncertain"]},
                        "quote": {"type": "string"},
                        "explanation": {"type": "string"},
                        "fix": {"type": "string"},
                        "severity": {"type": "string", "enum": ["high", "low"]},
                    },
                },
            },
            "coverage": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["item", "state"],
                    "properties": {
                        "item": {"type": "string"},
                        "state": {"type": "string", "enum": ["checked", "pending"]},
                    },
                },
            },
        },
    }
    input_dir = write_input(
        tmp / "schema",
        {"case_id": "S-01", "output_schema": schema},
        "请按输出契约审查 manuscript.md。",
        {"manuscript.md": "1 Introduction\n\nClaim: treatment reduced errors by 30% (p<0.05).\n"},
    )
    out = input_dir / "result.json"
    summary = run_scaffold(input_dir, out)
    check(summary["contract_kind"] == "restricted", "schema: additionalProperties false is restricted")
    check(set(summary["fields"]) == {"case_id", "verdict", "issues", "coverage"},
          f"schema: scaffold fields match schema, got {summary['fields']}")
    result = load_result(out)
    check(result.get("case_id") == "S-01", "schema: scaffold case_id")
    check(result.get("verdict") in ("问题", "通过"), "schema: scaffold verdict enum")
    errors, _warnings = validate(input_dir, out)
    check(not errors, f"schema: scaffold validates, errors={errors}")

    manual = {
        "case_id": "S-01",
        "verdict": "问题",
        "issues": [{
            "issue_id": "I-1",
            "verdict": "confirmed",
            "quote": "treatment reduced errors by 30% (p<0.05)",
            "explanation": "The abstract omits the sample size and the claim overstates causality.",
            "fix": "Report the sample size and soften the causal verb in Section 1.",
            "severity": "high",
        }],
        "coverage": [{"item": "claim support", "state": "checked"}],
    }
    errors, _warnings = validate_result.check(
        manual, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(not errors, f"schema: custom findings schema validates, errors={errors}")
    bad_severity = json.loads(json.dumps(manual))
    bad_severity["issues"][0]["severity"] = "urgent"
    errors, _ = validate_result.check(
        bad_severity, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(any("schema enum" in item and "severity" in item for item in errors),
          f"schema: invalid nested enum errors, got {errors}")
    bad_verdict = json.loads(json.dumps(manual))
    bad_verdict["verdict"] = "maybe"
    errors, _ = validate_result.check(
        bad_verdict, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(any("schema enum" in item and "verdict" in item for item in errors),
          f"schema: invalid top-level enum errors, got {errors}")
    bad_extra = json.loads(json.dumps(manual))
    bad_extra["unexpected"] = 1
    errors, _ = validate_result.check(
        bad_extra, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(any("extra top-level field" in item for item in errors),
          f"schema: extra top-level field errors, got {errors}")


def test_prose_contract(tmp: Path):
    input_dir = write_input(
        tmp / "prose",
        None,
        "输出必须仅包含以下字段：case_id、status、findings、coverage、uncertainty，"
        "不得增加其他字段。\n请审查 manuscript.md。\n",
        {"manuscript.md": "1 Introduction\n\nWe show that A causes B.\n"},
    )
    out = input_dir / "result.json"
    summary = run_scaffold(input_dir, out)
    check(summary["contract_kind"] == "restricted", "prose: detected restricted")
    check(set(summary["fields"]) == {"case_id", "status", "findings", "coverage", "uncertainty"},
          f"prose: inferred five fields, got {summary['fields']}")
    result = load_result(out)
    errors, warnings = validate(input_dir, out)
    check(not errors, f"prose: scaffold has no errors, errors={errors}")
    check(isinstance(warnings, list), "prose: warnings list returned")
    broken = dict(result)
    broken.pop("status")
    errors, warnings = validate_result.check(
        broken, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(not any("missing required top-level field" in item for item in errors),
          "prose: inferred missing field is warning, not error")
    check(any("missing required top-level field" in item for item in warnings),
          "prose: inferred missing field is reported as warning")


def test_facets(tmp: Path):
    task = (
        "请审查 manuscript.md。\n\n"
        "输出字段：\n"
        "```json\n"
        '{"output_contract": ["case_id", "status", "findings", "coverage", "uncertainty"], '
        '"review_facets": ["论证链完整性", "统计报告一致性"]}\n'
        "```\n"
        "受限契约：只允许这五个顶层字段，不得增加其他字段。\n"
    )
    input_dir = write_input(tmp / "facets", {"case_id": "F-01"}, task,
                            {"manuscript.md": "1 Introduction\n\nClaim X. Result Y.\n"})
    out = input_dir / "result.json"
    summary = run_scaffold(input_dir, out)
    check(summary["declared_facets"] == 2,
          f"facets: scaffold found two declared facets, got {summary['declared_facets']}")
    result = load_result(out)
    items = [entry.get("item") for entry in result.get("coverage", []) if isinstance(entry, dict)]
    check("论证链完整性" in items and "统计报告一致性" in items,
          "facets: scaffold seeded coverage for task facets")
    errors, warnings = validate(input_dir, out)
    check(not errors, f"facets: scaffold validates, errors={errors}")
    dropped = json.loads(json.dumps(result))
    dropped["coverage"] = [
        entry for entry in dropped.get("coverage", [])
        if isinstance(entry, dict) and entry.get("item") not in ("论证链完整性", "统计报告一致性")
    ]
    dropped["uncertainty"] = ["Initial scaffold: review not yet performed."]
    errors, _ = validate_result.check(
        dropped, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(any("declared review facet is not answered" in item for item in errors),
          f"facets: missing declared facet is an error, got {errors}")


def test_finding_grounding(tmp: Path):
    manuscript = (
        "1 Introduction\n\n"
        "The abstract claims that the treatment reduced error rates by 30%, "
        "but the reported confidence interval includes zero.\n\n"
        "2 Methods\n\nWe measured error rates in 20 participants.\n"
    )
    input_dir = write_input(
        tmp / "grounding",
        {
            "case_id": "G-01",
            "output_contract": ["case_id", "status", "findings", "coverage", "uncertainty"],
            "contract_note": "受限契约：只允许这五个顶层字段，不得增加其他字段。",
        },
        "请审查 manuscript.md。",
        {"manuscript.md": manuscript},
    )
    quote = "The abstract claims that the treatment reduced error rates by 30%"
    result = {
        "case_id": "G-01",
        "status": "问题",
        "findings": [{
            "id": "F1",
            "type": "统计解释不一致",
            "severity": "major",
            "status": "问题",
            "claim_id": "C1",
            "location": {
                "file": "manuscript.md",
                "line": 3,
                "section": "1 Introduction",
                "excerpt": quote,
            },
            "basis": "The excerpt reports a 30% reduction while the reported interval includes zero.",
            "evidence": [{
                "locator": {"file": "manuscript.md", "line": 3, "excerpt": quote},
                "source": "manuscript.md",
                "relevance": "shows the overstated claim",
            }],
            "validation_notes": "Checked the excerpt against manuscript.md line 3.",
            "recommendation": "Revise the Introduction sentence to report the confidence interval and avoid claiming a 30% reduction.",
        }],
        "coverage": [{
            "item": "statistical reporting",
            "state": "checked",
            "reason": "Reviewed the claim against the reported interval.",
        }],
        "uncertainty": [],
    }
    errors, warnings = validate_result.check(
        result, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(not errors, f"grounding: valid result has no errors, errors={errors}")
    bad = json.loads(json.dumps(result))
    bad["findings"][0]["location"]["excerpt"] = "This sentence does not appear anywhere in the manuscript."
    bad["findings"][0]["evidence"][0]["locator"]["excerpt"] = bad["findings"][0]["location"]["excerpt"]
    errors, warnings = validate_result.check(
        bad, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(not errors, "grounding: missing excerpt is warning by default")
    check(any("excerpt not found" in item for item in warnings),
          f"grounding: missing excerpt warning present, warnings={warnings}")
    errors, warnings = validate_result.check(
        bad, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir), strict_grounding=True
    )
    check(any("excerpt not found" in item for item in errors),
          "grounding: strict mode turns missing excerpt into error")
    pending = json.loads(json.dumps(result))
    pending["findings"][0]["status"] = "待复核"
    pending["uncertainty"] = []
    errors, warnings = validate_result.check(
        pending, validate_result.collect_text(input_dir),
        validate_result.load_contract(input_dir)
    )
    check(not errors, "grounding: pending finding alone is warning")
    check(any("pending finding" in item for item in warnings),
          f"grounding: pending traceability warning, warnings={warnings}")


def build_docx(path: Path):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    document = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{ns}"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:t>Introduction</w:t></w:r></w:p>"
        '<w:p><w:r><w:t>We claim that treatment A causes outcome B.</w:t></w:r></w:p>'
        '<w:tbl><w:tr>'
        '<w:tc><w:p><w:r><w:t>Cell A</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:p><w:r><w:t>Cell B</w:t></w:r></w:p></w:tc>'
        "</w:tr></w:tbl>"
        "<w:sectPr/></w:body></w:document>"
    )
    header = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:hdr xmlns:w="{ns}"><w:p><w:r><w:t>Running head</w:t></w:r></w:p></w:hdr>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
        zf.writestr("word/document.xml", document)
        zf.writestr("word/header1.xml", header)


def build_xlsx(path: Path):
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    workbook = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
        '<sheet name="Data" sheetId="1" r:id="rId1"/>'
        "</sheets></workbook>"
    )
    rels = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<Relationships xmlns="{pkg}">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    shared = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<sst xmlns="{main}"><si><t>Alpha</t></si><si><t>Beta</t></si></sst>'
    )
    sheet = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<worksheet xmlns="{main}"><sheetData>'
        '<row r="1">'
        '<c r="A1" t="s"><v>0</v></c>'
        '<c r="B1" t="inlineStr"><is><t>Gamma</t></is></c>'
        '<c r="C1"><v>42</v></c>'
        "</row>"
        '<row r="2">'
        '<c r="A2" t="s"><v>1</v></c>'
        '<c r="B2"><f>A1</f><v>99</v></c>'
        "</row>"
        "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", rels)
        zf.writestr("xl/sharedStrings.xml", shared)
        zf.writestr("xl/worksheets/sheet1.xml", sheet)


def test_source_index(tmp: Path):
    input_dir = tmp / "sources"
    input_dir.mkdir(parents=True, exist_ok=True)
    build_docx(input_dir / "paper.docx")
    build_xlsx(input_dir / "table.xlsx")
    (input_dir / "gbk.txt").write_bytes("中文测试，编码回退。\n".encode("gb18030"))
    (input_dir / "plain.md").write_text(
        "1 Introduction\n\nUnique phrase for search.\n", encoding="utf-8"
    )
    out_dir = tmp / "index"
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = source_index.build(input_dir, out_dir)
    check(code == 0, "source_index: build exit code 0")
    index = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
    files = index["files"]
    docx_meta = files["paper.docx"]
    check(docx_meta["extractor"] == "docx-xml" and docx_meta["error"] is None,
          f"source_index: docx extracted, meta={docx_meta}")
    docx_text = (out_dir / docx_meta["text_path"]).read_text(encoding="utf-8")
    check("Introduction" in docx_text and "treatment A causes outcome B" in docx_text,
          "source_index: docx paragraph text present")
    check("Cell A | Cell B" in docx_text, "source_index: docx table row present")
    check("Running head" in docx_text, "source_index: docx header present")
    xlsx_meta = files["table.xlsx"]
    check(xlsx_meta["extractor"] == "xlsx-xml" and xlsx_meta["error"] is None,
          f"source_index: xlsx extracted, meta={xlsx_meta}")
    xlsx_text = (out_dir / xlsx_meta["text_path"]).read_text(encoding="utf-8")
    check("## Sheet: Data" in xlsx_text and "Alpha | Gamma | 42" in xlsx_text,
          f"source_index: xlsx cells present, text={xlsx_text!r}")
    check("Beta | 99" in xlsx_text, "source_index: xlsx formula cached value present")
    check(any("formula" in item for item in xlsx_meta.get("warnings", [])),
          "source_index: xlsx formula warning present")
    gbk_meta = files["gbk.txt"]
    gbk_text = (out_dir / gbk_meta["text_path"]).read_text(encoding="utf-8")
    check("中文测试" in gbk_text, f"source_index: gbk text decoded, got {gbk_text!r}")
    check(any("gb18030" in item for item in gbk_meta.get("warnings", [])),
          f"source_index: encoding warning present, warnings={gbk_meta.get('warnings')}")
    check(index.get("lines_path") == "lines.jsonl" and index["line_count"] > 0,
          "source_index: lines index written")
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        search_code = source_index.search(out_dir / "index.json", "Unique phrase for search.", 5, as_json=True)
    check(search_code == 0, "source_index: search exit code 0")
    payload = json.loads(buffer.getvalue())
    hits = payload.get("hits") if isinstance(payload, dict) else payload
    check(isinstance(hits, list) and len(hits) == 1 and hits[0]["file"] == "plain.md",
          f"source_index: search hit, payload={payload}")
    # Non-paginated files must not invent page numbers.
    lines = [json.loads(line) for line in
             (out_dir / "lines.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    check(all(record.get("page") is None for record in lines if record["file"] != "plain.md"),
          "source_index: office/text records keep page=null")


def test_standalone_validator(tmp: Path):
    rehearsal_dir = SCRIPT_DIR.parent / "examples" / "rehearsal"
    if not rehearsal_dir.is_dir():
        return
    isolated = tmp / "isolated"
    isolated.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SCRIPT_DIR / "validate_result.py", isolated / "validate_result.py")
    proc = subprocess.run(
        [sys.executable, str(isolated / "validate_result.py"),
         str(rehearsal_dir / "result.json"), "--input", str(rehearsal_dir), "--json"],
        capture_output=True, text=True, timeout=60,
    )
    check(proc.returncode == 0, f"standalone validator: exit 0, stderr={proc.stderr[:300]}")
    try:
        report = json.loads(proc.stdout)
    except Exception as exc:  # noqa: BLE001
        report = {}
        check(False, f"standalone validator: JSON stdout, error={exc}, stdout={proc.stdout[:300]}")
    check(report.get("ok") is True and report.get("contract_kind") == "restricted",
          f"standalone validator: restricted contract parsed without build_scaffold, report={report}")


def test_cli_and_fixtures(tmp: Path):
    rehearsal_dir = SCRIPT_DIR.parent / "examples" / "rehearsal"
    if rehearsal_dir.is_dir():
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "validate_result.py"),
             str(rehearsal_dir / "result.json"), "--input", str(rehearsal_dir), "--json"],
            capture_output=True, text=True, timeout=60,
        )
        check(proc.returncode == 0 and json.loads(proc.stdout)["ok"] is True,
              f"cli: rehearsal validates, stdout={proc.stdout[:200]}")
    for case in ("R-01", "R-02"):
        case_dir = SCRIPT_DIR.parent / "benchmark" / "input" / case
        if not case_dir.is_dir():
            continue
        out = tmp / f"{case}-scaffold.json"
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "build_scaffold.py"),
             "--input", str(case_dir), "--out", str(out), "--json"],
            capture_output=True, text=True, timeout=60,
        )
        check(proc.returncode == 0, f"cli: scaffold {case} exit 0, stderr={proc.stderr[:200]}")
        try:
            summary = json.loads(proc.stdout)
        except Exception as exc:  # noqa: BLE001
            summary = {}
            check(False, f"cli: scaffold {case} pure JSON stdout, error={exc}")
        check(isinstance(summary, dict) and summary.get("written") is True,
              f"cli: scaffold {case} JSON summary")
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "validate_result.py"),
             str(out), "--input", str(case_dir), "--json"],
            capture_output=True, text=True, timeout=60,
        )
        check(proc.returncode == 0 and json.loads(proc.stdout)["ok"] is True,
              f"cli: {case} scaffold validates, stdout={proc.stdout[:200]}")


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="review-skill-test-") as temp_name:
        tmp = Path(temp_name)
        tests = [
            test_restricted_scaffold,
            test_open_scaffold,
            test_schema_contract,
            test_prose_contract,
            test_facets,
            test_finding_grounding,
            test_source_index,
            test_standalone_validator,
            test_cli_and_fixtures,
        ]
        for test in tests:
            try:
                test(tmp)
            except Exception as exc:  # noqa: BLE001
                global FAILED
                FAILED += 1
                print(f"FAIL: {test.__name__} raised {type(exc).__name__}: {exc}")
    print(f"self-test: {PASSED} passed, {FAILED} failed")
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
