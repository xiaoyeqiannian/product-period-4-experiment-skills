# Minimum call example (synthetic, illustrative — not a formal result)

This shows the interface and the shape of a run end to end. The input is a
self-made demo, **not** an organizer case and **not** a formal case result. The
tool outputs below were produced by actually running `scripts/formula_tool.py`
on the files in `examples/`; they are the tool's real output for this demo.

## 1. Input

`case.json` (illustrative):

```json
{
  "case_id": "demo-01",
  "artifacts": ["examples/example-mathml.txt"],
  "documents": [],
  "output_contract": ["case_id", "status", "formulas", "symbols", "derivation", "verification", "coverage", "uncertainty", "change_records"]
}
```

`examples/example-mathml.txt` supplies MathML for `p = \frac{\rho v^2}{2}` inside
a `<disp-formula id="demo-eq-1">` wrapper, with a same-meaning TeX annotation.
The XML content is stored with a `.txt` extension so the package contains only
resource types accepted by the Skill preflight (runtime inputs such as
`/input/artifacts/*.xml` keep their original `.xml` names).

## 2. Invocation

Step A — write the contract-complete skeleton before reading anything (SKILL.md
Steps 1–2), then transcribe:

```bash
python3 scripts/formula_tool.py mathml examples/example-mathml.txt --out examples/example-converted.json
```

Step B — verify the substitutable formula numerically (only if the case supplies
values and units):

`examples/check-request.json`:

```json
{
  "expression": "rho*v**2/2",
  "substitutions": {
    "rho": {"value": 1.225, "unit": "kg/m^3"},
    "v": {"value": 10, "unit": "m/s"}
  },
  "expected_unit": "Pa",
  "intermediates": ["v**2", "rho*v**2"]
}
```

```bash
python3 scripts/formula_tool.py check --input examples/check-request.json --out examples/example-check-output.json
```

## 3. Illustrative output (excerpt, synthetic)

Observed `mathml` output for this demo (full file: `examples/example-converted.json`):

```json
{
  "status": "ok",
  "source_artifact": "examples/example-mathml.txt",
  "formula_count": 1,
  "formulas": [
    {
      "formula_id": "demo-eq-1",
      "source_id": "demo-eq-1",
      "display_number": "(1)",
      "xml_path": "/article[1]/body[1]/disp-formula[1]",
      "latex": "p = \\frac{\\rho {v}^{2}}{2}",
      "formula_status": "present",
      "annotation_conflict": false,
      "annotation_relations": [{"match": "same_tokens", "same_order": true}],
      "phantom_present": false,
      "invisible_operator_codes": []
    }
  ],
  "duplicate_source_ids": []
}
```

Observed `check` output for this demo (full file: `examples/example-check-output.json`):

```json
{
  "status": "ok",
  "expression": "rho*v**2/2",
  "numeric_value": 61.25,
  "computed_unit": "kg/(m*s^2)",
  "derived_unit_equivalents": ["Pa"],
  "expected_unit": "Pa",
  "dimension_consistent": true,
  "value_in_expected_unit": 61.25,
  "converted_value": 61.25,
  "converted_unit": "Pa",
  "domain_valid": true,
  "intermediates": [
    {"label": "v**2", "status": "ok", "value": 100.0, "computed_unit": "m^2/(s^2)"},
    {"label": "rho*v**2", "status": "ok", "value": 122.5, "computed_unit": "kg/(m*s^2)"}
  ],
  "warnings": [],
  "missing_values": []
}
```

The result written to `/app/output/result.json` then carries, under the case's
contract fields:

```json
{
  "case_id": "demo-01",
  "status": "partial",
  "formulas": [{"formula_id": "demo-eq-1",
                "latex": "p = \\frac{\\rho {v}^{2}}{2}",
                "source_locator": "examples/example-mathml.txt#demo-eq-1",
                "xml_path": "/article[1]/body[1]/disp-formula[1]",
                "formula_status": "present",
                "notes": "MathML mfrac/msup preserved; TeX annotation tokens match"}],
  "symbols": [
    {"symbol": "p", "role": "variable", "definition": "dynamic pressure", "unit": "Pa",
     "provenance": "common_knowledge",
     "first_definition": {"locator": "unknown", "quote": "unknown"}},
    {"symbol": "rho", "role": "parameter", "definition": "density", "unit": "kg/m^3",
     "provenance": "common_knowledge",
     "first_definition": {"locator": "unknown", "quote": "unknown"}},
    {"symbol": "v", "role": "variable", "definition": "speed", "unit": "m/s",
     "provenance": "common_knowledge",
     "first_definition": {"locator": "unknown", "quote": "unknown"}}
  ],
  "derivation": [],
  "verification": [{
    "formula_id": "demo-eq-1",
    "verification_status": "consistent",
    "expression": "rho*v**2/2",
    "substitutions": [
      {"symbol": "rho", "value": 1.225, "unit": "kg/m^3", "source": "examples/check-request.json"},
      {"symbol": "v", "value": 10, "unit": "m/s", "source": "examples/check-request.json"}
    ],
    "unit_check": {"expected": "Pa", "computed": "kg/(m*s^2)", "consistent": true},
    "intermediates": [
      {"label": "v**2", "value": 100.0, "computed_unit": "m^2/(s^2)"},
      {"label": "rho*v**2", "value": 122.5, "computed_unit": "kg/(m*s^2)"}
    ],
    "result": {"value": 61.25, "unit": "Pa"},
    "validity_range": "synthetic demo only",
    "checker_output": "status=ok; numeric_value=61.25; computed_unit=kg/(m*s^2); dimension_consistent=true"
  }],
  "coverage": {"artifacts_read": ["examples/example-mathml.txt"],
               "present": ["demo-eq-1"],
               "absent": ["symbol definitions in source text", "derivation"],
               "unreadable": [], "ambiguous": [],
               "reason": "synthetic interface demo; no document text supplied"},
  "uncertainty": ["synthetic demo: symbol definitions are labelled common_knowledge, not source-defined"],
  "change_records": [{"at": "illustrative", "change": "skeleton written, then one object filled at a time"}]
}
```

`status` is `partial` because the demo supplies no document text that defines the
symbols and no derivation, and the run must report that rather than invent it.

## 4. What the example is not

- Not a benchmark score and not organizer material.
- Not a substitute for running the skill on the platform's fixed cases: at
  execution time the real input is `/input/case.json` plus `task.md` and the
  artifacts they list.
- The synthetic base-vs-Skill gain lives in `references/benchmark-cases/` and is
  replayed by `scripts/benchmark.py`; it is not an official score either.
