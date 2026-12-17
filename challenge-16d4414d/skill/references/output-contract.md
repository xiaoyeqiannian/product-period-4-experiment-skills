# Output contract and result shape (normative)

The task's `output_contract` wins over the illustrative JSON in `SKILL.md`.

## Restricted vs open contracts

- Read `/input/case.json` (or the task text) for the exact field names and any statement that extra fields are forbidden. Use the contract's names verbatim and keep its required fields even when empty (`[]` / `{}` / explained `null`).
- **Restricted contract** (explicit allowed-field list, or "no extra fields", or a minimal schema): output only those fields. Fold auxiliary content into permitted narrative fields (for example `basis`, `validation_notes`, `recommendation`, `uncertainty`) or omit it when no permitted field fits.
- **Open contract** (extra fields permitted or fields specified as "including"): you may add `scope`, `source_inventory`, `claim_evidence_matrix`, `section_delivery_matrix`, `change_log`.
- A self-check item never overrides the contract. If `source_inventory` or `change_log` is not permitted, do not add it; the order is: contract compliance > optional bookkeeping.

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

When Python 3 is available, run from the Skill directory:

```bash
python3 scripts/validate_result.py /app/output/result.json --input /input
```

The script checks required fields, locator excerpts against supplied text, severity/type/status vocabulary, claim-id resolution, duplicate finding IDs, and `待复核` traceability. It reports warnings without modifying the result; never block the review on its absence or on a non-zero exit — fix real issues when feasible.
