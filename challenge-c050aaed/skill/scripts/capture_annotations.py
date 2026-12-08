#!/usr/bin/env python3
"""Capture native PDF annotations and sidecar notes without inventing text."""
from __future__ import annotations
import argparse, hashlib, json, re, zlib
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
    match = re.search(r'/Contents\s*(\[(?:[^\]]|\](?!\s*/))*\]|\d+\s+\d+\s+R)', page, re.S)
    if not match:
        return None
    references = re.findall(r'(\d+)\s+\d+\s+R', match.group(1))
    chunks = []
    for reference in references:
        body = objects.get(int(reference), '')
        stream = re.search(r'stream\r?\n(.*?)\r?\nendstream', body, re.S)
        if not stream:
            continue
        content = stream.group(1).encode('latin-1')
        if '/FlateDecode' in body:
            try:
                content = zlib.decompress(content)
            except zlib.error:
                continue
        chunks.append(content.decode('latin-1', errors='replace'))
    content = '\n'.join(chunks)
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
    page_numbers = []
    for obj in objects.values():
        if re.search(r'/Type\s*/Pages(?:\s|>>)', obj):
            kids = re.search(r'/Kids\s*\[(.*?)\]', obj, re.S)
            if kids:
                page_numbers.extend(int(n) for n in re.findall(r'(\d+)\s+\d+\s+R', kids.group(1))
                                    if int(n) in pages)
    page_numbers.extend(n for n in sorted(pages) if n not in page_numbers)
    annotation_pages = {}
    for page_number, page_obj in pages.items():
        for ref in re.findall(r'/Annots\s*\[(.*?)\]', page_obj, re.S):
            for number in re.findall(r'(\d+)\s+\d+\s+R', ref):
                annotation_pages[int(number)] = page_number
    if not data.startswith(b'%PDF-') or not objects:
        raise ValueError('PDF header or indirect objects are missing')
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
        page_number = annotation_pages.get(number)
        page_match = re.search(r'/P\s+(\d+)\s+\d+\s+R', d)
        if page_match and int(page_match.group(1)) in page_numbers:
            page_number = int(page_match.group(1))
        page_obj = pages.get(page_number, '')
        page_index = page_numbers.index(page_number) + 1 if page_number in page_numbers else None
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
            try:
                found, page_count, has_text = pdf_annotations(p, fid); annotations.extend(found)
                if not has_text:
                    uncertainties.append({'type':'no_text_layer','target':fid,'recovery':'run OCR on the actual PDF/image and review anchors','page_count':page_count})
            except (OSError, ValueError) as exc:
                uncertainties.append({'type':'corrupt_pdf','target':fid,'recovery':'repair or replace the source PDF and rerun; do not OCR malformed bytes','detail':str(exc)})
                operations.append({'timestamp':observed,'operation':'capture_annotations','target':fid,'status':'failed','reason':str(exc),'recovery':'restore a readable PDF with a valid page tree'})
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
        if ann.get('contents'):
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
