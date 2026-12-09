---
name: scientific-diagram-editor
description: 将科研论文/材料中的实体与关系整理为可编辑学术关系示意图（editable relationship schematic），输出带页级溯源的可编辑 SVG、矢量 PDF、真实渲染预览 PNG，并支持在源 SVG 上做保留溯源的原地编辑。适用于把方法部分的机制/通路/信号关系画成可直接投稿的图。
---

# Scientific Diagram Editor

## 这个 Skill 解决什么

论文里"文字描述的机制"要变成图时，三个最容易丢分的问题：

1. **结构错**：上下游画反、包含关系画成并列、抑制/激活画成同一种箭头。
2. **不可编辑**：交付的是一张位图，改一个标签要重画整张图。
3. **无溯源**：图里的词和原文对不上，审稿人无法核验。

本 Skill 用确定性脚本把这三件事变成可核验的产物：层级位置来自关系图本身（最长路径），抑制/激活用不同图元（tee bar / arrow），每个图元带 `data-*` 溯源属性，编辑是 SVG 块级原地补丁而非重绘。

## 输入

一个案例目录，至少包含 `case.json`，以及它声明的材料文件：

```
case-01/
  case.json       # 入口：case_id, material, figure_kind, canvas, export,
                  #       output_contract, 可选 graph_file / edits
  material.md     # 论文正文片段（.md/.txt/.rst），或 .csv/.json 数据表
  graph.json      # 可选：显式 {"entities":[], "relations":[]} 图规范
```

`case.json` 关键字段：

| 字段 | 作用 |
|---|---|
| `material` / `materials` | 材料文件引用（字符串、列表或按角色的字典） |
| `graph` / `graph_file` | 显式图规范；给出后进入 spec 模式，否则自动抽取 |
| `figure_id` / `caption` | 图号与图题 |
| `canvas` | `width_mm`、`height_mm`（0 表示自适应）、`margin_mm` |
| `export` | `png_dpi`、`target_width_mm` |
| `edits` | 可选编辑列表，见"原地编辑" |
| `output_contract` | 需要交付的字段清单 |

## 调用（一步跑完整管线）

```bash
python scripts/run.py all \
  --input /path/to/case-01 \
  --work  /path/to/work \
  --out   /path/to/output
```

`all` 逐阶段打印一行 JSON（`ingest → extract → layout → svg → [edit] → export → check → result`），后一阶段失败时前面的产物仍在，便于定位。也可单步：

```bash
python scripts/run.py prep   --input ... --work ...   # ingest + extract
python scripts/run.py build  --input ... --work ... --out ...   # layout + svg + edit + export
python scripts/run.py check  --input ... --work ... --out ...   # 12 项门控
```

平台运行时对应：

```bash
python /skills/weekly-skill/scripts/run.py all --input /input --work /app/work --out /app/output
```

## 输出

`--out` 目录（真实产物，非占位）：

| 文件 | 内容 |
|---|---|
| `figure.svg` | 可编辑源：分层 `<g>`、可编辑 `<text>`、每元素 `data-*` 溯源 |
| `figure_edited.svg` | 仅在有 `edits` 时生成：原地编辑后的源文件 |
| `figure.pdf` | 矢量 PDF，文字可选中；matplotlib 后端嵌入字体（**运行时产物**） |
| `figure.png` | `png_dpi` 指定的真实渲染预览（**运行时产物**） |

> 说明：平台只允许 Skill 资源为 UTF-8 文本，因此随包 `examples/output/case-*/` 中的
> PDF/PNG 预览以 `figure.pdf.b64.txt` / `figure.png.b64.txt`（base64 文本）保存，
> 文件头注明原字节数；运行时 `run.py` 会在 `--out` 目录生成真实二进制 PDF/PNG。
> selfcheck 会解码校验这些 base64 且核对文件签名。
| `sources.json` | 每个实体/关系的原文引文与 char span |
| `change_log.json` | 版本、元素级编辑、需人工确认项 |
| `edit_report.json` | 有编辑时：逐条结果、源文件 SHA-256、溯源保留证明 |
| `export_report.json` | 后端、字体嵌入、页尺寸、DPI、像素宽度 |
| `check.json` | 12 项门控的 pass/warn/fail 与证据 |
| `result.json` | `output_contract` 映射、状态、不确定性清单 |

## 两种抽取模式

- **spec 模式**：`case.json` 给了 `graph`/`graph.json` 时，实体与关系照规范取，但每个标签和证据引文仍要在原文中逐字命中；命中不了就降级为 `ungrounded` 并从图中排除，记入 `uncertainty`。
- **auto 模式**：无规范时，用确定性规则从正文抽取 `A <谓词> B`（中英文谓词表在 `extract.py`）。主语在最近的前序谓词/并列连词之后取，宾语在下一个谓词/连词之前取；软换行在 ingest 阶段折叠，保证标签是原文连续子串。

关系类型决定图元与极性：激活/上调/促进 → arrow + positive；抑制/阻遏/降低 → tee bar + negative；结合/相互作用 → line/bidirectional；包含/组成 → contain。**方向由关系图的最长路径计算，不由阅读顺序决定。**

## 原地编辑（保留来源的编辑）

`case.json` 的 `edits` 支持：

```json
"edits": [
  {"op": "relabel_node", "target": "node-E02", "value": "ATM"},
  {"op": "set_polarity", "target": "edge-R02", "value": "positive"},
  {"op": "set_edge_condition", "target": "edge-R05", "value": "after DNA damage"},
  {"op": "move_node", "target": "node-E03", "dx": 0, "dy": 6},
  {"op": "delete_edge", "target": "edge-R09"},
  {"op": "retitle", "text": "New figure title"}
]
```

编辑通过 `id` 精确定位一个 `<g>` 块，**只替换该块的字节**，块外内容逐字保留；`edit_report.json` 记录源文件/输出文件 SHA-256、溯源属性是否全部保留、文字是否仍可编辑。被拒编辑（目标不存在、新标签不在原文、无变化）不会静默吞掉，而是写进 `edits_rejected` 和 `uncertainty`。

## 依赖与降级

- **核心管线**：纯 Python 3 标准库（无第三方依赖），保证任何镜像都能生成可编辑 SVG 与全部 JSON。
- **PDF/PNG**：优先 matplotlib（真实矢量 PDF + 嵌入字体 + 指定 DPI 的 PNG）；缺失时自动降级到自写 PDF 1.4 writer（标准 14 Helvetica、文字可选中、但不嵌入字体），并在 `export_report.json` 如实记录 `font_embedded=false`；PNG 无降级路径时会跳过并记录原因。
- **中文字体**：PNG 渲染时探测常见 CJK 字体路径（Noto Sans CJK / 微软雅黑 / 苹方 / 文泉驿），命中则嵌入；未命中则如实报告，不伪造字形。SVG 字体栈始终包含 CJK 回退族。

## 异常处理

- 材料引用无法解析 → `context.missing` 记录字段与原因，图用其余材料构建，缺口进 `uncertainty`。
- 标签不在原文 → `ungrounded`，该实体及相关关系从图中排除，不补值、不编造。
- 同层节点超出画布 → 自动拆成多行；门控 G7 断言盒内无重叠、无越界。
- 无编辑请求 → G10 记 `warn`（"no edit requested"），不谎报通过。
- 首次运行 → G12 记 `warn` 并记录摘要；同参数重跑比对摘要后转 `pass`。

## 证据与诚实边界

- 不编造正式案例答案、评分、日志。所有示例产物由本包脚本实跑生成。
- `result.json` 的 `status` 由门控真实推导：有 fail → `partial`/`failed`，有 warn → `partial`，全 pass → `complete`。
- `output_contract` 中无法映射的字段进 `unmapped_contract_fields` 并说明原因，不用占位符填充。

## 最小示例

```bash
python scripts/run.py all --input examples/input/case-02 \
  --work /tmp/w --out /tmp/o
# /tmp/o 含 figure.svg / figure_edited.svg / figure.pdf / figure.png /
#       sources.json / edit_report.json / check.json / result.json
# case-02 实测：12/12 pass，result.status=complete，2 条编辑全部生效
```
