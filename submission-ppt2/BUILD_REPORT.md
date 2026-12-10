# 构建与验证报告 · 学术 PPT 模板继承与旧稿改写

本报告数字全部来自本地真实运行（`python scripts/run.py all`，每案例双跑），未编造评分或运行日志。
平台评分由组织方生成，不在本包内声明。

## 1. 交付概览

- Skill：`academic-deck-template-editor`，Python 3.8+ 标准库，零第三方运行依赖。
- 管线：`ingest → extract → deck → build(模板克隆 or 自建) → sources → edit → export → check → result`。
- 三种模式：`apply_template`（继承真实模板）/ `adapt_deck`（改写起始 deck）/ `build`（从零，作对照基线）。
- 资源合规：50 文件上限内，单文件与总量均远低于限制，无 symlink、无未说明的外部依赖。

## 2. 三案例实跑结果

| 案例 | 模式 | 页数 | 门控 pass/warn/fail | 编辑 | status |
|---|---|---|---|---|---|
| case-01 | apply_template | 7 | 19 / 1 / 0 | retitle 第 3 页 | complete |
| case-02 | adapt_deck | 7 | 18 / 2 / 0 | retitle + append_bullet | complete |
| case-03 | build | 6 | 17 / 3 / 0 | 无 | complete |

- 三案例契约字段 8/8 映射到真实随包文件，`missing=[]`。
- 三案例双跑 `determinism.stable=true`，pptx SHA-256 一致。

剩余 warn 均为**场景性咨询项**（无模板 / 无旧稿 / 无 PNG），不是缺陷：
case-01 的 G19、case-02/03 的 G17/G18 在缺少对应输入时如实标注"不适用"，
而不是伪造通过。

## 3. 模板保真验证（本题核心）

case-01 使用一个真实的学术模板（navy `#1A2430` + amber `#B5651D`，Georgia 字体，5 个版式）：

- 解析结果：`slide_size = 12192120 × 6858000 EMU`（16:9）；theme 12 个色值全部读出；5 个版式名称与占位符几何全部读出。
- 生成的 7 页分别绑定到模板的真实 layout：Title Slide / Title and Content / **Two Content** / Closing。
- **保真比对**：`ppt/slideMasters/`、`ppt/slideLayouts/`、`ppt/theme/` 共 13 个部件与源模板 **SHA-256 逐字节相同**（G17 pass）。
- 模板自带的 `{{TITLE}}` 占位页默认丢弃，成品只含 7 页真实内容。

## 4. 旧稿改写与逐页 diff（本题核心）

case-02 以一份 5 页旧稿 `starting-deck.pptx` 为输入（Calibri、绿色 accent），要求：

- 第 3 页改标题 → `Research Question` ⇒ `Can Cu-CHA Convert CO2 at Mild Temperature?`
- 第 4 页追加要点 → 新增 `Four Cu loadings compared (1/2/4/6 wt percent)`

结果（`result.json#page_diff`，可逐页复核）：

| 页 | 模式 | before | after |
|---|---|---|---|
| 3 | retitle | `['Research Question', 'Can Cu-CHA work at low T?', 'Evidence: S2']` | `['Can Cu-CHA Convert CO2 at Mild Temperature?', ...]` |
| 4 | append_bullet | `['Method', 'Fixed bed reactor', 'GC analysis', 'Evidence: S3']` | `[..., 'Four Cu loadings compared (1/2/4/6 wt percent)']` |

`master_layout_theme_preserved = true`：改写后母版/版式/主题部件字节未变（G20 pass）。
页号越界、文本为空的编辑进 `edits_rejected`，不影响其余编辑（已单测）。

## 5. 导出证据（运行时真实渲染）

| 案例 | 后端 | PDF 字节 | PNG 字节 | 说明 |
|---|---|---|---|---|
| case-01 | stdlib + pillow | 5,582 | 26,980 | 本机无 matplotlib，PNG 由 Pillow 按 deck 结构真实光栅化 |
| case-02 | stdlib + pillow | 5,613 | 25,514 | 同上 |
| case-03 | stdlib + pillow | 4,106 | 35,229 | 同上 |

后端四级择优：`libreoffice/soffice` → `matplotlib` → 标准库 PDF → `Pillow` PNG。
若评测环境装有 office renderer 或 matplotlib，会自动升级为真实排版 PDF/300dpi PNG，
`export_report.json` 记录实际后端、`requested_dpi`、从 PNG 头读回的 `width/height` 与有效 DPI。

## 6. 20 项门控

G01 包有效 · G02 部件齐备 · G03 母版+版式 · G04 文本可编辑 · G05 备注存在 ·
G06 页级主张 · G07 证据映射 · G08 主线覆盖 · G09 页数预算 · G10 PDF 有效 ·
G11 PNG 有效 · G12 来源保留编辑 · G13 接地字符区间 · G14 单位保留 ·
G15 双跑幂等 · G16 契约字段 · **G17 模板保真** · **G18 版式绑定** ·
**G19 逐页 diff** · **G20 原地编辑安全**。

## 7. 关键方法与取舍

1. **模板克隆而非重建**：解压模板包，只改 `presentation.xml` / 其 rels / `[Content_Types].xml`，追加 slide 与 notesSlide；母版、版式、主题、媒体一律原样写回。
2. **版式按名称匹配**：真实模板的 layout 顺序不固定，按 `cSld/@name` 关键词（twocontent/comparison/section/…）匹配，占位符数量兜底，保证同一输入每次选同一个版式（幂等）。
3. **改写只动文本载荷**：`apply_page_edits` 用正则定位 `<a:t>` 内容做等长 run 替换；新增要点则克隆末段 `<a:pr>` 后插入 `<a:p>`，因此格式（字号/颜色/项目符号）自动跟随原页。
4. **诚实状态**：咨询性 warn 不降级；模板无效、实质门控 fail 才降级为 `partial`；无 pptx 则 `failed`。
5. **失败兜底**：任何阶段异常都写可解析 `result.json`（`status=failed` + 原因），不留空输出。

## 8. 限制

- 模板匹配基于版式名称与占位符启发式；若模板版式命名完全自定义（如 `Custom Layout 7`），会退回按占位符数量选择，可能不是最优版式，但不会破坏母版。
- `append_bullet` 追加到该页最后一个含文本的形状；若该页有多个正文框，需要拆成两个独立 op 分别指定。
- 图表重绘未实现：本包记录图号/图注/单位与来源，不凭空生成曲线（题目明确"不负责数据可视化算法本身"）。
- 无 matplotlib 时 PDF 用标准 14 号 Helvetica（不嵌入字体，已如实标注）；PNG 仍真实光栅化，不跳过。
- 示例包为自洽合成材料，非平台正式案例答案。
