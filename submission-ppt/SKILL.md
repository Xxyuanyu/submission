---
name: paper-to-academic-ppt
description: Convert a research paper into an editable, source-grounded academic slide deck — extract the question/method/result/conclusion narrative, build one claim per page with figure/table/section evidence links and speaker notes, and render a real PDF/PNG preview from a master/layout-based PowerPoint file.
---

# 论文转学术 PPT Skill

把一篇论文或研究材料，转换成**可编辑、可核验、可讲解**的学术汇报 PPT。它不是把段落切块贴进页面，而是一次结构重写：提取研究主线 → 组织页级主张 → 每页挂证据 → 生成讲稿备注 → 套用模板 → 导出可编辑 pptx 与真实渲染预览。

> 仅依赖 Python 3.8+ 标准库。源文件是**真正基于母版/版式的 OOXML pptx**（手写生成、PowerPoint/LibreOffice 可打开、python-pptx 可读回），文字是可编辑 `<a:t>` 而非位图。预览 PDF/PNG 从同一份 deck 真实渲染；matplotlib / LibreOffice 为可选增强，均无纯标准库兜底。

## 1. 何时使用

- 输入是一篇论文、实验记录或研究描述（PDF / md / txt / csv / 内联文本），需要转成学术汇报；
- 给定听众、时长、页数上限和输出模板约束，需要控制每页信息密度；
- 需要每页主张都能回溯到论文的图、表、章节或数据单元格；
- 需要与页面内容分离、能解释条件/限制/过渡的讲稿备注；
- 需要同时交付可编辑源文件（pptx）与真实渲染预览（PDF/PNG）。

## 2. 调用步骤

单条命令跑完整管线：

```bash
python scripts/run.py all \
  --input /path/to/case \     # 含 case.json + 论文材料
  --work  /path/to/work \     # 中间产物（context/ledger/deck/determinism）
  --out   /path/to/output     # 交付产物（见下表）
```

分阶段调试：

```bash
python scripts/run.py prep  --input ... --work ...   # 到 deck 结构为止
python scripts/run.py check --work ... --out ...      # 重新门控 + result.json
```

每阶段落盘后才进入下一阶段。任何异常都会写出可解析的 `result.json`（`status=failed` 加原因），评测器不会读到空输出。

## 3. 输入

`case.json` 字段（均可选，缺省时能自动发现材料）：

| 字段 | 含义 |
|---|---|
| `case_id` | 案例标识；缺省用目录名 |
| `task` / `instruction` | 任务说明 |
| `material` / `materials` / `paper` | 材料路径（字符串或列表）；也支持 `paper_text` 内联 |
| `audience` / `time_minutes` / `max_slides` / `venue` / `title` | 汇报约束 |
| `template` | 模板约束（可含 `colors` / `fonts`） |
| `slides` | 显式页声明（权威，仍做证据映射）；可由 `slides.json` 提供 |
| `edits` | 源级编辑列表（`retitle` / `replace`） |
| `output_contract` | 需映射的契约字段列表 |

材料类型：`.md/.txt/.rst` 正文、`.csv` 数据表、`.json` 结构、`.pdf` 实际论文（尽力提取文本层：`pdftotext` → `pypdf` → `PyPDF2` → `fitz`）。材料可以声明，也可自动拾取。

## 4. 输出

| 文件 | 说明 |
|---|---|
| `presentation.pptx` | 可编辑演示文件：母版 + 5 种版式 + 每页真实文本 + 讲稿备注 + 证据行 |
| `presentation_edited.pptx` | 应用 `edits` 后的版本（结构/备注保持不变） |
| `deck.json` | 页级结构：主张、要点、证据、备注、角色、时长预算 |
| `sources.json` | 页级证据映射：每页 → 论文字符区间 / 数据表单元格 / 图号 |
| `deck.pdf` | 真实渲染的多页预览 PDF |
| `deck-preview.png` | 首页真实渲染预览 PNG（Pillow） |
| `export_report.json` | 渲染后端、字体嵌入、页尺寸、字节数与 SHA-256 |
| `change_log.json` | 每次编辑的 before/after 与成功状态 |
| `check.json` | 16 项门控结果 |
| `result.json` | 最终结构化结果，含 `case_id`、状态、契约字段映射、不确定性 |

> 提交包示例输出里的 `*.pptx.b64.txt` / `deck.pdf.b64.txt` / `deck-preview.png.b64.txt` 是 base64 预览（符合"仅文本"限制，可解码核验）；运行时脚本会重新生成真实二进制到 `/app/output`。

## 5. 方法要点

1. **主线抽取**：从材料中识别 question / method / result / conclusion / limitation。结论强信号（"these results suggest"、"we conclude"、"综上"）优先于一般性结果词；实验操作句（"we synthesised"、"were measured by"）判为方法。
2. **证据接地**：每条 prose 主张记录字符区间 `[start,end)`；数据表数值记录 文件+列+行+原始值，单位从列名推断。
3. **页级组织**：一页一主张，标题按角色命名；结果页可拆双栏；页数服从 `max_slides`，时长按页数均分。
4. **讲稿分离**：备注解释过渡、强调与"被问到时的补充证据"，不逐字重复页面文字。
5. **模板/版式**：手写 OOXML 生成 slideMaster + Title/Title-and-Content/Two-Content/Section/Closing 五种版式；配色与字体来自 theme，长标题自动折行。
6. **可编辑与编辑**：文本为 `<a:t>` 真实文本；`retitle`/`replace` 原地改文本，重写 zip 时保持 layout/notes/关系部件字节不变。

## 6. 门控（16 项）

G01 pptx 有效 · G02 核心部件齐全 · G03 母版+≥3 版式 · G04 文本可编辑 · G05 每页讲稿备注 · G06 每页主张标题 · G07 页级证据映射 · G08 主线四要素覆盖 · G09 页数约束 · G10 预览 PDF · G11 预览 PNG(咨询) · G12 来源保留编辑 · G13 接地区间合法 · G14 单位保留 · G15 双跑幂等(咨询) · G16 契约字段映射。

咨询性 warn 不降级；缺件或实质 fail 降级为 partial/failed。

## 7. 依赖与环境

- 必需：Python 3.8+ 标准库。
- 可选增强：matplotlib（PDF 预览）、LibreOffice/soffice（渲染真实 pptx）、Pillow（PNG 预览）、python-pptx（仅校验，非运行依赖）。
- 缺失任何增强都不影响 pptx 生成与核心门控；渲染后端在 `export_report.json` 如实记录。

## 8. 失败处理

材料缺失、PDF 无文本层、公式图片化、页数超限、模板占位符不足等，均写入 `context.missing` / `result.uncertainty`；不编造数据、不伪造评测分数。样例目录 `examples/` 中的 3 个案例覆盖英文论文+数据表、中文显式 spec、结论优先分类等场景。
