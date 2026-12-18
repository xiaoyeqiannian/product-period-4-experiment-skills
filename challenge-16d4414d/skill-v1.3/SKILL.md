---
name: manuscript-logic-argumentation-review
version: 1.1.0
description: Perform a reproducible, evidence-linked review of a supplied scientific manuscript's claims, evidence, reasoning, statistics-as-reported, and cross-section consistency. Return only findings that can be checked against the supplied material, with exact locators, severity, actionable revisions, uncertainty, and an honest coverage record. Use when the task asks for a logic / argumentation / claim-evidence audit of a provided manuscript, PDF, or extracted full text.
---

# Manuscript Logic and Argumentation Review

## Purpose and boundaries

Use this Skill when the task asks for a logical and argumentative audit of the supplied manuscript and related case materials. Read the actual files. Do not infer content from filenames, subject labels, memory, or a prewritten answer.

Review claim strength, evidence support, reasoning validity, method-to-question fit, reported statistical interpretation, citation-to-claim fit when the cited material is supplied, and links between abstract, introduction, methods, results, and discussion. Do not turn the task into copy-editing, plagiarism detection, reference-style checking, reanalysis of raw data, journal selection, or a generic summary.

A finding is publishable only when an independent reviewer can locate the manuscript passage and understand the comparison or missing link. If a source, full citation, data, or section is unavailable, record `待复核` or `未检查` instead of guessing.

Complete supporting resources ship with this Skill and are normative:

- `references/review-checklist.md` — the six required check categories and the exact fields each finding must carry.
- `references/severity-rubric.md` — the four severity levels, their observable triggers, and the `revision_cost` vocabulary.

## When and how to invoke

- Trigger: `/input/case.json` (and `/input/task.md`) exist, or the user hands over a manuscript and asks to "审查逻辑/论证/主张—证据/引用是否支持/跨章节是否一致".
- Required: the actual manuscript file(s). Never proceed on a title or abstract alone.
- Optional: the cited sources or data appendix; compare them only when actually supplied.
- Steps: (1) read `/input/case.json` for `case_id` and `output_contract`; (2) inventory the material (step 1 below); (3) run the review procedure A–F; (4) write `/app/output/result.json` per the output contract; (5) run the self-check before returning.

## Required inputs and first pass

1. Read `/input/case.json` and the task file. Preserve the exact case identifier and the case's `output_contract`.
2. Inventory every supplied manuscript, PDF, text extraction, table, figure, supplement, and cited source. Prefer the original PDF or source artifact over a lossy extraction. Record path, type, pages or identifiers, readability, and access errors.
3. Extract text with page and paragraph/line anchors when possible. For PDFs retain page numbers and stable snippets. Keep tables, figure captions, equations, footnotes, and supplementary sections in the index. If extraction is incomplete or the document is scanned, state that limitation before reviewing.
4. Build a section map and a locator index. A locator must contain at least `file`, `page` when available, `section`, and a short verbatim excerpt. Add paragraph, line, table, figure, equation, or column identifiers when available. Never cite a chapter name alone.

## Review procedure

### A. Build the claim ledger

Extract claims from the abstract, objectives/hypotheses, introduction, methods, results, conclusion, and discussion. Give each claim a stable ID such as `C-001`. For every claim record:

- exact excerpt and locator
- speaker type: `author`, `cited_author`, `hypothetical`, or `unclear`
- claim type: descriptive, comparative, associational, causal, mechanistic, predictive, generalization, or normative
- population, intervention/exposure, comparator, outcome, timeframe, and boundary conditions
- stated certainty and the evidence the manuscript says supports it
- links to methods, results, tables, figures, and references

Do not flag a quotation or explicitly labeled hypothesis as the author's empirical conclusion. If a statement is ambiguous, mark it for review.

### B. Build the evidence ledger

For every relevant result, method, table, figure, citation, and limitation record what it actually establishes, its locator, sample/population, design, measurement, denominator, comparison, uncertainty or effect estimate as reported, and any stated limitation. Distinguish observed result from author interpretation. Do not recompute statistics or invent values. When a supplied cited source is available, compare the cited passage with the manuscript's use of it. Otherwise report citation support as unavailable rather than unsupported.

### C. Run the six audit passes

1. **Claim–evidence fit**. For each material claim ask whether evidence exists, is from the relevant study/source, answers the same population and outcome, and supports the wording's strength. Flag overclaiming, missing evidence, unsupported generalization, and citation mismatch only with both sides located.
2. **Method–question fit**. Compare each objective or hypothesis with the design, sampling, measurement, comparator, timeframe, and analysis actually described. Flag a design that cannot answer a causal or temporal claim, unmeasured constructs, selection or measurement gaps, and outcomes promised but not operationalized.
3. **Reasoning chain**. Represent important arguments as `premise -> intermediate inference -> conclusion`. Check hidden assumptions, jumps, circular reasoning, confounding, alternative explanations, subgroup/ecological fallacies, and correlation/causation language. State the missing premise or alternative explanation and locate the text that makes the jump.
4. **Reported-statistics interpretation**. Check direction, denominator, comparison, uncertainty, multiplicity language, subgroup scope, and whether prose agrees with the reported table/figure. Do not perform a fresh statistical analysis. If the relevant table, estimate, or analysis is absent, mark `待复核`.
5. **Cross-section delivery and consistency**. Make a matrix of introduction promise/objective, methods operationalization, results delivery, and discussion/conclusion claim. Compare abstract with body, text with tables/figures/captions, and methods with results. Report omissions, contradictions, changed populations/outcomes, and scope inflation with both locators.
6. **Fact, citation, and academic-logic boundaries**. Separate a factual contradiction, insufficient support, logical defect, methodological limitation, reporting inconsistency, and improvement suggestion. Academic-ethics or plagiarism conclusions are out of scope unless the task explicitly supplies evidence and asks for them.

### D. Suppress false positives

Before retaining a finding, test whether the passage is an intentional control, a clearly labeled assumption, a quotation or paraphrase of another author, a limitation already acknowledged, a different subgroup/timepoint, or a definition that resolves the apparent conflict. Record the check in `validation_notes`. If unresolved, downgrade to `待复核` and say what evidence would settle it.

### E. Severity and revision

Use the rubric in `references/severity-rubric.md`:

- `critical`: invalidates or reverses a central conclusion, makes the main inference uninterpretable, or prevents reproducibility.
- `major`: materially weakens a central claim, leaves a key objective unanswered, or creates a consequential method/evidence mismatch that requires new analysis, data, or a narrower conclusion.
- `minor`: localized issue that does not change the central conclusion and is repairable by clarification, citation, or a bounded wording change.
- `suggestion`: useful strengthening with no demonstrated defect. Do not present it as an error.

For each finding provide a concrete revision. Name the sentence/paragraph to change, the evidence or analysis to add, the alternative explanation or limitation to acknowledge, or the exact claim-strength reduction. Avoid “加强论证” without specifying what to do. Include `revision_cost` as `wording`, `citation/source`, `additional analysis`, `new data`, or `unknown`.

### F. Coverage and uncertainty

Maintain a checklist over factual consistency, citation support, method design, reported statistics, reasoning chain, and academic-logic/section transitions. Mark each `checked`, `partial`, `待复核`, or `未检查`, with reason and locators. Track truncated text, unreadable pages, unavailable references, missing sections, and inaccessible external sources. Never claim a full review after an extraction or token-limit failure.

## Output contract

Write `/app/output/result.json` and preserve every required field in the input `output_contract`. Add only permitted fields. The result should contain, when allowed:

```json
{
  "case_id": "<exact input case id>",
  "status": "通过|问题|待复核|partial|failed",
  "scope": {"files": [], "sections": [], "limitations": []},
  "source_inventory": [],
  "findings": [
    {
      "id": "F-001",
      "type": "事实错误|证据不足|引用不支持|方法不匹配|推理跳跃|统计解释不一致|跨章节不一致|建议",
      "severity": "critical|major|minor|suggestion",
      "status": "问题|待复核|已确认",
      "claim_id": "C-001",
      "location": {"file": "...", "page": 1, "section": "...", "paragraph": "...", "excerpt": "..."},
      "basis": "具体比较或缺失环节，附证据定位",
      "evidence": [{"locator": {}, "role": "claim|method|result|table|figure|citation|limitation"}],
      "validation_notes": "排除有意对照/假设/转述后的判断",
      "recommendation": "可执行的修改、补证据或降级表述",
      "revision_cost": "wording|citation/source|additional analysis|new data|unknown",
      "confidence": "high|medium|low"
    }
  ],
  "claim_evidence_matrix": [],
  "section_delivery_matrix": [],
  "coverage": [],
  "uncertainty": [],
  "change_log": []
}
```

Use the contract's own field names if they differ. Keep `findings` empty only when the supplied material genuinely yields no supported issue, and explain the search and coverage. For a partial or failed run, save the observed inventory, errors, completed checks, and recovery steps with the valid contract rather than fabricating conclusions.

## Minimal invocation example

This example is illustrative only (labelled rehearsal, not a formal case result).

Input (a supplied manuscript plus its case file):

```
/input/case.json          -> {"case_id": "EX-REHEARSAL-001", "output_contract": ["case_id","status","findings","coverage","uncertainty"]}
/input/manuscript.md      -> "## Abstract ... We randomized 40 samples ... ## Results ... (Table 1: 22 vs 18, p = 0.41) ... ## Conclusion ... treatment clearly caused a significant improvement."
```

Call: load this Skill, read `/input/case.json` and `/input/manuscript.md`, run passes A–F, then write `/app/output/result.json`.

Illustrative output (excerpt):

```json
{
  "case_id": "EX-REHEARSAL-001",
  "status": "问题",
  "findings": [{
    "id": "F-001",
    "type": "统计解释不一致",
    "severity": "critical",
    "status": "已确认",
    "claim_id": "C-004",
    "location": {"file": "manuscript.md", "section": "Conclusion", "excerpt": "treatment clearly caused a significant improvement"},
    "basis": "Table 1 reports p = 0.41 for the 22-vs-18 comparison, which is not significant; the Conclusion states the opposite direction of evidence.",
    "evidence": [{"locator": {"file": "manuscript.md", "section": "Results", "excerpt": "22 vs 18, p = 0.41"}, "role": "table"}],
    "validation_notes": "Not a labelled hypothesis or a quotation; it is the authors' own Conclusion sentence.",
    "recommendation": "Rewrite the Conclusion sentence to remove the causal, significant claim, e.g. 'the treatment group did not differ significantly (p = 0.41)'.",
    "revision_cost": "wording",
    "confidence": "high"
  }],
  "coverage": [{"item": "reported-statistics interpretation", "state": "checked"}],
  "uncertainty": []
}
```

## Failure handling

- Missing or unreadable manuscript: return `status: "failed"` with `source_inventory` entries recording the access error; do not invent findings.
- Scanned / no text layer: run OCR if the environment provides it; otherwise mark every dependent check `待复核` and state the limitation.
- Truncated text or token limit: review the reviewed portion only; set `status: "partial"` and list which sections were not checked.
- Cited source not supplied: report citation support as `待复核` (unavailable), never as `引用不支持`.

## Version and maintenance

- Version 1.1.0. Maintainer: the Skill author. Changelog lives in `change_log` of each result; schema changes must bump the version and update `references/review-checklist.md`.
- No external dependencies, no network calls, no scripts. Pure instruction Skill; the replay model writes the code if needed.

## Self-check before returning

- Every non-suggestion finding has an exact excerpt and at least one independent evidence locator.
- The quoted text matches the supplied artifact and page/table/figure identifiers.
- Author claims are separated from cited views and hypotheses.
- Severity follows the rubric and is not uniformly `major`.
- Recommendations identify a sentence, evidence, analysis, or wording change.
- Coverage states what was checked, partial, 待复核, or not checked.
- The result preserves the real case ID, contract fields, source inventory, uncertainty, and change log.
