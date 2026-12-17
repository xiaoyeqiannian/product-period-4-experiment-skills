---
name: formula-parse-math-verify
version: 3.0.0
description: Parse scientific formula material supplied under /input (MathML, publisher XML, derived formula lists, plain-text equations, tables), transcribe it into structure-preserving LaTeX with source locators, cross-check derived formula subsets against publisher XML by source id, build a provenance-tagged symbol ledger with units and ranges, replay only the derivation the source reports, and verify substitutable formulas numerically with domain, unit, magnitude, covariance and matrix-order checks. Writes a contract-complete /app/output/result.json before doing any work and rewrites it after every object, so a replay always ends with a structured, reviewable result.
---

# Formula parse, explain, verify

Turns paper formulas into an auditable result: a transcription a reviewer can diff against the
source, a ledger separating what the source says from what you inferred, and a recomputation
that keeps its domain and units. `/input` is read-only; `/app/output/result.json` is the
deliverable. The helper scripts never guess missing values, units or derivations.

## Hard rules

1. Only material supplied under `/input`. No network, no outside constants, no remembered values.
   `pi` is the only implicit mathematical constant and its use is reported.
2. `result.json` always carries `case_id` plus **every** field in the case's `output_contract`;
   it exists from step 2 on and is rewritten after each object. A run that leaves no structured
   result scores zero.
3. Every judgement carries a `source_locator`: XML node id / `xml_path`, equation id (`eq-1`),
   paragraph id, or page/section. No locator, no claim.
4. Never invent, never fill a gap with `0`, never present an inferred step as the authors'.
5. Missing unit is **unknown**, not dimensionless; a bare number literal in an expression is
   dimensionless. A symbol named `E` is not Euler's number unless the supply says so.
6. Write only under `/app/output` and `/app/work`; copy `case_id` byte-for-byte.
7. Never submit prepared answers or formal case outputs. The three fixed cases are run live.

## Fixed opening — do this before reading any artifact

**Step 1 — read the contract.** Read `/input/case.json` and `/input/task.md`. Copy `case_id`
exactly. The contract fields are: the strings of `output_contract` when it is an array; its keys
plus every string inside `required`/`fields` when it is an object. An unfamiliar contract field
gets an honest structured value, never omission.

**Step 2 — write the skeleton now.** Write `/app/output/result.json` with `case_id`, `status:
"partial"`, and **all** contract fields as empty-but-valid shells (`[]`, `{}`, `"unknown"`).
Keep this file parseable JSON at every point in the run.

**Step 3 — fill one object at a time.** For each requested object (equation, symbol, derivation
step, numeric claim): read its artifact, add the record, rewrite `result.json`. Never batch.

If step 1 fails, still write a parseable result with the recoverable `case_id`,
`status: "input_error"`, and the exact error in the contract's reason/coverage field.

## Procedure

**Step 4 — inventory the supply.** List `/input` (`artifacts/`, `documents/`, others). For each
requested object record `present | absent | unreadable | ambiguous` with the artifact and locator
checked. Absent and unreadable objects stay in the ledger; nothing is skipped silently.

**Step 5 — transcribe formulas (`formulas[]`).** Convert by tree structure, never by flattening
text: `mfrac`→`\frac`, `msub`/`msup`/`msubsup`→`_`/`^`/both, `msqrt`/`mroot`→`\sqrt`,
`munderover`→limits, `mtable`→matrix, `mfenced`→`\left…\right`. Preserve bracket hierarchy,
stacked scripts, equation numbers; keep Greek letters as LaTeX commands (`\varepsilon`,
`\lambda`) and keep units attached to values, never absorbed into a number. Each record needs
`formula_id` (the source id when the artifact carries one), `latex`, `source_locator`,
`formula_status`, `notes`.

- Helper (when python3 exists):
  `python3 scripts/formula_tool.py mathml /input/artifacts/source-formulas.xml --out /app/work/source-latex.json`
  Fall back to `publisher-source.xml`, or to a hand conversion. The helper names unsupported
  elements instead of dropping them: inspect those nodes in the XML and convert them by hand. If
  python3 or the script fails, transcribe by hand and record the failure in the result.

**Step 6 — symbol ledger (`symbols[]`).** One record per distinct symbol: `symbol`, `latex`,
`role` (`variable|parameter|operator|index|constant`), `definition`, `unit`, `domain_or_range`,
`first_definition {locator, quote}`, `provenance`. Provenance separates sources of meaning:
`original_definition` (the supply states it), `contextual_inference` (unambiguous from supplied
notation/conditions), `common_knowledge` (standard, labelled), `unknown` (not supplied). `quote`
must be a verbatim contiguous substring of the supplied text (whitespace-normalized); when
nothing is supplied write `"unknown"` — never a paraphrase dressed as a quote.

**Step 7 — derivation (`derivation[]`).** Only steps the supply reports, in order: `step_id`,
`from_latex`, `to_latex`, `operation`, `assumptions`, `approximations`, `boundary_conditions`,
`basis` (`reported_step` or `inferred_step`), `derivation_status` (`reported|inferred|
insufficient_evidence`), `dependencies`, `source_locator`. A transition the source does not
print gets an explicit record in `derivation[]` with `basis: "inferred_step"`,
`derivation_status: "insufficient_evidence"`, `operation: "not_reported"`, and the missing
representation named; do not hide that fact only in a sibling field. An `inferred_step` you add
is labelled and is not the authors' derivation. `reported_step` requires a real locator.

**Step 8 — numeric verification (`verification[]`).** Only when values and units are supplied:
`expression`, `substitutions[{symbol, value, unit, source}]`, `unit_check {expected, computed,
consistent}`, `intermediates`, `result {value, unit}`, `validity_range`, `verification_status`,
`checker_output`. Use the checker when python3 exists:

  `python3 scripts/formula_tool.py check --input <request.json> --out /app/work/check-<id>.json`

Its request takes `expression`, `substitutions`, `expected_unit`, optional `expected_value`,
`intermediates`, optional `tolerance`. Carry its `status`, `numeric_value`, `computed_unit`,
`dimension_consistent`, `value_in_expected_unit`, `domain_issues`, `dimension_issues`,
`intermediates` and `warnings` into the record. Missing value or unit → `not_computable`, never
`0`. Sign, unit or order-of-magnitude surprises stay visible in the record's notes /
`uncertainty` instead of being quietly adjusted; a check you could not run is
`insufficient_evidence`, not a pass.

**Step 9 — close the result.** Fill `coverage` (`artifacts_read`, `present`, `absent`,
`unreadable`, `ambiguous`, `reason`), `uncertainty[]` (each open ambiguity with the scope
searched) and `change_records[]` (`at`, `change`). `status` is the weakest unresolved object:
any unreadable required object or unsupported recomputation → `partial`; a case that supplies no
formula representation and no recomputable data → `insufficient_evidence` with a concrete reason
and the place a human can take over. Never claim `complete` while an object is absent, ambiguous
or unverified (`not_computable` / `insufficient_evidence`). An `inconsistent` verification that
was actually computed is a finding, not an unverified object.

**Step 10 — final self-check.** Run:

  `python3 scripts/validate_result.py --result /app/output/result.json --schema references/output-schema.json --case /input/case.json`

It rejects non-finite JSON, missing contract fields, placeholder ids/locators, a `complete`
status over absent/ambiguous/unverified objects, fabricated `0` in a `not_computable` result,
unlocatable `reported_step` records, and schema violations. Repair, re-run, then stop. Also check
by eye: `case_id` matches byte-for-byte; each formula symbol appears once in `symbols[]`; each
quote is a real substring; each verification has a unit check or an explicit
`insufficient_evidence`.

## XML / MathML branch (cases with `publisher-source.xml` or `source-formulas.xml`)

When `/input/artifacts/` contains publisher XML or a derived formula subset:

1. Convert both files and keep every `source_id`, `xml_path` and display number:
   `python3 scripts/formula_tool.py mathml /input/artifacts/publisher-source.xml --out /app/work/publisher-latex.json`
   `python3 scripts/formula_tool.py mathml /input/artifacts/source-formulas.xml --out /app/work/source-latex.json`
2. Cross-check the derived subset against the publisher source by id:
   `python3 scripts/formula_tool.py crosscheck --publisher /input/artifacts/publisher-source.xml --formulas /input/artifacts/source-formulas.xml --out /app/work/crosscheck.json`
   Match by `source_id` / `math_id`, never by display number alone (duplicate numbers and
   repeated `rid`s occur). Report `missing_in_publisher`, `publisher_only_ids`,
   `mismatched` LaTeX and duplicate ids in `uncertainty` / `formula.notes`; do not silently drop
   a mismatch.
3. The derived list is a **subset**, not a linearized answer. Do not infer unlisted formulas or
   derivations. A formula container with multiple rows is one formula: group rows by owning
   `source_id`, do not count `<mtr>` rows as formulas.
4. `semantics`: the first child is the primary expression; `annotation` / `annotation-xml` are
   secondary. The tool preserves both and flags `annotation_conflict` when token sets differ
   (e.g. MathML `x^2` vs TeX annotation `2x`). Record the conflict, both strings, and a concrete
   counterexample (e.g. at `x=3`, `x^2=9` while `2x=6`) in `uncertainty` / `notes`; never
   silently pick one.
5. `mphantom` is invisible content: the tool records `phantom_present` and excludes it from the
   visible LaTeX. Invisible operators U+2061–U+2064 are recorded in `invisible_operator_codes`
   (U+2062 times, U+2063 separator, U+2064 invisible plus); do not drop a hidden minus or
   rewrite an operator. `mlabeledtr` labels are kept with the row.
6. If the XML has no formula node, record `formula_status: "absent"` with the inventory locator
   and report the branch honestly (see the missing-data row below).

## Symbol ledger pitfalls

- Typeface/unit collisions: `m` metre vs `m` mass; `E` energy vs Euler number; `e` elementary
  charge vs Euler number; `T` temperature vs period; `°C`/`℃` is a temperature point while `K`
  and `Δ°C` are differences. Record the interpretation actually supported by the supply and put
  ambiguity in `uncertainty`; do not convert a temperature difference as if it were a point.
- Unit attached to a number belongs to the unit field, not the value; `m s` (metre-second) is
  not `ms` (millisecond). Use the checker's unit parser or quote the unit verbatim.
- `log` is natural log unless the source states another base; the argument must be
  dimensionless and positive. `exp`, `sin`, `cos` also require dimensionless arguments; angle
  units `deg`, `°`, `rad`, `mrad` convert to radians before evaluation.
- Do not fill a missing unit with `1` or a missing range with `0`; write `"unknown"` and keep the
  provenance `unknown`.

## Verification protocol (domain, unit, magnitude, covariance, matrix order)

The checker propagates units over the original expression tree, evaluates every intermediate
with 80-digit precision, and checks domain **before** algebraic cancellation. Typical findings it
must keep visible:

- `x/x` at `x=0` is undefined even though it simplifies to 1; `1/x` at 0, `log(≤0)`, `sqrt(<0)`
  and negative base with an even-denominator fractional power are domain failures.
- `x**(1/3)` at `x=-8` is the real cube root `-2`; `real_root(x,3)` states that explicitly.
- `Abs(x)` and `sqrt(x**2)` keep the argument's dimension (`m`), so a target unit of `1` is
  inconsistent; `sqrt(x**2)` at `x=-3` is `3` with unit `m`.
- A dimensioned exponent (`x**p` with `p` in `s` or `ms`) is inconsistent even when the numeric
  value looks right; an exponent with an unknown/missing unit is `not_computable`.
- Prefixed units are converted to canonical SI: `1000 cm/s` is `10 m/s`, `kPa` is `1000 Pa`,
  `ms` is `10^-3 s`, `m s^-1` is `m/s` while `ms^-1` is `s^-1`. Report both the canonical value
  and `value_in_expected_unit` when the target unit has a scale (e.g. Pa vs kPa).
- `E` with no supplied value is missing, not `exp(1)`; missing values are `not_computable` with
  `missing_values`, never 0.
- Near-zero cancellation (`(exp(x)-1)/x`, `log(1+x)/x` at `x=±1e-18`) is evaluated at high
  precision; do not round the input to 0 first.
- Final and intermediate values must be finite IEEE-754 JSON numbers: overflow (e.g. `10**309`)
  is reported as an error with `value: null`, never `Infinity`/`NaN`.
- For paired lists, compute population (ddof=0) and sample (ddof=1) variance/covariance with
  `python3 scripts/formula_tool.py stats --input <paired.json> --out /app/work/stats.json`;
  repeated measurements are a paired joint sample, not independent samples. Record which ddof
  the source's formula uses.
- For matrices, `(AB)^-1 = B^-1 A^-1`; `A^-1 B^-1` is equal only when `A` and `B` commute. Use
  `python3 scripts/formula_tool.py matrix --input <matrix.json> --out /app/work/matrix.json`
  and record the commutativity witness; do not assume commutativity for elementwise or
  covariance matrices.

Map the checker's `status` to the verification record: `ok`→`consistent` (only if the unit and
expected-value checks pass), `inconsistent`→`inconsistent`, `not_computable`→`not_computable`,
`error`→`insufficient_evidence` or `inconsistent` with the exact error; never turn an error into
a pass. A check whose unit is unknown is not a pass.

## Self-check and gain evidence

- `references/formula-checklist.md` is the short review list; `references/example.md` is a
  labelled synthetic end-to-end walkthrough with real tool output.
- `python3 scripts/benchmark.py --dir references/benchmark-cases --schema references/output-schema.json`
  replays three **synthetic** base-vs-Skill cases (XML fraction/provenance/no-values, domain +
  `Abs` unit, missing-formula branch) with fixed pre-written result objects. It reports the
  metric breakdown and average gain; it is local evidence of the workflow's value, not an
  official platform score. Never quote it as a platform result.

## Exception branches (choose one, write it down)

| situation | status | what to write |
|---|---|---|
| no formula representation supplied | `insufficient_evidence` | formula record with `formula_status: absent`, artifacts searched, and that no derivation may be inferred |
| formula truncated / artifact unreadable / image blurry | `partial` | `formula_status: unreadable`, exact locator, human-takeover point |
| no recomputable values or units | `partial` | `verification_status: not_computable` + `missing_values`, never a zero |
| symbol defined nowhere in the supply | `partial` | `provenance: unknown`, scope searched, no invented definition |
| case file unparseable | `input_error` | recoverable `case_id`, exact error in the reason field |
| asked to reverse-engineer an omitted equation | `insufficient_evidence` | name the missing representation; do not reconstruct it |
| annotation/TeX conflict or duplicate id | `partial` | keep both strings/ids, flag the conflict, add a counterexample or locator |
| unit unknown / exponent dimensioned / domain failure | `partial` (or `complete` if all objects were actually verified) | `inconsistent` or `not_computable` verification with the exact issue; never a pass |

## Field shapes

Keep these names; when `output_contract` names a field outside this list, add it with the honest
structured value `/input/task.md` describes.

- `case_id` (string, exact), `status` (`complete|partial|insufficient_evidence|input_error`)
- `formulas[]`: `formula_id, source_id, latex, source_locator, xml_path, display_number, formula_status, annotation_conflict, phantom_present, invisible_operator_codes, notes`
- `symbols[]`: `symbol, latex, role, definition, unit, domain_or_range, first_definition{locator,quote}, provenance`
- `derivation[]`: `step_id, from_latex, to_latex, operation, assumptions, approximations, boundary_conditions, basis, derivation_status, dependencies, source_locator, notes`
- `verification[]`: `formula_id, verification_status, expression, substitutions[], unit_check, intermediates[], result{value,unit}, validity_range, checker_output, warnings, domain_issues, dimension_issues`
- `coverage{}`: `artifacts_read, present, absent, unreadable, ambiguous, reason`
- `uncertainty[]` (strings), `change_records[]` (`at`, `change`)
- `references/output-schema.json` carries this shape as JSON Schema; `validate_result.py` checks
  it when python3 plus jsonschema are available and records the outcome in `change_records`.

## Minimum call example

`references/example.md` is a self-contained, synthetic interface walkthrough: an illustrative
`case.json`, a MathML demo, the exact tool commands, the tool's real observed output for that
demo, and the resulting contract-complete `result.json`. Both calls were executed when this
resource was written:

```bash
python3 scripts/formula_tool.py mathml examples/example-mathml.xml --out /app/work/source-latex.json
python3 scripts/formula_tool.py check --input examples/check-request.json --out /app/work/check-demo-01.json
```

The demo is labelled illustrative throughout and is **not** an organizer case or a formal
result; a real run always reads `/input/case.json`, `/input/task.md` and the artifacts they list.

## Dependencies, limits and fallback

- Python 3.9+; `mpmath` (installed with `sympy`) for high-precision checking; `sympy` for the
  matrix mode; `jsonschema` optional for schema validation. No network, no shell outside
  `python3`.
- If `mpmath`/`sympy` is unavailable, report `insufficient_evidence` with the import error rather
  than inventing a number; hand conversion and explicit uncertainty are the fallback.
- The helper does not parse PDFs, OCR images, or arbitrary TeX macros; it handles supplied
  MathML/XML and Python-style expressions (`**`, `sqrt`, `Abs`, `log`, `real_root`, ...).
  Anything outside that gets a named limitation and a hand conversion, never silent flattening.
- Limits: 50 UTF-8 text files, 500 KB each, 2 MB total, no symlinks. The candidate keeps ≤25
  files and ships no binary or precomputed formal case answer.

## Why this works

Flattening MathML loses structure; defining symbols from memory loses the locator; retelling an
unprinted derivation loses provenance; checking a number without its domain and unit loses the
dimension; cancelling before substituting hides the hole at zero. The fixed opening removes the
dominant failure — a plausible run that never leaves a contract-complete file — and each
remaining field ties one claim to the page it came from. Gains over a plain agent are for the
platform's matched baseline to measure; the synthetic benchmark only makes this Skill's
workflow reproducible and inspectable.
