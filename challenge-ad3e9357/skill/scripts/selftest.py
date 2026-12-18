#!/usr/bin/env python3
"""Local self-test for the patent / technical-literature search Skill.

Runs the real pipeline on the synthetic example, then asserts the invariants
that the frozen task's grading dimensions depend on. Exits non-zero on any
failure. Uses only the standard library and never touches /input or /app.

CLI:
  python3 scripts/selftest.py [--write-example-output]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from build_result import build_result  # noqa: E402
from common import normalize_identifier  # noqa: E402
from gain_probe import (  # noqa: E402
    DOMAIN_CHECK_IDS,
    attach_gain_evidence,
    probe_result,
    run_checks,
)
from ingest_files import (  # noqa: E402
    _extract_pdf_python_any,
    _ocr_candidates,
    _ocr_declared_tool,
    _read_first_text_output,
    _render_candidates,
    _render_declared_tool,
    _render_pdf_python,
    _run_ocr_exe,
    discover_file_refs,
    discover_unlisted_files,
    ingest,
    parse_facsimile_record,
    read_resources_yaml,
)
from render_preview import render  # noqa: E402
from run_pipeline import run as run_pipeline  # noqa: E402

PASS, FAIL = [], []


def check(name, condition, detail=""):
    if condition:
        PASS.append(name)
        print("PASS  %s" % name)
    else:
        FAIL.append((name, detail))
        print("FAIL  %s  %s" % (name, detail))


def sample_record(**overrides):
    base = {
        "publication_number": "US 2020/0123456 A1",
        "priority_number": "US 62/123,456",
        "source": {
            "name": "selftest-register",
            "version": "1.0",
            "query_date": "2026-01-15",
            "authorization_tier": "green",
        },
        "locator": "https://demo.invalid/selftest/1",
    }
    base.update(overrides)
    return base


def test_identifier_normalization():
    us_pub = normalize_identifier("US 2020/0123456 A1")
    check("identifier.us_pub.raw_preserved", us_pub["raw"] == "US 2020/0123456 A1")
    check("identifier.us_pub.normalized", us_pub["normalized"] == "US20200123456A1", us_pub)
    check("identifier.us_pub.kind", us_pub["kind"] == "publication", us_pub)
    grant = normalize_identifier("US 10,123,456 B2")
    check("identifier.us_grant.normalized", grant["normalized"] == "US10123456B2", grant)
    check("identifier.us_grant.kind", grant["kind"] == "grant", grant)
    ep = normalize_identifier("EP 3 123 456 A1")
    check("identifier.ep.normalized", ep["normalized"] == "EP3123456A1", ep)
    bad = normalize_identifier("not-a-number")
    check("identifier.unparseable.flags", "unparseable_identifier" in bad["flags"], bad)


def test_no_keyword_family_merge():
    payload = {
        "case_id": "SYNTHETIC-UNIT-0001",
        "candidates": [
            sample_record(title="same topic", publication_number="US 2020/0111111 A1"),
            sample_record(title="same topic", publication_number="US 2020/0222222 A1",
                          priority_number="US 62/888,888"),
        ],
    }
    result = build_result(payload)
    fams = {c["family"]["family_id"] for c in result["candidates"]}
    check("family.keyword_hits_not_merged", len(fams) == 2, fams)
    scopes = {c["family"]["family_scope"] for c in result["candidates"]}
    check("family.unique_priority_stays_unknown", scopes == {"unknown"}, scopes)
    check("family.unique_priority_human_review", all(
        c["family"]["human_review"].startswith("required") for c in result["candidates"]))


def test_shared_priority_family():
    payload = {
        "case_id": "SYNTHETIC-UNIT-0002",
        "candidates": [
            sample_record(publication_number="US 2020/0111111 A1"),
            sample_record(publication_number="US 2021/0222222 A1"),
        ],
    }
    result = build_result(payload)
    fams = {c["family"]["family_id"] for c in result["candidates"]}
    check("family.shared_priority_merged", len(fams) == 1, fams)
    check("family.observed_count", result["candidates"][0]["family"]["members_observed"] == 2)


def test_legal_status_never_overclaimed():
    payload = {
        "case_id": "SYNTHETIC-UNIT-0003",
        "candidates": [
            sample_record(),
            sample_record(publication_number="US 2020/0333333 A1",
                          priority_number="US 62/777,777",
                          legal_status={"value": "granted", "source": "PatentGuru",
                                        "query_date": "2024-06-01"}),
        ],
    }
    result = build_result(payload)
    first = result["candidates"][0]["legal_status"]
    check("legal.missing_is_unknown", first["value"] == "unknown", first)
    check("legal.missing_not_fact", first["can_assert_as_fact"] is False)
    second = result["candidates"][1]["legal_status"]
    check("legal.secondary_not_fact", second["can_assert_as_fact"] is False, second)
    check("legal.secondary_tier", second["evidence_tier"] == "secondary_unverified", second)


def test_official_register_accepted():
    payload = {
        "case_id": "SYNTHETIC-UNIT-0004",
        "candidates": [
            sample_record(legal_status={"value": "active", "source": "USPTO Patent Center",
                                        "query_date": "2026-01-15"}),
        ],
    }
    result = build_result(payload)
    legal = result["candidates"][0]["legal_status"]
    check("legal.official_is_fact", legal["can_assert_as_fact"] is True, legal)


def test_official_register_status_observations_strict():
    """Normalized status_observations must fail closed unless every reference
    condition holds: explicit authorization, official_register kind,
    verified_current true, matching document/office/jurisdiction and dated
    observed_on/effective_on anchored to the case as_of."""

    def payload():
        return {
            "case_id": "SYNTHETIC-UNIT-0004B",
            "as_of": "2026-12-01",
            "official_register_allowed": True,
            "sources": [
                {"id": "reg", "kind": "official_register", "tier": "green",
                 "name": "USPTO Official Register", "version": "2026.12",
                 "retrieved_on": "2026-12-01"},
            ],
            "patents": [
                {"record_id": "P1", "source_id": "reg",
                 "locator": {"json_pointer": "/patents/0"},
                 "document_number": "US 2020/0123456 A1",
                 "title": "Sulfide solid electrolyte composition",
                 "status_observations": [
                     {"document_id": "US20200123456A1", "value": "pending",
                      "source_id": "reg",
                      "locator": {"json_pointer": "/patents/0/status_observations/0"},
                      "observed_on": "2026-12-01", "effective_on": "2020-06-01",
                      "jurisdiction": "US", "verified_current": True},
                 ]},
            ],
        }

    def legal(mutate=None, base=None):
        case = copy.deepcopy(base if base is not None else payload())
        if mutate is not None:
            mutate(case)
        return build_result(case)["candidates"][0]["legal_status"]

    accepted = legal()
    check("status_obs.official_accepted_fact", accepted["can_assert_as_fact"] is True, accepted)
    check("status_obs.official_accepted_tier", accepted["evidence_tier"] == "official_register",
          accepted)
    check("status_obs.official_accepted_effective_on", accepted.get("effective_on") == "2020-06-01",
          accepted)

    def set_kind(case):
        case["sources"][0]["kind"] = "provided_record"

    row = legal(set_kind)
    check("status_obs.provided_record_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.provided_record_reason", "official_register" in row["reason"], row)

    row = legal(lambda case: case.pop("official_register_allowed"))
    check("status_obs.missing_allowed_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.missing_allowed_reason", "official_register_allowed" in row["reason"], row)

    row = legal(lambda case: case.__setitem__("official_register_allowed", False))
    check("status_obs.allowed_false_not_fact", row["can_assert_as_fact"] is False, row)

    row = legal(lambda case: case["patents"][0]["status_observations"][0].pop("verified_current"))
    check("status_obs.missing_verified_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.missing_verified_reason", "verified_current" in row["reason"], row)

    row = legal(lambda case: case["patents"][0]["status_observations"][0].__setitem__(
        "verified_current", False))
    check("status_obs.verified_false_not_fact", row["can_assert_as_fact"] is False, row)

    row = legal(lambda case: case["patents"][0]["status_observations"][0].__setitem__(
        "observed_on", "2026-11-01"))
    check("status_obs.observed_on_mismatch_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.observed_on_mismatch_reason", "observed_on" in row["reason"], row)

    row = legal(lambda case: case["patents"][0]["status_observations"][0].__setitem__(
        "effective_on", "2027-01-01"))
    check("status_obs.effective_after_as_of_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.effective_after_as_of_reason", "effective_on" in row["reason"], row)

    row = legal(lambda case: case["patents"][0]["status_observations"][0].__setitem__(
        "effective_on", "June 2020"))
    check("status_obs.effective_invalid_not_fact", row["can_assert_as_fact"] is False, row)

    row = legal(lambda case: case["patents"][0]["status_observations"][0].__setitem__(
        "jurisdiction", "EP"))
    check("status_obs.jurisdiction_mismatch_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.jurisdiction_mismatch_reason", "jurisdiction" in row["reason"], row)

    row = legal(lambda case: case["patents"][0]["status_observations"][0].__setitem__(
        "document_id", "US20219999999A1"))
    check("status_obs.document_mismatch_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.document_mismatch_reason", "document_id" in row["reason"], row)

    row = legal(lambda case: case.pop("as_of"))
    check("status_obs.missing_as_of_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.missing_as_of_reason", "as_of" in row["reason"], row)

    def make_wo(case):
        case["patents"][0]["document_number"] = "WO 2021/123456 A1"
        obs = case["patents"][0]["status_observations"][0]
        obs["document_id"] = "WO2021123456A1"
        obs["jurisdiction"] = "WO"

    row = legal(make_wo)
    check("status_obs.wo_office_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.wo_office_reason", "WO" in row["reason"], row)

    def add_conflicting_effective(case):
        obs = case["patents"][0]["status_observations"]
        obs.append(dict(obs[0], effective_on="2021-01-01"))

    row = legal(add_conflicting_effective)
    check("status_obs.conflicting_effective_conflict", row["value"] == "conflict", row)
    check("status_obs.conflicting_effective_not_fact", row["can_assert_as_fact"] is False, row)
    check("status_obs.conflicting_observations_kept", len(row.get("observations", [])) == 2, row)

    def add_conflicting_value(case):
        obs = case["patents"][0]["status_observations"]
        obs.append(dict(obs[0], value="granted"))

    row = legal(add_conflicting_value)
    check("status_obs.conflicting_value_conflict", row["value"] == "conflict", row)
    check("status_obs.conflicting_value_not_fact", row["can_assert_as_fact"] is False, row)

    legacy = {
        "case_id": "SYNTHETIC-UNIT-0004C",
        "candidates": [
            sample_record(legal_status={"value": "active", "source": "USPTO Patent Center",
                                        "query_date": "2026-01-15"}),
        ],
    }
    legacy_legal = build_result(legacy)["candidates"][0]["legal_status"]
    check("status_obs.legacy_path_unchanged", legacy_legal["can_assert_as_fact"] is True,
          legacy_legal)


def test_permission_denied():
    payload = {
        "case_id": "SYNTHETIC-UNIT-0005",
        "candidates": [
            sample_record(publication_number="US 2020/0444444 A1",
                          priority_number="US 62/666,666",
                          source={"name": "paywalled", "paywalled": True,
                                  "query_date": "2026-01-15"}),
        ],
    }
    result = build_result(payload)
    candidate = result["candidates"][0]
    check("auth.red_is_permission_denied", candidate["status"] == "permission_denied", candidate["status"])
    check("auth.denied_in_status", "C0001" in result["status"]["permission_denied"])
    for tier in ("red", "unknown", "yellow", "green"):
        row = sample_record(source={"authorization_tier": tier, "allowed_fields": ["citation_context"]},
                            claim_versions=[{"version": "filed", "text": "private-body", "locator": "p22"}],
                            citation_sentence="private-quote")
        probe = build_result({"case_id": "permissions", "records": [row]})
        encoded = json.dumps(probe)
        check("auth." + tier + ".claim", ("private-body" in encoded) == (tier == "green"))
        check("auth." + tier + ".quote", ("private-quote" in encoded) == (tier in ("green", "yellow")))
        check("auth." + tier + ".locator",
              probe["candidates"][0]["claim_scope"]["versions"][0]["source_locator"] == "p22")
    check("auth.unknown_fails_closed",
          candidate["source"]["authorization_tier"] == "red", candidate["source"])


def test_empty_payload():
    result = build_result({"case_id": "SYNTHETIC-UNIT-0006", "candidates": []})
    check("empty.state", result["status"]["state"] == "empty", result["status"])
    check("empty.no_candidates", result["candidates"] == [])


def test_contract_preserved():
    payload = {
        "case_id": "SYNTHETIC-UNIT-0007",
        "output_contract": ["case_id", "candidates", "evidence", "query_trace",
                            "status", "some_unknown_field"],
        "candidates": [sample_record()],
    }
    result = build_result(payload)
    for field in payload["output_contract"]:
        check("contract.present.%s" % field, field in result)
    check("contract.unknown_null", result["some_unknown_field"] is None)
    check("contract.fill_recorded", "some_unknown_field" in result["_output_contract_fill"])


def test_case_id_placeholder_rejected():
    result = build_result({"case_id": "EXAMPLE-123", "candidates": [sample_record()]})
    check("case_id.placeholder_rejected", result["case_id"] is None, result["case_id_status"])
    check("case_id.status_recorded", "placeholder" in result["case_id_status"])


def test_previews():
    payload = {"case_id": "SYNTHETIC-UNIT-0008",
               "output_contract": ["case_id", "candidates", "status"],
               "candidates": [sample_record()]}
    result = build_result(payload)
    with tempfile.TemporaryDirectory() as tmp:
        pdf, png = render(result, tmp)
        with open(pdf, "rb") as handle:
            head = handle.read(8)
        check("preview.pdf_header", head.startswith(b"%PDF-"), head)
        text = open(pdf, "rb").read()
        check("preview.pdf_page_object", b"/Type /Page" in text)
        with open(png, "rb") as handle:
            blob = handle.read()
        check("preview.png_signature", blob[:8] == b"\x89PNG\r\n\x1a\n", blob[:8])
        width, height = struct.unpack(">II", blob[16:24])
        check("preview.png_real_dimensions", width > 0 and height > 0, (width, height))


def test_example_pipeline():
    example_in = os.path.join(ROOT, "examples", "minimal_input.json")
    with open(example_in, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    result = build_result(payload, measured_at="2026-01-15T00:00:00Z")
    check("example.case_id_non_placeholder", result["case_id"] == "SYNTHETIC-DEMO-0001")
    check("example.four_candidates", len(result["candidates"]) == 4, len(result["candidates"]))
    check("example.permission_denied", any(
        c["status"] == "permission_denied" for c in result["candidates"]))
    check("example.family_split", len({c["family"]["family_id"] for c in result["candidates"]}) >= 2)
    with tempfile.TemporaryDirectory() as tmp:
        preview_dir = os.path.join(tmp, "run", "output")
        out = os.path.join(tmp, "result.json")
        proc = subprocess.run(
            [sys.executable, os.path.join(HERE, "run_pipeline.py"),
             "--input", example_in, "--output", out,
             "--csv", os.path.join(tmp, "evidence_matrix.csv"),
             "--preview-dir", preview_dir,
             "--measured-at", "2026-01-15T00:00:00Z"],
            capture_output=True, text=True,
        )
        check("example.pipeline_exit", proc.returncode == 0, proc.stderr[-500:])
        check("example.result_written", os.path.exists(out))
        check("example.csv_written", os.path.exists(os.path.join(tmp, "evidence_matrix.csv")))
        check("example.pdf_written", os.path.exists(os.path.join(preview_dir, "evidence_matrix.pdf")))
        check("example.png_written", os.path.exists(os.path.join(preview_dir, "evidence_matrix.png")))
        with open(out, "r", encoding="utf-8") as handle:
            pipeline_result = json.load(handle)
        check("example.gain_evidence_attached", isinstance(pipeline_result.get("gain_evidence"), dict)
              and pipeline_result["gain_evidence"].get("schema") == "local-mechanical-gain-evidence/1",
              sorted(pipeline_result.keys()))
        check("example.efficiency_attached", isinstance(pipeline_result.get("efficiency"), dict)
              and pipeline_result["efficiency"].get("offline_only") is True)
    return pipeline_result


def test_package_limits():
    limit_files = 50
    limit_each = 500 * 1024
    limit_total = 2 * 1024 * 1024
    text_ext = {".md", ".json", ".py", ".txt", ".csv", ".yaml", ".yml"}
    count = 0
    total = 0
    problems = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__")]
        for name in filenames:
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                problems.append("symlink: %s" % path)
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext not in text_ext:
                continue
            size = os.path.getsize(path)
            count += 1
            total += size
            if size > limit_each:
                problems.append("oversize file: %s" % path)
    check("limits.file_count", count <= limit_files, count)
    check("limits.total_size", total <= limit_total, total)
    check("limits.no_symlinks", not any(p.startswith("symlink") for p in problems), problems)


def test_skill_md():
    path = os.path.join(ROOT, "SKILL.md")
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    check("skill.frontmatter_fence", text.startswith("---\n"))
    fm_end = text.find("\n---", 4)
    check("skill.frontmatter_closed", fm_end != -1)
    frontmatter = text[4:fm_end]
    names = [line.split(":", 1)[0] for line in frontmatter.splitlines() if ":" in line]
    check("skill.name_present", "name" in names, names)
    check("skill.description_present", "description" in names, names)
    # every package-relative path referenced must exist
    import re

    missing = []
    for match in re.finditer(r"(scripts|references|examples)/[A-Za-z0-9_./-]+", text):
        rel = match.group(0)
        if not os.path.exists(os.path.join(ROOT, rel)):
            missing.append(rel)
    check("skill.relative_refs_exist", not missing, missing)


def test_document_lanes_are_explicit_and_separate():
    payload = {
        "case_id": "SYNTHETIC-LANE-0001",
        "candidates": [
            sample_record(document_type="patent", publication_number="US 2020/0555555 A1"),
            {"document_type": "technical_literature", "title": "A paper", "doi": "10.1234/demo", "source": {"name": "open-journal", "authorization_tier": "green"}, "locator": "https://doi.org/10.1234/demo"},
        ],
    }
    result = build_result(payload)
    check("lane.patent_explicit", result["candidates"][0]["document_lane"]["value"] == "patent")
    check("lane.paper_explicit", result["candidates"][1]["document_lane"]["value"] == "technical_literature")
    check("lane.family_does_not_merge_paper", result["candidates"][1]["family"]["family_scope"] == "unknown")
    lane_payload = {"case_id": "SYNTHETIC-QUERY-LANE-0001", "queries": [{"string": "CPC search", "lane": "patent"}, {"string": "DOI search", "lane": "technical_literature"}], "candidates": []}
    lane_result = build_result(lane_payload)
    check("query_lane.coverage_counts", lane_result["coverage"]["query_lane_counts"] == {"patent": 1, "technical_literature": 1, "unknown": 0}, lane_result["coverage"])
    check("query_lane.no_missing", lane_result["coverage"]["missing_query_lanes"] == [], lane_result["coverage"])


def test_ocr_boundary_detection():
    clean = normalize_identifier("WO 2020/123456 A1")
    check("ocr.clean_not_flagged", "possible_merged_ocr_boundary" not in clean["flags"],
          clean["flags"])
    check("ocr.clean_confidence_high", clean["confidence"] == "high", clean["confidence"])
    merged_letter = normalize_identifier("WO 2020/123456PCT/US2020")
    check("ocr.merged_letter_flagged",
          "possible_merged_ocr_boundary" in merged_letter["flags"], merged_letter["flags"])
    check("ocr.merged_letter_raw_preserved",
          merged_letter["raw"] == "WO 2020/123456PCT/US2020")
    check("ocr.merged_letter_confidence_low", merged_letter["confidence"] == "low",
          merged_letter["confidence"])
    check("ocr.merged_letter_context",
          merged_letter.get("boundary_context") == "2020/123456PCT/US2020",
          merged_letter.get("boundary_context"))
    merged_date = normalize_identifier("WO 2020/12345620.04.2021")
    check("ocr.merged_date_flagged",
          "possible_merged_ocr_boundary" in merged_date["flags"], merged_date["flags"])


def test_claim_versions_located():
    # Inline claim_versions (list) — the frozen "source-located claim versions" shape.
    payload = {
        "case_id": "SYNTHETIC-CLAIMVER-0001",
        "candidates": [
            sample_record(claim_versions=[
                {"version": "as-filed", "claim_number": 1,
                 "text": "A device comprising a perovskite absorber layer.",
                 "locator": "page 3, lines 12-18"},
                {"version": "as-filed", "claim_number": 5,
                 "text": "The device of claim 1, further comprising an interface layer.",
                 "locator": "page 4, lines 1-4"},
                {"version": "as-granted", "claim_number": 1,
                 "text": "A device comprising a perovskite absorber layer and a hole transport layer."},
            ]),
        ],
    }
    result = build_result(payload)
    cs = result["candidates"][0]["claim_scope"]
    check("claimver.version_count", cs["version_count"] == 2, cs["version_count"])
    check("claimver.as_reported_nonnull", cs["as_reported"] is not None)
    check("claimver.located_preserved",
          any(v["source_locator"] == "page 3, lines 12-18" for v in cs["versions"]),
          cs["versions"])
    check("claimver.located_has_no_overreach",
          all(v["overreach_flag"] is False for v in cs["versions"] if v["location_present"]))
    check("claimver.unlocated_overreach", cs["versions"][2]["overreach_flag"] is True,
          cs["versions"][2])
    check("claimver.top_overreach", cs["overreach_flag"] is True)
    check("claimver.uncertainty_recorded",
          any("source locator" in u for u in result["candidates"][0]["uncertainty"]),
          result["candidates"][0]["uncertainty"])

    # Mapping keyed by version name.
    payload2 = {
        "case_id": "SYNTHETIC-CLAIMVER-0002",
        "candidates": [sample_record(claim_versions={
            "as-filed": {"claim_number": 1, "text": "Claim one text", "locator": "p3 l1-3"},
            "as-granted": "Claim one text amended",
        })],
    }
    result2 = build_result(payload2)
    cs2 = result2["candidates"][0]["claim_scope"]
    check("claimver.dict_shape_versions", cs2["version_count"] == 2, cs2)
    check("claimver.dict_located", any(
        v["source_locator"] == "p3 l1-3" for v in cs2["versions"]), cs2["versions"])

    # Legacy claim_text still works (back-compat with H37..H39).
    payload3 = {
        "case_id": "SYNTHETIC-CLAIMVER-0003",
        "candidates": [sample_record(claim_text="Legacy claim body")],
    }
    result3 = build_result(payload3)
    cs3 = result3["candidates"][0]["claim_scope"]
    check("claimver.legacy_claim_text", cs3["as_reported"] == "Legacy claim body", cs3)


def test_fax_fixture_replay():
    fax_in = os.path.join(ROOT, "examples", "fax_case.json")
    with open(fax_in, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    result = build_result(payload, measured_at="2026-12-02T00:00:00Z")
    check("fax.three_candidates", len(result["candidates"]) == 3, len(result["candidates"]))
    wo = result["candidates"][0]
    check("fax.wo_boundary_flagged",
          "possible_merged_ocr_boundary"
          in wo["identifiers"]["publication_number"]["flags"],
          wo["identifiers"]["publication_number"]["flags"])
    check("fax.wo_uncertainty_recorded", any(
        "possible_merged_ocr_boundary" in u for u in wo["uncertainty"]), wo["uncertainty"])
    paper = result["candidates"][2]
    check("fax.paper_is_technical_literature",
          paper["document_lane"]["value"] == "technical_literature", paper["document_lane"])
    grant = result["candidates"][1]
    check("fax.grant_number_kind",
          grant["identifiers"]["grant_number"]["kind"] == "grant", grant["identifiers"]["grant_number"])
    check("fax.legal_status_unknown_not_asserted", all(
        not c["legal_status"]["can_assert_as_fact"] for c in result["candidates"]))
    check("fax.state_partial", result["status"]["state"] == "partial", result["status"]["state"])
    lane_counts = result["coverage"]["lane_counts"]
    check("fax.both_lanes", lane_counts["patent"] >= 1 and lane_counts["technical_literature"] >= 1,
          lane_counts)


def _write_text_pdf(path, lines):
    """Write a minimal, valid text-layer PDF using only the standard library."""
    text_ops = ["BT", "/F1 10 Tf", "14 TL", "50 780 Td"]
    for line in lines:
        escaped = str(line).replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        text_ops.append("(%s) Tj T*" % escaped)
    text_ops.append("ET")
    content = "\n".join(text_ops).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % index + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref_pos)
    with open(path, "wb") as handle:
        handle.write(out)


def _has_text_tool():
    import shutil
    if shutil.which("pdftotext"):
        return True
    for lib in ("pypdf", "PyPDF2"):
        try:
            __import__(lib)
            return True
        except Exception:
            pass
    return False


def test_file_ingest_facsimile_and_paper():
    with tempfile.TemporaryDirectory() as tmp:
        fax_pdf = os.path.join(tmp, "facsimile_1.pdf")
        paper_pdf = os.path.join(tmp, "comparison_paper.pdf")
        _write_text_pdf(fax_pdf, [
            "(10) WO 2020/123456PCT/US2020 A1",
            "(21) US 16/999,888",
            "(22) 20.04.2021",
            "(30) US 62/123,456  20.04.2020  US",
            "(45) 30.09.2021",
            "(51) H01L 31/0256",
            "(54) PEROVSKITE SOLAR CELL WITH STABLE INTERFACE",
            "(57) A photovoltaic device comprising a perovskite absorber layer.",
            "(71) EXAMPLE APPLICANT INC.",
            "(72) Smith, Jane",
        ])
        _write_text_pdf(paper_pdf, [
            "Title: Operational stability of halide perovskite photovoltaics",
            "Authors: A. Researcher; B. Scientist",
            "Journal: Open Energy Materials",
            "Year: 2026",
            "DOI: 10.1000/example.ingest.2026.01",
        ])
        payload = {
            "case_id": "SYNTHETIC-INGEST-0001",
            "output_contract": ["case_id", "candidates", "evidence", "query_trace", "status"],
            "queries": [{"query_id": "Q1", "lane": "patent", "string": "WO 2020/123456",
                         "date": "2026-12-02", "source": "reg"}],
            "files": [
                {"path": fax_pdf, "kind": "uspto_facsimile"},
                {"path": paper_pdf, "kind": "scientific_paper"},
            ],
        }
        if not _has_text_tool():
            out = ingest(payload, tmp, tmp)
            fi = out["_file_ingest"]
            check("ingest.notool_honest", fi["file_record_count"] == 0, fi)
            check("ingest.notool_uncertainty", any("unreadable" in u for u in out.get("uncertainty", [])),
                  out.get("uncertainty"))
            return
        out = ingest(payload, tmp, tmp)
        fi = out["_file_ingest"]
        check("ingest.two_file_records", fi["file_record_count"] == 2, fi["file_record_count"])
        check("ingest.byte_size_recorded", all(f["byte_size"] and f["byte_size"] > 0 for f in fi["files"]),
              [f["byte_size"] for f in fi["files"]])
        check("ingest.engine_recorded", all(f["extraction_engine"] for f in fi["files"]),
              [f["extraction_engine"] for f in fi["files"]])
        result = build_result(out)
        check("ingest.case_id_preserved", result["case_id"] == "SYNTHETIC-INGEST-0001", result["case_id"])
        wo = next((c for c in result["candidates"] if c["document_lane"]["value"] == "patent"), None)
        check("ingest.wo_present", wo is not None, wo)
        if wo is not None:
            pub = wo["identifiers"].get("publication_number")
            check("ingest.wo_boundary_flagged",
                  pub is not None and "possible_merged_ocr_boundary" in pub.get("flags", []),
                  pub and pub.get("flags"))
        paper = next((c for c in result["candidates"] if c["document_lane"]["value"] == "technical_literature"), None)
        check("ingest.paper_present", paper is not None, paper)
        if paper is not None:
            check("ingest.paper_doi_locator",
                  str(paper["source"]["locator"]).startswith("https://doi.org/10.1000/"),
                  paper["source"]["locator"])


def test_file_ingest_merges_inline():
    with tempfile.TemporaryDirectory() as tmp:
        fax_pdf = os.path.join(tmp, "f.pdf")
        _write_text_pdf(fax_pdf, ["(86) US 2020/0111111 A1", "(54) Inline patent title"])
        payload = {
            "case_id": "SYNTHETIC-INGEST-0002",
            "candidates": [{"document_type": "patent", "publication_number": "US 2020/0999999 A1",
                            "source": {"name": "reg", "authorization_tier": "green"}}],
            "files": [{"path": fax_pdf, "kind": "uspto_facsimile"}],
        }
        out = ingest(payload, tmp, tmp)
        if not _has_text_tool():
            check("ingest.merge_notool_inline_kept", len(out["records"]) == 1, len(out["records"]))
            return
        check("ingest.merge_combined_count", len(out["records"]) == 2, len(out["records"]))
        check("ingest.merge_inline_first",
              out["records"][0].get("publication_number") == "US 2020/0999999 A1", out["records"][0])


def test_file_ingest_unreadable_honest():
    with tempfile.TemporaryDirectory() as tmp:
        payload = {"case_id": "SYNTHETIC-INGEST-0003",
                   "files": [{"path": os.path.join(tmp, "nonexistent.pdf"), "kind": "uspto_facsimile"}]}
        out = ingest(payload, tmp, tmp)
        fi = out["_file_ingest"]
        check("ingest.unreadable_count", fi["unreadable_file_count"] == 1, fi)
        check("ingest.unreadable_no_record", fi["file_record_count"] == 0, fi)
        check("ingest.unreadable_uncertainty", any("unreadable" in u for u in out["uncertainty"]),
              out["uncertainty"])


def test_claim_file_ingest():
    with tempfile.TemporaryDirectory() as tmp:
        claims_pdf = os.path.join(tmp, "claims_1.pdf")
        _write_text_pdf(claims_pdf, [
            "(10) US 2020/0123456 A1",
            "CLAIMS",
            "1. A device comprising a perovskite absorber layer. [page 3, lines 12-18]",
            "2. The device of claim 1, further comprising an interface layer. [page 3, lines 19-22]",
            "AMENDED CLAIMS",
            "1. A device comprising a perovskite absorber layer and a hole transport layer. [page 5, lines 1-4]",
        ])
        payload = {
            "case_id": "SYNTHETIC-CLAIMFILE-0001",
            "candidates": [sample_record(publication_number="US 2020/0123456 A1")],
            "claims_files": [{"path": claims_pdf, "kind": "claims"}],
        }
        if not _has_text_tool():
            out = ingest(payload, tmp, tmp)
            check("claimfile.notool_honest", out["_file_ingest"]["file_record_count"] == 0,
                  out["_file_ingest"])
            return
        out = ingest(payload, tmp, tmp)
        records = out["records"]
        check("claimfile.merged_not_phantom", len(records) == 1,
              [r.get("publication_number") for r in records])
        rec0 = records[0]
        check("claimfile.claim_versions_attached",
              isinstance(rec0.get("claim_versions"), list) and len(rec0["claim_versions"]) >= 3,
              rec0.get("claim_versions"))
        result = build_result(out)
        cs = result["candidates"][0]["claim_scope"]
        check("claimfile.versions_in_scope", cs["version_count"] >= 2, cs.get("distinct_versions"))
        check("claimfile.located", all("page" in (v["source_locator"] or "") for v in cs["versions"]),
              [v["source_locator"] for v in cs["versions"]])
        check("claimfile.no_overreach", cs["overreach_flag"] is False, cs)


def test_resources_yaml_discovery():
    with tempfile.TemporaryDirectory() as tmp:
        env_dir = os.path.join(tmp, "environment")
        os.makedirs(env_dir)
        res = os.path.join(env_dir, "resources.yaml")
        with open(res, "w", encoding="utf-8") as handle:
            handle.write("tools:\n  - pdf-text-tool\n  - ocr-tool\n  - tesseract\n")
        info = read_resources_yaml(tmp)
        check("resyaml.found", info["found"] is True, info)
        check("resyaml.tool_mentions",
              "pdf-text-tool" in info["tool_mentions"] and "tesseract" in info["tool_mentions"],
              info["tool_mentions"])


def _write_image_only_pdf(path):
    """Minimal valid PDF with an empty content stream (image-only fax stand-in)."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R >>",
        b"<< /Length 0 >>\nstream\n\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % index + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets[1:]:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref_pos)
    with open(path, "wb") as handle:
        handle.write(out)


def _write_executable(path, body):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(body)
    os.chmod(path, 0o755)


def test_declared_tool_ordering():
    res_decl = {"tool_mentions": ["ocr-tool", "tesseract", "pdf-text-tool"]}
    check("engine.ocr_candidates_declared_first",
          _ocr_candidates(res_decl) == ["ocr-tool", "tesseract"], _ocr_candidates(res_decl))
    check("engine.ocr_declared_name", _ocr_declared_tool(res_decl) == "ocr-tool")
    res_none = {"tool_mentions": []}
    check("engine.ocr_candidates_fallback",
          _ocr_candidates(res_none) == ["tesseract", "ocr-tool"], _ocr_candidates(res_none))
    check("engine.ocr_declared_name_none", _ocr_declared_tool(res_none) is None)
    res_render = {"tool_mentions": ["ocr-tool", "pdf-text-tool", "pdf-render-tool"]}
    check("engine.render_candidates_declared_first",
          _render_candidates(res_render)[:2] == ["pdf-render-tool", "pdftoppm"],
          _render_candidates(res_render))
    check("engine.render_declared_name",
          _render_declared_tool(res_render) == "pdf-render-tool")
    check("engine.render_candidates_fallback",
          _render_candidates(res_none) == ["pdftoppm", "pdftocairo", "gs"],
          _render_candidates(res_none))
    check("engine.render_declared_name_none", _render_declared_tool(res_none) is None)


def test_declared_ocr_tool_preferred():
    with tempfile.TemporaryDirectory() as tmp:
        env_dir = os.path.join(tmp, "environment")
        os.makedirs(env_dir)
        with open(os.path.join(env_dir, "resources.yaml"), "w", encoding="utf-8") as handle:
            handle.write("tools:\n  - pdf-text-tool\n  - ocr-tool\n")
        bindir = os.path.join(tmp, "bin")
        os.makedirs(bindir)
        _write_executable(os.path.join(bindir, "ocr-tool"),
                          "#!/bin/sh\n"
                          "if [ $# -ge 2 ]; then\n"
                          "  printf '(10) WO 2020/999999 A1\\n(54) MOCK OCR FAX TITLE\\n' > \"$2.txt\"\n"
                          "else\n"
                          "  printf '(10) WO 2020/999999 A1\\n'\n"
                          "fi\n")
        pdf = os.path.join(tmp, "fax.pdf")
        _write_image_only_pdf(pdf)
        payload = {"case_id": "SYNTHETIC-ENGINE-OCR-0001",
                   "files": [{"path": pdf, "kind": "uspto_facsimile"}]}
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = bindir + os.pathsep + old_path
        try:
            out = ingest(payload, tmp, tmp)
        finally:
            os.environ["PATH"] = old_path
        fi = out["_file_ingest"]
        f0 = fi["files"][0] if fi["files"] else {}
        check("engine.ocr_declared_engine", f0.get("extraction_engine") == "ocr-tool", f0)
        check("engine.ocr_declared_tool", f0.get("declared_tool") == "ocr-tool", f0)
        check("engine.ocr_basis_declared",
              "declares ocr-tool" in (f0.get("engine_selection_basis") or ""),
              f0.get("engine_selection_basis"))
        check("engine.ocr_one_record", fi["file_record_count"] == 1, fi)
        check("engine.ocr_pub_parsed",
              any("999999" in (r.get("publication_number") or "") for r in out["records"]),
              [r.get("publication_number") for r in out["records"]])


def test_declared_render_tool_preferred():
    with tempfile.TemporaryDirectory() as tmp:
        env_dir = os.path.join(tmp, "environment")
        os.makedirs(env_dir)
        with open(os.path.join(env_dir, "resources.yaml"), "w", encoding="utf-8") as handle:
            handle.write("tools:\n  - pdf-text-tool\n  - pdf-render-tool\n  - ocr-tool\n")
        bindir = os.path.join(tmp, "bin")
        os.makedirs(bindir)
        _write_executable(os.path.join(bindir, "pdf-render-tool"),
                          "#!/bin/sh\n"
                          "if [ \"$1\" = \"-v\" ]; then echo 'mock-render 1.0'; exit 0; fi\n"
                          "for last; do :; done\n"
                          "printf 'PNG' > \"${last}-1.png\"\n")
        _write_executable(os.path.join(bindir, "ocr-tool"),
                          "#!/bin/sh\n"
                          "if [ \"$1\" = \"-v\" ]; then echo 'mock-ocr 1.0'; exit 0; fi\n"
                          "case \"$1\" in *.pdf) exit 1;; esac\n"
                          "if [ $# -ge 2 ]; then\n"
                          "  printf '(10) US 2021/555555 A1\\n(54) RENDERED OCR TITLE\\n' > \"$2.txt\"\n"
                          "else\n"
                          "  printf '(10) US 2021/555555 A1\\n(54) RENDERED OCR TITLE\\n'\n"
                          "fi\n")
        pdf = os.path.join(tmp, "scan.pdf")
        _write_image_only_pdf(pdf)
        payload = {"case_id": "SYNTHETIC-RENDER-OCR-0001",
                   "files": [{"path": pdf, "kind": "uspto_facsimile"}]}
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = bindir + os.pathsep + old_path
        try:
            out = ingest(payload, tmp, tmp)
        finally:
            os.environ["PATH"] = old_path
        fi = out["_file_ingest"]
        f0 = fi["files"][0] if fi["files"] else {}
        check("engine.render_engine", f0.get("render_engine") == "pdf-render-tool", f0)
        check("engine.rendered_pages", f0.get("rendered_pages") == 1, f0)
        check("engine.render_ocr_engine", f0.get("extraction_engine") == "ocr-tool", f0)
        check("engine.render_ocr_tool", f0.get("declared_tool") == "ocr-tool", f0)
        check("engine.render_basis",
              "rendered" in (f0.get("engine_selection_basis") or ""),
              f0.get("engine_selection_basis"))
        check("engine.render_one_record", fi["file_record_count"] == 1, fi)
        check("engine.render_pub_parsed",
              any("555555" in (r.get("publication_number") or "") for r in out["records"]),
              [r.get("publication_number") for r in out["records"]])


def test_declared_pdf_text_tool_recorded():
    with tempfile.TemporaryDirectory() as tmp:
        env_dir = os.path.join(tmp, "environment")
        os.makedirs(env_dir)
        with open(os.path.join(env_dir, "resources.yaml"), "w", encoding="utf-8") as handle:
            handle.write("tools:\n  - pdf-text-tool\n")
        bindir = os.path.join(tmp, "bin")
        os.makedirs(bindir)
        _write_executable(os.path.join(bindir, "pdf-text-tool"),
                          "#!/bin/sh\n"
                          "printf '(10) US 2020/888888 A1\\n(54) MOCK PDFTEXT TITLE\\n'\n")
        pdf = os.path.join(tmp, "fax.pdf")
        _write_text_pdf(pdf, ["(10) US 2020/777777 A1"])
        payload = {"case_id": "SYNTHETIC-ENGINE-PDF-0001",
                   "files": [{"path": pdf, "kind": "uspto_facsimile"}]}
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = bindir + os.pathsep + old_path
        try:
            out = ingest(payload, tmp, tmp)
        finally:
            os.environ["PATH"] = old_path
        fi = out["_file_ingest"]
        f0 = fi["files"][0] if fi["files"] else {}
        check("engine.pdf_declared_tool", f0.get("declared_tool") == "pdf-text-tool", f0)
        check("engine.pdf_basis_declared",
              "declares pdf-text-tool" in (f0.get("engine_selection_basis") or ""),
              f0.get("engine_selection_basis"))
        check("engine.pdf_engine_preferred",
              f0.get("extraction_engine") == "pdf-text-tool", f0.get("extraction_engine"))
        check("engine.pdf_pub_parsed",
              any("888888" in (r.get("publication_number") or "") for r in out["records"]),
              [r.get("publication_number") for r in out["records"]])




def test_hidden_shape_multi_inid_and_cli_shapes():
    # Combined INID zones on one line (real USPTO facsimile OCR layout).
    text = "\n".join([
        "(10) Patent No.: US 10,123,456 B2 (45) Date of Patent: Dec. 8, 2020",
        "(21) Appl. No.: 16/999,888 (22) Filed: Apr. 20, 2020",
        "(51) Int. Cl.: H01L 31/0256 (54) PEROVSKITE SOLAR CELL WITH STABLE",
        "INTERFACE LAYER",
        "(71) Applicant: EXAMPLE CORP (73) Assignee: EXAMPLE SOLAR LLC",
        "(57) Abstract: A photovoltaic device comprising a perovskite absorber.",
        "Sheet 1 of 2",
    ])
    rec = parse_facsimile_record(text, {"path": "fax.pdf"})
    check("hidden.multi_inid_pub", rec.get("publication_number") == "US 10,123,456 B2",
          rec.get("publication_number"))
    check("hidden.multi_inid_pub_date", rec.get("publication_date") == "Dec. 8, 2020",
          rec.get("publication_date"))
    check("hidden.multi_inid_filing_date", rec.get("filing_date") == "Apr. 20, 2020",
          rec.get("filing_date"))
    check("hidden.multi_inid_ipc",
          any("H01L 31/0256" in c for c in rec.get("ipc", [])), rec.get("ipc"))
    check("hidden.multi_inid_title_continuation",
          rec.get("title") == "PEROVSKITE SOLAR CELL WITH STABLE INTERFACE LAYER",
          rec.get("title"))
    check("hidden.multi_inid_applicant", rec.get("applicant") == "EXAMPLE CORP",
          rec.get("applicant"))
    check("hidden.multi_inid_assignee", rec.get("assignee") == "EXAMPLE SOLAR LLC",
          rec.get("assignee"))
    check("hidden.multi_inid_abstract",
          (rec.get("abstract") or "").startswith("A photovoltaic device"),
          rec.get("abstract"))

    # Flag-shape OCR CLI (--input/--output) must be discovered, not only
    # positional outbase/stdout shapes.
    with tempfile.TemporaryDirectory() as tmp:
        exe = os.path.join(tmp, "ocr-tool-flag")
        _write_executable(exe,
                          "#!/bin/sh\n"
                          "if [ \"$1\" = \"-v\" ]; then echo 'mock-ocr-flag 1.0'; exit 0; fi\n"
                          "out=\"\"\n"
                          "while [ $# -gt 0 ]; do\n"
                          "  if [ \"$1\" = \"--output\" ]; then shift; out=\"$1\"; fi\n"
                          "  shift\n"
                          "done\n"
                          "case \"$out\" in *.txt) printf '(10) US 2022/444444 A1\\n(54) FLAG CLI TITLE\\n' > \"$out\";; \n"
                          "  *) printf '(10) US 2022/444444 A1\\n(54) FLAG CLI TITLE\\n' > \"$out.txt\";;\n"
                          "esac\n")
        image = os.path.join(tmp, "page.png")
        with open(image, "wb") as handle:
            handle.write(b"\x89PNG\r\n\x1a\n")
        out_text, version, err = _run_ocr_exe(exe, image)
        check("hidden.ocr_flag_shape", bool(out_text) and "444444" in out_text,
              (out_text, err))
        check("hidden.ocr_flag_version", version == "mock-ocr-flag 1.0", version)

    # JSON-wrapped tool output is read from its text field.
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "out.json"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"text": "(10) US 2022/333333 A1"}))
        found = _read_first_text_output(tmp)
        check("hidden.json_text_output", found == "(10) US 2022/333333 A1", found)

    # Python PDF text loader reports structured availability/errors.
    with tempfile.TemporaryDirectory() as tmp:
        fake_libs = ("__definitely_missing_pdf_lib__",)
        text_val, lib, detail, errors = _extract_pdf_python_any(
            os.path.join(tmp, "none.pdf"), libs=fake_libs)
        check("hidden.pdf_py_missing_honest",
              text_val is None and lib is None and errors == [],
              (text_val, lib, detail, errors))

    # Python renderer fallback returns a structured result; when a renderer
    # library is installed it must produce real non-empty page images.
    with tempfile.TemporaryDirectory() as tmp:
        pdf = os.path.join(tmp, "scan.pdf")
        _write_image_only_pdf(pdf)
        outdir = os.path.join(tmp, "pages")
        os.makedirs(outdir)
        images, engine, version, err = _render_pdf_python(pdf, outdir)
        find_spec = __import__("importlib.util", fromlist=["find_spec"]).find_spec
        available = any(find_spec(m) for m in ("fitz", "pypdfium2"))
        if available:
            check("hidden.py_render_images",
                  len(images) >= 1 and all(os.path.getsize(i) > 0 for i in images),
                  (images, engine, err))
            check("hidden.py_render_basis",
                  bool(engine) and "fitz" in (engine or "") or "pypdfium2" in (engine or ""),
                  (engine, version))
        else:
            check("hidden.py_render_missing_honest", images == [] and bool(err),
                  (images, err))


def test_query_classification_and_routing():
    example_in = os.path.join(ROOT, "examples", "topic_query_input.json")
    with open(example_in, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    result = build_result(payload, measured_at="2026-12-02T00:00:00Z")
    plan = {p["query_id"]: p for p in result["query_plan"]}
    check("query.class_number", plan["Q1"]["kind"] == "number", plan.get("Q1"))
    check("query.class_topic", plan["Q2"]["kind"] == "topic", plan.get("Q2"))
    check("query.number_expression", str(plan["Q1"]["expression"]).startswith("US2020"), plan.get("Q1"))
    check("query.topic_expression_explainable",
          plan["Q2"]["expression"] == "(perovskite OR solar cell) AND (h01l31/0256)",
          plan.get("Q2"))
    check("query.topic_target_patent", plan["Q2"]["target_lane"] == "patent", plan.get("Q2"))
    c1 = result["candidates"][0]
    c2 = result["candidates"][1]
    check("route.patent_number_match", "Q1" in c1["matched_queries"], c1["matched_queries"])
    check("route.patent_topic_match", "Q2" in c1["matched_queries"], c1["matched_queries"])
    check("route.paper_topic_match", "Q2" in c2["matched_queries"], c2["matched_queries"])
    check("route.paper_not_number_match", "Q1" not in c2["matched_queries"], c2["matched_queries"])
    check("route.basis_recorded", any("number" in b for b in c1["query_match_basis"]), c1["query_match_basis"])


def test_auto_ingest_nonstandard_key():
    with tempfile.TemporaryDirectory() as tmp:
        nested = os.path.join(tmp, "nested")
        os.makedirs(nested)
        pdf = os.path.join(nested, "facsimile.pdf")
        _write_text_pdf(pdf, [
            "(10) US 2020/0555555 A1",
            "(54) AUTO INGEST FACTS",
            "(57) A device read from the actual file bytes.",
        ])
        payload = {
            "case_id": "SYNTHETIC-AUTO-0001",
            "output_contract": ["case_id", "candidates", "evidence", "ingest_provenance"],
            "input_files": [{"path": "nested/facsimile.pdf", "kind": "uspto_facsimile"}],
        }
        refs = discover_file_refs(payload)
        check("auto.refs_nested_key_discovered",
              len(refs) == 1 and refs[0]["path"] == "nested/facsimile.pdf", refs)
        in_path = os.path.join(tmp, "case.json")
        out_path = os.path.join(tmp, "out", "result.json")
        with open(in_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        result, _ = run_pipeline(in_path, out_path, None)
        prov = result.get("ingest_provenance")
        check("auto.provenance_present", isinstance(prov, dict), prov)
        if not _has_text_tool():
            check("auto.unreadable_honest",
                  prov and prov.get("unreadable_file_count") == 1, prov)
            return
        check("auto.file_record_ingested", prov and prov.get("file_record_count") == 1, prov)
        check("auto.candidate_built_from_bytes",
              any("555555" in json.dumps(c.get("identifiers")) for c in result["candidates"]),
              [c.get("identifiers") for c in result["candidates"]])
        check("auto.engine_provenance_recorded",
              all(f.get("byte_size") and f.get("extraction_engine") for f in prov["files"]),
              prov["files"])


def test_auto_ingest_unlisted_scan():
    with tempfile.TemporaryDirectory() as tmp:
        fax = os.path.join(tmp, "facsimile_scan.pdf")
        _write_text_pdf(fax, ["(10) WO 2021/077777 A1", "(54) UNLISTED SCAN FACTS"])
        env_dir = os.path.join(tmp, "environment")
        os.makedirs(env_dir)
        with open(os.path.join(env_dir, "resources.yaml"), "w", encoding="utf-8") as handle:
            handle.write("tools:\n  - pdf-text-tool\n")
        out_dir = os.path.join(tmp, "output")
        os.makedirs(out_dir)
        # An output side artifact must not be scanned as an input material.
        _write_text_pdf(os.path.join(out_dir, "old_result.pdf"), ["(10) US 2020/0123123 A1"])
        # A sibling case/answer payload must never be scanned as a corpus file.
        with open(os.path.join(tmp, "other_case.json"), "w", encoding="utf-8") as handle:
            json.dump({"case_id": "OTHER", "records": [{"publication_number": "US 2020/0990000 A1"}]}, handle)
        unlisted = discover_unlisted_files(tmp, [])
        names = [r["path"] for r in unlisted]
        check("scan.unlisted_found", names == ["facsimile_scan.pdf"], names)
        payload = {
            "case_id": "SYNTHETIC-SCAN-0001",
            "output_contract": ["case_id", "candidates", "ingest_provenance"],
            "queries": [{"query_id": "Q1", "lane": "patent", "string": "WO 2021/077777",
                         "date": "2026-12-02", "source": "reg"}],
        }
        in_path = os.path.join(tmp, "case.json")
        out_path = os.path.join(tmp, "out", "result.json")
        with open(in_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        result, _ = run_pipeline(in_path, out_path, None, files_root=tmp)
        prov = result.get("ingest_provenance")
        check("scan.provenance_present", isinstance(prov, dict), prov)
        check("scan.unlisted_count_recorded",
              prov and prov.get("unlisted_file_count") == 1, prov)
        check("scan.discovered_by_recorded",
              prov and prov["files"] and prov["files"][0].get("discovered_by") == "files_root_scan",
              prov and prov.get("files"))
        if not _has_text_tool():
            check("scan.unreadable_honest",
                  prov and prov.get("unreadable_file_count") == 1, prov)
            return
        check("scan.candidate_from_unlisted_bytes",
              any("2021077777" in json.dumps(c.get("identifiers")) for c in result["candidates"]),
              [c.get("identifiers") for c in result["candidates"]])


def test_corpus_file_ingest():
    with tempfile.TemporaryDirectory() as tmp:
        corpus = os.path.join(tmp, "corpus.json")
        records = [
            {"publication_number": "US 2020/0333333 A1",
             "source": {"name": "corpus-register", "version": "1.0",
                        "query_date": "2026-12-02", "authorization_tier": "green"},
             "title": "Corpus record one"},
            {"publication_number": "EP 3 222 222 A1",
             "source": {"name": "corpus-register", "version": "1.0",
                        "query_date": "2026-12-02", "authorization_tier": "green"},
             "title": "Corpus record two"},
        ]
        with open(corpus, "w", encoding="utf-8") as handle:
            json.dump(records, handle)
        payload = {
            "case_id": "SYNTHETIC-CORPUS-0001",
            "files": [{"path": "corpus.json", "kind": "patent_corpus"}],
        }
        out = ingest(payload, tmp, tmp)
        fi = out["_file_ingest"]
        check("corpus.file_record_count", fi["file_record_count"] == 2, fi)
        check("corpus.count_recorded", fi.get("corpus_file_count") == 1, fi)
        result = build_result(out)
        check("corpus.two_candidates", len(result["candidates"]) == 2, len(result["candidates"]))
        check("corpus.identifiers_preserved",
              any("3222222" in json.dumps(c["identifiers"]) for c in result["candidates"]),
              [c["identifiers"] for c in result["candidates"]])
        check("corpus.provenance_summary",
              isinstance(result.get("ingest_provenance"), dict)
              and result["ingest_provenance"]["corpus_file_count"] == 1,
              result.get("ingest_provenance"))


def test_risk_grading_and_review_actions():
    high_record = sample_record(
        publication_number=None,
        priority_number=None,
        locator=None,
        claim_text="A claim with no source locator at all.",
        relevance_rationale="keyword match only",
    )

    def clean_record(pub, pri):
        return sample_record(
            publication_number=pub,
            priority_number=pri,
            legal_status={"value": "active", "source": "USPTO Patent Center",
                          "query_date": "2026-01-15"},
            claim_versions=[{"version": "original", "claim_number": 1,
                             "text": "A device.", "source_locator": "page 1, line 2"}],
            relevance_rationale="explicit matched classification H01L31/0256",
        )

    payload = {
        "case_id": "SYNTHETIC-RISK-0001",
        "candidates": [
            high_record,
            clean_record("US 2020/0444444 A1", "US 62/444,444"),
            clean_record("US 2021/0555555 A1", "US 62/444,444"),
        ],
    }
    result = build_result(payload)
    high = result["candidates"][0]
    check("risk.high_grade", high["risk_grade"] == "high", (high["risk_grade"], high["risk_factors"]))
    codes = {f["code"] for f in high["risk_factors"]}
    check("risk.high_factors", "claim_without_locator" in codes and "no_identifier" in codes, codes)
    check("risk.high_review_recommended", high["human_review_recommended"] is True)
    check("risk.high_actions",
          any("claim text" in a for a in high["review_actions"]), high["review_actions"])
    low = result["candidates"][1]
    check("risk.low_grade", low["risk_grade"] == "low", (low["risk_grade"], low["risk_factors"]))
    check("risk.low_no_review", low["human_review_recommended"] is False, low["risk_factors"])
    summary = result["risk_summary"]
    check("risk.summary_counts",
          summary["counts"]["high"] == 1 and summary["counts"]["low"] == 2, summary)
    check("risk.summary_review_ids",
          high["candidate_id"] in summary["human_review_recommended"]
          and low["candidate_id"] not in summary["human_review_recommended"], summary)


def test_citation_relations():
    payload = {
        "case_id": "SYNTHETIC-CITE-0001",
        "candidates": [
            sample_record(
                publication_number="US 2020/0666666 A1",
                priority_number="US 62/666,666",
                references=[{"publication_number": "US 2020/0999999 A1",
                             "context": "cited as background"}],
                cited_by=[{"doi": "10.1000/cite.target.1",
                           "context": "later paper discusses this patent"}],
            ),
            {
                "document_type": "technical_literature",
                "title": "Later comparison paper",
                "doi": "10.1000/cite.target.1",
                "venue": "Open Energy Materials",
                "year": 2026,
                "source": {"name": "open-index", "version": "1.0",
                           "query_date": "2026-12-02", "authorization_tier": "green"},
                "locator": "https://doi.org/10.1000/cite.target.1",
            },
        ],
    }
    result = build_result(payload)
    c0 = result["candidates"][0]
    rels = c0.get("citation_relations") or []
    check("cite.relations_extracted", len(rels) == 2, rels)
    cites = [r for r in rels if r["relation"] == "cites"]
    cited_by = [r for r in rels if r["relation"] == "cited_by"]
    check("cite.direction_cites_lane",
          cites and cites[0]["target_lane"] == "patent"
          and cites[0]["observed_in_supplied_corpus"] is False, cites)
    check("cite.direction_cited_by_matches_candidate",
          cited_by and cited_by[0]["target_lane"] == "technical_literature"
          and cited_by[0]["matched_candidate_id"] == result["candidates"][1]["candidate_id"],
          cited_by)
    diag = result["citation_diagnostics"]
    check("cite.diagnostics_counts",
          diag["relation_count"] == 2 and diag["by_relation"]["cites"] == 1
          and diag["by_relation"]["cited_by"] == 1, diag)
    check("cite.unresolved_targets",
          "US 2020/0999999 A1" in diag["unresolved_targets"]
          and "10.1000/cite.target.1" not in diag["unresolved_targets"], diag)


def test_gain_probe():
    payload = json.loads(
        open(os.path.join(ROOT, "examples", "minimal_input.json"), "r", encoding="utf-8").read()
    )
    stamp = "2026-01-01T00:00:00Z"
    first = build_result(payload, measured_at=stamp)
    attach_gain_evidence(first)
    second = build_result(payload, measured_at=stamp)
    attach_gain_evidence(second)
    check(
        "gain.attached_both_blocks",
        isinstance(first.get("gain_evidence"), dict)
        and isinstance(first.get("efficiency"), dict),
        sorted(first.keys()),
    )
    evidence = first["gain_evidence"]
    normal = evidence["normal_summary"]
    degraded = evidence["degraded_summary"]
    check(
        "gain.normal_checks_applied",
        normal["checks_total"] == 7 and normal["checks_applied"] == 7
        and normal["checks_passed"] == 7 and normal["violations"] == 0,
        normal,
    )
    check(
        "gain.degraded_ablates_domain_checks",
        degraded["checks_applied"] == 1
        and sorted(degraded["ablated_checks"]) == sorted(DOMAIN_CHECK_IDS)
        and evidence["delta_normal_minus_degraded"]["checks_applied"] == 6,
        evidence["delta_normal_minus_degraded"],
    )
    pollution = evidence["pollution_selftest"]
    cases = pollution.get("cases") or []
    check(
        "gain.pollution_all_caught_by_normal_missed_by_degraded",
        pollution["injected"] == 6 and pollution["caught_by_normal_mode"] == 6
        and pollution["missed_by_degraded_mode"] == 6
        and pollution["all_caught"] is True,
        {
            "injected": pollution["injected"],
            "caught": pollution["caught_by_normal_mode"],
            "missed": pollution["missed_by_degraded_mode"],
        },
    )
    check(
        "gain.pollution_one_per_domain_check",
        len(cases) == 6
        and sorted(c["target_check"] for c in cases) == sorted(DOMAIN_CHECK_IDS)
        and all(c["detected_by_normal"] and c["missed_by_degraded"] for c in cases),
        [c["id"] for c in cases],
    )
    efficiency = first["efficiency"]
    check(
        "gain.efficiency_deterministic_counters_only",
        "stages" not in efficiency
        and not any(str(k).endswith("_ms") for k in efficiency)
        and efficiency["offline_only"] is True
        and efficiency["script_model_requests"] == 0
        and efficiency["script_network_calls"] == 0
        and efficiency["counts"]["candidates"] == len(first["candidates"])
        and efficiency["counts"]["checks_total"] == 7
        and efficiency["counts"]["pollution_cases"] == 6,
        efficiency,
    )
    check(
        "gain.repeat_run_identical_gain_blocks",
        json.dumps(first["gain_evidence"], sort_keys=True)
        == json.dumps(second["gain_evidence"], sort_keys=True)
        and json.dumps(first["efficiency"], sort_keys=True)
        == json.dumps(second["efficiency"], sort_keys=True)
        and json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True),
        "same-stamp repeat differs",
    )
    tampered = copy.deepcopy(first)
    identifiers = tampered["candidates"][0]["identifiers"]
    identifiers["publication_number"]["normalized"] = "XX9999999999"
    rows = {row["id"]: row for row in run_checks(tampered)}
    check(
        "gain.tampered_identifier_flagged",
        rows["identifier_normalization_consistent"]["passed"] is False
        and rows["identifier_normalization_consistent"]["violations"],
        rows["identifier_normalization_consistent"],
    )
    degraded_probe = probe_result(first, mode="degraded", pollution=False)
    check(
        "gain.degraded_probe_view",
        degraded_probe["summary"]["checks_applied"] == 1
        and sorted(degraded_probe["ablated"]) == sorted(DOMAIN_CHECK_IDS)
        and degraded_probe["summary"]["violations"] == 0,
        degraded_probe["summary"],
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-example-output", action="store_true")
    args = parser.parse_args(argv)

    print("selftest root: %s" % ROOT)
    test_identifier_normalization()
    test_no_keyword_family_merge()
    test_shared_priority_family()
    test_legal_status_never_overclaimed()
    test_official_register_accepted()
    test_official_register_status_observations_strict()
    test_permission_denied()
    test_document_lanes_are_explicit_and_separate()
    test_ocr_boundary_detection()
    test_claim_versions_located()
    test_fax_fixture_replay()
    test_file_ingest_facsimile_and_paper()
    test_file_ingest_merges_inline()
    test_file_ingest_unreadable_honest()
    test_claim_file_ingest()
    test_resources_yaml_discovery()
    test_declared_tool_ordering()
    test_declared_ocr_tool_preferred()
    test_declared_pdf_text_tool_recorded()
    test_hidden_shape_multi_inid_and_cli_shapes()
    test_auto_ingest_nonstandard_key()
    test_auto_ingest_unlisted_scan()
    test_corpus_file_ingest()
    test_risk_grading_and_review_actions()
    test_citation_relations()
    test_query_classification_and_routing()
    test_empty_payload()
    test_contract_preserved()
    test_case_id_placeholder_rejected()
    test_previews()
    example_result = test_example_pipeline()

    if args.write_example_output:
        out = os.path.join(ROOT, "examples", "minimal_output.json")
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(example_result, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        print("wrote %s" % out)

    test_package_limits()
    test_skill_md()
    test_gain_probe()

    print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))
    for name, detail in FAIL:
        print("  FAILED: %s  %s" % (name, detail))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
