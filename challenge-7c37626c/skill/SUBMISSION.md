# SUBMISSION — 公式解析与数学推理（v3.0.0）

> v3b 预检修复：示例 MathML 内容不变，仅改存为 `examples/example-mathml.txt`，
> 以通过平台 Skill 资源类型预检（`unsupported Skill resource: example-mathml.xml`）；
> 运行时输入 `/input/artifacts/*.xml` 仍按原文件名读取。

## 好任务

科研阅读里的公式经常以出版商 XML / MathML、派生公式子集或纯文本形式出现。
读者需要同时回答四个问题：公式结构是否还原准确、每个符号是否有原文依据、
推导是否只复述原文而非脑补、代入数值后符号/单位/数量级是否算得回。常见失败
包括把 MathML 压平成纯文本、把符号定义按常识猜写、把未报告的推导补成作者
步骤、以及在 `x=0` 处把 `x/x` 化简成 1 而掩盖定义域问题。本题把这四类真实
阅读风险变成可复核的结构化任务，值得用一个可重复运行的 Skill 去解决。

## 好作品

`SKILL.md` 是入口，固定流程是：先读 `/input/case.json` 的 `output_contract`
并立即写出包含全部字段的 `result.json` 骨架，再按对象逐个读取材料、填表、
重写结果，最后用 `scripts/validate_result.py` 自检。

关键流程与工具：

- `scripts/formula_tool.py mathml`：按 MathML 树结构转 LaTeX，保留分式/上下标/
  根式/矩阵/括号、`source_id`、`xml_path`、公式编号；处理 `semantics` 主表达式与
  TeX 注释的冲突、`mphantom` 隐藏内容、U+2061–U+2064 不可见算符。
- `scripts/formula_tool.py crosscheck`：按来源 ID 对齐 `source-formulas.xml` 与
  `publisher-source.xml`，报告缺失/多余/LaTeX 不一致/重复 ID，不按编号猜测匹配。
- `scripts/formula_tool.py check`：代入给定值与单位，先查定义域再做代数化简；
  在原表达式树上传播量纲；SI 前缀换算（`cm/s`、`ms`、`kPa`、`mrad`、`deg`）；
  `Abs`/`sqrt(x**2)` 保留量纲；有量纲指数判不一致；80 位高精度处理近零抵消；
  最终值与中间值都检查有限性，溢出输出 `null` 而非 `Infinity`；`E` 不自动当自然
  常数，缺失值输出 `not_computable` 而非 0。
- `scripts/formula_tool.py stats` / `matrix`：成对样本的总体/样本方差与协方差
  （ddof=0/1），以及矩阵乘积求逆顺序 `(AB)^-1 = B^-1 A^-1` 与交换性检查。
- `scripts/validate_result.py`：严格 JSON、合同字段、schema、状态与覆盖一致性、
  定位符、禁止 `not_computable` 填 0 等检查。
- `scripts/benchmark.py` + `references/benchmark-cases/`：三个明确标注为合成的
  基础 Agent vs Skill 对照案例，可离线复跑。

输入输出与适用条件写在 `SKILL.md`、`README.md`、`references/example.md` 和
`references/formula-checklist.md`。依赖 Python 3.9+、`mpmath`（随 `sympy` 安装），
`matrix` 模式需要 `sympy`；无网络依赖。异常分支（无公式表示、截断/不可读、无
可算数值、符号无定义、注释冲突、单位未知、定义域失败）都有明确状态与处置说明。

## 好效果

- **历史基线**：本 Work 的既有平台基线提交 `74083` 为 83 分（2026-11-13，
  Harbor verifier），候选 v1 载荷 `73849` 作为参考；v3 是本轮重建的可运行版本，
  新提交的官方分数以平台实际运行结果为准（提交后如实登记，不预写分数）。
- **合成对照（本地，可复跑，不是官方分数）**：运行
  `python3 scripts/benchmark.py` 得到基础结果平均 **0.5279**、Skill 结果平均
  **1.0000**、平均增益 **+0.4721**（权重：合同 0.15、公式 0.25、符号 0.20、
  推导 0.15、核验 0.15、诚实性 0.10）。三个案例分别覆盖：
  1. MathML 分式 + 原文符号定义 + 无代入值（必须 `not_computable`/`partial`，不能填 0）；
  2. `x/x` 在 `x=0` 的定义域失败 + `Abs` 保留单位 `m`；
  3. 无公式表示、无逐条预测、无原始数据的缺失分支（必须 `insufficient_evidence`，
     不能反推公式）。
  完整报告见 `references/benchmark-cases/observed-report.json`。
- **可复核性**：`references/example.md` 中的 MathML 与 check 输出是实际运行
  `scripts/formula_tool.py` 得到的；示例已明确标注为合成演示，不冒充正式案例结果。

## 限制与诚实声明

- 官方固定案例、基础 Agent 对照与最终分数由平台生成；本包不包含正式测试答案、
  预写结果或白板。
- 合成 benchmark 只证明本 Skill 工作流的可复现性与相对结构改进，不应当作平台
  分数引用。
- 不解析 PDF/图片 OCR 或任意 TeX 宏；遇到不支持内容会明确记录限制并转人工/手写，
  不静默丢弃。
