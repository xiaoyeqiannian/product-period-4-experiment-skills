# research-data-cleaning

Rule-driven, evidence-first cleaning of scientific tables, packaged as a Skill.

- Main instructions: [`SKILL.md`](SKILL.md)
- Submission note (好任务 / 好作品 / 好效果): [`SUBMISSION.md`](SUBMISSION.md)
- Rule schema: [`references/rules_template.json`](references/rules_template.json)
- Fault playbook: [`references/cleaning-playbook.md`](references/cleaning-playbook.md)
- Illustrative example (not an official case answer): [`references/example_minimal.md`](references/example_minimal.md)

Quick start:

```bash
python3 scripts/run_cleaning.py --input /input --work /app/work --output /app/output
python3 scripts/verify_outputs.py --input /input --output /app/output --work /app/work
```

Pure Python standard library; optional `openpyxl`, `xlrd`, `PyYAML` only when available.
Version: 2.0.0. No credentials or API keys are included.
