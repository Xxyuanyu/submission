# Academic Slide Templater — 使用说明

把论文内容放进真实 `.pptx` 模板，并让每一步**可测量、可复核**：占位符绑定、字号阶梯、溢出拆页、
图片等比、原生图表、图号统一、整册一致、导出对账。

```bash
python scripts/run.py all --input <case-dir> --work <work-dir> --out <out-dir>
```

## 输入

`case.json` 关键字段：`case_id`、`task`、`audience`、`time_minutes`、`max_slides`、
`material`（md/txt/pdf/csv）、`template_file`（或 `start_deck`）、`figures`、`title`、`output_contract`。
图片可放 `figure1.png` 或 `figure1.png.b64.txt`（文本包自动解码）。

## 输出

`presentation.pptx`（可编辑）· `fit_report.json`（逐页字号/行数/填充率/拆页）·
`figures.json`（图号注册表）· `sources.json`（页级证据）· `check.json`（35 门控）·
`result.json`（状态与契约字段、`formatting.parity`）· `deck.pdf`（由成稿逐页光栅化）·
`deck-preview.png`（第 1 页）· `deck-page-NN.png`（每页一张，便于逐页核对）。

## 三种模式

- `apply_template`：声明模板 → 母版/版式/主题**字节级**继承，新页引用模板自己的 layout；
- `adapt_deck`：声明起始 deck → 只改指定页文字，其余部件不动，输出逐页 before/after；
- `build`：都没有 → 内置母版从零成稿（保底）。

## 排版规则（摘要）

正文 `24→12 pt`、主张 `30→22 pt`，取填充率 ≤0.97 的最大字号；正文 ≤ 主张 −4；
12 pt 仍溢出就拆续页；图片等比居中并让出 50% 正文宽度；数据表画原生可编辑柱状图；
图号按页序 1..N 并与正文 `Fig. N` 对齐；内容页标题几何一致、页码递增；
排版与导出共用同一套字体度量（PIL 实测宽度 × 0.94 安全系数），所以「测量通过」就是「渲染不溢出」；
导出把写好的 pptx 逐形状回读，PDF/PNG 与成稿同源，逐页核对页数与形状数。

完整规则、门控清单与异常处置见 `SKILL.md`。

## 实测（本机真实运行）

| 案例 | 场景 | 结果 |
|---|---|---|
| case-01 | 答辩 8 min，真实模板，160 字长标题 + 论文图 | 11 页（9 台上 + 2 备用），34 pass / 1 warn / 0 fail；封面 28 pt 3 行；图 1 等比 1.778 |
| case-02 | 组会 12 min，无模板，CSV → 原生柱状图 | 10 页，31 pass / 4 warn（均为无模板项）；4 柱 + 数值标签 + 图注 |
| case-03 | 评审 12 min，中文 + 模板 + 图 | 10 页，33 pass / 2 warn；中文两级字号；CJK 导出 warn 如实说明 |

## 已知限制

- 不生成论文没有的图；只引用原图或按数据表画原生图表。
- 模板没有的版式不造；缺占位符时退到安全边距并记 warn。
- 中文 PDF 依赖渲染后端带 CJK 字形；无字形时 G35 记 warn，不假装通过。
- 示例材料为随包演示文本与自制模板，非真实机构文件。
