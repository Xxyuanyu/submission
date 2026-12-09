# Bohr 产品周赛 · 科研绘图类作品集

本仓库存放三个参加 Bohr 产品周赛（郑大分站赛）的 Skill 作品。每个作品都是可独立加载、真实运行的 Agent Skill，核心逻辑以 Python 标准库实现，matplotlib 作为可选增强。示例输出为脚本真实运行产物，非平台正式案例答案。

## 作品目录

| 目录 | 赛题 | 题面链接 | 核心能力 |
|---|---|---|---|
| `submission-chart/` | 科研数据图表生成与编辑（`challenge-1bd90d8a`） | https://play.bohrium.com/challenge/challenge-1bd90d8a/guide | 数据表→图元映射、图元↔源单元格双向索引、标注校验、保留来源编辑、真实 PDF/PNG 导出 |
| `submission-diagram/` | 科研示意图生成与编辑（`challenge-98e5a474`） | https://play.bohrium.com/challenge/challenge-98e5a474/guide | 实体关系抽取、分层布局、可编辑 SVG、原地保留来源编辑、真实 PDF/PNG 导出 |
| `submission-pathway/` | 生物机制图与通路图（`challenge-83d4f050`） | https://play.bohrium.com/challenge/challenge-83d4f050/guide | 生物实体命名规范、调控语义→箭头样式、区室泳道布局、反馈环、图例编码一致性、可编辑 SVG、真实 PDF/PNG 导出 |

## 快速开始

每个作品目录内含 `SKILL.md`（调用步骤、依赖、异常处理、最小示例）、`README.md`（导览）、`BUILD_REPORT.md`（真实运行数字）、`scripts/` 与 `examples/`。

```bash
# 数据图表 Skill
cd submission-chart
python scripts/run.py all --input examples/input/case-01 --work /tmp/chart-work --out /tmp/chart-out

# 示意图 Skill
cd ../submission-diagram
python scripts/run.py all --input examples/input/case-01 --work /tmp/diag-work --out /tmp/diag-out

# 生物通路图 Skill
cd ../submission-pathway
python scripts/run.py all --input examples/input/case-01 --work /tmp/pw-work --out /tmp/pw-out
```

提交前自检：

```bash
python scripts/selfcheck.py --skill .
```

## 说明

- 仅提交 Skill 及必要资源；平台提供正式案例与对照。
- 目录中不含二进制资源：PDF/PNG 为运行时产物，其真实性由 `export_report.json` 的 SHA-256、字节数、DPI 与字体嵌入状态证明。
- 三案实测均为零 fail，双跑幂等验证通过；详见各作品 `BUILD_REPORT.md`。
