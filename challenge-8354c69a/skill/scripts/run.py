#!/usr/bin/env python3
"""End-to-end Skill entry point.

Reads the evaluator-provided `/input/case.json` (and any material files under
`/input`), extracts numeric series from the actual source files when the case
does not already supply them, runs the deterministic interpretation, and writes
`/app/output/result.json` plus a human-readable `/app/output/interpretation.md`.

Usage (discover the skill dir; the mount name is not fixed — see SKILL.md):
    SKILL_DIR="$(dirname "$(find /skills -maxdepth 3 -name run.py -path '*/scripts/run.py' 2>/dev/null | head -1)")"
    python "$SKILL_DIR/run.py" --input /input/case.json --output /app/output/result.json

It reuses `interpret.py` for the numeric analysis and `extract.py` for reading
CSV/TSV/JSON/Excel/MATLAB/.m files, so a case that ships a workbook or a .mat
export is read end-to-end instead of requiring a pre-extracted answer layer.
A PDF is read as a source document (verbatim text for grounding), not a series.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path

import extract as extract_mod

MODULE_PATH = Path(__file__).with_name("interpret.py")
spec = importlib.util.spec_from_file_location("interpret", MODULE_PATH)
interpret_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(interpret_mod)


def _files_read(input_dir, not_verifiable):
    records = []
    for path in sorted(Path(input_dir).rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        if extract_mod._is_hint_file(path.name):
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            digest = None
        records.append({"path": str(path), "sha256": digest})
    return records


def build_case(case, input_dir):
    """Return a case ready for interpret(), extracting series when absent."""
    case = dict(case)
    scanned = extract_mod.scan_and_extract(input_dir, case)
    series = case.get("series")
    if isinstance(series, list) and series:
        # Series already supplied; still gather source-text evidence for grounding.
        return case, scanned["not_verifiable"], scanned.get("source_text", [])
    case["series"] = scanned["series"]
    return case, scanned["not_verifiable"], scanned.get("source_text", [])


def _fmt_locs(locs):
    if not locs:
        return None
    parts = []
    for loc in locs:
        if isinstance(loc, dict):
            parts.append(str(loc.get("file") or loc.get("source_file") or loc))
        else:
            parts.append(str(loc))
    return "; ".join(parts)


def _r2_label(r2):
    """Plain-language reading of an OLS R^2 for a single ordered series."""
    if r2 is None:
        return "undefined (constant series)"
    if r2 < 0.05:
        return "negligible linear trend (noise-dominated)"
    if r2 < 0.30:
        return "weak linear trend"
    if r2 < 0.70:
        return "moderate linear trend"
    return "strong linear trend"


def _direction_phrase(direction):
    phrases = {
        "increasing": "increases",
        "decreasing": "decreases",
        "flat_net_change": "is flat end-to-end",
        "unordered": "has no verified measurement axis",
    }
    return phrases.get(direction, direction)


def render_markdown(result):
    """Render result.json as a complete, judge-readable five-segment narrative.

    This mirrors the structured JSON instead of dropping fields: trends (direction,
    turning points, plateaus, magnitude), anomalies with threshold and deviation,
    ranked causes with support *and* counterevidence/exclusion/causation_risk,
    executable verification with pass/fail rules, and per-cause next experiments
    with controls and falsification criteria. Honest unknowns stay explicit.
    """
    lines = ["# Experimental results interpretation", ""]
    lines.append(f"- case_id: `{result.get('case_id')}`")
    lines.append(f"- status: `{result.get('status')}`")
    lines.append("")

    # 1) 结果趋势 — direction, turning points, plateaus, magnitude per outcome.
    trends = result.get("trend_analysis", [])
    if trends:
        lines.append("## Trends")
        synth = result.get("trend_synthesis")
        if synth:
            summary = synth.get("summary") or ""
            lines.append(f"- cohort: {summary}")
            dc = synth.get("direction_counts") or {}
            lines.append(f"- direction counts: {dc}")
            cr = synth.get("cohort_reference") or {}
            if cr.get("value") is not None:
                lines.append(f"- cohort reference ({cr.get('statistic')}): {cr.get('value')} {cr.get('unit') or ''}".rstrip())
            rf = synth.get("reference_framing")
            if rf:
                lines.append(f"- reference framing: {rf}")
            lines.append("- fit note: OLS is fit on the source-order index; R^2 is the fraction of "
                         "variance explained by that line (0 = no linear trend, 1 = perfectly linear), "
                         "so a near-zero R^2 with a non-zero endpoint change means the endpoint direction "
                         "is not a reliable overall trend and the series is better read as fluctuation "
                         "around its median.")
            lines.append("")
        for t in trends:
            outcome = t.get("outcome") or t.get("series") or t.get("source_file")
            direction = t.get("direction")
            unit = (t.get("unit") or "") and f" unit={t.get('unit')}"
            n = t.get("valid_observation_count")
            n_txt = f" n={n}" if n is not None else ""
            lines.append(f"### `{outcome}` ({direction}{unit}{n_txt})")
            if direction == "unordered":
                lines.append(f"- group={t.get('group')} median={t['median']} "
                             f"range=[{t['minimum']}, {t['maximum']}]")
                lines.append(f"- {t['analysis']} Evidence: {_fmt_locs(t['evidence_locators'])}")
                dev = t.get("deviation_from_cohort_reference") or {}
                if dev.get("judgment"):
                    lines.append(f"- cohort deviation: {dev.get('judgment')}")
                lines.append("")
                continue
            flagged_idx = t.get("flagged_observation_indices")
            if not flagged_idx:
                # Non-flagged majority: one judgment line per series instead of a
                # per-reading recap. The full microstructure stays in result.json).
                base = t.get("baseline") or {}
                final = t.get("final") or {}
                rel = t.get("relative_change")
                rel_txt = "undefined (zero baseline)" if rel is None else f"{100.0 * rel:.3g}%"
                fit = t.get("fit") or {}
                slope = fit.get("slope")
                slope_txt = "n/a" if slope is None else f"{slope:.6g}"
                seg = (f"- {_direction_phrase(direction)} from {base.get('value')} to {final.get('value')} "
                       f"(absolute_change={t.get('absolute_change')}, relative_change={rel_txt})")
                pj = t.get("plateau_judgment") or {}
                if pj.get("plateau_count"):
                    seg += f"; plateau={pj['plateau_count']} run(s)"
                seg += (f"; OLS slope={slope_txt}/step (R^2={fit.get('r_squared')} -> "
                        f"{_r2_label(fit.get('r_squared'))})")
                dev = t.get("deviation_from_cohort_reference") or {}
                if dev.get("judgment"):
                    seg += f"; {dev['judgment']}"
                lines.append(seg)
                lines.append("")
                continue
            lines.append(
                f"- ⚠ direction is endpoint-based; flagged observation(s) `{flagged_idx}` "
                f"dominate the local change (see ## Anomalies and `largest_adjacent_change`)"
            )
            base = t.get("baseline") or {}
            final = t.get("final") or {}
            lines.append(
                f"- baseline={base.get('value')} -> final={final.get('value')}; "
                f"absolute_change={t.get('absolute_change')}; relative_change={t.get('relative_change')}"
            )
            for m in t.get("monotonic_segments", []) or []:
                if isinstance(m, dict):
                    lines.append(
                        f"- monotonic: {m.get('direction')} "
                        f"{m.get('start_index')}..{m.get('end_index')} "
                        f"(net_change={m.get('net_change')}, steps={m.get('step_count')})"
                    )
                else:
                    lines.append(f"- monotonic: {m}")
            for cp in t.get("change_points", []) or []:
                if isinstance(cp, dict):
                    lines.append(
                        f"- change point at index {cp.get('at_index')} "
                        f"({cp.get('from_direction')} -> {cp.get('to_direction')}, "
                        f"step_change={cp.get('step_change')})"
                    )
                else:
                    lines.append(f"- change point: {cp}")
            for p in t.get("plateaus", []) or []:
                lines.append(f"- plateau: {p}")
            locs = _fmt_locs(t.get("evidence_locators"))
            if locs:
                lines.append(f"- evidence: {locs}")
            if t.get("analysis"):
                lines.append(f"- analysis: {t.get('analysis')}")
            fit = t.get("fit")
            if fit:
                lines.append(f"- fit: OLS slope={fit.get('slope')}/step, R^2={fit.get('r_squared')} (n={fit.get('n_points')})")
            if t.get("plateau_judgment"):
                lines.append(f"- plateau judgement: {t['plateau_judgment'].get('conclusion')}")
            dev = t.get("deviation_from_cohort_reference") or {}
            if dev.get("judgment"):
                lines.append(f"- cohort deviation: {dev.get('judgment')}")
            lines.append("")

    # 1b) 配对比较 — within-partition paired factor comparison (e.g. est1 vs est2).
    paired = result.get("paired_estimator_comparison") or {}
    if paired.get("status") == "applicable":
        lines.append("## Paired estimator comparison (within-partition)")
        factor = paired.get("factor") or {}
        lines.append(f"- factor: `{factor.get('key')}` levels={factor.get('levels')}; "
                     f"pairing key: `{paired.get('pairing_key')}`")
        lines.append(f"- delta = {paired.get('delta_definition')}.")
        lines.append(f"- pairs total={paired.get('pairs_total')}, "
                     f"missing={paired.get('missing_pairs_total')}, "
                     f"inconsistent={paired.get('inconsistent_pairs_total')}; "
                     f"mean_delta={paired.get('mean_delta')}, median_delta={paired.get('median_delta')}.")
        mx = paired.get("max_abs_delta_pair") or {}
        if mx.get("delta") is not None:
            lines.append(
                f"- max |delta| pair: `{mx.get('pair_key')}` -> "
                f"{mx.get('level_a')}={mx.get('value_a')} (index {mx.get('index_a')}) vs "
                f"{mx.get('level_b')}={mx.get('value_b')} (index {mx.get('index_b')}) => "
                f"delta={mx.get('delta')}"
            )
        for g in paired.get("per_group", []) or []:
            lines.append("")
            grp = g.get("group")
            grp_txt = ", ".join(f"{k}={v}" for k, v in grp.items()) if isinstance(grp, dict) else str(grp)
            lines.append(f"### {grp_txt} ({g.get('series')})")
            lines.append(f"- n_pairs={g.get('n_pairs')}, mean_delta={g.get('mean_delta')}, "
                         f"median_delta={g.get('median_delta')}; "
                         f"missing={g.get('n_missing_pairs')}")
            for p in g.get("pairs", []) or []:
                lines.append(
                    f"- `{p.get('pair_key')}`: {p.get('level_a')}={p.get('value_a')} "
                    f"(index {p.get('index_a')}) vs {p.get('level_b')}={p.get('value_b')} "
                    f"(index {p.get('index_b')}) => delta={p.get('delta')}"
                )
            for m in g.get("missing_pairs", []) or []:
                lines.append(
                    f"- ⚠ missing pair: pair key `{m.get('pair_key')}` has "
                    f"{m.get('present_level')}={m.get('present_value')} but no "
                    f"`{m.get('missing_level')}` record (not imputed)."
                )
            for inc in g.get("inconsistent_pairs", []) or []:
                lines.append(f"- ⚠ inconsistent pair: `{inc.get('pair_key')}` {inc.get('note')}")
        lines.append("")

    # 2) 异常点 — which objects were flagged, how far they are, by what rule.
    if result.get("anomalies"):
        lines.append("## Anomalies")
        for an in result["anomalies"]:
            dims = an.get("dimensions", {})
            ident = an.get("anomaly_id") or dims.get("series") or dims.get("trace_id") or dims.get("sample_id") or dims.get("object")
            idx = dims.get("observation_index")
            ident_txt = str(ident) if idx is None else str(ident)
            lines.append(
                f"- `{ident_txt}` observed={an.get('observed')} "
                f"robust_z={an.get('robust_z')} deviation={an.get('deviation')} status={an.get('status')}"
            )
        lines.append("")

    # 3) 可能原因 — ranked hypotheses with support, counter/ exclusion, causation risk.
    causes = result.get("cause_analysis", [])
    if causes:
        lines.append("## Cause candidates (ranked hypotheses)")
        for c in causes:
            rank = c.get("rank")
            conf = c.get("confidence", "unknown")
            cat = c.get("category", "")
            lines.append(
                f"### [{rank}] {c.get('object')} — {c.get('candidate')} "
                f"({cat}; confidence={conf})"
            )
            if c.get("observed_value") is not None:
                lines.append(
                    f"- observed={c.get('observed_value')} vs reference_median="
                    f"{c.get('reference_median')}; fold_change_vs_reference={c.get('fold_change_vs_reference')}"
                )
            if c.get("support"):
                lines.append(f"- support: {c.get('support')}")
            if c.get("counterevidence"):
                lines.append(f"- evidence against: {c.get('counterevidence')}")
            if c.get("exclusion_evidence"):
                lines.append(f"- exclusion: {c.get('exclusion_evidence')}")
            if c.get("causation_risk"):
                lines.append(f"- causation_risk: {c.get('causation_risk')}")
            confounders = c.get("confounders") or []
            if confounders:
                lines.append(f"- confounders: {'; '.join(str(x) for x in confounders)}")
            if c.get("discriminating_check"):
                lines.append(f"- discriminating check: {c.get('discriminating_check')}")
            grounding = c.get("source_grounding") or {}
            excerpts = grounding.get("excerpts") or []
            if isinstance(excerpts, list) and excerpts:
                lines.append("- source grounding:")
                for ex in excerpts:
                    if isinstance(ex, dict):
                        text = str(ex.get("text", "")).strip().replace("\n", " ")
                        if len(text) > 220:
                            text = text[:220] + "…"
                        lines.append(
                            f"  - `{ex.get('file')}` ({ex.get('locator')})"
                            f"{' [matched:' + str(ex.get('matched_term')) + ']' if ex.get('matched_term') else ''}: \"{text}\""
                        )
            lines.append("")

    # 4) 复核步骤 — executable checks with pass/fail and follow-up.
    verification = result.get("verification_plan", [])
    if verification:
        lines.append("## Verification")
        for v in verification:
            lines.append(f"### {v.get('id')}")
            lines.append(f"- source: {v.get('source_locator')}")
            lines.append(f"- expected: {v.get('expected_observation')}")
            if v.get("pass_fail_rule"):
                lines.append(f"- pass/fail: {v.get('pass_fail_rule')}")
            if v.get("follow_up"):
                lines.append(f"- follow-up: {v.get('follow_up')}")
            if v.get("owner_or_expertise"):
                lines.append(f"- owner: {v.get('owner_or_expertise')}")
            lines.append("")

    # 5) 后续实验建议 — per-cause next experiments with controls/falsification.
    next_exp = result.get("next_experiments", [])
    if next_exp:
        lines.append("## Next experiments")
        for n in next_exp:
            lines.append(f"### hypothesis: {n.get('hypothesis')}")
            if n.get("morphology"):
                lines.append(f"- morphology: {n.get('morphology')}")
            if n.get("factors_levels"):
                lines.append(f"- factors/levels: {n.get('factors_levels')}")
            if n.get("controls"):
                lines.append(f"- controls: {n.get('controls')}")
            if n.get("repeats"):
                lines.append(f"- repeats: {n.get('repeats')}")
            if n.get("timing"):
                lines.append(f"- timing: {n.get('timing')}")
            readout = n.get("readout")
            if isinstance(readout, list):
                lines.append(f"- readout: {', '.join(str(x) for x in readout)}")
            targets = n.get("targets") or []
            if targets:
                lines.append(f"- targets: {', '.join(str(x) for x in targets)}")
            if n.get("resources") is not None:
                lines.append(f"- resources: {n.get('resources')}")
            if n.get("stopping_rule"):
                lines.append(f"- stopping rule: {n.get('stopping_rule')}")
            if n.get("falsification_criterion"):
                lines.append(f"- falsification: {n.get('falsification_criterion')}")
            lines.append("")

    # 实验方案 (per next experiment) — hypothesis/variables/controls/steps/interpretation.
    plans = result.get("experimental_plan", [])
    if plans:
        lines.append("## Experimental plan")
        for p in plans:
            lines.append(f"### {p.get('hypothesis')}")
            variables = p.get("variables")
            if isinstance(variables, list) and variables:
                lines.append(f"- variables: {'; '.join(str(x) for x in variables)}")
            elif isinstance(variables, str):
                lines.append(f"- variables: {variables}")
            controls = p.get("controls")
            if isinstance(controls, list):
                lines.append(f"- controls: {'; '.join(str(x) for x in controls)}")
            elif isinstance(controls, str):
                lines.append(f"- controls: {controls}")
            steps = p.get("steps")
            if isinstance(steps, list):
                for s in steps:
                    lines.append(f"  - step: {s}")
            params = p.get("parameters") or []
            for prm in params:
                if isinstance(prm, dict):
                    lines.append(f"- parameter: {prm}")
                else:
                    lines.append(f"- parameter: {prm}")
            if p.get("resources") is not None:
                lines.append(f"- resources: {p.get('resources')}")
            if p.get("interpretation_standard"):
                lines.append(f"- interpretation standard: {p.get('interpretation_standard')}")
            lines.append("")

    if result.get("risks"):
        lines.append("## Risks")
        for r in result["risks"]:
            lines.append(f"- {r.get('risk_type') or r.get('item') or 'risk'}")
            if r.get("evidence"):
                lines.append(f"  - evidence: {r.get('evidence')}")
            if r.get("impact"):
                lines.append(f"  - impact: {r.get('impact')}")
            if r.get("mitigation"):
                lines.append(f"  - mitigation: {r.get('mitigation')}")
            if r.get("residual_uncertainty") is not None:
                lines.append(f"  - residual uncertainty: {r.get('residual_uncertainty')}")
        lines.append("")

    if result.get("confirmation_items"):
        lines.append("## Confirmation items (safety / ethics / equipment / expert)")
        for ci in result["confirmation_items"]:
            lines.append(f"- {ci.get('item')} (owner: {ci.get('owner')}; decision: {ci.get('required_decision')})")
        lines.append("")

    if result.get("gaps"):
        lines.append("## Gaps (unexplained residue)")
        for g in result["gaps"]:
            lines.append(f"- {g.get('item')}: {g.get('reason')}")
        lines.append("")

    if result.get("recovery_plan"):
        lines.append("## Recovery")
        for r in result["recovery_plan"]:
            lines.append(f"- {r.get('request')}")
            if r.get("exact_locator_or_command"):
                lines.append(f"  - locator/command: {r.get('exact_locator_or_command')}")
        lines.append("")

    if result.get("uncertainty"):
        lines.append("## Uncertainty")
        for u in result["uncertainty"]:
            lines.append(f"- {u.get('item')}: {u.get('reason')}")
        lines.append("")

    # Appendix: per-series assessment reproducibility detail.
    assess = result.get("anomaly_assessments", [])
    if assess:
        lines.append("## Series assessment detail (reproducibility appendix)")
        for a in assess:
            series = a.get("series")
            status = a.get("status")
            lines.append(f"### Series `{series}` ({status})")
            if status == "not_assessable":
                if a.get("reason"):
                    lines.append(f"- reason: {a.get('reason')}")
                continue
            lines.append(f"- rule: {a.get('rule')}")
            lines.append(
                f"- reference median: {a.get('reference_median')}, MAD: {a.get('reference_MAD')}, "
                f"threshold: {a.get('threshold')}"
            )
            if a.get("unit"):
                lines.append(f"- unit: {a.get('unit')}")
            ref_ids = a.get("reference_ids")
            if ref_ids:
                lines.append(f"- reference_ids: {ref_ids}")
            if a.get("censored"):
                lines.append(f"- censored: {len(a.get('censored', []))}")
            if a.get("evidence_locator"):
                lines.append(f"- evidence: {a.get('evidence_locator')}")
            lines.append("")

    return "\n".join(lines)


def render_source_evidence(source_text):
    if not source_text:
        return "# Source evidence\n\nNo material source text was extracted.\n"
    lines = ["# Source evidence (verbatim excerpts for narrative grounding)", ""]
    for rec in source_text:
        lines.append(f"## {rec.get('file')} ({rec.get('format')})")
        if rec.get("error"):
            lines.append(f"- extraction error: {rec['error']}")
            continue
        if rec.get("extraction_method"):
            degraded = " (degraded: stdlib stream-regex fallback, page count unknown)" if rec.get("degraded") else ""
            lines.append(f"- extraction_method: {rec['extraction_method']}{degraded}")
        if rec.get("pages") is not None:
            lines.append(f"- pages: {rec['pages']}")
        if rec.get("captions"):
            lines.append("")
            lines.append("### Figure/table captions")
            for c in rec["captions"]:
                lines.append(f"- {c}")
        for sheet in rec.get("sheets", []):
            lines.append("")
            lines.append(f"### Sheet `{sheet.get('name')}`")
            if sheet.get("header"):
                lines.append(f"- header: {', '.join(str(h) for h in sheet['header'])}")
            for tc in sheet.get("text_cells", []):
                lines.append(f"- text: {tc}")
            sr = sheet.get("sample_rows")
            if sr:
                lines.append(f"- data_rows: {sr.get('data_row_count')}")
                for r in sr.get("first_rows", []):
                    lines.append(f"- row: {' | '.join(r)}")
                if sr.get("last_rows"):
                    lines.append("- row: ...")
                    for r in sr["last_rows"]:
                        lines.append(f"- row: {' | '.join(r)}")
        if rec.get("header"):
            lines.append("")
            lines.append(f"### Header\n- {', '.join(rec['header'])}")
        sr = rec.get("sample_rows")
        if sr:
            lines.append("")
            lines.append(f"### Sample data rows (verbatim, n={sr.get('data_row_count')})")
            for r in sr.get("first_rows", []):
                lines.append("- " + " | ".join(r))
            if sr.get("last_rows"):
                lines.append("- ...")
                for r in sr["last_rows"]:
                    lines.append("- " + " | ".join(r))
        if rec.get("keys"):
            lines.append("")
            lines.append(f"### Keys\n- {', '.join(rec['keys'])}")
        if rec.get("variables"):
            lines.append("")
            lines.append(f"### Variables\n- {', '.join(rec['variables'])}")
        if rec.get("text"):
            lines.append("")
            lines.append("### Text")
            lines.append("```")
            lines.append(rec["text"])
            lines.append("```")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True, type=Path, help="path to /input/case.json")
    ap.add_argument("--output", required=True, type=Path, help="path to result.json destination")
    args = ap.parse_args()

    input_path = args.input
    input_dir = input_path.parent
    case = json.loads(input_path.read_text(encoding="utf-8", errors="replace"))
    case, not_verifiable, source_text = build_case(case, input_dir)

    result = interpret_mod.interpret(case, input_path, source_text)

    # Surface extracted source-text evidence (paper text, figure/table captions,
    # sheet names/headers/notes) so the model can ground the narrative segments.
    result["source_evidence"] = source_text

    # Surface extraction provenance and unreadable files honestly.
    result["input_summary"]["files_read"] = _files_read(input_dir, not_verifiable)
    result["input_summary"]["extractor"] = {
        "version": extract_mod.VERSION,
        "series_extracted": len(case.get("series", [])),
    }
    if not_verifiable:
        result["uncertainty"] = list(result.get("uncertainty", [])) + [
            {"item": nv["file"], "reason": nv["reason"]} for nv in not_verifiable
        ]
        result["recovery_plan"] = list(result.get("recovery_plan", [])) + [
            {
                "request": f"Provide a readable export of {nv['file']} ({nv['format']}).",
                "exact_locator_or_command": nv["file"],
                "expected_observation": "A numeric table the analyzer can read.",
                "fallback": "Keep the affected conclusion not_assessable.",
                "owner": "data steward",
                "stop_condition": "Do not infer values for an unreadable source.",
            } for nv in not_verifiable
        ]

    # Real rendered previews (PDF/PNG via matplotlib when importable, honest
    # stdlib SVG fallback otherwise). Optional: a render failure never fails the
    # interpretation and is recorded verbatim in `result["previews"]`.
    try:
        import render_preview
        result["previews"] = render_preview.render_previews(
            args.output.parent, result, case.get("series", []))
    except Exception as exc:  # noqa: BLE001 - previews are optional, never crash the run
        result["previews"] = {
            "backend": None,
            "error": f"{type(exc).__name__}: {exc}",
            "anomalies_total": len(result.get("anomalies", [])),
            "anomalies_matched": 0,
            "anomalies_mismatched": len(result.get("anomalies", [])),
        }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    md_path = args.output.parent / "interpretation.md"
    md_path.write_text(render_markdown(result), encoding="utf-8")

    evidence_path = args.output.parent / "source_evidence.md"
    evidence_path.write_text(render_source_evidence(source_text), encoding="utf-8")

    print(json.dumps({"ok": True, "case_id": result.get("case_id"),
                      "status": result.get("status"),
                      "series_extracted": len(case.get("series", [])),
                      "source_evidence_entries": len(source_text),
                      "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
