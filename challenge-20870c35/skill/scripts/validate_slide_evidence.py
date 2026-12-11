#!/usr/bin/env python3
"""Dependency-free validator for an academic-presentation slide-evidence map.

Usage:
    python3 validate_slide_evidence.py <slide-evidence.json> [--duration-seconds N]

Checks each slide record against references/slide_evidence_schema.md:
one claim, at least one precise source locator, notes that are not a copy of the
slide text, required keys present, and (optionally) the timing total within budget.
Exits 0 only if every slide passes; prints every violation otherwise.
"""
from __future__ import annotations

import json
import re
import sys

REQUIRED_KEYS = ("slide_number", "title", "claim", "sources", "notes")
LOCATOR_HINT = re.compile(
    r"(p\.?\s*\d+|page\s*\d+|sec\.?|section|fig\.?\s*\d+|figure\s*\d+|"
    r"table\s*\d+|tab\.?\s*\d+|caption|eq\.?\s*\d+|equation\s*\d+|para|paragraph)",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def validate(records, duration_seconds=None):
    errors = []
    if not isinstance(records, list) or not records:
        return ["slide-evidence.json must be a non-empty JSON array"]

    seen = set()
    total_seconds = 0
    for index, slide in enumerate(records):
        where = f"slide[{index}]"
        if not isinstance(slide, dict):
            errors.append(f"{where}: record is not an object")
            continue
        for key in REQUIRED_KEYS:
            if key not in slide or slide[key] in (None, "", [], {}):
                errors.append(f"{where}: missing required key '{key}'")

        number = slide.get("slide_number")
        if number is not None:
            if number in seen:
                errors.append(f"{where}: duplicate slide_number {number!r}")
            seen.add(number)
            where = f"slide {number}"

        claim = normalize(slide.get("claim"))
        title = normalize(slide.get("title"))
        if not claim:
            errors.append(f"{where}: empty claim")
        if claim and title and claim == title:
            errors.append(f"{where}: title merely repeats the claim; state the claim as a sentence")

        sources = slide.get("sources")
        if not isinstance(sources, list) or not sources:
            errors.append(f"{where}: at least one source locator is required")
        else:
            for source in sources:
                if not isinstance(source, dict):
                    errors.append(f"{where}: source entry is not an object")
                    continue
                locator = str(source.get("locator") or "")
                if not source.get("source_id"):
                    errors.append(f"{where}: source entry missing source_id")
                if not locator.strip() or not LOCATOR_HINT.search(locator):
                    errors.append(
                        f"{where}: locator {locator!r} is not precise "
                        "(expected page/section/figure/table/caption/equation/paragraph)"
                    )

        notes = normalize(slide.get("notes"))
        if not notes:
            errors.append(f"{where}: speaker notes must add information, not be empty")
        elif claim and notes == claim:
            errors.append(f"{where}: speaker notes merely repeat the claim")

        seconds = slide.get("talk_time_seconds")
        if seconds is not None:
            if not isinstance(seconds, (int, float)) or seconds < 0:
                errors.append(f"{where}: talk_time_seconds must be a non-negative number")
            else:
                total_seconds += seconds

    if duration_seconds is not None:
        if total_seconds > duration_seconds:
            errors.append(
                f"timing: planned {total_seconds:g}s exceeds budget {duration_seconds:g}s"
            )
    return errors


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    path = argv[1]
    duration = None
    if "--duration-seconds" in argv:
        duration = float(argv[argv.index("--duration-seconds") + 1])
    with open(path, "r", encoding="utf-8") as handle:
        records = json.load(handle)
    errors = validate(records, duration)
    if errors:
        print(f"FAIL: {len(errors)} violation(s) in {path}")
        for error in errors:
            print(f"  - {error}")
        return 1
    print(f"OK: {len(records)} slide(s) validated in {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
