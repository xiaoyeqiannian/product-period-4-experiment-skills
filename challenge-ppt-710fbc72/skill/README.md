# Academic Presentation Template and Format Adaptation

This Skill turns actual research inputs plus a real template or starting deck into an editable, source-traceable presentation and verified PDF/PNG previews.

## Use

Provide the case/task files, source paper or research material, and the required template or starting deck. Ask for template migration or whole-deck academic format adaptation. The Skill reads the actual files, preserves scientific claims and slide constraints, and writes final artifacts to `/app/output`.

Run the structural checker after generation:

```sh
python3 scripts/validate_delivery.py /app/output
```

The checker requires Python 3 and the standard library. PPTX/PDF/PNG generation and rendering use tools available in the runtime; the Skill records the actual renderer and font state rather than assuming a particular Office installation.

## Outputs and limits

Outputs include PPTX, PDF, per-slide PNGs, `result.json`, evidence map, template audit, figure metrics, font availability, batch consistency, and export status. Page content is held to numerical and scientific fidelity: every number, unit, statistic, comparison operator, conclusion direction, and figure/table number must trace to the exact source clause and be re-verified in a final pass. The rendered deck is also held to geometry, image, and whole-deck integrity: no text/figure overlap or out-of-bounds shapes, one canvas aspect ratio across PPTX/PDF/PNG, every embedded image decodes and stays legible, no hidden or duplicated body text, per-page evidence coverage with no gaps, every cited source registered, and a fresh re-export after the final edit. Template inheritance is verified mechanically, not self-asserted: the checker re-reads the saved `.pptx` and, per slide, resolves the real `slide -> slideLayout -> slideMaster -> theme` chain from the relationship files, checks each slide placeholder against its real layout, and cross-checks `template-audit.json` declarations against the real chain. Font availability is closed at the PDF layer: after export the checker reads the PDF's embedded font families and flags any declared theme font that was silently substituted. Export uses a headless renderer with an isolated profile (`soffice --headless -env:UserInstallation=file:///tmp/lo_profile_<case_id> ...`), retrying once with a fresh directory on `DeploymentException` or a zero-byte PDF. A structural pass does not certify scientific correctness or visual quality; inspect all previews and source mappings. Missing source content and failed exports are reported honestly with recoverable artifacts.

## Minimal example

Input: `case.json`, `task.md`, `paper.pdf`, `target-template.pptx`, and a 12-slide limit. Request: “Adapt this paper into the supplied template, preserving evidence and exporting previews.” Expected example output: `presentation.pptx`, `presentation.pdf`, 12 PNGs, and audit JSON files. This is an interface example, not an official case result.

Maintenance: keep `SKILL.md` and the checker synchronized when output contracts change. The checker is stdlib-only (Python 3, no third-party deps). Font family matching is normalized (subset prefixes and style suffixes stripped) to tolerate renderer-specific naming. No credentials or external services are required.
