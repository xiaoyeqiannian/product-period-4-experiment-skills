# 检查项依据与外部来源

七类约束的判定不是凭空规定，对齐以下公开依据（用于 `references` 说明"每项判定依据来自哪里"）。

## 1. 假设与变量、对照组、严谨性
- 来源：NIH *Guidance for Reviewers — Rigor and Transparency* (SRF)。
- 摘句：「clear description of ... experimental design ... controls ... variables ...」；审查关注对照、偏倚控制、纳入排除与统计功效。
- 用途：假设是否可检验、自变量/因变量、对照设置。

## 2. 风险与异常（逐步骤风险）
- 来源：CDC *Biological Risk Assessment Process*（safe-labs）。
- 摘句要点：risk assessment 需逐步骤识别「where/how ... who ... what could go wrong」并给出控制措施、设施与人员能力。
- 用途：风险与异常类别要求逐步骤风险 + 降级路径 + 转人工节点。

## 3. 伦理与安全（审批核验）
- 来源：HHS/OHRP *Guidance on Engagement of Institutions*（及 IRB 审查要求）。
- 摘句要点：涉及人体研究的非豁免研究通常需机构 IRB 审查与批准；应核对 approval/assurance 状态。
- 用途：动物→IACUC；人体样本→IRB + 知情同意；危险试剂→生物安全/危化品风险评估；个人数据→数据合规。

## 4. 可复现与资源记录
- 来源：NIH NOT-OD-15-103 *Enhancing Reproducibility through Rigor and Transparency*。
- 用途：资源认证、变量控制与可复现记录是严谨性的一部分。

## 本 Skill 的硬阈值（可脚本判定）
- 七类字段 100% 出键；
- 每条 satisfied/condition 判断带可回指定位（文件:行）≥95%；
- 方案没写的字段误判为 satisfied 的比例 = 0；
- 资源/时间/样本总量与 ground truth 相对误差 ≤1%（仅当数值完整）；
- 参数域内判定（含边界）准确率 100%；
- 未确认审批被写为 satisfied 的次数 = 0。
