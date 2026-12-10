# BUILD_REPORT — 真实运行记录、修掉的 bug 与仍存在的风险

记录本作品从"把上一版 PPT Skill 改造为内容组织 Skill"到三案例全绿的过程。
所有数字来自本机实际运行（`python scripts/run.py all`），不是估计。

## 1. 运行环境与命令

```
Windows 10 / Python 3.13.12 (标准库)
python scripts/run.py all --input deckplan-cases/case-0X --work <tmp>/w --out <tmp>/o
python scripts/bench.py --work <tmp>/w --out <tmp>/o
```

三案例最终结果（2026-12-10）：

| 案例 | 状态 | pass/warn/fail | 台上页 | 备用页 | 时长拟合 |
|---|---|---|---|---|---|
| case-01 答辩 8min + 模板 | complete | 27 / 1 / 0 | 8 | 2 | 405s / 408s |
| case-02 组会 12min + 旧稿改写 | complete | 28 / 0 / 0 | 8 | 2 | 612s / 612s |
| case-03 评审 15min 中文 + 无模板 | complete | 25 / 3 / 0 | 9 | 1 | 765s / 768s |

warn 全部是环境项：`G17/G18 no template`、`G19 no starting deck`。

## 2. 本轮真正修掉的 bug（按发现顺序）

1. **标题行被当成 claim**：材料第一行标题与 `Background.` 被 `split_sentences` 合并成一句，
   背景页主张变成"论文标题 + Background"。→ 新增 `_is_headinglike()`（多首字母大写、无动词、
   词数 ≤12）与 `_strip_label()`，标题不再进台账。
2. **中文句子被长度阈值吞掉**：`len(s) < 25` 是按英文设的，中文 16 字的结论句全被丢弃，
   导致中文案例缺"结论页/第二个结果页"。→ `_min_len()` 按 CJK 比例降到 12。
3. **中文没有空白，整段被当一句**：`split_sentences` 只在 `。` 后有空格时切分。→ 改为
   `(?<=[。！？])` 直接切，中文主张粒度从"整段"变成"一句"。
4. **小节标签丢失**：材料被 `_fold_soft_wraps` 折叠后，行首锚定的 `_section_map` 全部失效，
   台账 `section` 恒为 None。→ 增加"粘性小节"：带标签的句子把 section 传给后续句子；
   同时支持行内标签（`结论。…`）。
5. **结果页选了 characterization 而不是主结果**：结果池按原文顺序取，`120 nm` 抢先于
   `78% 释放`。→ 新增 `_headline_score()`，有对照/显著性/百分比的结论优先。
6. **结果只有 1 条时不出结果页**：`_pick_result_slide_count()` 里 `n_result <= 1 → 0`。
   → 改为 `<=0 → 0`，单条结果也单独成页。
7. **15 分钟只有 4 页，方法页 283 秒**：时间按角色权重均分后没有上限。→ 加 `ROLE_SECONDS_CAP`
   （方法/结果 ≤150s，标题 ≤40s），超出上限的秒数按 5 秒步长回填给有余量的页；
   仍装不下的记 `underfill_reason`，G24 由 fail 降为 warn（诚实而非硬凑）。
8. **`bpts` 未定义**：在 ooxml 里给"页面上已有 Evidence 行就不再加页脚"打补丁时，
   引用了只在 else 分支定义的变量，标题页直接 `UnboundLocalError`。→ 改用 `s.get("bullets")`。
9. **备用页与问答脱钩**：`qa` 在 `deck.finalise()` 之前生成，那时还没有隐藏页，
   `backup_slide` 全为 None。→ 新增 `qa.attach_backups()`，finalise 之后回填页号并重算 `with_backup`。
10. **双跑不稳定（G15 fail）**：`ooxml.build_pptx` 用 `writestr(name, data)` 写 zip，
    条目时间戳取当前秒；两次构建跨秒即不同。→ 固定 `ZipInfo(date_time=(2026,1,1,0,0,0))`，
    `edit._write_parts` 同样处理；模板克隆路径本来就是固定时间戳。
11. **`result.json#artifacts` 缺 `result`**：`artifacts` 在 `result.json` 写出前计算，
    `(out/target).exists()` 为假。→ 对 `result.json` 单独放行。
12. **页上引用是调试串**：`Evidence: source_text[898:1031]` 讲者没法念。→ 页上用人类可读定位
    （`Fig. 2` / `§ Results`），精确字符区间留在 `sources.json`；渲染器同步去重。
13. **PNG 预览截断**：Pillow 预览单行 `[:70]` 直接画出边界外。→ 按宽度 `wrap_lines` 多行绘制。
14. **Q1 问的不是台上的数字**：问答取台账第一条结果（120 nm），而台上讲的是 78%。
    → 改为从 `plan.stage` 的 result 页取主张，条件句优先匹配 `pH/measured/randomised/n=`。

## 3. 保留的取舍（不是 bug）

- `plan.cuts` 只保留前 8 条：材料极长时，完整裁剪记录会淹没 `plan.json`；被裁论断仍在
  `ledger.json` 与备用页中可查。
- 无模板时 `G17/G18` 记 warn 而非 pass：没有模板就没有"保真"可谈，不假装通过。
- `bench.py` 是结构性对照（页数、引用率、备注重复率、时间拟合），不等于平台评分；
  平台分数由 Harbor 外部评测给出，作品不自报分数。

## 4. 仍需注意的风险

- 真实论文常含双栏排版与公式，`pdftotext` 的阅读顺序可能把图注混入正文；本作品会把这类句子
  当普通 claim，可能选中图注作为页面主张。缓解：图注若含 "Fig./Table" 会被优先当作引用标签，
  但语义判断仍有限。
- 表格型材料只按"行 × 数值列"生成数据 claim，不识别合并表头与单位换算。
- 模板版式数量不足以承载 9 页时，会复用同一 layout（G18 仍通过，因为绑定的是模板真实 layout），
  但视觉上会显得重复。
- 材料语言混杂（中英各半）时，`is_zh()` 以 CJK 比例 0.12 为界，可能判成英文，讲稿语言随之偏移。
