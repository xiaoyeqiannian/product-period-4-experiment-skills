# research-paper-to-presentation

把一篇科研论文 + 组织方模板/起始 deck，转成**主线成立、页序可讲、证据可追溯、可编辑可渲染**的学术 PPT。完整运行契约、8 步流程与输出字段见 `SKILL.md`。

## 依赖与软件版本

- 校验脚本（`scripts/*.py`）仅依赖 **Python 3 标准库**，无第三方包。
- 图表注身份核对需要 `pdftotext`（poppler-utils）；缺失时相关证据标 `not_verified`，不得当作已验证。
- PDF/PNG 预览渲染需要一个 Office 兼容渲染器（如 LibreOffice）；不可用时段标 `not_verified`，绝不伪造预览。

## 输入 / 输出

- 输入：`/input/case.json`、`/input/task.md`、`/input/paper.pdf`、`/input/template.pptx`（及需要的起始 deck），工作目录 `/app/work`，交付目录 `/app/output`。
- 输出：`presentation.pptx`（可编辑，含讲稿备注）、`presentation.pdf`、`previews/`、`source-ledger.json`、`slide-evidence.json`、`layout-audit.json`、`render-report.json`、`change-record.json`、`validation-report.json`、`result.json`（含 `case_id` 与 `output_contract` 全部字段，`status=complete|partial|blocked`）。

## 模板要求

必须使用组织方提供的 master/layout/占位符/主题/页脚；不得替换成新的默认主题；正文可编辑、不把成品压成整页截图；遵守页数上限与可读字号。

## 适用场景与限制

- 适用：把一篇论文/研究材料组织成结构化、可讲、可核验的学术汇报 PPT。
- 不负责：科研图形设计与美化、文献综述、学术写作润色、精读结论生成（相邻课题产物可作输入）。
- 机器校验通过 ≠ 科学/视觉质量合格；仍需人工/视觉复核与论文原文对照。

## 维护

当交付 schema 变化时，同步更新 `SKILL.md`、脚本与本文档，保证说明与提交版本一致。