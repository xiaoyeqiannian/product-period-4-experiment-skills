# 显式引证关系（只提取记录中已报告的链接）

`build_result.py` 从每条记录里**已经写明**的引证字段抽取关系，写入候选的
`citation_relations[]` 与顶层 `citation_diagnostics`。不查询任何外部引证库，
不推断未报告的引用，也不把"观察到"当成"穷尽"。

## 字段与方向

- 记录引用他人（`cites`）：`references`、`cited_references`、
  `backward_citations`、`citations`、`citation_references`；
- 他人引用记录（`cited_by`）：`cited_by`、`forward_citations`、`citing`、
  `citing_documents`、`citation_of_this`；
- 条目可为字符串或对象（`publication_number`/`number`/`identifier`/`id`/`doi`/
  `target`/`locator`/`url`，可选 `title`、`context`/`sentence`、`direction`）。
  `direction`/`relation` 显式写 `cited_by`/`forward` 或 `cites`/`backward` 时以显式
  值为准。

## 目标归一化与语料内匹配

- DOI 形态的目标归为 `technical_literature`，归一化为小写 DOI；
- 国家前缀号码（WO/US/EP/JP/CN/...）用 `common.normalize_identifier` 归一化，
  lane 为 `patent`；其余目标保留原文本，lane 为 `unknown`；
- 在本次候选集合里按归一化号码/DOI 查找目标：命中则写 `matched_candidate_id` 且
  `observed_in_supplied_corpus: true`；未命中仍保留该行并标 `false`，目标列入
  `citation_diagnostics.unresolved_targets`；
- `citation_diagnostics` 记录 `relation_count`、`by_relation` 计数、
  `candidates_with_relations`、`unresolved_targets` 与"非穷尽"说明。

该关系只作为可复核证据行使用：不据此自动合并同族、不据此推断法律状态或权利
要求范围。
