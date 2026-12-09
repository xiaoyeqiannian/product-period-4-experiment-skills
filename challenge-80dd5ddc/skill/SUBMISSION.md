# 科研知识库问答

## 好任务

科研问答的风险不是措辞不流畅，而是论断无法回到原文、重复副本被当成独立证据、版本冲突被抹平，以及缺证时仍给出答案。本作品把真实文件盘点、逐条证据回链、版本区分和缺证处置做成可复跑的最小 Skill。

## 好作品

`SKILL.md` 指示 Agent 读取实际 case 与材料，调用 `scripts/qa_collect.py`。纯 Python 脚本递归盘点类型、目录、权限、大小、来源和 SHA-256；相同哈希归并重复副本，不同哈希保留为版本；按问题检索原文段落，识别明确的 supersession 与冲突。运行生成 `result.json`、可编辑 `inventory.csv`/`report.html` 和真实 PDF/PNG 预览。

调用：`python3 scripts/qa_collect.py --case /input/case.json --materials <实际材料目录> --output /app/output`。PDF 文本提取依赖运行环境已有的 `pdftotext`；缺失时记录失败，不编造 OCR。边界和恢复方式见 SKILL.md。

## 好效果

本候选提供可执行入口，完整保存逐文件哈希、证据坐标、失败与未改动源文件记录。相较已获 63 分版本，本版逐问题独立检索并保存 `question_id`、不确定性和证据 ID，避免多问串证；同时支持对象式问题与 `output_contract`，并在 CSV 补齐权限和来源。合成回归覆盖多问缺证、二进制不可读、目录缺失和确定性复跑；这些是可复跑开发证据，不是平台隐藏答案或官方成绩，最终质量仍以平台固定案例对照为准。
