# Build Report — Scientific Diagram Editor

本报告的全部数字来自本地实跑，命令为
`python scripts/run.py all --input <case> --work <w> --out <out>`，每个案例跑两次以验证幂等。示例材料是自建合成段落，不是平台正式案例；未编造任何正式案例答案、评分或运行日志。

随包示例的 PDF/PNG 以 base64 文本（`.b64.txt`）保存，因为 Skill 资源仅限 UTF-8 文本；文件头记录原始字节数，selfcheck 会解码并校验 `%PDF` / `PNG` 签名。运行时 `run.py` 在 `/app/output` 生成真实二进制预览。第 4、6 节的字节数与 SHA-256 均指解码后的真实文件。

## 1. 管线与实现

九个脚本，纯标准库核心：`_common → ingest → extract → layout → svg → svg_edit → export → check → result`，`run.py` 串联。

- ingest：解析 case.json 的 material/materials/sources 引用，折叠软换行（保留段落），记录缺失引用。
- extract：spec 模式或 auto 模式，产出带 char span 的接地台账；标签必须是原文子串。
- layout：最长路径分层、层内重心排序、超宽层自动换行、按视觉行做重叠修复。
- svg：分层 `<g>`、可编辑 `<text>`、每节点/边带 `data-*` 溯源、CJK 字体回退栈。
- svg_edit：按 `id` 定位 `<g>` 块原地替换，记录块外字节不变与溯源保留证明。
- export：matplotlib 优先（嵌入字体矢量 PDF + 指定 DPI PNG），stdlib PDF 兜底。
- check：12 项门控，全部基于真实文件断言。
- result：按 output_contract 映射真实产物，推导 status，列不确定性。

## 2. 三案真实运行数字

| 案例 | 模式 | 实体 | 关系 | 接地关系 | 关系类型 | 实体类型 | 画布(mm) | 层数 |
|---|---|---|---|---|---|---|---|---|
| case-01 | auto | 19 | 14 | 14 | 12 | 2 | 170 × 313.25 | 6 |
| case-02 | spec | 14 | 12 | 12 | 7 | 4 | 180 × 265.4 | 6 |
| case-03 | auto | 18 | 9 | 9 | 5 | 2 | 170 × 214.8 | 2 |

门控结果（G1–G12）：

| 案例 | pass | warn | fail | verdict | result.status |
|---|---|---|---|---|---|
| case-01 | 11 | 1 | 0 | warn | partial |
| case-02 | 12 | 0 | 0 | pass | complete |
| case-03 | 11 | 1 | 0 | warn | partial |

唯一的 warn 来自 case-01/03 的 G10（`no edit requested for this case`）——这两案本就没有编辑请求，如实记为 warn。case-02 有 2 条编辑，G10 pass。

## 3. 门控定义（check.json 中可逐条核验）

| 门控 | 断言 |
|---|---|
| G1_svg_parse | SVG 可被 XML 解析，根为 `<svg>` 且有 viewBox |
| G2_text_editable | `<text>` 数量 > 0，无路径化文字 |
| G3_provenance_attrs | 每个节点/边 `<g>` 带 `data-*` 溯源属性 |
| G4_grounding | 每个绘制标签都是原文连续子串，无 ungrounded 实体 |
| G5_legend_consistency | 图例键 = 实际绘制的关系类型 ∪ 实体类型 |
| G6_polarity_semantics | 抑制用 tee bar、激活用 arrow |
| G7_geometry | 所有盒子在画布内、同视觉行无重叠 |
| G8_export_pdf | PDF 头/尾合法，页尺寸匹配画布 |
| G9_export_png | PNG 签名合法，像素尺寸匹配 DPI |
| G10_source_preserving | 有编辑时：至少 1 条生效且溯源属性保留、文字仍可编辑 |
| G11_color_contrast | 标签墨色对填充色 ≥ 4.5:1 |
| G12_determinism | 重跑摘要与上次一致（忽略可能含时间戳的 PNG） |

## 4. 导出与字体

| 案例 | 后端 | 字体嵌入 | PDF(bytes) | PNG(px 宽) |
|---|---|---|---|---|
| case-01 | matplotlib | true | 23597 | 2008 |
| case-02 | matplotlib | true | 21398 | 2126 |
| case-03 | matplotlib | true | 36276 | 2008 |

PNG 宽高按 `png_dpi` 与画布尺寸计算；本机 matplotlib 可用，故未走 stdlib 兜底。若平台镜像无 matplotlib，管线会自动降级到自写 PDF writer，并在 export_report.json 标注 `font_embedded=false`、backend=stdlib，PNG 跳过并记录原因——不谎报。

## 5. 幂等

每个案例双次运行到同一 work 目录。第二次 check.json 的 G12 由首次的 warn 转为 pass（摘要一致），说明重复运行不漂移。三案 figure.svg / figure.pdf 的 SHA-256 在两次运行间一致；figure.png 可能含编码器时间戳，G12 有意将其排除在严格比对之外。

## 6. 产物 SHA-256（前 12 位）

| 案例 | figure.svg | figure.pdf | figure.png |
|---|---|---|---|
| case-01 | 21d806e484d6 | 21f865a73655 | ab9f8b4703a5 |
| case-02 | e9cc04816912 | 292981c60953 | b3f21a080af4 |
| case-03 | e2b5e157fd30 | 90141fc0f163 | 2e92a74cdcb4 |

## 7. 诚实边界

- 示例材料为自建合成段落（描述 AMPK/PGC-1alpha/BAX、Wnt/p53、中文炎症代谢轴），不是平台正式案例，也不声称任何官方分数。
- 未提供 GitHub 公开链接：本机无与本题对应的公开仓库，不编造链接。
- case-01/03 无编辑请求，G10 warn 是真实状态，不是缺陷被掩盖。
- 中文材料的 PNG 渲染依赖运行时存在 CJK 字体；本包探测到即用、否则如实降级，SVG 始终保留 CJK 字体回退栈。
