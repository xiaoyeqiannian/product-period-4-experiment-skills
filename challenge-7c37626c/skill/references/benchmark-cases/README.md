# Synthetic base-vs-Skill benchmark cases

These three cases are **self-made and synthetic**. They are not organizer cases,
not hidden tests, and not an official platform score. Their purpose is to make
the workflow's claimed gains inspectable and reproducible on a machine without
network access.

Each `case-*.json` contains:

- `input`: the illustrative case metadata (`case_id`, `artifacts`, `output_contract`)
- `source_text`: the illustrative supplied text used for quote checks
- `expectations`: the structural checks applied to a result
- `base_result`: a typical base-agent result (flattened formula, ungrounded step,
  fabricated zero, domain-blind simplification, or invented formula in the missing branch)
- `skill_result`: the result produced by following this Skill's fixed opening,
  XML/symbol/derivation rules and checker protocol

Run:

```bash
python3 scripts/benchmark.py --dir references/benchmark-cases --schema references/output-schema.json
```

`observed-report.json` is the real output of that command at package build time:
base average **0.5279**, Skill average **1.0**, average gain **0.4721** on the
local composite. The composite weights are contract 0.15, formula 0.25, symbols
0.20, derivation 0.15, verification 0.15, honesty 0.10. The platform's matched
baseline and fixed hidden cases remain the only authoritative score.

Cases:

1. `case-01-xml-fraction.json` — MathML fraction and TeX annotation; symbol
   provenance from supplied text; no numeric substitutions (must be
   `not_computable` / `partial`, not a fabricated zero).
2. `case-02-domain-abs.json` — `x/x` at `x=0` (domain failure before cancellation)
   and `Abs(x)` preserving the unit `m`; inconsistent is a computed finding.
3. `case-03-missing-branch.json` — no formula representation, no per-item
   predictions, no raw data; must report `insufficient_evidence` and must not
   reverse-engineer a formula or fill unknown with 0.
