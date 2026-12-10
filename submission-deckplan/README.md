# Academic Talk Planner — 使用说明与提交说明

把一个案例目录里的研究材料，组织成**为某一场汇报服务**的页面：
可检查的目标、听众画像、按时长反推的页数、每页一句主张、页级证据、讲稿不念页面、追问有口径，
并交付可编辑 `.pptx`（继承真实模板 / 原地改写旧稿）与真实渲染的 PDF/PNG。

## 好任务（这道题解决什么）

同一篇论文，组会、答辩、评审要讲的重点不同；现成 Agent 的失败很集中：把摘要逐段搬成页、
页数与时长脱节、图表与页内结论不对应、备注复述页面、被追问时没有任何准备。
本作品把"从材料到可讲页面"做成一条可复跑、可核验的流水线：**每一页为什么存在、凭什么这么说、被问到时翻哪一页**都有记录。

## 好作品（怎么用）

```bash
python scripts/run.py all --input <case-dir> --work <work-dir> --out <out-dir>
```

- 输入：`case.json`（`case_id` / `task` / `audience` / `time_minutes` / `max_slides` / `material` /
  `template_file` / `start_deck` / `edits` / `output_contract`）
- 输出：`plan.json`（目标·听众·秒数·取舍）、`qa.json`（追问与口径）、`deck.json`（页结构）、
  `talk_script.md`（人可读讲稿）、`presentation.pptx`（可编辑）、`sources.json`（页级证据）、
  `check.json`（28 项门控）、`result.json`
- 三种模式：声明 `start_deck` → 原地改写旧稿并出逐页 diff；声明 `template_file` → 继承真实母版/版式/主题；
  都没有 → 内置母版从零成稿。
- 全部为 Python 3.8+ 标准库；PDF 三级抽取兜底，扫描件无文本层时如实记 `missing`。
- 完整规则见 `SKILL.md`；三组真实运行示例见 `examples/`（**脚本真实产物，不是官方案例答案**）。

## 好效果（对照）

同一份材料、同一台账，比较"朴素基线"（每个论断一页、备注照抄页面、无引用、无时长预算、无问答）
与本 Skill（`scripts/bench.py`，可复跑）：

| 案例 | 基线页数 / 超页数 | 本作品页数 / 超页数 | 页上有引用 | 备注照抄页面 | 时间拟合 |
|---|---|---|---|---|---|
| case-01 答辩 8 min | 15 / 超 6 页 | 8 / 0 | 0 → 100% | 100% → 0% | 0.99 |
| case-02 组会 12 min + 旧稿改写 | 27 / 超 17 页 | 8 / 0 | 0 → 100% | 100% → 0% | 1.00 |
| case-03 评审 15 min（中文） | 10 / 0 | 9 / 0 | 0 → 100% | 100% → 0% | 1.00 |

门控结果：case-01 `27 pass / 1 warn / 0 fail`，case-02 `28 / 0 / 0`，case-03 `25 / 3 / 0`
（warn 均为环境项：无模板 / 无起始 deck）。

## 三个示例案例

| 目录 | 场景 | 关键点 |
|---|---|---|
| `examples/input/case-01` | 学位答辩 8 分钟，真实模板 `template.pptx` | 母版/版式/主题字节不变（G17），2 页隐藏备用页 |
| `examples/input/case-02` | 组会 12 分钟，起始 deck 改标题 + 方法页补一条 | 原地改写，母版 SHA 不变，逐页 before/after diff |
| `examples/input/case-03` | 项目评审 15 分钟，中文材料，无模板 | 中文讲稿与页主张，无模板时如实 warn |

`examples/output/*` 里二进制以 `.b64.txt` 随附（pptx / png），`result.json#packaging` 说明编码与 sha256；
真实运行会直接写出同名二进制文件。

## 已知限制

- 材料本身没有的图不会生成；本作品只组织与引用已有内容。
- 材料只有零星句子时页数会少于时长，`plan.time.underfill_reason` 记录缺口，不编内容凑满。
- 模板没有的版式不会去造；`apply_template` 只能使用模板自带的 layout。
- 示例论文为随包的小型演示材料；平台正式案例为真实论文，抽取质量以实际运行为准。
- `scripts/bench.py` 是结构性对照，不是官方分数。

## 来源与依赖

- 运行代码为本作品原创，标准库实现；未打包第三方库。
- 模板/起始 deck 为随包示例，由本作品生成（navy+amber、Georgia），非真实机构模板。
- 示例论文为自撰演示文本，用于展示抽取与证据绑定流程。

## 提交

- 作品根目录即本目录；入口 `SKILL.md`，运行入口 `scripts/run.py`。
- GitHub 链接见 `GITHUB_URL.txt` 第一行。
