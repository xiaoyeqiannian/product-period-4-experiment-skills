#!/usr/bin/env python3
"""Concrete falsification harness for the three candidate hypotheses.

H1 att-8605883ad7 (scan + evidence + deterministic classify/rename + hash dedup + logs):
    every input file must either land as an artifact, or the run must be status=partial
    with a recorded failure. Same-name-different-source must not be silently lost.
H2 att-870dada923 (version relation graph):
    preprint / formal version / supplement sharing a DOI or normalized title+year must be
    linked with an explicit relation type and a retained-vs-archived decision; different
    works must not be merged.
H3 att-94b6dc4f3c (idempotent transactional batch):
    re-running --apply must not duplicate side effects, must leave the source tree
    byte-identical, must not leave half-written destinations, and operations must replay.

Run: python3 submission/tests/verify_fixtures.py
Exit 0 only when every assertion passes.
"""
import csv
import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parent.parent.parent          # challenge work dir
SCRIPT = HERE.parent.parent / "scripts" / "organize.py"
TRACKED = ["manifest.csv", "operations.jsonl", "result.json"]


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tree_snapshot(root: Path):
    return {str(p.relative_to(root)): sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def run(inp: Path, out: Path, apply=False, case=None):
    cmd = [sys.executable, str(SCRIPT), "--input", str(inp), "--output", str(out)]
    if case is not None:
        cmd.extend(["--case", str(case)])
    if apply:
        cmd.append("--apply")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, f"organize.py exit {r.returncode}: {r.stderr}"
    return json.loads((out / "result.json").read_text())


def load_ops(out: Path):
    return [json.loads(l) for l in (out / "operations.jsonl").read_text().splitlines() if l.strip()]


def atomic_no_half_product():
    """Falsify the atomic-copy claim on the module actually under test.

    Interrupt copy2 deterministically (write partial bytes, then raise). With
    write-temp + os.replace semantics no file may exist at the final target
    path; a bare copy2 leaves a truncated half-product there. Returns
    (interruption_raised, final_target_exists).
    """
    spec = importlib.util.spec_from_file_location("org_under_test", SCRIPT)
    org = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(org)
    tmp = Path(tempfile.mkdtemp(prefix="atomic-probe-"))
    try:
        src = tmp / "src.txt"
        src.write_bytes(b"x" * 4096)
        tgt = tmp / "landed" / "dst.txt"
        tgt.parent.mkdir(parents=True, exist_ok=True)
        real = shutil.copy2

        def fake(s, d, *a, **k):
            Path(d).write_bytes(b"partial")
            raise RuntimeError("simulated interruption mid-copy")

        org.shutil.copy2 = fake
        raised = False
        try:
            org.atomic_copy(src, tgt)
        except RuntimeError:
            raised = True
        finally:
            org.shutil.copy2 = real
        return raised, tgt.exists()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + ((" :: " + detail) if detail and not cond else ""))


def write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def fixture_conflict(tmp: Path):
    inp = tmp / "conflict_in"
    # same filename AND same extracted title -> same destination; different work bodies
    write(inp / "a" / "paper.txt", "Shared Title\nAlpha body\n10.1111/alpha.1\n")
    write(inp / "b" / "paper.txt", "Shared Title\nBeta body\n10.2222/beta.2\n")
    return inp


def fixture_versions(tmp: Path):
    inp = tmp / "versions_in"
    write(inp / "preprint.txt",
          "Deep Learning for Molecules\nAuthors: Alice Zhang, Bob Li\nYear: 2022\n"
          "arXiv preprint\n10.5555/abc.1\n")
    write(inp / "formal.txt",
          "Deep Learning for Molecules\nAuthors: Alice Zhang, Bob Li\nYear: 2023\n"
          "Journal of Chemical ML\n10.5555/abc.1\n")
    write(inp / "supplement.txt",
          "Deep Learning for Molecules - Supplementary\n"
          "Authors: Alice Zhang, Bob Li\nYear: 2023\n10.5555/abc.1\n")
    write(inp / "different.txt",
          "Deep Learning for Materials\nAuthors: Carol Wu\nYear: 2023\n10.9999/other.9\n")
    # no DOI: must fall back to normalized title + authors + year
    write(inp / "nodoi_a.txt",
          "Graph Neural Networks for Chemistry\nAuthors: Dana Kim\nYear: 2021\narXiv preprint\n")
    write(inp / "nodoi_b.txt",
          "Graph Neural Networks for Chemistry\nAuthors: Dana Kim\nYear: 2021\n"
          "Journal of Graph Chemistry\n")
    return inp


def fixture_title_only(tmp: Path):
    """Two different works sharing a generic title with NO stable identifier.

    No DOI, no authors line, no year: the title+author+year fallback key
    degenerates to title only, so the pair must stay independent and be
    reported as ambiguous, not silently merged as one work.
    """
    inp = tmp / "titleonly_in"
    write(inp / "a.txt", "Molecular Dynamics of Water\nSimulation study A, method X.\n")
    write(inp / "b.txt", "Molecular Dynamics of Water\nExperimental study B, method Y.\n")
    return inp


def fixture_same_author_no_year(tmp: Path):
    """Two different works, same title AND same author, but NO DOI and NO year.

    Only one stable field (author) is shared, so the fallback key must not be
    treated as a verified work identity: keep the nodes independent and record
    the ambiguity. This is the non-DOI negative control requested in the review.
    """
    inp = tmp / "sameauthor_in"
    write(inp / "a.txt", "Molecular Dynamics of Water\nAuthors: Sam Lee\nStudy A.\n")
    write(inp / "b.txt", "Molecular Dynamics of Water\nAuthors: Sam Lee\nStudy B.\n")
    return inp


def fixture_permission(tmp: Path):
    inp = tmp / "perm_in"
    write(inp / "readable.txt", "Readable content\nYear: 2020\n")
    locked = inp / "locked.txt"
    write(locked, "Secret content\n")
    os.chmod(locked, 0)
    return inp


def main():
    tmp = Path(tempfile.mkdtemp(prefix="litskill-verify-"))
    try:
        # ---- H1: same-name different source must both land -------------------
        inp = fixture_conflict(tmp)
        out = tmp / "conflict_out"
        res = run(inp, out, apply=True)
        landed_shas = {sha(out / o["destination"]) for o in res["operations"]
                       if (out / o["destination"]).exists()}
        input_shas = {sha(p) for p in inp.rglob("*") if p.is_file()}
        check("H1.conflict.both-inputs-land", landed_shas == input_shas,
              f"missing distinct content: landed={len(landed_shas)} input={len(input_shas)} "
              f"operations={json.dumps(res['operations'], ensure_ascii=False)}")
        actions = [o["action"] for o in res["operations"]]

        def _landed(rel):
            # A source is only "landed" when some operation for that exact
            # source points at a destination whose bytes hash to that source's
            # own sha256. A bare destination.exists() is satisfied by a
            # *different* source silently occupying the same path, so it cannot
            # witness per-file landing on its own.
            for o in res["operations"]:
                if o["source_path"] != rel:
                    continue
                dest = out / o["destination"]
                if dest.exists() and o.get("sha256") and sha(dest) == o["sha256"]:
                    return True
            return False

        not_landed = [m["source_path"] for m in res["materials"] if not _landed(m["source_path"])]
        named_in_failures = {f.get("source_path") for f in res["failures"]}
        check("H1.conflict.no-silent-loss",
              (not not_landed) or (res["status"] == "partial" and set(not_landed) <= named_in_failures),
              f"not_landed={not_landed} actions={actions} status={res['status']} failures={res['failures']}")
        # every input path must appear in materials AND in operations
        mats = {m["source_path"] for m in res["materials"]}
        check("H1.coverage.all-inputs-in-materials", mats == {"a/paper.txt", "b/paper.txt"}, str(mats))
        check("H1.evidence.sha256-present",
              all(m.get("sha256") for m in res["materials"]), "missing sha256")
        with (out / "manifest.csv").open(newline="") as stream:
            rows = {row["source_path"]: row for row in csv.DictReader(stream)}
        check("H1.manifest.rollback-mapping",
              all(row["destination"] and row["permissions"] and row["action"] and row["rollback"]
                  for row in rows.values()) and len(rows) == 2, f"rows={rows}")

        dup = tmp / "duplicates_in"
        write(dup / "a.pdf.txt", "Same Work\nAuthors: Ann Lee\nYear: 2024\n10.1234/same.1\n")
        write(dup / "copy.pdf.txt", "Same Work\nAuthors: Ann Lee\nYear: 2024\n10.1234/same.1\n")
        dupres = run(dup, tmp / "duplicates_out", apply=True)
        check("H1.exact-duplicates.not-version-differences",
              len(dupres["duplicates"]) == 1 and not dupres["versions"],
              f"duplicates={dupres['duplicates']} versions={dupres['versions']}")

        broken = tmp / "broken_in"
        broken.mkdir()
        (broken / "broken.pdf").write_bytes(b"not a valid PDF")
        brokenres = run(broken, tmp / "broken_out", apply=True)
        check("H1.damaged-pdf.honest-partial",
              brokenres["status"] == "partial" and any(f["source_path"] == "broken.pdf" for f in brokenres["failures"]),
              f"status={brokenres['status']} failures={brokenres['failures']}")

        # ---- H1: permission / unreadable file => partial + failure -----------
        outp = tmp / "perm_out"
        resp = run(fixture_permission(tmp), outp, apply=True)
        perm_rec = [m for m in resp["materials"] if m["source_path"] == "locked.txt"]
        failed_named = any("locked.txt" in str(f.get("source_path", "")) for f in resp["failures"])
        check("H1.permission.recorded-or-failed",
              failed_named or (bool(perm_rec) and resp["status"] == "partial"),
              f"status={resp['status']} failures={resp['failures']} mats={[m['source_path'] for m in resp['materials']]}")

        # ---- H2: version relations -------------------------------------------
        outv = tmp / "versions_out"
        resv = run(fixture_versions(tmp), outv)
        vers = resv["versions"]
        check("H2.versions.not-empty", len(vers) > 0, f"versions={vers}")
        relations = {v.get("relation") for v in vers}
        check("H2.versions.typed-relation",
              relations and relations != {"same_work_candidate"},
              f"relations={relations}")
        check("H2.versions.different-work-not-merged",
              all("different.txt" not in json.dumps(v) for v in vers),
              f"versions={json.dumps(vers, ensure_ascii=False)}")
        check("H2.versions.title-author-year-fallback",
              any(v.get("work_key") and v["work_key"][0] == "tay" for v in vers),
              f"no title/author/year fallback relation in {json.dumps(vers, ensure_ascii=False)}")

        # fallback degenerates to title-only (no DOI/author/year): must not merge
        outt = tmp / "titleonly_out"
        rest = run(fixture_title_only(tmp), outt)
        check("H2.versions.title-only-not-merged",
              not any("a.txt" in json.dumps(v) or "b.txt" in json.dumps(v) for v in rest["versions"]),
              f"versions={json.dumps(rest['versions'], ensure_ascii=False)}")
        check("H2.versions.title-only-recorded-ambiguous",
              any({p for p in g.get("paths", [])} == {"a.txt", "b.txt"}
                  for g in rest.get("ambiguous_versions", [])),
              f"ambiguous={json.dumps(rest.get('ambiguous_versions'), ensure_ascii=False)}")
        # same title AND same author but no DOI/year => only one stable field
        outs = tmp / "sameauthor_out"
        ress = run(fixture_same_author_no_year(tmp), outs)
        check("H2.versions.same-author-no-year-not-merged",
              not any("a.txt" in json.dumps(v) or "b.txt" in json.dumps(v)
                      for v in ress["versions"]),
              f"versions={json.dumps(ress['versions'], ensure_ascii=False)}")
        check("H2.versions.same-author-no-year-recorded-ambiguous",
              any({p for p in g.get("paths", [])} == {"a.txt", "b.txt"}
                  for g in ress.get("ambiguous_versions", [])),
              f"ambiguous={json.dumps(ress.get('ambiguous_versions'), ensure_ascii=False)}")
        md = {m["source_path"]: m["metadata"] for m in resv["materials"]}
        check("H2.metadata.authors-populated",
              bool(md["preprint.txt"].get("authors")), f"authors={md['preprint.txt'].get('authors')}")
        check("H2.metadata.journal-populated",
              bool(md["formal.txt"].get("journal")), f"journal={md['formal.txt'].get('journal')}")
        # supplement must be classified/related distinctly (not by a default type)
        supp = next((m for m in resv["materials"] if m["source_path"] == "supplement.txt"), None)
        check("H2.supplement.recognized",
              supp is not None and (
                  supp["classification"]["type"] == "supplement" or
                  any(v.get("source_path") == "supplement.txt" and v.get("relation") == "supplement_of"
                      for v in vers)),
              f"supplement materials={None if supp is None else supp['classification']} versions={json.dumps(vers, ensure_ascii=False)}")
        classes = {m["source_path"]: m["classification"]["type"] for m in resv["materials"]}
        check("H2.classification.formal-is-journal", classes["formal.txt"] == "journal", str(classes))
        admin = tmp / "admin_in"
        write(admin / "legacy_author_notes.txt", "Administrative note: Chen et al. preprint was superseded by the 2023 journal article.\n")
        adminres = run(admin, tmp / "admin_out")
        adminclass = adminres["materials"][0]["classification"]
        check("H2.classification.admin-note-not-preprint",
              adminclass["type"] == "other" and "administrative_note" in adminclass["evidence"], str(adminclass))

        # ---- H3: idempotence / no half-products / source untouched ----------
        inph = fixture_versions(tmp)
        outh = tmp / "idem_out"
        before = tree_snapshot(inph)
        r1 = run(inph, outh, apply=True)
        snap1 = tree_snapshot(outh)
        m1 = (outh / "manifest.csv").read_text()
        ops1 = load_ops(outh)
        r2 = run(inph, outh, apply=True)
        snap2 = tree_snapshot(outh)
        m2 = (outh / "manifest.csv").read_text()
        ops2 = load_ops(outh)

        def artifacts(snap):
            return {k: v for k, v in snap.items() if Path(k).name not in TRACKED}

        check("H3.source.byte-identical", before == tree_snapshot(inph), "source mutated")
        stable_m1 = [{k: v for k, v in row.items() if k != "action"} for row in csv.DictReader(m1.splitlines())]
        stable_m2 = [{k: v for k, v in row.items() if k != "action"} for row in csv.DictReader(m2.splitlines())]
        check("H3.rerun.manifest-stable", stable_m1 == stable_m2, "stable manifest fields changed across rerun")
        check("H3.rerun.no-duplicate-side-effects",
              all(o["action"] == "already_present" for o in ops2),
              f"second-run actions={[o['action'] for o in ops2]}")
        check("H3.rerun.tree-stable", artifacts(snap1) == artifacts(snap2),
              "landed artifact tree changed across rerun")
        check("H3.no-temp-leaks",
              not any(p.name.startswith(".tmp") or p.name.endswith(".part") for p in outh.rglob("*")),
              "temp/partial files left behind")
        # Atomicity itself must be distinguishable from a bare copy. "no .part
        # left behind after a clean run" cannot tell the two apart (a bare
        # copy2 also leaves no .part); interrupting mid-copy can.
        raised, half = atomic_no_half_product()
        check("H3.atomic.no-half-product-on-interrupt",
              raised and not half,
              f"interrupted={raised} final_target_exists={half} "
              "(bare copy2 leaves a truncated destination, so this must FAIL for it)")

        case = tmp / "case.json"
        case.write_text(json.dumps({"case_id": "fixture-contract-1", "search_queries": ["Deep Learning", "no-such-material"], "output_contract": {
            "case_id": "string", "materials": "array", "administrative_notes": "array", "search_results": "array", "sources": "array", "uncertainty": "array"}}))
        contract_result = run(fixture_versions(tmp), tmp / "contract_out", apply=True, case=case)
        check("H1.contract.case-id-and-core-preserved",
              contract_result["case_id"] == "fixture-contract-1" and len(contract_result["materials"]) == 6)
        check("H1.contract.extra-fields-retained-unresolved",
              contract_result["administrative_notes"] is None and len(contract_result["search_results"]) == 2)
        check("H1.contract.sources-and-uncertainty-populated",
              len(contract_result["sources"]) == 6 and isinstance(contract_result["uncertainty"], list))
        search_output = tmp / "contract_out"
        index = json.loads((search_output / "search_index.json").read_text())
        hits = json.loads((search_output / "search_results.json").read_text())
        check("H1.search.index-covers-inputs",
              len(index) == 6 and all(row.get("source_path") and row.get("excerpt") for row in index))
        check("H1.search.results-are-evidence-linked-and-empty-honestly",
              hits[0]["query"] == "Deep Learning" and len(hits[0]["matches"]) == 4
              and all(row["sha256"] and row["matched_fields"] for row in hits[0]["matches"])
              and hits[1] == {"query": "no-such-material", "matches": []})
    finally:
        for p in Path(tmp).rglob("*"):
            try:
                os.chmod(p, stat.S_IRWXU)
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)

    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\nSUMMARY: {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    if failed:
        print("FAILED: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
