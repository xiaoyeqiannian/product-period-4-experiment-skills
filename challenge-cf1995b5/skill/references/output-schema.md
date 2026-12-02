# Output schema guidance

The runtime case is authoritative. Preserve every key in `output_contract`. The Skill must add `case_id`, `status`, `input_summary`, `research_question`, `constraint_ledger`, `candidates`, `comparison`, `selected_plan`, `evidence`, `confirmation_items`, `uncertainty`, `change_record`, and `sources` as described in `SKILL.md`. Use `unknown` or `not_verifiable` instead of guessed values.
