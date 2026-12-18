# Normalized catalog schema support

The frozen task does not prescribe one input field spelling. In addition to a
unified `records`/`candidates` corpus, the pipeline accepts the normalized
catalog shape used by real case material and still never invents values.

## Record containers

`patents`, `patent_records`, `literature`, `literature_records`, `papers`,
`technical_literature`, `npl`, `non_patent_literature`, `articles`, plus
`records`/`candidates`/`documents`/`results`/`items`/`corpus`/`search_results`
(also under `data`/`catalog` wrappers). Separate patent and literature lists
are combined and de-duplicated by record_id, publication/application/grant
number or DOI; priority numbers never merge two records during discovery.
`_container_lane` is retained as an explicit lane hint when no per-record lane
field exists.

## Sources and permissions

A case-level `sources` list/dict with `id`, `kind`, `tier` (green/yellow/red or
open/limited/restricted synonyms), `name`, `version`, `retrieved_on`/`as_of`,
`terms`, `retention`, `url`/`path`, `state`, `page_count`, `allowed_fields` and
`field_scope` is resolved by each record's `source_id`. Green records are
included; yellow records keep only explicitly licensed fields (claim text is
withheld unless `claim_text` is permitted); red records become
`permission_denied` with content fields redacted; unknown tiers fail closed to
`needs_review`. The result also emits a top-level `sources` array with
`used_by_candidate_ids` and omits name/version/terms/path for red sources.

## Record aliases

`document_number`/`doc_number` map to `publication_number`; `abstract_summary`
to `abstract`; `classifications` to IPC/classification; `applicant` to
`assignee`. `locator`, `application_locator`, `claims[].locator`,
`priorities[].locator`, `related_applications[].locator` and
`status_observations[].locator` may be strings or structured objects (for
example `{"json_pointer": "/patents/0"}` or `{"page": 3, "lines": "12-18"}`):
the stable string form is used for `source_locator`/`locator` and the original
object is retained under `*_raw`.

## Queries

Queries may use `id`, `mode`, `role`, `value`, `concepts` (groups of `terms`),
`classification_prefixes`, `keywords`, `terms`, `ipc`/`cpc`, `assignee`,
`citations`, `lane`, `source`/`source_id` and `date`. `mode`/`type` is
authoritative for number/topic/assignee/citation/npl classification; missing
`string` is filled from `value`; `id` becomes `query_id`; case `as_of` and a
single declared source provide honest fallback provenance when the query has
no own source/date. Topic queries are counted across both patent and technical
literature lanes unless explicitly narrowed.

## Family links

`family_id`/`docdb_family_id`/`simple_family_id` are observed links. A shared
observed application number, a `related_applications` entry whose
`application_number` matches another supplied record, or a `family_members`
document reference is also an `observed_link` (never an official family
finding). `priorities` (objects with `number`/`date`/locator) and
`priority_numbers` feed simple-family grouping; a record carrying multiple
priority documents joins extended families. Keyword/title/topic overlap never
merges records.

## Legal status

`status_observations` (with `value`, `source_id`, `locator`, `observed_on`,
`effective_on`, `jurisdiction`, `verified_current`, `document_id`) are all
retained as observations. Multiple distinct values become `conflict`.
Asserting an observation as current fact is fail-closed and requires every
condition at once:

- case-level `official_register_allowed: true` (missing or `false` refuses);
- the resolved source `kind` is exactly `official_register` (a
  `provided_record` source never becomes an official-register assertion);
- `verified_current` is strictly `true`;
- the record `document_number` normalizes to a document id with a kind code
  and a country office that is not `WO`, and the observation's normalized
  `document_id` and `jurisdiction` match that record document and office;
- `observed_on` equals the case `as_of` (a strict `YYYY-MM-DD` date) and
  `effective_on` is a valid ISO date not after `as_of`.

When accepted observations carry different values or `effective_on` dates the
result is `conflict`; otherwise the first accepted row is returned with
`evidence_tier: official_register` and `effective_on`. Secondary aggregators
remain `secondary_unverified`; failed observations stay `unverified` with an
explicit per-condition `reason` and the full `observations` list retained.
Legacy `legal_status`/`legalStatus`/`status` objects still accept
`status`/`current` value aliases and `observed_on`/`observed_at`/`date` date
aliases on the separate legacy path.

## Claims

`claim_versions` (list or version-keyed mapping) and `claims` list-of-objects
accept `summary`/`description`/`content` as claim text, `number`/`claim_no` as
claim number, `document_id`/`basis`/`depends_on`/`source_id` metadata, and
structured locators. Each version stays separate; a version without a locator
is flagged `overreach_flag: true`. `basis` values such as
`provided_claim_section`, `visual_verified` and `ocr_unverified` are retained
for downstream review (OCR-derived claims are not treated as verified).

## Output contract

`output_contract` may be a list of names, a list of `{name, type}` objects, a
mapping `field -> type`, or JSON-Schema-like `properties`/`schema`. The result
always carries typed `patent_records`, `literature_records`, `sources`,
`queries`, `family`, `coverage`, `uncertainty`, `change_log`, `status_detail`,
and fills every declared field by native value or deterministic mapping. When
the contract declares `status` as a string, `status` is the state string and
the full state object remains under `status_detail`; otherwise `status` stays
the rich object. Empty fallbacks are recorded in `_output_contract_fill` and
also surfaced in `uncertainty`, never silently omitted.
