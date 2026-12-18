# 风险分级与复核建议（确定性、仅取自已记录证据）

`build_result.py` 为每条候选写入 `risk_grade`（`high` / `medium` / `low`）、
`risk_factors[]`（`code` + `severity` + `detail`）、`human_review_recommended`
与 `review_actions[]`，顶层写入 `risk_summary`（各等级计数、id 列表、依据说明）。
分级**不判断相关性、不做法律结论**，只把需要人工优先核对的证据缺口按固定规则摆出来；
同一输入重复运行结果完全一致，且无任何随机/相似度打分。

## 规则表（按顺序检查，全部命中项都记录）

| 触发证据 | severity | code | 复核动作（去重后写入 `review_actions`） |
|-|-|-|-|
| `status == permission_denied` / 红源 | high | `source_permission_denied` / `source_authorization_denied` | 不抓取、不展示，先确认授权 |
| 权利要求文本缺来源定位（`claim_scope.overreach_flag`） | high | `claim_without_locator` | 回原始定位核对权利要求文本 |
| 没有任何公开/申请/授权/优先权号码 | high | `no_identifier` | 读原件确认号码 |
| 法律状态观测互相冲突 | high | `legal_status_conflict` | 回官方登记消解冲突 |
| 法律状态仅来自二手聚合来源 | medium | `legal_status_secondary_only` | 官方登记确认当前法律状态 |
| 来源授权等级 `unknown` / `yellow` | medium | `source_authorization_unknown` / `source_field_scope_limited` | 确认授权依据/许可字段范围 |
| 同族范围 `scope_unknown` | medium | `family_scope_unknown` | 官方登记核对同族与等同范围 |
| 号码带 flags（如 `possible_merged_ocr_boundary`） | medium | `identifier_flag_<field>` | 回原件/传真核对字符，保留 OCR 边界标记 |
| 缺来源库名 / 查询日期 / 相关性依据 | medium | `source_library_missing` / `query_date_missing` / `relevance_rationale_missing` | 补齐可复核来源或依据 |
| 法律状态未被确认（frozen scope 常态） | low | `legal_status_not_confirmed` | 官方登记确认（不升级等级） |
| 存在多个权利要求版本 | low | `multiple_claim_versions` | 版本分别保留、不合并 |

等级取最高命中 severity；`human_review_recommended = grade in {high, medium}`。
缺法律状态本身是冻结题面声明的 unknown 常态，记为 low 因子而不把每条候选都抬成
medium，从而保留 risk_grade 的区分度；它仍会出现在 `review_actions` 里供复核。
