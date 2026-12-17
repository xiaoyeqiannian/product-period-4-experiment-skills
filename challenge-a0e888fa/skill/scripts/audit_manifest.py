#!/usr/bin/env python3
"""Write a SHA-256 input manifest and validate result.json if it exists."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clean_lib as L  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--output', required=True)
    args = ap.parse_args()
    root = Path(args.input)
    work = Path(args.work)
    out = Path(args.output)
    files = L.manifest_files(root)
    meta = {'input_dir': str(root), 'files': files}
    # Record encoding/delimiter evidence for tabular text files when possible.
    for entry in files:
        p = root / entry['path']
        if p.suffix.lower() in ('.csv', '.tsv', '.txt'):
            try:
                raw = p.read_bytes()
                text, enc = L.decode_bytes(raw)
                delim, sniff = L.sniff_delimiter(text)
                entry['encoding'] = enc
                entry['delimiter'] = delim
                entry['sniff'] = sniff
            except Exception as exc:
                entry['probe_error'] = str(exc)
    target = work / 'evidence' / 'input_manifest.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    L.write_json(target, meta)
    result_path = out / 'result.json'
    if result_path.exists():
        try:
            L.load_json_file(result_path)
        except Exception as exc:
            print('invalid result.json: %s' % exc, file=sys.stderr)
            return 2
    print(L.jsonable({'files': len(files), 'manifest': str(target)}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
