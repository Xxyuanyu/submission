# Scientific Diagram Editor — 交付说明

把材料中的实体/关系整理成**可编辑学术关系示意图**，输出带溯源的可编辑 SVG、矢量 PDF 和真实渲染 PNG，支持在源 SVG 上做保留溯源的原地编辑。

## 目录

```
SKILL.md                 调用步骤、依赖、异常处理、最小示例
README.md                本文件
BUILD_REPORT.md          真实运行数字与门控证据
scripts/                 确定性管线（纯标准库核心 + 可选 matplotlib）
  _common.py ingest.py extract.py layout.py svg.py svg_edit.py
  export.py check.py result.py run.py
examples/input/case-01/  自动抽取（英文，19 节点/14 关系）
examples/input/case-02/  显式图规范 + 原地编辑（14 节点/12 关系）
examples/input/case-03/  自动抽取（中文，18 节点/9 关系）
examples/output/case-*/  三案真实产物（SVG/JSON + PDF/PNG 的 base64 文本预览）
```

## 一条命令复现

```bash
python scripts/run.py all --input examples/input/case-02 \
  --work /tmp/w --out /tmp/o
```

## 三个设计取舍

1. **结构优先于美观**：层级来自关系图最长路径，不是阅读顺序；包含关系画成 contain，不与并列混用；抑制用 tee bar、激活用 arrow，G6 门控校验图元与极性一致。
2. **可编辑是被验证的**：G2 断言 `<text>` 数量且无路径化文字；G3 断言每个图元带 `data-*` 溯源；原地编辑只改目标块，G10 校验块外字节不变、溯源属性不丢。
3. **不编造**：标签必须是原文连续子串（G4），缺口进 `uncertainty`；降级（无 matplotlib、无中文字体、无编辑请求）都如实写进报告，不伪装成通过。

## 实测结果（详见 BUILD_REPORT.md）

| 案例 | 模式 | 节点/关系 | 门控 | result.status |
|---|---|---|---|---|
| case-01 | auto | 19 / 14 | 11 pass / 1 warn / 0 fail | partial（无编辑请求） |
| case-02 | spec + edit | 14 / 12 | 12 pass / 0 warn / 0 fail | complete |
| case-03 | auto（中文） | 18 / 9 | 11 pass / 1 warn / 0 fail | partial（无编辑请求） |

三案均为本包脚本实跑产物；示例材料是自建的合成段落，不是平台正式案例。
