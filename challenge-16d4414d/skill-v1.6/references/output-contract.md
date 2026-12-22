# Output contract and result shape (normative)

The task's `output_contract` wins over the illustrative JSON in `SKILL.md`.

## Preflight: find the contract

- Read `/input/case.json`, `/input/task.md`, and any schema/interface-example file under `/input`. The contract may be a list of top-level field names, an object with `fields`/`required`/schema, or prose in `task.md`; record the output path (default `/app/output/result.json`) and required nested fields/enums.
- If the contract renames fields (`issues`, `problems`, `report`, etc.) or wraps the result (for example `{"result": {...}}`), emit those exact names and map content into them. If a JSON schema is supplied, satisfy its `required` keys and enums; treat `additionalProperties: false` as a restricted contract and `additionalProperties: true` (or an explicit "extra fields are allowed") as open.
- Copy task-specific review facets and required evidence/revision items from `task.md`; each must be answered in `findings` or in `coverage` with a locator and outcome.
- Output language: narrative fields in the task's language (Chinese when `task.md` is Chinese unless the contract says otherwise; English when the task is English). Verbatim `excerpt` stays in the source language. Use contract enum values verbatim.
- Helper paths are relative to this Skill's own directory (the one containing `SKILL.md`, commonly `/skills/weekly-skill`), not the current working directory. When Python 3 is available, run the preflight helper and inspect its reported contract kind/fields/facets:

```bash
python3 <skill-dir>/scripts/build_scaffold.py --input /input --out /app/output/result.json --json
```

It derives required/allowed fields and restricted-versus-open status from `case.json` (`output_contract` as a list, object with `fields`/`required`/`properties`, JSON schema, or notes), fenced JSON blocks in `task.md` (including `review_facets`/`facets` declarations), and schema-like JSON files under `/input`; it copies the exact `case_id`, seeds canonical and parsed-facet `coverage` entries as `未检查`, records the files seen, and refuses to overwrite an existing parseable result unless `--force` is passed. Prose-only contracts are classified using explicit restriction/opening markers (for example `只允许`/`不得增加`/`不要输出其他`/`no extra fields` versus `允许追加`/`open contract`); when the prose is genuinely ambiguous, treat the exact field list as the minimum allowed set and do not add unlisted fields without evidence that extras are permitted. The manually verified contract always wins over a heuristic guess.

## Restricted vs open contracts

- Read `/input/case.json` (or the task text) for the exact field names and any statement that extra fields are forbidden. Use the contract's names verbatim and keep its required fields even when empty (`[]` / `{}` / explained `null`).
- **Restricted contract** (explicit allowed-field list, or "no extra fields", or a minimal schema): output only those fields. Fold auxiliary content into permitted narrative fields (for example `basis`, `validation_notes`, `recommendation`, `uncertainty`) or omit it when no permitted field fits.
- **Open contract** (extra fields permitted or fields specified as "including"): you may add `scope`, `source_inventory`, `claim_evidence_matrix`, `section_delivery_matrix`, `change_log`.
- A self-check item never overrides the contract. If `source_inventory` or `change_log` is not permitted, do not add it; the order is: contract compliance > optional bookkeeping.

## Compact writing and incremental saves

- Keep every required field even when empty, but avoid bloat: `excerpt` roughly 10–300 contiguous characters (unique, not a whole paragraph); `basis` at most about three sentences; `validation_notes` one or two; `recommendation` concrete, no repeated excerpt. Aim for a compact file well inside the environment response limit (16,384 tokens per response including reasoning when that budget applies).
- Save early and often: write a contract-compliant skeleton (exact `case_id`, all required fields, `coverage` entries marked `未检查`) before deep reading; then update the file in small Python heredoc/script calls that load JSON, merge one section's findings/coverage, and write back with `ensure_ascii=False`; run `json.load` after every write. Never leave a truncated or invalid JSON at the output path.
- If a tool result is truncated, rewrite the affected file in smaller calls before continuing; if the budget runs out, leave a valid `partial` result naming unread pages/sections.

## case_id rules

- When `/input/case.json` supplies `case_id`, copy it exactly (no whitespace or case changes, no prefixes).
- When running standalone without a case file, use the identifier supplied by the request; if none is supplied, use `null` only when the contract permits it (and state the absence in `uncertainty`/`scope.limitations`). Do not invent ids such as `example`, `sample`, `runtime-assigned`, or `unknown`.
- Never carry a case ID over from a different case, previous run, or example.

## Locator and evidence shape

```json
{
  "file": "manuscript.pdf",
  "page": 3,
  "section": "Results",
  "paragraph": "¶2",
  "table": "Table 1",
  "excerpt": "verbatim text from the supplied artifact"
}
```

- `excerpt` must be a verbatim substring of the supplied artifact (after whitespace normalization). Keep it long enough to match once; if it matches more than once, extend it or add an available anchor (`page`, `table`, `figure`, `paragraph`, `line`).
- `page` is the 1-based page of the original PDF; never invent it when extraction lacks page boundaries — omit `page` and rely on `section`/`paragraph`/`excerpt`, noting the limitation in `coverage`/`uncertainty`. Use `line` only for a deterministic text file; PDF extraction line order may shift.
- Table/figure evidence: include the number when the source labels it. Do not drop the table number from a table locator.
- `evidence[].role` values: `claim` · `method` · `result` · `table` · `figure` · `citation` · `limitation`.

## Claim IDs

- `claim_id` values like `C-001` are stable identifiers for claims in the claim ledger.
- When `claim_evidence_matrix` is permitted, include an entry for every claim ID referenced by a finding; when the matrix is forbidden, describe the referenced claim fully in the finding (`location` + `basis`) so the ID resolves from the report alone.
- Avoid reusing a `C-xxx` id with different content across two manuscripts/versions in one result; align claims by locator and content, not by number.

## Status and empty results

- `status: "问题"` only when at least one confirmed problem finding exists (not only `suggestion`); `待复核` when nothing is confirmed but review items remain; `通过` only when every required category was checked with no supported issue; `partial` when some sections were not reviewed; `failed` when the material could not be read.
- `findings: []` is valid only with a coverage record explaining the checks performed; never fill findings with generic praise or unsupported guesses.
- Every `待复核` finding must be listed in `uncertainty` (or the contract's equivalent field), and every `partial`/`未检查` coverage item must have a reason.

## Optional self-check

When Python 3 is available, run from the Skill directory (the directory containing `SKILL.md`):

```bash
python3 <skill-dir>/scripts/validate_result.py /app/output/result.json --input /input --extra-dir /app/work/index
```

Add `--strict-grounding` only when you need every excerpt not found verbatim in supplied text to fail with exit code 1 instead of warning (for example a machine-checked contract). The script shares the contract parser with `build_scaffold.py` and checks the contract declared in `/input/case.json`, `task.md`, or schema files (`case_id` match, required top-level fields, forbidden extra fields for restricted contracts including `additionalProperties: false` and prose-only field lists, schema enums, custom findings-field names such as `issues` and alternate field aliases such as `quote`/`explanation`/`fix`), declared review facets, locator excerpts against supplied and extracted text (plain text, PDF, DOCX, XLSX), severity/type/status vocabulary, evidence independence, generic recommendations, coverage states, and `待复核` traceability. Prose-only inferred field lists are reported as warnings rather than errors. It reports errors and warnings without modifying the result. Fix every reported error and feasible warning before returning; if Python 3 is unavailable, perform the same checks manually from the self-check list.
