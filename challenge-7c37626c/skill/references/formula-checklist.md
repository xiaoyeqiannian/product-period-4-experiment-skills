# Formula parse / explain / verify checklist

Use this as the final human review before submitting `result.json`. It mirrors the
rules enforced by `scripts/validate_result.py`.

## 1. Contract and identifiers

- [ ] `/input/case.json` was read; `case_id` is copied byte-for-byte.
- [ ] Every `output_contract` field is present at top level (array strings, or object
      keys plus strings in `required` / `fields`). Unknown contract fields have an
      honest structured value.
- [ ] `status` is one of `complete | partial | insufficient_evidence | input_error`
      and matches the weakest unresolved object.
- [ ] `complete` is used only when no required object is absent, unreadable,
      ambiguous, `not_computable`, or `insufficient_evidence`.
- [ ] `change_records[]` has `at` and `change` entries showing the skeleton-first
      workflow and each material edit.

## 2. Artifacts and coverage

- [ ] `/input` was inventoried; `coverage.artifacts_read` lists what was actually read.
- [ ] `present`, `absent`, `unreadable`, `ambiguous` are concrete object names, not
      vague summaries.
- [ ] `coverage.reason` explains the status in one or two sentences.
- [ ] No artifact was silently skipped; unsupported XML tags were inspected by hand.

## 3. Formulas

- [ ] Each formula has `formula_id`, `latex`, `source_locator`, `formula_status`.
- [ ] `source_id` / `xml_path` are preserved from publisher XML and derived lists.
- [ ] `mfrac`, `msub`/`msup`/`msubsup`, `msqrt`/`mroot`, `munderover`, `mtable`,
      `mfenced` were converted by structure, not flattened to plain text.
- [ ] Greek letters and units are not absorbed into numbers or dropped.
- [ ] Duplicate source ids / display numbers are kept and flagged, not collapsed.
- [ ] `semantics` primary expression is separate from annotations; an annotation
      token mismatch is flagged with both strings and a counterexample.
- [ ] `mphantom` content is excluded from visible LaTeX and flagged; invisible
      operators U+2061–U+2064 are recorded, not dropped.
- [ ] A derived formula list is treated as a subset; no unlisted formula is invented.
- [ ] Formula rows are grouped by owning formula id, not counted as separate formulas.

## 4. Symbols

- [ ] One ledger record per distinct symbol: `symbol, role, definition, unit,
      domain_or_range, provenance, first_definition{locator, quote}`.
- [ ] `original_definition` has a real locator and a verbatim contiguous quote.
- [ ] `contextual_inference`, `common_knowledge` and `unknown` are labelled honestly.
- [ ] Missing unit/range is `"unknown"`, never `1`, `0` or a guess.
- [ ] Typeface/unit ambiguities (`m`, `E`, `e`, `T`, `°C` vs `K`, `m s` vs `ms`) are
      resolved only from supplied evidence; unresolved ones go to `uncertainty`.
- [ ] `log` is natural log unless the source states another base.

## 5. Derivation

- [ ] Only transitions the supply reports are `reported_step`; each has a real
      `source_locator`.
- [ ] Added steps are `inferred_step` with `derivation_status` `inferred`; they are
      not presented as the authors' steps.
- [ ] A missing derivation is an explicit `derivation[]` record with
      `derivation_status: insufficient_evidence`, not hidden in a sibling field.
- [ ] Assumptions, approximations, boundary conditions and dependencies are listed
      where the source states them.
- [ ] No step reconstructs an equation the source deliberately omits.

## 6. Verification

- [ ] Only supplied values/units are substituted; missing values stay
      `not_computable` with `missing_values`, never `0`.
- [ ] Domain is checked before cancellation (`x/x` at `x=0`, `log(≤0)`, `sqrt(<0)`,
      even-denominator powers of negative bases).
- [ ] Units propagate through the original expression tree; a dimensioned exponent
      is inconsistent; `Abs`/`sqrt(x**2)` keep their dimension.
- [ ] Prefixed units convert to SI (`cm`, `ms`, `kPa`, `mrad`, `deg`), and the result
      is reported both canonically and in the expected unit when the scales differ.
- [ ] `sin`/`cos`/`tan` arguments are dimensionless and angle units convert to radians.
- [ ] Near-zero cancellation is evaluated at high precision, not rounded to zero.
- [ ] Final and intermediate values are finite JSON numbers; overflow is `error` with
      `null`, never `Infinity`/`NaN`.
- [ ] `E` without a supplied value is missing, not Euler's number.
- [ ] Paired statistics report both ddof=0 and ddof=1 and say which one the source uses.
- [ ] Matrix inverse uses `(AB)^-1 = B^-1 A^-1`; commutativity is checked, not assumed.
- [ ] Checker `status` maps to `verification_status` without turning errors into passes.
- [ ] `checker_output` / `warnings` / `domain_issues` / `dimension_issues` keep the
      exact failure visible.

## 7. Self-check

- [ ] `python3 scripts/validate_result.py --result /app/output/result.json --schema references/output-schema.json --case /input/case.json` passes.
- [ ] `result.json` parses strictly (no NaN/Infinity) after the final rewrite.
- [ ] `python3 scripts/benchmark.py` was run locally (optional evidence; synthetic,
      not an official score).
- [ ] No credentials, tokens, prepared formal answers or binaries in the package.
