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
3. Plan the complete arc: title, context/question, methods, results in logical order, limitations, conclusion, and references as required by the case. Cover every major page type from title through references, and hit all six required elements on every case — research thread (论文主线), page structure (页结构), figure/table citation (图表引用), narration logic (讲解逻辑), template constraints (模板约束), and export rendering (导出渲染). A skipped page type or missing element is a defect, not an option. One primary takeaway per slide; split overloaded pages instead of shrinking text.
4. Put the claim locator both in the page evidence map and in notes. Notes contain `Takeaway`, `Evidence`, `Uncertainty`, and `Transition`; they add spoken explanation rather than duplicating visible text.

Locators must point to real pages/sections/figures/tables/equations/paragraphs/appendices. `paper`, `results`, or a source filename alone is insufficient.

## Numerical and scientific fidelity

Every number, statistic, unit, and direction written onto a slide must equal the source, not merely look plausible. Before finalizing any page, re-open the exact source clause and confirm each of the following; record number, unit, metric, direction, and locator per claim in the claim ledger.

1. **Exact values, precision, and units.** Copy values with the source's precision and unit; never round, reorder digits, or swap units. When comparing or combining quantities, first convert to one unit and record both the original and the converted form (`mass`, `length`, `concentration`, `sampling-interval` vs `observation-duration`). Keep the source's exponent and scientific notation (`m²`, `kg·m⁻²`, `10⁻³`, `%`) instead of flattening them.
2. **Statistic bound to its metric.** Label every statistic with exactly what it measures: `R²` states which model or predictor it belongs to (single-predictor vs full model) and its `n`; standard error, standard deviation, and confidence interval are distinct and never interchanged; a confidence interval keeps its type (95% vs 90%); a percentage keeps its denominator and interval kind (prediction vs observation). Copy the comparison operator (`>`, `<`, `≥`, `×`, `=`), the sign and magnitude, and the significance statement verbatim — do not flip direction while reformatting.
3. **Direction and scope preserved.** Keep the direction of every effect and the exact strength/scope qualifiers (`may`, `suggests`, `is limited to`, `only when`, `three sites with similar sediment supply`). Do not reverse a conclusion, widen an applicability claim, or drop a controlling condition. Distinguish correlation from causation, and single-predictor from full-model variance.
4. **What a figure shows vs what the text reports.** If a value is reported in the text but not visible in the figure (or vice versa), state where it came from; never assert a number as "shown in Figure N" unless that figure actually displays it. Keep the source's confidence band, error shading, and axis range consistent with the prose. Bind every figure/table number in prose to the same numbered visual in the source and the deck, and record that mapping in the evidence map.
5. **Sample and unit of analysis.** Keep `n` (sample size), the number of sites/stations/observations, and time points separate and correctly labeled; do not reuse a site count as a regression sample size. Attach the data unit (per-site, per-sample, per-interval) to each reported quantity.

A number that "looks right" but cannot be traced to the source is a defect to fix, not a pass. Re-verify every number, operator, unit, and direction again in the final whole-deck pass.

## True template inheritance

For template migration, start from a byte copy of the supplied template package so slide size, theme, masters, layouts, and theme assets survive. Add slides using the template's actual layouts and declared placeholders. For deck repair, retain the starting deck's package and existing valid relationships.

For every slide verify the OOXML chain `slide -> slideLayout -> slideMaster -> theme` by reading the real relationship files (`ppt/slides/_rels/slideN.xml.rels` → `ppt/slideLayouts/_rels/*.xml.rels` → `ppt/slideMasters/_rels/*.xml.rels`), not just by assuming the template labels are correct. Do not simulate inheritance by drawing a background screenshot. Match placeholder `type` and `idx` exactly to the chosen layout; omit optional attributes rather than inventing them. Keep placeholder geometry unless the task requires a documented repair. Record missing layouts/placeholders and the chosen fallback in `template-audit.json`.

`template-audit.json` contains source/template/output hashes, renderer/software versions, and per-slide `slide_number`, `layout` (the real layout filename), `layout_name` (human-readable), `master` (the real master filename), `master_name`, `theme` (the real theme filename), `placeholder_matches`, `placeholder_used` (the `[type, idx]` pairs actually used on the slide), `fallbacks`, and `status`. The checker re-derives the same chain from the saved `.pptx` and rejects a declaration whose `layout`/`master`/`theme` does not match the real OOXML chain, or a slide that uses a placeholder its layout does not provide — so `placeholder_matches: true` must hold against the real package, not just be self-asserted.

## Layout, type, and color

Inspect all pages, not only the opening pages. Establish title/body/caption/footer size and spacing tiers from the theme and case constraints. Keep content inside slide bounds and safe margins. Detect text overflow using rendered bounds; resolve by rewriting or splitting before modest size adjustment. Do not use unreadably small text.

Use theme colors with readable contrast and consistent emphasis. Close the font loop end to end, not only at the OOXML layer:

1. Before layout, resolve theme fonts against the runtime: use the provided font-discovery tool (or `fc-list`, or whatever font catalogue is present) to list actually installed families. Mark a font `available: true` only when it is installed and the renderer will use its real metrics — not merely because `theme1.xml` declares it.
2. Lay out with the declared theme fonts. When a requested font is missing, pick one explicit fallback instead of letting the renderer substitute silently; record `requested`, `available`, `resolved` (the family actually used), `fallback_reason`, and affected slide numbers in `font-availability.json`.
3. After export, re-read the exported PDF and list its embedded font families (`pdffonts <output>.pdf`; if poppler-utils is absent, reuse the stdlib-only extractor inside `scripts/validate_delivery.py` or the runtime's PDF tool). Compare each requested family against the embedded families. Store the actual embedded families as `pdf_embedded` and set `pdf_substituted: true` whenever a requested family is absent from the PDF.
4. A `pdf_substituted: true` result must never stay silent: fill `fallback_reason`, the resolved fallback family, and `affected_slides`, then re-check overflow and alignment against the fallback's different metrics. An exported PDF whose fonts differ from the declared theme without a recorded reason is a defect, not a pass.

## Figures, tables, and references

Preserve source figure identity. Embed actual visuals with working relationships, not broken external links. Fit each figure with uniform `contain` scaling by default: `scale=min(target_width/source_width,target_height/source_height)`. Crop only when requested or necessary and record the crop rectangle. Keep axes, legends, labels, and panel letters legible. Never stretch non-uniformly.

Use editable tables for tabular comparisons where practical. Match every figure/table number and in-text reference to the claim ledger. Broken sources remain explicitly unresolved; do not redraw scientific data from imagination.

`figure-metrics.json` records each visual's slide, source, source dimensions, target box, scale, crop, aspect-ratio error, and status. Flag any nonzero unintended aspect-ratio error or missing visual.

## Geometry, image, and whole-deck integrity

Verify the rendered deck as measurable facts, not impressions.

1. **No overlap and no clipping.** Give text and figures disjoint regions on every slide. After layout, check the rendered bounds of each shape: a figure must not cover text, a long title or caption must not spill past the safe margin, and a grouped graphic must not drift out of the canvas after scaling. Resolve overflow by rewriting or splitting before reducing font size, and never below the readable floor.
2. **One canvas ratio everywhere.** Record the template's slide size, then confirm the PPTX slide size, the exported PDF page size, and every PNG's pixel dimensions all share that single aspect ratio. A PDF page or PNG whose ratio differs from the deck is a defect, not a pass.
3. **Every embedded image decodes and stays legible.** Re-open each embedded media part and decode it fully — a truncated or unreadable PNG/JPEG counts as a missing image. Confirm the image is the correct source (byte-level or perceptual match, not a same-size mirror or a silently re-encoded copy), its aspect-ratio correction is a finite number, and its effective resolution stays above the legibility floor for its target box.
4. **Nothing is hidden or duplicated.** No key text with zero size, no body placeholder bound twice on one page, and no body text silently lost when a table or figure is inserted. Walk every slide top-to-bottom in playback order and confirm the visible text matches the claim ledger.
5. **Whole-deck evidence and sources stay closed.** Every slide has a locator entry in the evidence map (per-page coverage, no gaps). Every cited source is registered in the source list — never cite an unregistered source. Re-export after the final edit so the delivered PDF is never stale relative to the PPTX.

A deck whose geometry, images, or whole-deck records do not re-derive cleanly is a defect to repair before delivery.

## Whole-deck and export verification

Check title baselines, footer/page numbers, margins, font tiers, colors, figure treatment, notes, and evidence on every slide. `batch-consistency.json` records the expected rule, per-slide observations, failures, and repairs. `change_records` identify all scientific or layout changes.

Export deterministically with a headless renderer and an isolated profile (a shared or default LibreOffice profile often throws `DeploymentException` and silently loses the export). Use this pattern:

```sh
soffice --headless -env:UserInstallation=file:///tmp/lo_profile_<case_id> \
  --convert-to pdf --outdir /app/output /app/work/presentation.pptx
```

Give each case a fresh `file:///tmp/lo_profile_<case_id>`, and if `DeploymentException` or a zero-byte PDF appears, retry once with a brand-new directory — never reuse a crashed profile. Compare PPTX page count with PDF and PNG counts, and confirm the PDF's document title and bookmarks match the deck's title page and results-page headings; a missing title, a truncated first bookmark, or a page-count mismatch is a defect. open/parse every output and reject corrupt or blank previews. Record renderer/version, the exact command, font and image findings, per-slide comparison, output paths, and `status` in `render-report.json`. Record each attempt, error, recovery, retained artifact paths, and final status in `export_status.json`. If export cannot complete, keep the editable deck and honest failure state with whatever artifacts did succeed.

Run `python3 scripts/validate_delivery.py /app/output` (or the actual output directory) after every material revision. The checker proves template inheritance mechanically: it re-reads the saved `.pptx` and, per slide, resolves the real `slide -> slideLayout -> slideMaster -> theme` chain, checks each slide placeholder against its layout, and cross-checks `template-audit.json` declarations against the real chain. A checker pass still covers structural contracts only; visually inspect the full contact sheet and repair remaining issues.

## Final result

In `result.json`, link the actual editable deck, PDF, previews, audits, and trace/log paths. List sources and locators, uncertainties, change records, and any partial explanation. Verify case id, contract fields, file existence, real previews, and complete slide coverage before finishing.
