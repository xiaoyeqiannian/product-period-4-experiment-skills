# Review checklist (normative)

Six required check categories. Every finding must name one `type` from the list on the right and at least one locator for the claim and one independent locator for the evidence.

| # | Category | Required evidence | Finding `type` values |
|-|-|-|-|
| 1 | Factual consistency | the two conflicting statements, both located | `事实错误` |
| 2 | Citation support | the citing sentence and, when supplied, the cited passage that is supposed to support it | `引用不支持` |
| 3 | Evidence sufficiency | claim sentence + what the result/table actually shows | `证据不足` |
| 4 | Method design | objective sentence + method sentence | `方法不匹配` |
| 5 | Reported statistics | prose sentence + the table/figure/estimate it refers to | `统计解释不一致` |
| 6 | Reasoning chain / section transitions | premise locator + conclusion locator | `推理跳跃`, `跨章节不一致` |

Coverage states: `checked` · `partial` · `待复核` · `未检查`. A category with no supplied evidence is never `checked`. Use `suggestion` for strengthening with no demonstrated defect.

Required fields per finding: `id`, `type`, `severity`, `status`, `claim_id`, `location{file,page?,section,excerpt}`, `basis`, `evidence[]`, `validation_notes`, `recommendation`, `revision_cost`, `confidence`.

## Locator rules

- A locator always has `file`, `section`, and a verbatim `excerpt`; include `page` when paginated.
- When the source provides them, add `paragraph`, `line`, `table`, `figure`, `equation`, or `column`.
- When evidence comes from a table or figure, include the table/figure number in the locator (for example `"table": "Table 1"`) and in the excerpt when the caption makes the hit unique. If two tables contain the same numbers, the excerpt alone is ambiguous — add the table number or extend the excerpt until it matches once.
- Keep quotation marks, negation, qualifiers ("only", "not", "up to"), and scope words ("in this subgroup") inside the excerpt; a trimmed excerpt that reverses the author's stance is a false positive.
- Never cite a chapter name alone, and never paraphrase in the `excerpt` field.

## Checking discipline

- A finding needs two located sides: the claiming sentence and the supporting or conflicting evidence (or the explicit absence of the promised analysis, located by the promise).
- Distinguish check categories: a reporting contradiction is not an ethics issue; a missing citation source is `待复核`, not `引用不支持`.
- Compound sentences can hold independent claims: check each assertion; when two independent defects share a sentence, give them separate findings (each with its own locator and basis).
- Do not merge duplicates: if the same defect recurs in several sections, report the primary locator once and list the other occurrences in the recommendation.
- A disclosed limitation in Discussion does not make an unsupported abstract/conclusion claim acceptable; check the abstract separately.
- Intentional designs are not defects by themselves: a non-significant result is not evidence of equivalence; subgroup significance does not prove a between-group difference without an interaction test; "necessary" is not "sufficient"; "not reported" is not "not performed".
- A conflict between two statements inside the supplied manuscript (methods vs caption, design vs analysis, abstract vs body) is `已确认`; only which side is factually correct may be `待复核`, recorded in `validation_notes`/`uncertainty`.
- A cited table, figure, appendix, or section that is not supplied is recorded both as a finding (`证据不足` or `跨章节不一致`, primary locator on the citing sentence) and in `uncertainty`.
- Bind each finding and revision to the smallest disputed assertion; calibrate severity from the manuscript's own objective alone, never from a companion manuscript in the same batch.
- When the task asks for a revised abstract, deliver a complete directly replaceable abstract text that keeps independently supported conclusions and marks uncertain values with the evidence condition needed to settle them.
