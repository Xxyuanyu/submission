# 构建与自检报告

## 交付内容

论文转学术 PPT Skill：把材料归一化为证据骨架 → 组织页级主线 → 生成带证据映射与讲稿备注的可编辑 pptx → 渲染预览 → 16 项门控。

## 本地实跑（Python 3.13，纯标准库核心）

命令：`python scripts/run.py all --input <case> --work <work> --out <out>`

| 案例 | 输入类型 | 页数 | 门控(pass/warn/fail) | 状态 | 渲染后端 | PDF(B) | PNG(B) |
|---|---|---|---|---|---|---|---|
| case-01 | 英文论文 md + retitle 编辑 | 7 | 16/0/0 | complete | stdlib + Pillow | 5612 | 26127 |
| case-02 | 论文 md + results.csv | 7 | 16/0/0 | complete | stdlib + Pillow | 5610 | 25315 |
| case-03 | 中文材料 + 显式 slides spec | 5 | 16/0/0 | complete | stdlib + Pillow | 3592 | 6550 |

- 确定性：三例 pptx 双跑 SHA-256 一致（`determinism.stable = true`）。
- 可编辑性：python-pptx 读回，版式名 / 文本 / 每页 notes 全部正确。
- 来源保留编辑：编辑版与原版对比，母版/版式/notes/关系部件字节一致，文本 `<a:t>` 仍存在。

## 门控定义

G01 pptx 有效 · G02 核心部件 · G03 母版+版式 · G04 文本可编辑 · G05 讲稿备注 · G06 页级主张 · G07 证据映射 · G08 四要素覆盖 · G09 页数约束 · G10 预览 PDF · G11 预览 PNG · G12 来源保留编辑 · G13 接地区间 · G14 单位保留 · G15 幂等 · G16 契约映射。

## 资源自检

- 文件数：48（≤50）。
- 总大小：约 557 KiB（≤2MB）。
- 单文件最大：约 40 KB（pptx base64，≤500KB）。
- 无 symlink；全部 UTF-8 文本（二进制 pptx/pdf/png 以 base64 `.txt` 交付）。

## 已修复的真实问题

1. OOXML content type 错误 → `presentationml.presentation.main+xml`。
2. `<p:ph>` 位置错误导致占位符/notes 无法识别 → 移入 `<p:nvPr>`。
3. 结论句（"these results suggest"）被判为结果 → 结论强信号优先。
4. 实验操作句（"we synthesised / were measured by"）被判为结果 → 方法主动动词优先。
5. 显式 spec 角色为 content 导致覆盖门控失败 → 从页标题推断角色。
6. 无 LibreOffice/matplotlib 时无法渲染 → 纯标准库多页 PDF 后端。
7. PNG 二进制不合提交约束 → base64 文本化。
8. 讲稿备注 placeholder 不被 python-pptx 识别 → 修正 notes slide 结构。
9. 编辑破坏结构 → 仅改 slide 文本，重写 zip 保持其余部件字节不变。
10. 任何异常路径读不到结果 → `run.py` 无论成功失败都写可解析 `result.json`。
