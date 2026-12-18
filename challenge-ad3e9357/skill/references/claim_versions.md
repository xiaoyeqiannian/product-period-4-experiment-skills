# Source-located claim versions — parsing and out-of-bounds rules

The frozen source scope includes "source-located claim versions": a claim set
may arrive as a per-record `claim_versions` structure or as a separate claims
document. The Skill never trusts a filename, label or topic name for claim
content; it opens the real bytes (or reads the supplied structure) and keeps
every version distinct.

## Accepted shapes

| Shape | Example | Handling |
|-|-|-|
| `claim_versions` list | `[{"version":"as-filed","claim_number":1,"text":"…","locator":"page 3, lines 12-18"}, …]` | one entry per element |
| `claim_versions` mapping | `{"as-filed":{"claim_number":1,"text":"…","locator":"…"}, "as-granted":"text"}` | one entry per key, key = version |
| `claims` list of objects | `[{"claim_number":1,"text":"…","locator":"…"}]` | versionless entry per object |
| `claims_files` / `claims` file | a text-layer PDF or plain-text claims document | parsed from real bytes by `scripts/ingest_files.py` |
| legacy `claim_text` / `claims` (string or list of strings) | single claim text | kept as one versionless entry (back-compat) |

## Claim file parsing (`parse_claims_record`)

- A version header starts a new version: `Claims`, `Amended claims`,
  `Claims (as filed)`, `Claims as granted`, `Version 2 …`, `What is claimed
  is:`. The header text becomes the version label.
- A numbered line (`1.`, `claim 5`, `2)`, `3:`, `4-`) becomes a claim with
  `claim_number` under the current version; its continuation prose is appended,
  not dropped.
- An inline source locator — `[page 3, lines 12-18]`, `(p.3 l.12-18)`,
  `page 3, lines 12-18` — is kept verbatim and removed from the claim text,
  then recorded as `source_locator` with `locator_granularity=page_line`.
- A claim without an inline locator still keeps the file-level locator
  (`<file>#claim N`) so it is never silently detached from its source.
- An INID bibliographic line (`(10)`, `(11)`, `(86)`) in a claims file is read
  as the enclosing patent's number and used to attach the claim versions to the
  matching patent record by normalized-identifier equality — never by title or
  topic overlap. A claims file without a matchable identifier is kept as its own
  record so its located versions remain visible.

## Out-of-bounds flag (权利要求描述是否越界)

A claim text entry is flagged `overreach_flag=true` when it has no source
locator at all (a claim scope description that cannot be traced to a source is
potential overstatement). The candidate-level `claim_scope` carries a top-level
`overreach_flag` (any entry flagged), `without_location_count`, and an explicit
`reason`. No scope interpretation is made; the flag only records that the
claimed text is not traceable to its source.