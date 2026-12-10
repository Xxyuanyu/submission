---
name: academic-talk-planner
description: Organise research material into a talk that serves a stated goal, audience and time slot - a page-level plan (one claim per page, seconds per page, what was cut and why), a Q&A sheet with page pointers and honest "not measured" answers, speaker notes that do not repeat the slide, and an editable .pptx that inherits a real template or adapts an existing deck, with per-page evidence mapping and rendered PDF/PNG previews. Use for 答辩/开题/中期/组会/评审/基金汇报 or any request to turn a paper into slides for a specific audience and duration.
---

# Academic Talk Planner

把一份科研材料组织成**为某一场汇报服务**的页面：目标可检查、听众有画像、时长换算成每页秒数、
每页只留一句可讲的结论、每条结论能回到材料位置、被追问时知道翻哪一页。

它不是"把论文压缩一遍"。判断做对的三件事（题目原文）：

1. 页面上的**每个论断**都能在材料里找到对应位置；
2. **叙事顺序**服务于指定听众与时长（页数由时长反推，不按论文小节排页）；
3. 从材料到成稿的**取舍过程**能被别人复核（哪些上了台、哪些进备用页、为什么）。

## 1. 何时使用

- 学位答辩 / 开题 / 中期：评委关心**创新点与边界**，不是背景综述；
- 组会 / 周报：同组关心**方法与卡点、下一步**；
- 项目评审 / 基金：评审关心**证据强度与可行性**，文字叙事不能替代证据；
- 导师给了上一版 deck，要求"只改第 3 页标题、方法页补一条"，且不能改坏母版。

不适用：论文精读与文献综述、科研绘图的数据可视化算法本身、学术写作润色、PPT 软件本身的开发。
本 Skill 只做"从已有材料到可讲页面"的组织与交付。

## 2. 调用

```bash
python scripts/run.py all --input <case-dir> --work <work-dir> --out <out-dir>
```

- `prep`：只做 ingest → extract → plan → deck（不写 pptx，用于快速看页序）；
- `all`：全链路（含 qa、pptx、导出、28 项门控、result.json）。

脚本为 Python 3.8+ **纯标准库**，无第三方硬依赖。

## 3. 输入约定（`<case-dir>/case.json`）

| 键 | 说明 |
|---|---|
| `case_id` | 必填，原样回写到 result.json |
| `task` | 汇报任务原文；**goal 类型从这里识别**（答辩/开题/中期/组会/评审/基金/会议） |
| `audience` | 听众（"答辩委员会"/"同组师生"/"评审专家"…），决定先验知识与背景比例 |
| `time_minutes` | 时长；页数与每页秒数由此反推，并预留 15% 问答时间 |
| `max_slides` / `slide_count` | 页数上限（只约束台上页，不含备用页） |
| `venue` / `title` / `language` | 场合、标题、语言（`zh`/`en`；缺省按材料 CJK 比例判定） |
| `material` | 材料文件名列表：`.md` `.txt` `.pdf` `.csv` |
| `material_text` | 或直接内联正文 |
| `template_file` | **真实模板** `.pptx`（或随包的 `.pptx.b64.txt`，自动解码） |
| `start_deck` | **起始 deck**（显式声明才进入 adapt 模式） |
| `edits` | 页级指令：`{"page":3,"mode":"retitle","text":"..."}` / `{"mode":"append_bullet"}` / `{"mode":"replace","lines":[...]}` |
| `slides` | 显式页结构（最高优先级，仍会做证据与门控检查） |
| `output_contract` | 需要的产物字段名；缺省时输出标准全套 |

模式判定：声明 `start_deck` → `adapt_deck`；只声明 `template_file`（或目录内有 pptx）→ `apply_template`；否则 `build`。

## 4. 输出

| 产物 | 内容 |
|---|---|
| `plan.json` | **叙事计划**：目标与 6 条可检查的成功标准、听众画像、每页秒数预算、beats、裁掉的论断与去向 |
| `qa.json` | **问答准备**：问题、为什么会被问、可引用答点（材料原句）、对应页/备用页、答不了时的"未测量"口径 |
| `deck.json` | 页结构：角色、唯一主张、支撑要点、证据引用、讲稿备注、证据强度、秒数、是否备用页 |
| `talk_script.md` | 人可读讲稿：逐页主张 + 怎么讲 + 证据 + 追问答法 + 剪掉的内容 |
| `presentation.pptx` | 可编辑演示稿；模板模式下母版/版式/主题**字节级继承**；备用页 `show="0"` 隐藏 |
| `presentation_edited.pptx` | 起始 deck 的原地改写副本（adapt 模式） |
| `sources.json` | 页级证据映射：每页主张 → 字符区间 / 数据单元格 / 图表标签；含备用页与问答链接 |
| `change_log.json` | 逐页 before/after diff、母版保真标记、被拒绝的编辑 |
| `export_report.json` | 导出后端、字体、PDF/PNG 字节数与 SHA-256、真实像素、备用页说明 |
| `check.json` | 28 项门控 pass/warn/fail |
| `result.json` | 状态、契约字段、`plan`/`qa`/`template`/`page_diff`、不确定项 |

## 5. 组织规则（核心，不依赖模型即兴发挥）

1. **页数由时长反推**：`speaking = (minutes - qa_reserve) × 60`，按角色权重分配秒数；
   单页有上限（标题 40s / 背景 70s / 问题 80s / 方法 150s / 结果 150s / 局限 80s / 结论 90s / 结束 30s）。
   材料撑不满时**宁可短**，把缺口写进 `time.underfill_reason`，不编内容凑时长。
2. **一页一句**：页面首行就是那句可讲的话；支撑要点只能来自**同一句**的另一个分句（不新增事实）。
3. **证据强度分级**：`direct-quantitative` > `direct-qualitative` > `indirect` > `inferred`；
   结论页固定为 `inferred`，动词强度不得高于所在页的证据强度（G28 查）。
4. **取舍留痕**：没上台的论断进 `plan.cuts`（含原因与去向），需要时变成**隐藏备用页**，
   而不是删掉证据（G27 查）。
5. **讲稿不念页面**：备注写目的、讲法、过渡、边界提醒；与页面文字的重合度 > 0.5 记 fail（G23 查）。
6. **问答有口径**：每个问题绑定台上页或备用页；材料没写的，答"未测量"并说明需要什么数据，
   `answerable:false` + `fallback`，不临场给数字（G25 查覆盖度）。
7. **听众决定背景深度**：`mixed` 听众需 1 页背景或术语解释；`expert` 背景页 ≤ 2（G26 查）。

## 6. 28 项门控

G01 包有效 · G02 部件齐备 · G03 母版+版式 · G04 文本可编辑 · G05 备注存在 · G06 页级主张 ·
G07 证据映射 · G08 主线覆盖 · G09 页数预算 · G10 PDF 有效 · G11 PNG 有效 · G12 来源保留编辑 ·
G13 接地字符区间 · G14 单位保留 · G15 双跑幂等 · G16 契约字段 · G17 模板保真 · G18 版式绑定 ·
G19 逐页 diff · G20 原地编辑安全 · **G21 目标可检查** · **G22 一页一主张** · **G23 讲稿不重复页面** ·
**G24 时间预算成立** · **G25 问答覆盖** · **G26 听众适配** · **G27 取舍留痕** · **G28 强度诚实**

`fail` 把状态降级为 `partial`；`warn` 是环境性咨询项（无模板、无起始 deck、材料不足等），
在 `result.status_reason` 里如实列出。

## 7. 依赖与降级

- **必需**：Python 3.8+ 标准库（`zipfile` / `xml.etree` / `json` / `re` / `hashlib` / `zlib`）。
- **PDF 材料**：`pdftotext`（含 `pdf-text-tool`/`mutool` 别名）→ `pypdf`/`fitz`/`pdfminer` →
  **纯标准库文本层抽取**（FlateDecode + Tj/TJ）；扫描件无文本层时记 `missing`，不编造正文。
- **可选增强**：`soffice` 直接排版 PDF；`matplotlib` 出矢量 PDF；`Pillow` 出真实 PNG 预览。
- **字体**：主题声明 `latin` + `ea`（东亚）；中文 run 打 `lang="zh-CN"`，避免回退字体。

## 8. 异常处理

- 模板非法 → `template_info.valid=false`，G17 fail 并说明，仍产出内置母版稿（`partial`）；
- 起始 deck 页号越界/文本为空 → 记入 `edits_rejected`，其余编辑照做，不中断；
- 材料只有零星句子 → 页数少于时长，`underfill_reason` 说明，G24 记 warn；
- 某一阶段抛错 → 写出可解析 `result.json`（`status=failed` + 原因），已落盘产物保留，非零退出。

## 9. 最小示例

```bash
python scripts/run.py all \
  --input examples/input/case-01 \
  --work /tmp/talk/case-01 --out /tmp/talk-out/case-01
# 期望：mode=apply_template，8 台上页 + 2 备用页，27 pass / 1 warn / 0 fail
python scripts/bench.py --work /tmp/talk/case-01 --out /tmp/talk-out/case-01
# 期望：baseline 15 页且无引用、讲稿照抄；本 Skill 8 页、引用率 1.0、时间拟合 0.99
```

三个随包案例（**脚本真实运行产物，不是官方案例答案**）：

| 案例 | 场景 | 结果 |
|---|---|---|
| case-01 | 学位答辩 8 分钟 + 真实模板 | 10 页（8 台上 + 2 备用），27 pass / 1 warn |
| case-02 | 组会 12 分钟 + 起始 deck 改写 2 处 | 逐页 diff，母版字节不变，28 pass / 0 warn |
| case-03 | 项目评审 15 分钟 + 中文材料 + 无模板 | 9 台上页，中文讲稿，25 pass / 3 warn（无模板/无旧稿） |

## 10. 证据原则与边界

- 数字必须能在材料里精确命中；缺的进 `uncertainty` / `qa.fallback`，**不按印象取整**。
- 模板保真以**字节级 SHA-256** 判定（G17），不以"看起来一样"为准。
- 页上的引用用人类可读定位（`Fig. 2` / `§ Results`），精确字符区间留在 `sources.json`。
- `result.json#artifacts` 只列真实存在的文件；示例包内二进制以 `.b64.txt` 随附，`packaging` 说明编码与 sha256。
- 边界：不生成论文没有的图；不做统计推断；PPT 版式能力受模板本身限制（母版没有的版式不去造）。
