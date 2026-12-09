# 科研数据图表生成与编辑 Skill — 交付导览

## 做什么

把论文里的数值表变成**可编辑、可溯源、可核验**的科研图表。核心不是"画一张好看的图"，而是让每个图元都能回答三个问题：它画的是哪个数？这个数来自哪张表的哪一行哪一列?改动后来源是否还在？

## 目录结构

```
SKILL.md              调用步骤 / 依赖 / 异常处理 / 最小示例 / 证据原则
README.md             本文件：交付导览
BUILD_REPORT.md       三案真实运行数字（全部来自本地实跑）
scripts/
  _common.py         确定性 JSON/文本 IO、颜色与几何工具
  ingest.py          输入归一化（case.json + CSV/表格/材料）
  data.py            表格解析：带来源的单元格 + 列类型/单位识别
  spec.py            图表规格解析与推断（误差列识别）
  chart.py           数据→图元映射 + 图元↔单元格双向索引
  svg.py             可编辑 SVG 渲染（data-source-* 溯源属性）
  svg_edit.py        保留来源的 XML 块级原地编辑
  annotation.py      标注审计（轴/单位/图例/值域/误差/图名）
  export.py          PDF/PNG 导出（matplotlib + stdlib 兜底 + CJK 字体探测）
  check.py           12 项门控 + 幂等 digests
  result.py          汇总、契约映射、sources/change_log
  run.py             主编排（prep/build/check/all）
  selfcheck.py       提交前资源限额/编码/语法/路径自检
examples/
  input/case-01|02|03/   示例输入（自建合成数据，非官方案例）
  output/case-01|02|03/  真实运行产物（SVG/JSON；PDF/PNG 证据见 export_report）
```

## 三案实测（真实运行）

| 案例 | 图型 | 单元格/图元 | 双向映射 | 门控 | 状态 |
|---|---|---|---|---|---|
| case-01 | 分组柱状 + 误差线（显式 spec） | 24 / 8 | 20 映射 | 11 pass / 1 warn / 0 fail | partial（无编辑请求） |
| case-02 | 折线图 + 双编辑 | 18 / 12 | 18 映射 | **12 pass / 0 warn / 0 fail** | **complete** |
| case-03 | 中文柱状 + 推断 spec | 12 / 4 | 12 映射 | 11 pass / 1 warn / 0 fail | partial（无编辑请求 + 推断标注） |

三案标注审计均 7/7 pass；契约字段 0 unmapped；双跑 digests 一致（G12 通过）。唯一 warn 是无编辑请求时的 G11，如实记录。

## 关键能力

1. **图元双向映射**：`mapping.json` 同时给出图元→单元格与单元格→图元，`sources.json` 记录每个源单元格的文件/列/行/原始值。
2. **值保真门控**：G5 用图元几何反算数值，与源值比对，不一致即 fail。
3. **保留来源编辑**：`svg_edit.py` 只替换目标 `<g>` 块，其余字节不变，编辑后 `data-source-*` 溯源属性保留。
4. **推断有据**：无显式 spec 时按列类型推断，误差列识别为误差而非系列；推断项进 `uncertainty`，不伪装成确认值。
5. **真实导出证据**：`export_report.json` 记录 PDF/PNG 的 SHA-256、字节数、DPI、字体嵌入——平台只允许 UTF-8 文本资源，故二进制不随包提交，运行时真实生成。

## 自检与提交

```bash
python scripts/selfcheck.py --skill .     # 资源限额/编码/语法/路径
python scripts/run.py all --input <case> --work <w> --out <o>   # 真实运行
```

题面限制：Skill 资源 ≤50 个 UTF-8 文本文件、每文件 ≤500KB、总量 ≤2MB；禁二进制。本包 49 文件、约 178KB。
