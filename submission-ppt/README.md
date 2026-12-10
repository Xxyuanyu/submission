# 论文转学术 PPT Skill — 使用说明

## 目录结构

```
SKILL.md                 平台加载入口（触发条件、输入输出、方法、门控）
README.md                本文件
SUBMISSION.md            好任务 / 好作品 / 好效果
BUILD_REPORT.md          本地实跑记录与失败修复清单
GITHUB_URL.txt           公开作品链接
scripts/
  run.py                 管线串联 + 失败兜底
  _common.py             文本度量 / 颜色 / IO / 句子切分
  ingest.py              输入归一化（PDF/md/csv/json/内联）
  extract.py             证据骨架抽取（角色分类 + 接地）
  deck.py                页结构编排（主线/证据/备注/页数约束）
  ooxml.py               纯标准库 OOXML pptx 生成（母版/版式/文本/备注）
  sources.py             页级证据映射
  edit.py                源级保留编辑 + 校验
  export.py              预览 PDF/PNG 渲染（LO/matplotlib/stdlib 三后端）
  check.py               16 项门控
  result.py              结构化结果 + 契约映射
examples/
  input/case-01..03/     输入示例（英文论文 / 数据表 / 中文显式 spec）
  output/case-01..03/    产物示例（pptx/pdf/png 以 base64 文本保存）
```

## 快速开始

```bash
python scripts/run.py all --input examples/input/case-01 --work /tmp/work --out /tmp/out
python -c "import json; print(json.load(open('/tmp/out/result.json'))['status'])"
```

产出后：`presentation.pptx` 可用 PowerPoint/WPS/LibreOffice 打开编辑，`deck.pdf` / `deck-preview.png` 可肉眼检查，`sources.json` 可逐页核对证据。

## 输入要点

- 材料路径在 `case.json` 里声明（`material`/`materials`/`paper`），也可放在案例目录自动拾取。
- 论文 PDF 直接给路径即可，Skill 会尽力抽取文本层。
- 汇报约束：`audience` / `time_minutes` / `max_slides` / `venue` / `title`。
- 需要精确控制页面时，用 `slides`（或 `slides.json`）给出显式页声明；仍会生成证据映射。
- 需要演示可编辑性时，用 `edits`（`retitle` / `replace`）给出编辑。

## 输出要点

- **可编辑源文件**：`presentation.pptx` —— 真 OOXML，5 种版式，文字为 `<a:t>`，每页带 notes。
- **证据映射**：`sources.json` —— 每页 → 字符区间 / 数据表单元格 / 图号。
- **渲染与版本**：`deck.pdf` / `deck-preview.png` / `export_report.json` / `change_log.json`。
- **结果**：`result.json`（含 `case_id`、状态、契约字段映射、不确定性）。

## 设计取舍

- **零依赖生成 pptx**：评测环境不保证有 python-pptx，故直接手写 OOXML；这样母版/版式/文本/备注都真实存在，且可编辑。python-pptx 只用于本地读回验证，不是运行依赖。
- **讲稿与页面分离**：备注不重复页面文字，而是讲过渡/强调/条件。
- **诚实渲染**：渲染后端（LibreOffice / matplotlib / stdlib）写入 `export_report.json`，字体是否嵌入如实记录。

## 失败清单（已修复的真实问题）

1. 结论句被误判为结果 → 结论强信号优先分类。
2. 实验操作句被误判为结果 → 方法主动动词优先分类。
3. 显式 `slides` spec 的覆盖率门控误降级 → 从页标题推断角色。
4. pptx `<p:ph>` 放错位置导致占位符/备注无法识别 → 移入 `<p:nvPr>`。
5. `[Content_Types].xml` 的 presentation content type 错误 → 修正为 `presentationml.presentation.main+xml`。
6. 无 LibreOffice/matplotlib 时无法渲染 → 增加纯标准库多页 PDF 后端。
7. PNG 是二进制不合提交包约束 → base64 文本化。
8. 编辑破坏结构 → 只改 slide 文本，保持 layout/notes/关系部件不变。
