# Build Report — Apparatus & Technical Route Editor

## 题目对应

挑战 `challenge-9034312d`：实验装置图与技术路线图。评分强调科学实体可追溯、连接与先后顺序正确、可编辑源文件与真实导出件。本 Skill 针对这三点建立确定性管线与 16 项门控，不提交任何预制正式答案。

## 架构

| 阶段 | 脚本 | 职责 |
|---|---|---|
| ingest | `ingest.py` | 归一化 case.json、路径/内联材料、PDF 文本层、软换行折叠 |
| extract | `extract.py` + `ontology.py` | 显式 spec / 中英文自动抽取；实体、关系、步骤、阶段的接地台账 |
| layout | `layout.py` | 有序工作区泳道、步骤编号徽标、拓扑层、回流回路、图例同源 |
| svg | `svg.py` | 分层可编辑 SVG，`data-*` 溯源，文字不轮廓化 |
| edit | `svg_edit.py` | `<g id>` 块级原地编辑，块外字节不变 |
| export | `export.py` | matplotlib 矢量 PDF + 300dpi PNG；stdlib PDF 兜底 |
| check | `check.py` | 16 门控，含工作区/步骤顺序/流闭合/证据记录专项门 |
| result | `result.py` | output_contract 映射到真实产物，未映射字段显式声明 |

## 关键设计决策

1. **本体驱动而非关键词猜测**：连接谓词、实体类型、工作区顺序集中在 `ontology.py`，未知谓词跳过并记录，避免凭空补管路的常见错误。
2. **方向是数据，不是装饰**：每条边带 `effect/direction/glyph`；物料流必须实线箭头，回流必须走回路并标 `feedback`，物理连接保持无向直线。门控 G6/G15 直接校验。
3. **步骤顺序可数值核验**：步骤带 `number`，SVG 有可见徽标；`step_next` 必须 n→n+1，门控 G14 比对数字与徽标数量。
4. **导出证据真实**：提交包不内嵌 PDF/PNG 二进制；`export_report.json` 记录实际渲染的 SHA-256、字节数、DPI 与字体嵌入状态。
5. **源保留编辑**：编辑只替换目标 `<g>` 块，块外逐字不变；新标签必须在原文出现，否则拒绝并记录到 uncertainty。

## 验证结果

三组示例均运行两遍以验证幂等：

| 示例 | 抽取 | 图元 | 门控 | 状态 |
|---|---|---|---|---|
| case-01 装置流向 | 8 实体 / 7 关系 | 6 工作区、8 节点、7 边 | 16 pass / 0 warn / 0 fail | complete |
| case-02 步骤与回流 | 6 实体 / 5 关系 / 4 步骤 | 4 工作区、6 节点、5 边、4 徽标 | 16 pass / 0 warn / 0 fail | complete |
| case-03 阶段路线 | 4 实体 / 3 关系 / 4 阶段 | 4 自定义阶段、4 节点、3 边 | 16 pass / 0 warn / 0 fail | complete |

三组均无未映射契约字段、无 fail 门；SVG/PDF 双跑 SHA 一致。`scripts/run.py` 的失败路径也会写出可解析的 `result.json`（`status=failed` 加 abort 原因），评测器在异常输入下仍能读到结构化结果。渲染后端为 matplotlib，PDF 页面尺寸与画布一致，PNG 为 300dpi。

## 资源与自查

- Skill 资源：49 个 UTF-8 文本文件，单文件 < 500KB，总计约 0.55MB，无符号链接、无二进制资源。
- 自查命令：`python scripts/selfcheck.py --skill .`，结果 `ok=true`。
- 运行时产物（PDF/PNG）由平台保留，不作为 Skill 静态资源提交。

## 已知限制

- PDF 仅读取已有文本层；扫描件需另附文本材料，不做 OCR 猜测。
- matplotlib 不可用时 PDF 使用标准 14 字体且不嵌入，check G8 会如实记录 `font_embedded=false`。
- 自动模式依赖显式谓词表；复杂长句建议提供 `connections`/`steps` 显式 spec。
- 本 Skill 不评价实验方案的科学合理性，也不做数值拟合。
