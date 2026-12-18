# Exception handling and honest statuses

Every abnormal condition becomes an explicit status value in `result.json`.
The Skill never back-fills a missing record, never guesses a legal status and
never silently drops an error.

| Condition | Detection | Status value | Required behavior |
|-|-|-|-|
| Input file missing | open() raises FileNotFoundError | `blocked` | Emit a result with empty candidates and the reason; do not invent a case. |
| Malformed JSON | json.JSONDecodeError | `blocked` | Same as above, with the parse error recorded. |
| No candidate records | `discover_records()` returns empty | `empty` | Report `empty`; list what would have been needed. |
| No hits for a query | query trace has a query but no rows | `empty` (query-level) | Keep the query in `query_trace`; do not fabricate hits. |
| Identifier unparseable | no digits found | candidate `low` confidence + `unparseable_identifier` | Keep the raw string; never guess. |
| Digit length out of range | bounds check | candidate `low` confidence + flag | Keep it; recommend human review. |
| Missing metadata (source, date, locator) | field is null | uncertainty entry | Null the field; state it in `uncertainty`. |
| Family not resolvable | no priority / explicit link | `unknown` scope | Emit `human_review: required`. |
| Legal status only from a secondary page | source matches aggregator pattern | `secondary_unverified` | Keep value but `can_assert_as_fact: false`. |
| Legal status conflict across sources | case supplies conflicting values | `unverified` + conflict note | Do not pick a winner; recommend human review. |
| Source rate limited | source returns rate-limit signal | `rate_limited` in `status.not_completed` | Stop that source; report partial coverage. |
| Authentication unavailable | credentials absent/failed | `authentication_unavailable` | Do not retry with guessed credentials. |
| Insufficient authorization | tier red | candidate `permission_denied` | Do not fetch or display; keep the omission visible. |
| Preview rendering fails | renderer exception | note in `uncertainty` | `result.json` stays valid; report the failure. |

## Replay contract

A reviewer must be able to reproduce every included row from
`query_trace` + per-candidate `source` (library, version, query date, locator)
+ `identifier_extraction_rule`. If any of those is missing, the row is emitted
with an uncertainty entry rather than being presented as verified.
