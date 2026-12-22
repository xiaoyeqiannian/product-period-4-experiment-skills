# Reproducible scientific analysis

Install this directory intact as an Agent skill. Give the Agent case.json, task.md and the referenced materials. Ask it to run SKILL.md and return result.json, report and editable evidence. On Harbor use /input and /app/output. Outside Harbor substitute equivalent directories. Confirm the result matches the original contract, rerun the saved driver in a fresh directory and compare the reconciliation checks.

The Agent writes the case-specific analysis. For a local Python 3.10+ environment install the libraries used by the selected branches with `python -m pip install pandas numpy scipy matplotlib scikit-learn openpyxl xlrd`. SQLite and the independent checker use the Python standard library. Record actual versions at runtime. Use read-only local inputs. The checker fits in-memory tables and unweighted groups only.

## Independent check example (synthetic)

From the skill directory run

```sh
printf 'batch,mass\nA,1\nA,1\nA,4\nB,5\nB,\n' > example.csv
python3 scripts/groups.py example.csv batch mass
python3 scripts/groups.py example.csv batch absent
```

Example output excerpt for A is `{"n":3,"mean":2.0,"std":1.7320508075688772}`. Removing one repeated observation changes the mean to 2.5. B has two records, one measured mass and undefined sample SD. The second command should exit nonzero and identify a missing column.

Use UTF-8 CSV with unique headers. Blank denotes missing. Translate documented sentinels first and retain original units. For SQLite or spreadsheets call `from groups import summarize` beside the copied module, then `audit = summarize(rows, group, features, ddof=1)`. Supply records keyed by column name, group labels as exact strings, missing values as None, numeric features as names. Use ddof=0 for population SD. Positions start at one in supplied order. Save their source-key mapping. Compare each group's count and features with the main computation. Null mean indicates no valid measurement, null SD means n ≤ ddof. Keep missing group positions outside labeled counts.

On error inspect the indicated field, encoding and population mapping, correct the parser from source evidence and rerun. Preserve independent results and mark affected outputs partial if unresolved. When changing the checker repeat this example and verify the missing-column failure.

## Verify alignment before fitting

Assign unique string keys at import from source identity and record number or a declared non-null unique database key. Never renumber after sorting. Compare identical raw scalar representations, with missing values normalized to None on both sides. Include target and all unchanged predictors. This check requires one row per key and independent selection from the original source.

```python
from groups import verify_pairs
raw = [("a", {"x": "1", "y": "8"}), ("b", {"x": "2", "y": "9"})]
assert verify_pairs(raw, reversed(raw), ["x", "y"]) == 2
swapped = [(k, dict(r, y=s["y"])) for (k, r), (_, s) in zip(raw, reversed(raw))]
verify_pairs(raw, swapped, ["x", "y"])  # ValueError identifies both y mismatches
```
