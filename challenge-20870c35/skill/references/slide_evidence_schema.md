# Slide-evidence schema

Each element of `slide-evidence.json` is one slide record:

| field | required | rule |
|-|-|-|
| `slide_number` | yes | unique, ordered, matches the deck |
| `title` | yes | a short sentence that states the slide's claim |
| `claim` | yes | exactly one answerable main claim; must differ from `title` |
| `sources` | yes | non-empty array of `{source_id, locator}`; every locator must name a page/section/figure/table/caption/equation/paragraph |
| `visual` | recommended | the figure/table/text the slide shows and how it tests the claim |
| `notes` | yes | the talk track: transition, emphasis, backup evidence; must not repeat the slide text |
| `audience_need` | recommended | the question this slide answers for the stated audience |
| `talk_time_seconds` | recommended | non-negative; the total must fit the stated duration |
| `checks` | recommended | contradiction check result for entity, baseline, direction, units, sample size, uncertainty, scope |

## Locator discipline

- A locator must be reproducible by another reader: `Fig. 3b`, `Table 2`, `Sec. 4.2`,
  `p. 7, para 2`. A bare `results` or `main text` is not a locator.
- Keep the paper's numbering, units, baseline, and uncertainty attached to any value.
- If a value cannot be traced to an inspected locator, mark the claim `unverified` rather
  than filling the gap from prior knowledge.

## Validity gate

Run `scripts/validate_slide_evidence.py` and require exit 0 before delivery.
