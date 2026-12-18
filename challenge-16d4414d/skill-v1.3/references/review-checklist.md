# Review checklist (normative)

Six required check categories. Every finding must name one `type` from the list on the right and at least one locator for the claim and one independent locator for the evidence.

| # | Category | Required evidence | Finding `type` values |
|-|-|-|-|
| 1 | Factual consistency | the two conflicting statements, both located | `事实错误` |
| 2 | Citation support | the citing sentence and, when supplied, the cited passage | `引用不支持` |
| 3 | Evidence sufficiency | claim sentence + what the result/table actually shows | `证据不足` |
| 4 | Method design | objective sentence + method sentence | `方法不匹配` |
| 5 | Reported statistics | prose sentence + the table/figure/estimate it refers to | `统计解释不一致` |
| 6 | Reasoning chain / section transitions | premise locator + conclusion locator | `推理跳跃`, `跨章节不一致` |

Coverage states: `checked` · `partial` · `待复核` · `未检查`. A category with no supplied evidence is never `checked`.

Required fields per finding: `id`, `type`, `severity`, `status`, `claim_id`, `location{file,page?,section,excerpt}`, `basis`, `evidence[]`, `validation_notes`, `recommendation`, `revision_cost`, `confidence`.
