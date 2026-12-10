# 图形摘要 Skill · Graphical Abstract Editor

把研究描述 / 实验记录 / 数据表，转成可编辑、可溯源、可核验的单页图形摘要：四面板（问题→方法→结果→结论）、数据编码条、图例、真实 PDF/PNG 导出。

## 快速开始

```bash
python scripts/run.py all --input examples/input/case-01 --work work/case-01 --out out/case-01
cat out/case-01/result.json
```

## 目录结构

```
SKILL.md              用途、触发、输入输出、异常处理（平台加载入口）
README.md             本文件
BUILD_REPORT.md       本地实跑数字与验证记录
GITHUB_URL.txt        公开作品链接
scripts/
  run.py              入口：阶段串联 + 失败兜底
  ingest.py           输入归一化（材料/数据表/内联文本/内联面板）
  panels.py           四要素面板映射 + 数据编码（自动/显式两种模式）
  layout.py           单页四面板几何布局
  svg.py              可编辑分层 SVG 渲染
  svg_edit.py         来源保留的块级编辑
  export.py           PDF/PNG 导出（libreoffice → matplotlib → stdlib PDF → Pillow PNG）
  check.py            16 项门控
  result.py           结果汇总 + 契约映射
  _common.py          确定性 IO / 文本度量 / 颜色工具
  selfcheck.py        提交前资源与语法自检
  bench_baseline.py   同渲染器 A/B 对照实验（baseline vs 本 Skill），产出 benchmark.json
examples/
  input/case-01..03   输入示例（含材料/数据表）
  output/case-01..03  运行产物示例（含 base64 预览）
```

## 输入要点

- 一个案例目录 = 一个 `case.json` + 材料文件（+ 可选数据表）。
- 材料支持 md/txt/csv/json，或 `case.json` 内联 `material_text` / `source_text`。
- `panels` 显式给四面板要点；不给则自动按线索词 + 数值抽取。
- `data` / `data_rows` 提供数值表；正文数值声明也会编码成数据条。
- `edits` 可选，支持 retitle / relabel_node / set_polarity / move_node / set_edge_condition / delete_edge。

## 输出要点

- `figure.svg`（可编辑源）、`figure.pdf` + `figure.png`（真实导出）、`result.json`（状态 + 契约）。
- `panels.json` / `sources.json` / `change_log.json` / `export_report.json` / `check.json` 提供溯源与核验。
- 示例输出里的 `.b64.txt` 是运行时二进制的 base64 预览（Skill 资源仅接受 UTF-8 文本）；`result.json#packaging` 记录了编码方式、sha256 与未随包发布的中间产物清单，`artifacts` 只列真实存在的文件。
- 无 matplotlib 时 PNG 由 Pillow 按 layout 真实光栅化，不跳过预览；`export_report.json` 记录从 PNG 头读回的实际像素与有效 DPI。

## 增益对照（`examples/output/benchmark.json`）

`scripts/bench_baseline.py` 用**同一套 layout/SVG/export/check 代码**跑两臂，只换抽取方法，所以差异归因干净：

```bash
python scripts/bench_baseline.py --all --out examples/output/benchmark.json
```

- baseline = 不加载 Skill 的通用做法：材料按词数均分四段当四面板，不接地、不编码数据、无箭头、无编辑。
- 实测 3 案例：门控 pass 33 → 42；要点接地率 0.0 → 1.0；数据编码条 0 → 15；可编辑文本节点 10 → 22–37。

## 失败清单（真实运行中踩到并已修）

| 现象 | 根因 | 处置 |
|---|---|---|
| `ingest: no case.json` | 输入目录缺入口 | 中止但写 `result.json`（`status=failed` + 原因） |
| 要点开头被截成碎片（"asked whether ..." 无主语） | 清洗时剥掉了句首连接词 | 保留完整句，只规整空白；wrap_lines 分行 |
| matplotlib 文本横跨多个面板 | `wrap=True` 不遵守盒子宽度 | 用 layout 预算好的 `lines` 逐行绘制 |
| 正文数值抽不到（中文"转化率为42 percent"） | 正则只认英文动词 + by 结构 | 增补中文"为/达到/仅为 + 数值 + 单位"模式 |
| 数据条长度与数值不符 | 各列用各自 max 归一化，检查用全局 max | 所有条统一按全局最大值归一化，G7 自洽校验 |
| 数据条单位缺失 | 单位只从单元格后缀提取 | 列名含 percent/fold/mm... 时推断单位 |
| 契约字段未映射（panels/figure_spec 等） | 结构文件在 check 之后才落盘 | check 前发布 panels.json/layout.json；G16 识别字段到文件映射 |
| retitle 编辑被拒 | 编辑用 `text`，标题 class 名不匹配 | 兼容 `value` 字段与 `ga-title` class |
| 评测读不到结果 | 异常路径无 `result.json` | run.py 失败路径必落可解析结果 |
| 字体缺失中文变方框 | 未探测系统 CJK 字体 | 按平台字体回退，报告如实记录字族 |
| 包内文件数超 50 | 示例产物 + 结构文件过多 | 内联数据到 case.json，精简示例为必需产物，selfcheck 卡门 |
| 评测侧 JudgeUnavailable / RuntimeError | 平台侧评审/评测故障，与包无关 | 重提验证，本地 JSON/SVG/自检全通过 |
| 示例 `result.json` 声明了 11 个产物，实际只随包 9 个 | 为压 50 文件上限删了 `figure.pdf/png`、`layout/panels/edit_report`，声明未同步 | 打包环节重写 `artifacts` 为真实随包文件，新增 `packaging` 说明 base64 与未收录中间件 |
| 无 matplotlib 时 PNG 缺失 → G11 warn、status 降级 partial | 原来只有 matplotlib/cairosvg 两条 PNG 路径 | 新增 Pillow 按 layout 光栅化的 PNG 兜底；G11 改判"签名 + 纵横比匹配画布 + 宽度≥900px" |
| G11 用"像素宽度必须等于请求 DPI"判定，低 DPI 真实预览被误判 | 判据绑死请求值而非实际有效性 | 从 PNG 头读回实际宽高与有效 DPI，报告记录 `requested_dpi` / `dpi` / `width` / `height` |
| 数值写成 `38percent`、`2.4fold` | 三处渲染各自拼接 unit | 统一 `fmt_unit()`：`38%` / `2.4-fold` / `120 nm` |

## 复用与扩展

- 换题材：改 `panels.py` 的 `ROLE_LABEL` / 线索词，或直接在 `case.json` 用 `panels` 显式给要点。
- 换配色：改 `layout.py` 的 `PANEL_COLORS`（对比度需 ≥4.5:1，G13 会校验）。
- 加图型：在 `layout.py` / `svg.py` / `export.py` 增加 node 类型的绘制分支。
- 换导出 DPI：`case.json` 的 `export.png_dpi`。
