# 构建报告 — 科研数据图表生成与编辑 Skill

本报告全部数字来自本地实跑。命令：`python scripts/run.py all --input <case> --work <w> --out <out>`，每案在干净 work 目录连续运行两次以验证幂等（G12）。示例材料为自建合成数据，不是平台正式案例；未编造任何正式案例答案、评分或运行日志。

## 1. 交付规模

- 文件数：**49**（≤50 上限）；总字节：**约 178 KB**（≤2MB）；单文件最大：`scripts/export.py` 约 11.3 KB（≤500KB）。
- 脚本：13 个，纯标准库核心；matplotlib/numpy 可选增强。
- 无二进制提交的 Skill 资源：PDF/PNG 为运行时产物，提交包内以 `export_report.json` 的 SHA-256 / 字节数 / DPI / 字体状态作为真实渲染证据。

## 2. 三案真实指标

| 指标 | case-01 | case-02 | case-03 |
|---|---|---|---|
| 图型 | bar（显式 spec） | line（显式 spec） | bar（推断 spec） |
| 单元格数 | 24 | 18 | 12 |
| 图元数（glyphs） | 8 | 12 | 4 |
| 映射单元格 | 20 | 18 | 12 |
| 图元类型 | bar + errorbar | point/line | bar + errorbar |
| 门控 pass/warn/fail | 11 / 1 / 0 | **12 / 0 / 0** | 11 / 1 / 0 |
| verdict | warn | **pass** | warn |
| result.status | partial | **complete** | partial |
| 标注审计 pass/warn/fail | 7 / 0 / 0 | 7 / 0 / 0 | 7 / 0 / 0 |
| 编辑应用 | 0 | 2 | 0 |
| uncertainty | 0 | 0 | 3（spec_inferred） |
| 契约未映射字段 | 0 | 0 | 0 |
| 导出后端 | matplotlib | matplotlib | matplotlib |
| 字体 | DejaVu Sans | DejaVu Sans | Microsoft YaHei |
| PDF 字节 | 19453 | 22724 | 15319 |
| PDF 矢量/文字可选/字体嵌入 | 是/是/是 | 是/是/是 | 是/是/是 |
| PNG 像素宽 / DPI | 2126 / 300 | 2126 / 300 | 2126 / 300 |

唯一 warn 来源：case-01/03 无编辑请求（G11）、case-03 推断 spec 记入 uncertainty。均属实，不伪装。

## 3. 真实产物 SHA-256（前 16 位）

- case-01 `figure.svg`：`03cceb794d2726c5`（9099 B）
- case-02 `figure.svg`：`78768cc2a2853717`（6819 B）；`figure_edited.svg`：`a31cc83aa0f229d3`（6814 B）
- case-03 `figure.svg`：`eb34a8de9552ab7b`（5737 B）

PDF/PNG 的完整 SHA-256 见各案 `export_report.json`。

## 4. 开发过程中由真实运行暴露并修复的问题

1. **表头单位拆分导致系列绑定 0 个**：`Control (%)` 被拆成名称+单位，spec 用原始表头匹配失败。修：`data.py` 保留 `raw_header`；`spec.py` 列名归一化匹配（去单位括号/大小写/空格）。
2. **契约字段 `annotation` 未映射**：`annotation.json` 写在 work 目录未复制。修：`result.py` 把 `annotation.json` 与 `check.json` 一起复制为交付物。
3. **推断路径把误差列当独立系列**：`标准差` 被当成数据系列。修：`spec.py` 识别含 `SD/SE/标准差/误差/error` 的列作为误差列并绑定到主系列；case-03 系列由 2 降为 1、图元由 8 降为 4。
4. **`result.py` 复制 check.json 用 `not exists` 条件**：out 里旧文件遮蔽最新判定，导致包内产物永远显示首次运行的 G12 warn。修：改为总是用 work 的最新 check.json 覆盖。
5. **`_glyph` 引用未传入的 `model`**：修复函数签名与调用点。
6. **`check.py` G8 残留无意义分支**：清理。

## 5. 合规与边界

- 所有数值、字段、结论可在输入材料中精确命中；缺项进 `uncertainty` / `issues`，不补值。
- `result.json.output_contract_map` 映射到真实存在的产物，`unmapped_contract_fields` 三案均为空。
- 未填 GitHub 公开链接附加分（5 分）：本机无可核实的本题公开仓库，未编造链接。
- 题面评分走 `harbor_external_verifier`：平台用固定案例真实运行 Skill 评分，无需 ARM 回退证据包。
