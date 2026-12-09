# Output schema notes

The runtime case is authoritative. Preserve its `output_contract` fields
exactly; the fields below are additive and may be renamed or nested to match the
contract. Do not delete a required field to fit this template.

## Required top-level fields

| Field | Meaning | Honesty rule |
|-|-|-|
| `case_id` | Exact identifier from `/input/case.json` | Never an example or placeholder id |
| `status` | `complete` / `partial` / `no_result` / `failed` | A partial run must say `partial`, never `complete` |
| `query` | Original question, filters and per-filter outcome | Every filter gets an explicit result |
| `inventory` | Roots, file list with hashes, duplicates, versions | One row per real file; never invent paths |
| `results` | Claims with answer, confidence and evidence | One evidence entry per verifiable span |
| `failures` | Skipped / unreadable / excluded items | Never hide a failure to look finished |
| `operations` | Ordered steps with inputs, outputs, timestamp | Append-only; do not rewrite history |
| `uncertainty` | Open questions and unverifiable constraints | Empty list only when genuinely resolved |
| `artifacts` | Real PDF/PNG/Office previews you produced | A text claim is not a preview |

## Evidence entry

```json
{"path": "relative/path.pdf", "sha256": "<64 hex>", "version": "v2 | unknown",
 "location": {"page": 7, "printed_page": "6", "heading": "...", "paragraph": 42},
 "heading_path": ["Methods", "Buffer preparation"], "excerpt": "exact source text"}
```

Rules:

- `path` is relative to an authorized input root and must exist.
- `sha256` must equal the current file hash in the inventory.
- `location` uses the smallest addressing unit the format supports; keep PDF
  physical page and printed label separate when both are known.
- `excerpt` is copied verbatim from extracted source text, long enough to
  disambiguate. Use `null` and lower confidence when a value is unknown.

## Version relations

Use one of `same_content`, `duplicate_alias`, `revision_of`, `supersedes`,
`derived_from`, `related`, `conflict`. Assert a direction only with hash,
metadata or administrative-note evidence.

## Filter results

```json
{"filter": "project=P-12", "applied": true, "outcome": "1 of 4 candidates kept",
 "excluded": [{"path": "...", "reason": "project P-07"}]}
```

If a filter cannot be evaluated, set `"applied": false` and
`"outcome": "unknown"`; do not drop the filter.
