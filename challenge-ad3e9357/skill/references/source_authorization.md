# Source authorization and capability degradation

The Skill is only allowed to fetch, retain or display material from sources whose
authorization is explicit in the case payload. Anything else fails closed.

## Green / yellow / red grading

| Tier | Label | Can display | Can retain | Fallback |
|-|-|-|-|-|
| green | authorized-open | yes | yes | none needed |
| yellow | authorized-limited (e.g. field-scoped licence, confidential enterprise data) | only the permitted fields named by the licence | query metadata and derived evidence only | drop restricted fields, keep locator + derived conclusion |
| red | not-authorized (paywalled / login-required without credentials) | no | no | record `permission_denied`; never fetch, never display |
| unknown | authorization-unverified | no | no | record `not_authorized_unknown`; request human confirmation |

`classify_source()` only trusts an explicit `authorization_tier`/`tier`,
`open_access: true`, or `requires_login`/`paywalled: true`. An unrecognised
source is `unknown`, never silently promoted to green.

## Standing constraints from the task

* Do not bypass paywalls.
* Do not upload restricted data to external services.
* Do not redisplay the full text of a restricted library.
* Do not present a secondary aggregator page as an "official register" record.

## Degradation ladder

1. Restricted field requested but not licensed -> omit the field and record why.
2. Whole source red -> drop its rows from the candidate set; keep a
   `permission_denied` status row so the omission is visible.
3. Credentials missing -> do not retry with guessed credentials; record
   `authentication_unavailable` and continue with authorized sources only.
4. Rate limited -> stop that source, record `rate_limited`, and report partial
   coverage rather than fabricating the missing hits.

## Retention

Result JSON retains only derived evidence, locators and citation metadata for
authorized sources. No licensed full text is copied into the submission.
