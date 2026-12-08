#!/usr/bin/env python3
"""Deterministic preview renderer for the experimental-results interpretation.

Writes real, openable previews under the output directory so a human can
inspect the trend / anomaly conclusions without re-running the numbers:

    preview.pdf               multi-page vector preview (summary + flagged-series detail)
    preview.png               raster overview thumbnail
    preview_anomalies.json    sidecar: exactly which (series, index, value) each
                              marked anomaly maps to in result.json

Backend policy: matplotlib (Agg) when importable (emits PDF + PNG); otherwise a
pure-stdlib SVG set is emitted and the summary honestly reports
``backend="svg"``. No value is ever invented: a line is drawn only from the
extracted series values and an anomaly marker is drawn only from a
``result.json`` anomaly record that actually matches a series value.
"""
import json
import math
from pathlib import Path

VERSION = "0.1.0"
_FLOAT_TOL = 1e-6


def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _fmt(v):
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def _series_id(s):
    return s.get("name") or s.get("id") or s.get("outcome") or s.get("source_file") or "?"


def match_anomalies(series, anomalies, tol=_FLOAT_TOL):
    """Locate, for each anomaly, the concrete series + index it refers to.

    A record has ``matched=True`` only when a series is found whose value at the
    anomaly's ``observation_index`` equals its ``observed`` value (within
    ``tol``) — i.e. the preview will draw the actual data point, not a label
    assumption. Mismatches are surfaced honestly and never force-plotted.
    """
    records = []
    for an in anomalies or []:
        dims = an.get("dimensions") or {}
        sname = dims.get("series") or dims.get("trace_id") or an.get("anomaly_id")
        idx = dims.get("observation_index")
        observed = an.get("observed")
        rec = {
            "anomaly_id": an.get("anomaly_id"),
            "series_hint": sname,
            "observation_index": idx,
            "observed": observed,
            "matched": False,
            "series": None,
            "series_index": None,
            "value_at_index": None,
            "note": "",
        }
        # 1) candidates by series name
        cands = [i for i, s in enumerate(series) if _series_id(s) == sname]
        # 2) disambiguate ambiguous names (e.g. iris "accuracy" x folds) using
        #    the anomaly's grouping dimensions vs each series' reference_ids.
        if len(cands) > 1:
            dim_vals = set()
            for k, v in dims.items():
                if k in ("series", "observation_index", "sample_id", "object"):
                    continue
                dim_vals.add(str(v))
            sub = []
            for i in cands:
                refs = [str(r) for r in (series[i].get("reference_ids") or [])]
                if dim_vals and any(r in dim_vals for r in refs):
                    sub.append(i)
            if sub:
                cands = sub
        # 3) verify value-at-index; this is the integrity gate.
        best = None
        if isinstance(idx, int) and idx >= 0 and _finite(observed):
            for i in cands:
                vals = series[i].get("values") or []
                if idx < len(vals) and _finite(vals[idx]) and abs(vals[idx] - observed) <= tol:
                    best = i
                    break
            if best is None and len(cands) == 1:
                vals = series[cands[0]].get("values") or []
                got = vals[idx] if idx < len(vals) else None
                rec["note"] = f"value mismatch: series value={got!r} != observed={observed!r}"
        if best is not None:
            rec["matched"] = True
            rec["series"] = _series_id(series[best])
            rec["series_index"] = best
            rec["value_at_index"] = series[best]["values"][idx]
        records.append(rec)
    return records


def _global_minmax(series):
    fin = [v for s in series for v in (s.get("values") or []) if _finite(v)]
    if not fin:
        return 0.0, 1.0
    return min(fin), max(fin)


def _render_matplotlib(output_dir, result, series, records):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    out = Path(output_dir)
    matched = [r for r in records if r["matched"]]
    flag_by_idx = {r["series_index"]: r for r in matched}
    palette = ["#d62728", "#1f77b4", "#2ca02c", "#ff7f0e", "#9467bd",
               "#8c564b", "#e377c2", "#17becf"]
    _keys = sorted(flag_by_idx)
    color_for_idx = {i: palette[k % len(palette)] for k, i in enumerate(_keys)}

    pdf_path = out / "preview.pdf"
    with PdfPages(str(pdf_path)) as pdf:
        # ---- Page 1: summary + anomaly table ----
        fig, ax = plt.subplots(figsize=(8.5, 11))
        ax.axis("off")
        lines = [
            "Experimental results interpretation — preview",
            f"case_id      : {result.get('case_id')}",
            f"status       : {result.get('status')}",
            f"series       : {len(series)}",
            f"anomalies    : {len(matched)} matched",
            f"renderer     : render_preview {VERSION} (matplotlib)",
            "",
            "Anomaly markers (object / value / source):",
        ]
        for r in matched:
            a = next((x for x in (result.get("anomalies") or [])
                      if x.get("anomaly_id") == r["anomaly_id"]), None)
            ref = a.get("reference") if a else None
            loc = (a or {}).get("evidence_locators") or []
            lines.append(f"- {r['anomaly_id']}: series={r['series']} "
                         f"idx={r['observation_index']} observed={_fmt(r['value_at_index'])} "
                         f"reference_median={_fmt(ref)}")
            if loc:
                lines.append(f"    source: {'; '.join(str(x) for x in loc[:3])}")
        if not matched:
            lines.append("  (none)")
        _short_text(ax, lines, dy=0.028, size=8)
        pdf.savefig(fig)
        plt.close(fig)

        # ---- Overview page: all series overlaid, flagged highlighted ----
        fig, ax = plt.subplots(figsize=(11, 5))
        for i, s in enumerate(series):
            vals = s.get("values") or []
            if not any(_finite(v) for v in vals):
                continue
            if i in flag_by_idx:
                c = color_for_idx[i]
                ax.plot(range(len(vals)), vals, color=c, lw=1.6, alpha=0.95,
                        label=_series_id(s))
            else:
                ax.plot(range(len(vals)), vals, color="0.7", lw=0.4, alpha=0.35)
        for r in matched:
            c = color_for_idx[r["series_index"]]
            ax.scatter([r["observation_index"]], [r["value_at_index"]],
                       s=80, facecolors="none", edgecolors=c, linewidths=1.8, zorder=6)
            ax.annotate(r["anomaly_id"], (r["observation_index"], r["value_at_index"]),
                        fontsize=7, color=c, zorder=7)
        ax.set_title(f"overview ({result.get('case_id')}) — flagged series highlighted")
        ax.set_xlabel("observation index")
        ax.set_ylabel("value")
        if color_for_idx:
            ax.legend(fontsize=7, loc="best")
        pdf.savefig(fig)
        plt.close(fig)
        fig.savefig(str(out / "preview.png"), dpi=110)

        # ---- Detail pages: one per flagged series (by unique series index) ----
        for i, r in sorted(flag_by_idx.items()):
            s = series[i]
            name = _series_id(s)
            vals = s.get("values") or []
            fig, ax = plt.subplots(figsize=(11, 5))
            ax.plot(range(len(vals)), vals, color="#1f77b4", lw=1.0, marker="o", ms=3,
                    label=name)
            ax.scatter([r["observation_index"]], [r["value_at_index"]],
                       s=160, facecolors="none", edgecolors="#d62728", linewidths=2, zorder=6)
            ax.annotate(f"{r['anomaly_id']} = {_fmt(r['value_at_index'])}",
                        (r["observation_index"], r["value_at_index"]),
                        fontsize=9, color="#d62728", zorder=7,
                        xytext=(10, 10), textcoords="offset points")
            ax.set_title(f"{result.get('case_id')} — series `{name}` "
                         f"(flagged observation idx {r['observation_index']})")
            ax.set_xlabel("observation index")
            ax.set_ylabel("value (unit unspecified unless shown)")
            ax.grid(True, alpha=0.25)
            if name not in ("accuracy",):
                ax.legend(fontsize=8)
            pdf.savefig(fig)
            plt.close(fig)

    return {"backend": "matplotlib", "files": ["preview.pdf", "preview.png"]}


def _render_svg_fallback(output_dir, result, series, records):
    """Pure-stdlib SVG fallback (always openable vector, no binary deps)."""
    out = Path(output_dir)
    matched = [r for r in records if r["matched"]]
    flag_by_idx = {r["series_index"]: r for r in matched}
    lo, hi = _global_minmax(series)
    span = (hi - lo) or 1.0
    w, h = 1000, 400

    def x_of(i, n):
        return 20 + (i * (w - 40)) / max(n - 1, 1)

    def y_of(v):
        return h - 20 - ((v - lo) / span) * (h - 40)

    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
             f'viewBox="0 0 {w} {h}" font-family="monospace" font-size="12">',
             f'<rect width="{w}" height="{h}" fill="white"/>']
    for i, s in enumerate(series):
        vals = s.get("values") or []
        if not any(_finite(v) for v in vals):
            continue
        color = "#d62728" if i in flag_by_idx else "#bbbbbb"
        pts = " ".join(f"{x_of(vi, len(vals)):.1f},{y_of(v):.1f}" for vi, v in enumerate(vals))
        lines.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="1"/>')
    for r in matched:
        s = series[r["series_index"]]
        cx = x_of(r["observation_index"], len(s.get("values") or []))
        cy = y_of(r["value_at_index"])
        lines.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="none" stroke="#d62728"/>')
        lines.append(f'<text x="{cx + 8:.1f}" y="{cy - 6:.1f}" fill="#d62728">{r["anomaly_id"]}</text>')
    lines.append(f'<text x="10" y="{h - 6}" fill="#333">{result.get("case_id")} — overview</text>')
    lines.append("</svg>")
    (out / "preview_overview.svg").write_text("\n".join(lines), encoding="utf-8")
    _write_sidecar(out, result, records)
    return {"backend": "svg", "files": ["preview_overview.svg"]}


def _write_sidecar(out, result, records):
    sidecar = {
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "renderer": f"render_preview {VERSION}",
        "matched_anomalies": [],
        "mismatched_anomalies": [],
    }
    for r in records:
        if r["matched"]:
            sidecar["matched_anomalies"].append({
                "anomaly_id": r["anomaly_id"],
                "series": r["series"],
                "observation_index": r["observation_index"],
                "value_at_index": r["value_at_index"],
                "observed": r["observed"],
            })
        else:
            sidecar["mismatched_anomalies"].append({
                "anomaly_id": r["anomaly_id"],
                "series_hint": r["series_hint"],
                "observation_index": r["observation_index"],
                "observed": r["observed"],
                "note": r["note"],
            })
    (out / "preview_anomalies.json").write_text(
        json.dumps(sidecar, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")


def _short_text(ax, lines, x0=0.0, y0=1.0, dy=0.05, size=9):
    y = y0
    for ln in lines:
        ax.text(x0, y, ln, transform=ax.transAxes, fontsize=size, va="top",
                ha="left", family="monospace", wrap=True)
        y -= dy


def render_previews(output_dir, result, series):
    """Write previews; return a summary dict for ``result["previews"]``."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    records = match_anomalies(series, result.get("anomalies", []))
    try:
        summary = _render_matplotlib(out, result, series, records)
    except Exception as exc:  # noqa: BLE001 - honest degradation, never crash the run
        summary = _render_svg_fallback(out, result, series, records)
        summary["matplotlib_error"] = f"{type(exc).__name__}: {exc}"
    _write_sidecar(out, result, records)
    summary["anomalies_total"] = len(records)
    summary["anomalies_matched"] = sum(1 for r in records if r["matched"])
    summary["anomalies_mismatched"] = sum(1 for r in records if not r["matched"])
    return summary


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", required=True, type=Path)
    ap.add_argument("--series", required=False, type=Path,
                    help="JSON file with [{'name','values',...}]  (optional for standalone testing)")
    ap.add_argument("--output-dir", required=True, type=Path)
    args = ap.parse_args()
    result = json.loads(args.result.read_text(encoding="utf-8"))
    series = json.loads(args.series.read_text(encoding="utf-8")) if args.series else []
    summary = render_previews(args.output_dir, result, series)
    print(json.dumps(summary, ensure_ascii=False, indent=2))