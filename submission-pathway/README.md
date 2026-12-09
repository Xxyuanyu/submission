# Biological Pathway Editor — 交付导览

把生物机制材料变成**可编辑、可复核、可导出**的通路图。核心：实体/边可回到原文，图例与箭头语义自洽，源文件可改可重导。

## 目录

```
SKILL.md              调用步骤 / 依赖 / 异常处理 / 最小示例 / 输出契约
README.md             本导览
BUILD_REPORT.md       三案真实运行数字与诚实边界
scripts/
  ontology.py         生物本体：实体类型 / 关系→箭头 / 区室 / 证据强度（集中、可审计）
  ingest.py           输入归一化（软换行折叠、标题剥离、路径解析）
  extract.py          接地台账：实体 / 关系 / 别名 / 区室 / 反馈
  layout.py           区室泳道 + 拓扑分层 + 反馈环路由
  svg.py              分层可编辑 SVG（基因斜体、5 类箭头、溯源属性）
  svg_edit.py         <g> 块级原地编辑（保留来源）
  export.py           PDF(矢量+嵌入字体) / PNG(300dpi) 双后端 + stdlib 兜底
  check.py            16 门控（含 4 项生物专项）
  result.py           契约映射 / status / uncertainty
  run.py              主编排（分阶段）
  selfcheck.py        提交前自检（限额 / 编码 / 语法 / 产物）
examples/input/       三个自建合成案例（非正式案例）
examples/output/      三案真实产物（SVG + JSON 证据；PDF/PNG 为运行时产物）
GITHUB_URL.txt        公开作品链接
```

## 三案结果（均为脚本真实运行产物）

| 案例 | 模式 | 实体/关系 | 区室带 | 门控 | 状态 |
|---|---|---|---|---|---|
| case-01 EGF–MAPK | 显式 spec | 12 / 15 | 4 带 | 15 pass / 1 warn / 0 fail | partial（无编辑请求） |
| case-02 p53–MDM2 | 显式 spec + 3 编辑 | 7 / 8 | 1 带 | **16 pass / 0 fail** | **complete** |
| case-03 Wnt 中文 | 自动抽取 | 10 / 9 | 3 带 | 15 pass / 1 warn / 0 fail | partial（无编辑请求） |

唯一 warn 是 G10（无编辑请求），如实记录。双跑幂等通过（G12 消失）。

## 生物专项能力

- **命名规范**：gene 斜体、protein 直立；物种前缀保留；同义名/旧名合并。
- **调控语义**：激活→箭头、抑制→T 形、磷酸化/泛素化→菱形、转运/募集→虚线、结合→无向线、定位→包含。
- **区室布局**：胞外→膜→胞质→核→细胞器纵向泳道；受体不得画在核内（G13）。
- **通路方向**：拓扑分层（上游在上）；反馈环显式识别并走右侧回路（G16）。
- **图例自洽**：图例键 = 画出的谓词 = 实体类型 = 使用的区室，一一对应（G5）。
- **证据强度**：direct/indirect/inferred/uncertain 标注在边上（G16）。

## 自检与提交

```bash
python scripts/selfcheck.py --skill .
```

三案零 fail、契约全映射、渲染证据完整。详细数字与限制见 `BUILD_REPORT.md`。

## 诚实边界

- 示例材料是自建合成教学片段，**不是**平台正式案例，也不含任何预制答案。
- 自动抽取对复杂中文句式是近似；无法确认的关系进 uncertainty，不猜。
- 未声明区室按类型保守推断并标 `compartment_inferred`，评审可据此复核。
- PDF/PNG 不在提交包内（平台只允许 UTF-8 文本文件）；`export_report.json` 记录真实渲染的 SHA-256/字节/DPI/字体嵌入。运行时脚本会真实重新生成。
