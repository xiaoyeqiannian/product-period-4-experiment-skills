#!/usr/bin/env python3
"""Independent self-check for the delivered cleaning artifacts.

Usage:
  python3 verify_outputs.py --input /input --output /app/output [--work /app/work]

Checks:
  * result.json is strict JSON (no NaN/Infinity/duplicate keys), case_id matches,
    and every output_contract field is present with the declared type.
  * cleaned table and audit CSV parse strictly (quotes, widths, headers).
  * audit rows reference published rules and required provenance columns.
  * report/result numbers reconcile with recomputed file counts.
  * input manifest hashes match the actual /input files.
Exit code 0 when ok, 2 when any error is found.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean_lib as L  # noqa: E402


def _strict_load(path, errors):
    raw = Path(path).read_bytes()
    text, meta = L.decode_bytes(raw)
    try:
        obj, dups = L.strict_json_loads(text)
    except Exception as exc:
        errors.append('%s: invalid JSON: %s' % (Path(path).name, exc))
        return None, meta
    if dups:
        errors.append('%s: duplicate JSON keys: %s' % (Path(path).name, sorted(set(dups))))
    # Reject non-finite constants that Python's json accepts by default.
    try:
        json.loads(text, parse_constant=lambda x: (_ for _ in ()).throw(ValueError('non-finite constant %s' % x)))
    except ValueError as exc:
        errors.append('%s: %s' % (Path(path).name, exc))
    return obj, meta


def _read_csv_strict(path, errors, label):
    if not Path(path).exists():
        errors.append('missing %s: %s' % (label, Path(path).name))
        return None, None
    raw = Path(path).read_bytes()
    text, meta = L.decode_bytes(raw)
    if '\x00' in text:
        errors.append('%s contains NUL byte' % Path(path).name)
    rows = []
    try:
        reader = csv.reader(text.splitlines(keepends=True), strict=True)
        for row in reader:
            rows.append(row)
    except csv.Error as exc:
        errors.append('%s: CSV parse error: %s' % (Path(path).name, exc))
        return None, None
    if not rows:
        errors.append('%s is empty' % Path(path).name)
        return None, None
    header = rows[0]
    if not header or not any(h.strip() for h in header):
        errors.append('%s has empty header' % Path(path).name)
    if len(set(header)) != len(header):
        errors.append('%s has duplicate header names: %s' % (Path(path).name, header))
    data = []
    for i, row in enumerate(rows[1:], start=2):
        if len(row) != len(header):
            errors.append('%s line %d width %d != header %d' % (Path(path).name, i, len(row), len(header)))
        data.append(row)
    return header, data


def _is_finite_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and not (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))


def _check_type(value, spec, key, errors):
    if value is None:
        if spec.get('nullable', True):
            return
        errors.append('contract field %s is null but not nullable' % key)
        return
    t = (spec.get('type') or '').lower()
    if not t:
        return
    ok = True
    if t in ('integer', 'int'):
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif t in ('number', 'float', 'decimal'):
        ok = _is_finite_number(value)
    elif t in ('string', 'str', 'text'):
        ok = isinstance(value, str)
    elif t in ('boolean', 'bool'):
        ok = isinstance(value, bool)
    elif t in ('array', 'list'):
        ok = isinstance(value, list)
    elif t in ('object', 'dict'):
        ok = isinstance(value, dict)
    if not ok:
        errors.append('contract field %s has wrong type: expected %s, got %r' % (key, t, type(value).__name__))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', default='/input')
    ap.add_argument('--output', default='/app/output')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--evidence', default=None)
    args = ap.parse_args(argv)
    input_dir = Path(args.input)
    out_dir = Path(args.output)
    work_dir = Path(args.work)
    errors = []
    warnings = []
    checks = []

    def add_check(name, ok, detail=''):
        checks.append({'name': name, 'ok': bool(ok), 'detail': detail})
        if not ok:
            errors.append('%s: %s' % (name, detail))

    # 1. case.json
    case = {}
    case_path = input_dir / 'case.json'
    if not case_path.exists():
        candidates = sorted(input_dir.glob('*case*.json'))
        if candidates:
            case_path = candidates[0]
    if case_path.exists():
        case, _ = _strict_load(case_path, errors)
        if not isinstance(case, dict):
            errors.append('case.json is not an object')
            case = {}
    else:
        warnings.append('case.json not found in input; contract checks limited')

    # 2. result.json
    result_path = out_dir / 'result.json'
    result = None
    if not result_path.exists():
        add_check('result_json_exists', False, 'missing result.json')
    else:
        result, _ = _strict_load(result_path, errors)
        add_check('result_json_parses', isinstance(result, dict), 'result.json must be a JSON object')
        result = result if isinstance(result, dict) else {}
    case_id = case.get('case_id') if isinstance(case, dict) else None
    if result:
        rid = result.get('case_id')
        add_check('case_id_present', bool(rid) and rid not in ('runtime-assigned', 'case_id'), 'case_id missing or placeholder')
        if case_id:
            add_check('case_id_matches_input', rid == case_id, 'result.case_id=%r != case.json=%r' % (rid, case_id))
        status = result.get('status')
        add_check('status_valid', status in ('success', 'partial', 'failed'), 'status=%r' % (status,))
        for k in ('sources', 'uncertainty', 'change_log'):
            add_check('result_has_%s' % k, k in result, 'missing top-level %s' % k)
        if status == 'success' and result.get('uncertainty'):
            warnings.append('status=success but uncertainty is non-empty')
        contract = L.extract_contract_fields(case if isinstance(case, dict) else {})
        missing = [k for k in contract if k not in result]
        add_check('contract_fields_present', not missing, 'missing output_contract keys: %s' % missing)
        for k, spec in contract.items():
            if k in result:
                _check_type(result[k], spec, k, errors)
                if result[k] is None and not spec.get('nullable', True):
                    errors.append('contract field %s is required but null' % k)

    # 3. required artifacts
    for label, pattern in (
        ('cleaned_table_csv', ['cleaned_table.csv']),
        ('audit_rows_csv', ['audit_rows.csv']),
        ('rules_applied_json', ['rules_applied.json']),
        ('quality_report_md', ['quality_report.md']),
        ('input_manifest_json', ['input_manifest.json']),
        ('run_log_json', ['run_log.json']),
    ):
        found = [out_dir / n for n in pattern if (out_dir / n).exists()]
        if not found:
            # allow alternate names mentioned in task.md or result outputs
            alt = None
            for p in out_dir.glob('*'):
                if p.is_file() and label.split('_')[0] in p.name.lower():
                    alt = p
                    break
            if alt is None:
                errors.append('missing artifact %s (%s)' % (label, ', '.join(pattern)))
            else:
                found = [alt]
        checks.append({'name': 'artifact_%s' % label, 'ok': bool(found), 'detail': ', '.join(p.name for p in found)})

    # 4. cleaned table
    cleaned_path = out_dir / 'cleaned_table.csv'
    if not cleaned_path.exists():
        for p in out_dir.glob('clean*.csv'):
            if 'flag' not in p.name:
                cleaned_path = p
                break
    c_header, c_rows = _read_csv_strict(cleaned_path, errors, 'cleaned table')
    if c_rows is not None:
        add_check('cleaned_table_parses', True, '%d rows, %d columns' % (len(c_rows), len(c_header)))
        if len(c_rows) == 0:
            warnings.append('cleaned table has zero rows; confirm status/uncertainty explains whether source was empty or all rows excluded')
        # source provenance coverage via flags table
        flags_path = out_dir / 'cleaned_table_with_flags.csv'
        if flags_path.exists():
            fh, fr = _read_csv_strict(flags_path, errors, 'cleaned table flags')
            if fh and fr is not None:
                if '_source_row' in fh:
                    idx = fh.index('_source_row')
                    src_rows = [r[idx] for r in fr if idx < len(r)]
                    add_check('cleaned_rows_have_source_row', all(str(x).strip() != '' for x in src_rows), 'empty _source_row in flags table')
                    if len(fr) != len(c_rows):
                        errors.append('flags table row count %d != cleaned table %d' % (len(fr), len(c_rows)))

    # 5. audit table
    audit_path = out_dir / 'audit_rows.csv'
    a_header, a_rows = _read_csv_strict(audit_path, errors, 'audit table')
    audit_count = len(a_rows) if a_rows is not None else 0
    if a_header is not None and a_rows is not None:
        required = ['source_row', 'raw_value', 'cleaned_value', 'rule_id', 'action', 'reason']
        missing_cols = [c for c in required if c not in a_header]
        add_check('audit_required_columns', not missing_cols, 'missing audit columns: %s' % missing_cols)
        if not missing_cols:
            ri = a_header.index('rule_id')
            ai = a_header.index('action')
            sr = a_header.index('source_row')
            empty_rule = sum(1 for r in a_rows if ri >= len(r) or not r[ri].strip())
            empty_action = sum(1 for r in a_rows if ai >= len(r) or not r[ai].strip())
            empty_row = sum(1 for r in a_rows if sr >= len(r) or not r[sr].strip())
            add_check('audit_rows_complete', empty_rule == 0 and empty_action == 0 and empty_row == 0,
                      'empty rule_id=%d action=%d source_row=%d' % (empty_rule, empty_action, empty_row))
        if a_rows:
            # rule references
            rules_path = out_dir / 'rules_applied.json'
            if rules_path.exists():
                rules_obj, _ = _strict_load(rules_path, errors)
                rule_ids = set()
                if isinstance(rules_obj, dict):
                    for r in rules_obj.get('field_rules', []) or []:
                        if isinstance(r, dict) and r.get('rule_id'):
                            rule_ids.add(str(r['rule_id']))
                    for r in rules_obj.get('row_rules', []) or []:
                        if isinstance(r, dict) and r.get('rule_id'):
                            rule_ids.add(str(r['rule_id']))
                if rule_ids and 'rule_id' in a_header:
                    ri = a_header.index('rule_id')
                    unknown = sorted({r[ri] for r in a_rows if ri < len(r) and r[ri] and r[ri] not in rule_ids})
                    add_check('audit_rule_ids_defined', not unknown, 'unknown rule ids in audit: %s' % unknown[:10])

    # 6. rules_applied.json
    rules_path = out_dir / 'rules_applied.json'
    rules_obj = None
    if rules_path.exists():
        rules_obj, _ = _strict_load(rules_path, errors)
        if isinstance(rules_obj, dict):
            add_check('rules_applied_structure', isinstance(rules_obj.get('field_rules'), list), 'field_rules must be a list')
            if c_header is not None and isinstance(rules_obj.get('field_rules'), list):
                ids = {r.get('rule_id') for r in rules_obj['field_rules'] if isinstance(r, dict)}
                missing_rules = [h for h in c_header if ('F:%s' % h) not in ids]
                add_check('every_cleaned_field_has_rule', not missing_rules, 'fields without rule: %s' % missing_rules)
        else:
            errors.append('rules_applied.json is not an object')

    # 7. reconciliation: result summary/count fields vs recomputed files
    if result:
        summary = result.get('summary') if isinstance(result.get('summary'), dict) else {}
        checks_pairs = []
        if c_rows is not None:
            checks_pairs.append(('cleaned_row_count', len(c_rows)))
            checks_pairs.append(('row_count', len(c_rows)))
        checks_pairs.append(('audit_row_count', audit_count))
        for key, actual in checks_pairs:
            if key in result and result[key] is not None and result[key] != actual:
                errors.append('result.%s=%r != recomputed %r' % (key, result[key], actual))
            if key in summary and summary[key] is not None and summary[key] != actual:
                errors.append('result.summary.%s=%r != recomputed %r' % (key, summary[key], actual))
        if summary:
            if 'cleaned_row_count' in summary and c_rows is not None and summary['cleaned_row_count'] != len(c_rows):
                errors.append('summary.cleaned_row_count mismatch')
            if 'audit_row_count' in summary and summary['audit_row_count'] != audit_count:
                errors.append('summary.audit_row_count mismatch')
        # Recompute missing/QC/valid row counts from the final flags table so
        # counts reflect retained rows (audit still contains dropped duplicates).
        flags_path = out_dir / 'cleaned_table_with_flags.csv'
        have_flag_counts = False
        if flags_path.exists():
            fh2, fr2 = _read_csv_strict(flags_path, errors, 'cleaned table flags')
            if fh2 and fr2 is not None and '_flags' in fh2:
                have_flag_counts = True
                fi = fh2.index('_flags')
                missing_cells = 0
                qc_cells = 0
                for r in fr2:
                    flags = r[fi] if fi < len(r) else ''
                    for part in flags.split(';'):
                        if ':' in part:
                            cat = part.split(':', 1)[1]
                            if cat in ('empty', 'declared_missing_code'):
                                missing_cells += 1
                            elif cat == 'invalid_qc':
                                qc_cells += 1
                for label, actual in (('missing_count', missing_cells), ('qc_failed_count', qc_cells)):
                    if label in summary and summary[label] is not None and summary[label] != actual:
                        errors.append('summary.%s=%r != recomputed from final flags %r' % (label, summary[label], actual))
                if '_row_status' in fh2:
                    si = fh2.index('_row_status')
                    valid_rows = sum(1 for r in fr2 if si < len(r) and r[si] == 'valid')
                    invalid_rows = len(fr2) - valid_rows
                    for label, actual in (('valid_count', valid_rows), ('invalid_count', invalid_rows)):
                        if label in summary and summary[label] is not None and summary[label] != actual:
                            errors.append('summary.%s=%r != recomputed from final flags %r' % (label, summary[label], actual))
        if not have_flag_counts and a_header is not None and a_rows is not None and 'action' in a_header:
            ai = a_header.index('action')
            action_counts = {}
            for r in a_rows:
                act = r[ai] if ai < len(r) else ''
                action_counts[act] = action_counts.get(act, 0) + 1
            missing_actions = sum(v for k, v in action_counts.items() if k == 'missing')
            qc_actions = action_counts.get('invalid_qc', 0)
            for label, actual in (('missing_count', missing_actions), ('qc_failed_count', qc_actions)):
                if label in summary and summary[label] is not None and summary[label] != actual:
                    errors.append('summary.%s=%r != recomputed from audit %r' % (label, summary[label], actual))
        # Report consistency
        report_path = out_dir / 'quality_report.md'
        if report_path.exists():
            rtext = report_path.read_text(encoding='utf-8', errors='replace')
            add_check('report_nonempty', len(rtext.strip()) > 100, 'quality_report.md is too short')
            if result.get('case_id') and str(result['case_id']) not in rtext:
                warnings.append('report does not mention case_id')
            if c_rows is not None and ('Cleaned rows (file): %d' % len(c_rows)) not in rtext:
                warnings.append('report reconciliation does not show current cleaned row count %d' % len(c_rows))
            if ('Audit records (file): %d' % audit_count) not in rtext:
                warnings.append('report reconciliation does not show current audit count %d' % audit_count)

    # 8. manifest input hash verification
    manifest_path = out_dir / 'input_manifest.json'
    if manifest_path.exists() and input_dir.exists():
        manifest, _ = _strict_load(manifest_path, errors)
        if isinstance(manifest, dict):
            files = manifest.get('input_files') if isinstance(manifest.get('input_files'), list) else []
            mismatches = []
            for entry in files:
                if not isinstance(entry, dict) or not entry.get('path'):
                    continue
                p = input_dir / entry['path']
                if not p.exists():
                    mismatches.append('missing:%s' % entry['path'])
                elif entry.get('sha256') and L.sha256_file(p) != entry['sha256']:
                    mismatches.append('hash_changed:%s' % entry['path'])
            add_check('manifest_matches_input', not mismatches, 'input manifest mismatch: %s' % mismatches[:5])
    # 9. unexpected non-finite numbers anywhere in result (recursive)
    if isinstance(result, dict):
        def walk(obj, path='result'):
            if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
                errors.append('non-finite number at %s' % path)
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    walk(v, '%s.%s' % (path, k))
            elif isinstance(obj, list):
                for i, v in enumerate(obj):
                    walk(v, '%s[%d]' % (path, i))
        walk(result)

    ok = not errors
    payload = {
        'ok': ok, 'errors': errors, 'warnings': warnings, 'checks': checks,
        'recomputed': {'cleaned_rows': len(c_rows) if c_rows is not None else None, 'audit_rows': audit_count},
    }
    out_path = out_dir / 'self_check.json'
    try:
        L.write_json(out_path, payload)
    except Exception:
        pass
    if args.evidence:
        L.write_json(args.evidence, payload)
    print(json.dumps({'ok': ok, 'errors': errors, 'warnings': warnings}, ensure_ascii=False))
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())
