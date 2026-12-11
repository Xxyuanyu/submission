# BUILD_REPORT — 真实运行、修掉的 bug 与风险

本作品以同族"内容组织"包为基座，把重心改为**模板与格式适配**：新增 `fit.py`（测量与字号阶梯）、
`media.py`（图片等比 / 原生图表 / 图号），并把 `template.py`、`ooxml.py`、`check.py` 扩到 35 项门控。

所有数字来自本机实际运行（Python 3.13 标准库，无 office 渲染器）。

## 1. 三案例结果（2026-12-11）

| 案例 | 状态 | pass/warn/fail | 页数 | 关键点 |
|---|---|---|---|---|
| case-01 答辩 8min + 真实模板 + 长标题 + 图 | complete | 34 / 1 / 0 | 11（9 台上 + 2 备用） | 封面 28 pt / 3 行；图 1 等比 1.778；页码 1..11 |
| case-02 组会 12min + CSV 图表 | complete | 31 / 4 / 0 | 10 | 4 柱原生图 + 数值标签 + 图注；warn 全为无模板项 |
| case-03 评审 12min 中文 + 模板 + 图 | complete | 33 / 2 / 0 | 10 | 中文两级字号；CJK 导出 warn 如实说明 |

## 2. 本轮真正修掉的 bug

1. **图片写不进 pptx**：在 `clone_with_deck` 里，`<p:pic>` 是在 `_slide_xml()` 已经序列化之后才 append 的，
   所以 `ppt/media/*` 有文件、slide XML 里却没有图。改为媒体与图注先入 shapes，再统一序列化。
2. **标题页多出一个孤儿占位符**：`_slide_shapes` 的 `else` 分支对标题页也生成了空 Body，
   带 `ph type=body idx=1`，而 Title Slide 版式只声明 title/subTitle → G29 fail。改为 `elif body:`。
3. **页码只在 build 模式存在**：模板模式的补丁没打进去（替换串不匹配、静默失败），
   G34 报 `page_numbers=[]`。改为在 `_slide_shapes` 末尾按 `s["page_no"]` 生成，并在克隆循环里赋值。
4. **占位符解析函数写坏**：一次批量替换把 `_ph_list` 写成了带续行符的残句，语法检查能过、逻辑不通。
   重写为按 `<p:ph .../>` 属性解析。
5. **fit 规则字符串格式化报错**：`"...97% of the...%d pt..." % MIN_PT` 把 `97%` 当成占位符 →
   `TypeError`。转义为 `97%%`。
6. **导出对账 join 崩溃**：`" ".join([...] + [...] for s in slides)` 生成器产出的是 list，
   报 `expected str, instance list found`。改为扁平生成器。
7. **中文导出被误判为 fail**：matplotlib/stdlib 后端没有 CJK 字形，PDF 里中文全丢，覆盖率 0.04。
   改为：先看 PDF 文本是否含 CJK，若无则只按拉丁覆盖率与页数判定，并**warn**说明缺字形。
8. **同一论断被放到两页**：`take()` 只把选中的 claim 记进 `used`，却从不从候选池里排除，
   结果第 4、5 页是同一句；数据案例里表现为两页都在讲同一个数字。改为候选池先过滤 `used`。
9. **`than` 命中 `methanol`**：`_headline_score` 用裸子串匹配 comparison 词，
   "me-**than**-ol" 让普通测量句拿到 +3，结果页排序全乱。改为 `\b(?:compar\w*|versus|vs|than|control)\b`，
   并补 `highest/best/optimal` 与"≥2 个数字"的加权。
10. **标签列被当成测量值**：CSV 的 `formulation=Cu-CHA-1wt` 含数字，被抽成"数据论断"，
    排序时抢到结果页。改为跳过 label/sample/group 列与"值等于行标签"的单元格。
11. **标题框用了猜的尺寸**：`fit_title(..., 26.0)` 与实际占位符无关（内容页 18 mm、封面 40 mm）。
    新增 `title_box_mm()` 从模板占位符取几何，长标题才会真正降级。
12. **有图页按整宽排版**：图片在 fit 之后才挂上，主张/正文按 302 mm 宽度算，实际只有 151 mm →
    主张必然溢出。把 `media.assign` 提到 `fit.apply` 之前，并在 fit 里对含图页宽度减半。
13. **正文比主张还大**：有图页主张降到 22 pt，正文仍是 24 pt。改为正文字号阶梯上限 = 主张 −4。
14. **整册一致性误报**：G34 把封面标题几何也算进"应一致"的集合（封面本就与内容页不同）。
    改为比较第 2 页起的内容页。

## 3. 保留的取舍（不是 bug）

- **不追求"填满页面"**：一页一句主张，填充率低是设计选择；本作品比较的是"是否可解释"，
  不是"占了多少面积"。
- **12 pt 下限**：宁可多一页，也不压到读不清；触发拆页时 `fit_report.splits` 会记录。
- **无 CJK 字形不伪造**：后端缺字体时不嵌造假字形，只在 G35 warn 并写清需要 office renderer。
- **演示材料句子短**：三组材料在 18 pt 下并未触发溢出，因此对照表不拿"溢出页数"说事，
  改比图片宽高比偏差（21.2% → 0%）、图号（0 → 1）与导出核对（无 → 实测）。

## 4. 仍存在的风险

- 真实论文双栏 PDF 的阅读顺序可能把图注混入正文，图注会被当作 claim；目前只按 `Fig./图` 前缀降低误判。
- 只支持 PNG/JPEG 图片；EMF/WMF 会跳过并在 `figures.json` 记为未使用。
- 原生图表只做柱状（单系列）；折线/多系列需要扩展 `chart_shapes`。
- 模板版式过少时（例如只有 Title Slide + 一个 Content）会复用同一 layout，视觉上重复但绑定仍真实。
- CJK 导出质量依赖后端；本机无 soffice，因此中文案例的 PDF 缺字形，已如实标注。
