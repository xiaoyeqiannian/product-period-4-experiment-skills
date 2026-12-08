#!/usr/bin/env python3
"""Synthetic multi-format extraction checks; not official cases or prepared answers.

Verifies `extract.py` reads CSV/TSV/JSON/Excel/MATLAB (and PDF best-effort) and
that `run.py` performs an end-to-end read of a case directory that contains only
material files (no pre-extracted `series` layer).
"""
import csv
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXTRACT = HERE / "extract.py"
spec = importlib.util.spec_from_file_location("extract", EXTRACT)
ext = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ext)

failures = []


def check(name, cond):
    if not cond:
        failures.append(name)
    print(("PASS" if cond else "FAIL"), name)


def series_named(series, name):
    for s in series:
        if s.get("name") == name:
            return s
    return None


def _minimal_pdf():
    """A tiny hand-written PDF with numeric text lines."""
    content = (
        b"BT /F1 12 Tf 50 700 Td (dose response) Tj ET\n"
        b"BT /F1 12 Tf 50 680 Td (1 10) Tj ET\n"
        b"BT /F1 12 Tf 50 660 Td (2 20) Tj ET\n"
        b"BT /F1 12 Tf 50 640 Td (3 30) Tj ET\n"
    )
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n"
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += b"trailer\n<< /Size " + str(len(objects) + 1).encode() + b" /Root 1 0 R >>\nstartxref\n" + str(xref_pos).encode() + b"\n%%EOF\n"
    return bytes(out)


def _prose_pdf():
    """A tiny hand-written PDF whose text is narrative prose, not a numeric table."""
    content = (
        b"BT /F1 12 Tf 50 700 Td (The control arm showed a dose) Tj ET\n"
        b"BT /F1 12 Tf 50 680 Td (response in run 2 at 37 C.) Tj ET\n"
        b"BT /F1 12 Tf 50 660 Td (Review table 3 and figure 2) Tj ET\n"
        b"BT /F1 12 Tf 50 640 Td (before drawing conclusions.) Tj ET\n"
    )
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n"
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += b"trailer\n<< /Size " + str(len(objects) + 1).encode() + b" /Root 1 0 R >>\nstartxref\n" + str(xref_pos).encode() + b"\n%%EOF\n"
    return bytes(out)


def _minimal_xlsx():
    """A minimal .xlsx with one sheet: header (sample, readout) and numeric rows."""
    shared = ('<?xml version="1.0" encoding="UTF-8"?>'
              '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="2" uniqueCount="2">'
              '<si><t>sample</t></si><si><t>readout</t></si></sst>')
    rows = ['<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>']
    for i in range(5):
        r = i + 2
        rows.append(f'<row r="{r}"><c r="A{r}" t="s"><v>0</v></c><c r="B{r}"><v>{1 if i < 4 else 30}</v></c></row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
             + "".join(rows) + "</sheetData></worksheet>")
    workbook = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/sharedStrings.xml", shared)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


def _minimal_xlsx_multi(sheets):
    """A minimal multi-sheet .xlsx; sheets is [(name, [rows])]."""
    shared = []
    shared_ids = {}

    def sid(v):
        if v not in shared_ids:
            shared_ids[v] = len(shared)
            shared.append(v)
        return shared_ids[v]

    sheet_xml = []
    for name, rows in sheets:
        xml_rows = []
        for ri, row in enumerate(rows, 1):
            cells = []
            for ci, value in enumerate(row):
                ref = f"{chr(65 + ci)}{ri}"
                if isinstance(value, str):
                    cells.append(f'<c r="{ref}" t="s"><v>{sid(value)}</v></c>')
                else:
                    cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            xml_rows.append(f'<row r="{ri}">' + "".join(cells) + "</row>")
        sheet_xml.append((name, '<?xml version="1.0" encoding="UTF-8"?>'
                                 '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                                 + "".join(xml_rows) + "</sheetData></worksheet>"))
    shared_xml = ('<?xml version="1.0" encoding="UTF-8"?>'
                  '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                  + "".join(f"<si><t>{s}</t></si>" for s in shared) + "</sst>")
    workbook = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                + "".join(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>'
                          for i, (name, _) in enumerate(sheet_xml, 1))
                + "</sheets></workbook>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/sharedStrings.xml", shared_xml)
        for i, (_, xml) in enumerate(sheet_xml, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", xml)
    return buf.getvalue()


with tempfile.TemporaryDirectory() as td:
    d = Path(td)

    # 1. CSV with one injected outlier
    csv_path = d / "bending_traces.csv"
    with open(csv_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sample", "bending_strength"])
        for i in range(20):
            w.writerow([f"s{i}", 10.0 if i != 15 else 60.0])
    check("csv detected", ext.detect_format(csv_path) == "csv")
    res = ext.extract_series(csv_path)
    b = series_named(res["series"], "bending_strength")
    check("csv extracts named column", b is not None)
    check("csv keeps outlier value", b is not None and 60.0 in b["values"])

    # 2. TSV
    tsv_path = d / "readout.tsv"
    with open(tsv_path, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["time", "signal"])
        for i in range(10):
            w.writerow([i, i * 1.5])
    check("tsv detected", ext.detect_format(tsv_path) == "tsv")
    res = ext.extract_series(tsv_path)
    check("tsv extracts numeric column", series_named(res["series"], "signal") is not None)

    # 3. JSON columns (string key must be skipped)
    json_path = d / "metrics.json"
    json_path.write_text(json.dumps({"metric": [1, 1, 1, 1, 20], "label": ["a", "b", "c", "d", "e"]}))
    res = ext.extract_series(json_path)
    check("json extracts numeric key only", series_named(res["series"], "metric") is not None
          and series_named(res["series"], "label") is None)

    # 4. Excel .xlsx via stdlib fallback (openpyxl may be absent at runtime)
    xlsx_path = d / "cefixime.xlsx"
    xlsx_path.write_bytes(_minimal_xlsx())
    check("xlsx detected", ext.detect_format(xlsx_path) == "xlsx")
    std = ext._extract_xlsx_stdlib(xlsx_path)
    check("xlsx stdlib extracts readout column", series_named(std, "readout") is not None)
    rw = series_named(std, "readout")
    check("xlsx stdlib keeps outlier", rw is not None and 30.0 in rw["values"])

    # 5. MATLAB .mat (scipy when available)
    mat_path = d / "traces.mat"
    try:
        from scipy.io import savemat
        savemat(str(mat_path), {"trace1": [1.0, 1.0, 1.0, 1.0, 25.0]})
        res = ext.extract_series(mat_path)
        check("mat detected", ext.detect_format(mat_path) == "mat")
        check("mat extracts trace1", series_named(res["series"], "trace1") is not None)
    except Exception as exc:  # noqa: BLE001
        print(f"SKIP mat (scipy unavailable): {type(exc).__name__}")

    # 6. MATLAB script .m (text assignments, always stdlib)
    m_path = d / "readings.m"
    m_path.write_text("trace_a = [1 1 1 1 20];\ntrace_b = [2 2 2 2 2];\n")
    res = ext.extract_series(m_path)
    check("matlab_script detected", ext.detect_format(m_path) == "matlab_script")
    check("matlab_script extracts assignment", series_named(res["series"], "trace_a") is not None)

    # 7. PDF with a genuine dense numeric table contributes a series (the runtime
    #    contract parses the actual PDF); prose is never force-fitted into a
    #    series (Defect A regression guard).
    pdf_path = d / "paper.pdf"
    pdf_path.write_bytes(_minimal_pdf())
    check("pdf detected", ext.detect_format(pdf_path) == "pdf")
    pdf_series = ext.extract_series(pdf_path)["series"]
    pdf_col1 = series_named(pdf_series, "paper.pdf:col1")
    check("pdf numeric table contributes col1",
          pdf_col1 is not None and pdf_col1["values"] == [10.0, 20.0, 30.0])
    check("pdf numeric table contributes col0",
          series_named(pdf_series, "paper.pdf:col0") is not None)

    # 7b. A prose PDF contributes no numeric series.
    prose_pdf_path = d / "prose.pdf"
    prose_pdf_path.write_bytes(_prose_pdf())
    check("prose pdf contributes no numeric series",
          len(ext.extract_series(prose_pdf_path)["series"]) == 0)

    # 7c. Prose .txt is a source document, not a numeric series.
    prose_path = d / "notes.txt"
    prose_path.write_text(
        "Sample 3 showed a 12% increase at 37 C (p = 0.04) in run 2 on 2024-01-15.\n"
        "Review figure 2 and table 3 before drawing conclusions.\n"
    )
    check("prose txt contributes no numeric series",
          len(ext.extract_series(prose_path)["series"]) == 0)

    # 8. End-to-end run.py on a case dir with only a CSV material file (no series layer)
    case_dir = d / "e2e_case"
    case_dir.mkdir()
    (case_dir / "data.csv").write_text("sample,readout\ns0,1\ns1,1\ns2,1\ns3,1\ns4,20\n")
    case_json = {
        "case_id": "synthetic-e2e",
        "objective": "verify end-to-end extraction from a material file",
        "output_contract": {"required_note": "kept"},
    }
    (case_dir / "case.json").write_text(json.dumps(case_json))
    out_dir = d / "output"
    proc = subprocess.run(
        [sys.executable, str(HERE / "run.py"), "--input", str(case_dir / "case.json"),
         "--output", str(out_dir / "result.json")],
        capture_output=True, text=True, timeout=60,
    )
    check("run.py exits 0", proc.returncode == 0)
    result_path = out_dir / "result.json"
    check("run.py writes result.json", result_path.is_file())
    if result_path.is_file():
        result = json.loads(result_path.read_text())
        check("run.py preserves contract key", result.get("required_note") == "kept")
        check("run.py extracted a series", result.get("input_summary", {}).get("extractor", {}).get("series_extracted", 0) >= 1)
        check("run.py wrote interpretation.md", (out_dir / "interpretation.md").is_file())
    else:
        print("run.py stderr:", proc.stderr[-2000:])

    # 9. run.py backward-compat: case.json that already ships series
    series_case = {
        "case_id": "synthetic-series",
        "output_contract": {},
        "series": [{"name": "m", "unit": "u", "values": [1, 2, 3, 4, 20],
                    "reference_values": [1, 2, 3, 4, 5]}],
    }
    (case_dir / "case.json").write_text(json.dumps(series_case))
    proc2 = subprocess.run(
        [sys.executable, str(HERE / "run.py"), "--input", str(case_dir / "case.json"),
         "--output", str(out_dir / "result2.json")],
        capture_output=True, text=True, timeout=60,
    )
    check("run.py series-path exits 0", proc2.returncode == 0)
    if proc2.returncode == 0:
        r2 = json.loads((out_dir / "result2.json").read_text())
        check("run.py series-path finds outlier", any(a.get("observed") == 20 for a in r2.get("anomalies", [])))

    # 10. Wide trace cohort: identifier + >=2 numeric timepoints -> each row is a
    #     trace series keyed by ID, judged against the cross-trace cohort reference.
    cohort_path = d / "cohort.csv"
    with open(cohort_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["trace_id", "t0", "t1", "t2"])
        for i in range(6):
            w.writerow([f"trace_{i:03d}", 10.0, 10.0, 50.0 if i == 2 else 10.0])
    res = ext.extract_series(cohort_path)
    names = {s["name"] for s in res["series"]}
    check("wide cohort transposes to trace series", names == {f"trace_{i:03d}" for i in range(6)})
    tr2 = series_named(res["series"], "trace_002")
    check("wide cohort attaches cohort reference", tr2 is not None and tr2.get("reference_values")
          and tr2.get("reference_ids") == ["cohort"])

    # 11. Long-format grouped outcome: fold/estimator/sample/accuracy -> grouped by
    #     the fold that separates the outcome, reference_ids scoped to the fold.
    long_path = d / "iris.csv"
    with open(long_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["fold", "estimator", "sample", "accuracy"])
        for fold in ("f1", "f2"):
            for est in ("est1", "est2"):
                for si in range(5):
                    base = 0.6 if fold == "f1" else 0.95
                    w.writerow([fold, est, f"s{si}", round(base + (si - 2) * 0.001, 5)])
    res = ext.extract_series(long_path)
    grouped = [s for s in res["series"] if s["name"] == "accuracy"]
    check("long format grouped by fold", len(grouped) == 2 and all(len(s["reference_ids"]) == 1 for s in grouped))
    check("long format preserves fold ids", {s["reference_ids"][0] for s in grouped} == {"f1", "f2"})

    # 12. Parallel-sheet workbook: identical columns up to a sheet index -> pooled
    #     cross-sheet reference while keeping per-sheet provenance.
    sheets = [("table_01", [["sample", "readout_01"], ["s0", 2.0], ["s1", 2.0], ["s2", 2.1]]),
              ("table_02", [["sample", "readout_02"], ["s0", 1.9], ["s1", 2.0], ["s2", 2.0]])]
    multi = _minimal_xlsx_multi(sheets)
    multi_path = d / "multi.xlsx"
    multi_path.write_bytes(multi)
    res = ext.extract_series(multi_path)
    r01 = series_named(res["series"], "readout_01")
    check("parallel sheets pooled reference", r01 is not None and r01.get("reference_values")
          and r01.get("reference_ids") == ["table_01"] and r01.get("sheet") == "table_01")

    # 12b. Label-column preservation: the leading `sample` id column is retained as
    #      per-row observation_identities, so a flagged value is named s3, not [3].
    r01_ids = (r01 or {}).get("observation_identities")
    check("sheet label column preserved as per-row identity",
          isinstance(r01_ids, list) and len(r01_ids) == 3
          and r01_ids[0].get("sample") == "s0" and r01_ids[0].get("sheet") == "table_01"
          and r01_ids[2].get("sample") == "s2")

    # 13. Source-text evidence for narrative grounding (extract_source_text).
    st_multi = ext.extract_source_text(multi_path)
    check("source_text xlsx sheet names", st_multi is not None
          and {s.get("name") for s in st_multi.get("sheets", [])} == {"table_01", "table_02"})
    check("source_text xlsx header text", any("readout" in " ".join(map(str, s.get("header", [])))
                                              for s in st_multi.get("sheets", [])))
    st_pdf = ext.extract_source_text(pdf_path)
    check("source_text pdf text present", st_pdf is not None and "dose response" in st_pdf.get("text", ""))
    check("source_text pdf method recorded", st_pdf is not None and st_pdf.get("extraction_method") in
          {"pypdf", "fitz", "pdfplumber", "stdlib-stream-regex", "none"})
    check("source_text pdf degradation receipt is bool", st_pdf is not None
          and isinstance(st_pdf.get("degraded"), bool))
    scanned_dir = ext.scan_and_extract(d)
    check("scan_and_extract returns source_text", isinstance(scanned_dir.get("source_text", []), list)
          and len(scanned_dir.get("source_text", [])) >= 1)


print(json.dumps({"ok": len(failures) == 0, "failed": failures,
                  "scope": "synthetic multi-format extraction checks; not an official score"}, indent=2))
sys.exit(1 if failures else 0)
