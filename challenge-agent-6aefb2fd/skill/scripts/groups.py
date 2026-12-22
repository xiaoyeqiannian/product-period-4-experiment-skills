"""Independent grouped statistics on a selected, unscaled population."""
import argparse
import csv
import json
import math
import statistics


def checked_predict(model, matrix, source, observed, fields, audit, transformer=None):
    """Rebuild dense prediction inputs in observed target order from keyed rows."""
    import numpy as np

    for keys in (source.index, observed.index):
        if not keys.is_unique or keys.hasnans:
            raise ValueError("ambiguous prediction keys")
    if not len(observed) or not observed.index.isin(source.index).all():
        raise ValueError("missing prediction keys")
    rows = source.loc[observed.index]
    if not rows[observed.name].equals(observed):
        raise ValueError("target does not match source key")
    expected = rows.loc[:, list(fields)]
    if transformer is not None:
        expected = transformer.transform(expected)
    a, b = np.asarray(matrix), np.asarray(expected)
    if a.ndim != 2 or a.shape != b.shape or not np.isfinite(b).all():
        raise ValueError("invalid prediction matrix")
    changed = np.any(a != b, axis=1)
    audit["prediction_input"] = dict(rows=len(rows), rebuilt_rows=int(changed.sum()))
    return model.predict(expected)


def verify_pairs(source, selected, fields):
    """Compare two iterables of (stable key, raw record) for one population."""
    fields = tuple(fields)
    if not fields or len(set(fields)) != len(fields):
        raise ValueError("expected unique raw fields")

    def index(records):
        table = {}
        for key, row in records:
            if not isinstance(key, str) or not key.strip() or key in table:
                raise ValueError("missing or duplicate source key")
            table[key] = tuple(row[name] for name in fields)
        return table

    original, actual = index(source), index(selected)
    if not original or original.keys() != actual.keys():
        raise ValueError("empty or changed source population")
    changed = {}
    for key, before in original.items():
        diff = [f for f, x, y in zip(fields, before, actual[key])
                if type(x) is not type(y) or x != y]
        if diff:
            changed[key] = diff
    if changed:
        raise ValueError(f"{len(changed)} mismatched rows, fields by key: {changed}")
    return len(original)


def summarize(rows, group, features, ddof=1):
    features = list(features)
    if ddof not in (0, 1) or not features or group in features or len(set(features)) != len(features):
        raise ValueError("check group, unique numeric features and ddof (0 or 1)")
    groups, missing = {}, []
    for i, row in enumerate(rows, 1):
        label = row[group]
        if label is None or label == "":
            missing.append(i)
            continue
        if not isinstance(label, str):
            raise TypeError("map group labels to lossless strings first")
        entry = groups.setdefault(label, {"positions": [], "values": {f: [] for f in features}})
        entry["positions"].append(i)
        for f in features:
            x = row[f]
            if x is None or x == "":
                continue
            try:
                v = float(x)
                if isinstance(x, bool) or not math.isfinite(v):
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                raise ValueError(f"invalid measurement at row {i}, field {f}") from None
            entry["values"][f].append(v)
    if not groups:
        raise ValueError("empty population or no known groups")
    sd = statistics.stdev if ddof else statistics.pstdev
    for entry in groups.values():
        entry["count"] = len(entry["positions"])
        entry["features"] = {
            f: dict(n=len(xs), mean=statistics.mean(xs) if xs else None,
                    std=sd(xs) if len(xs) > ddof else None)
            for f, xs in entry.pop("values").items()
        }
    return dict(ddof=ddof, missing_group_positions=missing, groups=groups)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path")
    parser.add_argument("group")
    parser.add_argument("features", nargs="+")
    parser.add_argument("--ddof", type=int, choices=[0, 1], default=1)
    args = parser.parse_args()
    try:
        with open(args.csv_path, encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            fields = reader.fieldnames or []
            if len(fields) != len(set(fields)) or not set([args.group] + args.features).issubset(fields):
                raise ValueError("duplicate header or missing requested column")
            rows = list(reader)
            if any(None in row or None in row.values() for row in rows):
                raise ValueError("row width differs from header")
            print(json.dumps(summarize(rows, args.group, args.features, args.ddof),
                             allow_nan=False, ensure_ascii=False, indent=2))
    except (OSError, ValueError, csv.Error, OverflowError) as error:
        parser.error(str(error))
