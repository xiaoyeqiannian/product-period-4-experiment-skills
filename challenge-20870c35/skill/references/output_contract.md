# Output contract and `result.json`

The run contract in `/input/task.md` and `/input/case.json` is authoritative. Read it first
and copy it, never paraphrase it.

## `result.json` minimum shape

```json
{
  "case_id": "<exact case_id from /input/case.json>",
  "<every output_contract key>": "<verbatim value or artifact path>",
  "status": "complete | partial | blocked",
  "artifacts": {"<contract key>": "<path under /app/output>"},
  "sources": [{"source_id": "...", "path": "...", "sha256": "..."}],
  "uncertainties": ["..."],
  "change_log": ["..."],
  "validation_notes": ["..."]
}
```

## Rules

1. `case_id` must be the real id from the input, not `runtime-assigned` or a placeholder.
2. Every key declared under `output_contract` must appear in `result.json`, with the same
   name, even when the value is `"partial"` plus a reason.
3. An artifact that is claimed as a format must really be that format: PDF must contain a
   page object, an OOXML file must be a zip with its core part, PNG must expose real
   width/height, JSON must parse. `scripts/check_deliverable_formats.py` enforces this.
4. `status=partial` must name the missing dependency or artifact. `status=blocked` is only
   for unreadable inputs or no meaningful editable output.
5. Never write an official score, a fabricated benchmark number, or a preview that does not
   exist. Record what was actually produced.

## Validity gate

```
python3 scripts/check_deliverable_formats.py /app/output/result.json --outputs /app/output
```

Exit 0 only when `case_id` is real, every contract field is covered, and every declared
artifact passes its content check.
