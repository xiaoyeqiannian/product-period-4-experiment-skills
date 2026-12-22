# Provenance

This candidate is built on four layers over the inherited base submission `159955` (official 65 points, scoreIsFinal=true, challenge `ppt-710fbc72`):

1. Font closure (`att-f79aa76ff5`): the font loop is closed at the exported-PDF layer and headless export is made deterministic and recoverable.
2. Template-inheritance proof (`att-68ff3b5919`, official 65.6667): the checker re-derives each slide's real OOXML chain `slide -> slideLayout -> slideMaster -> theme` from the relationship files, checks each slide placeholder against its layout (by idx then by type), and cross-checks `template-audit.json` declarations against the real chain instead of trusting non-empty fields.
3. Numerical and scientific fidelity (`att-d3ba4cb213`, official 69): the Skill requires every number, unit, statistic, comparison operator, conclusion direction, and figure/table number written onto a slide to be bound to the exact source clause and re-verified in a final whole-deck pass, targeting the rubric's "result correctness" and "quality gain".
4. Whole-deck geometry, image, and six-element completeness (this change): the Skill now, on top of content fidelity, requires (a) coverage of every major page type from title through references and all six required elements (research thread / page structure / figure-table citation / narration logic / template constraints / export rendering), and (b) a geometric-and-image integrity pass — no text/figure overlap or out-of-bounds shapes, one canvas aspect ratio across PPTX/PDF/PNG, every embedded image decodes and stays legible (non-truncated, correct source, finite aspect ratio, legible resolution), no hidden or duplicated body text, per-page evidence coverage with no gaps, every cited source registered, and a fresh re-export after the final edit. This targets the rubric's "result completeness" and the remaining "result correctness" rendering-layer defects.

Inherited base files: `SKILL.md`, `README.md`, `SUBMISSION.md`, `GITHUB_URL.txt`, `PROVENANCE.md`, `scripts/validate_delivery.py`.

Changed relative to the numerical-fidelity candidate `att-d3ba4cb213`:
- `SKILL.md`: extended the page-plan step to require all six elements and all major page types, and added a "Geometry, image, and whole-deck integrity" section (overlap/clipping, canvas-ratio consistency, image decode/legibility/source identity, hidden/duplicated content, per-page evidence coverage, source registration, stale-PDF guard).
- `SUBMISSION.md`, `README.md`, `PROVENANCE.md`: documentation updated to match.

This is a content-correctness and completeness guidance change, not a validator change: the hidden evaluator measures the generated deck's page content and rendering against the source, so the instruction set the generating agent follows is the lever, not the local checker. No official-score claim is made here; 100-point scoring is only produced by the platform's three fixed cases.