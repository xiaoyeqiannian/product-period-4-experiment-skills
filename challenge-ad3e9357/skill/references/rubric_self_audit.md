# 16-item rubric self-audit (per rubric dimension, unchanged across cases)

The platform rubric has 16 scoring points (100 points). Each row maps a point to
the concrete artifact this Skill produces and the observable signal a reviewer
can replay. Claims here are only about what the Skill actually does locally, not
about any unpublished score.

| # | 维度 / 评分点 | 分值 | Skill 覆盖 | 可观察信号（本地产物） |
|-|-|-|-|-|
| 1 | 实际效果 · 任务完成度 | 15 | `run_pipeline.py` 单命令自动 ingest + 一次跑通：识别检索对象→读真实文件→normalize→族→法律状态→风险分级→证据矩阵 | `result.json` 非空 `status.state ∈ {partial,complete}` + `ingest_provenance` |
| 2 | 实际效果 · 结果正确性 | 15 | 公开/申请/授权/优先权号分口径规范化 + 族一致性 + 法律状态不越界 + 权利要求有无越界打标 | `identifiers[]` raw+normalized+flags；`legal_status.can_assert_as_fact`；`claim_scope.versions[].overreach_flag` |
| 3 | 实际效果 · 结果完整性 | 5 | 目标专利 + 同族 + 同主题技术文献 + 法律状态 + 授权边界 全覆盖计数 | `coverage.{lane_counts,missing_lanes,query_lane_counts}` |
| 4 | 实际效果 · 结果可核验性 | 5 | 每条结果带 source/version/query_date + 抽取规则 + 风险分级/复核动作 + 人工核验提示 | `evidence[]` + `query_trace[]` + `risk_summary` + `citation_diagnostics` + `change_log` |
| 5 | 使用增益 · 质量增益 | 15 | 相同输入/权限下，把基础 Agent 的"关键词→网页摘要"换成可核对的字段级矩阵 | `SUBMISSION.md` 好效果 + A/B 对照产物 |
| 6 | 使用增益 · 效率增益 | 5 | 一次 pipeline 取代逐条回库核对/跨库切换/重复检索 | `scripts/run_pipeline.py`（单命令）+ `result.efficiency` 确定性离线计数（`offline_only: true`、0 模型/网络调用） |
| 7 | 使用增益 · 增益可验证性 | 5 | 同一输入 A/B（基础 vs Skill）可重放 + 每次运行的机械增益探针 | `examples/*_input.json` → `minimal_output.json` 对照；`gain_evidence`（normal vs degraded + 6 类污染反例，本地验证层，声明非平台 A/B） |
| 8 | 创新增益 · 新增能力 | 5 | 号码规范化、同族自动归并+口径、WO 合并 OCR 边界保留、声明渲染+OCR 传真提取、source-located claim versions、授权降级、单命令自动读入、确定性风险分级、显式引证关系 | `common.normalize_identifier`、`resolve_family`、`ingest_files`、`build_result.{_claim_versions,_risk_assessment,_citation_relations}` |
| 9 | 创新增益 · 方法改进 | 5 | 字段映射表 + 同族规则 + 授权分级 + 声明工具优先选择 + claim 版本/定位规则 + 风险分级/引证关系规则 | `references/{field_map,family_rules,source_authorization,claim_versions,tool_selection,risk_grading,citation_relations}.md` |
| 10 | 创新增益 · 创新证据 | 5 | 与"无 Skill 基础 Agent"边界对比（本表 + A/B 对照产物 + 好效果）+ 机械增益探针正常/降级与污染反例 | `examples/README.md` A/B 对照、`gain_evidence`、`references/rubric_self_audit.md`、`SUBMISSION.md` |
| 11 | 可靠体验 · 调用与易用性 | 3 | `SKILL.md` `## Invocation` 单命令自动读入 + 两段式命令 | `SKILL.md` |
| 12 | 可靠体验 · 运行稳定性 | 4 | 纯标准库、无网络/凭证依赖、重复运行幂等 | `scripts/*.py` 无第三方 import；`selftest.py` 194 项；重复运行 `gain_evidence` 一致 |
| 13 | 可靠体验 · 异常处理 | 3 | 限流/鉴权失败/无命中/状态冲突/字段缺失/授权不足 显式处置 | `references/exception_handling.md` + `status`/`uncertainty` |
| 14 | 生态贡献 · 文档完整性 | 3 | 用途/适用/调用/输入输出/限制/失败/自查齐全 | `SKILL.md` + `SUBMISSION.md` + `references/` |
| 15 | 生态贡献 · 资源可复用性 | 4 | 脚本+检索式模板+字段映射表+族规则+题集+授权核验清单可复用 | `scripts/`、`references/query_templates.json`、`examples/` |
| 16 | 生态贡献 · 分享推广价值 | 3 | 可分享查新案例/族与状态处理/授权核验经验 + GitHub 公开链接 | `examples/` + `GITHUB_URL.txt` |