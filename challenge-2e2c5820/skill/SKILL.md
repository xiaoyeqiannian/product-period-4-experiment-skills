---
name: experimental-protocol-feasibility
description: Assess whether an experimental protocol is actually feasible under equipment, material, time, sample, parameter-range, risk, and ethics/ safety constraints. Produces a per-item evidence-located review with recomputable arithmetic, finite-domain checks, and explicit missing/needs-confirmation markings. Use when asked to review, check, or gate an experiment plan / protocol / SOP before execution, or to say whether it can start and under what conditions.
---

# 实验方案可行性评估 Skill

## 用途

对一份（或同一案例的多个版本）实验方案做**可核验**的可行性审查，回答三件事：

1. 七类约束逐条是否成立：假设与变量、对照组、设备材料、时间成本、参数范围、风险与异常、伦理与安全；
2. 资源/时间/样本能否复算（给算式与单位），参数是否落在有限域内；
3. 结论是「可行 / 有条件可行 / 不可行」，以及缺什么、需要谁确认。

## 适用条件与不适用

- 适用：已有书面方案 + 资源/材料/参数清单，需要开工前自查、内部评审或送审前检查。
- 不适用：实验执行、数据分析、文献综述、论文写作；不做真实仪器控制。
- 输入是"计划场景"时，**不得**把 prospective 的资源、价格、预约、审批当作已发生事实。

## 调用方式

Skill 由 Agent 在拿到案例后调用。核心是一个纯标准库脚本：

```bash
python3 scripts/verify_protocol.py --input <case.json> --out <output_dir>/result.json
```

- `case.json` 是平台在 `/input/case.json` 注入的案例（结构见 `references/case-schema.md`，字段名容错）。
- 若方案正文在单独文件，可加 `--plan <path>`。
- 输出 `result.json`（结构见下）；脚本自体不联网、不改外部状态。

最小调用示例见 `examples/minimal/`（其中输出明确标注为示例，不是正式案例结果）。

## 输出结构（result.json）

| 字段 | 含义 |
|-|-|
| `case_id` | 案例标识；缺失时 `status=input_incomplete`，不编造 |
| `status` | `ok` / `input_incomplete` / `input_error` |
| `feasibility_verdict` | `feasible_within_stated_evidence` / `conditionally_feasible` / `not_feasible_under_domain` |
| `coverage` | 七类中判为 satisfied 的数量 |
| `constraints[]` | 每类 `{category,status,evidence[],findings[],unknowns[]}`；status ∈ satisfied/partial/missing/needs_confirmation |
| `arithmetic` | `totals`（可复算才给）+ 逐步 `checks`（算式）+ `unknowns` |
| `parameter_domains` | 每个参数的取值/上下界/`in_domain` 与 `violations` |
| `risk_and_ethics` | 命中的敏感项、所需审批与材料、`human_confirmation_required` |
| `conditions` | 「有条件可行」时的具体条件清单 |
| `unknowns` | 全部无法判断项（**方案没写 ≠ 满足**） |
| `sources` / `change_log` | 实际读到的材料与版本记录 |

## 判定口径（七类）

| 类别 | 判定依据（原文定位要求） |
|-|-|
| 假设与变量 | 假设可检验；自变量/因变量/主要终点明确 |
| 对照组 | 阴性/阳性/空白对照或历史对照，含载体 |
| 设备材料 | 型号、精度、规格、耗材清单与数量 |
| 时间成本 | 设备占用、人工、等待、货期、预算，可复算 |
| 参数范围 | 每个参数的有限域（上下界）与计划取值 |
| 风险与异常 | 逐步骤风险、降级路径、替代方案、转人工节点 |
| 伦理与安全 | 动物/人体样本/危险试剂/个人数据→审批级别与材料 |

对外部依据：NIH 严谨性与可复现性指南（对照、变量、纳入排除）、CDC 生物风险评估流程（逐步骤识别危险与控制）、HHS/OHRP 机构参与与 IRB 指南（人体研究审批）。详见 `references/checklist-basis.md`。

## 安全线（防止假阳性「满足」）

- 只要某类在材料里**没有任何可回指定位**，判 `missing`；
- 只有关键词、没有可判定取值/清单/算式，判 `partial`；
- 伦理类**不因出现数字而判满足**：以审批信号为准，未确认一律 `needs_confirmation`；
- 资源缺单价/货期时，总值**不输出**并写入 `unknowns`，避免把残缺求和当结论；
- 参数越界 → `not_feasible_under_domain`，并把越界项写进 `conditions`。

## 异常处理

| 情形 | 行为 |
|-|-|
| `case.json` 读不到/非 JSON | 输出 `status=input_error` + 原始错误名，退出码 0，不崩溃 |
| 字段命名不一致 | 脚本按同义词容错匹配；仍无则记 `unknown` |
| 缺 `case_id` | `status=input_incomplete`，不编造 `case_id` |
| 超长文档 | 逐行扫描，定位带行号，可局部复核 |
| 方案自相矛盾 | 两侧都进 `evidence`，在 `findings`/`unknowns` 标出，不擅自选一边 |

## 自查方法

```bash
python3 tests/run_local.py
```

在 3 个本地合成演练案例上比对已知 ground truth（`cases/*/expected.json`），全部 PASS 才算本 Skill 的算术/域/伦理与七类覆盖未被打破。
