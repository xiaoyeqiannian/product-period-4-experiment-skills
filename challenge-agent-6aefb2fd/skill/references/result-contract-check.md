# Dynamic result contract check

This checklist is executed against the actual `/input/case.json` and is not a test answer.

1. Load JSON and copy `case_id` exactly. Reject empty, `EXAMPLE-*`, or runtime-assigned identifiers.
2. Enumerate every leaf and object path under `output_contract`, retaining required type and nullable state.
3. Create a contract-shaped result object before analysis. Populate values only from observed input and executed computations.
4. Validate paths, JSON types, and nullability after analysis. Keep unresolved values explicit and explain the recovery path.
5. Verify every listed artifact exists below `/app/output`, is a relative path, and has the declared format.
6. Recompute headline numbers from their source tables or query output. Record selectors and formulas in `artifacts/value_provenance.json`.
7. Confirm the report and figure source tables use the same result objects. Mark any rendering failure in `status` and `uncertainty`.
