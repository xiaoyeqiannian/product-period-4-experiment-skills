# Number vs topic query routing

The frozen task states the fixed cases contain **distinct number and topic
queries** and asks for an **explainable topic search expression** built from
keyword + classification (IPC/CPC) + assignee/citation clauses, while keeping
patent literature and technical literature as different retrieval lanes. This
document records the exact rules the Skill applies (implemented in
`scripts/build_query.py`, shapes in `references/query_templates.json`).

## Query kinds

| kind | intent | target lane | expression shape |
|-|-|-|-|
| `number` | resolve a known publication/application/grant/priority number | patent | `US20200123456A1 OR WO2020123456A1` (normalized identifiers) |
| `topic` | find patents on a topic via keyword + classification | patent | `(term1 OR term2) AND (ipc OR cpc) [AND (pa=(assignee))]` |
| `assignee` | find who else works on the topic | patent | `(pa=(assignee)) AND (term1 OR term2)` |
| `citation` | recall expansion through citations | patent | `citations=(seed_id)` (recall aid only) |
| `npl` | find same-topic non-patent literature | technical_literature | `(non-patent literature) AND (term1 OR term2)` |
| `unknown` | no recognized signal | none (unresolved) | raw query string verbatim |

## Classification order

A query is classified by the first signal that applies, in this priority:
`number` → `citation` → `assignee` → `npl` → `topic` → `unknown`. Every
observed signal is kept in `classification_basis` so no evidence is dropped.

- `number`: a number field is present, or the query string is a bare
  country-code + digits with no boolean operators.
- `topic`: keyword/term/classification fields present, or the string carries a
  boolean operator (`AND`/`OR`/`NOT`).
- A declared `template` id (`QT-NUMBER`, `QT-TOPIC-CLASS`, ...) is honoured
  verbatim before heuristics.

## Routing (which query explains which row)

Each candidate row carries `matched_queries` + `query_match_basis`:

- a `number` query matches a row when the normalized identifier digits match;
- an `npl` query matches a `technical_literature` row;
- a `topic`/`assignee` query matches by matched-term or classification overlap,
  or by declared lane when the query has no terms;
- a `citation` query is a recall aid and never by itself explains a row.

A row matched by no query keeps `matched_queries: []` — the gap is visible
rather than silently back-filled. `query_plan` lists, per query, its kind,
expression, target lane, source and date so the retrieval can be replayed.