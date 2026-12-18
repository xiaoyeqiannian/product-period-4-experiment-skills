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
from gain_probe import attach_gain_evidence  # noqa: E402
from ingest_files import discover_file_refs, discover_unlisted_files, ingest  # noqa: E402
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


def _auto_ingest(payload, input_path, output_path, files_root=None):
    """Read the actual case files when the payload references any (or when the
    files root contains unlisted material), so the single-command pipeline
    ingests real bytes instead of silently ignoring attached files."""
    if isinstance(payload, dict) and payload.get("_file_ingest"):
        return payload
    if not isinstance(payload, (dict, list)):
        return payload
    root = files_root or os.path.dirname(os.path.abspath(input_path)) or "/input"
    refs = discover_file_refs(payload)
    unlisted = discover_unlisted_files(root, [], input_path=input_path)
    if not refs and not unlisted:
        return payload
    work_dir = os.path.dirname(os.path.abspath(output_path)) or root
    try:
        return ingest(payload, root, work_dir, input_path=input_path)
    except Exception as exc:
        if isinstance(payload, dict):
            out = dict(payload)
            existing = out.get("uncertainty")
            note = "file ingest failed before record build: %s" % exc
            out["uncertainty"] = sorted(set(list(existing) + [note])) if isinstance(existing, list) else [note]
            return out
        return payload


def run(input_path, output_path, preview_dir, csv_path=None, measured_at=None,
        files_root=None, auto_ingest=True):
    case_id = None
    try:
        with open(input_path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except FileNotFoundError:
        result = _empty_result(case_id, "input case file not found: %s" % input_path)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        result = _empty_result(case_id, "input case file is not valid JSON: %s" % exc)
    else:
        if auto_ingest:
            payload = _auto_ingest(payload, input_path, output_path, files_root=files_root)
        result = build_result(payload, measured_at=measured_at)

    try:
        attach_gain_evidence(result)
    except Exception as exc:
        note = "gain probe failed: %s" % exc
        result["uncertainty"] = sorted(
            set(list(result.get("uncertainty") or []) + [note])
        )

    dump_json(result, output_path)
    if csv_path:
        write_csv(result, csv_path)

    previews = []
    if preview_dir:
        try:
            previews = list(render(result, preview_dir))
        except Exception as exc:  # preview failure must not invalidate the result
            result["uncertainty"] = sorted(
                set(list(result.get("uncertainty") or [])
                    + ["preview rendering failed: %s" % exc])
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
    parser.add_argument("--files-root", default=None)
    parser.add_argument("--no-auto-ingest", action="store_true")
    args = parser.parse_args(argv)
    result, previews = run(
        args.input, args.output, args.preview_dir, csv_path=args.csv,
        measured_at=args.measured_at, files_root=args.files_root,
        auto_ingest=not args.no_auto_ingest,
    )
    state = result.get("status")
    if isinstance(state, dict):
        state = state.get("state")
    elif isinstance(result.get("status_detail"), dict):
        state = result["status_detail"].get("state") or state
    print("state=%s case_id=%s candidates=%d previews=%s" % (
        state, result["case_id"], len(result["candidates"]), previews))
    return 0 if state != "blocked" or result["candidates"] else 1


if __name__ == "__main__":
    sys.exit(main())
