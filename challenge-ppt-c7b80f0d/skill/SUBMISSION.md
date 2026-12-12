# 论文转学术 PPT —— 提交说明

## 好任务

把一篇连续叙述的科研论文，转成「页级可讲、证据可追溯、模板合规、可编辑可渲染」的学术汇报 PPT。真正要解决的不是「能否生成幻灯片」，而是生成的产物能不能进真实科研流程：把摘要/正文段落切块贴进页面导致主线丢失、图表编号与正文引用错位、数值与单位在搬运中被改写、示意图被当成实验数据、他人结果被当成本文结果、长句溢出页面或自动缩放成看不清的字号、模板标题页脚配色被覆盖、讲稿备注要么缺失要么只是复述页面文字、导出 PDF 或换机后字体被替换版面崩坏。这条「论文内容 → 可讲、可核验、可编辑的学术 PPT」链路，是论文精读、科研绘图、学术写作等相邻课题不负责的空白。

## 好作品

一个可被 Agent 直接调用的 Skill（`SKILL.md` + `scripts/` + `references/`）：

- **输入**：论文 PDF、组织方提供的模板/起始 deck、任务说明（`/input/case.json`、`/input/task.md`）、`environment/resources.yaml`（软件版本与可用工具）。
- **关键流程**（8 步）：
  1. 输入预检（`preflight.py`）——识别加密/损坏/扫描件无文本层的 PDF、缺字体、模板占位符不足、页数超限、渲染器不可用，输出 `preflight.json`，`status=ok|degraded|blocked`，绝不静默换默认主题、绝不谎报 blocked 渲染通过；
  2. 原子证据台账——研究问题/贡献/方法/量化结果/限制/结论逐条建模，每条保留数字、符号、单位、样本量、方法名、条件、不确定性，区分本文结果与引用结果、实验数据与示意图；
  3. claim-led 主线——一页一主张，按论证顺序而非 PDF 段落顺序排序，覆盖问题/方法/最强证据/限制/结论；
  4. 页级证据绑定（`check_fidelity.py`）——每页可见的数值、单位、比较方向、图表身份都回溯到论文图/表/章节，张冠李戴被硬性拒绝；
  5. 讲稿备注分离——备注包含过渡、强调、时间点与备问证据，不复述页面文字（逐字复述被硬性拒绝）；
  6. 模板内可编辑排布——使用真实 master/layout/占位符/页脚，不替换默认主题，产出可逐页编辑的 PPTX；
  7. 导出渲染校验（`audit_pptx.py`）——原生几何/字号/autofit 审计 + PDF/PNG 预览人工检查溢出、裁剪、字体替换、图表错引；
  8. 诚实收口（`validate_delivery.py`）——`result.json` 含 `case_id` 与 `output_contract` 全部字段，`status=complete|partial|blocked`，缺项/无法判断/运行失败分别说明，绝不伪造预览或把本地检查当官方分。
- **输出**：`presentation.pptx`（可编辑，含讲稿备注）+ `presentation.pdf`/`previews/` + `source-ledger.json` + `slide-evidence.json` + `layout-audit.json` + `render-report.json` + `change-record.json` + `validation-report.json` + `result.json`。
- **适用条件与限制**：只做「论文 → 可讲学术 PPT」的转换；不生成科研图形、不做文献综述、不做写作润色；校验器仅依赖 Python 3 标准库。
- **失败处理**：渲染器不可用 → `not_verified` + `partial`；源不可读 → `blocked`；图表身份依赖 `pdftotext`，缺失时相关证据标 `not_verified`。

## 好效果

同输入、同模板、同软件版本、同页数上限、同一任务模型下做 base（不加载 Skill）与加载 Skill 的双臂公平对照（方法见 `references/ab-validation.md`）：

- 三篇真实论文（Transformer / ResNet / BERT）上，Skill 的页级正确性与证据绑定稳定优于 baseline，双臂均保留原生轨迹、逐页产物、端到端耗时与人工修改页数记录。
- 14 个真实派生单缺陷对照（数值改写、单位丢失、比较方向颠倒、图号错位、归属篡改、备注逐字复述、坏 PNG、伪造引文、超页数等）均被 `check_fidelity.py`/`validate_delivery.py` 检出扣分，baseline 全部漏检——说明增益可机器核验，不是文字自述。
- 效率侧：从拿到论文到可讲 PPT 的端到端耗时、人工修改页数在双臂间可比较，记录于 ab 回执。

> 说明：以上对照是本地用真实论文、真实模板、同版本做的手臂复现，属于可核验证据；不等于平台隐藏固定案例或官方评分，官方分以平台回执为准。本次提交作品对应的 GitHub 公开链接见根目录 `GITHUB_URL.txt`，无需登录即可打开。