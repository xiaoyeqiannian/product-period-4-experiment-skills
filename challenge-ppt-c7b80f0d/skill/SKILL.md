---
name: research-paper-to-presentation
description: Convert a research paper and an organizer-supplied slide template or starting deck into an editable academic presentation with a claim-led slide sequence, page-level evidence mapping, distinct speaker notes, and real render validation. Use when asked to turn a paper or research material into PPTX, slides, or an academic talk.
---

# Research Paper to Editable Presentation

## Runtime and inputs

Read `/input/task.md`, `/input/case.json`, every supplied paper/template/starting deck, and `environment/resources.yaml` before choosing a workflow. Use the actual paper as the factual source; never infer scientific content from a filename or domain label. Work under `/app/work` and write deliverables under `/app/output`.

Copy `case_id` and every field required by the original `output_contract` into `/app/output/result.json`, including JSON Schema `required` fields. Declare the main PPTX/PDF through `artifact_paths`, `artifacts`, or `outputs`. Contract-required main-artifact names and paths take precedence over the conventional names below. Always retain the canonical helper files (`source-ledger.json`, `slide-evidence.json`, `layout-audit.json`, `render-report.json`, `change-record.json`, and `validation-report.json`) for reproducible checking; if the original contract requires a different helper name, provide that contracted copy as well rather than silently omitting either. Do not submit prepared answers or claim that a local check is an official score.

Within the 900-second budget, save an honest partial `result.json` as soon as the input inventory exists, then improve it incrementally. Use installed tools and supplied resources only; record actual versions rather than assumed ones.

## Procedure

1. **Inventory, preflight, and preserve inputs.** Assign each source a stable ID and record relative path, SHA-256, format, page count when available, and editability. Run `scripts/preflight.py --input /input --output /app/output/preflight.json` before drafting. Identify the paper, actual template/starting deck, audience, talk duration, slide limit, required software, and export contract. The preflight must distinguish encrypted/corrupt or scanned PDFs, missing fonts, absent or placeholder-deficient templates, page limit conflicts, and unavailable renderers using `status=ok|degraded|blocked`, with detected facts, fallback, and unresolved findings. Never silently substitute a default theme or claim that a blocked render passed.
2. **Build an atomic source ledger before drafting slides.** Read `references/evidence-and-layout-workflow.md` and create `source-ledger.json`. Extract the research question, claimed contribution, method, key quantitative/qualitative results, limitations, and conclusion as separately addressable evidence units. Each unit needs a stable `evidence_id`, source, precise locator, short verbatim quote, attribution, evidence type, and support statement. Preserve numbers, signs, units, sample sizes, method names, conditions, and uncertainty. Distinguish the authors' results from cited work and empirical results from schematic illustrations; never invent a quote.
3. **Design a claim-led narrative.** Follow the required slide count and audience. One slide should communicate one main claim, not merely one source section. Cover the problem, why it matters, method, the strongest supporting results, limitations, and takeaway unless the task specifies another structure. Write the page plan described in the reference, ordering claims by the argument rather than PDF section order. Keep supporting detail subordinate to the paper's actual contribution; do not turn the abstract into a sequence of dense paragraphs.
4. **Bind every slide to exact evidence units.** Create `slide-evidence.json` before final rendering. Each slide entry must contain `slide_number`, `claim`, `sources`, and `notes`. Every source must name a `source_id`, `evidence_id`, and `locator` matching one ledger item; add `figure`, `table`, `section`, or `page` when applicable and a short `supports` explanation. Bind every visible numeric value, unit, method name, comparison direction, and figure identity to its source locator on the same slide; deck-level presence does not validate a local claim. For each comparative claim, record its supported direction in the ledger's `comparison` field. For every cited figure or table, record its exact identity in the ledger's `figure` or `table` field (for example, `Figure 2`) and keep that identity visible on the same slide; the checker rejects a wrong or missing figure/table number even when the evidence JSON still names the right one. For every evidence unit whose `attribution` is not the paper's authors, record a short visible `attribution_cue` such as `Prior work` or `Smith et al.` and include that exact cue in the slide claim or source `supports` text as well as on the visible slide; never present cited work as `our` result. Run `python3 /skills/weekly-skill/scripts/check_fidelity.py --ledger /app/output/source-ledger.json --evidence /app/output/slide-evidence.json --deck /app/output/presentation.pptx --report /app/output/fidelity-report.json`, preserve signs, units and conditions, and inspect every reported mismatch against the paper. The checker reads the actual visible PPTX text on each numbered slide; fixing only `slide-evidence.json` does not clear a visible-slide mismatch. Audit both claim-to-evidence and evidence-to-claim. A title or agenda slide may cite the paper title/abstract, but may not have an empty source list. Never cite a figure that was not inspected.
5. **Use the real template and keep editing possible.** Apply the supplied master/layouts, placeholders, theme, footers, and starting deck when present. Do not replace the template with a new default theme. Use native editable text and shapes and reusable extracted figures; do not flatten each finished slide into one screenshot. Keep source figures and captions distinguishable from added interpretive callouts. Respect the slide limit and keep body text readable without extreme automatic shrinking.
6. **Write notes that add value.** Speaker notes must not repeat the visible bullets verbatim. Include the talk transition, emphasis, timing cue where useful, and backup evidence for likely questions. Store notes in the PPTX notes structure and copy the same notes text into each evidence entry so the fidelity checker can verify the native-to-evidence binding. A notes entry in JSON does not substitute for the actual PPTX notes part. The checker also rejects native notes that reproduce the full visible text of a substantive slide; short quoted cues within otherwise additive notes are allowed.
7. **Audit the native deck, then render and inspect it.** Run the layout audit on the actual PPTX, fix text-bearing shapes outside the slide, explicitly tiny text, and excessive autofit shrinkage, then rerun it:

   ```bash
   python3 /skills/weekly-skill/scripts/audit_pptx.py --deck /app/output/presentation.pptx --report /app/output/layout-audit.json
   ```

   Open the PPTX with an available Office-compatible renderer, export PDF, and create page PNG previews. Inspect all pages for wrapped-text overflow, clipping, font substitution, unreadable text, wrong figure references, broken aspect ratios, missing notes, and template/footer loss; the native audit does not detect all of these. Iterate on the actual source, rerun the audit, and re-render. If rendering is unavailable, retain the editable PPTX and passing native audit, mark the render check `not_verified` and result `partial`; never fabricate a preview or successful check.
8. **Validate, compare, and close honestly.** Run:

   ```bash
   python3 /skills/weekly-skill/scripts/validate_delivery.py --output /app/output --case /input/case.json
   ```

   Review `validation-report.json`, `preflight.json`, and `fidelity-report.json` alongside scientific source comparison and visual inspection. For development evaluation, follow `references/ab-validation.md`: use the same inputs, template, page limit, software and task model for base and Skill arms, retain native traces and per-page outputs, and record durations and human modification counts. A passing mechanical check does not certify scientific or visual quality. Fix concrete failures, then freeze the deliverables and record changes.

## Output contract

Deliver the following canonical helper files and conventional main artifacts, subject to the original-contract precedence and dual-copy rule above:

- `result.json`: `case_id`, `status` (`complete`, `partial`, or `blocked`), main artifact paths, sources, uncertainties, template/software/font versions, change records, and every original `output_contract` field.
- `presentation.pptx`: editable slides using the supplied template and containing speaker notes.
- `presentation.pdf` and `previews/`: real exported PDF and per-page images when a renderer is available.
- `source-ledger.json`: atomic inspected evidence units with exact quotes, attribution, and source locators.
- `slide-evidence.json`: one evidence-and-notes record per slide, linked to ledger items by `evidence_id`.
- `layout-audit.json`: native PPTX geometry, explicit font-size, and autofit findings from the bundled audit.
- `render-report.json`: actual renderer/version, fonts/template checks, page-by-page findings, and unresolved issues.
- `change-record.json`: source-to-output transformations, corrections, and blocked changes.
- `validation-report.json`: generated by the bundled checker.

Use `partial` when a required artifact or check is missing and explain exactly what remains. Use `blocked` when the source cannot be read or no editable result can be produced. Never silently drop an original contract field.

## Minimal invocation example

Illustrative input only: `/input/case.json`, `/input/paper.pdf`, `/input/template.pptx`, with a requested 8-slide, 10-minute research talk. Invoke this skill with that task. An illustrative result contains `presentation.pptx`, eight ledger-linked entries in `slide-evidence.json`, `source-ledger.json`, a passing `layout-audit.json`, real previews when rendering is available, and `result.json` with `case_id` copied from the input. This example is not an organizer case or a claimed test result.

## Scope and maintenance

This skill converts supplied research into presentations; it does not invent findings, perform unsupported literature review, polish the paper, or design unrelated scientific graphics. Keep the checker dependency-free (Python 3 standard library). Update both this document and the checker when the delivery schema changes.
