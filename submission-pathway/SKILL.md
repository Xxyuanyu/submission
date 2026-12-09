---
name: biological-pathway-editor
description: Build an editable, evidence-grounded biological mechanism / signalling pathway diagram from scientific prose or an explicit graph spec. Use when a task asks to turn biology text into a mechanism diagram, pathway figure, or regulation network with correct entity naming (gene vs protein), typed arrows (activation/inhibition/phosphorylation/binding/transport), subcellular compartment layout, feedback loops, a self-consistent legend, editable SVG, and real PDF/PNG exports.
---

# Biological Pathway Editor

把一份生物机制材料或显式图规格，变成**可复核、可编辑、可导出**的机制图/通路图。核心不是"画得像"，而是三件事：每个实体与每条边都能回到原文、图例/配色/箭头语义自洽、别人能打开源文件改一个标签再重新导出。

## 适用与边界

- 适用：受体—胞内—核内通路、激酶级联、调控网络、反馈环、蛋白复合物、修饰与转运、带区室的机制图。
- 不适用（明确不做）：数值统计与统计分析、实验方案设计、论文写作与版式美化、组学热图的统计结论。这些由相邻课题承担。
- 未知关系、证据不足、命名歧义一律标进 `uncertainty`，**不补造**。

## 调用方式

```bash
python scripts/run.py all --input <case_dir> --work <work_dir> --out <output_dir>
```

分阶段（便于定位失败）：

```bash
python scripts/run.py prep  --input <case_dir> --work <work_dir>
python scripts/run.py build --input <case_dir> --work <work_dir> --out <output_dir>
python scripts/run.py check --input <case_dir> --work <work_dir> --out <output_dir>
```

平台运行时对应 `--input /input --work /app/work --out /app/output`。每阶段先写自己的中间件再进入下一阶段，任一步失败都留下可检查的产物。

## 输入

`<case_dir>/case.json` 为入口。支持字段（均可选，除 case_id）：

| 字段 | 含义 |
|---|---|
| `case_id` | 输入标识，写进所有产物 |
| `material` / `materials` / `sources` | 材料文件路径（字符串、列表或角色字典）；支持 `.md/.txt/.csv/.json` |
| `graph` / `graph_file` | 显式实体/关系规格，`graph_file` 指向同目录 JSON（权威，但仍做接地校验） |
| `caption` / `figure_id` / `figure_kind` | 图题与标识 |
| `species` / `aliases` / `declarations` | 物种前缀、同义名合并、实体声明（如 `{ "Frizzled": {"compartment":"plasma_membrane"} }`） |
| `compartments` / `encoding` / `naming_rules` | 区室、颜色/线宽/大小编码、命名规则声明 |
| `canvas` / `export` | 画布尺寸、PNG DPI |
| `edits` | 源保留编辑列表（见下） |
| `output_contract` | 需要交付的字段清单；无法映射的字段进 `unmapped_contract_fields` |

`graph.json` 结构（最小示例）：

```json
{
  "entities": [
    {"id":"E01","label":"EGF","type":"ligand","compartment":"extracellular"},
    {"id":"E02","label":"EGFR","type":"receptor","compartment":"plasma_membrane"}
  ],
  "relations": [
    {"id":"R01","subject":"E01","predicate":"binds","object":"E02",
     "evidence":"EGF binds EGFR at the plasma membrane"}
  ]
}
```

没有 `graph.json` 时自动抽取：用 ontology 里的生物谓词表（激活/抑制/磷酸化/泛素化/结合/募集/转运/定位…）在材料中做确定性模式抽取（中英文）。复杂句式建议提供显式 spec——自动路径会把它无法确认的部分写进 uncertainty。

## 处理流程

1. **ingest**：归一化输入，折叠软换行、剥离 markdown 标题，解析材料与显式规格；路径无法解析记入 `missing`。
2. **extract**：生成接地台账。实体带 `type/compartment/species/aliases/char_span`；关系带 `glyph/polarity/effect/evidence_strength/feedback`。标签不在原文 → `ungrounded` 并排除；证据 quote 不在原文 → `evidence_not_in_source` 并降级。
3. **layout**：区室按 `extracellular → membrane → cytoplasm → nucleus → organelle` 排纵向泳道；节点在带内按最长路径分层（上游在上）；环被识别为 `feedback` 边走右侧回路。
4. **svg**：分层可编辑 SVG——文字是 `<text>/<tspan>`，基因为斜体（`font-style="italic"`），每个节点/边带 `data-*` 溯源，5 类箭头样式（`arrow/tee/diamond/dashed/line/contain`）。
5. **edit**（可选）：对现有 SVG 做 `<g id>` 块级原地修改，只替换目标块字节，块外逐字保留并记录摘要。支持 `relabel_node / set_polarity / set_evidence / set_compartment / set_gene_style / set_edge_condition / move_node / delete_edge / retitle`。新标签不在原文则拒绝。
6. **export**：matplotlib 优先（矢量 PDF + 嵌入字体 + 300dpi PNG）；不可用时降级到纯标准库 PDF（字体不嵌入，如实记录），PNG 说明缺失原因。
7. **check**：16 项门控（见下）。
8. **result**：按 `output_contract` 映射真实产物，`status=complete/partial/failed`。

## 生物语义约定（`scripts/ontology.py`）

- **实体类型**：gene（斜体）、protein、complex（六边形）、receptor、ligand、enzyme、small_molecule、cell_type、process、compartment。基因全大写短符号默认判为 gene；声明优先。
- **关系类型 → 端点样式**：
  - 激活类（activates/promotes/induces/expresses…）→ `arrow`
  - 抑制/降解类（inhibits/represses/degrades…）→ `tee`（T 形抑制线）
  - 修饰类（phosphorylates/ubiquitinates/acetylates/methylates…）→ `diamond`（菱形）
  - 转运/募集类（translocates/recruits/transports）→ `dashed`
  - 结合类（binds/interacts_with/forms_complex_with）→ `line`
  - 定位类（localizes_in/part_of）→ `contain`
- **区室**：声明缺失时按类型保守推断（receptor→膜、ligand→胞外、gene→核、process→胞质），并标 `compartment_inferred`。**受体不得画在核内**（G13 检查）。
- **证据强度**：direct / indirect / inferred / uncertain。声明缺失时：有原文证据 quote 记 direct，否则 inferred。
- **别名**：`aliases` 合并同义名/旧名；关系可用别名引用实体；合并记录进 `sources.json`。

## 输出

`<output_dir>/`：

| 文件 | 内容 |
|---|---|
| `figure.svg` | 分层可编辑源（主交付） |
| `figure_edited.svg` | 原地编辑后的版本（仅当有 edits） |
| `figure.pdf` / `figure.png` | 运行时真实渲染；提交包内以 `export_report.json` 记录 SHA/字节/DPI/字体嵌入 |
| `result.json` | 主结果、契约映射、counts、verification、uncertainty |
| `sources.json` | 逐元素来源引用、`char_span`、别名合并 |
| `ledger.json` / `layout.json` | 接地台账与布局（含区室带、图例） |
| `change_log.json` / `edit_report.json` | 版本、编辑记录、人工确认项 |
| `check.json` | 16 门控结果 |

`result.json` 保留 `case_id`、`status`、`output_contract_map`、`artifacts`、`counts`、`verification`、`uncertainty`、`unmapped_contract_fields`。`partial` 必须写明限制。

## 门控（`scripts/check.py`）

G1 SVG 解析 / G2 文字可编辑 / G3 溯源属性 / G4 接地 / G5 图例一致 / G6 极性语义 / G7 几何 / G8 PDF / G9 PNG / G10 源保留编辑 / G11 对比度 / G12 幂等 / **G13 区室布局** / **G14 调控语义** / **G15 命名规范（基因斜体）** / **G16 反馈与证据强度**。加粗为本题生物专项门。

## 依赖与降级

- 必需：Python 3.9+ 标准库（核心管线、SVG、stdlib PDF 兜底全部纯标准库）。
- 可选：`matplotlib`（矢量 PDF + 嵌入字体 + PNG）；缺失时 PDF 走 stdlib（字体不嵌入）、PNG 缺失并如实记录。中文字体从系统路径探测，找不到则如实记录 `font=""`。
- 无网络依赖，无个人路径，产物可重复（双跑 SHA 一致）。

## 异常处理

- 材料路径解析失败 → `missing`，用其余材料出图并说明。
- 实体标签无原文依据 → `ungrounded`，排除并进 uncertainty。
- 谓词不在本体 → `relation_type_unknown`，跳过该边。
- 证据 quote 不在原文 → `evidence_not_in_source`，状态降级。
- 编辑目标块缺失/歧义/新标签无依据 → 该编辑拒绝，块外不变。
- 任一门控 fail → `status=partial`；无 SVG → `failed`。

## 自查

```bash
python scripts/selfcheck.py --skill .
```

检查文件数（≤50）、单文件（≤500KB）、总量（≤2MB）、UTF-8、Python 语法、无二进制后缀、无个人路径、三案产物齐备、契约全映射、零 fail 门、渲染证据完整。
