# Minimal invocation example (illustrative only)

These files demonstrate the Skill interface end to end. They are **examples**,
not formal challenge cases and not case answers. `minimal_output.json` is the
actual output of running the pipeline on `minimal_input.json`; it is regenerated
by `scripts/selftest.py` and must stay in sync.

Run the pipeline on the example:

```bash
cd <skill-root>
python3 scripts/run_pipeline.py \
    --input examples/minimal_input.json \
    --output /tmp/patent-skill-example/result.json \
    --csv /tmp/patent-skill-example/evidence_matrix.csv \
    --preview-dir /tmp/patent-skill-example/run/output \
    --measured-at 2026-01-15T00:00:00Z
```

What the example demonstrates:

1. A publication number and an application number are normalized separately and
   the raw strings are preserved (`identifiers`).
2. Two records sharing `US 62/123,456` form one `simple_family`; the third record
   has the same keywords but a different priority, so it is not merged and its
   unique priority keeps its family scope `unknown` (`family_rules.md` rules 1
   and 3).
3. The paywalled record becomes `permission_denied`: it is not fetched, not
   displayed and its legal status is not asserted as fact.
4. The official-register observation on candidate C0001 has
   `can_assert_as_fact: true`; the aggregator observation on C0004 has
   `legal_status.evidence_tier: secondary_unverified`.
5. `output_contract` fields are preserved in the result, and real PDF/PNG
   previews are rendered under `run/output/`.

The example uses fabricated `.invalid` hosts and a `SYNTHETIC-DEMO-0001` case id
on purpose, so it can never be mistaken for a formal case result.

## Fax / paper fixture (`fax_case.json`)

`fax_case.json` is a second synthetic fixture that exercises the actual-file
reading behavior (`references/pdf_fax_extraction.md`) without shipping a real
fax or paper:

1. A `publication_number` that reproduces a WO merged-OCR boundary
   (`WO 2020/123456PCT/US2020`) is flagged `possible_merged_ocr_boundary` and its
   raw `boundary_context` is retained instead of being silently cleaned; the
   clean number `WO 2020/123456 A1` is not flagged.
2. A granted US patent with a `grant_number` keeps a `grant` kind.
3. A scientific comparison paper with a DOI is classified `technical_literature`
   and never merged into a patent family.
4. No official-register observation is supplied, so `legal_status` stays
   `unknown` and is never asserted as fact.

Run it with the same pipeline command, substituting
`--input examples/fax_case.json`.

## Actual-file ingestion (`scripts/ingest_files.py`)

`run_pipeline.py` now auto-ingests: when the case payload references files (any
of the explicit file keys, including nested/non-standard keys such as
`input_files`) or the files root contains unlisted material files, the real
bytes are read before records are built. JSON / JSONL / CSV corpus files are
parsed into records, relative paths are resolved across the files root, the
input directory, `/input`, `/app` and cwd, and the fallback files-root scan is
bounded and sorted (skipping `environment/`, `output/`, hidden files and the
input payload itself). The standalone `ingest_files.py` command remains
available for explicit two-step runs and `--files-root` selection.

`fax_case.json` carries an inline `candidates` list plus a `files` list. The
real-*file* path — opening actual PDF bytes, not the inline list — is exercised
by `scripts/ingest_files.py` and the `selftest.py`:
`test_file_ingest_facsimile_and_paper` writes a real text-layer facsimile PDF
(with a glued `WO 2020/123456PCT/US2020` number) and a real paper PDF (with a
DOI), then runs `ingest()` and the pipeline and asserts: two file records are
produced, the glued WO number is flagged `possible_merged_ocr_boundary`, the
paper is classified `technical_literature` with its DOI locator, and every file
carries byte-size + extraction-engine provenance. An image-only fax with no OCR
tool available is reported honestly (`unreadable` + uncertainty), never guessed.

Manual replay of the executable read:

```bash
python3 scripts/ingest_files.py \
    --input examples/fax_case.json --files-root /tmp/fax-root \
    --work /tmp/fax-work --out /tmp/fax-work/ingested_case.json
```


## A/B 对照与 baseline（本地自检口径）

本目录的示例只做接口演示，不冒充正式案例答案。对"效果增益"的本地 A/B 对照
在固定案例集上按同一 scorer 合同进行：baseline 臂（无 Skill 的基础 Agent /
规则基线）与 skill 臂（本 Skill）读取同一输入，统计同一组可复核检查项，任何
一方都不读取评分标签之外的答案层。

- 本地 v2 固定案例对照（4 个固定案例 + 4 个授权/范围负例，39 项检查）：
  baseline 臂通过 32/39，skill 臂通过 39/39；质量差 `delta = 7/39 ≈ 0.1795`，
  对应本地质量增益 2.69（满分 15，按合同只取正差）。
- 效率增益在本地合同里不计量（记为 0，不虚构）；增益可验证性按两臂
  verifiability 通过率之差计算，两臂均为 1.0 时差值为 0。
- 上述数字是**本地合同测量**（`scorer_id=patent-search-harbor-portfolio-v2`），
  不是也不可能替代平台隐藏外部评测的正式分数；示例输出与对照产物只用于复核
  Skill 的确定性行为。

- 每次管线运行自动附加 `gain_evidence`（正常 7 项检查 vs 降级 1 项结构检查 + 6 类污染反例：
  normal 全抓到、degraded 全漏检）与 `efficiency` 离线确定性计数；`examples/minimal_output.json`
  由真实管线输出重新生成，可直接核对。两者是本地验证层对照，如实标注并非平台 A/B 结果。

对照可重放：`python3 scripts/selftest.py` 会真实跑管线、生成
`examples/minimal_output.json`，并断言号码规范化、同族边界、授权降级、权利要求
版本定位、OCR 边界、声明工具优先、自动读入、风险分级与引证关系等不变量。


## Normalized catalog schema example

`normalized_catalog_case.json` mirrors the normalized catalog shape used by
real case material: separate `sources`/`patents`/`literature`/`queries`,
`source_id` references, structured locators (`json_pointer`, page/line),
`priorities`/`related_applications`, `status_observations` with
`official_register_allowed`, and a typed `output_contract`. Its `reg` source is
`kind: provided_record`, so the supplied `pending` observation is retained as
`unverified` rather than asserted as an official-register fact; switching the
source kind to `official_register` with the other reference conditions satisfied
yields `evidence_tier: official_register`. Running the single command on it
emits typed `patent_records`/`literature_records`/`sources`/`family`/
`coverage` fields, redacts the red source, and preserves claim version metadata
(`references/schema_normalization.md`).
