# Cleaning work-order playbook

Use this checklist to turn a prose work order + data dictionary into executable
rules. Every decision records the evidence quote and rule ID; when the source is
silent, mark the item unresolved instead of inventing a rule.

## 1. Intake checklist

1. Enumerate `/input`: `case.json`, `task.md`, dictionary/work order files and
   materials. Hash and snapshot bytes to `/app/work/raw_snapshot/`.
2. Parse `case.json` strictly (reject duplicate keys, preserve `case_id` and the
   `output_contract` types).
3. Identify each material's storage fault before interpreting content:
   - encode: UTF-8 BOM, UTF-16 LE/BE (BOM or NUL pattern), GB18030/Big5 legacy,
     latin-1/cp1252 mojibake (`Ã©` pattern); record detection and repair.
   - delimiter: comma/tab/semicolon/pipe; score by parsed width consistency, not
     by raw character count (quoted fields may contain separators or newlines).
   - schema: duplicate column names, multi-row/units header, ragged rows,
     truncated quote at EOF, multiple sheets, 1900 vs 1904 date system.
   - IDs: long integers or leading zeros are text, never float/scientific output.
4. Map dictionary field names to actual headers. Record every rename/mapping.

## 2. Missing and censored values

| Token/category | Action | Notes |
|---|---|---|
| empty / whitespace | missing | Record whether empty or whitespace-only. |
| declared code (`-999`, `NA`, `N/A`, `null`) | missing | Only if dictionary/work order says so; `NA` may be a valid ID. |
| `ND` / not detected | censored | Do not convert to 0 unless work order says so. |
| `<LOD`, `<LOQ`, `BDL` | below detection limit | Do not substitute `LOD/2` unless formula is explicitly authorized. |
| not applicable | structural missing | Keep distinct from unmeasured. |
| `0` / `0.0` | true zero | Keep numeric zero unless the field declares zero as a missing code. |

Rules:
- Classify missing **before** scaling/unit conversion.
- Keep `raw_value`; cleaned measurement is null/empty with an audit reason.
- Report counts and rates per field, plus denominators at raw, deduplicated and
  valid stages. Never impute or forward-fill without an explicit work order.
- Empty input, all-invalid column and legitimate zero-row output are different
  statuses; explain which occurred in `result.json` and the report.

## 3. Numeric formats

- Parse with `Decimal`; accept scientific notation; normalize Unicode minus.
- Work order/dictionary locale wins: `1.234,5` is `1234.5` in decimal-comma
  fields, `1,234.5` in dot fields. Ambiguous `1,234` is flagged, not guessed.
- Reject `NaN`/`Infinity`/non-finite values in cleaned output and JSON; record
  them as invalid/unresolved.
- Keep full precision internally; round only at the requested stage and mode
  (`half_up`, `half_even`, `half_down`, ...), retaining unrounded values in audit.

## 4. Units and dimensions

- Convert only when both units are known and in the same dimension. Record
  source unit, target unit, factor/formula and rule ID.
- Mass concentration base table: `g/L` = 1, `mg/L` = 1e-3, `ug/L` = 1e-6,
  `ng/L` = 1e-9, `mg/mL` = 1, `ug/mL` = 1e-3, `ng/mL` = 1e-6,
  `mg/dL` = 1e-2, `g/dL` = 10. Molar concentration: `mol/L` = 1, `mM` = 1e-3,
  `uM` = 1e-6, `nM` = 1e-9. Mass↔molar requires molecular weight; never assume.
- `ppm`/`ppb` are matrix-dependent (mass fraction vs mg/L in water). Leave
  unresolved unless the work order defines the matrix and conversion.
- Temperature: absolute (`°C→K` add 273.15; `°F` affine) vs difference
  (`Δ°C = ΔK`; `Δ°F × 5/9`). Use the field's `quantity` (`absolute`/`delta`).
- QC bounds are checked **after conversion and before rounding**, with inclusive
  or open bounds exactly as written. Invalid values stay in row/audit; cleaned
  measurement null unless "drop row" is explicitly authorized.

## 5. Dates and times

- Use workbook `date1904`/`datemode`; 1900 system includes the fictitious
  1900-02-29 serial 60. Convert only columns declared as dates.
- Parse ISO-8601 with offsets; for ambiguous `DD/MM` vs `MM/DD` require an
  explicit format. Preserve raw date text and timezone metadata.
- Dedup timestamps by absolute instant (offset-aware). Naive vs aware or DST
  fold ambiguity → keep both rows, flag for review.

## 6. Duplicates, keys, versions and joins

- Key = explicit primary or composite key. Canonicalization per field only as
  authorized (`trim`, `trim+collapse_ws`, `trim+casefold`, `nfc`/`nfkc`).
- Do not blanket case-fold names/superscripts (e.g. `CO2` vs `CO₂`, `Hg` vs `HG`).
- Empty key components never match; report count of unmatched/empty-key rows.
- Precedence survivor only with explicit rule: latest absolute timestamp,
  highest version, QC-passing, source priority. Ties with no rule → keep both
  flagged (`duplicate_tie_unresolved`), list in report uncertainty.
- Joins: dictionary-approved keys only; report unmatched rows on both sides,
  many-to-many multiplication and sheet provenance. Never silently drop
  unmatched records.

## 7. Statistics and QC diagnostics

- Hard QC bounds/type failures ≠ distribution outliers. Do not remove, cap or
  winsorize valid extremes unless the work order explicitly authorizes it.
- If a diagnostic is authorized, name method and parameters (IQR quantile
  method, z-score threshold, sample vs population SD), list affected row IDs,
  retain raw values, and keep excluded-from-stats records visible.
- Statistical definitions: sample (`n-1`) vs population (`n`) SD; quantile
  method (`linear`, `lower`, `higher`, `nearest`, `midpoint`, `inclusive`,
  `exclusive`); technical replicates aggregated equal-weight per sample before
  group stats; paired measurements keep sample identity and are not dropped
  column-wise; missing group key ≠ literal `unknown`; state denominators.
- Round only at the end, with the stated rounding mode.

## 8. Output contract and reporting

- Write `result.json` early and after final verification. Every
  `output_contract` key must exist with the declared JSON type; no `NaN`/`Inf`;
  no duplicate keys. `case_id` matches runtime case.
- `status`: `success` only when artifacts reconcile and no required field is
  unresolved; `partial` when outputs exist with unresolved items; `failed` when
  no usable output could be produced.
- Report is recomputed from final files/audit: input storage findings, field
  rules, field-level issue list, duplicate groups, audit action counts,
  reconciliation totals, uncertainty, reproduction command.
- Run `verify_outputs.py`; fail on CSV truncation/ragged rows/duplicate header,
  missing contract field/type mismatch, unknown rule ids, audit gaps, non-finite
  JSON, manifest hash drift or report count mismatch.

## 9. Common trap list

- Using `pandas.read_csv` without encoding/delimiter/dtype control: BOM in first
  header, mangled IDs, silent duplicate-column rename, dropped quoted commas.
- Treating `-999` as a valid number, or `NA` as missing in an ID column.
- Using float for long sample IDs/leading zeros; emitting `NaN` into JSON.
- Converting units before checking missing codes, or checking QC before unit
  conversion, or rounding before QC bounds.
- Applying `drop_duplicates()` with a blanket case-fold/empty-key match.
- Dropping invalid/duplicate rows from the audit instead of recording them.
- Reporting a hand-computed mean while the cleaned table/audit says otherwise.
- Guessing hidden rubric numbers or copying a previous case answer.
