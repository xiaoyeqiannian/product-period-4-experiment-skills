# Family resolution rules (deterministic, evidence-only)

Scope vocabulary emitted by `scripts/resolve_family.py`:

| Label | Meaning | Evidence required |
|-|-|-|
| `observed_link` | A family relation explicitly supplied by an authorized source. | An explicit `family_id` / `docdb_family_id` / `simple_family_id` field in the case payload, recorded under `family_evidence`. |
| `simple_family` | Two or more records share at least one identical priority document. | The identical normalized priority number, recorded under `family_evidence`. |
| `extended_family` | Two or more simple families joined through a document that itself carries multiple priority documents. | The shared document and the priority union, recorded under `family_evidence`. |
| `unknown` | No defensible relation exists in the supplied material, **or** a record carries a priority document that no other supplied record shares. | Absence of priority and explicit link, or a singleton priority group; a human-review recommendation is emitted. |

## Hard rules

1. **Never merge on keyword, title, abstract or topic overlap.** Topic similarity
   is a retrieval signal, not a family relation. A test in `scripts/selftest.py`
   asserts that two records with identical keywords but different priorities stay
   in different families.
2. **Never invent a member.** Members not present in the supplied corpus are not
   listed. `members_observed` counts only supplied records.
3. **A singleton priority is not a family.** If only one supplied record carries
   a priority document, its scope stays `unknown` with a required human review;
   the Skill does not imply a family it did not observe.
4. **Priority equality uses normalized identifiers**, with the trailing kind code
   removed (a priority document identity is not tied to a publication kind code).
5. **Explicit source links outrank derived links.** If a case supplies a link,
   the record is labelled `observed_link` even when a priority is absent.
6. **Scope stays bounded.** The frozen task states observed links are not
   exhaustive families and do not establish equal claim scope. Every non-unknown
   row therefore carries `human_review` guidance, and every result states the
   `extended_family` union basis explicitly.

## Simple vs extended family

* Simple family (DOCDB-style): records joined by a shared priority.
* Extended family (INPADOC-style): the union of all simple families reachable
  through shared priority documents. This Skill only performs the union when the
  case actually contains a record with two or more priority documents; it does
  not guess an extended family from a single priority.

## What this Skill does *not* do

* It does not declare two records to be the same invention.
* It does not claim a family is complete.
* It does not infer claim-scope equality from family membership.
