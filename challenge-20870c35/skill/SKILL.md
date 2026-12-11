---
name: academic-presentation-content-organization
description: Organize supplied research material into a defensible, evidence-mapped academic presentation. Produces a claim-led slide sequence, per-slide source locators, speaker notes that do not restate the slide, a template-compliant editable deck plus real rendered PDF/PNG previews, and an honest run record. Use for paper-to-talk restructuring, seminar/defense/review planning, and evidence-auditable content organization.
---

# Academic presentation content organization (source → claim → evidence → talk)

Turn supplied research material into a talk a second person can deliver and audit.
Organize only what the sources actually say: never invent results, rewrite the paper,
draw new scientific figures, or replace supplied evidence with fabricated numbers.

The organizing spine is a **decision arc**, not the paper's section order:

> audience decision → research question / gap → approach → one result per slide →
> limitations → takeaway → backup / Q&A slides

## 0. Resources shipped with this Skill

- `references/slide_evidence_schema.md` — the fixed per-slide record schema and locator rules.
- `references/output_contract.md` — how to preserve `case_id` and every `output_contract`
  field verbatim, and how to report `status` / `uncertainties` / `change_log`.
- `scripts/build_presentation.py` — executable PPTX/PDF/PNG builder. Give it the case directory and a source-grounded JSON plan; it embeds substantive speaker notes in editable PPTX slides, exports with LibreOffice, renders every PDF page with `pdftoppm`, and writes the final `result.json`. With unreadable or missing sources and no plan it writes a complete honest `failed` result plus `DIAGNOSTICS.md` instead of a fabricated deck.
- `scripts/validate_slide_evidence.py` — dependency-free checker for a `slide-evidence.json`:
  one claim per slide, at least one precise locator per slide, notes that are not a copy of
  the slide text, and a timing total within the stated budget. Exits non-zero and prints each
  violation instead of pretending the plan is valid.
- `scripts/check_deliverable_formats.py` — dependency-free checker that the declared delivery
  is real, not named: every `output_contract` field is covered by `result.json`, and each
  declared artifact is checked by content (PDF has a page object, OOXML is a real zip package
  with its core part, PNG has real dimensions, JSON parses).
- `examples/slide-evidence.example.json` and `examples/invalid.example.json` — a clearly
  labelled synthetic invocation and a deliberately invalid one. They are interface examples,
  never a case answer.

## 1. Inputs, authority, and boundaries

Read `/input/task.md`, `/input/case.json`, every mounted source file, any supplied
template / starting deck, and `environment/resources.yaml` when present. The actual PDFs,
figures, tables, equations, stated audience, duration, slide limit, and output contract are
the only factual authority. Do not infer content from filenames, domain labels, or prior
knowledge. Work under `/app/work`; write final artifacts under `/app/output`.

If a requested source is missing or unreadable, list its path and the error, continue with
the readable sources, and mark every affected claim `unverified`. Never silently drop a
required output-contract field.

## 2. Runtime contract first

1. Parse `/input/case.json` and record `case_id` and every key under `output_contract`
   verbatim. Write an early honest `result.json` with those fields and `status`.
2. Inventory inputs: relative path, SHA-256, type, readable-or-not, and the extracted
   audience, duration, slide limit, required formats, and template constraints.
3. If the contract requires an editable deck plus a rendered preview, plan for both; if a
   renderer or template is unavailable, still emit the editable plan and mark the render
   `partial` with the exact missing dependency.

## 3. Build a source-grounded argument map

Work through the sources in document order and extract: research question, gap,
hypothesis/objective, method, dataset/sample, key findings, limitations, and conclusion.
For every candidate fact, figure, table, or paragraph keep a precise locator
(page / section / figure / table / caption / paragraph id). Preserve numbers, units,
uncertainty, comparison direction, baseline, sample size, and conditions exactly.

Before writing slides, build a compact keep/backup/omit decision table:

`item_id, source_locator, audience_need, claim_supported, decision, reason`

Keep only items that answer the stated question or prevent a predictable misunderstanding.
For every omitted high-salience item, state the reason so the tradeoff is reproducible.

## 4. Map claims to slides, one claim per slide

For each slide produce:

`slide_number, title, claim, audience_need, visual_or_text, talk_time_seconds, sources, speaker_notes`

- The title states the slide's claim, not a topic label.
- Exactly one answerable main claim per slide.
- Every slide — including title, agenda, and takeaway — carries at least one source locator.
- Do not cite a figure or number that was not inspected; mark it `unverified` instead.
- `speaker_notes` explain the transition, the emphasis, and the backup evidence. They must
  not merely repeat the on-slide text.
- Allocate `talk_time_seconds` before writing prose; the total must be within the stated
  duration. Expand acronyms on first use; match causal verbs to the evidence type.

## 5. Respect the template and keep it editable

Fit content into the supplied template's placeholders, font hierarchy, color, and footer
rules. Handle long titles, multi-panel figures, and large tables by moving secondary detail
to backup slides rather than shrinking text below legibility or letting text overflow.
Preserve the master/layout: do not repaint the deck's theme. Keep the source deck editable
and record the template path and version in the run record. When a case includes a `.pptx`
template or starting deck, the builder loads that file, retains its masters, layouts, theme
and page dimensions, replaces its old slides with the grounded plan, and records the source
in `template_source`; without one, it uses the built-in 16:9 layout.

## 6. Evidence map and reverse audit

Write `/app/output/slide-evidence.json` as an array of records:

```
{ "slide_number", "title", "claim", "sources": [{"source_id", "locator"}],
  "visual", "notes", "audience_need", "talk_time_seconds", "checks" }
```

Then run a reverse audit from each slide claim → decision table → precise locator.
Flag orphan claims, duplicated claims, and slides whose visual does not test the title
claim. Resolve flags before finalizing; list any unresolved flag in `uncertainties`.

## 7. Build, render, and deliver honest status

After writing the grounded plan as `/app/work/presentation-plan.json`, invoke:

```
python3 /skills/weekly-skill/scripts/build_presentation.py \
  --case /input --plan /app/work/presentation-plan.json --output /app/output
```

The builder requires `python-pptx`, `pdftotext`, LibreOffice (`soffice`), and `pdftoppm`. Inspect its exit status and stderr; if rendering fails, preserve the PPTX and plan, diagnose the failed stage, and mark the result partial. For unreadable or missing sources invoke it without `--plan` to produce the complete failed contract and reproducible diagnostics.

Write under `/app/output`:

- `result.json` — original `case_id`, every original `output_contract` field verbatim, paths
  to all artifacts, `status` (`complete` / `partial` / `blocked`), `sources`,
  `uncertainties`, `change_log`, `validation_notes`.
- `slide-evidence.json` — the machine-readable evidence map (schema above).
- `presentation-plan.md` — the editable slide-by-slide content and speaker notes.
- The editable deck and its real rendered PDF/PNG previews when the contract requires them.

Use `partial` when a required artifact or render check is unavailable and name the missing
dependency. Use `blocked` only when inputs cannot be read or no meaningful editable output
can be produced. Never fabricate citations, results, previews, official scores, or
benchmark output.

## 8. Self-check before delivering

Run both validators and require exit 0:

```
python3 scripts/validate_slide_evidence.py /app/output/slide-evidence.json
python3 scripts/check_deliverable_formats.py /app/output/result.json --outputs /app/output
```

Then verify by inspection: slide count and timing total within the contract; every contract
field present; every slide has a locator; speaker notes add information; the deck opens and
the previews are real files of the declared format. Record the checks and their results in
`validation_notes`.

## Minimal invocation example (illustrative only, not a case answer)

Input: `/input/task.md`, `/input/case.json`, and a supplied paper PDF plus a `.pptx` template.
Invoke this Skill; read the inputs, build the argument map and decision table, write the
slide plan and evidence map, build the editable deck, render previews, run both validators,
and write `result.json` preserving `case_id` and the full `output_contract`. The example in
`examples/` is illustrative; it must not be copied into a formal result.
