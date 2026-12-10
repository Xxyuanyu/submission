---
name: academic-deck-template-editor
description: Turn research material into an editable academic presentation that inherits a real .pptx master/layout/theme, or adapts an existing starting deck in place, with per-page evidence mapping, speaker notes, per-page diffs and real PDF/PNG previews. Use when a talk must match a lab/journal template or must be revised from a previous draft.
---

# Academic Deck Template Editor

把一个案例目录里的研究材料，转成**可编辑、证据可追溯、模板合规**的学术汇报。
与"从零画一页图"不同，本 Skill 的重点是**继承真实模板**与**改写真实旧稿**：

- `apply_template`：读入真实 `.pptx` 模板，**原封不动保留它的 slideMaster / slideLayout / theme**，只在包里追加引用这些真实版式的新页；
- `adapt_deck`：读入一份已存在的起始 deck，**只在指定页改指定文字**，其余部件字节级不动，并输出逐页 before/after diff；
- `build`：无模板无旧稿时，用内置母版从零成稿（保底路径）。

## 1. 何时使用

- 组会/开题/中期/答辩/评审需要一个**沿用实验室或期刊模板**的 PPT；
- 导师给了上一版草稿，要求"只改第 3 页标题、方法页补一条"，不希望母版被改坏；
- 需要每页能回到论文的图/表/章节，且导出后版式不塌。

不适用：论文写作与润色、统计分析与图表算法本身、PPT 软件本身的开发。

## 2. 调用步骤

```bash
python scripts/run.py all --input <case-dir> --work <work-dir> --out <out-dir>
```

单阶段复跑：`prep`（只做 ingest/extract/deck）、`build`（再加 pptx/sources/edit/export）。

脚本全部为 Python 3.8+ 标准库，无第三方依赖。

## 3. 输入约定（`<case-dir>/case.json`）

| 键 | 说明 |
|---|---|
| `case_id` | 必填，结果里原样返回 |
| `task` / `audience` / `time_minutes` / `max_slides` / `venue` / `title` | 任务与演示约束 |
| `material` | 论文/材料文件名列表（`.md` `.txt` `.pdf` `.csv`） |
| `material_text` | 或直接内联正文 |
| `template_file` | **真实模板**：`.pptx`，或以 `.pptx.b64.txt` 随包的 base64 文本（自动解码） |
| `start_deck` | **起始 deck**：同上，显式声明才进入 adapt 模式 |
| `edits` | 页级编辑指令：`{"page":3,"mode":"retitle","text":"..."}`、`{"mode":"append_bullet"}`、`{"mode":"replace","lines":[...]}` |
| `slides` | 显式页结构（优先级最高，跳过自动抽取） |
| `output_contract` | 需要交付的字段名列表 |

判定规则：声明了 `start_deck` → `adapt_deck`；只声明 `template_file`（或目录里有 pptx）→ `apply_template`；都没有 → `build`。

## 4. 输出产物

| 产物 | 内容 |
|---|---|
| `presentation.pptx` | 可编辑演示稿；模板模式下母版/版式/主题字节级继承 |
| `presentation_edited.pptx` | 编辑后的副本（有编辑时） |
| `sources.json` | 页级证据映射：每页要点 → 材料字符区间 / 数据单元格 |
| `change_log.json` | 版本、逐页改动、人工确认项 |
| `deck.json` | 页结构（角色、标题、要点、图表引用、备注） |
| `export_report.json` | 导出后端、字体、PDF/PNG 字节数与 SHA-256、实际像素、有效 DPI |
| `check.json` | 20 项门控 pass/warn/fail |
| `result.json` | 状态、`output_contract`、`mode`、`template`、`page_diff`、`uncertainty` |
| `deck.pdf` / `deck-preview.png` | 真实渲染的预览（office renderer → matplotlib → stdlib PDF → Pillow PNG） |

## 5. 20 项门控

G01 包有效 · G02 部件齐备 · G03 母版+版式 · G04 文本可编辑 · G05 备注存在 · G06 页级主张 · G07 证据映射 · G08 主线覆盖（问题/方法/结果/结论） · G09 页数预算 · G10 PDF 有效 · G11 PNG 有效 · G12 来源保留编辑 · G13 接地字符区间 · G14 单位保留 · G15 双跑幂等 · G16 契约字段 · G17 **模板保真**（母版/版式/主题字节一致） · G18 **版式绑定**（每页指向模板真实 layout） · G19 **逐页 diff** · G20 **原地编辑安全**（改字不动母版）

`fail` 会降级状态；`warn` 是咨询项（无模板、无旧稿、无 PNG 等场景如实提示）。

## 6. 依赖与降级

- **必需**：Python 3.8+ 标准库（zipfile / xml.etree / json / re / hashlib / zlib）。
- **PDF 材料**：优先 `pdftotext`（含 `pdf-text-tool` / `mutool` 等别名）→ `pypdf`/`PyPDF2`/`fitz`/`pdfminer` → **纯标准库文本层抽取**（FlateDecode + Tj/TJ 操作符），三级兜底；扫描件无文本层时如实报 `missing`，不编造内容。
- **可选增强**：`soffice`/`libreoffice` 直接排版 PDF；`matplotlib` 出矢量 PDF + 300dpi PNG；
  `Pillow` 按 deck 结构真实光栅化 PNG 预览；`python-pptx` 仅用于自检读回，不是运行依赖。
- **字体**：主题声明 `latin` + `ea`（东亚）字体；中文 run 自动打 `lang="zh-CN"`，避免 PowerPoint 回退错字体。

## 7. 异常处理

- 模板不是合法 pptx → `template_info.valid=false`，G17 fail 并说明，仍产出自建母版稿（`status=partial`）；
- 起始 deck 页号越界 / 文本为空 → 记入 `edits_rejected`，其余编辑照常，不中断；
- 材料缺关键数值 → 不补造，进 `uncertainty` 并如实标注；
- 某阶段抛错 → 写可解析 `result.json`（`status=failed` + 原因），已落盘产物保留，非零退出。

## 8. 最小示例

```bash
python scripts/run.py all \
  --input examples/input/case-01 \
  --work /tmp/ppt2-work/case-01 --out /tmp/ppt2-out/case-01
# 期望：mode=apply_template，7 页，19 pass / 1 warn / 0 fail，status=complete
```

三个随包案例：case-01 套用真实模板（navy+amber、Georgia）并改第 3 页标题；case-02 改写起始 deck（改标题 + 追加要点，输出逐页 diff）；case-03 无模板从零构建（中文材料，作对照）。全部为脚本真实运行产物，非官方案例答案。

## 9. 证据原则

- 页面上的数字必须能在材料里精确命中；缺的进 `uncertainty`，**不按印象取整**。
- 模板保真以**字节级 SHA-256 比对**为准（G17），不以"看起来一样"为准。
- `result.json#artifacts` 只列真实存在的文件；示例包里的二进制以 `.b64.txt` 随附并在 `packaging` 中说明编码与 sha256。
