# Changelog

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
