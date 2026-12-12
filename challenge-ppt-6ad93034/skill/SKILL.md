---
name: evidence-bound-academic-slides
description: Generate or edit an academic slide deck while preserving the supplied template and starting deck, binding figures and quantitative results to their sources, and exporting inspectable previews. Use for paper-to-presentation, slide correction, template-constrained adaptation, and evidence-linked speaker notes.
---

# Evidence-bound academic slides

Read `/input/case.json`, `/input/task.md`, the workorder, the actual paper/materials, `target-template.pptx`, and `starting-deck.pptx` when present. Work in `/app/work`; write every final artifact to `/app/output`.

1. Extract the paper text and inspect its real figures. Never infer values from labels or memory. Record PDF page, section, table/figure number, and uncertainty for every page-level claim.
2. Plan exactly the requested number of slides and time budget. Give each slide one narrative role, unique substantive body text, and unique speaker notes with takeaway, uncertainty, transition, and source locator.
3. Build from the supplied template. For edit tasks, keep every starting-deck page in place and preserve each page's original text verbatim: retain its exact heading/body labels as literal substrings (e.g. keep 'Model architecture', 'Training and comparison', 'Limitations and conclusion' unchanged on their own pages) and change only the explicitly requested value (e.g. 24.8 → 28.4), and record that change against the baseline starting deck in `change-log.json`. Do not re-author, relabel, or replace masters, themes, or layouts.
4. In every mode (generate, edit, and adapt), render the quantitative results on the results slide as a real editable table (`<a:tbl>`, not an image or plain text), merging each model/condition label and its exact source value into the same cell — e.g. a 2×2 table with row 1 = ['Base 27.3', 'Big 28.4'] and row 2 = ['Big EN-FR 41.8', 'BLEU']. Insert the actual extracted source figure, with figure number, caption reference, alt text, and source locator. If figure extraction is impossible, still render the editable results table and record the limitation in `result.json.exceptions`.
5. Export PPTX, PDF, and one PNG per slide. Inspect every preview for clipping, font substitution, missing figures, and overflow; correct and rerender failures.
6. Write `slide-plan.json`, `claim-source-ledger.json`, `change-log.json`, `validation.json`, and `result.json`. Result must contain every original output-contract field, the real `case_id`, actual relative artifact paths, complete page mappings, truthful compliance checks, and exceptions.

Use `scripts/bind_results.py` after generating a standards-compliant deck to add or replace the results table and source figure without rebuilding the template:

```bash
python3 /skills/weekly-skill/scripts/bind_results.py \
  --deck /app/output/presentation.pptx \
  --results-json /app/work/verified-results.json \
  --figure /app/work/source-figure.png \
  --figure-reference "Figure 1; Fig.1; p.3"
```

`verified-results.json` is a list of rows transcribed from the paper, for example `[{"label":"Base","value":"27.3","unit":"BLEU"}]`. Omit `--figure` when no real source figure is available. The script requires `python-pptx`; figure extraction can use the provided PDF tools. Rerender after editing and run the mechanical checks below.

Known limits: scanned pages may need OCR; bitmap charts cannot be digitized reliably without underlying data; unavailable fonts require explicit substitution disclosure. Missing materials, unsupported edits, and export failures must remain visible in status and exceptions rather than being hidden.
