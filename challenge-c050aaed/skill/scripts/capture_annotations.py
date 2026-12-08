#!/usr/bin/env python3
"""Capture native PDF annotations and sidecar notes without inventing text."""
from __future__ import annotations
import argparse, csv, hashlib, json, re, zlib
from datetime import datetime, timezone
from pathlib import Path

def unescape(value: str) -> str:
    def octal(match):
        return chr(int(match.group(1), 8))
    value = re.sub(r'\\([0-7]{1,3})', octal, value)
    return (value.replace(r'\(', '(').replace(r'\)', ')')
            .replace(r'\n', '\n').replace(r'\r', '\r').replace(r'\t', '\t')
            .replace(r'\\', '\\'))

def pdf_streams(text: str):
    return {int(m.group(1)): m.group(2) for m in re.finditer(
        r'(?m)(\d+)\s+\d+\s+obj(.*?)endobj', text, re.S)}

def page_quote(objects: dict, page: str, rect):
    if not rect:
        return None
    match = re.search(r'/Contents\s+(\d+)\s+\d+\s+R', page)
    if not match:
        return None
    body = objects.get(int(match.group(1)), '')
    stream = re.search(r'stream\r?\n(.*?)\r?\nendstream', body, re.S)
    if not stream:
        return None
    content = stream.group(1).encode('latin-1')
    if '/FlateDecode' in body:
        try:
            content = zlib.decompress(content)
        except zlib.error:
            return None
    content = content.decode('latin-1', errors='replace')
    try:
        x0, y0, x1, y1 = map(float, rect)
    except ValueError:
        return None
    fragments = []
    for line in re.finditer(r'([-\d.]+)\s+([-\d.]+)\s+Td\s*\((.*?)\)\s*Tj', content, re.S):
        x, y = map(float, line.group(1, 2))
        if min(x0, x1) <= x <= max(x0, x1) and min(y0, y1) <= y <= max(y0, y1):
            fragments.append(unescape(line.group(3)))
    return ' '.join(fragments) or None

def pdf_annotations(path: Path, file_id: str):
    data = path.read_bytes()
    text = data.decode('latin-1', errors='ignore')
    objects = pdf_streams(text)
    out = []
    pages = {}
    for number, obj in objects.items():
        if re.search(r'/Type\s*/Page(?:\s|>>)', obj):
            pages[number] = obj
    page_numbers = sorted(pages)
    annotation_pages = {}
    for page_number, page_obj in pages.items():
        annotation_lists = re.findall(r'/Annots\s*\[(.*?)\]', page_obj, re.S)
        indirect = re.search(r'/Annots\s+(\d+)\s+\d+\s+R', page_obj)
        if indirect:
            annotation_lists.append(objects.get(int(indirect.group(1)), ''))
        for ref in annotation_lists:
            for number in re.findall(r'(\d+)\s+\d+\s+R', ref):
                annotation_pages[int(number)] = page_obj
    page_count = max(1, len(page_numbers))
    has_text = any(re.search(r'BT\b', obj) for obj in objects.values())
    for i, (number, d) in enumerate(objects.items()):
        subtype_match = re.search(r'/Subtype\s*/(\w+)', d)
        if not subtype_match or not re.search(r'/Type\s*/Annot(?:\s|>>)', d):
            continue
        subtype = subtype_match.group(1).lower()
        contents = re.search(r'/Contents\s*\((.*?)\)', d, re.S)
        rect = re.search(r'/Rect\s*\[([^\]]+)\]', d)
        color = re.search(r'/C\s*\[([^\]]+)\]', d)
        page_obj = annotation_pages.get(number, '')
        page_match = re.search(r'/P\s+(\d+)\s+\d+\s+R', d)
        if page_match and int(page_match.group(1)) in page_numbers:
            page_obj = pages[int(page_match.group(1))]
        page_index = page_numbers.index(next((n for n, obj in pages.items() if obj is page_obj), 0)) + 1 if page_obj else None
        coordinates = rect.group(1).split() if rect else None
        quote = page_quote(objects, page_obj, coordinates)
        out.append({'annotation_id': f'ann-{hashlib.sha256((str(path)+str(number)).encode()).hexdigest()[:16]}',
                    'source_file_id': file_id, 'subtype': subtype, 'page': page_index,
                    'contents': unescape(contents.group(1)) if contents else None,
                    'quote': quote, 'rect': coordinates,
                    'color': color.group(1).split() if color else None,
                    'anchor_status': 'exact' if quote else 'coordinate_only' if coordinates else 'unresolved',
                    'evidence': f'native PDF annotation object {number}'})
    return out, page_count, has_text

def ocr_annotations(path: Path, sidecar_file_id: str, source_file_id: str):
    groups = {}
    with path.open(encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream, delimiter='\t')
        required = {'page_num', 'block_num', 'par_num', 'line_num',
                    'left', 'top', 'width', 'height', 'conf', 'text'}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError('OCR TSV lacks Tesseract word-level columns')
        for row in reader:
            text = (row.get('text') or '').strip()
            if not text:
                continue
            try:
                confidence = float(row['conf'])
                if confidence < 0:
                    continue
                box = tuple(float(row[key]) for key in ('left', 'top', 'width', 'height'))
            except (TypeError, ValueError) as exc:
                raise ValueError('OCR TSV has invalid confidence or coordinates') from exc
            key = tuple(row[name] for name in ('page_num', 'block_num', 'par_num', 'line_num'))
            groups.setdefault(key, []).append((text, confidence, box))
    out = []
    for key, words in groups.items():
        left = min(word[2][0] for word in words)
        top = min(word[2][1] for word in words)
        right = max(word[2][0] + word[2][2] for word in words)
        bottom = max(word[2][1] + word[2][3] for word in words)
        confidence = sum(word[1] for word in words) / len(words)
        text = ' '.join(word[0] for word in words)
        identity = str(path) + '\t'.join(key) + text
        out.append({
            'annotation_id': 'ann-' + hashlib.sha256(identity.encode()).hexdigest()[:16],
            'source_file_id': source_file_id,
            'ocr_sidecar_file_id': sidecar_file_id,
            'subtype': 'ocr_text', 'contents': text, 'quote': None,
            'page': int(key[0]), 'rect': [left, top, right, bottom],
            'ocr_confidence': confidence,
            'ocr_words': [{'text': word[0], 'confidence': word[1], 'box': list(word[2])}
                          for word in words],
            'anchor_status': 'ocr_low_confidence' if confidence < 60 else 'coordinate_only',
            'evidence': f'OCR TSV {path.name}; page/block/paragraph/line {"/".join(key)}'})
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root', type=Path)
    ap.add_argument('--manifest', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--query', action='append', default=[])
    a = ap.parse_args(); manifest = json.loads(a.manifest.read_text(encoding='utf-8'))
    root = a.root.resolve(); annotations=[]; notes=[]; relations=[]; uncertainties=[]; operations=[]
    observed = datetime.now(timezone.utc).isoformat()
    for f in manifest.get('files', []):
        p = root / f['relative_path']; fid=f['id']
        if not f.get('readable', True):
            uncertainties.append({'type':'permission_denied','target':fid,'recovery':'restore read permission and rerun'})
            continue
        if p.suffix.lower()=='.pdf':
            found, page_count, has_text = pdf_annotations(p, fid); annotations.extend(found)
            if not has_text:
                uncertainties.append({'type':'no_text_layer','target':fid,'recovery':'run OCR on the actual PDF/image and review anchors','page_count':page_count})
        elif f['relative_path'].endswith('.ocr.tsv'):
            try:
                source_name = f['relative_path'][:-len('.ocr.tsv')]
                source = next((item for item in manifest.get('files', [])
                               if item['relative_path'] == source_name), None)
                if not source:
                    raise ValueError('OCR TSV has no matching source file')
                captured = ocr_annotations(p, fid, source['id'])
                annotations.extend(captured)
                for ann in captured:
                    if ann['anchor_status'] == 'ocr_low_confidence':
                        uncertainties.append({'type': 'ocr_low_confidence', 'target': source['id'],
                                              'annotation_id': ann['annotation_id'],
                                              'confidence': ann['ocr_confidence'],
                                              'recovery': 'rerun OCR on a reviewed crop and verify coordinates against the rendered source'})
            except (OSError, ValueError) as exc:
                uncertainties.append({'type': 'ocr_sidecar_invalid', 'target': fid,
                                      'recovery': 'regenerate word-level TSV from the actual source with the documented naming convention',
                                      'detail': str(exc)})
        elif p.suffix.lower() in {'.json','.jsonl'}:
            try:
                raw=p.read_text(encoding='utf-8')
                for line in raw.splitlines():
                    obj=json.loads(line)
                    if isinstance(obj,dict) and ('annotation' in obj or 'note' in obj):
                        aid=f'ann-{hashlib.sha256((str(p)+line).encode()).hexdigest()[:16]}'
                        annotations.append({'annotation_id':aid,'source_file_id':fid,'subtype':'sidecar','contents':obj.get('annotation') or obj.get('note'),'anchor_status':'unresolved','evidence':'sidecar JSON'})
            except (OSError, json.JSONDecodeError):
                uncertainties.append({'type':'sidecar_unreadable','target':fid,'recovery':'inspect encoding or JSON syntax'})
        elif p.suffix.lower() in {'.txt','.md','.html','.htm'}:
            try:
                content=p.read_text(encoding='utf-8', errors='replace').strip()
                if content:
                    aid=f'ann-{hashlib.sha256((str(p)+content).encode()).hexdigest()[:16]}'
                    annotations.append({'annotation_id':aid,'source_file_id':fid,'subtype':'text_note','contents':content,'anchor_status':'unresolved','evidence':'readable text sidecar'})
            except OSError: pass
    for ann in annotations:
        if ann.get('contents'):
            notes.append({'note_id':'note-'+ann['annotation_id'][4:],'kind':'context','text':ann['contents'],'source_annotation_ids':[ann['annotation_id']],'source_file_id':ann['source_file_id'],'locator':{'page':ann.get('page'),'rect':ann.get('rect')},'support_quotes':[ann.get('quote') or ann['contents']],'created_from':'native_or_sidecar_annotation','confidence':'observed'})
    for ann in annotations:
        relations.append({'type':'annotation_supports_note','annotation_id':ann['annotation_id'],'note_id':'note-'+ann['annotation_id'][4:],'evidence_ids':[ann['annotation_id']],'basis':'note is generated directly from the captured annotation','confidence':'observed'})
    for f in manifest.get('files', []):
        if f.get('duplicate_of'):
            relations.append({'type':'duplicate_of','source_file_id':f['id'],'target_file_id':f['duplicate_of'],'evidence_ids':[f['id'],f['duplicate_of']],'basis':'exact SHA-256 equality','confidence':'exact'})
    searches=[]
    for q in a.query:
        ql=q.lower(); hits=[n['note_id'] for n in notes if ql in n['text'].lower()]
        searches.append({'query':q,'matched_note_ids':hits,'match_fields':['text'],'recall_limits':'literal substring over captured notes only'})
    operations.append({'timestamp':observed,'operation':'capture_annotations','target':str(root),'status':'complete','reason':'native and sidecar evidence scan','recovery':'rerun after input changes'})
    a.out.parent.mkdir(parents=True, exist_ok=True)
    payload={'schema':'annotation-capture/v1','observed_at':observed,'annotations':annotations,'notes':notes,'search_results':searches,'relations':relations,'operations':operations,'uncertainties':uncertainties}
    a.out.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'status':'complete','annotations':len(annotations),'notes':len(notes),'output':str(a.out)}))
if __name__=='__main__': main()
