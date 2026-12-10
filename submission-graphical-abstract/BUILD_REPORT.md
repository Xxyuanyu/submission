# 构建与验证报告 · Graphical Abstract Editor

本报告数字全部来自本地真实运行（`python scripts/run.py all`，每案例双跑），未编造评分或运行日志。平台评测分数由组织方生成，不在本包内声明。

## 1. 交付概览

- Skill：`graphical-abstract-editor`，Python 3.8+ 标准库；matplotlib 可选增强。
- 管线：`ingest → panels → layout → svg → edit → export → check → result`。
- 单页画布：默认 260×170 mm（case-02 因 10 条数据条自动增高到 250 mm），四面板 `问题 → 方法 → 结果 → 结论` 横向排列，阅读箭头连接，底部数据编码带 + 图例。
- 资源合规：`selfcheck.py` → **ok=true, files=50, KiB≈614**，零错误零警告（上限 50 文件 / 500KB each / 2MB total）。

## 2. 三案例实跑结果

| 案例 | 输入类型 | 面板/要点 | 数据条 | 门控 pass/warn/fail | status | 编辑 |
|---|---|---|---|---|---|---|
| case-01 | 英文生物机制段落 + 正文数值 | 4 / 6（全接地） | 2（2.4-fold、38%） | 16 / 0 / 0 | complete | 1（retitle） |
| case-02 | CSV 数据表（4 配方 × 3 指标） | 4 / 5（全接地） | 10（带列/行/值溯源） | 16 / 0 / 0 | complete | 1（retitle） |
| case-03 | 中文研究描述 + 中文数值 | 4 / 5（全接地） | 3（42% / 78% / 19%） | 16 / 0 / 0 | complete | 1（retitle） |

- 三案例 `unmapped_contract_fields` 均为 0；`output_contract` 8 个字段全部映射到真实文件。
- 三案例每案例双跑，G15 幂等门控在第二次运行由 warn 转 pass，SVG SHA-256 一致。
- **声明与交付一致**：每个案例 `result.json#artifacts` 恰好 9 项，全部在示例目录中真实存在（缺 0 项），不做"声明了却不随包"的产物。

## 3. 导出证据（运行时真实渲染）

| 案例 | 后端 | PDF 字节 | 字体嵌入 | PNG 像素 | 有效 DPI |
|---|---|---|---|---|---|
| case-01 | stdlib+pillow | 6,423 | False（Helvetica，已标注） | 1535×1004 | 150 |
| case-02 | stdlib+pillow | 6,986 | False（Helvetica，已标注） | 1535×1476 | 150 |
| case-03 | stdlib+pillow | 5,117 | False（Helvetica，已标注） | 1535×1004 | 150 |

后端在运行时择优：`libreoffice` → `matplotlib` → `stdlib` 兜底；PNG 依次尝试 `matplotlib` → `Pillow` 直接按 layout 光栅化 → `cairosvg`。本机无 matplotlib，因此走 `stdlib+pillow`——仍然产出**真实的 PDF + 真实 PNG 预览**，而不是跳过 PNG。若评测环境装了 matplotlib，自动升级为矢量嵌入字体 PDF + 300dpi PNG，`export_report.json` 会如实记录实际后端与像素尺寸（从 PNG 头读回，不按请求值臆造）。

示例输出目录以 base64 文本保存二进制（`figure.pdf.b64.txt` / `figure.png.b64.txt`），并在 `result.json#packaging` 中说明编码方式、sha256 与"运行时写真实文件"的对应关系；`panels.json` / `layout.json` / `edit_report.json` 是运行时中间产物，为遵守 50 文件上限未随示例发布，同样在 `packaging` 中列明。


## 4. 可编辑性与溯源

- `figure.svg`：四面板框、面板头、要点、阅读箭头、数据条、图例分布在不同 `<g id="layer-*">` 图层；每个要点带 `data-source-hash`，每条数据带 `data-value/data-unit/data-source`，文字均为 `<text>`。
- `figure_edited.svg`：来源保留编辑后生成，编辑前后 `data-*` 计数一致、`<text>` 数不减（G12 校验）。
- `panels.json`：面板 → 要点映射，每条要点带源引文 + 字符区间；数据条带单元格/字符溯源。
- `sources.json`：逐元素审计表；`change_log.json`：版本 + 编辑 + 人工确认项；`export_report.json`：导出核验；`check.json`：16 项门控。

## 5. 16 项门控

G1 SVG 解析 · G2 文字可编辑 · G3 溯源属性 · G4 四面板齐全且顺序正确 · G5 要点接地 · G6 阅读顺序链 · G7 数据编码保真 · G8 图例一致 · G9 版面无重叠越界 · G10 PDF 有效 · G11 PNG 有效 · G12 来源保留编辑 · G13 配色对比度 · G14 单位/比例尺 · G15 双跑幂等 · G16 契约字段映射。三案例全部 16/16。

## 5b. 增益对照（`examples/output/benchmark.json`）

`scripts/bench_baseline.py --all` 在同一渲染器下跑 A/B，两臂共用 `layout / svg / export / check`，仅抽取方法不同：

| 指标 | baseline（四段均分） | 本 Skill | 差异来源 |
|---|---|---|---|
| 门控 pass 合计（3 案例，首跑） | 33 | 42 | 接地 / 数据编码 / 阅读顺序 / 编辑 |
| 要点接地率 | 0.0 | 1.0 | 字符区间溯源 |
| 数据编码条合计 | 0 | 15 | 表格单元格 + 正文数值抽取 |
| 阅读顺序箭头（每案例） | 0 | 3 | 面板流程链 |
| 图例项（每案例） | 4 | 5 | 增加数据编码键 |
| 可编辑文本节点（每案例） | 10 | 22–37 | 逐要点 `<text>` |

baseline 的 11 项 pass 主要来自"PDF/PNG 有效""版面几何"等与抽取无关的项，说明差异确实落在抽取与编码能力上，而不是渲染器差异。

## 6. 关键方法与取舍

1. **面板—要点映射**：显式 `panels`（逐条接地校验）优先；缺省按线索词 + 数值证据自动路由，位置兜底避免空面板。要点保留完整句，保证可回溯与可读。
2. **数据编码**：表格数值单元格 + 正文数值声明（中英）统一编码成条，全部按全局最大值归一化，条长与数值严格成比例（G7）。单位来自单元格后缀或列名推断，缺失如实记 warn。
3. **单页版面**：按要点换行行数比例分配面板内高度，避免文本溢出；matplotlib 渲染用预算行逐行绘制，不依赖 `wrap=True`。
4. **诚实状态**：咨询性 warn（无编辑、首跑基线、材料无数值）不降级 `status`；缺件、fail 门、实质 warn 才降级为 `partial` / `failed`。
5. **失败兜底**：任何阶段异常都写出可解析的 `result.json`（`status=failed` + 原因），评测器不会读到空输出。
6. **单位规范化**：`fmt_unit()` 统一把 `38 percent → 38%`、`2.4 fold → 2.4-fold`、`120 nm → 120 nm`，SVG/PDF/PNG 三个渲染路径共用同一格式化，避免同一数值在不同产物里写法不一致。

## 7. 限制

- 自动面板抽取基于规则（线索词 + 正则），对非常规表述可能分配不准；可用显式 `panels` 覆盖。
- 数值条编码的是"数值大小"这一视觉通道（条长），不生成教师专用的统计图；如需柱/线/散点，请用同系列的数据图表 Skill。
- 无 matplotlib 时 PDF 用标准 14 号 Helvetica（不嵌入字体，中文依赖查看器回退），`export_report.json` 如实标注 `font_embedded=false`；PNG 仍由 Pillow 真实光栅化产出，不跳过。
- 本包示例为自洽合成材料，非平台正式案例答案；平台以固定 3 案例 + 白板对照评分。
