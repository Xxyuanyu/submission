---
name: apparatus-route-editor
description: Turn apparatus lists, connection prose, numbered operating steps and staged technical routes into an editable, source-grounded SVG diagram with real PDF/PNG exports. Use when a scientific task asks for an experimental setup diagram, process-flow drawing, material-flow map, step sequence or technical-route figure where component names, connection directions, step order and editable source files must be checkable against the input material.
---

# Apparatus & Technical Route Editor

把装置清单、工艺描述、编号步骤或阶段路线，变成**可追溯、可编辑、可导出**的装置图 / 流程图 / 技术路线图。判断标准不是"像不像"，而是三件事：每个图元能否回到原文、连接与先后方向是否成立、别人能否打开源文件改一个标注再复跑。

## 适用与边界

- 适用：装置结构与接口、管路连接、物料 / 能量 / 信号流向、并行支路与回流、编号步骤、阶段里程碑、技术路线依赖。
- 明确不做：数值拟合与统计分析、实验方案科学合理性评审、论文排版与投稿格式适配。
- 材料没有写出的部件、接口、方向或阶段一律进 `uncertainty`，**不补造**。

## 调用方式

```bash
python scripts/run.py all --input <case_dir> --work <work_dir> --out <output_dir>
```

分阶段定位问题：

```bash
python scripts/run.py prep  --input <case_dir> --work <work_dir>
python scripts/run.py build --input <case_dir> --work <work_dir> --out <output_dir>
python scripts/run.py check --input <case_dir> --work <work_dir> --out <output_dir>
```

平台运行时为 `--input /input --work /app/work --out /app/output`。每个阶段先写中间件再进入下一阶段，失败也留下可检查产物。

## 输入

`<case_dir>/case.json` 是唯一入口。支持字段：

| 字段 | 含义 |
|---|---|
| `case_id` | 输入标识，写入所有产物 |
| `task` / `instruction` | 题面任务描述 |
| `material` / `materials` / `sources` | 材料文件路径（字符串 / 列表 / 角色字典）；支持 `.md/.txt/.csv/.json/.pdf`，PDF 需运行时存在 `pdftotext` 或 `pypdf`/`fitz` |
| `material_text` / `source_text` | 直接内联的材料正文，可与文件路径并用 |
| `components` / `entities` / `nodes` | 显式部件清单；`id/label/type/zone/step/source` |
| `connections` / `flows` / `relations` / `edges` | 显式连接；`subject/object/predicate/evidence/condition` |
| `steps` | 编号步骤；`number/label/zone/evidence` |
| `stages` / `zones` | 有序阶段 / 工作区；`id/label/order` |
| `graph` / `graph_file` / `spec_file` | 显式图规格，优先于自动抽取，但仍做接地校验 |
| `aliases` / `declarations` | 同义名合并、实体类型与工作区声明 |
| `canvas` / `export` | 画布尺寸与 PNG DPI |
| `edits` | 源保留编辑列表（见下） |
| `output_contract` | 需要交付的字段清单；无法映射的字段进 `unmapped_contract_fields` |

最小 `case.json`（内联材料 + 显式部件/连接）：

```json
{
  "case_id": "demo",
  "material_text": "原料罐流向蠕动泵。蠕动泵泵入反应釜。",
  "components": [
    {"id": "C1", "label": "原料罐", "type": "material", "zone": "feed"},
    {"id": "C2", "label": "蠕动泵", "type": "pump", "zone": "feed"},
    {"id": "C3", "label": "反应釜", "type": "vessel", "zone": "reaction"}
  ],
  "connections": [
    {"subject": "C1", "object": "C2", "predicate": "flows_to", "evidence": "原料罐流向蠕动泵"},
    {"subject": "C2", "object": "C3", "predicate": "pumped_into", "evidence": "蠕动泵泵入反应釜"}
  ]
}
```

没有显式 spec 时进入自动模式：抽取编号步骤、中英文"由…组成 / consists of…"部件清单，以及本体中登记的连接 / 流向谓词。自动模式无法确认的关系会被排除并写入 uncertainty。

## 处理流程

1. **ingest**：归一化输入，折叠软换行，读取文本 / 表格 / JSON / PDF 文本层；路径解析失败写入 `missing`。
2. **extract**：生成接地台账。实体带 `type/zone/step/aliases/char_span`；关系带 `glyph/effect/direction/evidence_strength`。标签不在原文 → `ungrounded` 并排除；证据 quote 不在原文 → 降级。
3. **layout**：按工作区泳道排布（进料→预处理→反应→分离→检测→收集→控制，或声明的自定义阶段顺序）；带编号步骤显示 `step` 徽标；回流走右侧回路。
4. **svg**：分层可编辑 SVG——文字为 `<text>/<tspan>`，节点/边带 `data-*` 溯源，图例与图元同源。
5. **edit**（可选）：按 `<g id>` 块级原地修改，只替换目标块字节，块外逐字保留。支持 `relabel_node / set_zone / set_step_number / set_flow_direction / set_edge_condition / set_evidence / move_node / delete_edge / retitle`。新标签不在原文则拒绝。
6. **export**：matplotlib 优先（矢量 PDF + 嵌入字体 + 300dpi PNG）；不可用时降级到纯标准库 PDF（字体不嵌入，如实记录），PNG 说明缺失原因。
7. **check**：16 项门控（见下）。
8. **result**：按 `output_contract` 映射真实产物，`status=complete/partial/failed`。

## 语义本体（`scripts/ontology.py`）

- **实体类型**：component / vessel / pump / valve / heater / cooler / separator / detector / material / product / waste / energy / signal / step / stage / entity，各自有固定填充与描边。
- **工作区**：`feed → preparation → reaction → separation → detection → collection → control`；声明 `stages` 时可用自定义有序阶段。
- **关系 → 端点样式**：
  - 物料流（`flows_to/feeds/pumped_into/produces/...`）→ 实线箭头
  - 物理连接（`connects_to/coupled_to`）→ 无向直线
  - 能量 / 信号 / 依赖（`heats/cools/controls/monitors/depends_on`）→ 虚线箭头
  - 回流（`recycles_to/returns_to`）→ 右侧回路箭头并标 `feedback`
  - 顺序（`step_next/parallel_with`）→ 箭头 / 直线
  - 包含（`part_of/contains`）→ contain；阻断（`blocks/stops`）→ tee
- **证据强度**：direct / indirect / inferred / uncertain。只有原文逐字 quote 可标 direct。

## 输出

`<output_dir>/`：

| 文件 | 内容 |
|---|---|
| `figure.svg` | 分层可编辑源（主交付） |
| `figure_edited.svg` | 原地编辑后的版本（仅当有 edits） |
| `figure.pdf` / `figure.png` | 运行时真实渲染；提交包不内嵌二进制，以 `export_report.json` 记录 SHA/字节/DPI/字体 |
| `result.json` | 主结果、契约映射、counts、verification、uncertainty |
| `sources.json` | 逐元素来源 quote、`char_span`、别名合并 |
| `ledger.json` / `layout.json` | 接地台账与布局（含工作区、步骤、图例） |
| `change_log.json` / `edit_report.json` | 版本、编辑记录、人工确认项 |
| `check.json` | 16 门控结果 |

## 门控（`scripts/check.py`）

G1 SVG 解析 / G2 文字可编辑 / G3 溯源属性 / G4 接地 / G5 图例一致 / G6 流向语义 / G7 几何 / G8 PDF / G9 PNG / G10 源保留编辑 / G11 对比度 / G12 幂等 / **G13 工作区布局** / **G14 步骤顺序** / **G15 流闭合** / **G16 证据记录**。加粗为本题专项门。

## 依赖与降级

- 必需：Python 3.9+ 标准库（核心管线、SVG、stdlib PDF 兜底均为纯标准库）。
- 可选：`matplotlib`（矢量 PDF + PNG）；PDF 文本层可用 `pdftotext` 或 `pypdf`/`fitz`。中文字体运行时探测，找不到时如实记录。
- 无网络依赖、无个人路径；同输入双跑 SVG/PDF 字节一致。

## 异常处理

- 材料路径解析失败 → `missing`，用其余材料出图并说明。
- PDF 无文本层 → 记 `pdf_text_unavailable`，请提供文本材料；不 OCR 猜测。
- 标签无原文依据 → `ungrounded`，排除并进 uncertainty。
- 谓词不在本体 → `relation_type_unknown`，跳过该边。
- 编辑目标缺失 / 歧义 / 新标签无依据 → 拒绝该编辑，块外不变。
- 任一 fail 门 → `status=partial`；无 SVG → `failed`。

## 自查

```bash
python scripts/selfcheck.py --skill .
```

检查文件数（≤50）、单文件（≤500KB）、总量（≤2MB）、UTF-8、Python 语法、无二进制后缀、无个人路径、三案产物齐备、契约全映射、零 fail 门、渲染证据完整。
