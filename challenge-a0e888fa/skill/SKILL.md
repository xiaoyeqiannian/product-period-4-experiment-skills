---
name: research-data-cleaning
version: 2.2.0
description: Rule-driven, evidence-first cleaning of scientific tables and reports. Reads the runtime case, data dictionary, per-metric units/QC rules and explicit cleaning work order, repairs storage/encoding faults without silent loss, and delivers a cleaned table, row/field audit trail, rules, quality report and contract-complete result.json with an independent self-check.
---

# Research Data Cleaning and Processing

Use this skill when a case asks to clean, reconcile, validate or report scientific data. Work only from the actual files and task instructions supplied at runtime (`/input`). Never infer an answer from a filename, dataset label, topic or this document. Never submit a precomputed answer. No imputation, no guessed population statistics, no silent deletion or overwriting.

The bundled toolkit is pure Python standard library (optional `openpyxl`/`xlrd`/`yaml` if present). It is deterministic and safe to re-run.

## 1. Runtime contract and budget order

Inputs: `/input/case.json`, `/input/task.md`, plus dictionaries/work orders/materials under `/input`.
Outputs: `/app/output/`; work area `/app/work/`. The evaluator runs each case with a 64-request / 900-second budget. Order work so a valid `result.json` exists early, then deepen evidence:

1. **Inventory** `/input` (case, task, dictionary, work order, every material). Snapshot raw bytes and hashes into `/app/work/raw_snapshot/` and `/app/work/evidence/input_manifest.json`. Never modify `/input`.
2. **Contract first**: read `case_id` and every `output_contract` field with its declared type. Immediately write a skeleton `/app/output/result.json` containing `case_id`, `status`, `sources`, `uncertainty`, `change_log` and every contract key (correct JSON types, no `NaN`/`Infinity`, never `EXAMPLE-*` or `runtime-assigned`).
3. **Rules before mutation**: read the data dictionary, per-metric unit/QC rules and the explicit work order. Build a field rule table (schema in `references/rules_template.json`): source column, semantic, type, source/target unit, dimension, missing tokens/categories, QC bounds, rounding, date system, key/canonicalization, and the evidence quote for each rule. Explicit work order > dictionary > documented conventions. Absent or conflicting rule → mark unresolved, do not guess.
4. **Run the toolkit** (see §2). Inspect `/app/work/rules/plan.json` and the printed `unresolved` list; correct/extend rules or write a small case-specific script on top of `scripts/clean_lib.py` when the work order is not machine-readable.
5. **Deliver outputs** under `/app/output/`: `result.json`, cleaned table, `audit_rows.csv`, `rules_applied.json`, `quality_report.md`, `input_manifest.json`, `run_log.json`, plus any files/formats the task or `output_contract` explicitly requests.
6. **Self-check** with `scripts/verify_outputs.py`; fix every error and re-run. If a required value cannot be derived without inventing data, keep the raw value, set the cleaned value to null/empty with a reason, record it in `uncertainty`, and use `status: "partial"` (or `"failed"` if no usable output exists). Never mark `success` while unresolved required fields remain.

## 2. Toolkit commands

Locate the installed skill directory (typically `/skills/weekly-skill`; fall back to the directory containing this `SKILL.md`):

```bash
SKILL_DIR=/skills/weekly-skill
python3 "$SKILL_DIR/scripts/run_cleaning.py" --input /input --work /app/work --output /app/output
python3 "$SKILL_DIR/scripts/verify_outputs.py" --input /input --output /app/output --work /app/work
```

`run_cleaning.py` automatically decodes BOM/UTF-16/legacy files (including GBK/Big5 mojibake repair), sniffs delimiters, preserves source line/sheet numbers, trims headers and aligns them to dictionary names (parsing units written as `name (unit)`), detects single- or multi-cell caption/preamble rows and re-aligns the header to dictionary keys, ignores stray trailing empty cells without inventing a phantom column, renames duplicate columns without dropping values, parses numbers with `Decimal`, converts units with explicit factors/dimensions, applies QC bounds after conversion and before rounding, deduplicates only on an explicit key/precedence, and writes the artifacts above. Its natural-language rule extraction is best-effort (handles English/Chinese clauses split by `.`/`;`/`；`/`。`, missing-token lists, unit conversions, ranges such as `0 to 5000 ug/L` or `0 至 5000 μg/L`, and common contract synonyms); structured rule files under `/input` (e.g. `workorder.json`, `qc_rules.json`, `units.json`, or field-keyed maps with `unit`/`min`/`max`/`missing_tokens`) are also merged, and dictionary aliases (`aliases`, `name_en`, `label`, `code`, ...) map headers and metric names across languages. Always inspect `/app/work/rules/plan.json`. If a rule was missed or misread, write `/app/work/plan.json` (same shape) and re-run with `--plan /app/work/plan.json`, or write a case-specific script that imports `scripts/clean_lib.py`.

Useful primitives in `scripts/clean_lib.py`: `decode_bytes`, `sniff_delimiter`, `read_table`, `classify_token`, `parse_decimal`, `convert_unit`, `excel_serial_to_datetime`, `parse_datetime`, `canonicalize_key_value`, `row_key`, `decimal_mean`, `decimal_sd`, `decimal_quantile`, `round_decimal`, `write_csv_strict`, `strict_json_loads`, `manifest_files`.

## 3. Decision rules by cleaning class

### 3.1 Storage, encoding and schema faults
- Decode strictly in a recorded chain (`utf-8-sig`, `utf-16`/`utf-16-le`/`utf-16-be`, `utf-8`, `gb18030`, `big5`, `cp1252`/`latin-1` with only unambiguous mojibake repair). Never use `errors="ignore"`. Record encoding, BOM, repair and warnings.
- Detect delimiter by parsed-width consistency among comma/tab/semicolon/pipe; do not split on naive character counts because quoted fields may contain delimiters and newlines. Preserve source row/line numbers (`csv.reader.line_num`) and sheet names.
- Duplicate headers are renamed deterministically (`col`, `col__2`) with a recorded mapping; never let a reader keep only the last duplicate column. Width-mismatched rows are padded/flagged and overflow values preserved, not dropped. Unterminated quotes/truncated files raise a visible error and produce a partial report rather than silent truncation.
- XLSX/XLS: honor workbook date system (`1900` vs `1904`); preserve long integer/sample IDs as text (never float) including leading zeros. Multiple sheets keep sheet provenance; same row number on different sheets is not the same record.

### 3.2 Missingness and censored values
- Classify per field using the dictionary/work order: empty/whitespace, declared missing code (e.g. `-999`, `NA`), not detected (`ND`), below detection limit (`<LOD`), not applicable, and true numeric zero. `NA` may be a valid ID in an ID column and missing in a measurement column — decide per field.
- Identify missing tokens **before** unit conversion/scaling (a scaled code can collide with a legitimate value). Keep `raw_value` and `cleaned_value` separately.
- Do not mean-impute, forward-fill, replace with zero, or substitute `LOD/2` unless the work order explicitly authorizes the method and states the formula. Retain the row; set the cleaned measurement to empty/null and record category + reason + row ID. Report counts and denominators for every category and for both pre-dedup and post-dedup stages.
- Empty source, all-missing column and legitimate zero-row output are distinct statuses: explain which occurred instead of returning a bare zero-row success.

### 3.3 Numbers, formats, units and dates
- Use `Decimal`; parse scientific notation, Unicode minus, decimal comma vs thousands separators per field/work-order format. Reject ambiguous strings rather than guessing; record the raw string. Never emit non-finite JSON values.
- Convert units only with an explicit dimension and factor; record `unit_raw`, `unit_clean`, factor/formula and rule ID. Unknown, conflicting or conditionally-defined units (`ppm` without matrix) stay unconverted and unresolved. Temperature is special: absolute conversion (`°C→K` add 273.15, `°F` affine) differs from temperature difference (`Δ°C = ΔK`, `Δ°F × 5/9`); use the field's quantity type.
- Evaluate hard QC/physical bounds **after** conversion and **before** rounding, with explicit inclusive/exclusive semantics and exact precision. Invalid values are retained as raw + audit reason, cleaned measurement null/blank unless the work order explicitly says to drop the row or keep it flagged. Valid extremes are not outliers.
- Dates retain raw text + timezone/format metadata. Convert Excel serials only when the column is declared a date, using the workbook's date system (1900 leap-year bug vs 1904). Dedup by absolute instant, not local wall time; DST fold ambiguity or timezone conflicts keep both records for review.

### 3.4 Duplicates, keys and joins
- Use the stated primary/composite key; apply canonicalization per field only as authorized (trim, collapse whitespace, case-fold, NFC/NFKC). Do not over-fold distinct samples (e.g. superscripts, case-sensitive codes) unless the work order says so.
- Empty key components never match another empty key. Report canonical key, duplicate group, all source row IDs and the survivor rule.
- Choose a survivor only with an explicit precedence (latest absolute timestamp, higher version, QC-passing row, source priority). On ties with no tie-break, keep all tied rows flagged for review instead of silently discarding. Record removed rows in the audit table.
- Cross-table reconciliation/joins: only dictionary-approved keys, report unmatched rows, many-to-many expansion and sheet provenance; never silently multiply rows or drop unmatched records.

### 3.5 Statistics, outliers and report consistency
- Distinguish invalid (hard constraint/parse failure) from distribution extremes. Do not remove, cap or winsorize unless the work order authorizes it with method and parameters. If a distribution diagnostic is authorized, state method (e.g. IQR with named quantile method, z-score), parameters, affected row IDs, and retain raw values.
- Use the requested statistical definitions: sample (`n-1`) vs population (`n`) SD, named quantile method (linear/lower/higher/nearest/midpoint/inclusive/exclusive), equal-weight sample means after technical-replicate aggregation, paired records kept by sample identity (never drop the two columns independently), missing group keys kept distinct from literal labels such as `unknown`, and QC-failed/censored records included or excluded exactly as the work order states. State denominators.
- Round only at the specified stage and with the specified mode (`half_up`/`half_even` etc.); keep unrounded values in the audit trail.
- Generate the quality report and every contract number from the final tables/audit records, not hand-written prose: field-level issue list (missing counts/rates, invalid counts, QC failures, conversions, duplicates), actions and affected row IDs, rule IDs, uncertainty, and a reconciliation section recomputing totals from output files. `verify_outputs.py` fails on mismatches, missing artifacts, unknown rule references, truncated/ragged CSV, duplicate headers or non-finite JSON.

## 4. Output layout

Under `/app/output/`:

| File | Content |
|---|---|
| `result.json` | `case_id`, `status` (`success`/`partial`/`failed`), all `output_contract` fields with exact names/types, `sources`, `uncertainty`, `change_log`, plus output paths/summary |
| `cleaned_table.csv` | Cleaned values in original columns, one row per retained source record (UTF-8, unique header) |
| `cleaned_table_with_flags.csv` | Same rows plus `_source_row`, `_row_status`, `_flags`, `_duplicate_group`, `_duplicate_role` |
| `audit_rows.csv` | Row/field-level audit: `source_file, source_sheet, source_row, source_column, raw_value, cleaned_value, rule_id, action, reason` (+ conversion/rounding details) |
| `rules_applied.json` | Field rules, row rules, global tokens, conversion/QC/duplicate/rounding rules, evidence, unresolved items |
| `quality_report.md` | Input storage findings, field rules, field-level issues, duplicates, audit summary, reconciliation, uncertainty, reproduction command |
| `input_manifest.json` | SHA-256/size of input files and outputs, encodings/delimiters, case/task metadata |
| `run_log.json` | Command, runtime, table metadata, status, unresolved list |
| `self_check.json` | Written by `verify_outputs.py` (`ok`, `errors`, `warnings`, `checks`, recomputed counts) |

If the task/work order names specific output files or formats (e.g. a particular CSV name, JSON fields, figure or editable artifact), create those exact names too. Only create real PNG/PDF/office previews when requested.

## 5. Failure handling and edge cases

- Missing/unreadable `case.json`, task, dictionary or material: still write a `result.json` with `status: "partial"`/`"failed"`, explicit `uncertainty` and whatever evidence was collected; never fabricate content.
- Corrupt encoding, truncated quotes, unknown unit, missing dictionary, conflicting rules, permission errors: isolate the affected field/row, preserve raw values, record the error and recovery step in `uncertainty` and the report.
- Empty source vs all values invalid vs legitimate zero-row output: report which one happened; keep status honest.
- Re-run determinism: running the toolkit twice on the same inputs must produce identical cleaned/audit tables; no randomness unless the work order explicitly requires it (then record the seed).
- Never write credentials/API keys into any output. Never overwrite the raw snapshot.

## 6. Minimal example (illustrative only — not an official case answer)

Example input `/input/data.csv` (semicolon-delimited UTF-8 with BOM, one duplicate ID, `-999` missing, `ng/mL` to `mg/L`, QC `[0, 10] mg/L`):

```text
sample_id;value
S1;500
S2;-999
S1;400
S3;12000
```

Illustrative invocation:

```bash
python3 /skills/weekly-skill/scripts/run_cleaning.py --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/verify_outputs.py --input /input --output /app/output
```

Illustrative output (schema only; values depend on the actual work order): `cleaned_table.csv` keeps one `S1` row, converts `500 ng/mL → 0.5 mg/L`, leaves `S2` missing and `S3` invalid-QC (`12 mg/L > 10`) with raw values in `audit_rows.csv`, and `result.json` reports counts recomputed from those files. This example is marked illustrative and must not be reused as an answer.

## 7. References

- `references/rules_template.json` — full field/duplicate/join/statistics rule schema.
- `references/cleaning-playbook.md` — fault-by-fault recipes and edge-case checklist.
- `references/example_minimal.md` — worked minimal example with expected artifacts.
- `scripts/clean_lib.py`, `scripts/run_cleaning.py`, `scripts/verify_outputs.py`, `scripts/self_check.py`, `scripts/audit_manifest.py`.
