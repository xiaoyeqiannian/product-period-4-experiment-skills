# Review working ledger (template)

Copy this ledger into `/app/work/` and fill it as you read. Keep the final
`result.json` compact; this file holds the working notes (claim/evidence tables,
read-progress list, and false-positive checks).

## 1. Contract preflight (from `/input/case.json` and `/input/task.md`)

- case_id (exact):
- output path:
- output_contract shape (list/object/schema/prose):
- required top-level fields:
- restricted (extra fields forbidden?) or open:
- required nested fields / enums / vocabularies:
- output language (narrative fields):
- task-specific review facets (copy verbatim):
  - [ ]
- excluded topics:
- revised abstract / replacement text requested? (yes/no, field):

## 2. Material inventory and extraction

| File | Type | Pages/Lines | Extractor | Read so far | Notes |
|-|-|-|-|-|-|
| | | | | | |

Extraction commands used (tool, page count, extracted character count, errors):

- Section map (file: line/page — section):
  -

## 3. Claim ledger

| Claim ID | Locator (file, line/page, section, excerpt) | Speaker | Claim type | Population / comparator / outcome / timeframe | Stated evidence | Status |
|-|-|-|-|-|-|-|
| C-001 | | | | | | |

## 4. Evidence ledger

| Evidence ID | Locator | Role (claim/method/result/table/figure/citation/limitation) | What it actually shows | Limit / uncertainty |
|-|-|-|-|-|
| E-001 | | | | |

## 5. Audit passes and task facets

| Pass / facet | Read (locators) | Outcome (finding IDs or none) | State (checked/partial/待复核/未检查) |
|-|-|-|-|
| 事实一致性 | | | |
| 引用支持 | | | |
| 证据充分性 | | | |
| 方法设计 | | | |
| 统计解释 | | | |
| 推理链与跨章节一致性 | | | |
| task facet 1 | | | |

## 6. False-positive checks before keeping a finding

- Intentional control / labeled assumption / quotation / disclosed limitation?
- Acknowledged in another section? Is an abstract/conclusion claim still overclaimed?
- Subgroup vs between-group, non-significance vs equivalence, percent vs percentage point?
- Necessary vs sufficient? Unreported vs not performed?
- Same defect already reported elsewhere (list primary ID)?

## 7. Findings draft -> final `result.json`

- F-001: type / severity / status / claim_id / revision_cost / confidence
  - claim locator:
  - independent evidence locator:
  - basis:
  - validation_notes:
  - recommendation:
- Pending (`待复核`) items mirrored in `uncertainty`:

## 8. Closure and self-check

- Every task facet answered by a finding or coverage entry with locator + reason:
- Every `待复核` finding listed in `uncertainty`:
- Coverage states reflect pages/sections actually read; unread listed:
- Restricted contract: no extra top-level keys? (verify with `/input/case.json`)
- Output language correct for narrative fields; excerpts verbatim in source language:
- Validator command run and output:

```bash
python3 scripts/validate_result.py /app/output/result.json --input /input --extra-dir /app/work/index
```

- Remaining limitations recorded in `uncertainty` / `scope.limitations`:
