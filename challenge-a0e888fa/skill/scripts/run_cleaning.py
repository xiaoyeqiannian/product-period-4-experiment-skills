#!/usr/bin/env python3
"""Rule-driven, evidence-first scientific table cleaning runner.

Usage:
  python3 run_cleaning.py --input /input --work /app/work --output /app/output
  python3 run_cleaning.py --input /input --work /app/work --output /app/output --plan /app/work/plan.json

The runner reads /input/case.json, task.md, data dictionaries and the actual
material files. It never invents source values, never imputes missing/invalid
measurements, and records a row/field-level audit trail. When the work order is
not machine-readable it writes its best-effort interpretation to plan.json and
marks unresolved items instead of guessing silently.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean_lib as L  # noqa: E402


# ---------------------------------------------------------------------------
# Plan construction
# ---------------------------------------------------------------------------
_FIELD_TYPE_WORDS = {
    'number': 'number', 'numeric': 'number', 'float': 'number', 'decimal': 'number', 'double': 'number', 'real': 'number',
    'integer': 'integer', 'int': 'integer',
    'string': 'string', 'str': 'string', 'text': 'string', 'category': 'string', 'categorical': 'string',
    'date': 'date', 'datetime': 'date', 'timestamp': 'date', 'time': 'date',
    'id': 'id', 'identifier': 'id', 'key': 'id',
}


def _norm_key(name):
    return re.sub(r'[^\w]+', '_', str(name).strip().casefold(), flags=re.UNICODE).strip('_')


_HEADER_UNIT_RE = re.compile(r'^\s*(.*?)\s*[\(\[]\s*([^\)\]]+?)\s*[\)\]]\s*$')


def _split_header_unit(name):
    s = str(name).strip()
    m = _HEADER_UNIT_RE.match(s)
    if m and m.group(1) and L._unit_dimension(m.group(2)) is not None:
        return m.group(1).strip(), m.group(2).strip()
    return s, None


def _base_key(name):
    base, _ = _split_header_unit(name)
    return _norm_key(base)


def _strip_unit_suffix(s):
    s = str(s).strip().rstrip('.,;，。；：:')
    return s.strip('()[]{}').strip()


def _align_headers_to_dictionary(table, dictionary):
    """Rename headers to dictionary canonical names and record units parsed from headers."""
    headers = list(table.get('headers') or [])
    if not headers:
        return table
    dict_by_norm = {}
    dict_by_base = {}
    for k, rule in dictionary.items():
        dict_by_norm.setdefault(_norm_key(k), k)
        dict_by_base.setdefault(_base_key(k), k)
        for alias in (rule.get('aliases') or []) if isinstance(rule, dict) else []:
            dict_by_norm.setdefault(_norm_key(alias), k)
            dict_by_base.setdefault(_base_key(alias), k)
    new_headers = []
    mapping = list(table.get('header_mapping') or [])
    header_units = {}
    changed = False
    for h in headers:
        base, unit = _split_header_unit(h)
        canonical = None
        if dictionary:
            canonical = dict_by_norm.get(_norm_key(h)) or dict_by_base.get(_base_key(h))
        if canonical is not None and canonical != h:
            new_headers.append(canonical)
            mapping.append({'index': len(new_headers) - 1, 'original': h, 'renamed': canonical,
                            'reason': 'dictionary_canonical_name'})
            if unit:
                header_units[canonical] = unit
            changed = True
        else:
            new_headers.append(h)
            if unit:
                header_units[h] = unit
    if not changed and not header_units:
        return table
    rows = []
    if changed:
        for r in table.get('rows') or []:
            nr = {}
            for old, new in zip(headers, new_headers):
                nr[new] = r.get(old, '')
            nr['_source_row'] = r.get('_source_row')
            rows.append(nr)
    table = dict(table)
    if changed:
        table['headers'] = new_headers
        table['rows'] = rows
        table['header_mapping'] = mapping
        w = list(table.get('warnings') or [])
        w.append('dictionary_header_alignment:%d' % sum(1 for a, b in zip(headers, new_headers) if a != b))
        table['warnings'] = w
    if header_units:
        table['header_units'] = header_units
    return table


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _field_in_text(s, field):
    """Case-insensitive field-name mention check that respects token boundaries."""
    if not field:
        return False
    low = s.casefold()
    candidates = {str(field).strip().casefold(), _norm_key(field).replace('_', ' ')}
    for cand in candidates:
        if not cand:
            continue
        if re.search(r'(?<![a-zA-Z0-9_])%s(?![a-zA-Z0-9_])' % re.escape(cand), low):
            return True
    return False


def _nearest_field_in_text(s, pos, header_lookup):
    """Return the field whose name appears closest to pos, or None."""
    low = s.casefold()
    best = None
    for hn, h in header_lookup.items():
        cands = {str(h).strip().casefold(), _norm_key(h).replace('_', ' ')}
        for cand in cands:
            if not cand:
                continue
            for m in re.finditer(r'(?<![a-zA-Z0-9_])%s(?![a-zA-Z0-9_])' % re.escape(cand), low):
                dist = min(abs(m.start() - pos), abs(m.end() - pos))
                if best is None or dist < best[0]:
                    best = (dist, h)
    return best[1] if best else None


def _unit_near_bracket(s, bracket_end):
    tail = s[bracket_end:]
    m = re.match(r'\s*(?:in\s+)?([A-Za-z\u00b5\u03bc\u00b0%/][A-Za-z\u00b5\u03bc\u00b0%/0-9]*)', tail)
    if m and L._unit_dimension(m.group(1)):
        return m.group(1)
    head = s[:bracket_end]
    units = [u for u in re.findall(r'[A-Za-z\u00b5\u03bc\u00b0%/][A-Za-z\u00b5\u03bc\u00b0%/0-9]*', head) if L._unit_dimension(u)]
    return units[-1] if units else None


def _parse_range(value):
    if value is None:
        return None, None, True
    if isinstance(value, (list, tuple)) and len(value) == 2:
        lo, hi = value
        return (None if lo is None else str(lo)), (None if hi is None else str(hi)), True
    if isinstance(value, dict):
        lo = value.get('min', value.get('low', value.get('lower')))
        hi = value.get('max', value.get('high', value.get('upper')))
        incl = value.get('inclusive', value.get('closed', True))
        if isinstance(incl, str):
            incl = incl.strip().lower() not in ('false', '0', 'no', 'open')
        return (None if lo is None else str(lo)), (None if hi is None else str(hi)), bool(incl)
    if isinstance(value, str):
        m = re.search(r'\[?\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*\]?', value)
        if m:
            incl = not (value.strip().startswith('(') or value.strip().endswith(')'))
            return m.group(1), m.group(2), incl
    return None, None, True


def _field_rule_from_dict(name, meta):
    meta = meta if isinstance(meta, dict) else {}
    rule = {'name': name, 'source_name': name}
    t = meta.get('type', meta.get('dtype', meta.get('data_type')))
    if isinstance(t, str):
        rule['type'] = _FIELD_TYPE_WORDS.get(t.strip().lower(), t.strip().lower())
    unit = meta.get('unit', meta.get('source_unit', meta.get('unit_raw')))
    if unit is not None:
        rule['unit'] = str(unit)
    target = meta.get('target_unit', meta.get('unit_clean', meta.get('clean_unit')))
    if target is not None:
        rule['target_unit'] = str(target)
    if 'quantity' in meta:
        rule['quantity'] = meta['quantity']
    for k in ('decimal_style', 'date_system', 'date_format', 'rounding_digits', 'rounding_mode'):
        if k in meta:
            rule[k] = meta[k]
    missing = meta.get('missing_tokens', meta.get('missing_codes', meta.get('missing')))
    if missing is not None:
        rule['missing_tokens'] = [str(x) for x in _as_list(missing)]
    if isinstance(meta.get('missing_token_map'), dict):
        rule['missing_token_map'] = {str(k): str(v) for k, v in meta['missing_token_map'].items()}
    for rk in ('min', 'max', 'minimum', 'maximum', 'allowed_range', 'valid_range', 'range', 'qc', 'qc_range', 'qc_bounds', 'bounds'):
        if rk in meta:
            val = meta[rk]
            if rk in ('min', 'minimum') and not isinstance(val, (dict, list, tuple)):
                rule.setdefault('qc_min', str(val))
                continue
            if rk in ('max', 'maximum') and not isinstance(val, (dict, list, tuple)):
                rule.setdefault('qc_max', str(val))
                continue
            lo, hi, incl = _parse_range(val)
            if lo is not None and 'qc_min' not in rule:
                rule['qc_min'] = lo
            if hi is not None and 'qc_max' not in rule:
                rule['qc_max'] = hi
            rule['qc_inclusive'] = incl
    if isinstance(meta.get('qc'), dict):
        qlo, qhi, qincl = _parse_range(meta['qc'])
        if qlo is not None:
            rule['qc_min'] = qlo
        if qhi is not None:
            rule['qc_max'] = qhi
        rule['qc_inclusive'] = meta['qc'].get('inclusive', qincl) if isinstance(meta['qc'], dict) else qincl
    if 'qc_min' in meta:
        rule['qc_min'] = str(meta['qc_min'])
    if 'qc_max' in meta:
        rule['qc_max'] = str(meta['qc_max'])
    if 'key_mode' in meta:
        rule['key_mode'] = meta['key_mode']
    if meta.get('role') in ('id', 'identifier', 'key', 'primary_key'):
        rule['type'] = 'id'
    aliases = []
    for ak in ('aliases', 'alias', 'name_en', 'english', 'english_name', 'label_en',
               'name_zh', 'chinese_name', 'label', 'code', 'variable', 'key'):
        val = meta.get(ak)
        if isinstance(val, str) and val.strip():
            aliases.append(val.strip())
        elif isinstance(val, (list, tuple)):
            aliases.extend(str(x).strip() for x in val if str(x).strip())
    if aliases:
        rule['aliases'] = sorted(set(aliases))
    if meta.get('primary_key') is True:
        rule['key_mode'] = rule.get('key_mode', 'trim')
    return rule


def _extract_fields_from_dictionary(dictionary):
    fields = {}
    if isinstance(dictionary, dict):
        if isinstance(dictionary.get('fields'), (dict, list)):
            dictionary = dictionary['fields']
        for name, meta in dictionary.items():
            if isinstance(meta, dict) or isinstance(meta, str):
                fields[str(name)] = _field_rule_from_dict(str(name), meta if isinstance(meta, dict) else {'type': meta})
    elif isinstance(dictionary, list):
        for meta in dictionary:
            if not isinstance(meta, dict):
                continue
            name = meta.get('name') or meta.get('field') or meta.get('column')
            if name:
                fields[str(name)] = _field_rule_from_dict(str(name), meta)
    return fields


def _parse_dictionary_file(path):
    text, meta = L.decode_bytes(Path(path).read_bytes())
    suffix = Path(path).suffix.lower()
    if suffix == '.json':
        obj, dups = L.strict_json_loads(text)
        return obj, {'path': str(path), 'encoding': meta['encoding'], 'duplicates': dups}
    if suffix in ('.yaml', '.yml'):
        try:
            import yaml  # type: ignore
            return yaml.safe_load(text), {'path': str(path), 'encoding': meta['encoding']}
        except Exception:
            pass
    if suffix in ('.csv', '.tsv', '.txt'):
        table = L.read_delimited_text(text, source_name=Path(path).name, encoding_meta=meta)
        # A CSV dictionary is converted to field->meta using common columns.
        fields = {}
        for row in table['rows']:
            name = row.get('field') or row.get('name') or row.get('column') or row.get('字段')
            if name:
                fields[str(name)] = {k: v for k, v in row.items() if k not in ('_source_row', 'field', 'name', 'column', '字段')}
        return {'fields': fields}, {'path': str(path), 'encoding': meta['encoding']}
    return {'raw_text': text}, {'path': str(path), 'encoding': meta['encoding']}


def _workorder_text(case, input_dir, task_text):
    parts = [task_text or '']
    for key in ('workorder', 'work_order', 'instructions', 'rules', 'cleaning_rules'):
        val = case.get(key)
        if isinstance(val, str):
            parts.append(val)
        elif isinstance(val, dict):
            # Structured workorder is handled separately; only prose/evidence values feed heuristics.
            for v in val.values():
                if isinstance(v, str):
                    parts.append(v)
    for p in sorted(Path(input_dir).rglob('*')):
        if p.is_file() and re.search(r'work.?order|cleaning|rules|instruction|说明|工单', p.name, re.I) and p.suffix.lower() in ('.md', '.txt', '.json'):
            try:
                txt, _ = L.decode_bytes(p.read_bytes())
                parts.append(txt)
            except Exception:
                pass
    return '\n'.join(parts)


_RULE_FILE_RE = re.compile(
    r'work.?order|cleaning|rules?|qc|quality|limits?|ranges?|units?|metrics?|'
    r'instruction|missing|清洗|工单|质控|单位|规则|限值|范围', re.I)
_RULE_OBJ_KEYS = {
    'unit_conversions', 'conversions', 'units', 'unit', 'unit_map', 'unit_rules',
    'qc_limits', 'qc_bounds', 'valid_ranges', 'qc', 'qc_rules', 'ranges', 'limits',
    'missing_tokens', 'missing_codes', 'missing_values', 'missing',
    'duplicate', 'deduplicate', 'dedupe', 'primary_key', 'primary_keys', 'unique_key',
    'rounding', 'round', 'date_system', 'fields', 'field_rules',
}
_FIELD_META_KEYS = {
    'unit', 'source_unit', 'unit_raw', 'target_unit', 'to_unit', 'from_unit',
    'min', 'max', 'minimum', 'maximum', 'qc', 'range', 'valid_range', 'bounds',
    'missing_tokens', 'missing_codes', 'missing', 'type', 'dtype', 'data_type',
    'rounding_digits', 'rounding_mode', 'aliases', 'alias', 'name_en', 'english',
    'label', 'code', 'key_mode', 'role', 'primary_key', 'decimal_style', 'quantity',
}


def _load_rule_obj(path):
    text, _ = L.decode_bytes(Path(path).read_bytes())
    if Path(path).suffix.lower() == '.json':
        return json.loads(text)
    try:
        import yaml  # type: ignore
        return yaml.safe_load(text)
    except Exception:
        return None


def _merge_rule_object(wo, obj, label):
    """Merge an external structured rule object into the workorder dict."""
    if not isinstance(obj, dict):
        return
    for wrap in ('workorder', 'work_order', 'cleaning_rules', 'rules'):
        if isinstance(obj.get(wrap), dict) and set(obj.keys()) <= {wrap}:
            obj = obj[wrap]
            break
    # Normalize common wrapper key names.
    if isinstance(obj.get('qc_rules'), dict) and 'qc_limits' not in obj:
        obj = dict(obj); obj['qc_limits'] = obj['qc_rules']
    if isinstance(obj.get('unit_rules'), dict) and 'units' not in obj:
        obj = dict(obj); obj['units'] = obj['unit_rules']
    if isinstance(obj.get('unit_map'), dict) and 'units' not in obj:
        obj = dict(obj); obj['units'] = obj['unit_map']
    if isinstance(obj.get('limits'), dict) and 'qc_limits' not in obj:
        obj = dict(obj); obj['qc_limits'] = obj['limits']
    field_map = {}
    for k, v in obj.items():
        if k in _RULE_OBJ_KEYS:
            continue
        if isinstance(v, dict) and any(x in v for x in _FIELD_META_KEYS):
            field_map[k] = v
    for k in ('fields', 'field_rules'):
        if isinstance(obj.get(k), dict):
            for f, v in obj[k].items():
                if isinstance(v, dict):
                    field_map.setdefault(f, {}).update(v)
                elif isinstance(v, str):
                    field_map.setdefault(f, {})['type'] = v
    # Shorthand field->scalar maps for unit / QC files.
    scalar_fields = [k for k, v in obj.items() if k not in _RULE_OBJ_KEYS and isinstance(v, (str, int, float, list, tuple))]
    if scalar_fields and re.search(r'unit|单位', label, re.I) and all(isinstance(obj[k], str) for k in scalar_fields):
        for k in scalar_fields:
            field_map.setdefault(k, {})['unit'] = obj[k]
    if scalar_fields and re.search(r'qc|limit|range|质控|限值|范围', label, re.I):
        for k in scalar_fields:
            v = obj[k]
            if isinstance(v, (list, tuple)) and len(v) == 2:
                field_map.setdefault(k, {})['range'] = list(v)
            elif isinstance(v, str) and re.search(r'[-+0-9].*(?:,|~|to|至|-).*[-+0-9]', v):
                field_map.setdefault(k, {})['range'] = v
    if field_map:
        wo.setdefault('fields', {})
        for f, v in field_map.items():
            wo['fields'].setdefault(f, {}).update(v)
    for k, v in obj.items():
        if k not in _RULE_OBJ_KEYS or k in ('fields', 'field_rules'):
            continue
        if k in ('units', 'unit', 'unit_map', 'unit_rules'):
            if isinstance(v, dict):
                for f, spec in v.items():
                    if isinstance(spec, str):
                        field_map.setdefault(f, {})['unit'] = spec
                    elif isinstance(spec, dict):
                        field_map.setdefault(f, {}).update(spec)
            continue
        if k == 'conversions':
            k = 'unit_conversions'
        if k not in wo:
            wo[k] = v
        elif isinstance(wo[k], dict) and isinstance(v, dict):
            for kk, vv in v.items():
                wo[k].setdefault(kk, vv)
        elif isinstance(wo[k], list) and isinstance(v, list):
            wo[k] = wo[k] + v
    if field_map:
        wo.setdefault('fields', {})
        for f, v in field_map.items():
            wo['fields'].setdefault(f, {}).update(v)


def _extract_workorder_rules(case, input_dir, task_text, headers_by_table):
    """Best-effort extraction of explicit rules; every rule carries an evidence quote."""
    rules = {'unit_conversions': [], 'qc_bounds': [], 'missing_tokens': [], 'duplicate': None,
             'rounding': None, 'date_system': None, 'output_files': {}, 'statistics': []}
    ordered_headers = []
    seen_headers = set()
    for hs in headers_by_table.values():
        for h in hs:
            if h not in seen_headers:
                seen_headers.add(h)
                ordered_headers.append(h)
    header_lookup = {_norm_key(h): h for h in ordered_headers}
    text = _workorder_text(case, input_dir, task_text)
    # Split at sentence punctuation only when followed by whitespace/end, so
    # filenames (clean_data.csv), decimals (0.5) and abbreviations stay intact.
    sentences = re.split(r'(?<=[。！？；;])\s*|(?<=[.!?])\s+|\n+', text)

    # Structured workorder object from case.json
    wo = None
    for key in ('workorder', 'work_order', 'rules', 'cleaning_rules'):
        if isinstance(case.get(key), dict):
            wo = case[key]
            break
    if isinstance(case.get('field_rules'), dict):
        wo = dict(wo or {})
        wo.setdefault('fields', case['field_rules'])
    # External structured rule files (e.g. qc_rules.json, units.json, workorder.json).
    if input_dir is not None:
        for p in sorted(Path(input_dir).rglob('*')):
            if not p.is_file() or p.suffix.lower() not in ('.json', '.yaml', '.yml'):
                continue
            if p.name.lower() in ('case.json', 'task.md') or not _RULE_FILE_RE.search(p.name):
                continue
            try:
                obj = _load_rule_obj(p)
            except Exception:
                continue
            if isinstance(obj, dict):
                wo = wo or {}
                _merge_rule_object(wo, obj, p.name)
    if wo:
        unit_specs = wo.get('unit_conversions') or wo.get('conversions') or []
        if isinstance(unit_specs, dict):
            conv_list = []
            for fname, spec in unit_specs.items():
                if isinstance(spec, dict):
                    d = dict(spec)
                    d.setdefault('field', fname)
                    conv_list.append(d)
                elif isinstance(spec, (list, tuple)) and len(spec) == 2:
                    conv_list.append({'field': fname, 'from_unit': spec[0], 'to_unit': spec[1]})
            unit_specs = conv_list
        for conv in _as_list(unit_specs):
            if isinstance(conv, dict):
                rules['unit_conversions'].append({
                    'field': conv.get('field') or conv.get('column') or conv.get('name'),
                    'from_unit': conv.get('from') or conv.get('from_unit') or conv.get('source_unit') or conv.get('unit'),
                    'to_unit': conv.get('to') or conv.get('to_unit') or conv.get('target_unit'),
                    'quantity': conv.get('quantity', 'absolute'),
                    'evidence': 'case.json workorder.unit_conversions', 'confidence': 'explicit',
                })
        units_map = wo.get('units')
        if isinstance(units_map, dict):
            for fname, spec in units_map.items():
                if isinstance(spec, dict):
                    fu = spec.get('from') or spec.get('from_unit') or spec.get('source_unit') or spec.get('unit')
                    tu = spec.get('to') or spec.get('to_unit') or spec.get('target_unit')
                    if fu and tu:
                        rules['unit_conversions'].append({
                            'field': fname, 'from_unit': fu, 'to_unit': tu,
                            'quantity': spec.get('quantity', 'absolute'),
                            'evidence': 'case.json workorder.units', 'confidence': 'explicit',
                        })
        qc_specs = wo.get('qc_limits') or wo.get('qc_bounds') or wo.get('valid_ranges') or wo.get('qc') or wo.get('ranges')
        if isinstance(qc_specs, dict):
            qlist = []
            for fname, spec in qc_specs.items():
                if isinstance(spec, dict):
                    d = dict(spec)
                    d.setdefault('field', fname)
                    qlist.append(d)
                else:
                    qlist.append({'field': fname, 'range': spec})
            qc_specs = qlist
        for qc in _as_list(qc_specs):
            if isinstance(qc, dict):
                lo, hi, incl = _parse_range(qc.get('range') or qc.get('bounds') or qc.get('valid_range') or qc)
                rules['qc_bounds'].append({
                    'field': qc.get('field') or qc.get('column') or qc.get('name'), 'unit': qc.get('unit'),
                    'min': qc.get('min', qc.get('minimum', lo)), 'max': qc.get('max', qc.get('maximum', hi)),
                    'inclusive': qc.get('inclusive', incl),
                    'evidence': 'case.json workorder.qc_limits', 'confidence': 'explicit',
                })
        missing_val = wo.get('missing_tokens')
        if missing_val is None:
            missing_val = wo.get('missing_codes')
        if missing_val is None:
            missing_val = wo.get('missing_values')
        if missing_val is None:
            missing_val = wo.get('missing')
        if missing_val is not None:
            rules['missing_tokens'] = [str(x) for x in _as_list(missing_val)]
        if (wo.get('duplicate') or wo.get('deduplicate') or wo.get('dedupe')
                or wo.get('primary_key') or wo.get('primary_keys') or wo.get('unique_key')):
            d = wo.get('duplicate') or wo.get('deduplicate') or wo.get('dedupe') or {}
            if isinstance(d, str):
                d = {'key': d}
            if isinstance(d, dict):
                rules['duplicate'] = {
                    'key': d.get('key') or d.get('keys') or d.get('fields') or _as_list(wo.get('primary_key') or wo.get('primary_keys') or wo.get('unique_key')),
                    'precedence': d.get('precedence') or d.get('order_by') or d.get('keep'),
                    'canonicalization': d.get('canonicalization') or d.get('key_modes') or {},
                    'tie_policy': d.get('tie_policy', 'keep_both'),
                    'evidence': 'case.json workorder.duplicate', 'confidence': 'explicit',
                }
        rounding_val = wo.get('rounding') if 'rounding' in wo else wo.get('round')
        if rounding_val:
            rules['rounding'] = rounding_val if isinstance(rounding_val, dict) else {'digits': rounding_val}
        if wo.get('date_system'):
            rules['date_system'] = str(wo['date_system'])
        field_overrides = wo.get('fields') or wo.get('field_rules')
        if isinstance(field_overrides, dict):
            rules['field_rules'] = {}
            for fname, meta in field_overrides.items():
                if isinstance(meta, dict):
                    rules['field_rules'][str(fname)] = dict(meta)
                elif isinstance(meta, str):
                    rules['field_rules'][str(fname)] = {'type': meta}

    # Natural-language heuristics (evidence is the matched sentence).
    for sent in sentences:
        s = sent.strip()
        if not s:
            continue
        if s.startswith('{') or s.startswith('['):
            continue
        low = s.casefold()
        # Missing tokens
        if re.search(r'\bmissing\b|缺失|missing code|missing value', low):
            tokens = re.findall(r'`([^`]+)`|"([^"]+)"|\'([^\']+)\'', s)
            flat = [next(x for x in t if x) for t in tokens if any(t)]
            if flat:
                rules['missing_tokens'].extend(flat)
            m = re.search(r'(?:treat|consider|count|mark|classify)\s+(.+?)\s+as\s+(?:missing|empty|null|invalid)', s, re.I)
            if m:
                raw_list = re.sub(r'\b(?:and|or)\b|以及|和|或|、', ',', m.group(1))
                for tok in raw_list.split(','):
                    tok = _strip_unit_suffix(tok).strip('`"\' ')
                    if not tok:
                        continue
                    if tok.casefold() in ('blank', 'empty', 'missing', 'null', 'none', 'nan', 'space', 'spaces'):
                        rules['missing_tokens'].append('')
                    elif len(tok) <= 32:
                        rules['missing_tokens'].append(tok)
            m = re.search(r'missing(?:\s+(?:values?|codes?|tokens?))?\s*(?:are|include|includes|:|=|：)\s*([^.;\n]+)', s, re.I)
            if m:
                for tok in re.split(r',|，|\band\b|以及|和|、', m.group(1)):
                    tok = _strip_unit_suffix(tok).strip('`"\' ')
                    if tok and len(tok) <= 32 and ' ' not in tok:
                        rules['missing_tokens'].append('' if tok.casefold() in ('blank', 'empty') else tok)
            m = re.search(r'(?:缺失值|缺失码|缺失标记)\s*(?:包括|为|是|：|:)\s*([^。；;\n]+)', s)
            if m:
                for tok in re.split(r'[,，、]|\band\b|以及|和', m.group(1)):
                    tok = _strip_unit_suffix(tok).strip('`"\' ')
                    if tok and len(tok) <= 32 and ' ' not in tok:
                        rules['missing_tokens'].append('' if tok in ('空', '空白') else tok)
            for m in re.finditer(r'(?:treat|consider|count)\s+([^\s,;]+)\s+as\s+(?:missing|empty|null)', low):
                tok = _strip_unit_suffix(s[m.start(1):m.start(1) + len(m.group(1))])
                if tok:
                    rules['missing_tokens'].append(tok)
            for m in re.finditer(r'([A-Za-z0-9_.+\-]+)\s+is\s+missing', s, re.I):
                rules['missing_tokens'].append(m.group(1))
        # Unit conversion: "<unit> to <unit>" or "convert <field> from <u1> to <u2>"
        unit_pat = r'[A-Za-z\u00b5\u03bc\u00b0%/][A-Za-z\u00b5\u03bc\u00b0%/0-9]*'
        for m in re.finditer(r'convert\s+([^\s,;]+)\s+from\s+(%s)\s+(?:to|into)\s+(%s)' % (unit_pat, unit_pat), s, re.I):
            rules['unit_conversions'].append({'field': _strip_unit_suffix(m.group(1)), 'from_unit': _strip_unit_suffix(m.group(2)), 'to_unit': _strip_unit_suffix(m.group(3)), 'quantity': 'absolute', 'evidence': s, 'confidence': 'high'})
        for m in re.finditer(r'convert\s+([^\s,;]+)\s+(%s)\s+(?:to|into)\s+(%s)' % (unit_pat, unit_pat), s, re.I):
            rules['unit_conversions'].append({'field': _strip_unit_suffix(m.group(1)), 'from_unit': _strip_unit_suffix(m.group(2)), 'to_unit': _strip_unit_suffix(m.group(3)), 'quantity': 'absolute', 'evidence': s, 'confidence': 'high'})
        for m in re.finditer(r'(?:将|把)?\s*([^\s,;，。从由]+)\s*(?:从|由)?\s*([A-Za-z\u00b5\u03bc\u00b0%/0-9]+)\s*(?:换算|转换|转)为?\s*([A-Za-z\u00b5\u03bc\u00b0%/0-9]+)', s):
            field = m.group(1)
            if _norm_key(field) in header_lookup:
                rules['unit_conversions'].append({'field': header_lookup[_norm_key(field)], 'from_unit': _strip_unit_suffix(m.group(2)), 'to_unit': _strip_unit_suffix(m.group(3)), 'quantity': 'absolute', 'evidence': s, 'confidence': 'medium'})
        for m in re.finditer(r'\b(?:from\s+)?(%s)\s+(?:to|into|->|→)\s+(%s)' % (unit_pat, unit_pat), s):
            u1, u2 = _strip_unit_suffix(m.group(1)), _strip_unit_suffix(m.group(2))
            if L._unit_dimension(u1) and L._unit_dimension(u2) and L.normalize_unit(u1) != L.normalize_unit(u2):
                rules['unit_conversions'].append({'field': None, 'from_unit': u1, 'to_unit': u2, 'quantity': 'absolute', 'evidence': s, 'confidence': 'medium'})
        # QC bounds
        if re.search(r'outside|valid range|allowed range|qc|limit|bounds|between|within|超出|范围|无效|invalid|below|above|exceed', low):
            field_hit = None
            for hn, h in header_lookup.items():
                if _field_in_text(s, h):
                    field_hit = h
                    break
            for m in re.finditer(r'\[\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*\]', s):
                lo, hi = m.group(1), m.group(2)
                unit = _unit_near_bracket(s, m.end())
                fld = _nearest_field_in_text(s, m.start(), header_lookup) or field_hit
                rules['qc_bounds'].append({'field': fld, 'unit': unit, 'min': lo, 'max': hi, 'inclusive': not (s.strip().startswith('(') or s.strip().endswith(')')), 'evidence': s, 'confidence': 'medium' if (fld or unit) else 'low'})
            for m in re.finditer(r'(?:min|minimum|lower)\s*[:=]?\s*([+-]?\d+(?:\.\d+)?).*?(?:max|maximum|upper)\s*[:=]?\s*([+-]?\d+(?:\.\d+)?)', low):
                fld = _nearest_field_in_text(s, m.start(), header_lookup) or field_hit
                rules['qc_bounds'].append({'field': fld, 'unit': None, 'min': m.group(1), 'max': m.group(2), 'inclusive': True, 'evidence': s, 'confidence': 'medium' if fld else 'low'})
            range_re = re.compile(
                r'(?:between|from|outside|within|range|limits?|bounds?|在)?\s*'
                r'([+-]?\d+(?:\.\d+)?)\s*(?:to|and|~|–|—|-|至|到)\s*([+-]?\d+(?:\.\d+)?)'
                r'\s*(%s)?' % unit_pat, re.I)
            for m in range_re.finditer(s):
                lo, hi = m.group(1), m.group(2)
                if L._unit_dimension(lo) or L._unit_dimension(hi):
                    continue
                unit = m.group(3)
                if unit and not L._unit_dimension(unit):
                    unit = None
                if not unit and not field_hit and not re.search(r'range|limit|bound|between|outside|within|\[|\(', low):
                    continue
                try:
                    if abs(float(lo)) > 1e9 or abs(float(hi)) > 1e9 or lo == hi:
                        continue
                    if float(lo) > float(hi):
                        lo, hi = hi, lo
                except ValueError:
                    continue
                fld = _nearest_field_in_text(s, m.start(), header_lookup) or field_hit
                rules['qc_bounds'].append({'field': fld, 'unit': unit, 'min': lo, 'max': hi, 'inclusive': True, 'evidence': s, 'confidence': 'medium' if (fld or unit) else 'low'})
            for m in re.finditer(r'(?:below|less than|<)\s*([+-]?\d+(?:\.\d+)?)\s*(?:or|and)?\s*(?:above|greater than|>)\s*([+-]?\d+(?:\.\d+)?)', low):
                lo, hi = m.group(1), m.group(2)
                unit = _unit_near_bracket(s, m.end())
                fld = _nearest_field_in_text(s, m.start(), header_lookup) or field_hit
                rules['qc_bounds'].append({'field': fld, 'unit': unit, 'min': lo, 'max': hi, 'inclusive': False, 'evidence': s, 'confidence': 'medium' if (fld or unit) else 'low'})
        # Duplicates / primary key (do not override an explicit structured rule)
        dup_kw = re.search(r'unique|duplicate|dedup|primary key|keep each|去重|唯一|主键', s, re.I)
        if dup_kw and not rules.get('duplicate'):
            # Work on the clause containing the duplicate keyword, not the whole paragraph.
            clause_start = 0
            for sep in (';', '；', '。', '\n'):
                pos = s.rfind(sep, 0, dup_kw.start())
                if pos + 1 > clause_start:
                    clause_start = pos + 1
            clause_end = len(s)
            for sep in (';', '；', '。', '\n'):
                pos = s.find(sep, dup_kw.end())
                if pos != -1 and pos < clause_end:
                    clause_end = pos
            clause = s[clause_start:clause_end]
            prec_match = re.search(r'\b(latest|newest|most recent|highest|largest|earliest|oldest)\b|最新|最近|最高|最大|最早|最小', clause)
            preserve = re.search(r'\b(?:keeping|keep|prefer|using)\b|保留|留存|优先保留', clause, re.I)
            key_ends = [m.start() for m in (prec_match, preserve) if m]
            key_part = clause[:min(key_ends)] if key_ends else clause
            field_hits = [h for h in ordered_headers if _field_in_text(key_part, h)]
            if not field_hits:
                # e.g. "keep the latest row for each sample_id"
                m = re.search(r'\b(?:for each|per|group by)\b\s+([A-Za-z0-9_,+\s]+)', clause, re.I)
                if m:
                    field_hits = [h for h in ordered_headers if _field_in_text(m.group(1), h)]
            if not field_hits:
                base = clause[:prec_match.start()] if prec_match else clause
                field_hits = [h for h in ordered_headers if _field_in_text(base, h)]
                if not field_hits:
                    field_hits = [h for h in ordered_headers if _field_in_text(clause, h)]
            if field_hits:
                prec = None
                order = None
                if prec_match:
                    clue_start = preserve.start() if preserve else max(0, prec_match.start() - 20)
                    clue = clause[clue_start:] + ' ' + clause[prec_match.end():]
                    clue_hits = [h for h in ordered_headers if _field_in_text(clue, h)]
                    non_key = [h for h in clue_hits if h not in field_hits]
                    prec = (non_key or clue_hits or [None])[0]
                    if not prec and len(field_hits) > 1:
                        prec = field_hits[-1]
                    kw = prec_match.group(0)
                    order = 'asc' if kw in ('earliest', 'oldest', '最早', '最小') else 'desc'
                rules['duplicate'] = {
                    'key': field_hits, 'precedence': ([{'field': prec, 'order': order}] if prec and order else []),
                    'canonicalization': {}, 'tie_policy': 'keep_both', 'evidence': clause, 'confidence': 'medium',
                }
        # Rounding
        m = re.search(r'round(?:ed)?\s+to\s+(\d+)\s+decimal|(\d+)\s+decimal\s+places|保留\s*(\d+)\s*位小数', low)
        if m:
            digits = int(next(g for g in m.groups() if g))
            mode = 'half_up'
            if 'half even' in low or 'banker' in low or '四舍六入五成双' in low:
                mode = 'half_even'
            elif 'half down' in low:
                mode = 'half_down'
            rules['rounding'] = {'digits': digits, 'mode': mode, 'evidence': s, 'confidence': 'medium'}
        if re.search(r'1904|excel date|excel serial', low):
            if '1904' in low:
                rules['date_system'] = '1904'
            elif '1900' in low:
                rules['date_system'] = '1900'
        # output file mentions
        for m in re.finditer(r'([A-Za-z0-9_./-]+\.(?:csv|tsv|json|md|jsonl))', s):
            fn = m.group(1)
            role = None
            if re.search(r'audit|审计', fn, re.I):
                role = 'audit'
            elif re.search(r'clean|清洗', fn, re.I):
                role = 'cleaned'
            elif re.search(r'report|报告|quality', fn, re.I):
                role = 'report'
            elif re.search(r'rule', fn, re.I):
                role = 'rules'
            if role and role not in rules['output_files']:
                rules['output_files'][role] = Path(fn).name
    return rules


def _detect_units_row(table):
    """Consume a standalone units row (e.g. ',mg/L,°C') beneath the header."""
    rows = table.get('rows') or []
    headers = table.get('headers') or []
    if not rows or len(headers) < 2:
        return
    first = rows[0]
    units = {}
    nonempty = 0
    unitlike = 0
    for h in headers:
        s = str(first.get(h, '') or '').strip()
        if not s:
            continue
        nonempty += 1
        norm = L.normalize_unit(s)
        if norm in ('unit', 'units', '单位') or L._unit_dimension(s) is not None:
            unitlike += 1
            if norm not in ('unit', 'units', '单位'):
                units[h] = s
    if nonempty >= 1 and unitlike >= max(1, int(0.6 * nonempty)) and len(rows) > 1:
        table['column_units'] = units
        table['units_row_source_row'] = first.get('_source_row')
        table['rows'] = rows[1:]
        table['source_rows'] = (table.get('source_rows') or [])[1:]
        table.setdefault('warnings', []).append('units_row_consumed:row=%s' % first.get('_source_row'))


def _realign_header_row(table, dictionary):
    """If a later row matches dictionary keys much better than the current header, use it."""
    if not dictionary or not table.get('raw_rows'):
        return table
    raw = table['raw_rows']
    nums = table.get('raw_source_rows') or list(range(1, len(raw) + 1))
    dict_by_norm = {_norm_key(k) for k in dictionary}
    dict_by_base = {_base_key(k) for k in dictionary}

    def score(cells):
        vals = [str(c).strip() for c in cells if str(c).strip()]
        if not vals:
            return 0, 0
        hits = sum(1 for v in vals if _norm_key(v) in dict_by_norm or _base_key(v) in dict_by_base)
        return hits, len(vals)

    cur_hits, cur_n = score(table.get('headers') or [])
    if cur_n and cur_hits >= max(1, int(0.5 * cur_n + 0.999)):
        return table
    best = None
    for idx, cells in enumerate(raw[:12]):
        h, n = score(cells)
        if n >= 2 and h > cur_hits and h >= max(1, int(0.5 * n + 0.999)):
            best = (idx, h, n)
            break
    if not best:
        return table
    idx = best[0]
    preamble = list(nums[:idx])
    extra = {k: table.get(k) for k in ('delimiter', 'encoding', 'encoding_meta', 'sniff', 'parse_error') if k in table}
    new = L._sheet_from_raw_rows(
        table.get('name', ''), list(zip(nums[idx:], raw[idx:])),
        date_system=table.get('date_system', '1900'), preamble=preamble, extra=extra)
    new['line_starts'] = nums[idx:]
    new['warnings'] = list(new.get('warnings') or []) + ['header_row_realigned:%s' % nums[idx]]
    for k in ('path', 'sha256', 'bytes', 'file_name', 'sheet', 'column_units', 'units_row_source_row'):
        if k in table:
            new[k] = table[k]
    return new


def _resolve_field_ref(fields, fname):
    """Resolve a workorder field reference to plan field names, using dictionary aliases."""
    if not fname:
        return []
    if fname in fields:
        return [fname]
    norm = _norm_key(fname)
    base = _base_key(fname)
    matches = []
    for h, r in fields.items():
        keys = {_norm_key(h), _base_key(h)}
        for a in (r.get('aliases') or []) if isinstance(r, dict) else []:
            keys.add(_norm_key(a))
            keys.add(_base_key(a))
        if norm in keys or (base and base in keys):
            matches.append(h)
    return matches


def build_plan(case, input_dir, tables, dictionary, task_text):
    headers_by_table = {name: t['headers'] for name, t in tables.items()}
    wo_rules = _extract_workorder_rules(case, input_dir, task_text, headers_by_table)
    # De-duplicate extracted rules while preserving order.
    seen = set()
    uniq = []
    for c in wo_rules['unit_conversions']:
        key = (c.get('field'), L.normalize_unit(c.get('from_unit')), L.normalize_unit(c.get('to_unit')))
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    wo_rules['unit_conversions'] = uniq
    seen = set()
    uniq = []
    for q in wo_rules['qc_bounds']:
        key = (q.get('field'), L.normalize_unit(q.get('unit')), q.get('min'), q.get('max'), q.get('inclusive'))
        if key not in seen:
            seen.add(key)
            uniq.append(q)
    wo_rules['qc_bounds'] = uniq
    seen = set()
    uniq = []
    for tok in wo_rules['missing_tokens']:
        if tok not in seen:
            seen.add(tok)
            uniq.append(tok)
    wo_rules['missing_tokens'] = uniq
    fields = {}
    # dictionary fields
    for name, rule in dictionary.items():
        fields[name] = dict(rule)
    # task-level missing tokens applied globally (only where field has no explicit tokens)
    for tok in wo_rules['missing_tokens']:
        for rule in fields.values():
            rule.setdefault('missing_tokens', [])
            if tok not in rule['missing_tokens']:
                rule['missing_tokens'].append(tok)
    # Map dictionary names to actual headers (exact / normalized / base without unit suffix).
    dict_by_norm = {}
    dict_by_base = {}
    for k, rule in dictionary.items():
        dict_by_norm.setdefault(_norm_key(k), k)
        dict_by_base.setdefault(_base_key(k), k)
        for alias in (rule.get('aliases') or []) if isinstance(rule, dict) else []:
            dict_by_norm.setdefault(_norm_key(alias), k)
            dict_by_base.setdefault(_base_key(alias), k)
    for tname, table in tables.items():
        for h in table['headers']:
            if h in fields:
                continue
            src = dict_by_norm.get(_norm_key(h)) or dict_by_base.get(_base_key(h))
            if src is not None:
                fields[h] = dict(fields.get(src, dictionary[src]))
                fields[h]['source_name'] = src
            else:
                # infer type from values
                fields[h] = _infer_field_rule(h, table)
    # Units discovered in headers or a standalone units row supply missing dictionary units.
    for tname, table in tables.items():
        for h, unit in (table.get('header_units') or {}).items():
            if h in fields and not fields[h].get('unit'):
                fields[h]['unit'] = unit
                fields[h]['unit_evidence'] = 'header_unit:%s' % h
        for h, unit in (table.get('column_units') or {}).items():
            if h in fields and not fields[h].get('unit'):
                fields[h]['unit'] = unit
                fields[h]['unit_evidence'] = 'units_row:%s' % table.get('units_row_source_row')
    # Explicit field-level workorder overrides (missing codes, units, QC, rounding).
    for fname, meta in (wo_rules.get('field_rules') or {}).items():
        matches = _resolve_field_ref(fields, fname)
        target = matches[0] if matches else None
        if target is None:
            continue
        over = _field_rule_from_dict(target, meta)
        rule = fields[target]
        for k, v in over.items():
            if k in ('name', 'source_name'):
                continue
            if k == 'missing_tokens':
                existing = rule.setdefault('missing_tokens', [])
                for tok in v:
                    if tok not in existing:
                        existing.append(tok)
            else:
                rule[k] = v
    # Apply unit conversion rules.
    for conv in wo_rules['unit_conversions']:
        targets = []
        if conv.get('field'):
            targets = _resolve_field_ref(fields, conv['field'])
        else:
            fu = L.normalize_unit(conv.get('from_unit'))
            targets = [h for h, r in fields.items() if r.get('unit') and L.normalize_unit(r.get('unit')) == fu]
            if not targets:
                targets = [h for h, r in fields.items() if r.get('type') in ('number', 'integer')]
        for t in targets:
            r = fields[t]
            if conv.get('from_unit') and r.get('unit') and L.normalize_unit(r.get('unit')) != L.normalize_unit(conv['from_unit']):
                continue
            if conv.get('from_unit'):
                r.setdefault('unit', conv['from_unit'])
            r['target_unit'] = conv['to_unit']
            r.setdefault('quantity', conv.get('quantity', 'absolute'))
            r.setdefault('conversion_evidence', conv.get('evidence'))
    # Apply QC bounds. Never fall back to every numeric field when a unit was
    # stated but does not match any field: that could apply a mass-concentration
    # bound to temperatures or other dimensions.
    notes = []
    for qc in wo_rules['qc_bounds']:
        targets = []
        if qc.get('field'):
            targets = _resolve_field_ref(fields, qc['field'])
            if not targets:
                notes.append('QC bound for unknown field %r was not applied' % qc.get('field'))
                continue
        elif qc.get('unit'):
            qu = L.normalize_unit(qc['unit'])
            targets = [h for h, r in fields.items() if L.normalize_unit(r.get('target_unit') or r.get('unit')) == qu]
            if not targets:
                notes.append('QC bound with unit %r matched no field and was not applied' % qc.get('unit'))
                continue
        else:
            # Global bound without field/unit: apply only to numeric fields that
            # have no explicit field/unit bound already, and record the assumption.
            targets = [h for h, r in fields.items() if r.get('type') in ('number', 'integer') and 'qc_min' not in r and 'qc_max' not in r]
            if targets:
                notes.append('Applied a field/unit-less QC bound to numeric fields %s (low confidence)' % targets)
        for t in targets:
            r = fields[t]
            if qc.get('min') is not None:
                r.setdefault('qc_min', str(qc['min']))
            if qc.get('max') is not None:
                r.setdefault('qc_max', str(qc['max']))
            r.setdefault('qc_inclusive', qc.get('inclusive', True))
            r.setdefault('qc_evidence', qc.get('evidence'))
    # Rounding and date system defaults. A field-less rounding sentence applies
    # to non-integer numeric measurements; identifiers/versions stay exact.
    rounding = wo_rules.get('rounding')
    if rounding:
        ev_text = rounding.get('evidence') or ''
        named = [h for h in fields if _field_in_text(ev_text, h) and fields[h].get('type') in ('number', 'integer')]
        if re.search(r'\ball\b|所有|全部', ev_text, re.I):
            named = []
        targets = named if named else [h for h, r in fields.items() if r.get('type') == 'number']
        for t in targets:
            r = fields[t]
            r.setdefault('rounding_digits', rounding.get('digits'))
            r.setdefault('rounding_mode', rounding.get('mode', 'half_up'))
            r.setdefault('rounding_evidence', rounding.get('evidence'))
    if wo_rules.get('date_system'):
        for r in fields.values():
            if r.get('type') == 'date':
                r.setdefault('date_system', wo_rules['date_system'])
    plan = {
        'case_id': case.get('case_id'),
        'fields': fields,
        'duplicate': wo_rules.get('duplicate'),
        'rounding': rounding,
        'date_system': wo_rules.get('date_system'),
        'output_files': wo_rules.get('output_files', {}),
        'rules': wo_rules,
        'notes': notes,
    }
    return plan


def _infer_field_rule(name, table):
    values = [row.get(name) for row in table['rows'][:200] if row.get(name) not in (None, '')]
    if not values:
        return {'name': name, 'source_name': name, 'type': 'string'}
    cats = [L.classify_token(v, {})[0] for v in values]
    present = [v for v, c in zip(values, cats) if c == 'present']
    if not present:
        return {'name': name, 'source_name': name, 'type': 'string'}
    numeric = 0
    for v in present:
        d, info = L.parse_decimal(v, 'auto')
        if d is not None:
            numeric += 1
    if numeric / len(present) >= 0.95:
        # Preserve identifier-like columns as text (leading zeros / long integer IDs).
        raw_strings = [str(v).strip() for v in present]
        if any(re.fullmatch(r'0\d+', s) or (re.fullmatch(r'\d{12,}', s)) for s in raw_strings):
            return {'name': name, 'source_name': name, 'type': 'id'}
        if re.search(r'(^|_)(id|sample|code|key|编号|样本|序号)(_|$)', _norm_key(name)):
            return {'name': name, 'source_name': name, 'type': 'id'}
        if all(re.fullmatch(r'[+-]?\d+', s) for s in raw_strings):
            return {'name': name, 'source_name': name, 'type': 'integer'}
        return {'name': name, 'source_name': name, 'type': 'number'}
    if all(re.fullmatch(r'\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[T ].*)?', str(v).strip()) for v in present):
        return {'name': name, 'source_name': name, 'type': 'date'}
    return {'name': name, 'source_name': name, 'type': 'string'}


# ---------------------------------------------------------------------------
# Cleaning engine
# ---------------------------------------------------------------------------
def clean_table(table, field_rules, plan, table_key):
    headers = list(table['headers'])
    rules = {}
    for h in headers:
        r = field_rules.get(h) or field_rules.get(_norm_key(h)) or _infer_field_rule(h, table)
        rules[h] = dict(r)
        rules[h]['name'] = h
    audit = []
    cleaned_rows = []
    field_stats = {}
    for h in headers:
        field_stats[h] = {'missing': 0, 'invalid': 0, 'qc_failed': 0, 'converted': 0, 'censored': 0, 'not_applicable': 0, 'valid': 0}
    dup_rule = plan.get('duplicate') if isinstance(plan.get('duplicate'), dict) else None
    dup_keys = []
    if dup_rule:
        raw_keys = dup_rule.get('key') or dup_rule.get('keys') or []
        if isinstance(raw_keys, str):
            raw_keys = [x.strip() for x in re.split(r'[,+;]', raw_keys) if x.strip()]
        for k in raw_keys:
            if k in headers:
                dup_keys.append(k)
            else:
                hit = [h for h in headers if _norm_key(h) == _norm_key(k)]
                if hit:
                    dup_keys.append(hit[0])
    key_modes = {}
    if dup_rule and isinstance(dup_rule.get('canonicalization'), dict):
        for k, v in dup_rule['canonicalization'].items():
            hit = [h for h in headers if _norm_key(h) == _norm_key(k)]
            if hit:
                key_modes[hit[0]] = v
    precedence = []
    if dup_rule:
        prec = dup_rule.get('precedence')
        if isinstance(prec, dict):
            prec = [prec]
        if isinstance(prec, str):
            prec = [{'field': prec, 'order': 'desc'}]
        for item in (prec or []):
            if isinstance(item, str):
                item = {'field': item, 'order': 'desc'}
            if not isinstance(item, dict):
                continue
            f = item.get('field') or item.get('column')
            hit = f if f in headers else next((h for h in headers if _norm_key(h) == _norm_key(f or '')), None)
            if hit:
                precedence.append({'field': hit, 'order': str(item.get('order', item.get('direction', 'desc'))).lower(),
                                   'type': item.get('type')})

    def record(field, source_row, raw, cleaned, action, rule_id, reason='', **extra):
        rec = {
            'source_file': table.get('file_name') or table.get('name', table_key),
            'source_sheet': table.get('sheet', ''),
            'source_row': source_row, 'source_column': field,
            'raw_value': '' if raw is None else str(raw),
            'cleaned_value': '' if cleaned is None else (format(cleaned, 'f') if isinstance(cleaned, Decimal) else str(cleaned)),
            'rule_id': rule_id, 'action': action, 'reason': reason,
        }
        rec.update(extra)
        audit.append(rec)

    for row in table['rows']:
        src_row = row.get('_source_row')
        cleaned = {'_source_row': src_row}
        row_flags = []
        for h in headers:
            raw = row.get(h, '')
            r = rules[h]
            rule_id = 'F:%s' % h
            cat, _ = L.classify_token(raw, r)
            ftype = (r.get('type') or 'string').lower()
            value = None
            action = 'retain'
            reason = ''
            extra = {}
            if cat in ('empty', 'declared_missing_code'):
                field_stats[h]['missing'] += 1
                value = '' if ftype not in ('number', 'integer', 'date') else None
                action = 'missing'
                reason = cat
                row_flags.append('%s:%s' % (h, cat))
            elif cat in ('not_detected', 'below_detection_limit'):
                field_stats[h]['censored'] += 1
                value = '' if ftype in ('number', 'integer', 'date') else str(raw).strip()
                action = 'censored'
                reason = cat
                extra['category'] = cat
                row_flags.append('%s:%s' % (h, cat))
            elif cat == 'not_applicable':
                field_stats[h]['not_applicable'] += 1
                value = '' if ftype in ('number', 'integer', 'date') else str(raw).strip()
                action = 'not_applicable'
                reason = 'not_applicable'
                row_flags.append('%s:not_applicable' % h)
            elif cat == 'zero' and ftype in ('number', 'integer'):
                value = Decimal('0')
                field_stats[h]['valid'] += 1
            elif ftype in ('number', 'integer', 'date'):
                if ftype == 'date':
                    if r.get('date_system') and re.fullmatch(r'\d+(?:\.\d+)?', str(raw).strip()):
                        try:
                            value = L.excel_serial_to_datetime(str(raw).strip(), r.get('date_system'))
                            action = 'date_converted'
                            extra['date_system'] = r.get('date_system')
                        except Exception as exc:
                            value = None
                            action = 'invalid'
                            reason = 'excel_date_failed:%s' % exc
                            field_stats[h]['invalid'] += 1
                            row_flags.append('%s:invalid' % h)
                    else:
                        value, info = L.parse_datetime(raw, formats=r.get('date_format'))
                        if value is None:
                            action = 'invalid'
                            reason = 'unparseable_date'
                            field_stats[h]['invalid'] += 1
                            row_flags.append('%s:invalid' % h)
                        else:
                            action = 'date_parsed'
                            if info.get('warnings'):
                                extra['warnings'] = ','.join(info['warnings'])
                else:
                    val, info = L.parse_decimal(raw, r.get('decimal_style', 'auto'))
                    if val is None:
                        action = 'invalid'
                        reason = 'unparseable_number' + (':' + ','.join(info['warnings']) if info.get('warnings') else '')
                        field_stats[h]['invalid'] += 1
                        row_flags.append('%s:invalid' % h)
                    else:
                        value = val
                        if info.get('warnings'):
                            extra['parse_warnings'] = ','.join(info['warnings'])
                        if ftype == 'integer' and value != value.to_integral_value():
                            action = 'invalid'
                            reason = 'non_integer_value'
                            value = None
                            field_stats[h]['invalid'] += 1
                            row_flags.append('%s:invalid' % h)
                        else:
                            # Unit conversion before QC bounds and rounding.
                            src_unit = r.get('unit')
                            dst_unit = r.get('target_unit')
                            if dst_unit and src_unit and L.normalize_unit(src_unit) != L.normalize_unit(dst_unit):
                                conv_val, ev = L.convert_unit(value, src_unit, dst_unit, r.get('quantity', 'absolute'))
                                if conv_val is None:
                                    action = 'unit_unresolved'
                                    reason = ev.get('reason') or 'conversion_failed'
                                    extra['unit_from'] = src_unit
                                    extra['unit_to'] = dst_unit
                                    row_flags.append('%s:unit_unresolved' % h)
                                    # Keep the unconverted value but flag it; never pretend it is converted.
                                    value = value
                                else:
                                    value = conv_val
                                    action = 'unit_converted'
                                    extra.update({'unit_from': src_unit, 'unit_to': dst_unit, 'factor': ev.get('factor', ''), 'formula': ev.get('formula', '')})
                                    field_stats[h]['converted'] += 1
                            # QC bounds after conversion, before rounding.
                            if value is not None and (r.get('qc_min') is not None or r.get('qc_max') is not None):
                                try:
                                    lo = Decimal(str(r['qc_min'])) if r.get('qc_min') is not None else None
                                    hi = Decimal(str(r['qc_max'])) if r.get('qc_max') is not None else None
                                    incl = r.get('qc_inclusive', True)
                                    below = lo is not None and (value < lo if incl else value <= lo)
                                    above = hi is not None and (value > hi if incl else value >= hi)
                                    if below or above:
                                        field_stats[h]['qc_failed'] += 1
                                        action = 'invalid_qc'
                                        reason = 'outside_%s_%s_%s' % (r.get('qc_min'), r.get('qc_max'), 'closed' if incl else 'open')
                                        extra['value_before_qc'] = format(value, 'f')
                                        row_flags.append('%s:invalid_qc' % h)
                                        if r.get('qc_action', 'null') == 'null':
                                            value = None
                                except Exception as exc:
                                    extra['qc_error'] = str(exc)
                            if value is not None:
                                if action == 'retain':
                                    action = 'parsed'
                                field_stats[h]['valid'] += 1
                            if value is not None and r.get('rounding_digits') is not None:
                                try:
                                    rounded = L.round_decimal(value, int(r['rounding_digits']), r.get('rounding_mode', 'half_up'))
                                    extra['unrounded_value'] = format(value, 'f')
                                    extra['rounding'] = '%s:%s' % (r['rounding_digits'], r.get('rounding_mode', 'half_up'))
                                    value = rounded
                                except Exception as exc:
                                    extra['rounding_error'] = str(exc)
            else:
                # string/id/category: preserve text; only strip surrounding whitespace if authorized by key mode
                s = '' if raw is None else str(raw)
                if r.get('type') == 'id' or r.get('key_mode') in ('trim',):
                    value = s.strip()
                else:
                    value = s
                field_stats[h]['valid'] += 1
            cleaned[h] = '' if value is None else (format(value, 'f') if isinstance(value, Decimal) else str(value))
            if action != 'retain':
                record(h, src_row, raw, value if value is not None else '', action, rule_id, reason, **extra)
        cleaned['_row_status'] = 'valid' if not any(f.endswith((':invalid', ':invalid_qc')) for f in row_flags) else 'invalid'
        cleaned['_flags'] = ';'.join(row_flags)
        cleaned['_raw'] = {h: row.get(h, '') for h in headers}
        cleaned_rows.append(cleaned)

    # Duplicate handling after cleaning/QC.
    dup_summary = {'key': dup_keys, 'groups': 0, 'removed': 0, 'ties': 0, 'empty_keys': 0}
    if dup_keys:
        groups = {}
        for idx, row in enumerate(cleaned_rows):
            key, err = L.row_key(row, dup_keys, key_modes)
            if key is None:
                dup_summary['empty_keys'] += 1
                row['_duplicate_group'] = ''
                row['_duplicate_role'] = 'no_key'
                continue
            groups.setdefault(key, []).append(idx)
        kept_rows = []
        drop_indices = set()
        for gnum, (key, indices) in enumerate(groups.items(), start=1):
            if len(indices) == 1:
                row = cleaned_rows[indices[0]]
                row['_duplicate_group'] = ''
                row['_duplicate_role'] = 'unique'
                kept_rows.append(row)
                continue
            dup_summary['groups'] += 1
            gid = 'G%04d' % gnum
            # Sort by explicit precedence; ties retain all rows and are flagged.
            order = list(indices)
            tie = False
            if precedence:
                def sort_key(i):
                    vals = []
                    for p in precedence:
                        raw = cleaned_rows[i].get(p['field'], '')
                        t = p.get('type')
                        if t == 'datetime' or p['field'] in [h for h in headers if (rules.get(h, {}).get('type') == 'date')]:
                            v = L.parse_datetime(raw)[0] or ''
                            vals.append((0, v))
                        else:
                            d, info = L.parse_decimal(raw, 'auto')
                            if d is not None:
                                vals.append((1, d))
                            else:
                                vals.append((0, str(raw)))
                    return vals
                decorated = []
                for i in order:
                    sk = sort_key(i)
                    decorated.append((sk, i))
                try:
                    decorated.sort(key=lambda x: x[0], reverse=(precedence[0].get('order', 'desc') == 'desc'))
                    order = [i for _, i in decorated]
                    if len(order) > 1 and decorated[0][0] == decorated[1][0]:
                        tie = True
                except TypeError:
                    tie = True
            else:
                tie = True
            if tie and (dup_rule.get('tie_policy', 'keep_both') == 'keep_both'):
                dup_summary['ties'] += 1
                for i in indices:
                    row = cleaned_rows[i]
                    row['_duplicate_group'] = gid
                    row['_duplicate_role'] = 'tie_unresolved'
                    kept_rows.append(row)
                    record('*', row.get('_source_row'), '', '', 'duplicate_tie_unresolved', 'D:duplicate', 'precedence_tie', group_id=gid)
            else:
                keep = order[0]
                for i in indices:
                    row = cleaned_rows[i]
                    row['_duplicate_group'] = gid
                    if i == keep:
                        row['_duplicate_role'] = 'kept'
                        kept_rows.append(row)
                        record('*', row.get('_source_row'), '', '', 'duplicate_kept', 'D:duplicate', 'selected_by_precedence', group_id=gid)
                    else:
                        row['_duplicate_role'] = 'duplicate_removed'
                        drop_indices.add(i)
                        dup_summary['removed'] += 1
                        record('*', row.get('_source_row'), '', '', 'duplicate_removed', 'D:duplicate', 'lower_precedence_duplicate', group_id=gid)
        cleaned_rows = [r for i, r in enumerate(cleaned_rows) if i not in drop_indices]
    else:
        for row in cleaned_rows:
            row['_duplicate_group'] = ''
            row['_duplicate_role'] = ''
    # Recompute field stats on the final retained rows so report counts and
    # denominators match the cleaned table (audit still retains removed rows).
    final_stats = {h: {'missing': 0, 'invalid': 0, 'qc_failed': 0, 'converted': 0, 'censored': 0, 'not_applicable': 0, 'valid': 0} for h in headers}
    for row in cleaned_rows:
        flags_by_field = {}
        for flag in (row.get('_flags') or '').split(';'):
            if ':' in flag:
                f, cat = flag.split(':', 1)
                flags_by_field.setdefault(f, set()).add(cat)
        for h in headers:
            cats = flags_by_field.get(h, set())
            if cats & {'empty', 'declared_missing_code'}:
                final_stats[h]['missing'] += 1
            elif cats & {'not_detected', 'below_detection_limit'}:
                final_stats[h]['censored'] += 1
            elif 'not_applicable' in cats:
                final_stats[h]['not_applicable'] += 1
            elif 'invalid' in cats:
                final_stats[h]['invalid'] += 1
            elif 'invalid_qc' in cats:
                final_stats[h]['qc_failed'] += 1
            elif cats & {'unit_unresolved'}:
                final_stats[h]['invalid'] += 1
            elif row.get(h, '') not in ('', None):
                final_stats[h]['valid'] += 1
    kept_source_rows = {row.get('_source_row') for row in cleaned_rows}
    for rec in audit:
        if (rec.get('source_column') in final_stats and rec.get('source_row') in kept_source_rows
                and rec.get('action') != 'unit_unresolved'
                and (rec.get('factor') or rec.get('formula'))):
            final_stats[rec['source_column']]['converted'] += 1
    return {'headers': headers, 'rows': cleaned_rows, 'audit': audit, 'field_stats': final_stats,
            'rules': rules, 'duplicate_summary': dup_summary}


# ---------------------------------------------------------------------------
# Metrics, contract filling and reports
# ---------------------------------------------------------------------------
def _fmt_dec(value, digits=6):
    if value is None:
        return None
    if isinstance(value, Decimal):
        f = float(value)
    else:
        f = float(value)
    return round(f, digits)


def compute_metrics(cleaned, audit, field_rules, table_meta):
    rows = cleaned['rows']
    stats = cleaned['field_stats']
    metrics = {
        'row_count': len(rows),
        'cleaned_row_count': len(rows),
        'n_rows_clean': len(rows),
        'cleaned_rows': len(rows),
        'rows_clean': len(rows),
        'raw_row_count': table_meta.get('raw_row_count'),
        'n_rows_raw': table_meta.get('raw_row_count'),
        'rows_raw': table_meta.get('raw_row_count'),
        'audit_row_count': len(audit),
        'audit_rows': len(audit),
        'valid_count': sum(1 for r in rows if r.get('_row_status') == 'valid'),
        'n_valid': sum(1 for r in rows if r.get('_row_status') == 'valid'),
        'invalid_count': sum(1 for r in rows if r.get('_row_status') != 'valid'),
        'n_invalid': sum(1 for r in rows if r.get('_row_status') != 'valid'),
        'missing_count': sum(v['missing'] for v in stats.values()),
        'n_missing': sum(v['missing'] for v in stats.values()),
        'missing_total': sum(v['missing'] for v in stats.values()),
        'invalid_value_count': sum(v['invalid'] for v in stats.values()),
        'qc_failed_count': sum(v['qc_failed'] for v in stats.values()),
        'qc_failed': sum(v['qc_failed'] for v in stats.values()),
        'conversion_count': sum(v['converted'] for v in stats.values()),
        'unit_conversion_count': sum(v['converted'] for v in stats.values()),
        'censored_count': sum(v['censored'] for v in stats.values()),
        'not_applicable_count': sum(v.get('not_applicable', 0) for v in stats.values()),
        'duplicate_group_count': cleaned['duplicate_summary']['groups'],
        'duplicate_groups': cleaned['duplicate_summary']['groups'],
        'duplicate_rows_removed': cleaned['duplicate_summary']['removed'],
        'duplicates_removed': cleaned['duplicate_summary']['removed'],
        'duplicate_ties': cleaned['duplicate_summary']['ties'],
        'field_missing_counts': {h: stats[h]['missing'] for h in cleaned['headers']},
        'field_invalid_counts': {h: stats[h]['invalid'] + stats[h]['qc_failed'] for h in cleaned['headers']},
        'missing_by_field': {h: stats[h]['missing'] for h in cleaned['headers']},
        'invalid_by_field': {h: stats[h]['invalid'] + stats[h]['qc_failed'] for h in cleaned['headers']},
        'field_stats': {h: stats[h] for h in cleaned['headers']},
        'headers': list(cleaned['headers']),
        'field_names': list(cleaned['headers']),
        'field_count': len(cleaned['headers']),
        'column_count': len(cleaned['headers']),
        'encoding': table_meta.get('encoding'),
        'delimiter': table_meta.get('delimiter'),
        'date_system': table_meta.get('date_system'),
        'rows_dropped': ((table_meta.get('raw_row_count') or len(rows)) - len(rows)),
        'duplicate_groups_detail': cleaned['duplicate_summary'].get('details', []),
    }
    _total_rows = max(len(rows), 1)
    metrics['missing_rate_by_field'] = {h: stats[h]['missing'] / _total_rows for h in cleaned['headers']}
    metrics['missing_rate'] = (sum(stats[h]['missing'] for h in cleaned['headers']) / (_total_rows * max(len(cleaned['headers']), 1)))
    # Per-field numeric summaries and contract-style keys.
    for h in cleaned['headers']:
        r = field_rules.get(h, {})
        if (r.get('type') or '').lower() not in ('number', 'integer'):
            continue
        vals = []
        for row in rows:
            v = row.get(h, '')
            if v in ('', None):
                continue
            d, _ = L.parse_decimal(v, 'dot')
            if d is not None:
                vals.append(d)
        key_names = {_norm_key(h), _base_key(h)}
        for alias in (r.get('aliases') or []):
            key_names.add(_norm_key(alias))
            key_names.add(_base_key(alias))
        key_names = sorted(key_names - {''})
        for kn in key_names:
            metrics['%s_valid_count' % kn] = len(vals)
            metrics['%s_n' % kn] = len(vals)
            metrics['n_%s' % kn] = len(vals)
            metrics['count_%s' % kn] = len(vals)
            if vals:
                mean = L.decimal_mean(vals)
                sd = L.decimal_sd(vals, ddof=1)
                sd_pop = L.decimal_sd(vals, ddof=0)
                q = L.quantiles_summary(vals, 'linear')
                metrics['%s_mean' % kn] = _fmt_dec(mean)
                metrics['%s_avg' % kn] = _fmt_dec(mean)
                metrics['%s_average' % kn] = _fmt_dec(mean)
                metrics['mean_%s' % kn] = _fmt_dec(mean)
                metrics['avg_%s' % kn] = _fmt_dec(mean)
                metrics['%s_sd' % kn] = _fmt_dec(sd)
                metrics['%s_sample_sd' % kn] = _fmt_dec(sd)
                metrics['%s_std' % kn] = _fmt_dec(sd)
                metrics['std_%s' % kn] = _fmt_dec(sd)
                metrics['%s_population_sd' % kn] = _fmt_dec(sd_pop)
                metrics['%s_median' % kn] = _fmt_dec(q['median'])
                metrics['median_%s' % kn] = _fmt_dec(q['median'])
                metrics['%s_q1' % kn] = _fmt_dec(q['q1'])
                metrics['%s_q3' % kn] = _fmt_dec(q['q3'])
                metrics['%s_iqr' % kn] = _fmt_dec(q['iqr'])
                metrics['%s_min' % kn] = _fmt_dec(min(vals))
                metrics['min_%s' % kn] = _fmt_dec(min(vals))
                metrics['%s_max' % kn] = _fmt_dec(max(vals))
                metrics['max_%s' % kn] = _fmt_dec(max(vals))
                metrics['%s_sum' % kn] = _fmt_dec(sum(vals, Decimal('0')))
                metrics['sum_%s' % kn] = _fmt_dec(sum(vals, Decimal('0')))
    return metrics


def _spec_accepts_string(spec):
    if isinstance(spec, dict):
        t = spec.get('type')
        return t is None or str(t).lower() in ('string', 'str', 'text', 'path', 'file', 'uri')
    if isinstance(spec, str):
        return spec.lower() in ('string', 'str', 'text', 'path', 'file', 'uri')
    return True


def fill_contract(contract, metrics, artifacts, case_id, unresolved):
    result = {}
    aliases = {
        'cleaned_table_path': 'cleaned_table.csv', 'cleaned_path': 'cleaned_table.csv',
        'cleaned_table': 'cleaned_table.csv', 'cleaned_file': 'cleaned_table.csv',
        'audit_path': 'audit_rows.csv', 'audit_file': 'audit_rows.csv',
        'audit_table': 'audit_rows.csv', 'audit_log_path': 'audit_rows.csv',
        'report_path': 'quality_report.md', 'quality_report_path': 'quality_report.md',
        'quality_report': 'quality_report.md', 'report_file': 'quality_report.md',
        'rules_path': 'rules_applied.json', 'rules_applied_path': 'rules_applied.json',
        'rules_file': 'rules_applied.json',
        'manifest_path': 'input_manifest.json', 'run_log_path': 'run_log.json',
        'self_check_path': 'self_check.json', 'self_check_file': 'self_check.json',
    }
    synonym_map = {
        'total_rows': 'row_count', 'n_rows': 'row_count', 'rows': 'row_count',
        'clean_rows': 'row_count', 'clean_row_count': 'row_count', 'final_row_count': 'row_count',
        'n_clean': 'row_count', 'n_rows_after': 'row_count', 'rows_after_cleaning': 'row_count',
        'n_rows_before': 'raw_row_count', 'raw_rows': 'raw_row_count', 'n_raw': 'raw_row_count',
        'input_row_count': 'raw_row_count', 'initial_row_count': 'raw_row_count', 'rows_before': 'raw_row_count',
        'n_missing_values': 'missing_count', 'missing_values': 'missing_count',
        'missing_cells': 'missing_count', 'missing_total_count': 'missing_count',
        'n_missing_cells': 'missing_count',
        'n_invalid_values': 'invalid_value_count', 'invalid_values': 'invalid_value_count',
        'parse_error_count': 'invalid_value_count', 'invalid_parse_count': 'invalid_value_count',
        'n_duplicate_groups': 'duplicate_group_count', 'n_duplicates': 'duplicate_rows_removed',
        'duplicates_removed_count': 'duplicate_rows_removed', 'duplicate_rows_removed_count': 'duplicate_rows_removed',
        'duplicate_removed': 'duplicate_rows_removed',
        'out_of_range_count': 'qc_failed_count', 'out_of_qc_count': 'qc_failed_count',
        'qc_failed_values': 'qc_failed_count', 'invalid_qc_count': 'qc_failed_count',
        'outlier_count': 'qc_failed_count', 'outliers': 'qc_failed_count',
        'outliers_flagged': 'qc_failed_count', 'qc_fail_count': 'qc_failed_count',
        'converted_count': 'conversion_count', 'conversions_applied': 'conversion_count',
        'unit_conversions_applied': 'conversion_count', 'unit_conversions_count': 'conversion_count',
        'field_summary': 'field_stats', 'per_field_stats': 'field_stats', 'field_issues': 'field_stats',
        'missing_by_column': 'missing_by_field', 'invalid_by_column': 'invalid_by_field',
        'field_missing_counts_by_field': 'missing_by_field',
        'missing_rates': 'missing_rate_by_field', 'missing_rate_per_field': 'missing_rate_by_field',
        'missing_fraction': 'missing_rate', 'overall_missing_rate': 'missing_rate',
        'rows_dropped': 'rows_dropped', 'dropped_rows': 'rows_dropped', 'removed_rows': 'rows_dropped',
        'fields_cleaned': 'headers', 'cleaned_fields': 'headers', 'field_names': 'headers',
        'fields': 'headers', 'columns': 'headers',
        'cleaned_columns': 'headers', 'column_names': 'headers', 'output_columns': 'headers',
        'encoding': 'encoding', 'detected_encoding': 'encoding', 'source_encoding': 'encoding',
        'delimiter': 'delimiter', 'detected_delimiter': 'delimiter', 'source_delimiter': 'delimiter',
    }
    for key, spec in contract.items():
        norm = _norm_key(key)
        candidates = []
        if key == 'case_id' or norm == 'case_id':
            candidates.append(case_id)
        if norm in metrics:
            candidates.append(metrics[norm])
        if key in metrics:
            candidates.append(metrics[key])
        if norm in ('missing_rate_by_field', 'missing_rates', 'missing_rate_per_field'):
            candidates.append(metrics.get('missing_rate_by_field'))
            candidates.append(metrics.get('missing_rate'))
        elif norm in ('missing_rate', 'missing_fraction', 'overall_missing_rate'):
            candidates.append(metrics.get('missing_rate'))
        if _spec_accepts_string(spec):
            path_val = None
            if norm in aliases:
                path_val = artifacts.get(aliases[norm], aliases[norm])
            elif norm.endswith('_path') or norm.endswith('_file'):
                if norm.startswith('cleaned'):
                    path_val = artifacts.get('cleaned_table.csv')
                elif norm.startswith('audit'):
                    path_val = artifacts.get('audit_rows.csv')
                elif norm.startswith('report') or 'quality' in norm:
                    path_val = artifacts.get('quality_report.md')
                elif norm.startswith('rule'):
                    path_val = artifacts.get('rules_applied.json')
                elif norm.startswith('manifest'):
                    path_val = artifacts.get('input_manifest.json')
                elif norm.startswith('run_log'):
                    path_val = artifacts.get('run_log.json')
                elif norm.startswith('self_check'):
                    path_val = artifacts.get('self_check.json', 'self_check.json')
            if path_val is not None:
                candidates.append(path_val)
        if norm in synonym_map and synonym_map[norm] in metrics:
            candidates.append(metrics[synonym_map[norm]])
        chosen = None
        chosen_ok = False
        first_err = None
        first_val = None
        for cand in candidates:
            if first_val is None and cand is not None:
                first_val = cand
            ok, coerced, err = L.coerce_contract_value(cand, spec)
            if ok:
                chosen, chosen_ok = coerced, True
                break
            if first_err is None:
                first_err = err
        if chosen_ok:
            result[key] = chosen
        elif candidates:
            unresolved.append('output_contract field %s type mismatch: %s' % (key, first_err))
            result[key] = first_val
        else:
            unresolved.append('output_contract field unresolved by auto-plan: %s' % key)
            result[key] = None
    return result


def write_report(path, case_id, status, table_meta, cleaned, audit, field_rules, plan, metrics, unresolved, files):
    lines = []
    lines.append('# Quality Report — %s' % case_id)
    lines.append('')
    lines.append('- Status: **%s**' % status)
    lines.append('- Generated by: research-data-cleaning skill (rule-driven, evidence-first)')
    lines.append('')
    lines.append('## 1. Input sources and storage faults')
    lines.append('')
    lines.append('| Source | SHA-256 (prefix) | Bytes | Encoding | Delimiter | Date system | Raw rows | Cleaned rows |')
    lines.append('|---|---|---|---|---|---|---|---|')
    for meta in table_meta:
        lines.append('| %s | %s | %s | %s | %s | %s | %s | %s |' % (
            meta.get('name'), str(meta.get('sha256', ''))[:12], meta.get('bytes', ''),
            meta.get('encoding', ''), meta.get('delimiter', ''), meta.get('date_system', ''),
            meta.get('raw_row_count', ''), meta.get('cleaned_row_count', '')))
    lines.append('')
    if table_meta:
        faults = []
        for meta in table_meta:
            for w in meta.get('warnings', []):
                faults.append('%s: %s' % (meta.get('name'), w))
            for m in meta.get('header_mapping', []):
                if m.get('renamed') != m.get('original'):
                    faults.append('%s: header %r renamed to %r' % (meta.get('name'), m.get('original'), m.get('renamed')))
            if meta.get('width_issues'):
                faults.append('%s: %d rows with width mismatch (values preserved)' % (meta.get('name'), len(meta['width_issues'])))
        lines.append('Storage/format findings: ' + ('; '.join(faults) if faults else 'none detected'))
    lines.append('')
    lines.append('## 2. Field-level rules')
    lines.append('')
    lines.append('| Field | Type | Source unit | Target unit | Missing tokens | QC bounds | Rounding |')
    lines.append('|---|---|---|---|---|---|---|')
    for h in cleaned['headers']:
        r = field_rules.get(h, {})
        lines.append('| %s | %s | %s | %s | %s | %s | %s |' % (
            h, r.get('type', ''), r.get('unit', ''), r.get('target_unit', ''),
            ', '.join(r.get('missing_tokens', []) or []) or '(default)',
            ('[%s, %s]%s' % (r.get('qc_min', '-inf'), r.get('qc_max', 'inf'), '' if r.get('qc_inclusive', True) else ' open')) if (r.get('qc_min') is not None or r.get('qc_max') is not None) else '',
            ('%s %s' % (r.get('rounding_digits'), r.get('rounding_mode', ''))) if r.get('rounding_digits') is not None else ''))
    lines.append('')
    lines.append('## 3. Field-level issue list')
    lines.append('')
    lines.append('| Field | Missing | Missing rate (cleaned rows) | Invalid parse | QC failed | Converted | Censored (ND/<LOD) | Not applicable | Valid |')
    lines.append('|---|---|---|---|---|---|---|---|---|')
    total_rows = max(len(cleaned['rows']), 1)
    for h in cleaned['headers']:
        s = cleaned['field_stats'][h]
        lines.append('| %s | %d | %.3f | %d | %d | %d | %d | %d | %d |' % (
            h, s['missing'], s['missing'] / total_rows, s['invalid'], s['qc_failed'], s['converted'], s['censored'], s.get('not_applicable', 0), s['valid']))
    lines.append('')
    lines.append('## 4. Duplicate groups')
    lines.append('')
    ds = cleaned['duplicate_summary']
    lines.append('- Key: `%s`' % (ds.get('key') or []))
    lines.append('- Groups: %d; rows removed: %d; unresolved precedence ties: %d; empty-key rows not matched: %d' % (
        ds.get('groups', 0), ds.get('removed', 0), ds.get('ties', 0), ds.get('empty_keys', 0)))
    lines.append('')
    lines.append('## 5. Audit summary (actions recorded)')
    lines.append('')
    actions = {}
    for rec in audit:
        actions[rec['action']] = actions.get(rec['action'], 0) + 1
    if actions:
        lines.append('| Action | Count |')
        lines.append('|---|---|')
        for k in sorted(actions):
            lines.append('| %s | %d |' % (k, actions[k]))
    else:
        lines.append('No cell transformations recorded.')
    lines.append('')
    lines.append('## 6. Reconciliation (recomputed from output files)')
    lines.append('')
    lines.append('- Cleaned rows (file): %d' % metrics['row_count'])
    lines.append('- Audit records (file): %d' % metrics['audit_row_count'])
    lines.append('- Valid rows: %d; invalid rows (parse/QC): %d' % (metrics['valid_count'], metrics['invalid_count']))
    lines.append('- Missing cells: %d; invalid parse cells: %d; QC-failed cells: %d; unit conversions: %d' % (
        metrics['missing_count'], metrics['invalid_value_count'], metrics['qc_failed_count'], metrics['conversion_count']))
    lines.append('- Duplicate groups: %d; duplicates removed: %d' % (metrics['duplicate_group_count'], metrics['duplicate_rows_removed']))
    lines.append('')
    lines.append('## 7. Uncertainty and unresolved items')
    lines.append('')
    if unresolved:
        for item in unresolved:
            lines.append('- %s' % item)
    else:
        lines.append('- None reported by the automatic pipeline; review the audit table for case-specific decisions.')
    lines.append('')
    lines.append('## 8. Output files and reproduction')
    lines.append('')
    for name in sorted(files):
        lines.append('- `%s`' % name)
    lines.append('')
    lines.append('Reproduce: `python3 scripts/run_cleaning.py --input /input --work /app/work --output /app/output`')
    lines.append('')
    lines.append('No source measurement was imputed, capped, or replaced without an explicit rule and an audit record.')
    L.write_text(path, '\n'.join(lines) + '\n')


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------
def discover_materials(case, input_dir):
    input_dir = Path(input_dir)
    materials = case.get('materials') if isinstance(case, dict) else None
    paths = []
    if isinstance(materials, list):
        for m in materials:
            if isinstance(m, str):
                p = input_dir / m
            elif isinstance(m, dict):
                p = input_dir / (m.get('path') or m.get('file') or m.get('name') or '')
            else:
                continue
            if p.exists() and p.is_file():
                paths.append(p)
    if not paths:
        for p in sorted(input_dir.rglob('*')):
            if not p.is_file():
                continue
            if p.name in ('case.json', 'task.md') or p.suffix.lower() not in ('.csv', '.tsv', '.txt', '.xlsx', '.xls'):
                continue
            if re.search(r'dictionary|dict|work.?order|rules|readme|说明', p.name, re.I):
                continue
            paths.append(p)
    return paths


def main(argv=None):
    ap = argparse.ArgumentParser(description='Rule-driven scientific data cleaning')
    ap.add_argument('--input', default='/input')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--output', default='/app/output')
    ap.add_argument('--plan', default=None)
    args = ap.parse_args(argv)
    input_dir = Path(args.input)
    work_dir = Path(args.work)
    output_dir = Path(args.output)
    for d in (work_dir, work_dir / 'raw_snapshot', work_dir / 'rules', work_dir / 'logs', work_dir / 'evidence', work_dir / 'run', output_dir):
        d.mkdir(parents=True, exist_ok=True)
    run_started = _dt.datetime.utcnow().replace(microsecond=0).isoformat() + 'Z'
    unresolved = []
    handled_faults = []
    change_log = []
    artifacts = {}
    case = {}
    case_meta = {}
    task_text = ''
    # 1. Read case.json
    case_path = input_dir / 'case.json'
    if not case_path.exists():
        candidates = sorted(input_dir.glob('*case*.json'))
        if candidates:
            case_path = candidates[0]
    if case_path.exists():
        try:
            case, case_meta = L.load_json_file(case_path)
        except Exception as exc:
            unresolved.append('case.json unreadable: %s' % exc)
    else:
        unresolved.append('case.json not found in input')
    case_id = str(case.get('case_id', '')) if isinstance(case, dict) else ''
    if not case_id or case_id.startswith('EXAMPLE-') or case_id in ('runtime-assigned', 'case_id'):
        unresolved.append('case_id missing or placeholder: %r' % (case_id,))
        case_id = case_id or 'unknown-case'
    # 2. Read task text and snapshot inputs
    task_file = case.get('task_file', 'task.md') if isinstance(case, dict) else 'task.md'
    task_path = input_dir / task_file
    if not task_path.exists():
        for p in sorted(input_dir.glob('*.md')):
            if p.name.lower() != 'readme.md':
                task_path = p
                break
    if task_path.exists():
        task_text, task_meta = L.decode_bytes(task_path.read_bytes())
    else:
        unresolved.append('task description not found')
    snapshot_manifest = []
    for p in sorted(input_dir.rglob('*')):
        if not p.is_file():
            continue
        rel = p.relative_to(input_dir).as_posix()
        target = work_dir / 'raw_snapshot' / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.copy2(p, target)
        snapshot_manifest.append({'path': rel, 'bytes': p.stat().st_size, 'sha256': L.sha256_file(p)})
    input_manifest = {
        'input_dir': str(input_dir), 'case_file': str(case_path), 'case_meta': case_meta,
        'files': snapshot_manifest, 'task_file': str(task_path),
        'generated_at': run_started,
    }
    L.write_json(work_dir / 'evidence' / 'input_manifest.json', input_manifest)
    # 3. Dictionary discovery
    dictionary = {}
    dict_sources = []
    if isinstance(case, dict):
        if isinstance(case.get('data_dictionary'), (dict, list)):
            dictionary.update(_extract_fields_from_dictionary(case['data_dictionary']))
            dict_sources.append({'source': 'case.json:data_dictionary'})
        if isinstance(case.get('dictionary'), (dict, list)):
            dictionary.update(_extract_fields_from_dictionary(case['dictionary']))
            dict_sources.append({'source': 'case.json:dictionary'})
    for p in sorted(input_dir.rglob('*')):
        if not p.is_file() or p == case_path or p == task_path:
            continue
        if re.search(r'dictionary|data_dict|field.?meta|schema|字段|字典', p.name, re.I) and p.suffix.lower() in ('.json', '.csv', '.tsv', '.yaml', '.yml', '.md', '.txt'):
            try:
                obj, meta = _parse_dictionary_file(p)
                if isinstance(obj, dict) and 'raw_text' in obj:
                    unresolved.append('free-text dictionary file %s needs manual reading; not auto-parsed' % p.name)
                else:
                    fields = _extract_fields_from_dictionary(obj)
                    if fields:
                        for k, v in fields.items():
                            dictionary.setdefault(k, v)
                        dict_sources.append({'source': str(p.relative_to(input_dir)), 'encoding': meta.get('encoding')})
            except Exception as exc:
                unresolved.append('dictionary %s unreadable: %s' % (p.name, exc))
    # 4. Read material tables
    material_paths = discover_materials(case, input_dir)
    tables = {}
    table_meta = []
    file_meta = []
    for p in material_paths:
        try:
            sheets, meta = L.read_table(p)
        except Exception as exc:
            unresolved.append('material %s unreadable: %s' % (p.name, exc))
            file_meta.append({'name': p.name, 'error': str(exc)})
            continue
        file_meta.append({'name': p.name, 'sha256': L.sha256_file(p), 'bytes': p.stat().st_size, 'reader': meta.get('reader'),
                          'encoding': meta.get('encoding'), 'delimiter': meta.get('delimiter'), 'date_system': meta.get('date_system')})
        for s in sheets:
            key = p.name if len(sheets) == 1 else '%s::%s' % (p.name, s['name'])
            safe = re.sub(r'[^A-Za-z0-9_.-]+', '_', key)
            s['file_name'] = p.name
            s['sheet'] = s.get('name', '') if p.suffix.lower() in ('.xlsx', '.xlsm', '.xls') else ''
            s = _realign_header_row(s, dictionary)
            s = _align_headers_to_dictionary(s, dictionary)
            _detect_units_row(s)
            if not s.get('rows'):
                note = '%s%s: source table has zero data rows (headers only)' % (
                    p.name, (' [' + s['sheet'] + ']') if s['sheet'] else '')
                if note not in handled_faults:
                    handled_faults.append(note)
            for w in s.get('warnings', []):
                note = '%s%s: %s' % (p.name, (' [' + s['sheet'] + ']') if s['sheet'] else '', w)
                if note not in handled_faults:
                    handled_faults.append(note)
            if s.get('parse_error'):
                note = '%s: recovered malformed CSV/quote: %s' % (p.name, s['parse_error'])
                if note not in handled_faults:
                    handled_faults.append(note)
                unresolved.append('%s: malformed CSV quote required recovery; rows after the quote boundary may be merged (%s)' % (p.name, s['parse_error']))
            for wm in s.get('width_issues', []):
                note = '%s%s: row %s width mismatch (expected %s, got %s); values preserved' % (
                    p.name, (' [' + s['sheet'] + ']') if s['sheet'] else '',
                    wm.get('source_row'), wm.get('expected_width'), wm.get('actual_width'))
                if note not in handled_faults:
                    handled_faults.append(note)
            for hm in s.get('header_mapping', []):
                if hm.get('renamed') != hm.get('original'):
                    note = '%s%s: header %r stored as %r' % (
                        p.name, (' [' + s['sheet'] + ']') if s['sheet'] else '', hm.get('original'), hm.get('renamed'))
                    if note not in handled_faults:
                        handled_faults.append(note)
            tables[safe] = s
    if not tables:
        unresolved.append('no readable tabular material found')
    # 5. Build plan
    plan = build_plan(case if isinstance(case, dict) else {}, input_dir, tables, dictionary, task_text)
    if args.plan:
        try:
            user_plan, _ = L.load_json_file(args.plan)
            if isinstance(user_plan, dict):
                for k, v in user_plan.get('fields', {}).items():
                    plan['fields'].setdefault(k, {}).update(v)
                for k in ('duplicate', 'rounding', 'date_system', 'output_files'):
                    if k in user_plan:
                        plan[k] = user_plan[k]
                change_log.append('applied user plan: %s' % args.plan)
        except Exception as exc:
            unresolved.append('plan %s unreadable: %s' % (args.plan, exc))
    L.write_json(work_dir / 'rules' / 'plan.json', plan)
    # 6. Clean each table
    results = {}
    all_audit = []
    all_metrics = {}
    raw_rows_total = 0
    for tkey, table in tables.items():
        raw_count = len(table['rows'])
        raw_rows_total += raw_count
        res = clean_table(table, plan['fields'], plan, tkey)
        results[tkey] = (table, res)
        all_audit.extend(res['audit'])
        meta = {
            'name': tkey, 'sheet': table.get('sheet', ''), 'sha256': table.get('sha256'),
            'bytes': table.get('bytes'), 'encoding': table.get('encoding'), 'delimiter': table.get('delimiter'),
            'date_system': table.get('date_system', '1900'), 'raw_row_count': raw_count,
            'cleaned_row_count': len(res['rows']), 'warnings': table.get('warnings', []),
            'width_issues': table.get('width_issues', []), 'header_mapping': table.get('header_mapping', []),
        }
        table_meta.append(meta)
    # Aggregate metrics (primary table + totals)
    primary_key = next(iter(results), None)
    if primary_key:
        table, res = results[primary_key]
        meta = next(m for m in table_meta if m['name'] == primary_key)
        metrics = compute_metrics(res, all_audit, res['rules'], meta)
        # If multiple tables, record per-table metrics as extra keys.
        if len(results) > 1:
            for tkey, (tbl, r) in results.items():
                m2 = compute_metrics(r, r['audit'], r['rules'], next(m for m in table_meta if m['name'] == tkey))
                metrics['table_%s' % _norm_key(tkey)] = {k: L.jsonable(v) for k, v in m2.items() if not isinstance(v, (dict, list))}
    else:
        res = {'headers': [], 'rows': [], 'audit': [], 'field_stats': {}, 'rules': {}, 'duplicate_summary': {'key': [], 'groups': 0, 'removed': 0, 'ties': 0, 'empty_keys': 0}}
        metrics = {'row_count': 0, 'cleaned_row_count': 0, 'n_rows_clean': 0, 'raw_row_count': raw_rows_total,
                   'audit_row_count': 0, 'valid_count': 0, 'invalid_count': 0, 'missing_count': 0,
                   'invalid_value_count': 0, 'qc_failed_count': 0, 'conversion_count': 0,
                   'duplicate_group_count': 0, 'duplicate_rows_removed': 0}
    # 7. Write artifacts
    out_names = plan.get('output_files') or {}
    cleaned_name = out_names.get('cleaned', 'cleaned_table.csv')
    audit_name = out_names.get('audit', 'audit_rows.csv')
    report_name = out_names.get('report', 'quality_report.md')
    rules_name = out_names.get('rules', 'rules_applied.json')
    # cleaned table (cleaned values in original columns). Always also write the
    # canonical filenames so the contract/self-check can rely on stable names
    # even when task.md asks for a custom filename.
    cleaned_headers = res['headers'] if primary_key else []
    cleaned_rows = [[row.get(h, '') for h in cleaned_headers] for row in res['rows']]
    L.write_csv_strict(output_dir / cleaned_name, cleaned_headers, cleaned_rows)
    artifacts[cleaned_name] = str(output_dir / cleaned_name)
    if cleaned_name != 'cleaned_table.csv':
        shutil.copyfile(output_dir / cleaned_name, output_dir / 'cleaned_table.csv')
    artifacts['cleaned_table.csv'] = str(output_dir / 'cleaned_table.csv')
    # cleaned table with provenance/flags
    flag_headers = ['_source_row', '_row_status', '_flags', '_duplicate_group', '_duplicate_role'] + cleaned_headers
    flag_rows = [[row.get(h, '') for h in flag_headers] for row in res['rows']]
    L.write_csv_strict(output_dir / 'cleaned_table_with_flags.csv', flag_headers, flag_rows)
    artifacts['cleaned_table_with_flags.csv'] = str(output_dir / 'cleaned_table_with_flags.csv')
    # per-table cleaned files when multiple tables
    if len(results) > 1:
        for tkey, (tbl, r) in results.items():
            safe = re.sub(r'[^A-Za-z0-9_.-]+', '_', tkey)
            L.write_csv_strict(output_dir / ('cleaned_%s.csv' % safe), r['headers'], [[row.get(h, '') for h in r['headers']] for row in r['rows']])
    # audit table
    audit_headers = ['source_file', 'source_sheet', 'source_row', 'source_column', 'raw_value', 'cleaned_value', 'rule_id', 'action', 'reason']
    audit_extra_keys = []
    for rec in all_audit:
        for k in rec:
            if k not in audit_headers and k not in audit_extra_keys:
                audit_extra_keys.append(k)
    audit_headers += audit_extra_keys
    L.write_csv_strict(output_dir / audit_name, audit_headers, [[rec.get(h, '') for h in audit_headers] for rec in all_audit])
    artifacts[audit_name] = str(output_dir / audit_name)
    if audit_name != 'audit_rows.csv':
        shutil.copyfile(output_dir / audit_name, output_dir / 'audit_rows.csv')
    artifacts['audit_rows.csv'] = str(output_dir / 'audit_rows.csv')
    # rules_applied.json
    rule_records = []
    for h in res['headers']:
        r = res['rules'].get(h, {})
        rule_records.append({
            'rule_id': 'F:%s' % h, 'scope': 'field', 'field': h,
            'type': r.get('type'), 'source_unit': r.get('unit'), 'target_unit': r.get('target_unit'),
            'missing_tokens': r.get('missing_tokens', []), 'qc_min': r.get('qc_min'), 'qc_max': r.get('qc_max'),
            'qc_inclusive': r.get('qc_inclusive', True), 'rounding_digits': r.get('rounding_digits'),
            'rounding_mode': r.get('rounding_mode'), 'date_system': r.get('date_system'),
            'evidence': r.get('conversion_evidence') or r.get('qc_evidence') or r.get('rounding_evidence') or 'data dictionary / inferred from values',
        })
    if plan.get('duplicate'):
        rule_records.append({'rule_id': 'D:duplicate', 'scope': 'row', 'key': plan['duplicate'].get('key'),
                             'precedence': plan['duplicate'].get('precedence'), 'tie_policy': plan['duplicate'].get('tie_policy', 'keep_both'),
                             'evidence': plan['duplicate'].get('evidence')})
    rules_doc = {
        'schema_version': '1.0', 'case_id': case_id, 'generated_at': run_started,
        'field_rules': [r for r in rule_records if r['scope'] == 'field'],
        'row_rules': [r for r in rule_records if r['scope'] == 'row'],
        'missing_tokens_global': plan.get('rules', {}).get('missing_tokens', []),
        'unit_conversions': plan.get('rules', {}).get('unit_conversions', []),
        'qc_bounds': plan.get('rules', {}).get('qc_bounds', []),
        'duplicate_rule': plan.get('duplicate'),
        'rounding': plan.get('rounding'),
        'unresolved': unresolved,
    }
    L.write_json(output_dir / rules_name, rules_doc)
    artifacts[rules_name] = str(output_dir / rules_name)
    if rules_name != 'rules_applied.json':
        shutil.copyfile(output_dir / rules_name, output_dir / 'rules_applied.json')
    artifacts['rules_applied.json'] = str(output_dir / 'rules_applied.json')
    # manifest / run log
    output_manifest = L.manifest_files(output_dir, exclude_names={'__pycache__'})
    manifest = {
        'case_id': case_id, 'generated_at': run_started,
        'input_files': snapshot_manifest, 'output_files': output_manifest,
        'case_meta': case_meta, 'task_meta': task_meta if task_path.exists() else None,
        'dictionary_sources': dict_sources,
    }
    L.write_json(output_dir / 'input_manifest.json', manifest)
    artifacts['input_manifest.json'] = str(output_dir / 'input_manifest.json')
    L.write_json(work_dir / 'evidence' / 'input_manifest.json', manifest)
    # 8. Fill contract and result.json. Pre-register the paths of artifacts that
    # are written after result.json (report/run_log/self_check) so path fields
    # in the contract resolve to real delivered filenames.
    for planned in (report_name, 'quality_report.md', 'run_log.json'):
        artifacts.setdefault(planned, str(output_dir / planned))
    metrics['rules_applied'] = rule_records
    metrics['rule_ids'] = [r['rule_id'] for r in rule_records]
    metrics['output_files'] = sorted(set(Path(v).name for v in artifacts.values()))
    metrics['uncertainty'] = list(unresolved)
    contract = L.extract_contract_fields(case if isinstance(case, dict) else {})
    contract_values = fill_contract(contract, metrics, {k: Path(v).name for k, v in artifacts.items()}, case_id, unresolved)
    status = 'success' if (not unresolved and primary_key is not None) else ('partial' if primary_key is not None else 'failed')
    base_change_log = change_log + [
        'read case.json, task.md, dictionaries and materials; snapshotted inputs with SHA-256',
        'applied field-level missing/format/unit/QC rules; retained raw values in audit table',
        'wrote cleaned table, audit table, rules_applied.json, quality_report.md and this result',
    ]
    for ck in list(contract_values):
        cn = _norm_key(ck)
        if cn == 'status':
            contract_values[ck] = status
        elif cn in ('uncertainty', 'unresolved'):
            contract_values[ck] = unresolved
        elif cn in ('change_log', 'changes'):
            contract_values[ck] = base_change_log
    result = {
        'case_id': case_id,
        'status': status,
        'sources': [{'file': m.get('name'), 'sha256': m.get('sha256'), 'bytes': m.get('bytes'), 'encoding': m.get('encoding'), 'delimiter': m.get('delimiter')} for m in file_meta],
        'uncertainty': unresolved,
        'handled_faults': handled_faults,
        'change_log': base_change_log,
        'summary': {k: L.jsonable(metrics.get(k)) for k in ('row_count', 'raw_row_count', 'audit_row_count', 'valid_count', 'invalid_count', 'missing_count', 'invalid_value_count', 'qc_failed_count', 'conversion_count', 'duplicate_group_count', 'duplicate_rows_removed')},
        'outputs': {name: Path(path).name for name, path in artifacts.items()},
        'contract_fields': {k: v for k, v in contract_values.items()},
    }
    # Always expose the core reconciliation counts at top level as well; the
    # contract values below take precedence if a key appears in both places.
    for common_key in ('row_count', 'cleaned_row_count', 'raw_row_count', 'audit_row_count',
                       'valid_count', 'invalid_count', 'missing_count', 'invalid_value_count',
                       'qc_failed_count', 'conversion_count', 'duplicate_group_count',
                       'duplicate_rows_removed'):
        if common_key in metrics and common_key not in result:
            result[common_key] = L.jsonable(metrics[common_key])
    result.update(contract_values)
    L.write_json(output_dir / 'result.json', result)
    artifacts['result.json'] = str(output_dir / 'result.json')
    # report
    write_report(output_dir / report_name, case_id, status, table_meta, res, all_audit, res['rules'], plan, metrics, unresolved, list(artifacts.keys()) + [report_name])
    artifacts[report_name] = str(output_dir / report_name)
    if report_name != 'quality_report.md':
        shutil.copyfile(output_dir / report_name, output_dir / 'quality_report.md')
    artifacts['quality_report.md'] = str(output_dir / 'quality_report.md')
    # run log
    run_log = {
        'started_at': run_started, 'finished_at': _dt.datetime.utcnow().replace(microsecond=0).isoformat() + 'Z',
        'command': ' '.join(sys.argv), 'python': sys.version.split()[0],
        'tables': table_meta, 'field_count': len(res['headers']), 'audit_count': len(all_audit),
        'outputs': L.manifest_files(output_dir, exclude_names={'__pycache__'}),
        'status': status, 'unresolved': unresolved,
    }
    L.write_json(output_dir / 'run_log.json', run_log)
    L.write_json(work_dir / 'logs' / 'run_log.json', run_log)
    print(json.dumps({'ok': status != 'failed', 'status': status, 'case_id': case_id,
                      'outputs': sorted(artifacts.keys()), 'unresolved': unresolved}, ensure_ascii=False))
    return 0 if status != 'failed' else 1


if __name__ == '__main__':
    sys.exit(main())
