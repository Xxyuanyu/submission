# Apparatus & Technical Route Editor

面向"实验装置与技术路线图"赛题的 Skill：从材料抽取实体、连接、步骤与阶段，输出可编辑 SVG、真实 PDF/PNG 预览和逐元素来源台账。

## 快速开始

```bash
python scripts/run.py all --input examples/input/case-01 --work /tmp/work --out /tmp/out
python scripts/selfcheck.py --skill .
```

`/tmp/work` 与 `/tmp/out` 可替换为任意工作目录；平台运行时对应 `/app/work` 与 `/app/output`。

## 输入约定

- `case.json` 必须存在；材料可以是文件路径，也可以用 `material_text` 内联。
- 显式声明优先级高于自动抽取，但标签与证据 quote 仍逐一接地校验。
- 连接用 `subject/object/predicate/evidence`；步骤用 `number/label/zone/evidence`；阶段用 `id/label/order`。
- 谓词表与工作区表见 `scripts/ontology.py`，不在表中的谓词会被拒绝并记录，不会猜边。

## 三组示例（均为示例，不是正式案例答案）

| 示例 | 覆盖能力 |
|---|---|
| `case-01` | 装置清单、物料流、物理连接、加热与监测信号、原地条件编辑 |
| `case-02` | 四个编号步骤、并行支路、滤液回流、步骤顺序门控 |
| `case-03` | 自定义四阶段技术路线、依赖关系、节点标签原地编辑 |

示例输出中的 PDF/PNG 二进制不随 Skill 包分发；`export_report.json` 保留真实渲染的 SHA-256、字节数、DPI 与字体嵌入状态，便于复核。

## 产物

`figure.svg`（可编辑源）、`figure.pdf`、`figure.png`、`result.json`、`sources.json`、`ledger.json`、`layout.json`、`change_log.json`、`check.json`；有 `edits` 时另有 `figure_edited.svg` 与 `edit_report.json`。

## 复用与限制

- 无外部网络依赖；matplotlib 缺失时 PDF 走纯标准库后端，字体不嵌入并如实记录。
- PDF 仅提取已有文本层；扫描件需先提供文本材料，不做 OCR 猜测。
- 不判断实验方案本身的科学合理性，也不做数值拟合。
- 修改本体即可扩展到新的装置类型或连接语义；所有图元都带 `data-*` 溯源属性，便于二次开发。

## 失败清单（真实运行中踩到并已修）

| 现象 | 根因 | 处置 |
|---|---|---|
| `ingest: no case.json` | 输入目录没有 `case.json` 入口 | 中止但写 `result.json`（`status=failed` + 原因），不静默失败 |
| 中文标签变方框 / 导出缺字 | 字体未回退到 CJK 字族 | `export.py` 按平台可用字体依次回退（YaHei → SimHei → DejaVu），`export_report.json` 记录实际字族 |
| 同层节点重叠、连线穿过文字 | 单层宽度超画布 | 按 `(zone, y)` 分行 + 超宽自动拆行，G7 复检包围盒相交 |
| 步骤编号与正文错位 | 抽取到序号但未建立 `n→n+1` | 步骤带数值 `number` 与可见徽标，G14 比对数字与徽标数 |
| 回流被画成前进箭头 | 未区分 `recycles_to` 与 `flows_to` | 回流走回路路径并标 `feedback`，G6/G15 校验端点方向 |
| PDF 生成但字体未嵌入 | 无 matplotlib，退回标准 14 字体 | 如实写 `font_embedded=false`，G8 记 warn 不伪造通过 |
| 包内文件数超 50 | 示例产物过多 | 内联 `graph`/`material` 到 `case.json`，删重复记录，`selfcheck.py` 卡门 |
| 评测读不到结果 | 异常路径无 `result.json` | `run.py` 失败路径必落可解析结果 |
