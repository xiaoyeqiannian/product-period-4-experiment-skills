#!/usr/bin/env python3
"""Backward-compatible wrapper around verify_outputs.py.

Supports both the current interface:
  self_check.py --input /input --output /app/output [--work /app/work] [--evidence PATH]
and the legacy interface used by earlier candidates:
  self_check.py --case /input/case.json --output /app/output [--audit PATH] [--report PATH] --evidence PATH
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_outputs  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', default='/input')
    ap.add_argument('--output', required=True)
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--case', default=None)
    ap.add_argument('--audit', default=None)
    ap.add_argument('--report', default=None)
    ap.add_argument('--evidence', default=None)
    args = ap.parse_args()
    input_dir = args.input
    if args.case:
        input_dir = str(Path(args.case).resolve().parent)
    argv = ['--input', input_dir, '--output', args.output, '--work', args.work]
    if args.evidence:
        argv += ['--evidence', args.evidence]
    code = verify_outputs.main(argv)
    if code != 0 and args.evidence and not Path(args.evidence).exists():
        Path(args.evidence).parent.mkdir(parents=True, exist_ok=True)
        Path(args.evidence).write_text(json.dumps({'ok': False, 'errors': ['verification failed']}) + '\n', encoding='utf-8')
    return code


if __name__ == '__main__':
    sys.exit(main())
