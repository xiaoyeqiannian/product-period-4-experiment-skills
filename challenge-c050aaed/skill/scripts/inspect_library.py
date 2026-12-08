#!/usr/bin/env python3
"""Evidence-first inventory helper for the reading-annotations skill."""
from __future__ import annotations
import argparse, hashlib, json, mimetypes, os, stat, sys
from datetime import datetime, timezone
from pathlib import Path

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('root', type=Path)
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    root = args.root.resolve()
    out = args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    observed = datetime.now(timezone.utc).isoformat()
    records = []
    if not root.exists():
        json.dump({'status':'failed','error':'root_missing','root':str(root)}, sys.stdout)
        return 2
    for p in sorted(root.rglob('*')):
        if p.is_symlink() or not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        rec = {'id': 'file-' + hashlib.sha256(rel.encode()).hexdigest()[:16],
               'relative_path': rel, 'source_root': str(root), 'observed_at': observed}
        try:
            st = p.stat()
            rec.update(size_bytes=st.st_size, modified_at=datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
                       readable=os.access(p, os.R_OK), mode=stat.filemode(st.st_mode),
                       file_type=mimetypes.guess_type(p.name)[0] or 'application/octet-stream', sha256=sha256(p))
        except OSError as e:
            rec.update(readable=False, error={'type':type(e).__name__, 'message':str(e)})
        records.append(rec)
    # Exact hashes are the only safe automatic duplicate signal. Keep every
    # path as its own record and add a relation hint for downstream writers.
    by_hash = {}
    for rec in records:
        digest = rec.get('sha256')
        if digest:
            by_hash.setdefault(digest, []).append(rec)
    for group in by_hash.values():
        if len(group) > 1:
            canonical = min(group, key=lambda item: item['relative_path'])
            for rec in group:
                if rec is not canonical:
                    rec['duplicate_of'] = canonical['id']
    payload = {'schema':'reading-annotations-manifest/v1','root':str(root),'observed_at':observed,'files':records}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status':'complete','file_count':len(records),'manifest':str(out)}))
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
