---
name: source-value-chart-editor
description: Turn a paper's data tables into editable, source-grounded scientific charts (bar / line / scatter / box / heatmap) with verifiable glyph-to-cell mapping, annotation QA, source-preserving edits and real PDF/PNG export.
---

# 科研数据图表生成与编辑 Skill

把一个案例目录里的数据表（CSV / Markdown 表格 / 内嵌数值）与可选的排版声明，转换成**可编辑、可溯源、可核验**的科研数据图表。核心保证：每个图元（柱、点、单元格、误差线）都能回到源表的**文件 + 列 + 行 + 原始值**；文字是可编辑的 `<text>` 而非路径；导出是真实渲染的矢量 PDF 与 300dpi PNG；编辑采用保留来源的 XML 块级原地替换。

> 本 Skill 只依赖标准库核心。matplotlib 为**可选增强**：存在时导出嵌入字体的矢量 PDF 与 PNG；缺失时自动退回纯标准库 PDF 并在 `export_report.json` 如实记录，不编造渲染结果。

## 1. 何时使用

- 输入是一张或多张数值表，需要生成符合学术规范的图表；
- 需要证明图上每个数值来自源表哪一行哪一列（双向映射）；
- 需要对图做局部编辑（改标题、改刻度、改系列颜色、改轴单位、移动图元）且保留溯源；
- 需要可编辑源文件（SVG）+ 合规导出件（PDF/PNG）同时交付。

## 2. 调用步骤

单条命令跑完整管线：

```bash
python scripts/run.py all \
  --input /path/to/case \     # 含 case.json + 数据表 + 说明材料
  --work  /path/to/work \     # 中间产物（ledger/data/spec/chart/digests）
  --out   /path/to/output     # 交付产物（见下表）
```

也可分阶段调试：

```bash
python scripts/run.py prep  --input ... --work ...   # 到 chart model 为止
python scripts/run.py build --input ... --work ... --out ...  # 追加 SVG/编辑/导出/标注
python scripts/run.py check --input ... --work ... --out ...  # 追加门控 + result.json
```

每个阶段把产物落盘后才进入下一阶段，中断后可直接从 work 目录检查中间结果。

## 3. 输入约定

`case.json`（缺省字段均自动推断）：

```json
{
  "case_id": "case-01",
  "materials": [{"location": "material.md"}],
  "data": [{"location": "data.csv"}],
  "chart": {
    "type": "bar",
    "x": {"column": "Group"},
    "series": [
      {"column": "Control (%)", "error_column": "Control SD"},
      {"column": "Treated (%)", "error_column": "Treated SD"}
    ]
  },
  "edits": [
    {"op": "retitle", "value": "Cell viability after treatment"}
  ],
  "output_contract": {
    "editable_source": "figure.svg",
    "export": "figure.pdf",
    "sources": "sources.json",
    "mapping": "mapping.json",
    "change_log": "change_log.json",
    "annotation": "annotation.json",
    "check": "check.json"
  }
}
```

- `chart` 可省略：脚本按列类型推断图型、x 列与系列，并把含 `SD/SE/标准差/误差/error` 的列识别为误差列而非独立系列。
- `edits` 可省略：无编辑时 G11 记为 `warn: no edit requested`（如实，不是失败）。
- 数据来源支持 `location / uri / url / name / file`，可指向 CSV、TSV、Markdown 表格或带表格的文本。

## 4. 输出产物

| 文件 | 说明 |
|---|---|
| `figure.svg` | 可编辑源：每个图元带 `data-source-file/column/row/value` 溯源属性；轴刻度、图例、标题均为真实 `<text>` |
| `figure_edited.svg` | 仅当有 `edits` 时生成：原地编辑后的 SVG，未触及的字节保持不变 |
| `figure.pdf` | 真实渲染的矢量 PDF（运行时生成；matplotlib 后端嵌入字体、文字可选中） |
| `figure.png` | 真实渲染预览（运行时生成，300dpi） |
| `sources.json` | 每个图元回溯到的源单元格：文件、列、行、原始值 |
| `mapping.json` | 双向索引：图元 ↔ 源单元格，支持从数据定位图元与反向核对 |
| `annotation.json` | 轴/单位/图例/值域/误差线/图名等 7 类标注审计 |
| `change_log.json` | 版本、编辑、源数据版本、是否需人工确认 |
| `edit_report.json` | 编辑应用/拒绝明细与溯源属性保留数（有编辑时） |
| `export_report.json` | 导出后端、字体、PDF/PNG 字节数、SHA-256、DPI、是否嵌入字体、页尺寸 |
| `check.json` | 12 项门控 pass/warn/fail 与 digests |
| `result.json` | 汇总状态、`output_contract_map`、`unmapped_contract_fields`、`uncertainty` |

> 提交包示例输出目录中不含 PDF/PNG 二进制：平台 Skill 资源仅接受 UTF-8 文本。真实渲染由 `export_report.json` 的 SHA-256 / 字节数 / DPI / 字体嵌入状态证明；运行时脚本会重新生成二进制。

## 5. 12 项门控（check.json）

G1 数据表解析、G2 单元格覆盖、G3 图元类型合法、G4 图元有源、G5 值保真（图元几何↔源值一致）、G6 双向映射完整、G7 版面无重叠越界、G8 误差线/误差列一致、G9 图例与系列一致、G10 标注齐全（轴/单位/图例/图名）、G11 来源保留编辑、G12 双跑幂等（digests 一致）。

- `fail`：数据保真或溯源硬伤，必须修复。
- `warn`：如无编辑请求、首跑基线，属实记录，不伪装通过。
- `pass`：该门通过。

## 6. 依赖与降级

- **必需**：Python 3.8+ 标准库（json / csv / re / xml / hashlib / argparse / pathlib）。
- **可选**：matplotlib + numpy。存在时走 matplotlib 后端（矢量 PDF 嵌入字体、300dpi PNG）；不存在时走纯标准库 PDF 兜底，导出报告如实标注 `backend`，不伪造 PNG。
- **字体**：按图中字符自动探测。拉丁用 DejaVu Sans；含 CJK 时探测系统字体（如 Microsoft YaHei），找不到则如实记录。SVG 字体栈含 CJK 回退。

## 7. 异常处理

- 缺失数据表 / 无数值列 / 系列绑定失败 → 进 `data/issues` 与 `result.uncertainty`，不补造数据；
- 图型或列推断不确定 → 走推断路径并在 `uncertainty` 标注 `spec_inferred`；
- 编辑目标不存在或操作非法 → 记入 `edit_report.edits_rejected`，保留其余编辑，不中断；
- 某阶段抛错 → run.py 打印 `{"stage":"error","traceback":...}` 并以非零码退出，已落盘产物保留。

## 8. 最小示例

```bash
python scripts/run.py all \
  --input examples/input/case-01 \
  --work /tmp/chart-work/case-01 \
  --out  /tmp/chart-out/case-01
# 期望：12 图元 / 10 契约字段全部 mapped / 0 fail
cat /tmp/chart-out/case-01/result.json
```

三个随包案例覆盖：case-01 显式 spec 分组柱状图（带误差线），case-02 折线图 + 双编辑（G11 通过），case-03 中文材料 + 推断 spec（CJK 字体 + 推断路径）。全部为脚本真实运行产物，非官方案例答案。

## 9. 证据原则

- 所有数值、字段、结论必须能在输入材料中精确命中；缺的进 `uncertainty` / `issues`，不补值。
- `result.json.output_contract` 映射到真实存在的文件；`unmapped_contract_fields` 为空才算契约完整。
- 真实数字见 `BUILD_REPORT.md`，全部来自本地实跑，未编造评分或运行日志。
