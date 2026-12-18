# 专利与技术文献检索 Skill — 提交说明

## 好任务

技术查新、专利研究和企业研发情报，一次真实检索要同时回答五件事：这件专利保护什么、
它与同族其他成员什么关系、现在是否有效、同一技术主题还有谁在做、这些信息自己是否有权
访问与展示。这五件事落在不同的数据源、不同的字段口径和不同的使用许可上，任一环含糊，
结论就不能用于研发决策。常见 Agent 把公开号与授权号混用、把优先权与申请日混为一谈、
把关键词命中的不同专利当成同一族、把转载页当官方法律状态，或在只有二手聚合数据时仍以
「官方著录项」口吻给结论。这个任务要求把这些环节变成**可复核的证据链**，而不是一摞
关键词命中；对传真扫描件（无预抽文本层的真实 USPTO 传真）和真实科学对比论文也要按原件
读、按原件留痕，不凭标签补造。对**带来源定位的权利要求版本**同理：版本号、权利要求号和
页码/行号定位都要从原文件读出，权利要求描述缺来源定位必须打「越界」标记，不能凭空拼一个
保护范围。

## 好作品

本 Skill（`patent-technical-literature-search`）把一个科研案例变成一个带来源的候选集：

- **读真实文件（可执行，不是口述）**：`scripts/run_pipeline.py` 单命令会自动调用读入：
  递归发现显式文件键（含 `input_files` 等非标准/嵌套键）与 `files/...` 引用，跨
  files-root/输入目录/`/input`/`/app`/cwd 解析路径，未列出文件时在 files-root 内做
  有界排序扫描兜底（跳过 `environment/`、`output/`、隐藏文件与输入自身），JSON/JSONL/CSV
  语料文件直接解析成记录；`scripts/ingest_files.py` 先读 `environment/resources.yaml`
  发现预装工具并按**声明工具优先**选引擎（声明了 `pdf-text-tool`/`pdf-render-tool`/`ocr-tool`
  就优先用它们，否则回退到 pypdf/PyPDF2/pdftotext/tesseract 与 pdftoppm/pdftocairo/gs，绝不静默
  退化成别的引擎）；只有图像的传真 PDF 先用声明渲染工具逐页转图、再交声明 OCR 工具识别（直接
  OCR PDF 保留为回退），并记录 `render_engine`/`rendered_pages`。从 `case.json` 的
  `files/...` 引用里解析出实际文件，按「文本层优先、图像传真走渲染+OCR」打开真实字节并逐文件记录
  path/字节数/`declared_tool`/`engine_selection_basis`，把传真书目区（INID 码）映射成记录字段、
  按 DOI/venue 识别论文，WO/EP 合并 OCR 边界**保留而非静默清洗**
  （`references/pdf_fax_extraction.md`、`references/tool_selection.md`；
  `scripts/common.py` 对数字体内的字母/日期杂质打 `possible_merged_ocr_boundary` 并保留
  `boundary_context`）。文件派生记录与内联语料若共享**规范号码核**（国家+年份+序号，容忍种类码
  和保留的 OCR 残尾）或归一化 DOI，则合并为同一候选并补齐缺失字段、保留 `attached_file_evidence`，
  不重复产出候选；二进制图片只走 OCR、不按文本解析，未列出的 preview/thumbnail 图片被跳过；
  不可读文件诚实置 null，并把原因同时写入顶层与逐文件 uncertainty，绝不猜值。
- **标准化目录形态兼容（隐藏案例真实字段）**：同时接受 `patents`/`literature`/`papers`
  等分开的语料容器与统一 `records`，按 `record_id`/公开号/申请号/授权号/DOI 去重
  （优先权号不会把两条记录误并）；顶层 `sources` 按 `source_id` 解析绿/黄/红授权与
  `version`/`retrieved_on`/`terms`/`path`，红源只输出 `permission_denied` 并隐藏标题/摘要/
  权利要求正文；`document_number`/`abstract_summary`/`classifications` 等字段别名、
  `{"json_pointer": ...}`/`{"page": 3, "lines": "12-18"}` 结构化定位器均规范化并保留
  `*_raw`；`queries` 支持 `id`/`mode`/`value`/`concepts`/`classification_prefixes`，
  主题查询同时覆盖专利与技术文献两条 lane；`priorities`/`related_applications`/相同申请号
  只形成证据化 `observed_link`/`simple_family`/`extended_family`；`status_observations`
  保留冲突，且只有在 `official_register_allowed: true`、来源 `kind=official_register`、
  `verified_current: true`、文献号/法域与记录匹配（非 WO）、`observed_on==as_of` 且
  `effective_on<=as_of` 全部满足时才断言当前法律状态，否则保留为 `unverified` 并写明失败原因；
  `claims` 的 `summary`+`document_id`+`basis`
  +结构化定位器逐版本保留；`output_contract` 支持字段名列表、类型映射和 JSON-Schema 式
  `properties`，按声明类型填充 `patent_records`/`literature_records`/`sources`/`family`/
  `coverage`/`status`（声明 string 时 `status` 输出状态字符串、完整状态在 `status_detail`）
  （`references/schema_normalization.md`）。
- **机械增益证据（每次运行自动生成）**：`scripts/gain_probe.py` 在每次管线运行后对结果做
  正常模式（6 项领域检查 + 1 项结构检查）与降级模式（消融 6 项领域检查）对照，并在结果深拷贝
  上注入 6 类污染反例（改坏归一化号码、无证据幽灵同族、无来源法律状态、无定位权利要求、
  红源权利要求泄漏、候选挂到不存在的查询）逐类验证「正常模式全抓到、降级模式全漏检」；
  同时写入 `result.efficiency` 的确定性离线计数（`offline_only: true`、模型/网络调用为 0，
  不写 wall-clock 以保持重复运行字节一致）。结果中如实标注边界：这是本地验证层对照，
  不是平台基础 Agent 与 Skill 的 A/B 结果（`references/gain_evidence.md`）。
- **号码规范化**：公开号/申请号/授权号/优先权号分开，raw 恒保留、归一化键带规则与置信度
  （`references/field_map.json`、`scripts/common.py`）。
- **同族归并**：只按显式来源链接、共享优先权或真实多优先权文档归并，关键词/主题命中永不并族
  （`references/family_rules.md`、`scripts/resolve_family.py`）。
- **法律状态不越权**：无官方登记 + 查询日期就 `unknown`；标准化 `status_observations`
  逐项 fail-closed（显式授权 + `official_register` 来源 + `verified_current` 严格为真 +
  文献号/法域/非 WO 办公局匹配 + 观察日等于 `as_of` 且生效日不晚于 `as_of`），不满足时
  保留观测并写明原因；二手聚合来源标 `secondary_unverified`，绝不当事实。
- **授权分级**：绿/黄/红/未知分级与能力降级，红源一律 `permission_denied`、不抓不展示
  （`references/source_authorization.md`）。
- **权利要求版本（source-located claim versions）**：`claim_versions`（列表/按版本名的映射）与
  `claims_files`/`claims` 文件引用都被解析成「版本 + 权利要求号 + 页码/行号定位」的条目；权利要求
  文件经 `scripts/ingest_files.py` 按真实字节解析后再按**归一化号码相等**挂到对应专利记录（绝不按
  标题/主题），缺来源定位的 claim 文本打 `overreach_flag`（权利要求描述越界），版本之间绝不合并
  （`references/claim_versions.md`、`scripts/build_result.py`）。
- **专利/技术文献双 lane 与覆盖口径**：逐条 `coverage.lane_counts`/`missing_lanes`/
  `query_provenance_missing`，沉默的只有专利或只有论文的检索会被显式报告，缺 lane 不补造
  （`references/query_templates.json`、`scripts/build_result.py`）。
- **号码/主题查询分流（number vs topic）**：每个查询被分类为 `number`/`topic`/`assignee`/
  `citation`/`npl`，主题查询按 `(term1 OR term2) AND (ipc/cpc)` 形状构建**可解释检索式**，
  并推导目标 lane；每条候选回挂 `matched_queries`/`query_match_basis`，写明是哪条查询、按什么
  证据（号码匹配/术语-分类重合/lane）把它筛出来，使「检索意图 ↔ 结果」对应可核对
  （`references/topic_query.md`、`scripts/build_query.py`）。
- **确定性风险分级与人工复核建议**：逐候选 `risk_grade`（high/medium/low）、
  `risk_factors`（code/severity/detail）、`human_review_recommended`、`review_actions`，
  顶层 `risk_summary`；只取自已记录证据（授权拒绝、权利要求缺定位、缺号码、法律状态
  冲突、授权未知/受限、同族未定、OCR 号码 flags、缺来源/日期/相关性依据），同一输入
  结果稳定，不替模型做相关性或法律结论（`references/risk_grading.md`）。
- **显式引证关系**：只从记录已写明的 `references`/`cited_by` 等字段抽取 `cites`/
  `cited_by`，目标按号码/DOI 归一化并与本次语料候选匹配，未命中目标显式标
  `observed_in_supplied_corpus: false` 并列在 `citation_diagnostics.unresolved_targets`；
  不查外部引证库、不声称穷尽（`references/citation_relations.md`）。
- **证据矩阵与真实预览**：`result.json` + `evidence_matrix.csv` + 真实渲染的
  `evidence_matrix.pdf`/`.png`；每条候选可被他人按 query_trace + 来源/版本/查询日 + 抽取规则复跑；
  真实读入时写入 `ingest_provenance`（逐文件字节数/引擎/声明工具依据/渲染页数/解析记录数）。

调用（一个案例、含真实文件、单命令自动读入 + 完整管线）：

```bash
python3 scripts/run_pipeline.py --input /input/case.json --files-root /input \
    --output /app/output/result.json --csv /app/output/evidence_matrix.csv \
    --preview-dir /app/work/run/output
```

也保留两段式显式调用（需要 `ingested_case.json` 产物时）：

```bash
python3 scripts/ingest_files.py --input /input/case.json --files-root /input \
    --work /app/work --out /app/work/ingested_case.json
python3 scripts/run_pipeline.py --input /app/work/ingested_case.json \
    --output /app/output/result.json --csv /app/output/evidence_matrix.csv \
    --preview-dir /app/work/run/output
```

自检（真实跑管线 + 断言不变量，194 项）：

```bash
python3 scripts/selftest.py --write-example-output
```

纯标准库 Python 3.8+，脚本本身无需安装、无需联网、无需凭证；≤50 个 UTF-8 文本文件、
每个 ≤500KB、总量 ≤2MB、无符号链接。最小示例见 `examples/README.md`（示意输出已标注为示例，
不冒充正式案例结果）。

## 好效果

与基础 Agent（无本 Skill，仅凭网页摘要拼答案）的对照，本 Skill 在固定案例上：

1. **正确性**：公开号/授权号分区、公开号与申请号不再混用；号码用统一规则归一化并保留
   raw；同族只按可复现的证据归并；法律状态不把转载页当官方登记；对传真件的合并 OCR 边界
   打标保留而不是静默改号；权利要求按版本+权利要求号+页码/行号定位保留，缺定位即打越界
   （权利要求描述是否越界被显式标记而非空泛复述）。
2. **完整性**：目标专利及其同族、同主题技术文献（DOI/venue 定位）、法律状态与权利范围
   （含逐版本的权利要求）、授权与保密限制的检索面都出结果，缺哪一面在
   `coverage`/`uncertainty` 里可见。
3. **可核验性**：每条候选含来源库名/版本/查询日期/定位、检索式、字段抽取规则与不确定项，
   便于他人逐条回官方库核对。
4. **检索意图对应**：号码查询定位到具体专利、主题查询给出可解释检索式并把命中的专利/技术
    文献回挂到对应查询，沉默的单 lane 或未被任何查询覆盖的候选都在 `coverage`/`matched_queries`
    里显式可见，不与基础 Agent 的关键词网页摘要混淆。
5. **稳与诚实**：空结果、冲突、字段缺失、授权不足、鉴权失败、限流都变成显式状态与不确定性，
   不补造文献、不虚报状态；本地固定案例 A/B 对照（同一输入、同一检查集）baseline 通过
   32/39 项、skill 通过 39/39 项，质量差 7/39（本地合同测量，非平台正式分数，详见
   `examples/README.md`）。

6. **机械增益证据与边界**：每次运行自动附 `gain_evidence`（normal 7/7 检查应用、degraded 仅
   1 项结构检查、6/6 污染反例被 normal 抓到且被 degraded 漏掉）与 `efficiency` 离线计数；
   明确声明这是本地验证层对照，不是平台基础 Agent 对照，不冒充官方分数。

效果以固定案例的对照运行与可核验记录为准；本说明不替代实际运行证据。