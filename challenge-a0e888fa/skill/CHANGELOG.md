# Changelog

## 2.2.0

- Discover and merge external structured rule files under `/input` (`workorder.json`, `qc_rules.json`, `units.json`, field-keyed unit/QC maps, YAML/JSON wrappers) into the same plan as `case.json` rules; scalar `min`/`max` dictionary rules are now honored.
- Dictionary alias support (`aliases`, `alias`, `name_en`, `label`, `code`, `variable`, ...) for header alignment, workorder field references, QC/unit/conversion matching, and metric names (both `<field>_mean` and `mean_<field>`/`<field>_avg` styles).
- Reject CJK mojibake repairs that would turn legitimate short Chinese text into non-CJK or rare-CJK characters (guards accidental GBK-byte UTF-8 collisions).
- Added probe K covering external rule files + alias dictionary + reverse metric names; all 7 original fixtures and 10 boundary probes pass `verify_outputs.py`.

## 2.1.0

- Header handling: trim whitespace, parse units from `name (unit)`/`name [unit]` headers, align headers to data-dictionary canonical names, and detect/re-align single- or multi-cell caption rows (including XLSX/XLS and dictionary-guided re-alignment).
- Row width: ignore stray trailing empty overflow cells instead of creating a phantom column and cascading width mismatches.
- Encoding: repair UTF-8 mis-decoded as GBK/Big5 and GBK/Big5 mis-decoded as latin-1/cp1252, in addition to cp1252/latin-1 mojibake; apply repair to BOM files too.
- Workorder parsing: split clauses on Chinese/ASCII semicolons, parse missing-token lists (`treat -999, NA, and blank as missing` / `缺失值包括...`), range bounds (`0 to 5000 ug/L` / `0 至 5000 μg/L`), nearest-field association, and alternate structured keys (`units`, `qc`, `missing_values`, `dedupe`, `round`, `fields`/`field_rules`).
- Contract filling: broader synonyms and type-aware values (`fields`/`columns`, `outlier_count`, `missing_rate`, `missing_rate_by_field`, `encoding`, `delimiter`, `rows_dropped`, etc.); metrics also exposed under unit-less base field names (e.g. `glucose_mean` for `glucose (mg/dL)`).
- Unicode-safe header normalization so Chinese field names no longer collapse to an empty key.
- Regression tests: original 7 synthetic fixtures unchanged; 6 new probe cases (GBK mojibake, English/Chinese prose workorders, header units, trailing comma, multi-cell caption, unknown contract synonyms, XLSX caption+unit, structured alternate keys) pass `verify_outputs.py`.

## 2.0.0

- Added executable stdlib toolkit: `scripts/clean_lib.py`, `run_cleaning.py`, `verify_outputs.py`.
- Added strict decoding (BOM, UTF-16/32, GB18030/Big5 arbitration, cp1252/latin-1, mojibake repair).
- Added delimiter sniffing, preamble/title row and units row handling, duplicate header mapping, ragged-row preservation.
- Added XLSX stdlib reader (raw cell values, 1900/1904 date system, multiple sheets) with openpyxl fallback; XLS via xlrd.
- Added `Decimal` numeric parsing (decimal comma/thousands/scientific/Unicode minus), unit dimensions/factors, absolute vs delta temperature, date parsing and Excel serial conversion.
- Added missing/censored/not-applicable/true-zero categories without imputation; explicit rule/evidence tracking.
- Added QC bounds after conversion and before rounding; explicit rounding modes; duplicate key canonicalization/precedence/ties; row/field audit trail.
- Added quality report reconciliation, field-level metrics, contract filling with type coercion, honest status/uncertainty/handled faults.
- Added independent self-check: strict JSON/CSV parsing, contract types, `case_id`, rule references, audit completeness, manifest hashes, report/result count reconciliation.
- Added references: enhanced rules template, cleaning playbook, worked illustrative example, data dictionary template.
- Added canonical output aliases (custom task filenames plus `cleaned_table.csv`/`audit_rows.csv`/`quality_report.md`/`rules_applied.json`), type-aware contract filling, `rules_applied` array support, and safer sentence splitting for filenames/decimals.
- Added `SUBMISSION.md`, `README.md`, `GITHUB_URL.txt`.

## 1.0.0

- Initial prompt-only Skill with generic cleaning guidance, minimal rules template, `self_check.py` contract check and `audit_manifest.py`.
