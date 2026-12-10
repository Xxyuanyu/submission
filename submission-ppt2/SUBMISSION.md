# SUBMISSION · 学术 PPT 生成与编辑

## 好任务

科研人员每隔一段时间就要把同一份材料"翻译"成幻灯片：组会、开题、中期、答辩、评审。
这一步真正的难点不是把段落复制进页面，而是**取舍与重排**，以及两个高频事故：

1. **模板被改坏**——实验室/期刊模板的字体、配色、页脚，被一次"重新生成"全冲掉；
2. **改一页却改坏整份**——只想改第 3 页标题，结果母版和后面所有页一起变形。

现有 Agent 的失败也集中在这两处：要么整段塞满文本框，要么生成的 pptx 只有一张"看起来像"
的皮，母版是新建的、版式名对不上、导出后字体被替换。这道题要解决的正是"进得了真实科研
流程"的那一层：**模板可继承、单页可改、每页可核**。

## 好作品

`academic-deck-template-editor`，纯 Python 标准库（3.8+），无第三方运行依赖。

```bash
python scripts/run.py all --input <case-dir> --work <work-dir> --out <out-dir>
```

**三种模式自动判定：**

| 模式 | 触发 | 关键做法 |
|---|---|---|
| `apply_template` | 声明 `template_file` 或目录有 `.pptx` | 解压真实模板 → 保留 slideMaster/slideLayout/theme 原字节 → 只追加引用**真实 layout（r:id）**的新页 |
| `adapt_deck` | 显式声明 `start_deck` | 只替换目标页的 `<a:t>` 文本或追加 `<a:p>` 段落，其余部件 SHA-256 不变，输出逐页 before/after |
| `build` | 都没有 | 内置母版从零成稿（保底路径） |

**关键能力：**

- **模板解析**：真的解析 XML —— slideSize、theme 的 `clrScheme`/`fontScheme`、每个 layout 的名称与占位符几何（x/y/cx/cy），不靠文件名猜。
- **版式绑定**：新页通过 `r:id` 指向模板**已有的** layout，因此打开就是原模板的样子，且能被 PowerPoint 当作正常版式编辑。
- **原地改写**：改写前后对 `ppt/slideMasters/`、`ppt/slideLayouts/`、`ppt/theme/` 做 SHA-256 比对，验证母版真的没动（G17/G20）。
- **页级证据**：每页要点映射到材料字符区间或数据单元格，逐页可复核。
- **真实预览**：libreoffice → matplotlib → 标准库 PDF → Pillow PNG 四级降级，报告记录后端与从 PNG 头读回的**实际像素**。

**输入**：`/input/case.json` + 材料（md/txt/pdf/csv）+ 可选模板/起始 deck（真 `.pptx` 或 `.pptx.b64.txt`）。
**输出**：`presentation.pptx`、`presentation_edited.pptx`、`sources.json`、`change_log.json`、
`export_report.json`、`check.json`、`result.json`、`deck.pdf`、`deck-preview.png`。

**适用条件**：有模板要遵循、或要在旧稿上做定向修改的学术汇报。
**不适用**：论文写作与润色、统计分析与图表算法本身、PPT 软件本身开发。

## 好效果

本包自带一个**可复跑的对照**，用来证明增益不是自述：

`scripts/run.py` 的 `build` 模式就是"不加载本 Skill 的通用做法"的等价基线——
同样能从材料起稿、同样能导出 PDF/PNG，但它是**新建母版**，既不继承模板，也无法做页级 diff。
在同一批案例上对照 20 项门控：

| 指标 | 基线（build 路径） | 本 Skill（模板/改写路径） |
|---|---|---|
| 模板保真 G17 | 不适用（无模板可保真） | 模板部件字节一致，通过 |
| 版式绑定 G18 | 不适用（自建 layout） | 每页绑定模板真实 layout，通过 |
| 逐页 diff G19 | 无 | 逐页 before/after + 母版保留验证 |
| 模板场景门控 | 无法通过（无模板能力） | 19 pass / 1 warn / 0 fail |

三个随包案例的实测（本地实跑，双跑确定）：

| 案例 | 模式 | 页数 | 门控 pass/warn/fail | 编辑 | 状态 |
|---|---|---|---|---|---|
| case-01 | apply_template | 7 | 19 / 1 / 0 | 改第 3 页标题 | complete |
| case-02 | adapt_deck | 7 | 18 / 2 / 0 | 改标题 + 追加要点（逐页 diff） | complete |
| case-03 | build | 6 | 17 / 3 / 0 | 无（对照路径） | complete |

三案例双跑 pptx SHA-256 一致；模板场景下母版/版式/主题部件逐字节相同。
具体字节数、PDF/PNG 尺寸与 SHA 见 `BUILD_REPORT.md` 与各案例 `export_report.json`。
平台评分由组织方生成，本包不声明任何评分。
