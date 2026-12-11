---
name: academic-slide-templater
description: Fit research material into a real .pptx template without breaking it - inherits the actual slideMaster/slideLayouts/theme byte-for-byte, binds every text box to a real placeholder, measures text against placeholder geometry and steps a font ladder (never below 12 pt), splits a page instead of shrinking to unreadable, embeds figures with preserved aspect ratio plus a native editable bar chart, keeps figure numbers and captions consistent, keeps title geometry and page numbers identical across the deck, and measures pptx-to-PDF export parity. Use for 套模板/改模板/版式溢出/字号层级/图表适配/整册一致性/导出对账 tasks.
---

# Academic Slide Templater

把论文内容放进**真实的模板**，并且让"放进去"这件事可测量：

- 母版 / 版式 / 主题**字节级继承**（不是"看起来像"）；
- 每个文本框都绑定到该版式真实存在的占位符（`<p:ph type idx>`），不凭空造框；
- 正文先**测量**再写字：按占位符宽高换行、算行高、走字号阶梯（28→12 pt），
  装不下就**拆页**，绝不把字压到 9 pt 硬塞；
- 图片**等比**放入内容区，原生柱状图由数据表画成可编辑形状，图号/图注/正文引用统一；
- 整册**批量一致性**：标题几何位置、页码、字号阶梯逐页核对；
- 导出**对账**：把写好的 pptx 逐形状回读、逐页光栅化，PNG 与 PDF 都由成稿生成；
  对账按「页数 / 每页形状数 / 有无空白页」逐页核对，而不是拿规格重画一张图。

## 1. 何时使用

- 学院/期刊模板必须沿用，母版配色、字体、版式不能改；
- 正文太长、标题太长，需要可解释的字号与间距阶梯（而不是人手压字号）；
- 结果页要放论文图或数据表，图不能变形、图号要与正文引用一致；
- 一册十几页，页脚、页码、标题位置必须整齐；
- 需要证明导出 PDF 与 pptx 一致，并知道哪里不一致。

不适用：论文精读与综述、科研绘图的数据可视化算法本身、学术写作润色、PPT 软件本身开发。

## 2. 调用

```bash
python scripts/run.py all --input <case-dir> --work <work-dir> --out <out-dir>
```

`prep` 只做 ingest → extract → plan → deck（快速看页序与内容）；`all` 为全链路。
纯 Python 3.8+ 标准库，无第三方硬依赖。

## 3. 输入（`<case-dir>/case.json`）

| 键 | 说明 |
|---|---|
| `case_id` | 必填，原样回写 |
| `task` / `audience` / `time_minutes` / `max_slides` | 汇报约束；页数与每页秒数由时长反推 |
| `material` | `.md` `.txt` `.pdf` `.csv` |
| `template_file` | **真实模板** `.pptx`，或随包 `.pptx.b64.txt`（自动解码） |
| `start_deck` | 起始 deck（显式声明才进入原地改写模式） |
| `edits` | 页级指令：`retitle` / `append_bullet` / `replace` |
| `figures` | `[{"file":"figure1.png","role":"result","caption":"…","page":5}]`；也可放 `figure1.png.b64.txt` |
| `title` | 封面标题（长标题会按占位符测量降到合适字号） |
| `output_contract` | 需要的字段名 |

判定：声明 `start_deck` → `adapt_deck`；声明 `template_file`（或目录内有 pptx）→ `apply_template`；否则 `build`。

## 4. 输出

| 产物 | 内容 |
|---|---|
| `presentation.pptx` | 可编辑成稿；模板模式下母版/版式/主题字节不变，备用页 `show="0"` |
| `presentation_edited.pptx` | 起始 deck 的原地改写副本 + 逐页 diff |
| `fit_report.json` | **逐页适配记录**：占位符尺寸、标题字号/行数、主张字号、正文字号、填充率、阶梯尝试、拆页 |
| `figures.json` | 图号注册表：编号、所在页、类型、图注、来源、是否等比 |
| `sources.json` | 页级证据映射（字符区间 / 数据单元格 / 图表标签） |
| `template_map`（在 result 内） | 模板清单：页面尺寸、母版数、版式名与占位符几何、主题色/字体 |
| `export_report.json` | 导出后端与来源、渲染字体、逐页形状数/文本字数/图片数、PNG 与 PDF 字节与 SHA-256、备用页说明 |
| `check.json` | **35 项门控** |
| `result.json` | 状态、契约字段、`formatting`（fit / figures / parity）、`plan`、`qa`、`template`、`page_diff` |
| `talk_script.md` / `plan.json` / `qa.json` | 讲稿、叙事计划、问答准备（内容组织层，本 Skill 仍保留） |

## 5. 排版规则（可复算，不靠感觉）

1. **占位符优先**：版式里有 `title`/`body` 就用它的 `a:xfrm`；没有才退到安全边距。
2. **测量再写**：`text_width_mm` 逐词（中文逐字）贪心换行；行高 = `字号 × 1.2`，段间再加 `0.55em`。
3. **字号阶梯**：正文 `24→22→20→18→16→14→12`，主张 `30→28→26→24→22`；取"填充率 ≤ 0.97"的最大字号。
4. **层级约束**：正文字号 ≤ 主张字号 − 4，主张字号 > 正文字号，避免"支撑比结论还大"。
5. **溢出拆页**：12 pt 仍装不下时，把后半段要点拆到续页（标题加 `(cont.)`），不降字号、不裁字。
6. **图片等比**：`min(box_w/img_w, box_h/img_h)` 缩放后居中，记录缩放比；正文宽度自动让出 50%。
7. **原生图表**：数据表 → 柱形 + 数值标签 + 类目标签 + 轴，全部是可编辑形状，不用位图。
8. **图号唯一**：按页序编号 1..N，图注 `Figure N · …` / `图 N · …`，正文 `Fig. N` 必须能在注册表命中。
9. **整册一致**：内容页标题几何一致、每页都有页码且顺序递增。
10. **导出对账**：`deck.pdf` 由成稿逐页光栅化（或 office 渲染器）产生；核对页数、每页形状数与空页，
    向量后端才回抽文本算覆盖率。缺字形、缺图片一律写出，不假装通过。

## 6. 35 项门控

G01 包有效 · G02 部件齐备 · G03 母版+版式 · G04 文本可编辑 · G05 备注存在 · G06 页级主张 ·
G07 证据映射 · G08 主线覆盖 · G09 页数预算 · G10 PDF 有效 · G11 PNG 有效 · G12 来源保留编辑 ·
G13 接地字符区间 · G14 单位保留 · G15 双跑幂等 · G16 契约字段 · **G17 模板保真** · **G18 版式绑定** ·
G19 逐页 diff · G20 原地编辑安全 · G21 目标可检查 · G22 一页一主张 · G23 讲稿不重复页面 ·
G24 时间预算 · G25 问答覆盖 · G26 听众适配 · G27 取舍留痕 · G28 强度诚实 ·
**G29 占位符绑定** · **G30 文本适配** · **G31 标题适配** · **G32 图片等比** · **G33 图号引用** ·
**G34 整册一致** · **G35 导出对账**

`fail` 降级为 `partial`；`warn` 是环境项（无模板、无起始 deck、渲染后端缺 CJK 字形），在
`result.status_reason` 里逐条列出。

## 7. 依赖与降级

- **必需**：Python 3.8+ 标准库（`zipfile` / `xml.etree` / `re` / `hashlib` / `zlib`）。
- **PDF 材料**：`pdftotext`（含 `pdf-text-tool`/`mutool`）→ `pypdf`/`fitz`/`pdfminer` → 纯标准库文本层抽取。
- **导出**：`soffice`（office-renderer）优先；否则 `pptx_render`（回读成稿逐页光栅化，PNG + PDF 同源）
  → `matplotlib` → 纯标准库矢量 PDF。光栅后端用系统 CJK 字体绘制并记录字体名，因此中文页是真实字形；
  它不产出可选中文本层，`export_report.text_layer=null` 如实说明这一点。
- **字体**：主题声明 `latin` + `ea`；中文 run 打 `lang="zh-CN"`，减少回退。
- **模板非法**：`template_info.valid=false`，G17 fail，改用内置母版成稿（`partial`），不中断。

## 8. 异常处理

| 情况 | 处置 |
|---|---|
| 模板不是合法 pptx | 降级到内置母版，G17 如实 fail，`result.template.template_valid=false` |
| 版式缺少所需占位符 | 退到同模板其他版式；仍无则用安全边距，G29/G18 记 warn |
| 文本 12 pt 仍溢出 | 拆续页，`fit_report.splits` 记录，不压字号 |
| 图片缺失 / 解码失败 | 不插图，`figures.json` 记 0，页面照常导出 |
| 起始 deck 页号越界 | 记 `edits_rejected`，其余编辑继续 |
| 渲染后端无 CJK | 回读成稿时用系统 CJK 字体绘制（记录在 `export_report.raster_font`）；仅当字体完全缺失才退化为缺字并由 G35 warn |

## 9. 最小示例

```bash
python scripts/run.py all --input examples/input/case-01 \
  --work /tmp/fit/case-01 --out /tmp/fit-out/case-01
# 期望：mode=apply_template，11 页（9 台上 + 2 备用），34 pass / 1 warn / 0 fail
```

随包三例（**脚本真实运行产物，不是官方案例答案**）：

| 案例 | 场景 | 结果 |
|---|---|---|
| case-01 | 答辩 8 min，真实模板，160 字长标题 + 论文图 | 封面 28 pt/3 行自适应；图 1 等比 1.778；34 pass / 1 warn |
| case-02 | 组会 12 min，无模板，CSV → 原生柱状图 | 4 根柱 + 数值标签 + 图注；31 pass / 4 warn（无模板项） |
| case-03 | 评审 12 min，中文 + 模板 + 图 | 中文两级字号；34 pass / 1 warn（中文页真实字形，导出无缺字 warn） |

## 10. 边界

- 不生成论文没有的图；不重绘别人的数据图，只引用或按数据表画原生图表。
- 模板没有的版式不会去造；`apply_template` 只用模板自带 layout。
- 字号下限 12 pt 是硬约束：宁可多一页，也不交一页读不清的字。
- 回读光栅导出不是矢量 PDF：页面不可选中文字（`export_report.text_layer=null`）。需要矢量/可搜索 PDF 时装 soffice。
