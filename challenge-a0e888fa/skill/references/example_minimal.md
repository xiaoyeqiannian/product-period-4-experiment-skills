# Worked minimal example (illustrative; not an official case answer)

This example shows the expected artifacts and reasoning pattern. It must not be
reused as a case answer: always follow the runtime dictionary and work order.

## Input

`/input/case.json` (excerpt):

```json
{
  "case_id": "EXAMPLE-MINIMAL-1",
  "output_contract": {
    "case_id": {"type": "string", "nullable": false},
    "row_count": {"type": "integer", "nullable": false},
    "audit_row_count": {"type": "integer", "nullable": false},
    "cleaned_table_path": {"type": "string", "nullable": false},
    "audit_path": {"type": "string", "nullable": false},
    "report_path": {"type": "string", "nullable": false}
  },
  "materials": ["data.csv"],
  "data_dictionary": {
    "sample_id": {"type": "string", "role": "id"},
    "value": {"type": "number", "unit": "ng/mL", "target_unit": "mg/L", "qc": [0, 10]}
  }
}
```

`/input/task.md` (excerpt): *"Clean `data.csv`; convert `value` from ng/mL to
mg/L; values outside [0, 10] mg/L are invalid. Deduplicate on `sample_id`,
keeping the latest `measured_at`. Write cleaned_table.csv, audit_rows.csv and
quality_report.md."*

`/input/data.csv`:

```text
sample_id;value;measured_at
S1;500;2026-01-01
S2;-999;2026-01-02
S1;400;2026-01-03
S3;12000;2026-01-04
```

## Interpretation

- Encoding UTF-8, delimiter `;`; columns mapped exactly.
- `sample_id` is text (never numeric-coerced).
- `value`: `-999` declared missing code, drop from cleaned measurement, retain
  audit; 500 ng/mL = 0.5 mg/L; 400 ng/mL = 0.4 mg/L; 12000 ng/mL = 12 mg/L,
  which is outside `[0,10]` after conversion → invalid-QC, cleaned value blank.
- `S1` duplicates (2026-01-01, 2026-01-03); latest `measured_at` wins, so the
  2026-01-03 row (0.4 mg/L) is kept, the older row is recorded as
  `duplicate_removed` in the audit.
- Output row count = 3 (S1 latest, S2, S3); audit rows record the missing cell,
  the unit conversions, the QC failure, and the duplicate decision.

## Expected artifacts

`cleaned_table.csv` (order may follow source order after dedup):

```text
sample_id,value,measured_at
S2,,2026-01-02
S1,0.4,2026-01-03
S3,,2026-01-04
```

`cleaned_table_with_flags.csv` adds `_source_row`, `_row_status`, `_flags`,
`_duplicate_group`, `_duplicate_role`.

`audit_rows.csv` (columns and representative rows):

```text
source_file,source_sheet,source_row,source_column,raw_value,cleaned_value,rule_id,action,reason
data.csv,1,2,value,-999,,F:value,missing,declared_missing_code
data.csv,1,1,value,500,0.4,F:value,unit_converted,...
data.csv,1,1,*, , ,D:duplicate,duplicate_removed,lower_precedence_duplicate
data.csv,1,4,value,12000,,F:value,invalid_qc,outside_0.0_10.0_closed
```

`result.json` contains `case_id`, `status: "success"`, `row_count: 3`,
`audit_row_count: <computed>`, relative output paths, `sources`, `uncertainty`
and `change_log`.

`quality_report.md` lists storage findings, field rules, field issue counts,
duplicate group/removed counts, audit action counts, and reconciliation totals
recomputed from the output files.

## Key lesson

The raw table has 4 data rows; the cleaned table has 3 rows because one row was
an older duplicate, not because the invalid-QC or missing rows were dropped.
Missing/invalid source measurements stay as rows with blank cleaned values and
audit entries. All contract numbers come from the final artifacts.
