# Output schema guidance

The runtime case is authoritative. Preserve every key in `output_contract`, whether the contract is a list or an object containing `required_fields`, `required`, or a `fields` map. The Skill must add `case_id`, `status`, `input_summary`, `research_question`, `constraint_ledger`, `candidates`, `comparison`, `selected_plan`, `evidence`, `confirmation_items`, `uncertainty`, `change_record`, and `sources` as described in `SKILL.md`. Use `unknown` or `not_verifiable` instead of guessed values.

Exactly three versioned candidates are required. Every candidate and the standalone `selected_plan` must include the complete plan fields, including `design_analysis` for endpoint, replicate type and n, allocation, blinding, exclusions, analysis, and acceptance/falsification thresholds. An ID, summary, or revision diff is not a valid `selected_plan`.

Checkpoint `/app/output/result.json` after extracting the contract, then update and parse it in bounded stages. Preserve the last valid `partial` if the budget runs out; never submit truncated JSON.
