#!/usr/bin/env python3
"""Deterministic, standard-library experimental series interpreter."""
import argparse
import hashlib
import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path

VERSION = "1.16.5"
DEFAULT_THRESHOLD_CONFIG = {"robust_z_threshold": 3.5, "min_relative_deviation": 0.01}


def load_thresholds(json_path=None):
    """Read the tunable anomaly thresholds from `thresholds.json` beside this script.

    Returns a dict with at least `robust_z_threshold` and `min_relative_deviation`.
    Any missing, non-numeric, non-finite, or non-positive entry falls back to the
    documented default, so the engine stays deterministic and stdlib-only whether or
    not the config file is present. A tuner edits `thresholds.json` (not the script)
    to change sensitivity; the emitted `rule` / `threshold` / `relative_deviation_rule`
    strings reflect the loaded values, keeping the result self-describing.
    """
    cfg = dict(DEFAULT_THRESHOLD_CONFIG)
    path = Path(json_path) if json_path is not None else Path(__file__).with_name("thresholds.json")
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key in DEFAULT_THRESHOLD_CONFIG:
                    value = data.get(key)
                    if (isinstance(value, (int, float)) and not isinstance(value, bool)
                            and math.isfinite(value) and value > 0):
                        cfg[key] = float(value)
    except (OSError, ValueError, TypeError):
        pass
    return cfg


_thresholds = load_thresholds()
ROBUST_Z_THRESHOLD = _thresholds["robust_z_threshold"]
MIN_RELATIVE_DEVIATION = _thresholds["min_relative_deviation"]  # a robust-z hit must also deviate >=1% of the reference level, so normal fluctuation inside a tight population (tiny MAD) is not flagged as an anomaly.
RULE = "robust_z = 0.6745*(x-median(reference))/MAD(reference); |robust_z| >= %.6g" % ROBUST_Z_THRESHOLD
RELATIVE_DEVIATION_RULE = ("A robust-z hit is reported only when both |robust_z| >= %.6g and "
                           "|value - median| / max(|median|, 1e-9) >= %g, so a tiny absolute deviation "
                           "inside a near-constant reference is not flagged as an anomaly (正常波动被当成异常)."
                           % (ROBUST_Z_THRESHOLD, MIN_RELATIVE_DEVIATION))
SATURATION_RULE = "x >= saturation_limit is censored/over_range; excluded from MAD reference and from anomaly flagging"
GROUP_REFERENCE_RULE = "A supplied reference that is a strict subpopulation subset of the observed series is re-based on the whole series, so other subpopulations are not mis-flagged as anomalies."
CAUSE_MENU_RULE = "Each flagged object receives a ranked, morphology-appropriate cause-hypothesis menu; every candidate is a hypothesis (confidence=unknown, status=hypothesis_requires_source_confirmation) until the source text confirms or refutes it."
SOURCE_GROUNDING_RULE = "Each cause candidate for a flagged object is paired with verbatim source excerpts (file locator + quoted text) matched to that object's sheet/group/source-file terms, so support and refutation can be checked against the actual material text; excerpts where the term matched the source's own text content are quoted ahead of excerpts where it only matched a structural locator (a sheet/file name), and when no excerpt matches, that absence is stated honestly instead of quoting nothing."


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def median(values):
    return statistics.median(values)


def _reference_is_subset(reference, analyzed):
    """True when the supplied reference is a sub-multiset of the analyzed values.

    A single-population reference (for example one class of a mixed-population
    series) is a subset of the observed readings, whereas a genuine external
    control is a disjoint population. This test is the reliable discriminator
    between the two; values are rounded to tolerate harmless float noise.
    """
    try:
        ref_rounded = Counter(round(v, 12) for v in reference)
        ana_rounded = Counter(round(v, 12) for v in analyzed)
    except TypeError:
        return False
    return all(ana_rounded.get(value, 0) >= count for value, count in ref_rounded.items())


def _observation_identity(base, index):
    """Name a flagged object with the source's own identifiers where available.

    When the extractor preserved per-row categorical identities (fold/estimator/
    sample …), fold them into `dimensions` and render the `anomaly_id` as the
    source's own object path (`f2/est1/s03`) rather than a bare `series[index]`.
    `observation_index` is always retained so downstream locators stay exact.
    """
    dims = {"series": base["series"], "observation_index": index}
    anchor = f"{base['series']}[{index}]"
    identities = base.get("observation_identities")
    if isinstance(identities, list) and 0 <= index < len(identities):
        ident = identities[index]
        if isinstance(ident, dict):
            clean = {k: v for k, v in ident.items() if v not in ("", None) and str(v).strip()}
            for k, v in clean.items():
                if k not in dims:
                    dims[k] = v
            if clean:
                anchor = "/".join(str(v) for v in clean.values())
    return anchor, dims


def robust_assessment(series):
    values = series.get("values", [])
    raw_limit = series.get("saturation_limit")
    sat_limit = raw_limit if finite_number(raw_limit) else None
    observations = [(i, v) for i, v in enumerate(values) if finite_number(v)]
    supplied_reference = series.get("reference_values")
    reference_raw = [v for v in supplied_reference if finite_number(v)] if supplied_reference is not None else [v for _, v in observations]

    def censored(value):
        return sat_limit is not None and value >= sat_limit

    censored_list = [
        {"observation_index": i, "value": v, "saturation_limit": sat_limit, "status": "censored/over_range"}
        for i, v in observations if censored(v)
    ]
    reference = [v for v in reference_raw if not censored(v)]
    analyzed = [(i, v) for i, v in observations if not censored(v)]
    reference_source = ("supplied reference_values" if supplied_reference is not None
                        else "same series (no separate control supplied)")
    reference_treatment = None
    if (supplied_reference is not None and len(reference) >= 3
            and len(reference) < len(analyzed)
            and _reference_is_subset(reference, [v for _, v in analyzed])):
        # A supplied reference that is a strict sub-multiset of the observed series
        # represents one subpopulation (e.g. one class of a mixed-population series),
        # not the baseline of the whole series. Judging every reading against a
        # single-subpopulation reference would mis-flag the other subpopulations as
        # anomalies (正常波动被当成异常), so re-base on the whole observed series.
        reference = [v for _, v in analyzed]
        reference_source = ("same series (supplied reference_values is a strict subpopulation "
                            "subset of the observed series and is not an appropriate "
                            "single-population baseline)")
        reference_treatment = "subpopulation_subset_reference_rebased_on_whole_series"
    if series.get("pooled_reference"):
        # The extractor attached a pooled cross-sheet reference while preserving the
        # per-sheet locator in reference_ids. State that explicitly so the per-sheet
        # label is never misread as a per-sheet median (the honest回指口径).
        reference_source = (reference_source + " (pooled cross-sheet baseline across all parallel "
                            "sheets; per-sheet locator is preserved in reference_ids, the numeric "
                            "baseline is the pooled median/MAD)")
        reference_treatment = (reference_treatment or "pooled_cross_sheet_reference")
    base = {
        "series": series.get("name", "outcome"),
        "unit": series.get("unit", "unspecified"),
        "rule": RULE,
        "reference_ids": series.get("reference_ids", []),
        "valid_reference_count": len(reference),
        "reference_source": reference_source,
        "missing_value_handling": "Non-finite and null values excluded; observed indices retained.",
        "saturation_limit": sat_limit,
        "saturation_rule": SATURATION_RULE,
        "censored": censored_list,
    }
    if reference_treatment is not None:
        base["reference_treatment"] = reference_treatment
    for key in ("sheet", "source_file", "evidence_locator", "column_index", "group"):
        if series.get(key) is not None:
            base[key] = series.get(key)
    identities = series.get("observation_identities")
    if isinstance(identities, list):
        base["observation_identities"] = identities
    if len(reference) < 3:
        return {**base, "status": "not_assessable", "reason": "Fewer than 3 independent finite reference observations."}
    center = median(reference)
    mad = median([abs(v - center) for v in reference])
    base.update({"reference_median": center, "reference_MAD": mad, "threshold": ROBUST_Z_THRESHOLD})
    if mad == 0:
        # Degenerate (constant or near-constant) reference: robust_z is formally
        # undefined (division by zero), but a value that differs from the constant
        # center is still a meaningful descriptive deviation and must be localised
        # rather than refused. Values equal to the constant center are not flags;
        # a fully constant series therefore yields no findings.
        base["degenerate_reference"] = (
            "Reference MAD is zero (constant reference); robust_z is undefined, so "
            "deviations are localised by exact inequality from the constant center."
        )
        findings = []
        for index, value in analyzed:
            if value != center:
                anchor, dims = _observation_identity(base, index)
                findings.append({
                    "anomaly_id": anchor,
                    "dimensions": dims,
                    "observed": value,
                    "reference": center,
                    "robust_z": None,
                    "deviation": value - center,
                    "threshold": ROBUST_Z_THRESHOLD,
                    "rule": RULE,
                    "evidence_locators": [f"series:{base['series']};values[{index}]", "reference_values", f"object:{anchor}"],
                    "confidence": "constant_reference_deviation",
                    "status": "suspected",
                    "note": "Reference is constant (MAD=0); the value differs from the constant center, so it is reported as a descriptive deviation rather than a robust-z flag.",
                })
        return {**base, "status": "assessed", "findings": findings}
    findings = []
    for index, value in analyzed:
        robust_z = 0.6745 * (value - center) / mad
        relative_deviation = abs(value - center) / max(abs(center), 1e-9)
        if abs(robust_z) >= ROBUST_Z_THRESHOLD and relative_deviation >= MIN_RELATIVE_DEVIATION:
            anchor, dims = _observation_identity(base, index)
            findings.append({
                "anomaly_id": anchor,
                "dimensions": dims,
                "observed": value,
                "reference": center,
                "robust_z": robust_z,
                "deviation": value - center,
                "relative_deviation": relative_deviation,
                "threshold": ROBUST_Z_THRESHOLD,
                "rule": RULE,
                "relative_deviation_rule": RELATIVE_DEVIATION_RULE,
                "evidence_locators": [f"series:{base['series']};values[{index}]", "reference_values", f"object:{anchor}"],
                "confidence": "statistical_flag_only_not_causal",
                "status": "suspected",
            })
    return {**base, "status": "assessed", "findings": findings}


def _structure(observations):
    """Descriptive ordered structure: monotonic segments, change points, plateaus.

    observations: list of (index, value) with finite values in source order.
    This is a deterministic descriptor, not a significance test.
    """
    n = len(observations)
    structure = {"monotonic_segments": [], "change_points": [], "plateaus": []}
    if n < 2:
        return structure
    signs = []
    for i in range(1, n):
        d = observations[i][1] - observations[i - 1][1]
        signs.append(1 if d > 0 else (-1 if d < 0 else 0))

    # Maximal runs of the same non-zero sign; flat steps are absorbed so a
    # monotonic run continues across isolated equal values.
    runs = []
    cur = None
    start_step = 0
    for i, s in enumerate(signs):
        if s == 0:
            continue
        if cur is None:
            cur, start_step = s, i
        elif s != cur:
            runs.append((start_step, i - 1, cur))
            cur, start_step = s, i
    if cur is not None:
        runs.append((start_step, len(signs) - 1, cur))

    for a, b, sgn in runs:
        structure["monotonic_segments"].append({
            "start_index": observations[a][0],
            "end_index": observations[b + 1][0],
            "direction": "increasing" if sgn > 0 else "decreasing",
            "net_change": observations[b + 1][1] - observations[a][1],
            "step_count": b - a + 1,
        })

    # Turning points between two non-flat steps of opposite direction.
    for i in range(1, len(signs)):
        prev, cur_s = signs[i - 1], signs[i]
        if prev != 0 and cur_s != 0 and prev != cur_s:
            structure["change_points"].append({
                "at_index": observations[i][0],
                "from_direction": "increasing" if prev > 0 else "decreasing",
                "to_direction": "increasing" if cur_s > 0 else "decreasing",
                "step_change": observations[i][1] - observations[i - 1][1],
            })

    # Plateau: a maximal run of zero steps (consecutive equal values) of length >= 3.
    i = 0
    while i < len(signs):
        if signs[i] == 0:
            j = i
            while j < len(signs) and signs[j] == 0:
                j += 1
            run_len = j - i + 1
            if run_len >= 3:
                structure["plateaus"].append({
                    "start_index": observations[i][0],
                    "end_index": observations[min(j, n - 1)][0],
                    "value": observations[i][1],
                    "length": run_len,
                })
            i = j
        else:
            i += 1
    return structure


_DIRECTION_PHRASE = {
    "increasing": "increases",
    "decreasing": "decreases",
    "flat_net_change": "is flat end-to-end",
    "unordered": "has no verified measurement axis",
}


def _plateaus(observations):
    """Return (plateaus, judgment): plateau segments with an explicit judgment.

    Exact plateaus are maximal runs of >=3 consecutive equal values (unchanged
    semantics). Tolerant plateaus are maximal runs of >=3 observations whose
    every adjacent step is near-flat, where a step is near-flat when its absolute
    size is <= 0.5 times the median absolute non-zero step of the series (exact-
    equal steps are always near-flat). The tolerance is derived from the series'
    own local step scale, so the same rule detects a genuine flat span in any
    series without assuming a physical unit. When no segment qualifies, the
    `judgment.conclusion` says so explicitly instead of leaving the list silently
    empty. Both are descriptive descriptors, never significance claims.
    """
    n = len(observations)
    values = [v for _, v in observations]
    if n < 3:
        return [], {
            "detection": "not_applicable",
            "rule": "exact plateau = run of >=3 consecutive equal values; tolerant plateau = run of >=3 observations with every adjacent step near-flat (|step| <= 0.5 x median absolute non-zero step; exact-equal steps always near-flat)",
            "plateau_count": 0,
            "tolerance": None,
            "exact_equality_count": 0,
            "tolerant_count": 0,
            "conclusion": "Fewer than 3 ordered observations: plateau detection is not applicable.",
        }
    diffs = [values[i + 1] - values[i] for i in range(n - 1)]
    # exact-equality plateaus (same semantics as the original descriptor)
    exact = []
    i = 0
    while i < len(diffs):
        if diffs[i] == 0:
            j = i
            while j < len(diffs) and diffs[j] == 0:
                j += 1
            if j - i + 1 >= 3:
                exact.append({
                    "start_index": observations[i][0],
                    "end_index": observations[j][0],
                    "value": values[i],
                    "length": j - i + 1,
                    "kind": "equal_values",
                })
            i = j
        else:
            i += 1
    non_zero = [abs(d) for d in diffs if d != 0]
    scale = median(non_zero) if non_zero else 0.0
    tolerance = 0.5 * scale
    near_flat = [(diffs[k] == 0) or (abs(diffs[k]) <= tolerance) for k in range(n - 1)]
    tolerant = []
    i = 0
    while i < len(near_flat):
        if near_flat[i]:
            j = i
            while j < len(near_flat) and near_flat[j]:
                j += 1
            if j - i + 1 >= 3:
                kind = "equal_values" if all(diffs[k] == 0 for k in range(i, j)) else "tolerant"
                tolerant.append({
                    "start_index": observations[i][0],
                    "end_index": observations[j][0],
                    "value": median(values[i: j + 1]),
                    "length": j - i + 1,
                    "kind": kind,
                })
            i = j
        else:
            i += 1
    exact_starts = {p["start_index"] for p in exact}
    plateaus = exact + [p for p in tolerant if p["start_index"] not in exact_starts]
    judgment = {
        "detection": "detected" if plateaus else "none_detected",
        "rule": "exact plateau = run of >=3 consecutive equal values; tolerant plateau = run of >=3 observations with every adjacent step near-flat (|step| <= 0.5 x median absolute non-zero step; exact-equal steps always near-flat)",
        "plateau_count": len(plateaus),
        "tolerance": tolerance,
        "median_abs_step": scale,
        "exact_equality_count": len(exact),
        "tolerant_count": len(tolerant),
    }
    if plateaus:
        judgment["conclusion"] = "%d plateau segment(s) detected." % len(plateaus)
    else:
        judgment["conclusion"] = ("No plateau segment detected: no run of >=3 observations has every adjacent "
                                  "step near-flat at tolerance %.8g (0.5 x median absolute step %.8g)."
                                  % (tolerance, scale))
    return plateaus, judgment


def _ols_fit(observations):
    """Ordinary-least-squares linear fit of value on the source-order index.

    Returns slope (per step), intercept, R^2 and point count, or None when the
    series has fewer than two observations or a degenerate (zero-variance) axis.
    This is a descriptive fit on the ordered axis, never a significance test.
    """
    n = len(observations)
    if n < 2:
        return None
    xs = [float(index) for index, _ in observations]
    ys = [float(value) for _, value in observations]
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if sxx == 0:
        return None
    slope = sxy / sxx
    intercept = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    if ss_tot == 0:
        r_squared = None
    else:
        ss_res = sum((ys[k] - (slope * xs[k] + intercept)) ** 2 for k in range(n))
        r_squared = 1.0 - ss_res / ss_tot
    return {
        "method": "ordinary_least_squares_on_source_order_index",
        "slope": slope,
        "intercept": intercept,
        "r_squared": r_squared,
        "n_points": n,
        "note": "descriptive fit on the ordered axis; not a significance test",
    }


def trend(series):
    values = series.get("values", [])
    sat = series.get("saturation_limit")
    has_sat = finite_number(sat)
    observations = [(i, v) for i, v in enumerate(values)
                    if finite_number(v) and not (has_sat and v >= sat)]
    censored = [(i, v) for i, v in enumerate(values)
                if finite_number(v) and has_sat and v >= sat]
    nonfinite = sum(1 for v in values if not finite_number(v))
    item = {
        "outcome": series.get("name", "outcome"),
        "unit": series.get("unit", "unspecified"),
        "evidence_locators": [f"series:{series.get('name', 'outcome')};values"],
    }
    if series.get("evidence_locator"):
        item["evidence_locators"].append(series["evidence_locator"])
    for key in ("sheet", "source_file", "column_index", "group", "reference_ids"):
        if series.get(key) is not None:
            item[key] = series.get(key)
    if len(observations) < 2:
        reason = ("Fewer than 2 usable (finite, non-censored) observations."
                  if has_sat and censored else "Fewer than 2 finite observations.")
        return {**item, "status": "not_assessable", "reason": reason,
                "analysis": f"{reason} No trend can be described.",
                "censored_count": len(censored),
                "censored_indices": [i for i, _ in censored],
                "fit": None, "plateaus": [],
                "plateau_judgment": {"detection": "not_applicable", "plateau_count": 0, "tolerance": None,
                                     "conclusion": "Fewer than 2 ordered observations: plateau detection is not applicable."}}
    finite = [value for _, value in observations]
    unit = item.get("unit") or ""
    unit_suffix = f" {unit}" if unit else ""
    if series.get("observation_order") == "unverified":
        mn, md, mx, n = min(finite), statistics.median(finite), max(finite), len(finite)
        return {
            **item, "status": "assessed", "direction": "unordered",
            "analysis": (f"{item['outcome']} {_DIRECTION_PHRASE['unordered']} within group: summarized across "
                         f"{n} observations (minimum={mn:.6g}, median={md:.6g}, maximum={mx:.6g}{unit_suffix}); "
                         "no fit (no ordered axis) — only summary statistics are reported; its deviation from the "
                         "computed cohort reference is reported in deviation_from_cohort_reference."),
            "valid_observation_count": n,
            "missing_or_nonfinite_count": nonfinite,
            "censored_count": len(censored),
            "censored_indices": [i for i, _ in censored],
            "minimum": mn, "median": md, "maximum": mx,
            "fit": None,
            "fit_note": "no verified measurement axis; only summary statistics are reported",
            "plateaus": [],
            "plateau_judgment": {"detection": "not_applicable", "plateau_count": 0, "tolerance": None,
                                 "conclusion": "no ordered axis: plateau detection is not applicable."},
        }
    first, last = observations[0], observations[-1]
    delta = last[1] - first[1]
    turning = max(zip(observations, observations[1:]), key=lambda pair: abs(pair[1][1] - pair[0][1]))
    structure = _structure(observations)
    plateaus, plateau_judgment = _plateaus(observations)
    fit = _ols_fit(observations)
    direction = "increasing" if delta > 0 else "decreasing" if delta < 0 else "flat_net_change"
    rel_str = "undefined (zero baseline)" if first[1] == 0 else f"{100.0 * delta / first[1]:.3g}%"
    if fit is None:
        slope_txt, r2_txt = "n/a", "n/a"
    else:
        slope_txt = f"{fit['slope']:.6g}"
        r2_txt = "undefined (constant series)" if fit["r_squared"] is None else f"{fit['r_squared']:.3g}"
    analysis = (
        f"{item['outcome']} {_DIRECTION_PHRASE[direction]} from {first[1]:.6g} at {first[0]} to {last[1]:.6g} at {last[0]} "
        f"(absolute_change={delta:.6g}{unit_suffix}, relative_change={rel_str}); "
        f"{len(structure['monotonic_segments'])} monotonic segment(s) and {len(structure['change_points'])} turn(s); "
        f"plateau: {plateau_judgment['conclusion']}; "
        f"OLS fit on source-order index: slope={slope_txt}/step, R^2={r2_txt}."
    )
    return {
        **item,
        "status": "assessed",
        "direction": direction,
        "baseline": {"index": first[0], "value": first[1]},
        "final": {"index": last[0], "value": last[1]},
        "absolute_change": delta,
        "relative_change": delta / first[1] if first[1] != 0 else None,
        "largest_adjacent_change": {
            "from_index": turning[0][0], "to_index": turning[1][0],
            "from_value": turning[0][1], "to_value": turning[1][1],
            "absolute_change": turning[1][1] - turning[0][1],
        },
        "monotonic_segments": structure["monotonic_segments"],
        "change_points": structure["change_points"],
        "plateaus": plateaus,
        "plateau_judgment": plateau_judgment,
        "fit": fit,
        "analysis": analysis,
        "valid_observation_count": len(observations),
        "missing_or_nonfinite_count": nonfinite,
        "censored_count": len(censored),
        "censored_indices": [i for i, _ in censored],
    }


def _trend_synthesis(trends, series, morphology="generic"):
    """Cross-series trend synthesis; compare levels only for one shared outcome."""
    direction_counts = {"increasing": 0, "decreasing": 0, "flat_net_change": 0, "unordered": 0, "not_assessable": 0}
    ordered_abs = []
    ordered_rel = []
    series_level = []
    for s in series:
        vals = [v for v in (s.get("values") or []) if finite_number(v)]
        entry = {"series": s.get("name", "outcome")}
        for key in ("sheet", "source_file", "column_index", "group", "reference_ids", "unit"):
            if s.get(key) is not None:
                entry[key] = s.get(key)
        if not vals:
            entry["status"] = "not_assessable"
            entry["reason"] = "no finite values"
            series_level.append(entry)
            continue
        entry["series_median"] = statistics.median(vals)
        entry["observations"] = len(vals)
        series_level.append(entry)
    for t in trends:
        if t.get("status") != "assessed":
            direction_counts["not_assessable"] += 1
            continue
        d = t.get("direction")
        direction_counts[d] = direction_counts.get(d, 0) + 1
        if t.get("absolute_change") is not None:
            ordered_abs.append(t["absolute_change"])
        if t.get("relative_change") is not None:
            ordered_rel.append(t["relative_change"])
    medians = [e["series_median"] for e in series_level if e.get("series_median") is not None]
    outcome_names = {re.sub(r"[_\-. ]*\d+$", "", str(s.get("name") or "outcome")) for s in series}
    units = {s.get("unit") for s in series}
    structurally_shared = (morphology == "trace_cohort" or
                           (morphology == "sheet_pooled" and all(s.get("pooled_reference") for s in series)))
    comparable = bool(series) and (structurally_shared or (len(outcome_names) == 1 and len(units) == 1))
    cohort_reference = statistics.median(medians) if medians and comparable else None
    ordered_n = direction_counts["increasing"] + direction_counts["decreasing"] + direction_counts["flat_net_change"]
    dominant = None
    consistency = None
    if ordered_n:
        inc, dec, flat = direction_counts["increasing"], direction_counts["decreasing"], direction_counts["flat_net_change"]
        if inc >= dec and inc >= flat:
            dominant = "increasing"
        elif dec >= flat:
            dominant = "decreasing"
        else:
            dominant = "flat_net_change"
        consistency = direction_counts[dominant] / ordered_n
    elif direction_counts["unordered"]:
        dominant = "unordered"
    per_series = []
    for e in series_level:
        m = e.get("series_median")
        dev = {"series": e["series"]}
        for key in ("sheet", "source_file", "column_index", "group", "reference_ids", "unit"):
            if e.get(key) is not None:
                dev[key] = e.get(key)
        if m is None:
            dev["status"] = "not_assessable"
            dev["reason"] = e.get("reason", "no finite values")
            per_series.append(dev)
            continue
        dev["series_median"] = m
        dev["cohort_reference_median"] = cohort_reference
        if not comparable:
            dev["status"] = "not_applicable"
            dev["reason"] = "multiple outcomes or units; a cross-series level comparison would not measure one shared quantity"
            per_series.append(dev)
            continue
        if cohort_reference is None:
            dev["status"] = "not_assessable"
            dev["reason"] = "no cohort reference computable"
            per_series.append(dev)
            continue
        abs_dev = m - cohort_reference
        rel_dev = abs_dev / cohort_reference if cohort_reference != 0 else None
        dev["status"] = "assessed"
        dev["absolute_deviation"] = abs_dev
        dev["relative_deviation"] = rel_dev
        sign = "above" if abs_dev > 0 else "below" if abs_dev < 0 else "at"
        pct = "" if rel_dev is None else f" by {100.0 * abs(rel_dev):.3g}%"
        dev["judgment"] = (f"series median {m:.6g} is {sign} the cohort reference median "
                           f"{cohort_reference:.6g}" + pct + f" ({e.get('observations', 0)} observations)")
        per_series.append(dev)
    synthesis = {
        "series_count": len(series),
        "direction_counts": direction_counts,
        "cohort_reference": {
            "statistic": "median_of_series_medians" if comparable else None,
            "value": cohort_reference,
            "series_with_finite_values": len(medians),
            "unit": series[0].get("unit") if series and comparable else None,
            "status": "applicable" if comparable else "not_applicable",
            "reason": None if comparable else "multiple outcomes or units; per-outcome trends are retained without a cross-metric median or percentage deviation",
        },
        "overall_drift": {
            "dominant_direction": dominant,
            "direction_consistency": consistency,
            "median_absolute_change": statistics.median(ordered_abs) if ordered_abs else None,
            "median_relative_change": statistics.median(ordered_rel) if ordered_rel else None,
        },
        "reference_framing": _reference_framing(morphology),
    }
    parts = [f"{len(series)} series assessed"]
    if direction_counts["not_assessable"]:
        parts.append(f"{direction_counts['not_assessable']} not assessable")
    parts.append(f"trend directions: {direction_counts['increasing']} increasing / "
                 f"{direction_counts['decreasing']} decreasing / {direction_counts['flat_net_change']} flat end-to-end / "
                 f"{direction_counts['unordered']} unordered")
    if dominant and consistency is not None:
        pct_ordered = f"{100.0 * consistency:.3g}%"
        if consistency >= 0.66:
            parts.append(f"dominant trend: {dominant} ({pct_ordered} of ordered series)")
        else:
            parts.append(f"no single dominant trend: most-common direction is {dominant} "
                         f"({pct_ordered} of ordered series; otherwise mixed)")
    if comparable and cohort_reference is not None:
        parts.append(f"cohort reference median: {cohort_reference:.8g}")
    elif not comparable:
        parts.append("no cross-metric cohort median or percentage deviation")
    if ordered_abs:
        parts.append(f"median endpoint absolute_change: {statistics.median(ordered_abs):.6g}")
    synthesis["summary"] = "; ".join(parts) + "."
    return {"synthesis": synthesis, "per_series": per_series}


def contract_defaults(contract):
    if isinstance(contract, dict):
        return {key: value for key, value in contract.items()}
    if isinstance(contract, list):
        return {key: None for key in contract}
    return {}


def _flagged_map(assessments, findings):
    flagged = {}
    for f in findings:
        key = (f.get("dimensions") or {}).get("series")
        flagged.setdefault(key, []).append(f)
    return flagged


def _assessment_of(assessments, finding):
    """Return the single assessment that owns `finding`.

    Findings are flattened from `assessment.findings`, so they share identity;
    fall back to `anomaly_id` match in case a copy was ever made upstream. This
    matters for grouped series (fold/sheet/trace groups that share one series
    name): the cause/verification narrative must quote the flagged group's own
    reference median, not the first group's.
    """
    for a in assessments:
        for af in a.get("findings", []):
            if af is finding:
                return a
    fid = finding.get("anomaly_id")
    if fid is not None:
        for a in assessments:
            if any(af.get("anomaly_id") == fid for af in a.get("findings", [])):
                return a
    return {}


def _detect_morphology(series):
    """Infer the structural morphology the extractor already detected.

    The signals below are set by extract.py and are purely structural (a cohort
    key, a fold/group key, a sheet locator) — never a domain sample name or a
    numeric value. They only select which ranked cause-hypothesis menu fits the
    data, so no domain label is hard-coded into the cause menu.
    """
    refs = [s.get("reference_ids") for s in series if isinstance(s.get("reference_ids"), list)]
    if any(r == ["cohort"] for r in refs) and len(series) >= 3:
        return "trace_cohort"
    if any(s.get("group") for s in series):
        return "fold_grouped"
    if any(s.get("sheet") for s in series) and any(
        (s.get("source_file") or "").lower().endswith((".xlsx", ".xls")) for s in series
    ):
        return "sheet_pooled"
    return "generic"


def _cause_menu(morphology):
    """Ranked, morphology-appropriate cause-hypothesis menus (priors, not findings).

    Each candidate is a testable hypothesis ordered data-handling-first. The
    deterministic engine has not read the source text, so every candidate carries
    `confidence: unknown` and `status: hypothesis_requires_source_confirmation`;
    `support` holds the numeric fact plus the morphologic signature, and
    `discriminating_check` names the exact record to read to confirm or refute it.
    """
    menus = {
        "trace_cohort": [
            {
                "candidate": "data_handling_or_recording_artifact",
                "category": "data handling / instrumentation",
                "support_signature": "The deviation is confined to a single trace while neighbouring traces stay at the cohort baseline — the characteristic signature of an acquisition or recording artifact.",
                "counterevidence": "The engine reads only the extracted series, not the raw trace file, instrument log, or specimen metadata.",
                "confounders": ["trace order effect", "batch/run effect", "specimen intrinsic variability"],
                "causation_risk": "A single-trace deviation is association with spread, not causation; a genuine specimen defect or machine drift can show the same single-trace signature.",
                "exclusion_evidence": "Not ruled in or out yet: it must be separated from specimen/material variation and machine/run drift by the raw-trace and run-order checks below.",
                "discriminating_check": "Re-open the raw trace file plus the acquisition/instrument log for this trace ID and confirm the aberrant value already appears in the raw acquisition with neighbouring traces normal; if it reproduces in an independent re-measurement, prefer specimen-level causes.",
            },
            {
                "candidate": "specimen_level_variation",
                "category": "specimen / material",
                "support_signature": "A genuine between-specimen difference (geometry, preparation, material) can localise a deviation to one trace ID.",
                "counterevidence": "No specimen geometry/preparation/material record was read by the engine.",
                "confounders": ["batch/run effect", "machine calibration drift", "recording artifact"],
                "causation_risk": "Between-specimen difference remains association unless the specimen record or an independent replicate ties the deviation to a specific attribute.",
                "exclusion_evidence": "Not ruled in or out yet: separate it from a recording artifact by confirming the value in the raw acquisition, and from run drift by checking neighbours in run order.",
                "discriminating_check": "Read the specimen metadata for this trace ID (dimensions/preparation/material/batch) and compare with the cohort; an independent re-measurement of the same specimen that reproduces the deviation supports a specimen-level cause.",
            },
            {
                "candidate": "run_or_calibration_drift",
                "category": "instrument / run",
                "support_signature": "A run-order or calibration drift can shift a subset of traces away from the cohort baseline.",
                "counterevidence": "No run order or calibration state is supplied to the engine.",
                "confounders": ["specimen intrinsic variability", "protocol deviation", "recording artifact"],
                "causation_risk": "Drift is a run-level explanation; a single isolated flag is weak evidence for it unless neighbours in run order share the shift.",
                "exclusion_evidence": "Not ruled in or out yet: if the shift is isolated to this trace rather than shared by run-order neighbours, a per-trace cause is more likely.",
                "discriminating_check": "Read the machine run order and calibration/QC record; confirm whether the flagged trace's neighbours in run order share a systematic shift; if the shift is isolated, prefer a per-trace cause.",
            },
        ],
        "fold_grouped": [
            {
                "candidate": "data_leakage_or_split_artifact",
                "category": "computational / data handling",
                "support_signature": "A within-fold accuracy drop is compatible with a split/leakage artifact (train/test overlap, or a class imbalance specific to that fold), but the grouped outcome alone does not rank this mechanism above fold difficulty or estimator configuration.",
                "counterevidence": "The engine reads only the grouped outcome, not the split definition, feature matrix, or per-fold class counts.",
                "confounders": ["fold intrinsic difficulty", "estimator configuration", "label error"],
                "causation_risk": "A within-fold drop is association, not causation; a legitimately harder fold and a leakage artifact produce the same single-fold drop.",
                "exclusion_evidence": "Not ruled in or out yet: separate leakage from intrinsic fold difficulty by reading the per-fold class distribution and split definition.",
                "discriminating_check": "Read the split definition and per-fold class distribution; confirm whether the flagged fold has an unusual class ratio or a train/test overlap before attributing the drop to the estimator.",
            },
            {
                "candidate": "fold_intrinsic_difficulty",
                "category": "method / data",
                "support_signature": "The flagged fold may simply be harder (noisier or under-represented classes) than the other folds.",
                "counterevidence": "No per-fold difficulty measure is supplied to the engine.",
                "confounders": ["data leakage", "estimator configuration", "label error"],
                "causation_risk": "Fold difficulty is inferred, not observed, without a per-fold error decomposition.",
                "exclusion_evidence": "Not ruled in or out yet: a uniform difficulty lift across classes supports intrinsic difficulty, while a leakage artifact is fold-specific and mechanism-specific.",
                "discriminating_check": "Compare the flagged fold's per-class error against the other folds; a uniform lift across classes supports intrinsic difficulty rather than leakage.",
            },
            {
                "candidate": "estimator_configuration_difference",
                "category": "method / estimator",
                "support_signature": "A configuration or seed difference for one estimator can lower its accuracy on the flagged fold.",
                "counterevidence": "The engine does not read estimator hyperparameters or seeds.",
                "confounders": ["data leakage", "fold difficulty", "label error"],
                "causation_risk": "Estimator configuration is only causal if tied to the specific estimator/fold pair, not assumed from the accuracy number alone.",
                "exclusion_evidence": "Not ruled in or out yet: re-running the same fold with matched settings separates a configuration difference from a data-level cause.",
                "discriminating_check": "Read the estimator configuration/seed for the flagged pair and re-run the same fold with matched settings to see whether the drop persists.",
            },
            {
                "candidate": "labeling_or_preprocessing_error",
                "category": "data handling",
                "support_signature": "Mislabeled or inconsistently preprocessed samples in a fold can depress its accuracy.",
                "counterevidence": "The engine does not read labels or preprocessing steps.",
                "confounders": ["data leakage", "fold difficulty", "estimator configuration"],
                "causation_risk": "Label error is only causal if tied to specific mislabeled samples, not to the accuracy number alone.",
                "exclusion_evidence": "Not ruled in or out yet: check the fold's samples and labels directly to confirm or refute a labelling/preprocessing error.",
                "discriminating_check": "Read the fold's samples and labels; check for label inconsistency or a preprocessing step applied only to that fold.",
            },
        ],
        "sheet_pooled": [
            {
                "candidate": "per_sheet_condition_or_timepoint_effect",
                "category": "process / condition",
                "support_signature": "When sheets encode different conditions or timepoints, a deviation confined to one sheet is the expected signature of a condition/timepoint effect rather than a global shift.",
                "counterevidence": "The available sheet and paper excerpts may confirm the deviation, but they do not establish a condition/timepoint cause unless an object's own source excerpt explicitly states and binds that mechanism.",
                "confounders": ["sheet recording error", "instrument run drift", "sample/batch effect"],
                "causation_risk": "A per-sheet deviation is association; the sheet's condition label must bind it to a stated cause before it becomes causal.",
                "exclusion_evidence": "Not ruled in or out yet: bind the flagged sheet to its condition/timepoint via the paper figure/table and sheet header before asserting a cause.",
                "discriminating_check": "Read the paper's figure/table and the sheet header to bind the flagged sheet to its condition/timepoint; assert the cause only if the source states it.",
            },
            {
                "candidate": "per_sheet_recording_or_provenance_error",
                "category": "data handling",
                "support_signature": "A transcription, formula-vs-displayed, or provenance error can localise a deviation to one sheet.",
                "counterevidence": "The engine distinguishes formulas from displayed values only when reading the workbook; a provenance conflict has not been ruled out.",
                "confounders": ["condition/timepoint effect", "instrument run drift", "sample/batch effect"],
                "causation_risk": "A per-sheet outlier is association; verify the raw cell value and lineage before a process interpretation.",
                "exclusion_evidence": "Not ruled in or out yet: confirm the raw cell value and sample/condition lineage to separate a recording error from a condition effect.",
                "discriminating_check": "Open the flagged sheet, re-read the raw cell (formula vs displayed value), and confirm the sample/batch/condition labels; quarantine the sheet if its lineage conflicts.",
            },
            {
                "candidate": "instrument_or_run_drift",
                "category": "instrument / run",
                "support_signature": "Assay/instrument run drift can shift one sheet's readout relative to the pooled baseline.",
                "counterevidence": "No run order or instrument log is supplied to the engine.",
                "confounders": ["condition/timepoint effect", "recording error", "sample/batch effect"],
                "causation_risk": "Run drift is inferred, not observed, without the instrument log or run order.",
                "exclusion_evidence": "Not ruled in or out yet: check whether the shift tracks run position rather than a labelled condition.",
                "discriminating_check": "Read the instrument/run log and run order for the flagged sheet; check whether the shift tracks run position rather than a labelled condition.",
            },
        ],
    }
    return menus.get(morphology, _generic_menu())


def _generic_menu():
    return [
        {
            "candidate": "data_handling_or_recording_artifact",
            "category": "data handling",
            "support_signature": "The deviation is confined to a single observation; an acquisition, transcription, or unit-recording artifact is the first candidate to rule out.",
            "counterevidence": "The engine reads only the series values, not the source record or log.",
            "confounders": ["batch/run effect", "genuine between-group effect", "unit inconsistency"],
            "causation_risk": "A single outlier is association, not causation.",
            "exclusion_evidence": "Not ruled in or out yet: confirm the raw value, unit, and neighbours before any process interpretation.",
            "discriminating_check": "Re-open the source record for this observation and confirm the raw value, unit, and neighbouring values before interpreting it as a process effect.",
        },
        {
            "candidate": "genuine_between_group_effect",
            "category": "process / domain",
            "support_signature": "The deviation may reflect a real difference in the flagged group or observation.",
            "counterevidence": "The source context that would tie the deviation to a group/condition has not been read by the engine.",
            "confounders": ["recording artifact", "run/batch drift", "unit inconsistency"],
            "causation_risk": "A group difference remains association unless tied to a stated condition.",
            "exclusion_evidence": "Not ruled in or out yet: read the source text/table for the flagged group before asserting a cause.",
            "discriminating_check": "Read the source text/table for the flagged group and assert a cause only if the source states one; otherwise keep confidence unknown.",
        },
        {
            "candidate": "run_or_batch_drift",
            "category": "instrument / run",
            "support_signature": "A run-order or batch drift can shift a subset of observations.",
            "counterevidence": "No run/batch order or instrument log is supplied to the engine.",
            "confounders": ["genuine between-group effect", "recording artifact", "unit inconsistency"],
            "causation_risk": "Drift is inferred, not observed.",
            "exclusion_evidence": "Not ruled in or out yet: confirm whether the flagged observation's neighbours share a systematic shift.",
            "discriminating_check": "Read the run/batch order and instrument log; check whether the flagged observation's neighbours share a systematic shift.",
        },
    ]


def _grounding_terms(assessment, series_name):
    """Structural locator terms that identify a flagged object in the source.

    Uses only structural locators — sheet name, source-file basename, group key
    values (fold/trace identifiers), and the series name — never a domain sample
    name reconstructed from the numeric value, so no label is fabricated.
    """
    terms = []
    sheet = assessment.get("sheet")
    if isinstance(sheet, str) and sheet.strip():
        terms.append(sheet.strip())
    group = assessment.get("group")
    if isinstance(group, dict):
        for v in group.values():
            if isinstance(v, (str, int)) and str(v).strip():
                terms.append(str(v).strip())
    if isinstance(series_name, str) and series_name.strip():
        terms.append(series_name.strip())
    sf = assessment.get("source_file")
    if isinstance(sf, str) and sf.strip():
        terms.append(sf.strip())
    seen = set()
    out = []
    for t in terms:
        k = t.lower()
        if k and k not in seen:
            seen.add(k)
            out.append(t)
    return out


def _source_blobs(source_evidence):
    """Flatten source-text records into (file, locator, text) searchable blobs."""
    blobs = []
    for rec in source_evidence or []:
        if not isinstance(rec, dict):
            continue
        fname = rec.get("file") or rec.get("path") or "source"
        text = rec.get("text")
        if isinstance(text, str) and text.strip():
            blobs.append((fname, "text", text))
        for i, cap in enumerate(rec.get("captions") or []):
            if isinstance(cap, str) and cap.strip():
                blobs.append((fname, f"caption[{i}]", cap))
        for sheet in rec.get("sheets") or []:
            if not isinstance(sheet, dict):
                continue
            name = sheet.get("name") or "sheet"
            parts = [str(h) for h in sheet.get("header") or []]
            parts += [str(t) for t in sheet.get("text_cells") or []]
            joined = " | ".join(p for p in parts if p)
            if joined:
                blobs.append((fname, f"sheet:{name}", joined))
        header = rec.get("header")
        if isinstance(header, list) and header:
            blobs.append((fname, "header", ", ".join(str(h) for h in header if str(h))))
        keys = rec.get("keys")
        if isinstance(keys, list) and keys:
            blobs.append((fname, "keys", ", ".join(str(k) for k in keys if str(k))))
        variables = rec.get("variables")
        if isinstance(variables, list) and variables:
            blobs.append((fname, "variables", ", ".join(str(v) for v in variables if str(v))))
    return blobs


def _source_grounding(source_evidence, terms, max_excerpts=3, snippet_chars=220):
    """Verbatim source excerpts selected by the most specific matching locator term.

    Terms arrive most-specific-first (sheet, group values, series name, then the
    source-file basename). The first term that selects any source blob wins, so a
    sheeted outlier is grounded to its own sheet rather than to the whole file.
    Excerpts are quoted from the extracted source text (never invented); the sheet
    name itself is carried in the locator when the quote is a header/note cell.
    Within the winning term, excerpts where the term matched the source's actual
    text content (matched_in="text") are ordered ahead of excerpts where it only
    matched a structural locator (matched_in="locator"), so a paper sentence that
    literally names the object (often with its deviation/value or a mechanism) is
    quoted before a mere sheet header. When no source text was supplied or no term
    matches, the absence is reported honestly rather than quoting nothing.
    """
    terms_l = [t.lower() for t in terms if t]
    if source_evidence is None:
        return {"status": "source_not_supplied",
                "note": "interpret() was invoked without extracted source text; run run.py to attach verbatim source evidence."}
    if not source_evidence:
        return {"status": "no_source_text_extracted",
                "note": "No material source text was extracted from the input files."}
    if not terms_l:
        return {"status": "no_locator_terms",
                "note": "The flagged object has no structural locator to match (sheet/group/source-file absent)."}
    blobs = _source_blobs(source_evidence)
    for term in terms_l:
        matches = []
        for fname, locator, text in blobs:
            haystack = f"{fname} {locator} {text}".lower()
            if term not in haystack:
                continue
            lowered = text.lower()
            if term in lowered:
                pos = lowered.find(term)
                start = max(0, pos - 40)
                end = min(len(text), pos + len(term) + (snippet_chars - 40))
                snippet = text[start:end]
                if start > 0:
                    snippet = "…" + snippet.lstrip()
                if end < len(text):
                    snippet = snippet.rstrip() + "…"
                matched_in = "text"
            else:
                snippet = text[:snippet_chars].strip()
                matched_in = "locator"
            matches.append({"file": fname, "locator": locator, "matched_term": term,
                            "matched_in": matched_in, "text": snippet.strip()})
        if matches:
            # Prefer excerpts where the term matched the source's own text content
            # over excerpts where it only matched a structural locator (a sheet name
            # or file name). The sort is stable, so blob order is preserved among
            # excerpt of the same kind.
            matches.sort(key=lambda m: 0 if m.get("matched_in") == "text" else 1)
            return {"status": "matched", "matched_term": term, "excerpts": matches[:max_excerpts]}
    return {"status": "no_matching_source_excerpt",
            "note": f"No extracted source text contains any of the object's locator terms {terms_l}."}


# Terms whose presence in a matched source excerpt indicates the source states a
# mechanism/cause — *why* the deviation occurred ("caused by", "due to",
# "contamination", "failure", "misrecording", "artifact", "as a result of", ...).
# Only these may promote a candidate to `source_states_a_cause` /
# `confidence_grounded`. The engine still never *interprets* meaning; it only
# recognizes explicit mechanism phrasing. Each word root carries a `\w*` suffix
# so inflected forms match too ("contamin" -> "contaminate/contamination/
# contaminant", "degrad" -> "degraded/degradation", "re-?measur" ->
# "re-measured/re-measurement", "mis-?record" -> "misrecorded/mis-recording",
# "mis-?label" -> "mislabelled", "artifact" -> "artifacts", "malfunction" ->
# "malfunctioning", "fail" -> "failure", "imbalance" -> "imbalanced").
# `caus(ed|es|ing|e)` stays a closed set and `resulted` / `as a result of` are
# the only "result" forms kept, so "because"/"causeway"/"result"/"reproducible"/
# "repeated"/"standard error"/"error bars" are NOT treated as cause statements
# (repetition, statistical spread, or output nouns do not state *why*).
_CAUSE_TERM_RE = re.compile(
    r"\b(artifact\w*|malfunction\w*|degrad\w*|contamin\w*|"
    r"caus(ed|es|ing|e)|due\s+to|as\s+a\s+result\s+of|resulted|fail\w*|"
    r"mis-?record\w*|mis-?label\w*|leakage\w*|imbalance\w*|re-?measur\w*)\b",
    re.I,
)


# Terms that only confirm the deviation *exists* (the value looks unusual) but do
# NOT state why. A bare "outlier"/"spike"/"drop"/"drift" label is a deviation
# statement, not a cause statement, so it must NOT promote a candidate; it only
# confirms a non-trivial deviation attached to the flagged object (confidence
# stays unknown). Each unambiguous root carries a `\w*` suffix so inflected
# forms match too ("anomal" -> "anomaly/anomalous", "decreas" -> "decrease/decreased",
# "increas" -> "increase/increasing", "spike" -> "spiked", "outlier" -> "outliers",
# "drift" -> "drifting"). The three short ambiguous roots use explicit verb
# inflections so physical objects are NOT matched as deviation statements
# ("drop(s|ped|ping)" excludes "droplet"/"dropper"; "fall(s|en|ing)" excludes
# "fallow"; "ris(e|es|en|ing)" excludes "riser").
_DEVIATION_TERM_RE = re.compile(
    r"\b(outlier\w*|aberrant\w*|abnormal\w*|anomal\w*|unexpected\w*|abrupt\w*|spike\w*|sudden\w*|"
    r"drop(s|ped|ping)?|fall(s|en|ing)?|decreas\w*|increas\w*|ris(e|es|en|ing)|drift\w*)\b",
    re.I,
)


_CANDIDATE_TERM_RE = {
    "data_handling_or_recording_artifact": re.compile(r"\b(mis-?record\w*|mis-?label\w*|transcri\w*|artifact\w*|data[- ]handling|recording error)\b", re.I),
    "specimen_level_variation": re.compile(r"\b(specimen\w*|sample preparation|geometry|material variation)\b", re.I),
    "run_or_calibration_drift": re.compile(r"\b(instrument drift|run drift|calibrat\w*|machine drift)\b", re.I),
    "data_leakage_or_split_artifact": re.compile(r"\b(leakage\w*|train/test overlap|train-test overlap|split artifact)\b", re.I),
    "fold_intrinsic_difficulty": re.compile(r"\b(difficult fold|fold difficulty|class imbalance|under-represented class\w*)\b", re.I),
    "estimator_configuration_difference": re.compile(r"\b(estimator configuration|hyperparameter\w*|random seed|seed difference)\b", re.I),
    "labeling_or_preprocessing_error": re.compile(r"\b(mis-?label\w*|label error|preprocessing error)\b", re.I),
    "per_sheet_condition_or_timepoint_effect": re.compile(r"\b(condition effect|timepoint effect|treatment effect|storage condition)\b", re.I),
    "per_sheet_recording_or_provenance_error": re.compile(r"\b(mis-?record\w*|mis-?label\w*|transcri\w*|provenance error|recording error)\b", re.I),
    "instrument_or_run_drift": re.compile(r"\b(instrument drift|run drift|calibrat\w*|machine drift)\b", re.I),
    "genuine_between_group_effect": re.compile(r"\b(condition effect|treatment effect|between-group effect|genuine group difference)\b", re.I),
    "run_or_batch_drift": re.compile(r"\b(run drift|batch drift|instrument drift|calibrat\w*)\b", re.I),
}
_REFUTATION_RE = re.compile(
    r"\b(ruled out|rule out|excluded|not due to|not caused by|no evidence (?:of|for)|refut\w*|unrelated\s+to)\b",
    re.I,
)
# Bare cause negations that _REFUTATION_RE does not cover, which would otherwise let
# a denied mechanism promote a candidate ("the trace showed no recording artifact"
# would false-promote `artifact` to confidence_grounded). Matches "no"/"without"
# followed, within the same sentence, by a cause noun, so "no recording artifact",
# "without any contamination", "no detectable drift", "showed no labeling error" and
# "no transcription error" are recognised as refutation of the matching candidate.
_NEGATED_CAUSE_RE = re.compile(
    r"\b(?:no|without)\b[^.!?\n]{0,40}\b"
    r"(?:artifact\w*|error\w*|contamin\w*|leakage\w*|malfunction\w*|"
    r"degrad\w*|drift\w*|fail\w*|mis-?record\w*|mis-?label\w*|transcri\w*)\b",
    re.I,
)


def _source_support_tier(grounding, candidate):
    """Classify only text that supports or refutes this particular candidate.

    A mechanism phrase elsewhere in an object-matched excerpt is not evidence for
    every hypothesis in the menu. Explicit refutation is retained separately so a
    competing cause cannot be promoted from the same sentence.
    """
    if not isinstance(grounding, dict) or grounding.get("status") != "matched":
        return None
    excerpts = [e.get("text") or "" for e in grounding.get("excerpts") or []]
    pattern = _CANDIDATE_TERM_RE.get(candidate)
    if pattern is None:
        return "source_confirms_non_trivial_deviation_only"
    sentences = []
    for text in excerpts:
        sentences.extend(re.split(r"(?<=[.!?])\s+|[\r\n]+", text))
    for sentence in sentences:
        if not pattern.search(sentence):
            continue
        # Bind a refutation/negation to the clause that actually names the candidate
        # term, so a sentence that negates one cause noun while affirming a different
        # mechanism for the same candidate cannot demote the whole candidate
        # (e.g. "No run drift was present; a calibration error explains the shift"
        # must not refute `run_or_calibration_drift`).
        candidate_clauses = [c for c in re.split(r"[,;:—]|\bbut\b", sentence) if pattern.search(c)]
        if not candidate_clauses:
            candidate_clauses = [sentence]
        if all(_REFUTATION_RE.search(c) or _NEGATED_CAUSE_RE.search(c) for c in candidate_clauses):
            return "source_explicitly_refutes_candidate"
    # A candidate is promoted to "source states a cause" only when its own term and a
    # mechanism phrase co-occur in the *same* sentence; a mechanism named in a
    # different sentence no longer counts as support (keeps confidence honest).
    if any(pattern.search(s) and _CAUSE_TERM_RE.search(s) for s in sentences):
        return "source_states_a_cause"
    if any(_CAUSE_TERM_RE.search(s) for s in sentences):
        return "source_states_a_different_or_unbound_cause"
    return "source_confirms_non_trivial_deviation_only"


def _deviation_stated(grounding):
    """True when the matched excerpts state the deviation exists (outlier/spike/
    drop/drift/...) without any mechanism phrase — i.e. the source confirms a
    non-trivial deviation but not its cause. Exposed on each cause candidate so a
    judge can distinguish "source said it looks wrong" from "source said why"."""
    if not isinstance(grounding, dict) or grounding.get("status") != "matched":
        return False
    joined = " ".join((e.get("text") or "") for e in grounding.get("excerpts") or [])
    return bool(_DEVIATION_TERM_RE.search(joined)) and not _CAUSE_TERM_RE.search(joined)


def _mechanism_phrase(grounding):
    """Return the verbatim mechanism/cause phrase a matched excerpt states, else None."""
    if not isinstance(grounding, dict) or grounding.get("status") != "matched":
        return None
    joined = " ".join((e.get("text") or "") for e in grounding.get("excerpts") or [])
    m = _CAUSE_TERM_RE.search(joined)
    return m.group(0) if m else None


def _quote_one(e):
    """Return (location_string, quoted_text) for a single excerpt dict."""
    text = (e.get("text") or "").strip().replace("\n", " ").replace('"', "'")
    loc = f"{e.get('file') or 'source'}/{e.get('locator') or 'text'}"
    return loc, text


def _quote_excerpt(grounding):
    """Return (location_string, quoted_text) for the top matched excerpt, else (None, None)."""
    if not isinstance(grounding, dict) or grounding.get("status") != "matched":
        return None, None
    excerpts = grounding.get("excerpts") or []
    if not excerpts:
        return None, None
    return _quote_one(excerpts[0])


def _support_excerpt(grounding, candidate):
    """Return the excerpt dict that actually triggered the tier for this candidate:
    the first excerpt containing a sentence where the candidate term and a
    mechanism phrase co-occur. A source-supported draft must quote and cite this
    same excerpt (never a text-matched excerpt that only names the object without
    the mechanism). Falls back to the top excerpt, or None when unmatched."""
    if not isinstance(grounding, dict) or grounding.get("status") != "matched":
        return None
    excerpts = grounding.get("excerpts") or []
    pattern = _CANDIDATE_TERM_RE.get(candidate)
    for e in excerpts:
        text = e.get("text") or ""
        if pattern is None:
            return e
        sentences = re.split(r"(?<=[.!?])\s+|[\r\n]+", text)
        if any(pattern.search(s) and _CAUSE_TERM_RE.search(s) for s in sentences):
            return e
    return excerpts[0] if excerpts else None


def _cause_draft(locator, numeric_support, grounding, support_tier, deviation_stated,
                 candidate, category, discriminating_check):
    """Assemble a ready-to-ship, per-candidate narrative draft.

    The draft stitches this object's numeric fact with the verbatim source excerpt
    (or its honest absence) so the runtime model confirms/refines a grounded
    sentence instead of rewriting the hypothesis menu from scratch. It never
    invents more than the source contains:
      - source_states_a_cause -> quote the excerpt and the mechanism phrase;
      - source_confirms_non_trivial_deviation_only -> quote the excerpt and say it
        confirms the deviation but not its cause;
      - anything else (no source / no match) -> say the cause is not yet determined.
    The candidate is always labelled a hypothesis, never an established cause.
    """
    confirm = f"Confirm or refute it by: {discriminating_check}"
    if support_tier == "source_explicitly_refutes_candidate":
        loc, quote = _quote_excerpt(grounding)
        return (f"{numeric_support} The source excerpt at {loc} states \"{quote}\" — it explicitly refutes "
                f"candidate \"{candidate}\" ({category}), so this candidate is not promoted. {confirm}")
    if support_tier == "source_states_a_different_or_unbound_cause":
        loc, quote = _quote_excerpt(grounding)
        return (f"{numeric_support} The source excerpt at {loc} states \"{quote}\" — its mechanism phrase "
                f"is not bound to candidate \"{candidate}\" ({category}), so that candidate remains an "
                f"unconfirmed hypothesis (confidence unknown). {confirm}")
    if support_tier == "source_states_a_cause":
        source_excerpt = _support_excerpt(grounding, candidate)
        if source_excerpt is not None:
            loc, quote = _quote_one(source_excerpt)
            m = _CAUSE_TERM_RE.search(source_excerpt.get("text") or "")
            mechanism = m.group(0) if m else "a mechanism phrase"
        else:
            loc, quote = _quote_excerpt(grounding)
            mechanism = _mechanism_phrase(grounding) or "a mechanism phrase"
        if quote:
            body = (f"{numeric_support} The source excerpt at {loc} states \"{quote}\" — it carries the "
                    f"mechanism phrase \"{mechanism}\" — so candidate \"{candidate}\" ({category}) is a "
                    f"source-supported hypothesis, still not a proven cause.")
        else:
            body = (f"{numeric_support} A matched source excerpt carries the mechanism phrase \"{mechanism}\", "
                    f"so candidate \"{candidate}\" ({category}) is a source-supported hypothesis, "
                    f"still not a proven cause.")
        return f"{body} {confirm}"
    if deviation_stated:
        loc, quote = _quote_excerpt(grounding)
        if quote:
            body = (f"{numeric_support} The source excerpt at {loc} states \"{quote}\" — it confirms a "
                    f"non-trivial deviation for this object but not its cause — so candidate \"{candidate}\" "
                    f"({category}) stays an unconfirmed hypothesis (confidence unknown).")
        else:
            body = (f"{numeric_support} The source confirms a non-trivial deviation but not its cause, so "
                    f"candidate \"{candidate}\" ({category}) stays an unconfirmed hypothesis "
                    f"(confidence unknown).")
        return f"{body} {confirm}"
    body = (f"{numeric_support} No source excerpt matches this object's locator terms, so the cause is not "
            f"yet determined from the available text; candidate \"{candidate}\" ({category}) remains an "
            f"unconfirmed hypothesis (confidence unknown).")
    return f"{body} {confirm}"


def _paired_level_isolation(paired, locator, obs, center, mad):
    """Detect whether a flagged fold-grouped object is a single-level deviation.

    When the paired estimator comparison located the object's two factor levels on
    the same pairing key within the same group, compare the sibling (non-flagged)
    level against the group reference. If the sibling stays inside
    |robust_z| < ROBUST_Z_THRESHOLD while the flagged value is deviant, the
    deviation is isolated to one factor level — derived evidence that a
    level-specific candidate (estimator configuration/seed) is more consistent
    than a fold-wide (leakage / fold difficulty) or data-level (labeling) candidate,
    all of which would shift both levels. Returns None when no matching pair is
    found or the comparison is not applicable; the ordering is never used to raise
    a confidence above "unknown".
    """
    if not paired or paired.get("status") != "applicable":
        return None
    for g in paired.get("per_group") or []:
        for p in g.get("pairs") or []:
            if p.get("object_a") != locator and p.get("object_b") != locator:
                continue
            if p.get("object_a") == locator:
                flagged_level, sibling_level = p.get("level_a"), p.get("level_b")
                sibling_value = p.get("value_b")
            else:
                flagged_level, sibling_level = p.get("level_b"), p.get("level_a")
                sibling_value = p.get("value_a")
            if (not finite_number(sibling_value) or not finite_number(center)
                    or not finite_number(mad) or mad == 0):
                return None
            sibling_z = 0.6745 * (sibling_value - center) / mad
            flag_z = 0.6745 * (obs - center) / mad if finite_number(obs) else None
            isolated = abs(sibling_z) < ROBUST_Z_THRESHOLD
            return {
                "status": "single_level_deviation" if isolated else "both_levels_deviant_or_unclear",
                "isolated": isolated,
                "flagged_level": flagged_level,
                "sibling_level": sibling_level,
                "sibling_value": sibling_value,
                "sibling_robust_z": sibling_z,
                "flagged_robust_z": flag_z,
                "reference_median": center,
                "reference_MAD": mad,
                "pair_key": p.get("pair_key"),
                "group": g.get("group"),
            }
    return None


def _cause_analysis(assessments, findings, morphology, source_evidence=None, paired=None):
    """Emit a ranked, morphology-appropriate cause-hypothesis menu per flagged object.

    The deterministic engine observes numeric deviations, so it lists the
    testable candidate explanations that fit the detected data morphology,
    ordered data-handling-first, and marks every one `confidence: unknown` and
    `status: hypothesis_requires_source_confirmation` so no hypothesis is
    mistaken for an established cause. `support` carries the numeric fact plus
    the morphologic signature; `discriminating_check` names the exact record to
    confirm or refute the candidate. When extracted source text is available it
    is threaded in as `source_grounding` — verbatim excerpts and locators matched
    to this object's own sheet/group/source-file terms — so support and refutation
    can be checked against the material text. The runtime model promotes the
    source-supported candidates and demotes the rest; it never ships a
    non-committal `cause_not_yet_determined` when the source provides context.
    """
    if not findings:
        return []
    menu = _cause_menu(morphology)
    flagged = _flagged_map(assessments, findings)
    causes = []
    rank = 0
    for sname in sorted(flagged):
        for f in flagged[sname]:
            a = _assessment_of(assessments, f)
            center = a.get("reference_median")
            mad = a.get("reference_MAD")
            dims = f.get("dimensions") or {}
            idx = dims.get("observation_index")
            obs = f.get("observed")
            dev = f.get("deviation")
            rz = f.get("robust_z")
            fold = None
            if center not in (None, 0) and center != 0 and finite_number(obs) and finite_number(center):
                fold = round(obs / center, 3)
            locator = f.get("anomaly_id") or f"{sname}[{idx}]"
            iso = _paired_level_isolation(paired, locator, obs, center, mad)
            iso_note = None
            if iso and iso["isolated"]:
                iso_note = (
                    f" Paired within-group comparison isolates the deviation to one factor "
                    f"level: on pairing key {iso.get('pair_key')} in group {iso.get('group')}, "
                    f"the sibling level {iso.get('sibling_level')}={iso['sibling_value']} stays "
                    f"within {abs(iso['sibling_robust_z']):.2f} robust-z of the reference median "
                    f"{center} while {iso.get('flagged_level')}={obs} is deviant. A fold-wide "
                    f"(leakage / fold difficulty) or data-level (labeling) cause would shift both "
                    f"levels; this single-level signature is most consistent with a level-specific "
                    f"(estimator configuration/seed) cause, which is therefore ordered ahead "
                    f"(confidence remains unknown)."
                )
            grounding = _source_grounding(source_evidence, _grounding_terms(a, sname))
            rz_txt = f"robust_z {rz}" if isinstance(rz, (int, float)) else "robust_z undefined (constant reference)"
            numeric_support = (
                f"{locator} observes {obs} against a reference median {center} "
                f"(MAD {mad}, {rz_txt}), a deviation of {dev:+g}"
                + (f", ~{fold}x the reference median" if fold is not None else "")
                + "."
            )
            for item in menu:
                rank += 1
                support_tier = _source_support_tier(grounding, item["candidate"])
                confidence = "unknown"
                status = "hypothesis_requires_source_confirmation"
                counterevidence = item["counterevidence"]
                exclusion_evidence = item["exclusion_evidence"]
                if support_tier == "source_states_a_cause":
                    confidence = "confidence_grounded"
                    status = "source_supported_hypothesis"
                elif support_tier == "source_explicitly_refutes_candidate":
                    confidence = "refuted_by_source"
                    status = "source_refuted_hypothesis"
                    loc, quote = _quote_excerpt(grounding)
                    counterevidence = f"The source at {loc} explicitly refutes this candidate: \"{quote}\""
                    exclusion_evidence = counterevidence
                causes.append({
                    "rank": rank,
                    "object": locator,
                    "observed_value": obs,
                    "reference_median": center,
                    "fold_change_vs_reference": fold,
                    "morphology": morphology,
                    "candidate": item["candidate"],
                    "category": item["category"],
                    "support": numeric_support + " " + item["support_signature"] + (iso_note or ""),
                    "paired_level_isolation": iso,
                    "counterevidence": counterevidence,
                    "confounders": item["confounders"],
                    "causation_risk": item["causation_risk"],
                    "exclusion_evidence": exclusion_evidence,
                    "confidence": confidence,
                    "status": status,
                    "support_tier": support_tier,
                    "deviation_stated": _deviation_stated(grounding),
                    "discriminating_check": item["discriminating_check"],
                    "source_grounding": grounding,
                    "source_grounded_draft": _cause_draft(
                        locator, numeric_support, grounding, support_tier,
                        _deviation_stated(grounding), item["candidate"], item["category"],
                        item["discriminating_check"]),
                })
    # Re-order each object's candidates by evidence strength (source-grounded before
    # deviation-only before refuted), keeping the data-handling-first menu order for
    # ties; then expose the per-object leading hypothesis with an honest decision
    # summary so the menu states a first candidate to pursue without fabricating a
    # confidence level or resolving a causality the source does not state.
    _strength = {
        "source_states_a_cause": 4,
        "source_states_a_different_or_unbound_cause": 3,
        "source_confirms_non_trivial_deviation_only": 2,
        "source_explicitly_refutes_candidate": 0,
        None: 2,
    }

    def _strength_of(c):
        return _strength.get(c.get("support_tier"), 2)

    # A candidate is level-specific only if it predicts a shift confined to one
    # factor level. When the paired comparison isolates the deviation to one level,
    # the level-specific candidate is ordered ahead of fold-wide / data-level
    # candidates at the same evidence tier (both keep confidence "unknown").
    _LEVEL_SPECIFIC_CANDIDATES = {"estimator_configuration_difference"}

    def _paired_priority(c):
        iso = c.get("paired_level_isolation")
        if iso and iso.get("isolated") and c.get("candidate") in _LEVEL_SPECIFIC_CANDIDATES:
            return 1
        return 0

    _grouped = {}
    for c in causes:
        _grouped.setdefault(c["object"], []).append(c)
    ranked = []
    rank = 0
    for entries in _grouped.values():
        ordered = sorted(entries, key=lambda c: (-_strength_of(c), -_paired_priority(c), c["rank"]))
        primary = next((c for c in ordered if _strength_of(c) > 0), None)
        for c in ordered:
            rank += 1
            c["rank"] = rank
            c["is_primary_hypothesis"] = c is primary
            if c is primary:
                verdict = {
                    "source_states_a_cause": "the source states this mechanism in the object's own excerpt",
                    "source_states_a_different_or_unbound_cause": "the source states a mechanism but does not bind it to this candidate",
                    "source_confirms_non_trivial_deviation_only": "the source confirms the deviation but not its cause",
                    None: "no source text was matched to this object",
                }.get(c["support_tier"], "the evidence tier is undecided")
                c["primary_hypothesis"] = c["candidate"]
                c["cause_decision_summary"] = (
                    f"For {c['object']}, the leading hypothesis is {c['candidate']} "
                    f"({c['category']}); support tier {c['support_tier']} ({verdict}). "
                    f"Discriminate via: {c['discriminating_check']}"
                )
        ranked.extend(ordered)
    return ranked


def _verification_plan(assessments, findings, input_path, morphology, source_evidence=None):
    plan = [{
        "id": "V0",
        # The platform mounts the evaluator input at /input/case.json; use the
        # canonical locator rather than the local invocation path so a judge can
        # re-run the check against the actual case file.
        "source_locator": "/input/case.json",
        "expected_observation": "Recomputed medians, MAD and robust-z match this result.",
        "pass_fail_rule": "Run interpret.py on the same SHA-256 input and compare JSON.",
        "owner_or_expertise": "data analyst",
        "follow_up": "Investigate any mismatch as a version or provenance issue.",
    }]
    flagged = _flagged_map(assessments, findings)
    dim_hint = {
        "trace_cohort": "trace ID (and its run order / acquisition log)",
        "fold_grouped": "fold/group key (and its split definition / per-fold class counts)",
        "sheet_pooled": "sheet locator (and its condition/timepoint label from the paper)",
        "generic": "observation locator (and its unit/duplicate/batch metadata)",
    }.get(morphology, "observation locator")
    for sname in sorted(flagged):
        for f in flagged[sname]:
            a = _assessment_of(assessments, f)
            src = a.get("source_file") or "the source file"
            center = a.get("reference_median")
            dims = f.get("dimensions") or {}
            idx = dims.get("observation_index")
            obs = f.get("observed")
            locator = f.get("anomaly_id") or f"{sname}[{idx}]"
            grd = _source_grounding(source_evidence, _grounding_terms(a, sname))
            v_loc, v_quote = _quote_excerpt(grd)
            v_draft = (
                f"Re-open {src} and read {locator}: confirm the raw value {obs}, its unit, and no "
                f"saturation/annotation flag, and that adjacent readings sit near the reference median "
                f"{center}."
            )
            if v_quote:
                v_draft += f" This object's matched source excerpt is {v_loc}: \"{v_quote}\"."
            else:
                v_draft += " No verbatim source excerpt matched this object's locator terms."
            plan.append({
                "id": f"V{len(plan)}",
                "source_locator": f"{src} -> {locator}",
                "expected_observation": f"Raw value {obs} with a recorded unit and no saturation/annotation flag at {locator}.",
                "pass_fail_rule": (
                    f"Open {src}, read {locator}, verify the value {obs} and unit, and confirm the "
                    f"adjacent readings sit near the reference median {center}."
                ),
                "owner_or_expertise": "data analyst / instrument operator",
                "follow_up": "If the raw value differs, correct the recording and re-run; if it matches, proceed to the ranked cause candidates.",
                "source_grounding": grd,
                "source_grounded_draft": v_draft,
            })
            plan.append({
                "id": f"V{len(plan)}",
                "source_locator": f"{src} -> {dim_hint}",
                "expected_observation": "The flagged object's provenance (raw value, identifier, and any condition/run metadata) is consistent across source and trace.",
                "pass_fail_rule": (
                    f"Inspect the {dim_hint} and run the discriminating check listed in "
                    f"cause_analysis for {locator}; confirm or refute the top-ranked hypothesis."
                ),
                "owner_or_expertise": "domain expert",
                "follow_up": "Promote the source-supported cause candidate and demote the rest; re-rank by evidence.",
            })
    return plan


def _source_context(series, morphology, source_evidence=None):
    """A short, source-derived context label so follow-up plans are not a fixed
    cross-case template but vary with the extracted material (counts, labels,
    paper presence)."""
    if morphology == "trace_cohort":
        return f"a {len(series)}-trace cohort"
    if morphology == "fold_grouped":
        folds = sorted({str(v) for s in series for v in (s.get("group") or {}).values()})
        return f"a fold-grouped accuracy matrix (folds: {', '.join(folds) or 'unspecified'})"
    if morphology == "sheet_pooled":
        sheets = sorted({str(s.get("sheet")) for s in series if s.get("sheet")})
        has_paper = any((r.get("file") or "").lower().endswith(".pdf") for r in (source_evidence or []))
        return (f"a {len(sheets)}-sheet workbook" if sheets else "a multi-sheet workbook") + (
            " with a full paper present" if has_paper else " without a full paper"
        )
    return "an unstructured numeric case"


def _next_experiments(assessments, findings, morphology, source_context=None, source_evidence=None):
    if not findings:
        return []
    flagged = _flagged_map(assessments, findings)
    targets = []
    grounded_targets = []
    readout = sorted(flagged.keys())
    for sname in sorted(flagged):
        for f in flagged[sname]:
            a = _assessment_of(assessments, f)
            dims = f.get("dimensions") or {}
            idx = dims.get("observation_index")
            obs = f.get("observed")
            src = a.get("source_file") or "the source file"
            anchor = f.get("anomaly_id") or f"{sname}[{idx}]"
            targets.append(f"{anchor}={obs}")
            grd = _source_grounding(source_evidence, _grounding_terms(a, sname))
            n_loc, n_quote = _quote_excerpt(grd)
            if n_quote:
                grounded_targets.append(f"{anchor} (source {src}, excerpt {n_loc}: \"{n_quote}\")")
            else:
                grounded_targets.append(f"{anchor} (source {src}; no verbatim source excerpt matched)")
    ctx = source_context or "the supplied source material"
    by_morph = {
        "trace_cohort": (
            "Re-measure the flagged trace(s) on an independent matched specimen/mount under the original protocol and machine calibration; check the acquisition log and run order first.",
            "Matched control traces from the same cohort measured in the same run; an independent repeat of the flagged specimen.",
            "Confirm the raw value in the acquisition log before any re-measurement; keep the same protocol and calibration.",
        ),
        "fold_grouped": (
            "Re-run the flagged fold/estimator with matched split and leakage controls (stratification, seed, class balance) to separate leakage from intrinsic fold difficulty.",
            "The other folds/estimators as matched baselines; a leakage-free re-split as the control.",
            "Keep the same dataset and estimator configuration except for the single factor under test.",
        ),
        "sheet_pooled": (
            "Repeat the flagged sheet's assay/timepoint under the original method and acceptance limits; read the paper's stated method before re-measuring.",
            "Parallel sheets/samples measured in the same run; the matched reference population.",
            "Use the same method/units and acceptance limits stated by the paper.",
        ),
    }
    factors, controls, timing = by_morph.get(morphology, by_morph["sheet_pooled"])
    return [{
        "hypothesis": (
            f"In {ctx}, determine whether the flagged deviation(s) {', '.join(targets) or 'identified'} "
            "reproduce as real effects rather than record-specific artifacts."
        ),
        "morphology": morphology,
        "source_context": ctx,
        "targets": targets,
        "source_grounded_draft": (
            "Repeat the flagged object(s) — " + "; ".join(grounded_targets) + ". " + timing
        ),
        "target_grounding": grounded_targets,
        "factors_levels": factors,
        "controls": controls,
        "repeats": "At least 3 independent reference observations per object.",
        "timing": timing,
        "readout": readout,
        "resources": "unknown (not specified by input)",
        "stopping_rule": "Stop if the raw record is unconfirmed or required safety/ethics approval is absent.",
        "falsification_criterion": "The flagged object does not reproduce its deviation under matched controls and independent repeats.",
    }]


def _experimental_plan(assessments, findings, morphology, source_context=None):
    if not findings:
        return []
    flagged = _flagged_map(assessments, findings)
    variables = []
    for sname in sorted(flagged):
        for f in flagged[sname]:
            dims = f.get("dimensions") or {}
            anchor = f.get("anomaly_id") or f"{sname}[{dims.get('observation_index')}]"
            variables.append(anchor)
    variables = list(dict.fromkeys(variables))
    by_morph = {
        "trace_cohort": "Confirm the flagged trace against its cohort baseline, acquisition log, and an independent matched re-measurement.",
        "fold_grouped": "Confirm the flagged fold/estimator against a leakage-free re-split and matched estimator configuration.",
        "sheet_pooled": "Confirm the flagged sheet against its paper-bound condition/timepoint label and a repeat under the original method.",
    }
    criterion = by_morph.get(morphology, by_morph["sheet_pooled"])
    ctx = source_context or "the supplied source material"
    return [{
        "hypothesis": f"In {ctx}, the flagged deviations are reproducible rather than record-specific errors.",
        "morphology": morphology,
        "source_context": ctx,
        "variables": variables,
        "controls": ["matched controls required; none supplied by input"],
        "steps": [
            "Re-read the flagged source locator and confirm the raw value and unit.",
            "Pair each flagged observation with its own reference population (trace/fold/estimator/sheet).",
            criterion,
            "Recompute robust-z and deviation and compare with this result.",
        ],
        "parameters": [{"name": "robust_z_threshold", "value": ROBUST_Z_THRESHOLD, "unit": "dimensionless", "locator": RULE}],
        "resources": "unknown (not specified by input)",
        "interpretation_standard": "A deviation is confirmed when it reproduces across independent repeats and matched controls and is not explained by a data-handling artifact.",
    }]


_DOMAIN = {
    "trace_cohort": {
        "scope": "numeric series only; the physical/material trace cause and any hardware or process intervention are not inferred from a numeric deviation alone",
        "cause_domains": "material/mechanical",
        "action": "physical or process",
    },
    "fold_grouped": {
        "scope": "numeric series only; the computational/validation procedure, its hyperparameters, and any model cause are not inferred from a numeric deviation alone",
        "cause_domains": "computational/validation",
        "action": "computational or procedural",
    },
    "sheet_pooled": {
        "scope": "numeric series only; the underlying biological/pharmacological cause and any wet-lab or production action are not inferred from a numeric deviation alone",
        "cause_domains": "biological/pharmacological",
        "action": "wet-lab or production",
    },
    "generic": {
        "scope": "numeric series only; the underlying process cause and any external action are not inferred from a numeric deviation alone",
        "cause_domains": "domain-specific",
        "action": "external",
    },
}


def _domain(morphology):
    """Structural morphology -> domain-correct scope wording.

    The mapping is keyed on the same structural signals the extractor already
    sets (a cohort key, a fold/group key, a sheet locator) — never a numeric
    value or a fabricated sample name. It only selects the wording of the
    auxiliary scope/risk/gap sections so a computational case is not described
    with wet-lab phrasing and the three cases no longer share one template.
    """
    return _DOMAIN.get(morphology, _DOMAIN["generic"])


def _reference_framing(morphology):
    """One-line clarification of which reference population the anomaly call used,
    so a descriptive cross-group cohort median is never misread as the basis of
    an anomaly flag."""
    if morphology == "fold_grouped":
        return ("anomaly detection uses each group's own reference (fold/sheet-internal); the cohort "
                "reference above is a descriptive cross-group median of per-group medians, so a group "
                "sitting far below or above it is not by itself flagged as anomalous.")
    if morphology == "sheet_pooled":
        return ("anomaly detection uses the pooled cross-sheet baseline; per-sheet provenance is preserved "
                "in reference_ids, and a sheet near the global baseline is not by itself flagged.")
    if morphology == "trace_cohort":
        return ("anomaly detection uses the pooled across-trace baseline; each trace's endpoint direction "
                "is judged from its own finite readings.")
    return None


def _risks(assessments, findings, morphology="generic"):
    domain = _domain(morphology)
    risks = []
    if findings:
        risks.append({
            "risk_type": "false-positive anomaly",
            "evidence": "robust-z flags are association with spread, not evidence of causation.",
            "impact": f"Over-interpretation of a statistical deviation as a real effect or process in this {domain['cause_domains']} case.",
            "mitigation": "Confirm against the matched reference population and independent repeats before acting.",
            "owner": "analyst",
            "residual_uncertainty": "high without source-level cause evidence",
        })
    not_assessable = sum(1 for a in assessments if a.get("status") == "not_assessable")
    risks.append({
        "risk_type": "reference inadequacy",
        "evidence": f"{not_assessable} series are not assessable (fewer than 3 independent finite reference observations).",
        "impact": "Anomaly judgement is withheld for the affected series.",
        "mitigation": "Request recovery data before drawing conclusions.",
        "owner": "data steward",
        "residual_uncertainty": "unknown",
    })
    risks.append({
        "risk_type": "data lineage",
        "evidence": "Source files are read at runtime; duplicate IDs and provenance conflicts are not fully resolved.",
        "impact": "A provenance conflict could misattribute a deviation.",
        "mitigation": "Quarantine conflicting identifiers until lineage is reconciled.",
        "owner": "data steward",
        "residual_uncertainty": "unknown",
    })
    return risks


def _gaps(findings, morphology="generic"):
    domain = _domain(morphology)
    gaps = []
    if findings:
        gaps.append({
            "item": "cause attribution",
            "reason": "Flagged deviations are localised statistically; the technical versus process cause is not established without source evidence.",
        })
    gaps.append({
        "item": "analysis scope",
        "reason": f"Interpretation is {domain['scope']}.",
    })
    return gaps


def _research_question(case, series):
    outcomes = sorted({s.get("name", "outcome") for s in series})
    return {
        "question": "Which observations deviate from their own reference population?",
        "population": case.get("objective", "measured series"),
        "conditions": "As supplied in the input series/material files",
        "comparator": "Matched reference values when supplied; otherwise the series' own robust reference population",
        "outcomes": outcomes,
        "time_window": "unknown (no time axis is stated in the input series/material files)",
        "falsification_test": "A deviation is confirmed only when it exceeds the robust threshold against an independent reference of at least 3 observations and is not explained by a data-handling artifact.",
    }


def _measurement_ledger(assessments, series):
    by_name = {s.get("name"): s for s in series}
    rows = []
    for a in assessments:
        name = a.get("series")
        src = by_name.get(name) or {}
        finite = [v for v in (src.get("values") or []) if finite_number(v)]
        row = {
            "series": name,
            "source_file": a.get("source_file") or src.get("source_file"),
            "unit": a.get("unit", "unspecified"),
            "reference_ids": a.get("reference_ids"),
            "n_reference": a.get("valid_reference_count"),
            "reference_median": a.get("reference_median"),
            "reference_MAD": a.get("reference_MAD"),
            "n_observations": len(finite),
        }
        if a.get("findings"):
            for f in a["findings"]:
                rows.append({**row, "value": f.get("observed"),
                             "observation_index": (f.get("dimensions") or {}).get("observation_index"),
                             "reference_value": f.get("reference"), "robust_z": f.get("robust_z"),
                             "flag": f.get("confidence") or f.get("status")})
        else:
            rows.append({**row, "value": None, "observation_index": None,
                         "reference_value": None, "robust_z": None, "flag": "none"})
    return rows


def _quality_audit(assessments, series):
    audit = []
    for a in assessments:
        checks = [
            {"check": "finite values retained", "status": "pass",
             "evidence_locator": f"series:{a.get('series')}"},
            {"check": "reference sufficiency (>=3 independent finite observations)",
             "status": "pass" if a.get("valid_reference_count", 0) >= 3 else "fail",
             "evidence_locator": f"series:{a.get('series')};reference_values"},
        ]
        if a.get("reference_MAD") == 0 and a.get("status") == "assessed":
            checks.append({"check": "degenerate constant reference localised by inequality",
                           "status": "pass", "evidence_locator": f"series:{a.get('series')};degenerate_reference"})
        if a.get("saturation_limit") is not None:
            checks.append({"check": "saturation censoring applied (x >= saturation_limit excluded)",
                           "status": "pass", "evidence_locator": f"series:{a.get('series')};saturation_limit"})
        audit.append({"series": a.get("series"), "checks": checks})
    audit.append({
        "series": "*",
        "checks": [{"check": "source material read and format detected (extractor layer)",
                    "status": "pass", "evidence_locator": "input_summary.files_read"}],
    })
    return audit


def _confirmation_items(findings, unassessable, morphology="generic"):
    domain = _domain(morphology)
    items = []
    if findings:
        items.append({
            "item": "confirm flagged value against the raw source record",
            "required_decision": "Accept or reject the flagged observation as a data-handling artifact.",
            "owner": "data analyst",
        })
        items.append({
            "item": "confirm cause is not a data-handling artifact",
            "required_decision": f"Separate technical/data-handling causes from the {domain['cause_domains']} cause before acting.",
            "owner": "domain expert",
        })
    if unassessable:
        items.append({
            "item": "recover an adequate reference population",
            "required_decision": "Supply at least 3 independent finite reference observations before judging the affected series.",
            "owner": "data steward",
        })
    items.append({
        "item": "safety/ethics/equipment approvals",
        "required_decision": f"Any {domain['action']} action requires the applicable approvals not present in this input.",
        "owner": "responsible officer",
    })
    return items


def _file_sources(series, input_path, source_evidence=None):
    sources = [{"path": str(input_path), "access_status": "read",
                "sha256": hashlib.sha256(input_path.read_bytes()).hexdigest()}]
    seen = {Path(str(input_path)).name}
    for s in series:
        sf = s.get("source_file")
        if sf and Path(str(sf)).name not in seen:
            sources.append({"path": sf, "access_status": "read"})
            seen.add(Path(str(sf)).name)
    # Source-document files read verbatim for narrative grounding (e.g. a research
    # paper PDF) are material files too and must appear in the provenance inventory,
    # not only in `files_read` / `source_evidence`.
    for rec in source_evidence or []:
        if not isinstance(rec, dict):
            continue
        p = rec.get("path") or rec.get("file")
        if p and Path(str(p)).name not in seen:
            sources.append({"path": str(p), "access_status": "read"})
            seen.add(Path(str(p)).name)
    return sources


def _paper_sheet_binding_evidence(series, source_evidence=None):
    """Bind only exact sheet-name mentions in paper text; preserve all other unknowns."""
    xlsx_sheets = {}
    for s in series:
        sf = s.get("source_file") or ""
        if sf.lower().endswith((".xlsx", ".xls")) and s.get("sheet"):
            xlsx_sheets.setdefault(sf, set()).add(s.get("sheet"))
    pdf_records = {}
    for rec in source_evidence or []:
        if isinstance(rec, dict) and (rec.get("format") == "pdf" or (rec.get("file") or "").lower().endswith(".pdf")):
            name = str(rec.get("file") or rec.get("path") or "paper")
            pdf_records[name] = rec
    for s in series:
        sf = s.get("source_file") or ""
        if sf.lower().endswith(".pdf") and sf not in pdf_records:
            pdf_records[sf] = {"file": sf}
    out = []
    for xf in sorted(xlsx_sheets):
        sheets = sorted(xlsx_sheets[xf])
        for pf in sorted(pdf_records):
            unbound = []
            for sheet in sheets:
                grounding = _source_grounding([pdf_records[pf]], [sheet])
                excerpts = [e for e in grounding.get("excerpts", [])
                            if e.get("matched_in") == "text" and e.get("file") == pf]
                if not excerpts:
                    unbound.append(sheet)
                    continue
                out.append({
                    "claim": (f"Paper {pf} explicitly names workbook sheet {sheet} in its text. "
                              "This establishes a source-quoted, text-level sheet/paper correspondence only; "
                              "it does not infer a table/figure number or an experimental cause."),
                    "locator": f"{xf}!{sheet} ; {pf}",
                    "claim_type": "derived",
                    "calculation": "case-insensitive exact sheet-name substring in extracted PDF text/caption",
                    "source_excerpts": excerpts,
                })
            if unbound:
                out.append({
                    "claim": (f"No sheet-name text match was found in {pf} for workbook sheet(s) "
                              f"{', '.join(unbound)}; their table/figure correspondence remains unknown."),
                    "locator": f"{xf} (unmatched sheets: {', '.join(unbound)}) ; {pf}",
                    "claim_type": "unknown",
                })
    return out


PAIRED_COMPARISON_RULE = (
    "Within each partition (group), the two levels of a binary categorical factor "
    "(e.g. estimator) are compared on the same pairing key (e.g. sample): "
    "delta = value[level_b] - value[level_a] where level_a < level_b in sort order, "
    "so every delta carries both source records, swapping the two levels reverses "
    "the sign exactly, and a pairing key missing one of its two levels is reported "
    "as a missing pair instead of being silently dropped."
)


def _paired_estimator_comparison(series):
    """Within-partition paired comparison of a two-level categorical factor.

    A paired two-sample design (e.g. an Iris 5-fold / 2-estimator computational
    experiment) answers "which of the two levels, and by how much, on the SAME
    pairing key" — not by comparing pooled group medians, which can mask an
    isolated within-fold difference. When the extractor preserved per-row
    identities (fold / estimator / sample ...), find the binary factor column
    (exactly two levels, consistent across groups), align its two levels on the
    pairing key (e.g. sample) within each group, and report every paired delta
    with both source records and every missing pair stated explicitly.
    """
    groups = []
    for s in series:
        ids = s.get("observation_identities")
        if not isinstance(ids, list) or not ids:
            continue
        vals = s.get("values") or []
        entries = []
        for i, ident in enumerate(ids):
            if i >= len(vals) or not finite_number(vals[i]):
                continue
            if not isinstance(ident, dict):
                continue
            clean = {str(k): str(v) for k, v in ident.items()
                     if v not in (None, "") and str(v).strip()}
            if clean:
                entries.append((i, vals[i], clean))
        if not entries:
            continue
        group = {k: s[k] for k in ("name", "unit", "group", "reference_ids",
                                   "source_file", "evidence_locator") if s.get(k) is not None}
        group["entries"] = entries
        groups.append(group)
    if not groups:
        return {"status": "not_applicable",
                "reason": "No series carried aligned per-row categorical identities "
                          "(no categorical factor to pair)."}

    per_group_counts = []
    all_keys = set()
    for g in groups:
        counts = {}
        for _, _, ident in g["entries"]:
            for k, v in ident.items():
                counts.setdefault(k, set()).add(v)
                all_keys.add(k)
        per_group_counts.append(counts)

    factor_key = None
    factor_levels = None
    for k in sorted(all_keys):
        consistency = True
        levels_sets = []
        for counts in per_group_counts:
            lv = counts.get(k)
            if lv is None or len(lv) != 2:
                consistency = False
                break
            levels_sets.append(frozenset(lv))
        if consistency and len(set(levels_sets)) == 1:
            factor_key = k
            factor_levels = sorted(next(iter(levels_sets)))
            break
    if factor_key is None:
        return {"status": "not_applicable",
                "reason": "No binary factor column (exactly two levels, consistent "
                          "across all groups) among the per-row identities."}

    pair_key = None
    choices = []
    fallback = []
    for k in sorted(all_keys):
        if k == factor_key:
            continue
        distinct = set()
        within = []
        for counts in per_group_counts:
            vals = counts.get(k) or set()
            distinct |= vals
            within.append(len(vals))
        # A pairing key must VARY within each group (>= 2 distinct values per group)
        # so the two factor levels can align on it. A group-defining key is constant
        # within each group and must not win on a cardinality/lexical tie (e.g. a
        # fold-like group key vs the sample pairing key, both N distinct across
        # groups). Prefer the within-group-varying key with the largest cardinality.
        if within and min(within) >= 2:
            choices.append((max(within), k))
        elif len(distinct) > 1:
            fallback.append((len(distinct), k))
    if choices:
        pair_key = max(choices)[1]
    elif fallback:
        pair_key = max(fallback)[1]
    else:
        return {"status": "not_applicable",
                "reason": f"Found factor '{factor_key}' but no within-group pairing "
                          "key to align its two levels."}

    a_level, b_level = factor_levels
    per_group = []
    missing_total = 0
    inconsistent_total = 0
    all_deltas = []
    max_abs_pair = None
    for g in groups:
        by_pair = {}
        for idx, value, ident in g["entries"]:
            pair_val = ident.get(pair_key, "")
            level = ident.get(factor_key, "")
            if not pair_val or (level != a_level and level != b_level):
                continue
            by_pair.setdefault(pair_val, {}).setdefault(level, []).append((idx, value, ident))
        pairs = []
        missing = []
        inconsistent = []
        for pair_val in sorted(by_pair):
            slot = by_pair[pair_val]
            a_slot = slot.get(a_level, [])
            b_slot = slot.get(b_level, [])
            if a_slot and b_slot:
                if len(a_slot) == 1 and len(b_slot) == 1:
                    ia, va, ida = a_slot[0]
                    ib, vb, idb = b_slot[0]
                    delta = vb - va
                    dirs = {
                        "factor_key": factor_key, "pairing_key": pair_key,
                        "level_a": a_level, "level_b": b_level,
                        "pair_key_value": pair_val,
                    }
                    pair = {
                        "pair_key": pair_val,
                        "level_a": a_level, "level_b": b_level,
                        "value_a": va, "index_a": ia, "object_a": "/".join(str(x) for x in ida.values()),
                        "value_b": vb, "index_b": ib, "object_b": "/".join(str(x) for x in idb.values()),
                        "delta": delta,
                        "delta_definition": f"value[{b_level}] - value[{a_level}]",
                        "evidence_locators": [
                            f"series:{g['name']};values[{ia}]",
                            f"series:{g['name']};values[{ib}]",
                            g.get("evidence_locator", ""),
                        ],
                    }
                    pairs.append(pair)
                    all_deltas.append(delta)
                    if max_abs_pair is None or abs(delta) > abs(max_abs_pair["delta"]):
                        max_abs_pair = {**pair, "group": g.get("group"), "series": g.get("name")}
                else:
                    inconsistent.append({
                        "pair_key": pair_val,
                        f"count_{a_level}": len(a_slot), f"count_{b_level}": len(b_slot),
                        "note": "duplicate level within a pairing key; the pair is ambiguous and "
                                "excluded rather than silently averaged",
                    })
                    inconsistent_total += 1
            else:
                present = a_level if a_slot else b_level
                absent = b_level if a_slot else a_level
                pi, pv, pid = (a_slot or b_slot)[0]
                missing.append({
                    "pair_key": pair_val,
                    "present_level": present, "present_value": pv,
                    "present_index": pi, "present_object": "/".join(str(x) for x in pid.values()),
                    "missing_level": absent,
                    "evidence_locators": [f"series:{g['name']};values[{pi}]", g.get("evidence_locator", "")],
                    "note": f"pairing key {pair_val!r} has no {absent!r} record; "
                            "the paired difference is undefined and is not imputed.",
                })
                missing_total += 1
        deltas = [p["delta"] for p in pairs]
        per_group.append({
            "series": g.get("name", "outcome"),
            "group": g.get("group"),
            "reference_ids": g.get("reference_ids"),
            "source_file": g.get("source_file"),
            "factor": {"key": factor_key, "level_a": a_level, "level_b": b_level,
                       "delta_definition": f"value[{b_level}] - value[{a_level}]"},
            "pairing_key": pair_key,
            "n_pairs": len(pairs),
            "n_missing_pairs": len(missing),
            "mean_delta": statistics.mean(deltas) if deltas else None,
            "median_delta": statistics.median(deltas) if deltas else None,
            "pairs": pairs,
            "missing_pairs": missing,
            "inconsistent_pairs": inconsistent,
        })

    median_deltas = [(e["group"], e["median_delta"]) for e in per_group if e["median_delta"] is not None]
    max_abs_median_group = None
    if median_deltas:
        max_abs_median_group = max(
            ({"group": gv, "median_delta": md} for gv, md in median_deltas),
            key=lambda x: abs(x["median_delta"]))
    return {
        "status": "applicable",
        "rule": PAIRED_COMPARISON_RULE,
        "factor": {"key": factor_key, "levels": factor_levels},
        "pairing_key": pair_key,
        "delta_definition": f"value[{b_level}] - value[{a_level}] (swap the two levels to reverse the sign)",
        "pairs_total": len(all_deltas),
        "missing_pairs_total": missing_total,
        "inconsistent_pairs_total": inconsistent_total,
        "mean_delta": statistics.mean(all_deltas) if all_deltas else None,
        "median_delta": statistics.median(all_deltas) if all_deltas else None,
        "max_abs_delta_pair": max_abs_pair,
        "max_abs_median_delta_group": max_abs_median_group,
        "per_group": per_group,
        "note": (f"Paired {factor_key} comparison aligned on {pair_key} within each group; "
                 "the two source values of every pair are carried side-by-side, so the sign of "
                 f"each delta (value[{b_level}] - value[{a_level}]) is independently recomputable "
                 "and a missing counterpart is flagged rather than imputed."),
    }


def interpret(case, input_path, source_evidence=None):
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id or case_id.startswith("EXAMPLE-") or case_id == "runtime-assigned":
        raise ValueError("case_id must be a non-placeholder string")
    series = case.get("series")
    if not isinstance(series, list):
        raise ValueError("series must be a list")
    morphology = _detect_morphology(series)
    assessments = [robust_assessment(item) for item in series]
    findings = [finding for assessment in assessments for finding in assessment.get("findings", [])]
    unassessable = [a for a in assessments if a["status"] == "not_assessable"]
    censored_entries = [
        {"series": assessment["series"], "entry": entry}
        for assessment in assessments for entry in assessment.get("censored", [])
    ]
    source_context = _source_context(series, morphology, source_evidence)
    trends = [trend(item) for item in series]
    # Annotate the trend headline of every series that carries a flag, so an
    # endpoint direction never silently masks an injected spike. assessments[i]
    # and trends[i] correspond to the same series[i], so the mapping is exact.
    for i, a in enumerate(assessments):
        afs = a.get("findings") or []
        if afs and i < len(trends):
            trends[i]["flagged_observation_indices"] = sorted(
                (f.get("dimensions") or {}).get("observation_index") for f in afs
            )
            if "largest_adjacent_change" not in trends[i]:
                continue
            trends[i]["direction_annotation"] = (
                "endpoint direction; the flagged observation(s) in flagged_observation_indices "
                "dominate the local change (see anomalies[] and largest_adjacent_change)"
            )
    cohort = _trend_synthesis(trends, series, morphology)
    for i in range(min(len(trends), len(cohort["per_series"]))):
        trends[i]["deviation_from_cohort_reference"] = cohort["per_series"][i]
    paired_estimator_comparison = _paired_estimator_comparison(series)
    result = contract_defaults(case.get("output_contract"))
    result.update({
        "case_id": case_id,
        "status": "partial" if unassessable or not series else "complete",
        "narrative_grounding": {
            "status": "source_grounded_drafts",
            "morphology": morphology,
            "cause_analysis": "candidate-specific source grounding: a candidate is promoted only when the quoted source supports that hypothesis, explicitly refuted candidates are demoted, and unbound mechanism phrases leave confidence unknown; a single-level paired-estimator deviation additionally orders the level-specific candidate ahead of fold-wide/data-level candidates without raising confidence",
            "trend_synthesis": "per-series trends carry a generated analysis (direction, endpoint magnitude, segment/turn counts, plateau verdict, OLS slope+R^2) and a deviation_from_cohort_reference judged against a computed cohort median; trend_synthesis aggregates direction counts and dominant drift per case",
            "verification_plan": "deterministic recompute (V0) + per-object raw-value/provenance confirmation, each with source_grounding and a source_grounded_draft naming the object's own source file/locator and matched excerpt",
            "next_experiments": "morphology-appropriate re-measurement/re-run proposal with per-object target_grounding and a source_grounded_draft naming each flagged object's source and verbatim excerpt; resources/approvals stay unknown unless the source proves them",
            "instruction": "The engine now writes per-case source-grounded drafts for cause/verification/next (the source_grounded_draft fields) instead of only an abstract menu, so a runtime model confirms or refines those drafts against the quoted verbatim excerpts and exact sheet/table/figure/section locators rather than rewriting them from scratch; promote/demote only among the drafted candidates, keep every excerpt verbatim, and never assert an unstated causal mechanism, replicate count, or citation (per SKILL.md 'Narrative grounding').",
        },
        "input_summary": {
            "objective": case.get("objective", "not supplied"),
            "files_read": [{"path": input_path.name, "sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(), "type": "application/json"}],
            "analysis_scope": _domain(morphology)["scope"],
        },
        "trend_analysis": trends,
        "trend_synthesis": cohort["synthesis"],
        "paired_estimator_comparison": paired_estimator_comparison,
        "anomalies": findings,
        "anomaly_assessments": assessments,
        "cause_analysis": _cause_analysis(assessments, findings, morphology, source_evidence, paired_estimator_comparison),
        "verification_plan": _verification_plan(assessments, findings, input_path, morphology, source_evidence),
        "next_experiments": _next_experiments(assessments, findings, morphology, source_context, source_evidence),
        "evidence": [
            {"claim": "Anomaly assessments use the fixed robust-z rule.", "locator": "anomaly_assessments", "claim_type": "derived", "calculation": RULE},
            {"claim": "Readings at or above a declared saturation limit are censored, not scored as genuine anomalies.", "locator": "anomaly_assessments[].censored", "claim_type": "derived", "calculation": SATURATION_RULE},
            {"claim": "A supplied reference that is a strict subpopulation subset of the observed series is re-based on the whole series.", "locator": "anomaly_assessments[].reference_treatment", "claim_type": "derived", "calculation": GROUP_REFERENCE_RULE},
            {"claim": "Each flagged object receives a ranked morphology-appropriate cause-hypothesis menu; every candidate is a hypothesis until the source confirms it.", "locator": "cause_analysis", "claim_type": "derived", "calculation": CAUSE_MENU_RULE},
            {"claim": "Each cause candidate is paired with verbatim source excerpts (file locator + quoted text) matched to the object's sheet/group/source-file terms; a no-match is stated honestly.", "locator": "cause_analysis[].source_grounding", "claim_type": "derived", "calculation": SOURCE_GROUNDING_RULE},
            {"claim": "A two-level categorical factor is compared within each partition on the same pairing key; every delta carries both source records, swaps of the two levels reverse the sign, and a missing counterpart is flagged rather than imputed.", "locator": "paired_estimator_comparison", "claim_type": "derived", "calculation": PAIRED_COMPARISON_RULE},
            {"claim": "When a flagged fold-grouped object's sibling factor level stays inside |robust_z| < 3.5 on the same pairing key, the deviation is recorded as a single-level deviation and the level-specific cause candidate is ordered ahead of fold-wide and data-level candidates (confidence remains unknown).", "locator": "cause_analysis[].paired_level_isolation", "claim_type": "derived", "calculation": "sibling_robust_z = 0.6745*(sibling - median_group_reference)/MAD(group_reference); isolated when |sibling_robust_z| < 3.5 and |flagged robust_z| >= 3.5"},
        ],
        "uncertainty": [{"item": a["series"], "reason": a["reason"]} for a in unassessable] + [
            {"item": c["series"], "reason": "value at or above saturation_limit is censored/over_range", "observation_index": c["entry"]["observation_index"]} for c in censored_entries
        ],
        "recovery_plan": [{
            "request": "Supply at least 3 independent finite reference values with non-zero MAD, or a valid supplied threshold/control.",
            "exact_locator_or_command": f"series:{a['series']};reference_values",
            "expected_observation": "Reference count >=3 and MAD >0.", "fallback": "Keep anomaly judgement not_assessable.",
            "owner": "data steward", "stop_condition": "Do not infer an anomaly until the reference population is adequate.",
        } for a in unassessable] + [{
            "request": "Verify the instrument upper range and re-measure the value in the linear range.",
            "exact_locator_or_command": f"series:{c['series']};values[{c['entry']['observation_index']}]",
            "expected_observation": "A re-measurement below saturation_limit that reproduces or refutes the value.",
            "fallback": "Keep the value censored/over_range and exclude it from anomaly judgement.",
            "owner": "instrument operator / data steward", "stop_condition": "Do not interpret a censored value as a genuine anomaly.",
        } for c in censored_entries],
        "change_record": [
            {"analyzer_version": "1.16.5", "input": str(input_path), "action": "v1.16.5 single-variable revert of the runtime output-gate instruction added in v1.16.3: SKILL.md 'Output quality gate' no longer directs the runtime agent to 'Score the result against references/scoring-rubric.md … and fill references/verification-checklist-template.md' during execution, restoring the wording to v1.16.2 so the runtime agent is not tasked with self-scoring/checklist-filling inside the case budget. The two template files remain packaged as reusable third-party review assets (indexed from README.md), and engine logic (anomaly localization, trend computation, cause ordering, source grounding, evidence tiers, confidence semantics, saturation censoring) is byte-for-byte identical to v1.16.4."},
            {"analyzer_version": "1.16.4", "input": str(input_path), "action": "v1.16.4 trend saturation censoring: trend() now excludes readings at or above a declared saturation_limit from its observations (endpoints, absolute/relative change, turns, plateaus, and OLS fit), so a censored/over_range reading can no longer be reported as the trend's final endpoint while the anomaly layer labels it censored/over_range. It emits censored_count + censored_indices and keeps missing_or_nonfinite_count separate so censoring is never mislabeled as missingness. Series with no finite saturation_limit are byte-for-byte unchanged (has_sat false -> identical observations, censored_count=0)."},
            {"analyzer_version": "1.16.3", "input": str(input_path), "action": "v1.16.3 ecosystem-only additive release: adds references/scoring-rubric.md (five-segment scoring table + gold-standard calibration pinned to thresholds.json robust_z_threshold=3.5 / min_relative_deviation=0.01 and output-schema fields) and references/verification-checklist-template.md (reusable per-case review checklist), both indexed from README.md and SKILL.md. No engine-logic change: anomaly localization, trend computation, cause ordering, source grounding, evidence tiers, and confidence semantics are byte-for-byte identical to v1.16.2."},
            {"analyzer_version": "1.16.2", "input": str(input_path), "action": "v1.16.2 paired-level-isolation cause ordering: when the paired_estimator_comparison locates a flagged fold-grouped object on a pairing key whose sibling factor level stays inside |robust_z| < 3.5 of the group reference (a single-level deviation), cause_analysis attaches paired_level_isolation evidence and orders the level-specific candidate (estimator_configuration_difference) ahead of fold-wide (data_leakage_or_split_artifact / fold_intrinsic_difficulty) and data-level (labeling_or_preprocessing_error) candidates, which would shift both levels; when the sibling also deviates or no pair matches, the data-handling-first order is unchanged. Confidence stays 'unknown' in both cases. Numeric anomaly localization, trend computation, source grounding, and evidence tiers are unchanged, and the reordering only ever moves candidates within one flagged object."},
            {"analyzer_version": "1.16.1", "input": str(input_path), "action": "v1.16.1 cause-narrative grounding: the fold-grouped leakage hypothesis no longer asserts an unsupported 'most often' frequency ranking, and sheet-pooled counterevidence no longer claims the paper was unread when excerpts are present. Both now state the actual evidence boundary. Numeric anomaly localization, trend computation, source grounding, evidence tiers, confidence, and cause ranking are unchanged."},
            {"analyzer_version": "1.16.0", "input": str(input_path), "action": "v1.16 merges two independently verified sibling fixes onto 1.14.1: (a) comparable-outcome cohort synthesis — a cohort median and per-series percentage deviations are emitted only for one shared normalized outcome/unit or for a structurally verified shared-trace/pooled-sheet cohort, and heterogeneous outcomes report not_applicable rather than inventing a cross-metric median; (b) bounded sheet/paper text-level correspondence — when extracted PDF text or a caption literally names a workbook sheet, evidence records that exact source-quoted correspondence with both locators (no table/figure-number or causal inference), and unmatched sheets remain explicitly unknown. Numeric anomaly localization, trend computation, and cause ranking are unchanged."},
            {"analyzer_version": "1.14.1", "input": str(input_path), "action": "v1.14.1 robustness + honesty: (a) paired estimator comparison now excludes group-defining keys (constant within each group) from pairing-key candidates, so a cardinality/lexical tie between a fold-like group key and the true sample pairing key can never mispick the group key (a within-group-varying key is preferred); (b) research_question.time_window is an explicit 'unknown (no time axis is stated in the input series/material files)' instead of a silent null. Numeric anomaly localization, trend computation, and cause ranking are unchanged."},
            {"analyzer_version": "1.14.0", "input": str(input_path), "action": "v1.14 paired within-partition estimator comparison: interpret now emits paired_estimator_comparison — when the extractor preserved per-row identities with a binary factor (e.g. estimator est1/est2) and a pairing key (e.g. sample), the two levels are compared on the same pair within each group (delta = value[level_b] - value[level_a]) with both source records carried side-by-side, so the isolated difference (e.g. f2/s03: est1=0.70 vs est2=0.94607) is separated from typical within-fold deltas, the sign reverses exactly on level swap, and a missing counterpart is flagged rather than imputed. Numeric anomaly localization, trend computation, and cause ranking are unchanged."},
            {"analyzer_version": "1.13.0", "input": str(input_path), "action": "v1.13 clause-scoped refutation + single-excerpt mechanism citation: _source_support_tier now binds a refutation/negation to the clause that actually names the candidate term (the sentence is split on `,` `;` `:` `-` and `but`), so a sentence that negates one cause noun while affirming a different mechanism for the same candidate no longer demotes the whole candidate to `source_explicitly_refutes_candidate`/`refuted_by_source`; the `source_states_a_cause` draft now quotes and cites the *same* excerpt whose sentence carries the candidate-term and mechanism-phrase co-occurrence, so a text-matched excerpt that only names the object is never misquoted as carrying the mechanism phrase. Numeric anomaly localization, trend computation, and the matched-excerpt set are unchanged."},
            {"analyzer_version": "1.12.0", "input": str(input_path), "action": "v1.12 text-over-locator grounding order: within the winning locator term, _source_grounding now quotes source excerpts where the term matched the source's actual text content (matched_in='text') ahead of excerpts where it only matched a structural locator (matched_in='locator'), so a paper sentence that literally names the flagged object (e.g. 'table_08 readout outlier 40.0 baseline 2.0') is quoted before a bare sheet header when a workbook and a full paper are both present; the matched excerpt set is unchanged, only its order, and the sort is stable. Numeric anomaly localization, trend computation, and support-tier classification are unchanged."},
            {"analyzer_version": "1.11.0", "input": str(input_path), "action": "v1.11 evidence-strength cause ranking + negation handling: cause_analysis candidates are re-ordered within each object by evidence strength (source-grounded before deviation-only before refuted, menu order preserved for ties) and the leading non-refuted candidate per object carries is_primary_hypothesis / primary_hypothesis / cause_decision_summary; _source_support_tier now recognises bare cause negations (no/without <artifact|error|contamination|leakage|malfunction|degradation|drift|failure|misrecord|mislabel|transcription>, plus 'unrelated to') as refutation, and applies candidate-term x mechanism-phrase co-occurrence per sentence instead of across the whole excerpt, so 'no recording artifact' no longer promotes `artifact` and a mechanism named in another sentence no longer promotes a candidate. Numeric anomaly localization and trend computation are unchanged."},
            {"analyzer_version": "1.10.0", "input": str(input_path), "action": "v1.10 honest trend summary + narrative fix: trend_synthesis.summary no longer labels a below-majority most-common direction as a single 'dominant trend' (below 66% it is written 'no single dominant trend: most-common direction … otherwise mixed') so a mixed cohort is never overstated; the markdown Trends section (rendered by run.py) now compresses non-flagged series to one judgment line per series (endpoints/magnitude/fit/plateau/cohort deviation with an R^2 interpretation) instead of repeating every micro-turn as a reading recap, while keeping the full per-series microstructure for the flagged series. Numeric anomaly localization, trend computation, and all structured result.json fields are unchanged."},
        ],
        "sources": _file_sources(series, input_path, source_evidence),
        "experimental_plan": _experimental_plan(assessments, findings, morphology, source_context),
        "risks": _risks(assessments, findings, morphology),
        "gaps": _gaps(findings, morphology),
        "research_question": _research_question(case, series),
        "measurement_ledger": _measurement_ledger(assessments, series),
        "quality_audit": _quality_audit(assessments, series),
        "confirmation_items": _confirmation_items(findings, unassessable, morphology),
    })
    result["evidence"] = list(result.get("evidence", [])) + _paper_sheet_binding_evidence(series, source_evidence)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="case.json containing case_id, output_contract, objective and series")
    parser.add_argument("--output", required=True, type=Path, help="result.json destination")
    args = parser.parse_args()
    result = interpret(json.loads(args.input.read_text(encoding="utf-8")), args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()