# 案例输入结构（case.json）与容错约定

平台在评测时把案例注入 `/input/case.json`。正式 schema 以平台为准；本 Skill 对
字段名做**同义词容错**，缺字段不报错，只记 `unknown`。下面是我们实现的约定，
并给出本地演练案例所用结构。

## 顶层字段（候选名）

| 语义 | 接受的键名 |
|-|-|
| 案例标识 | `case_id` / `caseId` / `id` |
| 方案正文 | `plan` / `plan_text` / `protocol` / `protocol_text` / `方案` |
| 版本化候选方案 | `versions` / `candidate_plans` / `candidatePlans` / `候选方案`（每项含 `version`、`text`） |
| 外部材料 | `materials` / `sources` / `attachments`（每项含 `path`） |
| 资源/采购/预约合同 | `resources` / `resource_contract`（每项 `quantity, unit_cost, lead_time_days, hours`） |
| 步骤 | `steps`（每项 `name, duration, unit`） |
| 有限参数域 | `parameter_domains` / `domains` / `parameters`（每项 `name, min, max, value, unit`） |
| 伦理/安全状态 | `ethics` / `safety`（如 `animal_status: approved`） |
| 案例显式七类结论 | 直接以类别键给出 `{status, evidence, findings, unknowns}` |

## 约定

1. 一切数值必须带单位；缺单位的裸数字不进入 satisfied 判定。
2. `quantity` 缺失不得按 0 计；`unit_cost` / `lead_time_days` 缺失时总值不输出。
3. 方案没写的类别 → `missing`，并写入 `unknowns`。
4. 案例是 planning scenario 时，prospective 资源/价格/审批不作为已确认事实。

## 本地演练 cases（非平台正式案例）

`cases/case-01` 完整可行；`case-02` 缺时间/风险/伦理且参数越界；`case-03` 涉及
小鼠/人体血液/危险试剂且审批未确认。三者用于 `tests/run_local.py` 的可证伪自测。
