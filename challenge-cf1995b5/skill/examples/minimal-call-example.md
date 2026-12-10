# Minimal call example (synthetic — not a platform case, not a pre-written answer)

This is a **合成示例 / synthetic example** to document the Skill's input → call →
output interface. The platform provides the real 3 fixed cases at evaluation
time; this example is only for a human or another Agent to understand the
interface and full usage flow. It does not fabricate a formal case result.

## 1. Input (illustrative)

A minimal `case.json` placed at `/input/case.json` by the runtime. Any numeric
domain or contract field not present here is reported `unknown` by the Skill,
never guessed.

```json
{
  "case_id": "SYNTHETIC-MINIMAL-EXAMPLE",
  "research_goal": "Compare effect of reagent X at dose D on marker Y in material M.",
  "output_contract": {"fields": ["case_id", "status", "research_question", "selected_plan"]},
  "finite_domains": {
    "concentration_uM": {"min": 0.1, "max": 100, "unit": "uM"},
    "sample_n": {"min": 3, "max": 12}
  }
}
```

## 2. Call

The Skill is installed under `/skills/weekly-skill` and invoked by the runtime
Agent, which follows `SKILL.md` (inventory → objective → constraints →
3 candidates → validate → compare/revise → produce `result.json`). The bundled
checkers are run from the package root after candidate generation:

```bash
python3 scripts/validate_plan.py --case /input/case.json --plan /app/output/result.json --out /app/output/check-report.json
python3 scripts/check_arithmetic.py --case /input/case.json --plan /app/output/result.json --out /app/output/check-arith.json
```

Exit codes: `0` no hard check failed · `1` at least one hard check failed ·
`2` malformed arguments or unreadable input.

## 3. Illustrative output (示意输出 — truncated, marked as example)

`/app/output/result.json` (fields truncated for readability; this is NOT a real
case answer):

```json
{
  "case_id": "SYNTHETIC-MINIMAL-EXAMPLE",
  "status": "complete",
  "research_question": {"objective": "...", "hypothesis": "...", "falsification_test": "..."},
  "constraint_ledger": [{"value": 100, "unit": "uM", "source": "finite_domains.concentration_uM.max", "status": "fact"}],
  "candidates": ["<candidate 1>", "<candidate 2>", "<candidate 3>"],
  "selected_plan": {"hypothesis": "...", "controls": "...", "steps": "..."},
  "evidence": [{"claim": "...", "type": "fact", "locator": "/input/case.json#finite_domains"}],
  "confirmation_items": ["equipment booking", "reagent availability", "safety review"],
  "uncertainty": {"missing": [], "recovery": "re-run with the missing domain supplied"},
  "change_record": ["candidate_2 parameter dose 1uM -> 10uM (reason: within domain, higher signal)"],
  "sources": [{"path": "/input/case.json", "locator": "finite_domains"}]
}
```
