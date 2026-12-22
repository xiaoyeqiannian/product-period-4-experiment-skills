# Synthetic review benchmark (local pilot, not hidden cases)

This directory is a small, reproducible benchmark for the Skill. It exists so a
third party can compare a plain Agent result with a result produced after
loading this Skill on the same manuscript, using one deterministic rubric.

**Important provenance.** Every file under `input/` is an authored synthetic
manuscript made for method development. They are **not** the platform's fixed
hidden cases, and `rubric.json` is our own authored finding/keyword rubric, not
official answers or whiteboards. The platform still runs its own cases and
generates its own comparison; nothing here is submitted as a formal case result.

## Contents

- `input/R-01`, `input/R-02`, `input/R-03` — three synthetic manuscripts with
  case files, task files, and supplied/absent sources. R-01 and R-03 use a
  restricted five-field contract; R-02 uses an open contract with optional
  matrix/bookkeeping fields.
- `rubric.json` — authored expected findings, weights, keyword groups, and
  trap labels for the three synthetic cases.
- `judge.py` — deterministic evidence-bound grader: a finding only earns credit
  when its type, severity, location, verbatim excerpt, evidence, and revision
  satisfy the rubric; trap hits and unsupported confirmations reduce
  correctness.
- `score_review.py` — CLI that scores one result and optionally compares it
  with a baseline result.

## Run

```bash
# Score a loaded-Skill result and print the delta versus a plain baseline
python3 benchmark/score_review.py /app/output/result.json --case R-01 \
  --compare /path/to/plain-result.json

# Machine-readable output for all three cases
for c in R-01 R-02 R-03; do
  python3 benchmark/score_review.py results/loaded/$c/result.json --case "$c" --json
done
```

To reproduce a two-condition comparison from scratch, run two Agents on the
same `input/<case>/` directory with the same task and budget: one without the
Skill (plain), one after loading `SKILL.md` (loaded), save each `result.json`,
and call `score_review.py` with `--compare`.

The rubric is deliberately synthetic and small; it demonstrates the Skill's
verifiability and gain-measurement method, not the official score.
