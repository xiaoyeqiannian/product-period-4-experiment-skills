#!/usr/bin/env python3
"""Deterministic multi-format experimental-result extractor.

The platform runs this Skill against three fixed cases whose material is a mix
of raw bending traces + MATLAB/workbook exports, an Iris 5-split/2-estimator
computational experiment, and a 12-sheet workbook + full paper. This module
turns those files into the numeric `series` structure `interpret.py` consumes.

It is stdlib-first: every optional reader is imported inside its handler and
degrades to a reproducible `not_verifiable` record plus a recovery request
instead of crashing or fabricating measurements. It never invents values,
units, replicates, thresholds, or causes.

Exposed API:
    detect_format(path) -> str
    extract_series(path) -> dict {"series": [...], "warnings": [...], "not_verifiable": [...]}
    scan_and_extract(input_dir, case) -> list of series with source provenance
"""
import csv
import io
import json
import math
import re
import statistics
import zipfile
import zlib
from pathlib import Path

VERSION = "1.3.4"

# Matrices/columns with more than this many numeric entries are still accepted,
# but a clearly non-tabular file is not forced into a series.
MAX_SERIES = 100000


def finite_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _norm_name(s):
    return "" if s is None else str(s).strip()


def _is_hint_file(name):
    """Non-material hint/answer files that must never be treated as sources.

    On the platform there is no ground truth in `/input`, but a disciplined input
    boundary must not ingest an `*ground*truth*` / `*manifest*` / `*answer*` file
    if one is ever present; only material data/paper/workbook files are sources.
    """
    n = str(name).lower()
    return ("ground" in n and "truth" in n) or "manifest" in n or "answer" in n or "solution" in n


def _is_control_or_hint_file(name):
    return name in ("case.json", "task.md") or _is_hint_file(name)


def _as_float(v):
    """Best-effort numeric coercion that preserves None for non-numeric cells."""
    if v is None:
        return None
    if finite_number(v):
        return v
    if isinstance(v, bool):
        return None
    s = str(v).strip()
    if s == "":
        return None
    s = s.replace(",", "").replace("\u2212", "-").replace("\u2013", "-")
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def _locator(source, sheet, ci, hname):
    return f"{source}" + (f"!{sheet}" if sheet else "") + f";column[{ci}]:{_norm_name(hname)}"


def _label_columns(header, rows, max_id_len=40):
    """Indices of pure row-label columns (per-row identifier strings).

    A label column carries identity — a sample/well/replicate/subject id — rather
    than a measurement: its header is non-numeric and every non-empty cell is a
    short string that cannot be coerced to a number. These columns are skipped as
    series and instead surface as `observation_identities` on the numeric columns,
    so a flagged value is named with the source's own id instead of a bare index.
    """
    labels = []
    for ci in range(len(header)):
        vals = [_norm_name(r[ci]) for r in rows if ci < len(r)]
        nonempty = [v for v in vals if v]
        if not nonempty:
            continue
        if _as_float(header[ci]) is not None:
            continue  # numeric header -> a measurement column
        if any(_as_float(v) is not None for v in nonempty):
            continue  # holds numeric cells -> not a pure label
        if any(len(v) > max_id_len for v in nonempty):
            continue  # long prose -> not an identifier
        labels.append(ci)
    return labels


def _column_series(source, header, rows, sheet=None, metadata_columns=None):
    """Turn a header + list-of-rows into per-column numeric series.

    Leading label/identifier columns (sample/well/replicate/...) are not numeric
    series; their per-row values are preserved as `observation_identities` on the
    numeric columns so a flagged reading can be named with the source's own id
    (e.g. ``table_08/s3``) instead of a bare ``series[index]``.
    """
    header = [_norm_name(h) for h in header]
    if not header:
        return []
    labels = _label_columns(header, rows)
    series = []
    for ci, hname in enumerate(header):
        if ci in labels:
            continue
        values = []
        for r in rows:
            v = r[ci] if ci < len(r) else None
            values.append(_as_float(v))
        finite = [v for v in values if finite_number(v)]
        if not finite:
            continue
        if len(finite) > MAX_SERIES:
            values = values[:MAX_SERIES]
        entry = {
            "name": hname or f"column_{ci}",
            "unit": "unspecified",
            "values": values,
            "evidence_locator": _locator(source, sheet, ci, hname),
            "source_file": str(source),
            "sheet": sheet,
            "column_index": ci,
            # Rows in a generic tabular file/sheet are data-entry order, not a
            # documented measurement axis. Marking the order unverified makes
            # interpret.py emit an unordered summary (min/median/max) instead of
            # a fabricated increasing/decreasing trend that flips when rows are
            # merely re-sorted. Ordered physical traces (wide cohort / 1-D
            # MATLAB vectors) bypass this path and keep their real axis.
            "observation_order": "unverified",
        }
        if labels:
            identities = []
            for r in rows[:len(values)]:
                ident = {}
                if sheet:
                    ident["sheet"] = sheet
                for lc in labels:
                    ident[header[lc] or f"column_{lc}"] = (_norm_name(r[lc]) if lc < len(r) else "")
                identities.append(ident)
            entry["observation_identities"] = identities
        series.append(entry)
    return series


def _detect_wide_cohort(header, data):
    """True when the table is a cohort of curves: a leading identifier column
    followed by >= 2 numeric columns, where each row is one trace/curve keyed by
    its identifier (the raw-bending-traces morphology)."""
    if len(header) < 3:
        return False
    if _as_float(header[0]) is not None:
        return False  # first column is numeric, not an identifier
    ncols = len(header)
    numeric = 0
    for ci in range(1, ncols):
        vals = [_as_float(r[ci]) for r in data if ci < len(r)]
        if any(finite_number(v) for v in vals):
            numeric += 1
    return numeric >= 2


def _wide_cohort_series(source, header, data):
    """Transpose a wide cohort so each row (trace/curve) becomes one series keyed
    by its identifier; the identifier column is provenance, not a numeric series."""
    ncols = len(header)
    series = []
    for ri, row in enumerate(data):
        if not row:
            continue
        rid = _norm_name(row[0])
        if not rid:
            continue
        vals = [_as_float(row[ci]) for ci in range(1, ncols) if ci < len(row)]
        if not any(finite_number(v) for v in vals):
            continue
        series.append({
            "name": rid,
            "unit": "unspecified",
            "values": vals,
            "evidence_locator": f"{source};row[{ri}]:{rid}",
            "source_file": str(source),
            "column_index": None,
        })
    # Judge each trace against the cross-trace cohort baseline rather than its own
    # per-trace jitter, which keeps the trace identifier (coverage/provenance) while
    # avoiding small-sample false positives from a trace's own tiny MAD.
    pooled = [v for s in series for v in (s.get("values") or []) if finite_number(v)]
    if len(pooled) >= 3:
        for s in series:
            s["reference_values"] = list(pooled)
            s["reference_ids"] = ["cohort"]
    return series


def _detect_long_grouped(header, data):
    """Detect a long-format table with a numeric outcome and repeating
    categorical grouping columns (e.g. fold/estimator). Returns (numeric_cols,
    group_cols) or None. A categorical column is a grouping key only when its
    values repeat (distinct count < row count), so a unique sample ID is not a
    grouping key."""
    nrows = len(data)
    if nrows < 3:
        return None
    ncols = len(header)
    numeric_cols = []
    for ci in range(ncols):
        vals = [_as_float(r[ci]) for r in data if ci < len(r)]
        if any(finite_number(v) for v in vals):
            numeric_cols.append(ci)
    if not numeric_cols:
        return None
    group_cols = []
    for ci in range(ncols):
        if ci in numeric_cols:
            continue
        distinct = {_norm_name(r[ci]) for r in data if ci < len(r) and _norm_name(r[ci])}
        if distinct and len(distinct) < nrows:
            group_cols.append(ci)
    if not group_cols:
        return None
    return numeric_cols, group_cols


def _group_rows(data, group_cols):
    groups = {}
    for r in data:
        key = tuple(_norm_name(r[ci]) if ci < len(r) else "" for ci in group_cols)
        groups.setdefault(key, []).append(r)
    return groups


def _group_median_spread(data, group_ci, numeric_ci):
    """Spread of the per-group medians of the numeric outcome; a dimension that
    actually separates the outcome into distinct baseline levels (e.g. fold)
    scores high, while an irrelevant dimension scores near zero."""
    by_val = {}
    for r in data:
        if group_ci >= len(r):
            continue
        by_val.setdefault(_norm_name(r[group_ci]), []).append(
            _as_float(r[numeric_ci]) if numeric_ci < len(r) else None)
    meds = []
    for vals in by_val.values():
        finite = [v for v in vals if finite_number(v)]
        if len(finite) >= 2:
            meds.append(statistics.median(finite))
    if len(meds) < 2:
        return 0.0
    return max(meds) - min(meds)


def _long_grouped_series(source, header, data):
    """Group a numeric outcome by the repeating categorical dimension that most
    separates it into distinct baseline populations (e.g. the fold that carries
    a systematically lower accuracy), so each group is judged against its own
    reference instead of a pooled cross-group reference. reference_ids preserve
    the group identifier."""
    det = _detect_long_grouped(header, data)
    if det is None:
        return None
    numeric_cols, group_cols = det
    numeric_ci = numeric_cols[0]
    ranked = sorted(group_cols, key=lambda gc: -_group_median_spread(data, gc, numeric_ci))
    chosen = None
    chosen_groups = None
    for gc in ranked:
        groups = _group_rows(data, [gc])
        # Group by the separating categorical dimension even when a group holds only
        # two rows (e.g. a fold with two estimator readings). Each group is then
        # judged against its own reference; a group with fewer than three rows is
        # honestly reported not_assessable by interpret.py rather than being merged
        # into a pooled cross-group reference that would flag a legitimate group
        # baseline difference as an anomaly.
        if len(groups) >= 2 and all(len(rows) >= 2 for rows in groups.values()):
            chosen = gc
            chosen_groups = groups
            break
    if chosen is None:
        return None
    # Retain the non-grouping categorical columns (e.g. estimator/sample) per row
    # so a flagged observation can be named with the source's own identity —
    # "f2/est1/s03" — instead of being collapsed to a bare observation index.
    other_cols = [gc for gc in group_cols if gc != chosen]
    out = []
    for key, rows in chosen_groups.items():
        group_map = {_norm_name(header[chosen]): key[0]}
        for ci in numeric_cols:
            vals = []
            identities = []
            for r in rows:
                if ci >= len(r):
                    continue
                vals.append(_as_float(r[ci]))
                ident = {_norm_name(header[chosen]): key[0]}
                for gc in other_cols:
                    ident[_norm_name(header[gc])] = (_norm_name(r[gc]) if gc < len(r) else "")
                identities.append(ident)
            if not any(finite_number(v) for v in vals):
                continue
            out.append({
                "name": _norm_name(header[ci]),
                "unit": "unspecified",
                "values": vals,
                "reference_ids": list(key),
                "group": group_map,
                "observation_order": "unverified",
                "observation_identities": identities,
                "evidence_locator": f"{source};group:{','.join(key)};column[{ci}]:{_norm_name(header[ci])}",
                "source_file": str(source),
            })
    return out


def _strip_index_suffix(name):
    """'readout_05' -> 'readout'; 'readout' -> 'readout'."""
    name = _norm_name(name)
    stripped = re.sub(r"[_\-. ]*\d+$", "", name)
    return stripped or name


def _pool_parallel_sheets(source, series):
    """When a workbook exposes parallel sheets (every sheet carries the same
    numeric measurement, named identically up to a trailing sheet index), the
    numeric columns across sheets are the same quantity; attach the pooled
    cross-sheet values as a shared reference so each sheet's readout is judged
    against the global baseline, while per-sheet provenance is preserved."""
    by_sheet = {}
    for s in series:
        by_sheet.setdefault(s.get("sheet"), []).append(s)
    if len(by_sheet) < 2:
        return series
    stripped_by_sheet = {}
    for sheet, ss in by_sheet.items():
        names = {_strip_index_suffix(x.get("name")) for x in ss if x.get("name")}
        if len(names) == 1:
            stripped_by_sheet[sheet] = names.pop()
    if len(stripped_by_sheet) != len(by_sheet) or len(set(stripped_by_sheet.values())) != 1:
        return series
    pooled = [v for s in series for v in (s.get("values") or []) if finite_number(v)]
    for s in series:
        s["reference_values"] = list(pooled)
        if s.get("sheet"):
            s["reference_ids"] = [s["sheet"]]
        s["pooled_reference"] = True
    return series


# --- format detection -------------------------------------------------------

def detect_format(path):
    p = Path(path)
    ext = p.suffix.lower().lstrip(".")
    if ext in ("csv",):
        return "csv"
    if ext in ("tsv", "tab"):
        return "tsv"
    if ext in ("json", "jsonl", "ndjson"):
        return "json"
    if ext in ("xlsx",):
        return "xlsx"
    if ext in ("xls",):
        return "xls"
    if ext in ("mat",):
        return "mat"
    if ext in ("m",):
        return "matlab_script"
    if ext in ("pdf",):
        return "pdf"
    if ext in ("txt", "log", "dat", "prn"):
        return "text"
    return "unknown"


# --- CSV / TSV --------------------------------------------------------------

def _sniff_delimiter(path, default):
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
            sample = f.read(8192)
    except OSError:
        return default
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
    except csv.Error:
        return default


def _tabular_series(source, header, data):
    """Route a header + rows table to the correct series shape: a wide cohort of
    curves (each row = one trace), a long-format grouped outcome (each group =
    its own reference), or plain per-column numeric series."""
    if _detect_wide_cohort(header, data):
        return _wide_cohort_series(source, header, data)
    grouped = _long_grouped_series(source, header, data)
    if grouped is not None:
        return grouped
    return _column_series(source, header, data)


def extract_csv(path):
    source = Path(path).name
    delim = _sniff_delimiter(path, ",")
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
        rows = [r for r in csv.reader(f, delimiter=delim)]
    if not rows:
        return []
    header, data = rows[0], rows[1:]
    return _tabular_series(source, header, data)


def extract_tsv(path):
    source = Path(path).name
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
        rows = [r for r in csv.reader(f, delimiter="\t")]
    if not rows:
        return []
    header, data = rows[0], rows[1:]
    return _tabular_series(source, header, data)


# --- JSON -------------------------------------------------------------------

def extract_json(path):
    source = Path(path).name
    obj = json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    # Already in the case/series contract shape: pass through untouched.
    if isinstance(obj, dict) and isinstance(obj.get("series"), list):
        return [dict(s, source_file=str(source)) for s in obj["series"]]
    if isinstance(obj, dict):
        cols = {k: v for k, v in obj.items() if isinstance(v, list)}
        out = []
        for k, vals in cols.items():
            vals = [_as_float(v) for v in vals]
            if any(finite_number(v) for v in vals):
                out.append({
                    "name": _norm_name(k), "unit": "unspecified", "values": vals,
                    "evidence_locator": f"{source};key:{_norm_name(k)}",
                    "source_file": str(source),
                })
        return out
    if isinstance(obj, list):
        if all(finite_number(v) for v in obj):
            return [{"name": source, "unit": "unspecified", "values": obj,
                     "evidence_locator": f"{source};array", "source_file": str(source)}]
        if all(isinstance(r, dict) for r in obj):
            # records → transpose to columns
            header = []
            for r in obj:
                for k in r:
                    if k not in header:
                        header.append(k)
            rows = [[r.get(k) for k in header] for r in obj]
            return _column_series(source, header, rows)
    return []


# --- Excel .xlsx ------------------------------------------------------------

def extract_xlsx(path):
    source = Path(path).name
    # Preferred: pandas (scientific-python runtime). Fallback: openpyxl. Last: stdlib zip+xml.
    try:
        import pandas as pd  # noqa: F401
        xl = pd.ExcelFile(path)
        out = []
        for sheet in xl.sheet_names:
            df = xl.parse(sheet, header=0)
            header = [str(c) for c in df.columns]
            rows = df.astype(object).where(df.notna(), None).values.tolist()
            out.extend(_column_series(source, header, rows, sheet=sheet))
        return _pool_parallel_sheets(source, out)
    except Exception:
        pass
    try:
        import openpyxl  # noqa: F401
        from openpyxl import load_workbook
        wb = load_workbook(path, data_only=True, read_only=True)
        out = []
        for ws in wb.worksheets:
            rows = [[c for c in row] for row in ws.iter_rows(values_only=True)]
            if not rows:
                continue
            header, data = rows[0], rows[1:]
            out.extend(_column_series(source, header, data, sheet=ws.title))
        return _pool_parallel_sheets(source, out)
    except Exception:
        pass
    return _pool_parallel_sheets(source, _extract_xlsx_stdlib(path))


def _extract_xlsx_stdlib(path):
    """Minimal .xlsx reader using only the standard library (zip + XML)."""
    source = Path(path).name
    try:
        with zipfile.ZipFile(path) as z:
            shared = _read_shared_strings(z)
            sheet_names = _read_sheet_names(z)
            out = []
            for idx, name in enumerate(sheet_names, start=1):
                rows = _read_sheet_rows(z, f"xl/worksheets/sheet{idx}.xml", shared)
                if not rows:
                    # fall back to rels naming
                    rows = _read_sheet_rows(z, _sheet_file(z, idx), shared)
                if not rows:
                    continue
                header, data = rows[0], rows[1:]
                out.extend(_column_series(source, header, data, sheet=name))
            return out
    except Exception:
        return []


def _read_shared_strings(z):
    try:
        data = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
    except KeyError:
        return []
    return re.findall(r"<t[^>]*>(.*?)</t>", data, flags=re.S)


def _read_sheet_names(z):
    try:
        data = z.read("xl/workbook.xml").decode("utf-8", "replace")
    except KeyError:
        return []
    return re.findall(r'<sheet[^>]*name="([^"]*)"', data)


def _sheet_file(z, idx):
    try:
        rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8", "replace")
    except KeyError:
        return None
    rels_map = dict(re.findall(r'Id="([^"]+)"[^>]*Target="([^"]+)"', rels))
    try:
        wb = z.read("xl/workbook.xml").decode("utf-8", "replace")
    except KeyError:
        return None
    rids = re.findall(r'<sheet[^>]*r:id="([^"]+)"', wb)
    target = rels_map.get(rids[idx - 1] if idx - 1 < len(rids) else "")
    return target.replace("../", "") if target else None


def _read_sheet_rows(z, sheet_file, shared):
    if not sheet_file:
        return []
    try:
        data = z.read(sheet_file).decode("utf-8", "replace")
    except KeyError:
        return []
    cells = {}
    max_row = 0
    max_col = 0
    # Each cell is `<c ...>body</c>` or a self-closing `<c .../>`.
    for m in re.finditer(r"<c([^>]*)>(.*?)</c>|<c([^>]*)/>", data, flags=re.S):
        attrs = m.group(1) or m.group(3) or ""
        body = m.group(2) or ""
        ref = re.search(r'r="([A-Z]+)(\d+)"', attrs)
        if not ref:
            continue
        col = _col_to_index(ref.group(1))
        row = int(ref.group(2))
        ctype_match = re.search(r't="([^"]+)"', attrs)
        ctype = ctype_match.group(1) if ctype_match else None
        vmatch = re.search(r"<v>(.*?)</v>", body, flags=re.S)
        v = vmatch.group(1) if vmatch else None
        imatch = re.search(r"<t[^>]*>(.*?)</t>", body, flags=re.S)
        inline = imatch.group(1) if imatch else None
        if ctype == "s" and v is not None:
            try:
                val = shared[int(v)]
            except (ValueError, IndexError):
                val = None
        elif ctype == "inlineStr" or (inline is not None and v is None):
            val = inline
        else:
            val = v
        cells[(row, col)] = val
        max_row = max(max_row, row)
        max_col = max(max_col, col)
    if max_row == 0:
        return []
    width = max_col + 1
    rows = []
    for r in range(1, max_row + 1):
        rows.append([cells.get((r, c)) for c in range(width)])
    return rows


def _col_to_index(col):
    idx = 0
    for ch in col:
        idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return idx - 1


# --- MATLAB .mat / .m -------------------------------------------------------

def extract_mat(path):
    source = Path(path).name
    try:
        from scipy.io import loadmat
        mat = loadmat(str(path), squeeze_me=True, struct_as_record=True, chars_as_strings=True)
        out = []
        for key, value in mat.items():
            if key.startswith("__"):
                continue
            out.extend(_series_from_matlab_value(source, key, value))
        return out
    except Exception:
        pass
    # ASCII / v4 .mat or plain matrix text fallback.
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return _parse_matlab_text(source, text)


def _series_from_matlab_value(source, key, value):
    import numpy as np
    arr = np.asarray(value)
    if arr.size == 0:
        return []
    if np.issubdtype(arr.dtype, np.number):
        if arr.ndim == 1:
            vals = [None if (isinstance(v, float) and not math.isfinite(v)) else float(v) for v in arr.tolist()]
            return [{"name": key, "unit": "unspecified", "values": vals,
                     "evidence_locator": f"{source};var:{key}", "source_file": str(source)}]
        # 2D: each column is a series
        out = []
        for ci in range(arr.shape[1]):
            col = arr[:, ci].tolist()
            vals = [None if (isinstance(v, float) and not math.isfinite(v)) else float(v) for v in col]
            out.append({"name": f"{key}[{ci}]", "unit": "unspecified", "values": vals,
                        "evidence_locator": f"{source};var:{key};col:{ci}", "source_file": str(source)})
        return out
    return []


_NUMERIC_VECTOR_RE = re.compile(r"([A-Za-z_]\w*)\s*=\s*\[([^\]]*)\]\s*;?")


def _parse_matlab_text(source, text):
    out = []
    for name, body in _NUMERIC_VECTOR_RE.findall(text):
        vals = [_as_float(tok) for tok in re.split(r"[\s,;]+", body) if tok.strip()]
        if any(finite_number(v) for v in vals):
            out.append({"name": name, "unit": "unspecified", "values": vals,
                        "evidence_locator": f"{source};assignment:{name}", "source_file": str(source)})
    return out


def extract_matlab_script(path):
    source = Path(path).name
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return _parse_matlab_text(source, text)


# --- PDF --------------------------------------------------------------------

def extract_pdf(path):
    """Extract numeric series from a PDF only when it holds a genuine dense
    numeric table; prose never contributes a series.

    A paper-backed case usually ships its numeric results in a workbook / MATLAB /
    CSV export, and the paper's body text is captured verbatim by
    `extract_source_text` for narrative (cause / verification / follow-up)
    grounding. But the runtime contract states PDF parsing receives the actual
    PDF without a pre-extracted answer layer — so when a paper itself carries a
    genuine numeric results table (dose/response columns, per-group readouts),
    that table must also be read, not reduced to narrative text alone.

    `_series_from_free_text` enforces the guard that previously blocked prose:
    at least 3 rows, a uniform column width, and every token on those rows
    numeric. Scattered prose numbers therefore still yield no series, while a
    real numeric table contributes columns under their `source:colN` names.
    """
    source = Path(path).name
    text, _pages, _method = _pdf_full_text(path)
    if not text:
        return []
    return _series_from_free_text(source, text)


def _extract_pdf_with(path, source, reader):
    if reader == "pypdf":
        from pypdf import PdfReader
        rd = PdfReader(str(path))
        text = "\n".join((p.extract_text() or "") for p in rd.pages)
        return _series_from_free_text(source, text)
    if reader == "fitz":
        import fitz  # noqa: F401
        doc = fitz.open(str(path))
        text = "\n".join(page.get_text() for page in doc)
        return _series_from_free_text(source, text)
    if reader == "pdfplumber":
        import pdfplumber  # noqa: F401
        with pdfplumber.open(str(path)) as pdf:
            text = "\n".join((pg.extract_text() or "") for pg in pdf.pages)
        return _series_from_free_text(source, text)
    return []


def _extract_pdf_text_stdlib(path, source):
    try:
        data = Path(path).read_bytes()
    except OSError:
        return []
    text = _pdf_raw_text(data)
    return _series_from_free_text(source, text)


def _pdf_text_operators(blob):
    """Recover literal `(string) Tj` / `[ ... ] TJ` show operators from bytes."""
    out = []
    try:
        s = blob.decode("latin-1")
    except Exception:
        return ""
    for m in re.finditer(r"\((.*?)\)\s*Tj", s, flags=re.S):
        out.append(_unescape_pdf_string(m.group(1)))
    for m in re.finditer(r"\[(.*?)\]\s*TJ", s, flags=re.S):
        for sm in re.finditer(r"\((.*?)\)", m.group(1), flags=re.S):
            out.append(_unescape_pdf_string(sm.group(1)))
    return "\n".join(out)


def _pdf_raw_text(data):
    """Best-effort extraction of text-showing operators from raw PDF bytes.

    A real paper PDF is almost always a `/FlateDecode` content stream, so this
    walker decompresses every FlateDecode stream (`zlib` is stdlib) in addition to
    the raw literal-showing operators. Without this, the fallback would recover
    only uncompressed `BT … Tj` streams and silently yield empty/garbage text on
    the actual (compressed) fixed case, breaking the sheet→paper grounding.
    """
    chunks = [data]
    for m in re.finditer(rb"stream\r?\n", data):
        start = m.end()
        end = data.find(b"endstream", start)
        if end == -1:
            continue
        # The stream dictionary sits immediately before the `stream` keyword.
        if b"/FlateDecode" in data[max(0, m.start() - 2048):m.start()]:
            payload = data[start:end]
            # Some writers leave an extra EOL between the `stream` keyword EOL
            # and the compressed payload (`stream\n\r\n<zip>`); zlib requires the
            # RFC1950 header at offset 0, so strip a single leading EOL.
            if payload[:2] == b"\r\n":
                payload = payload[2:]
            elif payload[:1] in (b"\n", b"\r"):
                payload = payload[1:]
            # `/FlateDecode` is zlib (RFC1950); fall back to raw deflate
            # (RFC1951) for non-compliant writers. Trailing EOL before the
            # `endstream` keyword is ignored by zlib.decompress.
            for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
                try:
                    chunks.append(zlib.decompress(payload, wbits))
                    break
                except Exception:
                    continue
    text_parts = [_pdf_text_operators(p) for p in chunks]
    return "\n".join(t for t in text_parts if t)


def _unescape_pdf_string(s):
    return re.sub(r"\\([nrtbf()\\])", lambda m: {
        "n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f",
        "(": "(", ")": ")", "\\": "\\",
    }[m.group(1)], s)


_NUMERIC_LINE_RE = re.compile(r"^[ \t]*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)[ \t,;]+([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")


def _series_from_free_text(source, text):
    """Extract numeric series from free text only when it is a genuine dense
    numeric table: at least 3 rows, a uniform column width, and every token on
    those rows numeric. Prose with scattered numbers — a paper abstract, notes,
    or an instrument log — is never treated as a numeric series.
    """
    rows = []
    for line in text.splitlines():
        toks = line.replace(",", " ").split()
        if len(toks) < 2:
            continue
        fvals = [_as_float(t) for t in toks]
        if all(finite_number(v) for v in fvals):
            rows.append(fvals)
    if len(rows) < 3:
        return []
    width = len(rows[0])
    if any(len(r) != width for r in rows):
        return []
    series = []
    for ci in range(width):
        vals = [r[ci] for r in rows]
        series.append({"name": f"{source}:col{ci}", "unit": "unspecified", "values": vals,
                       "evidence_locator": f"{source};text-table;col{ci}", "source_file": str(source)})
    return series


# --- text -------------------------------------------------------------------

def extract_text(path):
    source = Path(path).name
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return _series_from_free_text(source, text)


# --- source-text evidence (for narrative grounding) -------------------------

_CAPTION_RE = re.compile(
    r"(?i)(?:fig(?:ure)?|table)\s*\.?\s*\d+[.:]?[^\n]{0,400}",
)

_SOURCE_TEXT_MAX_CHARS = 20000
_SOURCE_CAPTION_MAX = 200


def _pdf_full_text(path):
    """Return (text, page_count, method) using the best available PDF reader.

    `method` records which reader produced the text so the caller can attach an
    honest degradation receipt: the stdlib stream-regex fallback recovers only
    literal-showing operators (page count unknown), which is weaker grounding
    than a pypdf/fitz/pdfplumber layout pass.
    """
    try:
        from pypdf import PdfReader
        rd = PdfReader(str(path))
        return "\n".join((pg.extract_text() or "") for pg in rd.pages), len(rd.pages), "pypdf"
    except Exception:
        pass
    try:
        import fitz  # noqa: F401
        doc = fitz.open(str(path))
        return "\n".join(page.get_text() for page in doc), doc.page_count, "fitz"
    except Exception:
        pass
    try:
        import pdfplumber  # noqa: F401
        with pdfplumber.open(str(path)) as pdf:
            return "\n".join((pg.extract_text() or "") for pg in pdf.pages), len(pdf.pages), "pdfplumber"
    except Exception:
        pass
    try:
        return _pdf_raw_text(Path(path).read_bytes()), None, "stdlib-stream-regex"
    except Exception:
        return "", None, "none"


def _captions_from_text(text):
    seen = []
    for m in _CAPTION_RE.finditer(text or ""):
        seg = re.sub(r"\s+", " ", m.group(0)).strip()
        if seg and seg not in seen:
            seen.append(seg)
    return seen[:_SOURCE_CAPTION_MAX]


def _cap_cell_sample(cell, max_len=120):
    """Normalise one evidence cell to a bounded string so a huge/long cell can
    never leak into the evidence bundle. Never fabricates a value."""
    s = ("" if cell is None else str(cell)).strip()
    return s[:max_len] if len(s) > max_len else s


def _workbook_text_evidence(path):
    """Sheet names, header row, non-numeric text cells (labels/notes), and a
    bounded verbatim data-row sample via the stdlib zip+XML reader (no external
    dependency). The data-row sample proves the numeric layer was really read."""
    try:
        with zipfile.ZipFile(path) as z:
            shared = _read_shared_strings(z)
            names = _read_sheet_names(z)
            sheets = []
            for idx, name in enumerate(names, start=1):
                rows = _read_sheet_rows(z, f"xl/worksheets/sheet{idx}.xml", shared)
                if not rows:
                    rows = _read_sheet_rows(z, _sheet_file(z, idx), shared)
                header = [c for c in (rows[0] if rows else []) if c is not None]
                text_cells = []
                for r in rows[1:]:
                    for c in r:
                        # keep only genuinely textual cells (labels/notes), not
                        # numeric cells the stdlib reader returns as strings.
                        if isinstance(c, str) and c.strip() and _as_float(c) is None:
                            text_cells.append(c.strip())
                data_rows = rows[1:] if rows else []
                first_rows = [[_cap_cell_sample(c) for c in r][:40] for r in data_rows[:3]]
                last_rows = ([[_cap_cell_sample(c) for c in r][:40] for r in data_rows[-2:]]
                             if len(data_rows) > 3 else [])
                sheets.append({
                    "name": name,
                    "header": [str(h) for h in header],
                    "text_cells": text_cells[:200],
                    "sample_rows": {
                        "first_rows": first_rows,
                        "last_rows": last_rows,
                        "data_row_count": len(data_rows),
                    },
                })
            return {"sheets": sheets}
    except Exception:
        return {"sheets": []}


def _tabular_header(path, default_delim=","):
    delim = _sniff_delimiter(path, default_delim)
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
            rows = [r for r in csv.reader(f, delimiter=delim)]
    except OSError:
        return []
    if not rows:
        return []
    return [c.strip() for c in rows[0] if c and c.strip()][:200]


def _tabular_sample_rows(path, default_delim=",", first=5, last=2):
    """Bounded verbatim data-row excerpt (first N + last M rows) plus the total
    data-row count. This proves the numeric layer actually read the file and lets
    a second person re-derive any reported value from the real rows. Never
    fabricates; returns empty structures on any read error."""
    delim = _sniff_delimiter(path, default_delim)
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
            rows = [r for r in csv.reader(f, delimiter=delim)]
    except OSError:
        return {"first_rows": [], "last_rows": [], "data_row_count": 0}
    data = rows[1:] if rows else []

    def _cap(row):
        return [_cap_cell_sample(c) for c in row][:40]

    head = [_cap(r) for r in data[:first]]
    tail = [_cap(r) for r in data[-last:]] if last else []
    return {"first_rows": head, "last_rows": tail, "data_row_count": len(data)}


def extract_source_text(path, max_chars=_SOURCE_TEXT_MAX_CHARS):
    """Verbatim source-text evidence for narrative grounding.

    `extract_series` carries the numbers; this carries the words the model must
    read to ground `cause_analysis` / `verification_plan` / `next_experiments`.
    Returns None for unsupported formats and never fabricates values.
    """
    p = Path(path)
    fmt = detect_format(p)
    if fmt == "unknown":
        return None
    rec = {"file": p.name, "path": str(p), "format": fmt}
    try:
        if fmt == "pdf":
            text, pages, method = _pdf_full_text(p)
            rec["text"] = (text or "")[:max_chars]
            rec["captions"] = _captions_from_text(text)
            rec["pages"] = pages
            rec["extraction_method"] = method
            rec["degraded"] = pages is None
        elif fmt in ("xlsx", "xls"):
            rec.update(_workbook_text_evidence(p))
        elif fmt in ("csv", "tsv"):
            delim = "\t" if fmt == "tsv" else ","
            rec["header"] = _tabular_header(p, delim)
            rec["sample_rows"] = _tabular_sample_rows(p, delim)
        elif fmt == "json":
            try:
                obj = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                rec["keys"] = list(obj.keys())[:200] if isinstance(obj, dict) else None
            except Exception:
                rec["keys"] = None
        elif fmt == "mat":
            try:
                from scipy.io import loadmat
                mat = loadmat(str(p), squeeze_me=True, struct_as_record=True, chars_as_strings=True)
                rec["variables"] = [k for k in mat if not k.startswith("__")][:200]
            except Exception:
                rec["variables"] = []
        elif fmt in ("text", "matlab_script"):
            try:
                rec["text"] = p.read_text(encoding="utf-8", errors="replace")[:max_chars]
            except OSError:
                rec["text"] = ""
    except Exception as exc:  # noqa: BLE001
        rec["error"] = f"{type(exc).__name__}: {exc}"
    return rec


# --- unified entry ----------------------------------------------------------

_EXTRACTORS = {
    "csv": extract_csv,
    "tsv": extract_tsv,
    "json": extract_json,
    "xlsx": extract_xlsx,
    "xls": extract_xlsx,
    "mat": extract_mat,
    "matlab_script": extract_matlab_script,
    "pdf": extract_pdf,
    "text": extract_text,
}


def extract_series(path):
    fmt = detect_format(path)
    handler = _EXTRACTORS.get(fmt)
    if handler is None:
        return {
            "series": [],
            "warnings": [],
            "not_verifiable": [{"file": str(path), "format": fmt,
                                "reason": "Unsupported or unrecognized file format; no reader available."}],
        }
    try:
        series = handler(path)
        return {"series": series, "warnings": [], "not_verifiable": []}
    except Exception as exc:  # noqa: BLE001
        return {"series": [], "warnings": [],
                "not_verifiable": [{"file": str(path), "format": fmt,
                                    "reason": f"Reader failed: {type(exc).__name__}: {exc}"}]}


def scan_and_extract(input_dir, case=None):
    """Recursively collect supported data files and extract numeric series.

    Returns a list of series, each tagged with source_file and evidence_locator.
    Files that fail produce a not_verifiable record, never fabricated values.
    """
    root = Path(input_dir)
    series = []
    not_verifiable = []
    source_text = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if _is_control_or_hint_file(path.name):
            continue
        if path.name.startswith(".") or "__pycache__" in path.parts:
            continue
        fmt = detect_format(path)
        if fmt == "unknown":
            continue
        res = extract_series(path)
        series.extend(res["series"])
        not_verifiable.extend(res["not_verifiable"])
        ev = extract_source_text(path)
        if ev:
            source_text.append(ev)
    return {"series": series, "not_verifiable": not_verifiable, "source_text": source_text}


if __name__ == "__main__":
    import argparse
    import sys
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", help="a file or directory to extract")
    args = ap.parse_args()
    p = Path(args.path)
    if p.is_dir():
        result = scan_and_extract(p)
    else:
        result = extract_series(p)
    sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
