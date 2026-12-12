# Slide evidence record

Use one record per slide in `slide-evidence.json`. Each source links to an item in `source-ledger.json`; see `evidence-and-layout-workflow.md` for the ledger schema and scientific cross-checks.

```json
{
  "slides": [
    {
      "slide_number": 1,
      "claim": "The paper's actual central contribution, stated without adding claims.",
      "sources": [
        {
          "evidence_id": "ev-contribution-01",
          "source_id": "paper-pdf",
          "locator": "PDF p. 1, Abstract; inspected title and contribution statement",
          "page": 1,
          "section": "Abstract",
          "supports": "Paper identity and central claim"
        }
      ],
      "notes": "Transition: establish the research gap. Emphasis: the actual contribution. Backup: PDF p. 1 Abstract and its limitations; not a verbatim copy of the slide."
    }
  ]
}
```

This is a schema example, not an organizer case or scientific answer. Use the paper's real title, claims, evidence IDs, quotes, and locators in actual runs. `source_id` and `locator` must exactly match the linked ledger item. Every slide, including title and closing slides, needs an inspected source. A figure source should include its figure number and PDF page; a numerical result should retain the table/figure, conditions, value, unit, and uncertainty reported by the paper. For cited or prior work, the ledger item must include an `attribution_cue` (for example, `Prior work` or the cited authors' names); repeat that exact cue in the slide's `claim` or source `supports` field and in visible PPTX text so the result cannot be mistaken for the present authors' contribution.
