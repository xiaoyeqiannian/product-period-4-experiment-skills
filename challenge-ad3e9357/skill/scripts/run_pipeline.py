#!/usr/bin/env python3
"""End-to-end pipeline for one case.

Reads the case payload, builds the traceable evidence matrix, writes the final
``result.json`` under the requested output directory and real PDF/PNG previews
under ``run/output``. Missing input files, malformed JSON and empty records all
produce an honest partial result instead of a crash or a fabricated answer.

CLI:
  python3 scripts/run_pipeline.py \
      --input /input/case.json \
      --output /app/output/result.json \
      --preview-dir /app/work/run/output
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from build_result import build_result, write_csv  # noqa: E402
from common import dump_json  # noqa: E402
from render_preview import render  # noqa: E402


def _empty_result(case_id, reason):
    return {
        "schema_version": "patent-search-skill/1.0",
        "case_id": case_id,
        "case_id_status": "missing" if case_id is None else "provided",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": {
            "state": "blocked",
            "reason": reason,
            "completed": [],
            "not_completed": ["input case could not be read or parsed"],
            "permission_denied": [],
            "needs_review": [],
        },
        "candidates": [],
        "evidence": [],
        "query_trace": [],
        "family_diagnostics": {"unresolved_records": 0},
        "source_authorization": {"tiers_seen": ["none"]},
        "uncertainty": [reason],
        "change_log": ["no result built because the case payload was unavailable"],
        "limits": ["cannot proceed without /input/case.json"],
    }


def run(input_path, output_path, preview_dir, csv_path=None, measured_at=None):
    case_id = None
    try:
        with open(input_path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except FileNotFoundError:
        result = _empty_result(case_id, "input case file not found: %s" % input_path)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        result = _empty_result(case_id, "input case file is not valid JSON: %s" % exc)
    else:
        result = build_result(payload, measured_at=measured_at)

    dump_json(result, output_path)
    if csv_path:
        write_csv(result, csv_path)

    previews = []
    if preview_dir:
        try:
            previews = list(render(result, preview_dir))
        except Exception as exc:  # preview failure must not invalidate the result
            result["uncertainty"] = sorted(
                set(result["uncertainty"] + ["preview rendering failed: %s" % exc])
            )
            dump_json(result, output_path)
    return result, previews


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default="/input/case.json")
    parser.add_argument("--output", default="/app/output/result.json")
    parser.add_argument("--preview-dir", default=None)
    parser.add_argument("--csv", default=None)
    parser.add_argument("--measured-at", default=None)
    args = parser.parse_args(argv)
    result, previews = run(
        args.input, args.output, args.preview_dir, csv_path=args.csv, measured_at=args.measured_at
    )
    print("state=%s case_id=%s candidates=%d previews=%s" % (
        result["status"]["state"], result["case_id"], len(result["candidates"]), previews))
    return 0 if result["status"]["state"] != "blocked" or result["candidates"] else 1


if __name__ == "__main__":
    sys.exit(main())
