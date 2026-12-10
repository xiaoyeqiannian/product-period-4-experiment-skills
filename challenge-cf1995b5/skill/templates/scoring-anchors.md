# Scoring anchors (reusable quality anchors)

> **What this is.** Concrete "what good looks like" anchors mapped to the public
> scoring dimensions of this challenge (full score 100 plus a GitHub-link bonus of
> up to 5). Use these (a) while generating to raise a plan above "textbook table of
> contents" quality, and (b) before selecting a candidate, as a self-review lens.
> Anchors are drawn from the published rubric and the six element areas; they are
> not a hidden grader and do not replace `scripts/validate_plan.py` (machine gate)
> or `references/validation-checklist.md` (manual gate).

Legend: **A** = anchor reached (high confidence), **B** = partial, **C** = the
generic-plan failure mode the rubric explicitly names.

## 实际效果 (40) — does the plan really execute, and is it correct?

| Anchor | A (strong) | B (acceptable) | C (failure mode) |
|--------|-----------|----------------|------------------|
| 任务完成度 (15) | Objective turned into a schedulable, executable SOP with per-step quantities/devices/durations and a decision rule. | Objective → a concrete plan, but some steps stay generic. | Objective restated; steps are "prepare sample → control → detect → analyze". |
| 结果正确性 (15) | Hypothesis falsifiable; variables match measurement & unit; controls each remove a named confounder; parameters within device/reagent bounds; citations/specs real. | Mostly correct but one variable lacks a unit or one control is untyped. | Variables have names only; only a blank control; parameters lack range/unit; fabricated specs. |
| 结果完整性 (5) | Six elements (hypothesis/variables, controls, equipment/materials, time/cost, parameter ranges, risk/exception) all present and filled. | Five of six present. | Missing > one element. |
| 结果可核验性 (5) | Version + parameter source + gold standard + run record (check reports) allow independent reproduction. | Sources listed but locators coarse. | No version/source/run record; prose only. |

## 使用增益 (25) — does loading the Skill beat the base Agent?

| Anchor | A | B | C |
|--------|---|---|---|
| 质量增益 (15) | On the same input the Skill's plan is measurably more correct/complete/executable than a no-Skill baseline. | Improvement is visible but not isolated to the Skill. | No visible improvement over base. |
| 效率增益 (5) | Fewer formation iterations / manual fixes / review round-trips. | Some reduction, not quantified. | Same or more rework. |
| 增益可验证性 (5) | Fair, same-input comparison with a fixed rubric/whiteboard and retained records. | Comparison described but not reproducible. | No comparison, or self-authored synthetic arms claimed as evidence. |

## 创新增益 (15) — a capability the base Agent lacks

| Anchor | A | B | C |
|--------|---|---|---|
| 新增能力 (5) | Parameters pruned by device range & budget; control setup back-derived from the objective; risk plan + alternative path generated. | One such capability present. | None — generic process only. |
| 方法改进 (5) | A real change in how objective→hypothesis→variables→controls→parameters→resources is produced (e.g. constraint-first generation). | Incremental prompt tweak with modest effect. | No method change. |
| 创新证据 (5) | Evidence of the boundary/value vs. a no-Skill baseline or existing space. | Claim made, no evidence. | No claim. |

## 可靠体验 (10) — can a user trigger it and trust it runs?

| Anchor | A | B | C |
|--------|---|---|---|
| 调用与易用性 (3) | Clear trigger (frontmatter name/description), a documented run, and the user can tell whether the output is usable. | Usable but under-documented. | No clear entry point. |
| 运行稳定性 (4) | Stable output across protocols, resource conditions, and repeats. | Stable on the happy path only. | Breaks on variation. |
| 异常处理 (3) | Missing input, constraint conflict, unavailable dependency, and uncertain content are each detected with a concrete disposition. | Some dispositions, others silent. | "be careful" only. |

## 生态贡献 (10) — can others reuse it?

| Anchor | A | B | C |
|--------|---|---|---|
| 文档完整性 (3) | Input list, output structure, dependencies, example, scope, limits, maintenance all present. | Most present. | Sparse. |
| 资源可复用性 (4) | Protocol template, parameter-table template, control checklist, and scoring anchors are ship-ready and reusable. | One or two reusable artifacts. | None beyond the Skill itself. |
| 分享推广价值 (3) | Shareable worked case(s) + checklist + practical lessons. | Case or checklist present. | Nothing to share. |

## Six element anchors (the failure mode the task calls "textbook table of contents")

1. **假设与变量** — A: hypothesis falsifiable, variables have measurement+unit+range, confounders named. C: "investigate X" with unnamed variables.
2. **对照组** — A: blank/negative **and** positive/negative or dose-gradient, each tied to a confounder. C: one blank control only.
3. **设备材料** — A: device model/range, consumable spec, reagent info, replaceable vs non-replaceable. C: "appropriate instrument".
4. **时间成本** — A: step durations, parallel relations, sample count, itemized budget vs total. C: no time/budget.
5. **参数范围** — A: parameter + unit + allowed range + exceed-range action + basis. C: parameter without unit/range.
6. **风险和异常** — A: failure mode + observable trigger + stop point + alternative. C: "pay attention to safety".

**Use rule.** A candidate scoring **C** on any 实际效果 anchor is not selectable
without a documented repair; a candidate scoring **B** should be revised on the
weakest anchor before final selection. This is a quality lens, not a scored gate —
the deterministic gates remain `scripts/validate_plan.py` and
`scripts/check_arithmetic.py`.