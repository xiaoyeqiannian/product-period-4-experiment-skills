# Provenance note

- Attempt: `att-4713d07685`
- Parent (best official base): `att-5f160951bc` — official score 77.3333, submission 144499. Kernel byte-identical to `versions/144499/candidate`.
- Score-driving files (`SKILL.md`, `scripts/validate_plan.py`, `scripts/check_arithmetic.py`, `references/output-schema.md`, `references/validation-checklist.md`, `GITHUB_URL.txt`) are frozen byte-identical to the parent (sha256 verified 2026-12-10).
- Non-SKILL.md deliverables added on top of the parent kernel:
  - `README.md` (index of all bundled resources; extended to list templates/examples)
  - `tests/run_selftest.py`
  - `examples/minimal-call-example.md`, `examples/worked-case-example.md` (both synthetic)
  - `templates/protocol-template.md`, `templates/parameter-table-template.md`, `templates/scoring-anchors.md`
- Native execution record for this attempt is captured in-session; do not reuse another attempt's trace.