#!/usr/bin/env python3
import argparse
import csv
import hashlib
import json
import re
import struct
import zlib
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


def now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


_SUFFIXES = [
    r'[\s_\-]*(?:copy|副本|拷贝|复件)(?:\s*\(\d+\))?$',
    r'[\s_\-]*(?:final|draft|定稿|终稿|revised|修订|updated|更新)(?:\s*\(\d+\))?$',
    r'[\s_\-]*\(\d+\)$',
    r'[\s_\-]*v(?:er(?:sion)?)?\s*\d+(?:[._]\d+)*$',
    r'[\s_\-]+\d+$',
]


def stem_key(relative_path):
    stem = PurePosixPath(relative_path).stem
    changed = True
    while changed:
        changed = False
        for pattern in _SUFFIXES:
            updated = re.sub(pattern, '', stem, flags=re.IGNORECASE).strip()
            if updated and updated != stem:
                stem = updated
                changed = True
    return stem.lower()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def write_jsonl(path, rows):
    path.write_text(''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n' for row in rows), encoding='utf-8')


def read_sidecar_metadata(root):
    values = {}
    provenance = {}
    for path in sorted(root.rglob('*.csv')):
        try:
            with path.open(encoding='utf-8-sig', newline='') as stream:
                for record in csv.DictReader(stream):
                    source = (record.get('source_path') or record.get('path') or record.get('file') or '').strip()
                    if not source:
                        continue
                    fields = {key: value.strip() for key, value in record.items()
                              if key not in {'source_path', 'path', 'file'} and value and value.strip()}
                    values.setdefault(source, {}).update(fields)
                    provenance[source] = f"{path.relative_to(root)}:source_path={source}"
        except (OSError, UnicodeError, csv.Error):
            continue
    return values, provenance


def read_administrative_notes(root, rows):
    by_path = {row['source_path']: row for row in rows}
    notes = []
    for row in rows:
        if row.get('extension') not in {'.txt', '.md'} or not row.get('sha256'):
            continue
        try:
            lines = (root / row['source_path']).read_text(encoding='utf-8-sig').splitlines()
        except (OSError, UnicodeError):
            continue
        for line_number, text in enumerate(lines, 1):
            match = re.search(r'([^\s]+\.[\w]+)\s+supersedes\s+([^\s]+\.[\w]+)', text, re.IGNORECASE)
            if not match:
                continue
            successor, predecessor = match.group(1), match.group(2)
            successor_row = by_path.get(successor) or next((item for item in rows if item['source_path'].endswith('/' + successor)), None)
            predecessor_row = by_path.get(predecessor) or next((item for item in rows if item['source_path'].endswith('/' + predecessor)), None)
            notes.append({'source_path': row['source_path'], 'line': line_number, 'quote': text.strip(),
                          'predecessor_source_path': predecessor_row['source_path'] if predecessor_row else predecessor,
                          'successor_source_path': successor_row['source_path'] if successor_row else successor,
                          'resolved': bool(predecessor_row and successor_row),
                          'scientific_priority_asserted': False})
    return notes


def write_pdf(path, lines):
    def escape(text):
        return text.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    commands = ['BT', '/F1 11 Tf', '50 790 Td', '14 TL']
    commands.extend(f'({escape(line)}) Tj T*' for line in lines[:52])
    commands.append('ET')
    stream = ('\n'.join(commands)).encode('latin-1', 'replace')
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
        b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    ]
    data = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f'{number} 0 obj\n'.encode() + obj + b'\nendobj\n')
    xref = len(data)
    data.extend(f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode())
    for offset in offsets[1:]:
        data.extend(f'{offset:010d} 00000 n \n'.encode())
    data.extend(f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    path.write_bytes(data)


def write_png(path, lines, width=1000, height=700):
    font = {
        'A': [126, 17, 17, 17, 126], 'B': [127, 73, 73, 73, 54], 'C': [62, 65, 65, 65, 34],
        'D': [127, 65, 65, 34, 28], 'E': [127, 73, 73, 73, 65], 'F': [127, 9, 9, 9, 1],
        'G': [62, 65, 73, 73, 122], 'H': [127, 8, 8, 8, 127], 'I': [0, 65, 127, 65, 0],
        'J': [32, 64, 65, 63, 1], 'K': [127, 8, 20, 34, 65], 'L': [127, 64, 64, 64, 64],
        'M': [127, 2, 12, 2, 127], 'N': [127, 4, 8, 16, 127], 'O': [62, 65, 65, 65, 62],
        'P': [127, 9, 9, 9, 6], 'Q': [62, 65, 81, 33, 94], 'R': [127, 9, 25, 41, 70],
        'S': [70, 73, 73, 73, 49], 'T': [1, 1, 127, 1, 1], 'U': [63, 64, 64, 64, 63],
        'V': [31, 32, 64, 32, 31], 'W': [63, 64, 56, 64, 63], 'X': [99, 20, 8, 20, 99],
        'Y': [7, 8, 112, 8, 7], 'Z': [97, 81, 73, 69, 67],
        '0': [62, 81, 73, 69, 62], '1': [0, 66, 127, 64, 0], '2': [66, 97, 81, 73, 70],
        '3': [33, 65, 69, 75, 49], '4': [24, 20, 18, 127, 16], '5': [39, 69, 69, 69, 57],
        '6': [60, 74, 73, 73, 48], '7': [1, 113, 9, 5, 3], '8': [54, 73, 73, 73, 54],
        '9': [6, 73, 73, 41, 30], '-': [8, 8, 8, 8, 8], '_': [64, 64, 64, 64, 64],
        '.': [0, 96, 96, 0, 0], ':': [0, 54, 54, 0, 0], '/': [32, 16, 8, 4, 2],
        '(': [0, 28, 34, 65, 0], ')': [0, 65, 34, 28, 0], ' ': [0, 0, 0, 0, 0],
        '?': [2, 1, 81, 9, 6],
    }
    pixels = bytearray([255]) * (width * height * 3)
    for x in range(width):
        offset = x * 3
        pixels[offset:offset + 3] = bytes((235, 240, 248))
    for line_number, text in enumerate(lines[:32]):
        baseline = 12 + line_number * 20
        for char_number, char in enumerate(str(text).upper()[:78]):
            glyph = font.get(char, font['?'])
            for column, bits in enumerate(glyph):
                for row in range(7):
                    if not bits & (1 << row):
                        continue
                    for dy in range(2):
                        for dx in range(2):
                            x, y = 10 + char_number * 12 + column * 2 + dx, baseline + row * 2 + dy
                            if x < width and y < height:
                                offset = (y * width + x) * 3
                                pixels[offset:offset + 3] = bytes((20, 35, 55))
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        start = y * width * 3
        rows.extend(pixels[start:start + width * 3])
    def chunk(kind, payload):
        return struct.pack('>I', len(payload)) + kind + payload + struct.pack('>I', zlib.crc32(kind + payload) & 0xffffffff)
    header = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(bytes(rows), 9)) + chunk(b'IEND', b''))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    root = Path(args.input).resolve()
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    case_path = root / 'case.json'
    case_errors = []
    try:
        case = json.loads(case_path.read_text(encoding='utf-8'))
        if not isinstance(case, dict):
            raise ValueError('case.json root is not an object')
    except Exception as error:
        case = {}
        case_errors.append(str(error))
    case_id = case.get('case_id') or case.get('id') or 'runtime-case'
    contract = case.get('output_contract') if isinstance(case.get('output_contract'), dict) else {}
    if not contract:
        case_errors.append('output_contract is missing or is not an object')

    rows, operations = [], []
    for path in sorted(root.rglob('*')):
        if path == case_path:
            continue
        relative = str(path.relative_to(root))
        if path.is_symlink() and not path.exists():
            operations.append({'at': now(), 'operation': 'skip', 'source_path': relative, 'status': 'skipped', 'reason': 'broken_symlink'})
            continue
        if not path.is_file():
            continue
        base = {
            'row_id': hashlib.sha256(relative.encode()).hexdigest()[:16],
            'source_path': relative,
            'stem_key': stem_key(relative),
            'metadata_provenance': {'path': 'observed', 'extension': 'observed'},
        }
        try:
            stat_result = path.stat()
            digest = sha256(path)
            if path.stat().st_size != stat_result.st_size or sha256(path) != digest:
                raise OSError('file changed while being hashed')
            row = {**base, 'size_bytes': stat_result.st_size,
                   'mtime_utc': datetime.fromtimestamp(stat_result.st_mtime, timezone.utc).isoformat().replace('+00:00', 'Z'),
                   'sha256': digest, 'extension': path.suffix.lower() or None,
                   'readable': True, 'permission': 'readable', 'status': 'indexed'}
            operations.append({'at': now(), 'operation': 'hash_and_verify', 'source_path': relative, 'sha256': digest, 'status': 'completed'})
        except Exception as error:
            row = {**base, 'size_bytes': None, 'mtime_utc': None, 'sha256': None,
                   'extension': path.suffix.lower() or None, 'readable': False,
                   'permission': 'unreadable', 'status': 'failed', 'error': str(error)}
            operations.append({'at': now(), 'operation': 'read', 'source_path': relative, 'status': 'failed', 'error': str(error)})
        rows.append(row)
    rows.sort(key=lambda row: row['source_path'])

    sidecar, sidecar_sources = read_sidecar_metadata(root)
    for row in rows:
        metadata = sidecar.get(row['source_path'], {})
        row['metadata'] = {key: metadata.get(key) for key in ('project', 'year', 'instrument', 'author', 'source', 'retention')}
        row['metadata'] = {key: value for key, value in row['metadata'].items() if key in metadata or key in {'project', 'year', 'instrument'}}
        for key in row['metadata']:
            row['metadata_provenance'][key] = sidecar_sources[row['source_path']] if key in metadata else 'missing'

    by_digest, by_stem = {}, {}
    for row in rows:
        if row.get('sha256'):
            by_digest.setdefault(row['sha256'], []).append(row)
            by_stem.setdefault(row['stem_key'], []).append(row)
    versions = []
    for digest, members in by_digest.items():
        if len(members) > 1:
            versions.append({'relation': 'exact_duplicate', 'sha256': digest,
                             'members': sorted(row['row_id'] for row in members),
                             'source_paths': sorted(row['source_path'] for row in members),
                             'confidence': 'content_exact', 'uncertainty': None})
    administrative_notes = read_administrative_notes(root, rows)
    by_path = {row['source_path']: row for row in rows}
    explicit_pairs = set()
    for note in administrative_notes:
        if not note['resolved']:
            continue
        predecessor, successor = by_path[note['predecessor_source_path']], by_path[note['successor_source_path']]
        explicit_pairs.add((predecessor['row_id'], successor['row_id']))
        versions.append({'relation': 'version_of', 'stem': successor['stem_key'],
                         'predecessor': predecessor['row_id'], 'successor': successor['row_id'],
                         'predecessor_source_path': predecessor['source_path'], 'successor_source_path': successor['source_path'],
                         'predecessor_sha256': predecessor['sha256'], 'successor_sha256': successor['sha256'],
                         'basis': 'explicit_administrative_note', 'evidence': note,
                         'confidence': 'administrative_explicit',
                         'uncertainty': 'Administrative supersession only; scientific priority, authorship, and substantive equivalence are not asserted.'})
    for stem, members in by_stem.items():
        distinct = {row['sha256']: row for row in members}
        if len(distinct) < 2:
            continue
        ordered = sorted(distinct.values(), key=lambda row: (row['mtime_utc'] or '', row['source_path']))
        for predecessor, successor in zip(ordered, ordered[1:]):
            if (predecessor['row_id'], successor['row_id']) in explicit_pairs:
                continue
            versions.append({'relation': 'version_of', 'stem': stem,
                             'predecessor': predecessor['row_id'], 'successor': successor['row_id'],
                             'predecessor_source_path': predecessor['source_path'], 'successor_source_path': successor['source_path'],
                             'predecessor_sha256': predecessor['sha256'], 'successor_sha256': successor['sha256'],
                             'basis': 'mtime_and_explicit_stem_relation',
                             'confidence': 'uncertain' if predecessor['mtime_utc'] == successor['mtime_utc'] else 'heuristic_mtime',
                             'uncertainty': 'Administrative ordering only; mtime does not establish authorship or scientific precedence.'})
    versions.sort(key=lambda row: (row['relation'], row.get('stem', ''), row.get('sha256', '')))

    library_name = str(contract.get('library_root', 'library'))
    library_root = (out / library_name).resolve()
    if out not in library_root.parents:
        raise ValueError('library_root must be a direct relative output path')
    for row in rows:
        destination = out / library_name / row['source_path']
        destination.parent.mkdir(parents=True, exist_ok=True)
        library_relative = str(destination.relative_to(out))
        row['library_path'] = library_relative
        if not row.get('sha256'):
            operations.append({'at': now(), 'operation': 'ingest', 'source_path': row['source_path'],
                               'destination': library_relative, 'status': 'skipped', 'reason': 'source_unreadable'})
            continue
        try:
            source = root / row['source_path']
            if destination.exists():
                if sha256(destination) != row['sha256']:
                    raise FileExistsError('refusing to overwrite different existing content')
                action = 'verified_existing'
            else:
                with source.open('rb') as incoming, destination.open('xb') as outgoing:
                    for chunk in iter(lambda: incoming.read(1024 * 1024), b''):
                        outgoing.write(chunk)
                action = 'copied'
            stored_digest = sha256(destination)
            if stored_digest != row['sha256']:
                raise OSError('stored hash differs from source hash')
            row['stored_sha256'] = stored_digest
            operations.append({'at': now(), 'operation': 'ingest', 'action': action,
                               'source_path': row['source_path'], 'destination': library_relative,
                               'source_sha256': row['sha256'], 'stored_sha256': stored_digest, 'status': 'completed'})
        except Exception as error:
            row['library_path'] = None
            row['status'] = 'partial'
            row['ingest_error'] = str(error)
            operations.append({'at': now(), 'operation': 'ingest', 'source_path': row['source_path'],
                               'destination': library_relative, 'status': 'failed', 'error': str(error)})

    token_map = {}
    for row in rows:
        text = ' '.join([row['source_path'], row.get('sha256') or '', row['status']] + [str(value) for value in row['metadata'].values() if value])
        for token in set(re.findall(r'[\w.\-/]+', text.lower(), re.UNICODE)):
            token_map.setdefault(token, []).append(row['row_id'])
    index = {'case_id': case_id, 'tokens': token_map, 'documents': rows, 'administrative_notes': administrative_notes,
             'query_examples': ['exact path', 'sha256 digest', 'project/year/instrument', 'status'], 'generated_at': now()}
    manifest_name = str(contract.get('metadata_file', 'manifest.jsonl'))
    version_name = str(contract.get('version_file', 'versions.jsonl'))
    operations_name = str(contract.get('operations_file', 'operations.jsonl'))
    index_name = str(contract.get('index_file', 'search-index.json'))
    artifact_names = {manifest_name, version_name, operations_name, index_name,
                      'manifest.jsonl', 'versions.jsonl', 'operations.jsonl', 'search-index.json'}
    write_jsonl(out / manifest_name, rows)
    write_jsonl(out / version_name, versions)
    write_jsonl(out / operations_name, operations)
    write_json(out / index_name, index)
    for default, rows_for_default in [('manifest.jsonl', rows), ('versions.jsonl', versions), ('operations.jsonl', operations)]:
        write_jsonl(out / default, rows_for_default)
    write_json(out / 'search-index.json', index)

    answered_queries = []
    for query_file in sorted(root.rglob('queries.txt')):
        for query in query_file.read_text(encoding='utf-8-sig').splitlines():
            query = query.strip()
            if not query:
                continue
            source_row = next((row for row in rows if row['source_path'] in query), None)
            matches, evidence = [], []
            if 'alias' in query.lower() and source_row:
                duplicate = next((row for row in versions if source_row and row['relation'] == 'exact_duplicate'
                                  and source_row['row_id'] in row['members']), None)
                matches = duplicate['source_paths'] if duplicate else []
            elif 'metadata' in query.lower():
                wanted = re.findall(r'\b[A-Z][A-Za-z0-9_-]*\b', query)
                matches = [row['source_path'] for row in rows
                           if any(value in wanted for value in row['metadata'].values())]
            elif 'supersession' in query.lower() or 'version' in query.lower():
                evidence = [row for row in versions if row['relation'] == 'version_of']
                matches = sorted({note['source_path'] for note in administrative_notes})
            else:
                terms = [token.lower() for token in re.findall(r'[\w.\-/]+', query)]
                matches = [row['source_path'] for row in rows if any(any(term in cell.lower() for term in terms)
                           for cell in [row['source_path']] + [str(value) for value in row['metadata'].values() if value])]
            answered_queries.append({'query': query, 'source': str(query_file.relative_to(root)),
                                     'matches': matches, 'version_evidence': evidence})
    write_json(out / 'query-answers.json', answered_queries)
    write_json(out / 'recovery-report.json', {'source_bytes_modified': False,
               'checks': [{'source_path': row['source_path'], 'source_sha256': row.get('sha256'),
                           'stored_sha256': row.get('stored_sha256'), 'match': row.get('sha256') == row.get('stored_sha256')}
                          for row in rows], 'recovery': 'On mismatch or read failure, preserve the evidence, correct access or source bytes, and rerun only the local deterministic ingest.'})

    preview_pdf = str(contract.get('preview_pdf', 'preview.pdf'))
    preview_png = str(contract.get('preview_png', 'preview.png'))
    summary_lines = [f'Case: {case_id}', f'Files: {len(rows)}', f'Indexed: {sum(bool(row.get("readable")) for row in rows)}',
                     f'Failed: {sum(not bool(row.get("readable")) for row in rows)}', f'Relations: {len(versions)}']
    summary_lines.extend(f'{row["sha256"]}  {row["source_path"]}' for row in rows if row.get('sha256'))
    write_pdf(out / preview_pdf, summary_lines)
    write_png(out / preview_png, summary_lines)
    if preview_pdf != 'preview.pdf':
        write_pdf(out / 'preview.pdf', summary_lines)
    if preview_png != 'preview.png':
        write_png(out / 'preview.png', summary_lines)
    operations.append({'at': now(), 'operation': 'render_previews', 'source_path': preview_pdf + ',' + preview_png, 'status': 'completed'})
    write_jsonl(out / operations_name, operations)
    if 'operations.jsonl' not in artifact_names:
        write_jsonl(out / 'operations.jsonl', operations)

    failed = sum(not row.get('stored_sha256') for row in rows)
    status = 'failed' if case_errors else ('partial' if failed or not rows else 'complete')
    uncertainty = ['Administrative version order is heuristic and does not establish scientific precedence.']
    uncertainty.extend(f'Metadata missing for {row["source_path"]}' for row in rows if not row['metadata'])
    result = dict(contract)
    result.update({'case_id': case_id, 'status': status,
                   'summary': {'files_seen': len(rows), 'readable': len(rows) - sum(not bool(row.get('readable')) for row in rows),
                               'failed': failed, 'stored': len(rows) - failed, 'queries_answered': len(answered_queries),
                               'exact_duplicate_groups': sum(row['relation'] == 'exact_duplicate' for row in versions),
                               'version_edges': sum(row['relation'] == 'version_of' for row in versions)},
                   'artifacts': sorted(artifact_names | {preview_pdf, preview_png, 'result.json', 'query-answers.json', 'recovery-report.json', library_name}),
                   'errors': case_errors, 'uncertainty': uncertainty,
                   'recovery': 'Correct the reported input or access failures, restore source bytes, then rerun and compare hashes. No source was modified.'})
    write_json(out / 'result.json', result)


if __name__ == '__main__':
    main()
