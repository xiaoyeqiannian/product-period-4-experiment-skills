---
name: academic-template-format-adaptation
description: Adapt scientific papers and existing decks into an editable template-faithful academic presentation with page-level evidence, speaker notes, layout/font/figure repairs, and PDF/PNG verification. Use for paper-plus-template, template migration, starting-deck repair, and batch academic slide formatting tasks.
---

# Academic presentation template and format adaptation

Read `/input/case.json`, `/input/task.md`, every supplied source, the actual template, and any starting deck. Work in `/app/work`; save final deliverables in `/app/output`. Preserve the requested audience, duration, slide count, language, scientific claims, and uncertainty. Never use examples as case content.

## Delivery first

Create a recoverable draft early, then improve it. Deliver an editable `.pptx`, real exported PDF, one valid PNG per slide, `result.json`, and the audit files below. `result.json` must contain every field in the input `output_contract`, the real `case_id` (never an `EXAMPLE-*` value), honest status, sources, uncertainties, and change records. Copy all original output-contract fields without renaming or dropping them. Runtime artifacts belong under `run/output/` when that layout is requested.

On failure, preserve usable files and return `partial` or `failed`; explain missing material separately from an export or tool failure. Do not claim an unexecuted export, a missing font, or an inferred scientific fact as verified.

## Scientific story and page plan

1. Extract research question, methods, results, limitations, numerical values, causal qualifiers, figure/table identities, and source locators.
2. Build a claim ledger before layout. Each claim records `claim_id`, exact supported text/data, source filename, replayable locator, uncertainty, intended slide, and visual identity.
3. Plan the complete arc: title, context/question, methods, results in logical order, limitations, conclusion, and references as required by the case. One primary takeaway per slide; split overloaded pages instead of shrinking text.
4. Put the claim locator both in the page evidence map and in notes. Notes contain `Takeaway`, `Evidence`, `Uncertainty`, and `Transition`; they add spoken explanation rather than duplicating visible text.

Locators must point to real pages/sections/figures/tables/equations/paragraphs/appendices. `paper`, `results`, or a source filename alone is insufficient.

## True template inheritance

For template migration, start from a byte copy of the supplied template package so slide size, theme, masters, layouts, and theme assets survive. Add slides using the template's actual layouts and declared placeholders. For deck repair, retain the starting deck's package and existing valid relationships.

For every slide verify the OOXML chain `slide -> slideLayout -> slideMaster -> theme`. Do not simulate inheritance by drawing a background screenshot. Match placeholder `type` and `idx` exactly to the chosen layout; omit optional attributes rather than inventing them. Keep placeholder geometry unless the task requires a documented repair. Record missing layouts/placeholders and the chosen fallback in `template-audit.json`.

`template-audit.json` contains source/template/output hashes, renderer/software versions, and per-slide `slide_number`, `layout`, `master`, `theme`, `placeholder_matches`, `fallbacks`, and `status`.

## Layout, type, and color

Inspect all pages, not only the opening pages. Establish title/body/caption/footer size and spacing tiers from the theme and case constraints. Keep content inside slide bounds and safe margins. Detect text overflow using rendered bounds; resolve by rewriting or splitting before modest size adjustment. Do not use unreadably small text.

Use theme colors with readable contrast and consistent emphasis. Record every requested theme font in `font-availability.json`: `requested`, `available`, `resolved`, `fallback_reason`, and affected slides. Never silently replace an unavailable font. Check actual exported rendering for substitution and reflow.

## Figures, tables, and references

Preserve source figure identity. Embed actual visuals with working relationships, not broken external links. Fit each figure with uniform `contain` scaling by default: `scale=min(target_width/source_width,target_height/source_height)`. Crop only when requested or necessary and record the crop rectangle. Keep axes, legends, labels, and panel letters legible. Never stretch non-uniformly.

Use editable tables for tabular comparisons where practical. Match every figure/table number and in-text reference to the claim ledger. Broken sources remain explicitly unresolved; do not redraw scientific data from imagination.

`figure-metrics.json` records each visual's slide, source, source dimensions, target box, scale, crop, aspect-ratio error, and status. Flag any nonzero unintended aspect-ratio error or missing visual.

## Whole-deck and export verification

Check title baselines, footer/page numbers, margins, font tiers, colors, figure treatment, notes, and evidence on every slide. `batch-consistency.json` records the expected rule, per-slide observations, failures, and repairs. `change_records` identify all scientific or layout changes.

Export with the available renderer. Compare PPTX page count with PDF and PNG counts; open/parse every output and reject corrupt or blank previews. Record renderer/version, font and image findings, per-slide comparison, output paths, and `status` in `render-report.json`. Record each attempt, error, recovery, retained artifact paths, and final status in `export_status.json`. If export cannot complete, keep the editable deck and honest failure state.

Run `python3 scripts/validate_delivery.py /app/output` (or the actual output directory) after every material revision. A checker pass covers structural contracts only; visually inspect the full contact sheet and repair remaining issues.

## Final result

In `result.json`, link the actual editable deck, PDF, previews, audits, and trace/log paths. List sources and locators, uncertainties, change records, and any partial explanation. Verify case id, contract fields, file existence, real previews, and complete slide coverage before finishing.
