# 学术 PPT 生成与编辑 · 模板继承与旧稿改写

把研究材料变成**可编辑、证据可追溯、模板合规**的学术汇报。核心不是"生成一页漂亮的图"，
而是两件在真实科研流程里最容易出事的事：**沿用已有模板**，和**只改该改的那一页**。

## 快速开始

```bash
python scripts/run.py all --input examples/input/case-01 --work /tmp/w --out /tmp/o
cat /tmp/o/result.json
```

## 三种模式（自动判定）

| 模式 | 触发条件 | 做法 |
|---|---|---|
| `apply_template` | case.json 声明 `template_file`，或目录里有 `.pptx` | 克隆模板包，母版/版式/主题**字节级保留**，只追加引用真实 layout 的新页 |
| `adapt_deck` | 显式声明 `start_deck` | 只在指定页改指定文字，其余部件不动，输出**逐页 before/after diff** |
| `build` | 都没有 | 用内置母版从零成稿（保底） |

## 目录结构

```
SKILL.md              触发条件、调用、输入输出、门控、异常处理
README.md             本文件
SUBMISSION.md         好任务 / 好作品 / 好效果
BUILD_REPORT.md       真实运行数字与验证记录
GITHUB_URL.txt        公开作品链接
scripts/
  run.py              入口：阶段串联 + 失败兜底
  ingest.py           输入归一化；识别真实 .pptx 模板 / 起始 deck（支持 base64 随包）
  template.py         ★ 模板解析、模板克隆、页级改写与 diff
  extract.py          主线抽取 + 字符区间溯源
  deck.py             页级主张 / 要点 / 备注 / 图表引用 / 页数约束
  ooxml.py            纯标准库 OOXML 写入器（母版 + 5 版式 + notes）
  sources.py          页级证据映射
  edit.py             生成稿的来源保留编辑
  export.py           PDF/PNG 渲染（libreoffice → matplotlib → stdlib PDF → Pillow）
  check.py            20 项门控
  result.py           结果汇总 + 契约映射 + 模板与 diff 记录
  _common.py          确定性 IO / 文本度量 / 单位格式化
examples/
  input/case-01..03   三个案例（含真实模板与起始 deck）
  output/case-01..03  实跑产物（二进制以 .b64.txt 随附）
```

## 输入要点

- 模板与起始 deck 既可以是真 `.pptx`，也可以是随包的 `<name>.pptx.b64.txt`（`ingest` 自动解码）。
- `edits` 支持三种页级操作：`retitle`、`append_bullet`、`replace`。
- `slides` 显式页结构优先级最高，会跳过自动抽取（用于材料不规范时人工兜底）。

## 输出要点

- `presentation.pptx` / `presentation_edited.pptx`：可编辑源文件。
- `sources.json`：每页要点 → 材料字符区间 / 数据单元格 → 可独立复核。
- `change_log.json` / `result.json#page_diff`：改了哪页、before 是什么、after 是什么。
- `export_report.json`：后端、字体、PDF/PNG 字节与 SHA-256、**从 PNG 头读回的实际像素**。
- 示例包的二进制以 `.b64.txt` 形式发布；`result.json#packaging` 说明编码、sha256 与运行时对应关系。

## 与其他方案的区别

| 常见做法 | 风险 | 本 Skill 的做法 |
|---|---|---|
| 直接生成新 pptx | 模板字体/配色/页脚被覆盖 | 克隆模板包，母版/版式/主题字节级保留（G17 校验） |
| 整页重排来"改一句话" | 顺手改坏母版与后续页 | 只替换 `<a:t>` 文本 / 追加段落，其余部件 SHA 不变（G20 校验） |
| 只给最终截图 | 说不清哪页来自哪段材料 | 页级 `sources.json` + 逐页 diff + 可复跑日志 |
| 预览用占位图 | 导出后才发现溢出/裁切 | 真实渲染 PDF + 从字节读回像素的 PNG |

## 失败清单（真实踩到并已修）

| 现象 | 根因 | 处置 |
|---|---|---|
| 克隆后 python-pptx 打不开 | slide→layout 关系写成 `slideLayoutN.xml` | 改为 `../slideLayouts/slideLayoutN.xml` |
| 模板里所有页面都变成 Title Slide | 按索引猜版式 | 改为按版式**名称**匹配 + 占位符数量兜底 |
| 成品里残留 `{{TITLE}}` 占位页 | 模板自带示例页未清理 | 默认丢弃模板自带页，`keep_template_slides` 可保留 |
| `append_bullet` 不生效 | 只替换等长 run，无法新增段落 | 克隆末段 `<p:pr>` 真正追加 `<a:p>` |
| 模板被误判为起始 deck | 两者都自动发现同一文件 | 起始 deck 必须显式声明才进 adapt 模式 |
| `zipfile` UnboundLocalError | 函数内局部 import 遮蔽模块名 | 改用 `zipfile as _zf17` |
| 副标题出现 "Lab Seminar · for lab seminar" | venue 与 audience 同义重复 | 去重后只显示一次 |
| 标题页大标题被截断 | 固定截断 42 字符 | 改用按宽度换行，最多两行 |
| 论文正文被 base64 淹没（source 21251 字符） | 模板的 `.pptx.b64.txt` 被当成正文材料读入 | `_is_b64_presentation()` 排除；source 降到 1682 字符 |
| 无 pdftotext/pypdf/fitz 时 PDF 材料读不出 | 只依赖外部工具 | 增加纯标准库 PDF 文本层抽取（FlateDecode + Tj/TJ），实测 2149 字符 |

## 复用与扩展

- 换模板：把任意 `.pptx` 放到 case 目录并声明 `template_file`，无需改代码。
- 换题材：`extract.py` 的线索词表按语言/领域扩充；`deck.py` 控制页序与取舍。
- 加图表：`deck.py` 产出 `figure_refs`，`sources.py` 记录图注来源，`export.py` 负责渲染。
