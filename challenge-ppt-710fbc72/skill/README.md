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

Outputs include PPTX, PDF, per-slide PNGs, `result.json`, evidence map, template audit, figure metrics, font availability, batch consistency, and export status. A structural pass does not certify scientific correctness or visual quality; inspect all previews and source mappings. Missing source content and failed exports are reported honestly with recoverable artifacts.

## Minimal example

Input: `case.json`, `task.md`, `paper.pdf`, `target-template.pptx`, and a 12-slide limit. Request: “Adapt this paper into the supplied template, preserving evidence and exporting previews.” Expected example output: `presentation.pptx`, `presentation.pdf`, 12 PNGs, and audit JSON files. This is an interface example, not an official case result.

Maintenance: keep `SKILL.md` and the checker synchronized when output contracts change. No credentials or external services are required.
