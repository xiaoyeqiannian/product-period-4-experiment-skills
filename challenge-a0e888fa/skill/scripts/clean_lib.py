#!/usr/bin/env python3
"""Deterministic, dependency-light primitives for scientific data cleaning.

Only the Python standard library is required. Optional third-party readers
(openpyxl / xlrd) are used when available, with a stdlib XLSX fallback.

Design rules:
  * Preserve raw values; never invent or impute source measurements.
  * Parse numbers with Decimal and explicit locale/rounding rules.
  * Classify missing tokens before unit conversion; keep categories distinct.
  * Record provenance (file, sheet, source row/column, raw value, rule id).
  * Fail loudly (raise DataFormatError) instead of silently dropping cells.
"""
from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import io
import json
import math
import os
import re
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_HALF_DOWN, ROUND_DOWN, ROUND_UP, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path


class DataFormatError(Exception):
    """Raised when an input cannot be decoded/parsed without data loss."""


# ---------------------------------------------------------------------------
# JSON / IO helpers
# ---------------------------------------------------------------------------
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def strict_json_loads(text):
    """Parse JSON, reporting duplicate object keys instead of silently keeping one."""
    duplicates = []

    def hook(pairs):
        seen = {}
        for key, value in pairs:
            if key in seen:
                duplicates.append(key)
            seen[key] = value
        return seen

    obj = json.loads(text, object_pairs_hook=hook)
    return obj, duplicates


def load_json_file(path):
    raw = Path(path).read_bytes()
    text, meta = decode_bytes(raw)
    obj, dups = strict_json_loads(text)
    return obj, {'encoding': meta['encoding'], 'duplicates': dups, 'sha256': sha256_file(path), 'bytes': len(raw)}


def jsonable(value, _seen=None):
    """Convert Decimal/date/Path values to strict-JSON-safe types (no NaN/Inf)."""
    if _seen is None:
        _seen = set()
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        if value == value.to_integral_value():
            try:
                return int(value)
            except Exception:
                return str(value)
        return float(value)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): jsonable(v, _seen) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v, _seen) for v in value]
    return str(value)


def write_json(path, obj, indent=2):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(jsonable(obj), ensure_ascii=False, indent=indent, allow_nan=False)
    path.write_text(text + '\n', encoding='utf-8')
    return path


def write_text(path, text, encoding='utf-8'):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding=encoding, newline='\n') as fh:
        fh.write(text)
    return path


def write_csv_strict(path, header, rows, delimiter=','):
    """Write CSV atomically with strict validation of row width and control chars."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    header = [str(h) for h in header]
    if len(set(header)) != len(header):
        raise DataFormatError('duplicate output header names: %r' % (header,))
    tmp = path.with_suffix(path.suffix + '.tmp')
    with open(tmp, 'w', encoding='utf-8', newline='') as fh:
        writer = csv.writer(fh, delimiter=delimiter, quoting=csv.QUOTE_MINIMAL, lineterminator='\n')
        writer.writerow(header)
        for row in rows:
            if isinstance(row, dict):
                row = [row.get(h, '') for h in header]
            else:
                row = list(row)
            if len(row) != len(header):
                raise DataFormatError('row width %d != header width %d' % (len(row), len(header)))
            out = []
            for cell in row:
                if cell is None:
                    out.append('')
                elif isinstance(cell, bool):
                    out.append('true' if cell else 'false')
                elif isinstance(cell, Decimal):
                    out.append(format(cell, 'f'))
                else:
                    s = str(cell)
                    if '\x00' in s:
                        raise DataFormatError('NUL byte in output cell')
                    out.append(s)
            writer.writerow(out)
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------------------
# Text decoding (BOM / UTF-16 / legacy / mojibake recovery)
# ---------------------------------------------------------------------------
# utf-16/utf-32 are only tried when a BOM or NUL-byte pattern is present:
# Python's codecs decode arbitrary even-length bytes as UTF-16 without error.
_ENCODING_ORDER = ['utf-8-sig', 'utf-8', 'gb18030', 'big5', 'shift_jis', 'cp1252', 'latin-1']


def _bom_encoding(data):
    if data.startswith(b'\xef\xbb\xbf'):
        return 'utf-8-sig'
    if data.startswith(b'\xff\xfe\x00\x00') or data.startswith(b'\x00\x00\xfe\xff'):
        return 'utf-32'
    if data.startswith(b'\xff\xfe') or data.startswith(b'\xfe\xff'):
        return 'utf-16'
    return None


def _looks_utf16_no_bom(data):
    sample = data[:400]
    if len(sample) < 4:
        return None
    even_nul = sum(1 for i in range(0, len(sample), 2) if sample[i] == 0)
    odd_nul = sum(1 for i in range(1, len(sample), 2) if sample[i] == 0)
    half = len(sample) // 2
    if odd_nul > half * 0.3 and even_nul < half * 0.05:
        return 'utf-16-le'
    if even_nul > half * 0.3 and odd_nul < half * 0.05:
        return 'utf-16-be'
    return None


def _mojibake_repair(text):
    """Repair common UTF-8-decoded-as-cp1252/latin-1 mojibake when unambiguous."""
    suspicious = re.search(r'[\u00c2-\u00f4][\u0080-\u00bf]', text)
    if not suspicious:
        return text, False
    for enc in ('cp1252', 'latin-1'):
        try:
            candidate = text.encode(enc).decode('utf-8')
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if candidate != text and '\ufffd' not in candidate:
            return candidate, True
    return text, False


def _text_penalty(text, enc):
    """Heuristic plausibility score used only to arbitrate legacy encodings."""
    pua = sum(1 for c in text if 0xE000 <= ord(c) <= 0xF8FF)
    ctrl = sum(1 for c in text if (ord(c) < 32 and c not in '\t\n\r') or 0x7F <= ord(c) < 0xA0)
    repl = text.count('\ufffd')
    cjk = sum(1 for c in text if 0x4E00 <= ord(c) <= 0x9FFF)
    kana = sum(1 for c in text if 0x3040 <= ord(c) <= 0x30FF)
    hangul = sum(1 for c in text if 0xAC00 <= ord(c) <= 0xD7AF)
    latin_ext = 0
    for c in text:
        o = ord(c)
        if 0x00A1 <= o <= 0x00FF and c not in '\u00b0\u00b1\u00b2\u00b3\u00b5\u00d7\u00f7':
            latin_ext += 1
    suspicious = sum(text.count(m) for m in ('Ã', 'Â', 'â€', 'ï¿½', 'Ð'))
    score = pua * 20 + ctrl * 20 + repl * 20 + suspicious * 5
    if enc in ('gb18030', 'big5', 'shift_jis'):
        score += max(0, latin_ext - 2) * 0.5
        if cjk:
            score += kana * 2 + hangul * 2
    else:
        if cjk:
            score += 5 + cjk * 0.2
        score += latin_ext * 0.1
    return score


def decode_bytes(data, forced=None):
    """Decode bytes with strict encodings, recording BOM/encoding/repair evidence."""
    if forced:
        try:
            text = data.decode(forced)
            return text.lstrip('\ufeff'), {'encoding': forced, 'bom': False, 'repaired_mojibake': False, 'warnings': [], 'confidence': 'forced'}
        except UnicodeDecodeError as exc:
            raise DataFormatError('forced encoding %s failed: %s' % (forced, exc))
    bom = _bom_encoding(data)
    if bom:
        try:
            text = data.decode(bom)
            return text.lstrip('\ufeff'), {'encoding': bom, 'bom': True, 'repaired_mojibake': False, 'warnings': [], 'confidence': 'bom'}
        except UnicodeDecodeError:
            pass
    # UTF-16/32 without BOM is only plausible when NUL bytes show a wide pattern.
    u16 = _looks_utf16_no_bom(data)
    if u16:
        try:
            text = data.decode(u16)
            if '\x00' not in text:
                return text.lstrip('\ufeff'), {'encoding': u16, 'bom': False, 'repaired_mojibake': False, 'warnings': [], 'confidence': 'high'}
        except UnicodeDecodeError:
            pass
    # UTF-8 first: it is strict and modern files dominate. Repair mojibake if
    # a UTF-8 file was previously transcoded through cp1252/latin-1.
    try:
        text = data.decode('utf-8-sig')
        repaired = False
        if b'\xef\xbb\xbf' not in data[:3]:
            text2, repaired = _mojibake_repair(text)
            text = text2
        warnings = []
        if '\ufffd' in text:
            warnings.append('replacement_character_present')
        return text.lstrip('\ufeff'), {
            'encoding': 'utf-8-sig' if data.startswith(b'\xef\xbb\xbf') else 'utf-8',
            'bom': data.startswith(b'\xef\xbb\xbf'), 'repaired_mojibake': repaired,
            'warnings': warnings, 'confidence': 'high',
        }
    except UnicodeDecodeError:
        pass
    # Legacy encodings: decode all plausible candidates and arbitrate by
    # plausibility (e.g. Big5 bytes often also decode as GB18030 without error).
    candidates = []
    for enc in _ENCODING_ORDER:
        if enc.startswith('utf'):
            continue
        try:
            text = data.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
        if '\x00' in text:
            continue
        text2, repaired = _mojibake_repair(text)
        score = _text_penalty(text2, enc)
        candidates.append((score, _ENCODING_ORDER.index(enc), enc, text2, repaired))
    if not candidates:
        raise DataFormatError('unable to decode input with supported encodings')
    candidates.sort(key=lambda item: (item[0], item[1]))
    score, _, enc, text, repaired = candidates[0]
    warnings = []
    if '\ufffd' in text:
        warnings.append('replacement_character_present')
    if enc in ('latin-1', 'cp1252') and any(ord(c) > 127 for c in text):
        warnings.append('legacy_encoding_fallback')
    if enc in ('gb18030', 'big5', 'shift_jis'):
        warnings.append('legacy_cjk_encoding:%s' % enc)
    confidence = 'medium' if score < 1 else 'low'
    return text.lstrip('\ufeff'), {
        'encoding': enc, 'bom': False, 'repaired_mojibake': repaired,
        'warnings': warnings, 'confidence': confidence,
    }


# ---------------------------------------------------------------------------
# CSV / delimited parsing
# ---------------------------------------------------------------------------
def sniff_delimiter(text):
    """Choose among comma/tab/semicolon/pipe by consistency of parsed widths."""
    lines = [ln for ln in text.splitlines() if ln.strip()][:60]
    if not lines:
        return ',', {'candidates': {}, 'reason': 'empty'}
    best = None
    scores = {}
    for delim in [',', '\t', ';', '|']:
        widths = []
        try:
            for row in csv.reader(io.StringIO('\n'.join(lines)), delimiter=delim):
                widths.append(len(row))
        except csv.Error:
            continue
        if not widths:
            continue
        multi = sum(1 for w in widths if w > 1)
        mode = max(set(widths), key=widths.count)
        consistent = sum(1 for w in widths if w == mode)
        score = (multi, consistent / len(widths), mode, delim == ',')
        scores[delim] = {'multi': multi, 'consistent': round(consistent / len(widths), 3), 'mode_width': mode}
        if best is None or score > best[0]:
            best = (score, delim)
    if best is None:
        return ',', {'candidates': scores, 'reason': 'sniff_failed'}
    return best[1], {'candidates': scores, 'reason': 'consistent_width'}


def _rename_duplicate_headers(headers):
    counts = {}
    out = []
    mapping = []
    for i, name in enumerate(headers):
        clean = name if name is not None else ''
        clean = str(clean)
        base = clean if clean != '' else 'column_%d' % (i + 1)
        if base in counts:
            counts[base] += 1
            new = '%s__%d' % (base, counts[base])
            while new in counts:
                counts[base] += 1
                new = '%s__%d' % (base, counts[base])
            counts[new] = 1
            mapping.append({'index': i, 'original': clean, 'renamed': new})
            out.append(new)
        else:
            counts[base] = 1
            out.append(base)
    return out, mapping


def read_delimited_text(text, delimiter=None, source_name='<text>', encoding_meta=None, header_row=0):
    """Parse delimited text, keeping source line numbers and width evidence."""
    if delimiter is None:
        delimiter, sniff = sniff_delimiter(text)
    else:
        sniff = {'reason': 'explicit'}
    parsed = []
    line_starts = []
    parse_error = None
    def _parse_csv(strict):
        out = []
        starts = []
        reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=strict)
        prev = 0
        for row in reader:
            out.append(row)
            starts.append(prev + 1)
            prev = reader.line_num
        return out, starts
    try:
        parsed, line_starts = _parse_csv(True)
    except csv.Error as exc:
        parse_error = str(exc)
        # Recover with the non-strict parser so rows before/after a malformed
        # quote are not silently lost; the fault is reported in warnings.
        try:
            parsed, line_starts = _parse_csv(False)
        except csv.Error as exc2:
            raise DataFormatError('%s: CSV parse error: %s; recovery failed: %s' % (source_name, exc, exc2))
    # Drop leading fully-empty rows but remember their physical lines.
    while parsed and not any(str(c).strip() for c in parsed[0]):
        parsed.pop(0)
        line_starts.pop(0)
    if not parsed:
        return {
            'name': source_name, 'headers': [], 'original_headers': [], 'rows': [],
            'source_rows': [], 'delimiter': delimiter, 'encoding': (encoding_meta or {}).get('encoding'),
            'encoding_meta': encoding_meta or {}, 'warnings': ['empty_table'],
            'width_issues': [], 'header_mapping': [], 'line_starts': [],
        }
    preamble_rows = []
    if header_row > 0:
        parsed = parsed[header_row:]
        line_starts = line_starts[header_row:]
    else:
        # Skip a single-cell title/preamble row when the next row is clearly a
        # multi-column header; preserve the physical line numbers.
        while len(parsed) >= 2:
            ne0 = sum(1 for c in parsed[0] if str(c).strip())
            ne1 = sum(1 for c in parsed[1] if str(c).strip())
            if ne0 == 1 and ne1 >= 2 and len(parsed[0]) <= len(parsed[1]):
                preamble_rows.append(line_starts[0])
                parsed.pop(0)
                line_starts.pop(0)
            else:
                break
    header_cells = parsed[0]
    headers, mapping = _rename_duplicate_headers(header_cells)
    rows = []
    source_rows = []
    width_issues = []
    expected = len(headers)
    for idx, cells in enumerate(parsed[1:], start=1):
        if not any(str(c).strip() for c in cells):
            continue
        if len(cells) != expected:
            width_issues.append({
                'source_row': line_starts[idx], 'expected_width': expected, 'actual_width': len(cells),
                'action': 'pad_or_flag',
            })
            if len(cells) < expected:
                cells = cells + [''] * (expected - len(cells))
            else:
                # Preserve overflow cells in an extra column rather than dropping values.
                extra = len(cells) - expected
                for j in range(extra):
                    headers.append('%s__extra_%d' % (headers[expected - 1] if headers else 'col', j + 1))
                    mapping.append({'index': expected + j, 'original': '', 'renamed': headers[-1], 'reason': 'overflow_cell'})
                expected = len(headers)
        rec = {headers[i]: cells[i] if i < len(cells) else '' for i in range(expected)}
        rec['_source_row'] = line_starts[idx]
        rows.append(rec)
        source_rows.append(line_starts[idx])
    warnings = list((encoding_meta or {}).get('warnings', []))
    if parse_error:
        warnings.append('csv_parse_error_recovered:%s' % parse_error)
    if preamble_rows:
        warnings.append('preamble_rows_skipped:%d' % len(preamble_rows))
    if width_issues:
        warnings.append('row_width_issues:%d' % len(width_issues))
    if mapping:
        warnings.append('renamed_duplicate_headers:%d' % len([m for m in mapping if '__' in m.get('renamed', '')]))
    return {
        'name': source_name, 'headers': headers, 'original_headers': header_cells, 'rows': rows,
        'source_rows': source_rows, 'delimiter': delimiter, 'encoding': (encoding_meta or {}).get('encoding'),
        'encoding_meta': encoding_meta or {}, 'warnings': warnings, 'width_issues': width_issues,
        'header_mapping': mapping, 'line_starts': line_starts, 'sniff': sniff,
        'parse_error': parse_error, 'preamble_rows': preamble_rows,
    }


def read_delimited_file(path, encoding=None, delimiter=None, header_row=0):
    data = Path(path).read_bytes()
    text, meta = decode_bytes(data, forced=encoding)
    table = read_delimited_text(text, delimiter=delimiter, source_name=Path(path).name, encoding_meta=meta, header_row=header_row)
    table['path'] = str(path)
    table['sha256'] = sha256_file(path)
    table['bytes'] = len(data)
    return table


# ---------------------------------------------------------------------------
# Excel readers (XLSX stdlib fallback + optional openpyxl / xlrd)
# ---------------------------------------------------------------------------
_NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
       'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}


def _col_letters_to_index(ref):
    letters = ''.join(ch for ch in ref if ch.isalpha())
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch.upper()) - 64)
    return n - 1 if n else 0


def read_xlsx_stdlib(path):
    """Read XLSX with stdlib zip/XML, preserving raw numeric strings and date system."""
    path = Path(path)
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        workbook_xml = zf.read('xl/workbook.xml').decode('utf-8')
        wb_root = ET.fromstring(workbook_xml)
        date1904 = False
        wb_pr = wb_root.find('m:workbookPr', _NS)
        if wb_pr is not None and wb_pr.get('date1904') in ('1', 'true', 'True'):
            date1904 = True
        rels_xml = zf.read('xl/_rels/workbook.xml.rels').decode('utf-8')
        rels_root = ET.fromstring(rels_xml)
        rel_targets = {}
        for rel in rels_root:
            rel_targets[rel.get('Id')] = rel.get('Target')
        shared = []
        if 'xl/sharedStrings.xml' in names:
            ss_root = ET.fromstring(zf.read('xl/sharedStrings.xml'))
            for si in ss_root.findall('m:si', _NS):
                parts = [t.text or '' for t in si.iter('{%s}t' % _NS['m'])]
                shared.append(''.join(parts))
        sheets = []
        for sheet in wb_root.findall('m:sheets/m:sheet', _NS):
            name = sheet.get('name')
            rid = sheet.get('{%s}id' % _NS['r'])
            target = rel_targets.get(rid, '')
            if target.startswith('/'):
                target = target.lstrip('/')
            elif not target.startswith('xl/'):
                target = 'xl/' + target
            if target not in names:
                continue
            root = ET.fromstring(zf.read(target))
            raw_rows = []
            for row in root.findall('m:sheetData/m:row', _NS):
                row_num = int(row.get('r', len(raw_rows) + 1))
                cells = {}
                for c in row.findall('m:c', _NS):
                    ref = c.get('r', '')
                    col = _col_letters_to_index(ref) if ref else len(cells)
                    ctype = c.get('t')
                    v = c.find('m:v', _NS)
                    if ctype == 'inlineStr':
                        is_el = c.find('m:is', _NS)
                        val = ''.join(t.text or '' for t in is_el.iter('{%s}t' % _NS['m'])) if is_el is not None else ''
                    elif ctype == 's' and v is not None:
                        try:
                            val = shared[int(v.text)]
                        except Exception:
                            val = v.text
                    elif ctype == 'b' and v is not None:
                        val = 'true' if v.text == '1' else 'false'
                    elif ctype == 'str' and v is not None:
                        val = v.text
                    elif v is not None:
                        val = v.text
                    else:
                        val = ''
                    cells[col] = val
                width = max(cells.keys()) + 1 if cells else 0
                raw_rows.append({'row_num': row_num, 'cells': [cells.get(i, '') for i in range(width)]})
            sheets.append({'name': name, 'raw_rows': raw_rows})
    out = []
    for sheet in sheets:
        rows = sheet['raw_rows']
        while rows and not any(str(c).strip() for c in rows[0]['cells']):
            rows.pop(0)
        preamble = []
        while len(rows) >= 2:
            ne0 = sum(1 for c in rows[0]['cells'] if str(c).strip())
            ne1 = sum(1 for c in rows[1]['cells'] if str(c).strip())
            if ne0 == 1 and ne1 >= 2 and len(rows[0]['cells']) <= len(rows[1]['cells']):
                preamble.append(rows[0]['row_num'])
                rows.pop(0)
            else:
                break
        if not rows:
            out.append({'name': sheet['name'], 'headers': [], 'original_headers': [], 'rows': [],
                        'source_rows': [], 'date_system': '1904' if date1904 else '1900',
                        'warnings': ['empty_sheet']})
            continue
        headers, mapping = _rename_duplicate_headers(rows[0]['cells'])
        data_rows = []
        src_rows = []
        width_issues = []
        for r in rows[1:]:
            cells = r['cells']
            if not any(str(c).strip() for c in cells):
                continue
            if len(cells) != len(headers):
                width_issues.append({'source_row': r['row_num'], 'expected_width': len(headers), 'actual_width': len(cells)})
                if len(cells) < len(headers):
                    cells = cells + [''] * (len(headers) - len(cells))
                else:
                    for j in range(len(cells) - len(headers)):
                        headers.append('%s__extra_%d' % (headers[-1], j + 1))
                        mapping.append({'index': len(headers) - 1, 'original': '', 'renamed': headers[-1], 'reason': 'overflow_cell'})
            rec = {headers[i]: cells[i] for i in range(len(headers))}
            rec['_source_row'] = r['row_num']
            data_rows.append(rec)
            src_rows.append(r['row_num'])
        out.append({
            'name': sheet['name'], 'headers': headers, 'original_headers': rows[0]['cells'],
            'rows': data_rows, 'source_rows': src_rows,
            'date_system': '1904' if date1904 else '1900',
            'warnings': (['preamble_rows_skipped:%d' % len(preamble)] if preamble else []),
            'width_issues': width_issues, 'header_mapping': mapping,
            'preamble_rows': preamble,
        })
    return out


def read_xlsx(path):
    """Read all sheets; try openpyxl first for metadata then fallback to stdlib raw."""
    path = Path(path)
    try:
        sheets = read_xlsx_stdlib(path)
        meta = {'reader': 'stdlib_xml', 'date_system': sheets[0].get('date_system') if sheets else '1900'}
        return sheets, meta
    except Exception as exc:
        try:
            import openpyxl  # type: ignore
            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            date_system = '1904' if getattr(wb, 'epoch', _dt.datetime(1899, 12, 30)).year == 1904 else '1900'
            sheets = []
            for ws in wb.worksheets:
                raw = [[('' if v is None else v) for v in row] for row in ws.iter_rows(values_only=True)]
                while raw and not any(str(c).strip() for c in raw[0]):
                    raw.pop(0)
                if not raw:
                    sheets.append({'name': ws.title, 'headers': [], 'original_headers': [], 'rows': [], 'source_rows': [], 'date_system': date_system, 'warnings': ['empty_sheet']})
                    continue
                headers, mapping = _rename_duplicate_headers([str(c) for c in raw[0]])
                rows = []
                src_rows = []
                for i, cells in enumerate(raw[1:], start=2):
                    if not any(str(c).strip() for c in cells):
                        continue
                    cells = ['' if c is None else c for c in cells]
                    if len(cells) < len(headers):
                        cells += [''] * (len(headers) - len(cells))
                    rec = {headers[j]: cells[j] for j in range(len(headers))}
                    rec['_source_row'] = i
                    rows.append(rec)
                    src_rows.append(i)
                sheets.append({'name': ws.title, 'headers': headers, 'original_headers': [str(c) for c in raw[0]], 'rows': rows, 'source_rows': src_rows, 'date_system': date_system, 'warnings': [], 'width_issues': [], 'header_mapping': mapping})
            wb.close()
            return sheets, {'reader': 'openpyxl_fallback', 'date_system': date_system, 'error_stdlib': str(exc)[:200]}
        except Exception as exc2:
            raise DataFormatError('%s: unable to read XLSX (%s; %s)' % (path.name, exc, exc2))


def read_xls(path):
    """Read legacy .xls via xlrd if available, preserving datemode (1900/1904)."""
    try:
        import xlrd  # type: ignore
    except Exception as exc:
        raise DataFormatError('%s: .xls requires xlrd (%s)' % (Path(path).name, exc))
    book = xlrd.open_workbook(str(path), on_demand=True)
    date_system = '1904' if book.datemode == 1 else '1900'
    sheets = []
    for name in book.sheet_names():
        ws = book.sheet_by_name(name)
        raw = [[ws.cell_value(r, c) for c in range(ws.ncols)] for r in range(ws.nrows)]
        while raw and not any(str(c).strip() for c in raw[0]):
            raw.pop(0)
        if not raw:
            sheets.append({'name': name, 'headers': [], 'original_headers': [], 'rows': [], 'source_rows': [], 'date_system': date_system, 'warnings': ['empty_sheet']})
            continue
        headers, mapping = _rename_duplicate_headers([str(c) for c in raw[0]])
        rows = []
        src_rows = []
        for i, cells in enumerate(raw[1:], start=2):
            if not any(str(c).strip() for c in cells):
                continue
            cells = ['' if c is None else c for c in cells]
            if len(cells) < len(headers):
                cells += [''] * (len(headers) - len(cells))
            rec = {headers[j]: cells[j] for j in range(len(headers))}
            rec['_source_row'] = i
            rows.append(rec)
            src_rows.append(i)
        sheets.append({'name': name, 'headers': headers, 'original_headers': [str(c) for c in raw[0]], 'rows': rows, 'source_rows': src_rows, 'date_system': date_system, 'warnings': [], 'width_issues': [], 'header_mapping': mapping})
    book.release_resources()
    return sheets, {'reader': 'xlrd', 'date_system': date_system}


def read_table(path, encoding=None, delimiter=None, header_row=0, sheet=None):
    """Read a table file, returning list of sheet/table dicts plus metadata."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in ('.xlsx', '.xlsm'):
        sheets, meta = read_xlsx(path)
        for s in sheets:
            s['path'] = str(path)
            s['sha256'] = sha256_file(path)
            s['bytes'] = path.stat().st_size
            s['encoding'] = 'xlsx(zip/xml)'
        if sheet is not None:
            sheets = [s for s in sheets if s['name'] == sheet]
        return sheets, meta
    if suffix == '.xls':
        sheets, meta = read_xls(path)
        for s in sheets:
            s['path'] = str(path)
            s['sha256'] = sha256_file(path)
            s['bytes'] = path.stat().st_size
            s['encoding'] = 'xls(binary)'
        if sheet is not None:
            sheets = [s for s in sheets if s['name'] == sheet]
        return sheets, meta
    table = read_delimited_file(path, encoding=encoding, delimiter=delimiter, header_row=header_row)
    return [table], {'reader': 'csv', 'delimiter': table['delimiter'], 'encoding': table['encoding']}


# ---------------------------------------------------------------------------
# Missing values and numeric parsing
# ---------------------------------------------------------------------------
DEFAULT_MISSING_TOKENS = {
    '', 'na', 'n/a', 'nan', 'null', 'none', 'missing', 'not available',
    'n.a.', 'n.d.', 'nd', 'not detected', 'below detection limit', 'bdl', '<lod', '< loq',
    'not measured', 'no data', '?', '--', '-',
}
NOT_APPLICABLE_TOKENS = {'not applicable', 'n/a (not applicable)', 'not-applicable', '不适用'}
ZERO_TOKENS = {'0', '0.0', '0.00', '+0', '-0'}
DETECT_TOKENS = {'nd', 'n.d.', 'not detected', 'not detected (nd)', 'none detected'}
BELOW_LOD_TOKENS = {'<lod', '< lod', '<loq', '< loq', 'bdl', 'below detection limit', 'below loq', 'below lod'}


def norm_token(value):
    if value is None:
        return ''
    s = unicodedata.normalize('NFKC', str(value)).strip().casefold()
    s = re.sub(r'\s+', ' ', s)
    return s


def classify_token(value, field_rule=None):
    """Return (category, normalized_token). Categories are never conflated."""
    field_rule = field_rule or {}
    tok = norm_token(value)
    if tok == '':
        return 'empty', tok
    mapping = {}
    for k, v in (field_rule.get('missing_token_map') or {}).items():
        mapping[norm_token(k)] = str(v)
    if tok in mapping:
        return mapping[tok], tok
    for cat, tokens in (('not_detected', DETECT_TOKENS), ('below_detection_limit', BELOW_LOD_TOKENS),
                        ('not_applicable', NOT_APPLICABLE_TOKENS), ('zero', ZERO_TOKENS)):
        if tok in tokens:
            return cat, tok
    missing_tokens = field_rule.get('missing_tokens')
    use_defaults = field_rule.get('use_default_missing', True)
    # Identifier columns may legitimately contain tokens such as "NA"; only
    # treat them as missing when the work order/dictionary says so.
    if (field_rule.get('type') or '').lower() == 'id':
        use_defaults = field_rule.get('use_default_missing', False)
    if missing_tokens:
        if tok in {norm_token(t) for t in missing_tokens}:
            return 'declared_missing_code', tok
    if use_defaults and tok in DEFAULT_MISSING_TOKENS:
        return ('empty' if tok == '' else 'declared_missing_code'), tok
    return 'present', tok


_NUM_RE = re.compile(r'^[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?$')


def parse_decimal(raw, decimal_style='auto', allow_thousands=True):
    """Parse a numeric cell into Decimal with explicit locale handling.

    decimal_style: 'dot' (1,234.5), 'comma' (1.234,5), 'thousands_comma' (1,234),
                   'thousands_dot' (1.234), or 'auto'.
    Returns (Decimal|None, info_dict). Ambiguous strings are reported, not guessed silently.
    """
    info = {'raw': raw, 'style': decimal_style, 'warnings': []}
    if raw is None:
        return None, info
    if isinstance(raw, Decimal):
        return raw, info
    if isinstance(raw, bool):
        return None, info
    if isinstance(raw, int):
        return Decimal(raw), info
    if isinstance(raw, float):
        if math.isnan(raw) or math.isinf(raw):
            info['warnings'].append('non_finite_float')
            return None, info
        return Decimal(str(raw)), info
    s = str(raw).strip()
    if s == '':
        return None, info
    # Normalize unicode minus and full-width digits, but never strip internal text.
    s = s.replace('\u2212', '-').replace('\u2013', '-').replace('\u2014', '-')
    s = unicodedata.normalize('NFKC', s)
    s = re.sub(r'\s+', '', s)
    if s.lower() in ('nan', 'inf', '+inf', '-inf', 'infinity', '+infinity', '-infinity'):
        info['warnings'].append('non_finite_token')
        return None, info
    if not re.search(r'\d', s):
        info['warnings'].append('no_digits')
        return None, info
    # Strip surrounding quotes/parentheses-negative is intentionally NOT applied silently.
    if s.startswith('+'):
        s = s[1:]
    if ',' in s and '.' in s:
        last_comma = s.rfind(',')
        last_dot = s.rfind('.')
        if last_dot > last_comma:
            # 1,234.5
            if decimal_style in ('comma',):
                info['warnings'].append('mixed_separators_style_override')
            s2 = s.replace(',', '')
        else:
            # 1.234,5
            s2 = s.replace('.', '').replace(',', '.')
            if decimal_style in ('dot', 'thousands_comma'):
                info['warnings'].append('mixed_separators_style_override')
    elif ',' in s:
        if decimal_style == 'comma':
            s2 = s.replace('.', '').replace(',', '.')
        elif decimal_style in ('dot', 'thousands_comma'):
            s2 = s.replace(',', '')
        elif decimal_style == 'thousands_dot':
            info['warnings'].append('comma_with_thousands_dot_style')
            s2 = s.replace(',', '.')
        else:
            # auto: 1,234 -> ambiguous between 1.234 and 1234
            if re.fullmatch(r'[+-]?\d{1,3}(?:,\d{3})+', s):
                info['warnings'].append('ambiguous_comma_thousands_assumed')
                s2 = s.replace(',', '')
            elif re.fullmatch(r'[+-]?\d+,\d+', s):
                info['warnings'].append('ambiguous_comma_decimal_assumed')
                s2 = s.replace(',', '.')
            else:
                info['warnings'].append('unparseable_comma')
                return None, info
    elif '.' in s:
        if decimal_style == 'thousands_dot':
            s2 = s.replace('.', '')
        elif decimal_style == 'comma':
            s2 = s.replace('.', '')
        else:
            if s.count('.') > 1:
                info['warnings'].append('multiple_dots')
                return None, info
            s2 = s
    else:
        s2 = s
    if not _NUM_RE.match(s2) and not re.fullmatch(r'[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?', s2):
        info['warnings'].append('unparseable')
        return None, info
    try:
        val = Decimal(s2)
    except (InvalidOperation, ValueError):
        info['warnings'].append('invalid_decimal')
        return None, info
    if not val.is_finite():
        info['warnings'].append('non_finite_decimal')
        return None, info
    return val, info


# ---------------------------------------------------------------------------
# Units and conversions
# ---------------------------------------------------------------------------
# Factors map each unit to the base unit of its dimension using exact Decimal.
UNIT_FACTORS = {
    'mass_concentration': {
        'g/l': Decimal('1'), 'mg/l': Decimal('0.001'), 'ug/l': Decimal('0.000001'),
        'ng/l': Decimal('0.000000001'), 'pg/l': Decimal('0.000000000001'),
        'kg/l': Decimal('1000'), 'mg/ml': Decimal('1'), 'ug/ml': Decimal('0.001'),
        'ng/ml': Decimal('0.000001'), 'pg/ml': Decimal('0.000000001'),
        'g/ml': Decimal('1000'), 'g/dl': Decimal('10'), 'mg/dl': Decimal('0.01'),
        'ug/dl': Decimal('0.00001'), 'ng/dl': Decimal('0.0000001'),
        'kg/m3': Decimal('1'), 'g/m3': Decimal('0.001'), 'mg/m3': Decimal('0.000001'),
        'ug/m3': Decimal('0.000000001'),
    },
    'molar_concentration': {
        'mol/l': Decimal('1'), 'm': Decimal('1'), 'mmol/l': Decimal('0.001'), 'mm': Decimal('0.001'),
        'umol/l': Decimal('0.000001'), 'um': Decimal('0.000001'), 'nmol/l': Decimal('0.000000001'),
        'nm': Decimal('0.000000001'), 'pmol/l': Decimal('0.000000000001'), 'pm': Decimal('0.000000000001'),
    },
    'mass': {
        'kg': Decimal('1000'), 'g': Decimal('1'), 'mg': Decimal('0.001'), 'ug': Decimal('0.000001'),
        'ng': Decimal('0.000000001'), 'pg': Decimal('0.000000000001'), 't': Decimal('1000000'),
    },
    'volume': {
        'l': Decimal('1'), 'ml': Decimal('0.001'), 'ul': Decimal('0.000001'), 'nl': Decimal('0.000000001'),
        'dl': Decimal('0.1'), 'm3': Decimal('1000'), 'cm3': Decimal('0.001'), 'mm3': Decimal('0.000001'),
    },
    'length': {
        'km': Decimal('1000'), 'm': Decimal('1'), 'cm': Decimal('0.01'), 'mm': Decimal('0.001'),
        'um': Decimal('0.000001'), 'nm': Decimal('0.000000001'), 'pm': Decimal('0.000000000001'),
        'angstrom': Decimal('0.0000000001'),
    },
    'pressure': {
        'pa': Decimal('1'), 'kpa': Decimal('1000'), 'mpa': Decimal('1000000'), 'gpa': Decimal('1000000000'),
        'bar': Decimal('100000'), 'mbar': Decimal('100'), 'atm': Decimal('101325'),
        'mmhg': Decimal('133.322387415'), 'torr': Decimal('133.322368421'), 'psi': Decimal('6894.757293168'),
    },
    'time': {
        's': Decimal('1'), 'sec': Decimal('1'), 'min': Decimal('60'), 'h': Decimal('3600'),
        'hr': Decimal('3600'), 'd': Decimal('86400'), 'day': Decimal('86400'),
    },
    'energy': {
        'j': Decimal('1'), 'kj': Decimal('1000'), 'mj': Decimal('1000000'), 'cal': Decimal('4.184'),
        'kcal': Decimal('4184'), 'ev': Decimal('0.0000000000000000001602176634'),
    },
    'fraction': {
        '%': Decimal('0.01'), 'percent': Decimal('0.01'), 'ppm': Decimal('0.000001'),
        'ppb': Decimal('0.000000001'), 'ppt': Decimal('0.000000000001'),
    },
}
UNIT_ALIASES = {
    '\u00b5g': 'ug', '\u03bcg': 'ug', 'mcg': 'ug', '\u00b5l': 'ul', '\u03bcl': 'ul',
    '\u00b5m': 'um', '\u03bcm': 'um', '\u00b5mol': 'umol', '\u03bcmol': 'umol',
    '\u00b0c': 'c', '\u2103': 'c', 'degc': 'c', 'degreec': 'c', 'celsius': 'c',
    '\u00b0f': 'f', '\u2109': 'f', 'degf': 'f', 'degreef': 'f', 'fahrenheit': 'f',
    'kelvin': 'k', 'degk': 'k', '\u212a': 'k', '\u03a9': 'ohm',
    'litre': 'l', 'liter': 'l', 'metre': 'm', 'meter': 'm', 'gram': 'g', 'kilogram': 'kg',
    'second': 's', 'seconds': 's', 'minute': 'min', 'minutes': 'min', 'hour': 'h', 'hours': 'h',
}
CONDITIONAL_UNITS = {'ppm': 'mass_fraction_or_mg_per_l_requires_workorder', 'ppb': 'mass_fraction_or_ug_per_l_requires_workorder'}


def normalize_unit(unit):
    if unit is None:
        return None
    s = unicodedata.normalize('NFKC', str(unit)).strip().replace(' ', '').replace('\u2212', '-')
    low = s.casefold()
    # normalize micro signs
    low = low.replace('\u00b5', 'u').replace('\u03bc', 'u')
    low = low.replace('\u00b0', 'deg')
    low = low.replace('\u2103', 'degc').replace('\u2109', 'degf')
    low = UNIT_ALIASES.get(low, low)
    # common slash forms like mg / L -> mg/l
    low = low.replace('mg/l', 'mg/l')
    return low


def _unit_dimension(unit):
    u = normalize_unit(unit)
    if u in ('c', 'f', 'k', 'degc', 'degf'):
        return 'temperature'
    for dim, table in UNIT_FACTORS.items():
        if u in table:
            return dim
    return None


def convert_unit(value, from_unit, to_unit, quantity='absolute'):
    """Convert a Decimal value between compatible units.

    Returns (Decimal|None, evidence_dict). Unknown/incompatible units are NOT converted.
    """
    ev = {'from_unit': from_unit, 'to_unit': to_unit, 'quantity': quantity, 'converted': False, 'reason': None}
    if value is None:
        ev['reason'] = 'missing_value'
        return None, ev
    if from_unit is None or to_unit is None:
        ev['reason'] = 'unit_missing'
        return None, ev
    fu = normalize_unit(from_unit)
    tu = normalize_unit(to_unit)
    if fu == tu:
        ev['converted'] = True
        ev['factor'] = '1'
        return value, ev
    # Temperature needs affine/delta handling.
    if fu in ('c', 'f', 'k', 'degc', 'degf') or tu in ('c', 'f', 'k', 'degc', 'degf'):
        fu2 = {'degc': 'c', 'degf': 'f'}.get(fu, fu)
        tu2 = {'degc': 'c', 'degf': 'f'}.get(tu, tu)
        if fu2 not in ('c', 'f', 'k') or tu2 not in ('c', 'f', 'k'):
            ev['reason'] = 'unknown_temperature_unit'
            return None, ev
        if quantity == 'delta':
            # Temperature intervals: K == C interval; F interval = 5/9 K interval.
            to_kelvin = {'c': Decimal('1'), 'k': Decimal('1'), 'f': Decimal('5') / Decimal('9')}
            from_kelvin = {'c': Decimal('1'), 'k': Decimal('1'), 'f': Decimal('9') / Decimal('5')}
            out = value * to_kelvin[fu2] * from_kelvin[tu2]
            ev.update({'converted': True, 'formula': 'delta:%s->%s' % (fu2, tu2)})
            return out, ev
        # Absolute temperature -> Kelvin -> target.
        if fu2 == 'c':
            kelvin = value + Decimal('273.15')
        elif fu2 == 'f':
            kelvin = (value - Decimal('32')) * Decimal('5') / Decimal('9') + Decimal('273.15')
        else:
            kelvin = value
        if tu2 == 'c':
            out = kelvin - Decimal('273.15')
        elif tu2 == 'f':
            out = (kelvin - Decimal('273.15')) * Decimal('9') / Decimal('5') + Decimal('32')
        else:
            out = kelvin
        ev.update({'converted': True, 'formula': 'absolute:%s->%s' % (fu2, tu2)})
        return out, ev
    if fu in CONDITIONAL_UNITS:
        ev['reason'] = CONDITIONAL_UNITS[fu]
        return None, ev
    if tu in CONDITIONAL_UNITS:
        ev['reason'] = CONDITIONAL_UNITS[tu]
        return None, ev
    dfu = _unit_dimension(fu)
    dtu = _unit_dimension(tu)
    if dfu is None or dtu is None:
        ev['reason'] = 'unknown_unit'
        return None, ev
    if dfu != dtu:
        # mass concentration <-> molar concentration requires molecular weight.
        ev['reason'] = 'dimension_mismatch:%s->%s' % (dfu, dtu)
        return None, ev
    factor = UNIT_FACTORS[dfu][fu] / UNIT_FACTORS[dtu][tu]
    ev.update({'converted': True, 'factor': format(factor, 'f'), 'dimension': dfu})
    return value * factor, ev


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------
def excel_serial_to_datetime(serial, date_system='1900'):
    """Convert an Excel serial number to ISO string using the workbook's date system."""
    try:
        num = Decimal(str(serial))
    except Exception:
        raise DataFormatError('invalid Excel serial: %r' % (serial,))
    if num < 0:
        raise DataFormatError('negative Excel serial: %r' % (serial,))
    days = int(num)
    frac = num - days
    if str(date_system) == '1904':
        base = _dt.datetime(1904, 1, 1)
        dt = base + _dt.timedelta(days=days, seconds=float(frac * 86400))
    else:
        # Excel 1900 system has the fictitious 1900-02-29 at serial 60.
        base = _dt.datetime(1899, 12, 30)
        if days < 60:
            base = _dt.datetime(1899, 12, 31)
        dt = base + _dt.timedelta(days=days, seconds=float(frac * 86400))
    if dt.hour == 0 and dt.minute == 0 and dt.second == 0 and frac == 0:
        return dt.date().isoformat()
    return dt.isoformat(timespec='seconds')


_DATE_FORMATS = [
    '%Y-%m-%d', '%Y/%m/%d', '%Y.%m.%d', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S',
    '%Y-%m-%dT%H:%M:%SZ', '%Y-%m-%dT%H:%M:%S%z', '%Y-%m-%d %H:%M:%S%z',
    '%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S.%fZ',
]


def parse_datetime(raw, formats=None):
    """Parse unambiguous date/time strings. Returns (iso_string|None, evidence)."""
    ev = {'raw': raw, 'warnings': []}
    if raw is None or str(raw).strip() == '':
        ev['warnings'].append('empty')
        return None, ev
    if isinstance(raw, (_dt.datetime, _dt.date)):
        return raw.isoformat(), ev
    s = str(raw).strip()
    # Excel serial only when explicitly numeric and the caller asked via workorder;
    # here reject bare numeric strings to avoid silently treating IDs as dates.
    fmts = formats or _DATE_FORMATS
    for fmt in fmts:
        try:
            dt = _dt.datetime.strptime(s, fmt)
        except ValueError:
            continue
        if dt.tzinfo is None and ('%z' in fmt or s.endswith('Z')):
            ev['warnings'].append('timezone_lost')
        if not any(tok in fmt for tok in ('%H', '%M', '%S')) and dt.time() == _dt.time(0, 0):
            return dt.date().isoformat(), ev
        return dt.isoformat(), ev
    # ISO parser handles offsets and fractional seconds more broadly.
    try:
        iso = s.replace('Z', '+00:00')
        dt = _dt.datetime.fromisoformat(iso)
        if 'T' not in s and ' ' not in s and dt.time() == _dt.time(0, 0):
            return dt.date().isoformat(), ev
        return dt.isoformat(), ev
    except ValueError:
        pass
    ev['warnings'].append('unrecognized_date_format')
    return None, ev


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------
def decimal_mean(values):
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return sum(vals, Decimal('0')) / Decimal(len(vals))


def decimal_variance(values, ddof=1):
    vals = [v for v in values if v is not None]
    if len(vals) <= ddof:
        return None
    mean = sum(vals, Decimal('0')) / Decimal(len(vals))
    ss = sum(((v - mean) ** 2 for v in vals), Decimal('0'))
    return ss / Decimal(len(vals) - ddof)


def decimal_sd(values, ddof=1):
    var = decimal_variance(values, ddof=ddof)
    if var is None:
        return None
    return Decimal(str(math.sqrt(float(var))))


def decimal_quantile(values, q, method='linear'):
    """Quantile matching numpy/pandas methods using Decimal arithmetic."""
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    if q < 0 or q > 1:
        raise ValueError('q must be in [0,1]')
    n = len(vals)
    if n == 1:
        return vals[0]
    pos = Decimal(str(q)) * Decimal(n - 1)
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - Decimal(lo)
    if method == 'linear':
        return vals[lo] + (vals[hi] - vals[lo]) * frac
    if method == 'lower':
        return vals[lo]
    if method == 'higher':
        return vals[hi]
    if method == 'nearest':
        return vals[int(pos.to_integral_value(rounding=ROUND_HALF_UP))]
    if method == 'midpoint':
        return (vals[lo] + vals[hi]) / Decimal(2)
    if method == 'inclusive':
        pos2 = Decimal(str(q)) * Decimal(n - 1)
        lo2 = int(pos2)
        hi2 = min(lo2 + 1, n - 1)
        f2 = pos2 - Decimal(lo2)
        return vals[lo2] + (vals[hi2] - vals[lo2]) * f2
    if method == 'exclusive':
        pos2 = Decimal(str(q)) * Decimal(n + 1) - Decimal(1)
        pos2 = max(Decimal('0'), min(Decimal(n - 1), pos2))
        lo2 = int(pos2)
        hi2 = min(lo2 + 1, n - 1)
        f2 = pos2 - Decimal(lo2)
        return vals[lo2] + (vals[hi2] - vals[lo2]) * f2
    raise ValueError('unsupported quantile method: %s' % method)


def quantiles_summary(values, method='linear'):
    vals = [v for v in values if v is not None]
    q1 = decimal_quantile(vals, Decimal('0.25'), method)
    q3 = decimal_quantile(vals, Decimal('0.75'), method)
    med = decimal_quantile(vals, Decimal('0.5'), method)
    iqr = (q3 - q1) if q1 is not None and q3 is not None else None
    return {'q1': q1, 'median': med, 'q3': q3, 'iqr': iqr, 'n': len(vals)}


_ROUND_MODES = {
    'half_up': ROUND_HALF_UP, 'half_even': ROUND_HALF_EVEN, 'bankers': ROUND_HALF_EVEN,
    'half_down': ROUND_HALF_DOWN, 'down': ROUND_DOWN, 'truncate': ROUND_DOWN,
    'up': ROUND_UP, 'ceiling': ROUND_CEILING, 'floor': ROUND_FLOOR,
}


def round_decimal(value, digits, mode='half_up'):
    if value is None:
        return None
    quant = Decimal(1).scaleb(-int(digits))
    return Decimal(value).quantize(quant, rounding=_ROUND_MODES.get(mode, ROUND_HALF_UP))


# ---------------------------------------------------------------------------
# Keys / duplicates
# ---------------------------------------------------------------------------
def canonicalize_key_value(value, mode='trim'):
    """Apply only the canonicalization explicitly authorized by the workorder."""
    if value is None:
        return ''
    s = str(value)
    modes = mode if isinstance(mode, (list, tuple, set)) else str(mode).split('+')
    modes = {str(m).strip().lower() for m in modes if str(m).strip()}
    if 'trim' in modes or not modes:
        s = s.strip()
    if 'collapse_ws' in modes:
        s = re.sub(r'\s+', ' ', s)
    if 'casefold' in modes or 'lower' in modes:
        s = s.casefold()
    if 'nfc' in modes:
        s = unicodedata.normalize('NFC', s)
    if 'nfkc' in modes:
        s = unicodedata.normalize('NFKC', s)
    if 'strip_superscript' in modes:
        s = re.sub(r'[\u2070-\u209f\u00b2\u00b3\u00b9]', '', s)
    return s


def row_key(row, key_fields, field_modes=None):
    field_modes = field_modes or {}
    parts = []
    for f in key_fields:
        if f not in row:
            return None, 'missing_key_column:%s' % f
        val = row.get(f)
        cat, _ = classify_token(val, {})
        if cat in ('empty', 'declared_missing_code'):
            return None, 'empty_key_component:%s' % f
        parts.append(canonicalize_key_value(val, field_modes.get(f, 'trim')))
    return tuple(parts), None


# ---------------------------------------------------------------------------
# Manifest / report helpers
# ---------------------------------------------------------------------------
def manifest_files(root, exclude_names=None):
    root = Path(root)
    exclude_names = set(exclude_names or [])
    entries = []
    if not root.exists():
        return entries
    for p in sorted(root.rglob('*')):
        if not p.is_file():
            continue
        if any(part in exclude_names for part in p.parts):
            continue
        rel = p.relative_to(root).as_posix()
        entries.append({'path': rel, 'bytes': p.stat().st_size, 'sha256': sha256_file(p)})
    return entries


def extract_contract_fields(case):
    """Normalize output_contract into {name: {type, nullable, unit, raw_spec}}."""
    contract = case.get('output_contract') if isinstance(case, dict) else None
    if not isinstance(contract, dict):
        return {}
    out = {}
    for k, spec in contract.items():
        if isinstance(spec, dict):
            out[k] = {'type': spec.get('type'), 'nullable': spec.get('nullable', True), 'unit': spec.get('unit'), 'raw_spec': spec}
        else:
            out[k] = {'type': spec if isinstance(spec, str) else None, 'nullable': True, 'unit': None, 'raw_spec': spec}
    return out


def coerce_contract_value(value, spec):
    """Coerce a metric to the declared contract type; return (ok, value, error)."""
    if value is None:
        if spec.get('nullable', True):
            return True, None, None
        return False, None, 'required field is null'
    t = (spec.get('type') or '').lower()
    if t in ('integer', 'int'):
        if isinstance(value, bool):
            return False, value, 'bool is not integer'
        if isinstance(value, int):
            return True, value, None
        if isinstance(value, Decimal) and value == value.to_integral_value():
            return True, int(value), None
        if isinstance(value, float) and value.is_integer():
            return True, int(value), None
        if isinstance(value, str) and re.fullmatch(r'[+-]?\d+', value.strip()):
            return True, int(value.strip()), None
        return False, value, 'cannot coerce %r to integer' % (value,)
    if t in ('number', 'float', 'decimal'):
        if isinstance(value, bool):
            return False, value, 'bool is not number'
        if isinstance(value, (int, float, Decimal)):
            try:
                f = float(value)
            except Exception:
                return False, value, 'not a finite number'
            if math.isnan(f) or math.isinf(f):
                return False, value, 'non-finite number'
            return True, f, None
        if isinstance(value, str):
            d, info = parse_decimal(value, 'dot')
            if d is not None:
                return True, float(d), None
        return False, value, 'cannot coerce %r to number' % (value,)
    if t in ('string', 'str', 'text'):
        return True, str(value), None
    if t == 'boolean' or t == 'bool':
        if isinstance(value, bool):
            return True, value, None
        if isinstance(value, str) and value.strip().lower() in ('true', 'false'):
            return True, value.strip().lower() == 'true', None
        return False, value, 'cannot coerce %r to boolean' % (value,)
    if t == 'array' or t == 'list':
        if isinstance(value, list):
            return True, value, None
        return False, value, 'not an array'
    if t == 'object' or t == 'dict':
        if isinstance(value, dict):
            return True, value, None
        return False, value, 'not an object'
    # Unknown/unspecified type: accept JSON-safe value.
    return True, value, None
