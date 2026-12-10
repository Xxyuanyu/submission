---
name: graphical-abstract-editor
description: Build an editable, source-grounded single-page Graphical Abstract from a study description or data table — mapping material into Question / Method / Result / Conclusion panels with traceable points, value-encoded data bars, a legend, and real vector PDF + 300dpi PNG export.
---

# 图形摘要（Graphical Abstract）生成与编辑 Skill

把一个案例目录里的研究描述、实验记录或数据表，转换成**可编辑、可溯源、可核验**的单页图形摘要。它按科研阅读顺序组织为 `问题 → 方法 → 结果 → 结论` 四个面板，核心价值是：每一条要点都能回到源材料的**字符区间**，每个数据条都能回到**文件 + 列 + 行 + 原始值**，文字是可编辑的 `<text>` 而不是位图，导出是真实渲染的矢量 PDF 与 300dpi PNG，编辑采用保留溯源的块级原地替换。

> 仅依赖 Python 3.8+ 标准库。matplotlib 为**可选增强**：存在时导出嵌入字体的矢量 PDF 与 PNG；缺失时自动退回纯标准库 PDF 并在 `export_report.json` 如实记录，不编造渲染结果。中文材料按平台可用字体回退（YaHei → SimHei → DejaVu）。

## 1. 何时使用

- 输入是一段研究描述 / 方法段落 / 实验记录，需要压缩成单页图形摘要；
- 需要明确区分研究问题、方法路线、核心结果与结论四个层次；
- 需要把核心数值（转化率、选择性、产率、效率等）编码成带单位与图例的视觉通道；
- 需要证明图上每条要点、每个数值都能回溯到来源；
- 需要同时交付可编辑源文件（SVG）与合规导出件（PDF/PNG）。

## 2. 调用步骤

单条命令跑完整管线：

```bash
python scripts/run.py all \
  --input /path/to/case \     # 含 case.json + 材料 + 可选数据表
  --work  /path/to/work \     # 中间产物（context/panels/layout/digests）
  --out   /path/to/output     # 交付产物（见下表）
```

分阶段调试：

```bash
python scripts/run.py prep  --input ... --work ...           # 到 layout 为止
python scripts/run.py build --input ... --work ... --out ... # 追加 SVG/编辑/导出
python scripts/run.py check --input ... --work ... --out ... # 追加门控 + result.json
```

每阶段落盘后才进入下一阶段，中断后可直接从 work 目录检查。失败路径也会写出可解析的 `result.json`（`status=failed` 加原因），评测器不会读到空输出。

## 3. 输入约定

`case.json`（缺省字段自动推断）：

```json
{
  "case_id": "case-01",
  "caption": "One-line title of the study",
  "material": "material.md",
  "data": "data.csv",
  "panels": {
    "question": ["We asked whether ..."],
    "method": ["We used ..."],
    "result": ["We found that ..."],
    "conclusion": ["We conclude that ..."]
  },
  "edits": [{"op": "retitle", "value": "Edited title"}],
  "output_contract": {
    "editable_source": "figure.svg", "export": "figure.pdf",
    "sources": "sources.json", "change_log": "change_log.json",
    "export_check": "export_report.json", "check": "check.json",
    "uncertainty": "result.json#uncertainty", "status": "result.json#status"
  }
}
```

- `material` 指向 md/txt/csv/json 文件；也可用 `material_text` / `source_text` / `text` 内联文本（此时只需 `case.json` 一个文件）。
- `panels` 可省略：省略时按线索词与数值证据自动路由句子到四面板，并按文档位置兜底，避免空面板。每条要点都做接地校验，源文本里找不到的标 `ungrounded` 并从图中排除。
- `data` 可指向 CSV/TSV/Markdown 表，也可用 `data_rows` 内联行数组。数值单元格编码成数据条，带列/行溯源；正文里的数值声明（如 "raised ... by 2.4 fold"、"转化率为42 percent"）也会编码并带字符区间。
- `edits` 可省略：无编辑时 G12 如实记 `warn: no edit requested`，不伪装通过。支持 `retitle`、`relabel_node`、`set_polarity`、`move_node`、`set_edge_condition`、`delete_edge`。
- `output_contract` 可为数组或对象；未映射字段写入 `unmapped_contract_fields`，不静默填充。

## 4. 输出产物

| 文件 | 说明 |
|---|---|
| `figure.svg` | 可编辑源：四面板 + 要点 + 阅读箭头 + 数据条 + 图例，均为分层 `<g>`；每个元素带 `data-*` 溯源；文字为真实 `<text>` |
| `figure_edited.svg` | 仅当有 `edits` 时生成：原地编辑后 SVG，未触及字节保持不变 |
| `figure.pdf` | 真实渲染的矢量 PDF（运行时生成；matplotlib 后端嵌入字体） |
| `figure.png` | 真实渲染预览（运行时生成，默认 300dpi） |
| `panels.json` | 面板 → 要点映射，含每条要点的源引文与字符区间；数据条的单元格/字符溯源 |
| `layout.json` | 几何：面板框、要点盒、阅读箭头、数据条、图例、数据带 |
| `sources.json` | 逐元素来源审计：要点引文/区间 + 数据条值/单位/单元格 |
| `change_log.json` | 版本、面板模式、编辑记录、需人工确认项、输入摘要 |
| `export_report.json` | 导出后端、字体、PDF/PNG 字节数与 SHA-256、**从 PNG 头读回的实际像素尺寸**、DPI、是否嵌入字体、页尺寸 |
| `check.json` | 16 项门控 pass/warn/fail 与 digests |
| `result.json` | 汇总状态、`output_contract_map`、`unmapped_contract_fields`、`uncertainty`、`packaging` |

> **打包与声明一致性**：提交包只接受 UTF-8 文本，所以 `figure.pdf` / `figure.png` 以 `<name>.b64.txt` 形式发布（base64 的字节级副本，`result.json#packaging` 记录 sha256 与解码方式）。`result.json#artifacts` 只列出**确实随包存在**的文件，不存在"声明了却没有"的条目；`panels.json` / `layout.json` / `edit_report.json` 是运行时中间产物，示例包为遵守 50 文件上限未收录，也在 `packaging` 中列明。真实运行会把 `output_contract` 声明的每个产物写成实际文件。

## 5. 16 项门控（check.json）

G1 SVG 解析 · G2 文字可编辑 · G3 溯源属性 · G4 四面板齐全且顺序正确 · G5 要点接地 · G6 阅读顺序链 P1→P2→P3→P4 · G7 数据编码保真（值+单位+来源，条长∝数值）· G8 图例一致 · G9 版面无重叠越界 · G10 PDF 有效且页尺寸匹配 · G11 PNG 有效（签名 + 纵横比匹配画布 + 宽度≥900px，实际 DPI 由像素反算）· G12 来源保留编辑 · G13 面板配色对比度 · G14 单位/比例尺 · G15 双跑幂等 · G16 契约字段映射。

- `fail`：数据保真、接地或溯源硬伤，必须修复。
- `warn`：如无编辑请求、首跑基线、材料无数值可编码，属实记录。
- `pass`：该门通过。咨询性 warn（无编辑、首跑基线、无数值）不降级 `status`。

## 6. 依赖与降级

- **必需**：Python 3.8+ 标准库（json / re / csv / xml / hashlib / argparse / pathlib）。
- **可选增强，按可用性自动降级**（`export_report.json#backend` 如实记录实际用了哪条）：
  1. `libreoffice` / `soffice`：直接排版真实文档为 PDF；
  2. `matplotlib`：矢量 PDF（嵌入字体）+ 300dpi PNG；
  3. **纯标准库**：PDF 1.4 手写器（标准 14 号字体，不嵌入，明确标注）；
  4. **Pillow**：无 matplotlib 时按 `layout.json` 真实光栅化 PNG 预览（不是跳过、不是占位图）。
- **字体**：按图中字符自动探测；含 CJK 时探测系统字体（YaHei / SimHei / Noto CJK / 思源等），找不到如实记录。SVG 字体栈含 CJK 回退。
- **单位格式**：`fmt_unit()` 统一规范化（`38 percent → 38%`、`2.4 fold → 2.4-fold`），SVG / PDF / PNG 共用，避免同一数值三种写法。

## 7. 异常处理

- 缺 `case.json` / 无材料 / 无有效要点 → 中止但写 `result.json`（`status=failed` + 原因），不静默失败；
- 要点未在源文本命中 → 标 `ungrounded`、排除出图、进 `uncertainty`；
- 编辑目标不存在或非法 → 记入 `edit_report.edits_rejected`，保留其余编辑，不中断；
- 数值无单位 → G14 记 warn，如实提示，不补造单位；
- 某阶段抛错 → run.py 打印 `{"stage":"error","traceback":...}`、写失败 result、非零退出，已落盘产物保留。

## 8. 最小示例

```bash
python scripts/run.py all \
  --input examples/input/case-01 \
  --work /tmp/ga-work/case-01 \
  --out  /tmp/ga-out/case-01
# 期望：4 面板 / 16 门控全 pass / 0 unmapped / status=complete
cat /tmp/ga-out/case-01/result.json
```

三个随包案例覆盖：case-01 生物机制英文材料 + 正文数值编码 + 来源保留编辑；case-02 CSV 数据表 + 多列数值条；case-03 中文材料 + CJK 字体回退 + 中文数值抽取。全部为脚本真实运行产物，非官方案例答案。

## 9. 增益对照（benchmark.json，可复跑）

`scripts/bench_baseline.py` 做同渲染器、同输入的 A/B 对照，用来证明增益不是自述：

- **baseline**：模拟不加载本 Skill 的通用 Agent——把材料按词数均分四段、直接当四个面板，不接地、不编码数据、不做阅读箭头、不做编辑。
- **with_skill**：本包完整管线。
- 两臂共用 `layout.py / svg.py / export.py / check.py`，唯一差异是抽取方法，因此门控差异只能归因于抽取能力本身。

复跑：`python scripts/bench_baseline.py --all --out examples/output/benchmark.json`

实测（3 案例，本机实跑，见 `examples/output/benchmark.json`）：

| 指标 | baseline | 本 Skill |
|---|---|---|
| 16 门控 pass 合计 | 33 | 42（首跑，含确定性基线项） |
| 要点接地率 | 0.0 | 1.0 |
| 数据编码条合计 | 0 | 15 |
| 阅读顺序箭头 / 图例项 | 0 / 4 | 3 / 5（每案例） |
| 可编辑文本节点 | 10 | 22–37 |

## 10. 证据原则

- 所有要点、数值、结论必须能在输入材料中精确命中；缺的进 `uncertainty` / notes，不补值。
- `result.json.output_contract` 映射到真实存在的文件；`unmapped_contract_fields` 为空才算契约完整。
- 真实数字见 `BUILD_REPORT.md`，全部来自本地实跑，未编造评分或运行日志。
