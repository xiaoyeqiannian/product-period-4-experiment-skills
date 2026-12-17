# challenge-7c37626c — 公式解析与数学推理（2026-12）

Public submission for Bohrium Playground 玻尔 AI 产品挑战赛 2026-12 edition,
track 文献阅读, challenge `challenge-7c37626c`:
**公式解析与数学推理** (A Skill for Parsing, Explaining, and Checking Equations in Papers).

- Skill directory: [`skill/`](skill/)
- Entry point: [`skill/SKILL.md`](skill/SKILL.md)
- Submission summary: [`skill/SUBMISSION.md`](skill/SUBMISSION.md)
- Usage / dependencies / limits: [`skill/README.md`](skill/README.md)
- Synthetic walkthrough: [`skill/references/example.md`](skill/references/example.md)
- Synthetic base-vs-Skill benchmark: [`skill/references/benchmark-cases/observed-report.json`](skill/references/benchmark-cases/observed-report.json)
- Checklist: [`skill/references/formula-checklist.md`](skill/references/formula-checklist.md)

The Skill turns supplied paper formulas (publisher XML/MathML, derived formula
subsets, plain-text equations) into structure-preserving LaTeX with source
locators, a provenance-tagged symbol ledger, a derivation that replays only what
the source reports, and domain/unit-aware numeric verification. It also includes
a strict result validator and a labelled synthetic benchmark. No formal case
answers, credentials or binaries are included.

See [`skill/SUBMISSION.md`](skill/SUBMISSION.md) for the 好任务 / 好作品 / 好效果 summary.
