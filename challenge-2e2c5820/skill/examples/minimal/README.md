# 最小调用示例（示例，不是正式案例结果）

## 输入
`input.json`（示例案例，`case_id=EXAMPLE-01-minimal`）：

```json
{
  "case_id": "EXAMPLE-01-minimal",
  "plan": "假设 H1：温度升高加快反应。自变量温度（25/40 °C）。对照：空白对照。设备：水浴锅。参数：温度 25 °C。",
  "resources": [{"name": "水浴锅耗材", "quantity": 1, "unit": "套", "unit_cost": 100.0, "lead_time_days": 2}],
  "steps": [{"name": "反应", "duration": 2, "unit": "h"}],
  "parameter_domains": [{"name": "温度", "min": 20, "max": 50, "value": 25, "unit": "°C"}]
}
```

## 调用
```bash
python3 scripts/verify_protocol.py --input examples/minimal/input.json --out /tmp/example-result.json
```

## 示意输出（节选，已标注为示例）
```json
{
  "case_id": "EXAMPLE-01-minimal",
  "status": "ok",
  "feasibility_verdict": "conditionally_feasible",
  "coverage": {"categories_total": 7, "categories_satisfied": 4},
  "arithmetic": {"totals": {"total_cost": 100.0, "total_hours": 2.0, "critical_lead_days": 2.0}},
  "unknowns": ["...方案未写明的类别..."]
}
```

完整示例输出见 `output.json`。**该输出是示例，不冒充任何平台正式案例结果。**
