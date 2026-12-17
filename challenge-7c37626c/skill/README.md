# formula-parse-math-verify (v3.0.0)

A reusable Skill for scientific reading: turn supplied paper formulas into
structure-preserving LaTeX with source locators, separate source-reported facts
from inferences, and verify substitutable formulas with domain and unit checks.

The entry point is [`SKILL.md`](SKILL.md). This README covers installation,
layout, dependencies, method, limits and maintenance.

## What it does

- **Recognize**: MathML/XML → LaTeX by tree structure (`mfrac`, scripts, roots,
  matrices, fences, `semantics`, phantom/invisible operators), with `source_id`,
  `xml_path`, display number and annotation-conflict reporting.
- **Explain**: symbol ledger with role, definition, unit, range, provenance and
  first-definition locator/verbatim quote.
- **Derive**: replay only reported steps; missing transitions are explicit
  `insufficient_evidence` records; added steps are labelled `inferred_step`.
- **Check**: substitute supplied values with units, check domain before
  cancellation, propagate dimensions over the original expression tree, convert
  prefixed units to SI, evaluate at 80 digits, reject non-finite JSON, and report
  both canonical and expected-unit values.
- **Extend**: paired population/sample covariance (`stats`) and matrix inverse
  order `(AB)^-1 = B^-1 A^-1` (`matrix`).
- **Close the loop**: `validate_result.py` checks the contract, schema, status
  consistency, locators, and "never fill unknown with 0"; `benchmark.py` replays
  three labelled synthetic base-vs-Skill cases.

## Install / use

Requirements: Python 3.9+, `mpmath` (bundled with `sympy`); `sympy` is required
only for `matrix`; `jsonschema` is optional for schema validation. No network is
used by the Skill. In the evaluator the Skill is installed at
`/skills/weekly-skill` and run on `/input/case.json` + `/input/task.md`.

From the Skill directory (or with `SKILL_DIR` set to it):

```bash
# 1. Read /input/case.json and write the contract-complete skeleton to
#    /app/output/result.json first (see SKILL.md Steps 1-2).

# 2. Convert supplied XML/MathML and cross-check derived formula subsets
python3 scripts/formula_tool.py mathml /input/artifacts/source-formulas.xml \
  --out /app/work/source-latex.json
python3 scripts/formula_tool.py crosscheck \
  --publisher /input/artifacts/publisher-source.xml \
  --formulas /input/artifacts/source-formulas.xml \
  --out /app/work/crosscheck.json

# 3. Check a substitutable expression (request JSON on stdin or --input)
python3 scripts/formula_tool.py check --input examples/check-request.json \
  --out /app/work/check-demo-01.json

# 4. Paired variance/covariance and matrix inverse order
python3 scripts/formula_tool.py stats --input paired.json --out /app/work/stats.json
python3 scripts/formula_tool.py matrix --input matrices.json --out /app/work/matrix.json

# 5. Validate the final result against the schema and case contract
python3 scripts/validate_result.py --result /app/output/result.json \
  --schema references/output-schema.json --case /input/case.json

# 6. Optional local synthetic gain replay (NOT an official score)
python3 scripts/benchmark.py
```

## Package layout

| path | purpose |
|---|---|
| `SKILL.md` | agent-facing instructions: fixed opening, XML/symbol/derivation/verification rules, exception branches, field shapes |
| `scripts/formula_tool.py` | `mathml`, `crosscheck`, `check`, `stats`, `matrix` modes |
| `scripts/validate_result.py` | strict contract/schema/status/locator validator |
| `scripts/benchmark.py` | local synthetic base-vs-Skill replay |
| `references/output-schema.json` | JSON Schema for `result.json` (v3) |
| `references/example.md` | labelled synthetic end-to-end walkthrough with real tool output |
| `references/formula-checklist.md` | final human review checklist |
| `references/benchmark-cases/` | three synthetic cases + observed report |
| `examples/` | example MathML, check request, and real observed tool outputs |
| `SUBMISSION.md` | 好任务 / 好作品 / 好效果 summary for reviewers |
| `GITHUB_URL.txt` | public GitHub link for the submission |

## Method and key decisions

- **Structure first**: flattening MathML loses fractions, scripts, fences and
  annotation semantics; the converter walks the tree and records unknown tags.
- **Locator-first**: every formula/symbol/derivation claim points to an XML path/id
  or a supplied text locator; no locator means no claim.
- **Honest missing branch**: no formula representation + no raw data means
  `insufficient_evidence`; unknown is never `0`, and an absent formula is recorded
  as `formula_status: "absent"` rather than invented.
- **Domain before algebra**: `x/x` at `x=0` is undefined even though it simplifies
  to 1; the checker evaluates every subexpression before any cancellation.
- **Units are not decoration**: prefixed units convert to SI (`cm/s`, `ms`, `kPa`,
  `mrad`, `deg`); `m s` is a product while `ms` is a millisecond; `Abs` and
  `sqrt(x**2)` preserve dimension; a dimensioned exponent is inconsistent.
- **Symbol `E` is a symbol**: it is never auto-replaced by Euler's number; `pi` is
  the only implicit mathematical constant and its use is reported.
- **Finite JSON**: overflow or non-finite intermediates produce an error with
  `null`, never `Infinity`/`NaN`.
- **Covariance and matrix order**: paired repeated measurements are one joint
  sample (report ddof=0 and ddof=1); matrix inverse of a product reverses order.

## Limits

- Handles supplied MathML/XML and Python-style expressions; does not OCR images,
  parse arbitrary TeX macros or fetch external data.
- Symbol definitions/ranges are only as complete as the supplied text; unknown
  values stay `unknown` with the scope searched.
- `matrix` needs `sympy`; if unavailable, the Skill reports
  `insufficient_evidence` instead of guessing.
- The synthetic benchmark's numbers are local evidence only, not a platform score.

## Maintenance and provenance

- Version `3.0.0` builds on the v2.0.0 interface contract (`/skills/weekly-skill`,
  `/input/case.json`, `/app/output/result.json`) and adds the XML cross-check,
  domain/unit/covariance/matrix checks, strict validator and synthetic benchmark.
- No credentials, tokens, binaries or prepared formal case answers are stored.
- To change the contract, update `references/output-schema.json`, `SKILL.md` field
  shapes, `scripts/validate_result.py` and the three synthetic cases together, then
  rerun `scripts/benchmark.py` and `scripts/validate_result.py` on a fresh result.
