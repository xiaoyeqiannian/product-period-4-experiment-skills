# Evidence ledger and native layout audit

## Evidence units before slide prose

Create `/app/output/source-ledger.json` before drafting final slide text. Split the paper into the smallest evidence units that can support a slide claim. Do not copy an entire paragraph as a substitute for locating the supporting statement.

```json
{
  "evidence": [
    {
      "evidence_id": "ev-result-01",
      "source_id": "paper-pdf",
      "locator": "PDF p. 7, Results, Table 2, row labeled with the actual condition",
      "verbatim_quote": "A short exact caption or sentence copied from the inspected source.",
      "attribution": "authors",
      "evidence_type": "table_data",
      "supports": "The exact comparison or fact this unit can support",
      "value": "Copy the reported value exactly when a number is used",
      "unit": "Copy the reported unit; use an empty string only when genuinely unitless",
      "conditions": "Dataset, cohort, baseline, statistical setting, or other necessary qualifier",
      "comparison": "For a comparative claim, the supported direction as it should appear on the slide, such as lower than",
      "method_name": "For a method claim, the exact method name as it should appear on the slide"
    }
  ]
}
```

Required fields are `evidence_id`, `source_id`, `locator`, `verbatim_quote`, `attribution`, `evidence_type`, and `supports`. `attribution` is `authors`, `cited_work`, or `supplied_material`; `evidence_type` is `text`, `figure_data`, `table_data`, `equation`, `schematic`, or `method`. For figures and tables, inspect the actual visual/caption and add `figure` or `table` plus the PDF page. For a numeric result, add `value`, `unit`, and `conditions`; preserve signs, uncertainty, and comparator direction. For a method claim, add `method_name` with the exact visible method name. Never convert a schematic into `figure_data` or attribute prior work to the paper's authors.

Link every `slide-evidence.json` source to one ledger item by `evidence_id`. Its `source_id` and `locator` must match that item. Before rendering, perform two audits:

1. **Claim to evidence:** every number, method name, comparison, and conclusion on the slide is supported by the linked unit, including its conditions and attribution. Remove or qualify unsupported wording.
2. **Evidence to claim:** read the linked source again and check that the slide has not reversed a comparison, omitted a necessary qualifier, or overstated generality. A shared topic is not sufficient support.

Keep the ledger focused on evidence actually used. Do not populate it with invented quotes or use the schema example as paper content.

## Claim-led page plan

Before laying out the deck, write a compact plan under `/app/work` with one row per slide: `slide_number`, `claim`, `evidence_ids`, `visual_source`, `transition`, and `required_qualifier`. Order rows by the argument the audience must follow, not by PDF section order. A result slide should state the supported finding, while its visual and caption retain the original figure/table identity and conditions. Put backup detail in notes rather than adding more bullets.

Speaker notes should contain substance under three prompts: **transition** (why this page follows), **emphasis** (what the audience should notice), and **backup** (a locator or qualifier useful in questions). These prompts can be written as prose; do not merely repeat the claim or visible bullets.

## Native audit before visual review

Run the dependency-free audit on the actual final PPTX:

```bash
python3 /skills/weekly-skill/scripts/audit_pptx.py \
  --deck /app/output/presentation.pptx \
  --report /app/output/layout-audit.json
```

It follows the real presentation relationships and checks text-bearing shape geometry against the slide size, explicit font sizes below 12 pt, and automatic text shrinkage below 70%. Fix failures in the editable source, rerun the audit, and then export the PDF/PNGs again. Use a different threshold only when the organizer's template contract explicitly requires it and record that choice in the report command/change record.

A passing audit does not measure inherited font sizes, estimate wrapped-text overflow, verify scientific accuracy, or replace page-image inspection. Inspect every exported page for those remaining risks. Non-text objects outside the canvas are warnings because intentional full-bleed crops exist; text-bearing objects outside the canvas are failures.

## Time-boxed fallback

Within a 900-second run, use approximate checkpoints rather than waiting for a perfect first draft: inventory and partial `result.json` by 90 seconds; evidence ledger and page plan by 300; editable deck and notes by 600; audit/export/visual review by 800; final contract validation and freeze by 880. If a figure cannot be extracted, use an editable evidence summary with its exact locator and disclose the missing visual instead of fabricating one. If rendering fails, retain the PPTX, evidence, ledger, and native audit, mark the result `partial`, and record the actual renderer error.
