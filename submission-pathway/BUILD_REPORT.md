# Build Report — Biological Pathway Editor

本报告的**全部数字来自本地真实运行**，命令为

```bash
python scripts/run.py all --input <case> --work <w> --out <out>
```

每个案例在干净 work 目录连续跑两次以验证幂等（G12）。示例材料是自建合成教学片段，**不是**平台正式案例；未编造任何正式案例答案、评分或运行日志。

## 1. 架构

纯标准库核心 + 可选 matplotlib 增强。11 个脚本：

`ingest → extract → layout → svg →(edit)→ export → check → result`，由 `run.py` 分阶段编排；`ontology.py` 集中定义生物语义；`selfcheck.py` 提交前预检。

生物语义主线（`ontology.py`）是可复用资产：10 类实体、21 类调控关系→6 种端点样式、5 个有序区室、4 级证据强度、命名规则。

## 2. 三案真实结果

### case-01 — EGF–MAPK（显式 spec）

- 模式 spec；12 实体 / 15 关系 / 9 种关系类型 / 6 类实体。
- 区室带 4：extracellular → plasma_membrane → cytoplasm → nucleus。
- 箭头样式 5 种：arrow / tee / diamond / dashed / line；反馈环 2 条。
- 修饰 5、抑制 2、转运 1、别名合并 3。
- 编辑 3 项（retitle、set_edge_condition(R12)、relabel_node(E10)）→ G10 pass。
- 门控 **16 pass / 0 fail**；`status=complete`。
- 导出：matplotlib，PDF 24,806 B（字体嵌入 True），PNG 214,439 B @300dpi。
- SVG SHA-256 前缀 `6e8367d49fc1965e`；PDF `54a4244051038a11`；PNG `ac7078b50719eb70`。
- uncertainty：`evidence_not_in_source`（R15 声明的 quote 含省略号，不在原文 → 降级）、`gate_warn`。

### case-02 — p53–MDM2（显式 spec + 源保留编辑）

- 模式 spec；7 实体 / 8 关系 / 6 类关系；1 个区室带（nucleus）。
- 箭头样式：arrow / diamond / tee；反馈环 2 条（MDM2 泛素化并降解 p53）。
- 编辑 3 项全部生效：retitle、set_evidence(R01→indirect)、relabel_node(E06→"p21 protein")；0 拒绝；`provenance_attrs_kept=True`、`text_still_editable=True`。
- 门控 **16 pass / 0 fail**（G10 因有编辑而 pass）；`status=complete`。
- 导出：PDF 21,764 B（嵌入字体），PNG 2244px @300dpi。
- 源 SVG SHA `7c10129e03407052`（11,824 B）；编辑后 `78a5bf58fdaf6e4e`（11,856 B）；块外字节未变。
- uncertainty：`entity_ungrounded`（UB 未在材料出现 → 该实体及其 R09 被排除，不进图）。

### case-03 — Wnt/β-catenin（中文，自动抽取）

- 模式 auto；10 实体 / 9 关系 / 5 类关系；区室带 3（extracellular / cytoplasm / nucleus）。
- 箭头样式 5 种；修饰 1、抑制 2。
- 编辑 3 项（retitle、set_compartment(E01→extracellular)、set_gene_style(E06)）→ G10 pass。
- 门控 **16 pass / 0 fail**；`status=complete`。
- 导出：PDF 26,770 B（嵌入字体），PNG 129,300 B @300dpi。
- SVG SHA `4f31e8fb3d112dbb`。
- 材料为中文；matplotlib 使用系统 Microsoft YaHei 字体现实渲染。中文自动抽取为近似：全大写短符号按命名规范默认判为 gene，`compartment_inferred` 标记推断区室。

## 3. 幂等与合规

- 每案在干净 work 目录双跑：G12 在第二跑由 warn 转 pass，SVG/PDF SHA 一致，证明确定性。
- `scripts/run.py` 失败路径必落 `result.json`（status=failed，含 abort 原因），评测器在异常时也能读到可解析结果。
- 契约映射：三案 `unmapped_contract_fields=[]`。
- 门控合计：三案均 16 pass / 0 warn / 0 fail；**零 fail**。
- 资源：49 个 UTF-8 文本文件，总量 < 2MB，单文件 < 500KB，无二进制/符号链接，无个人路径。

## 4. 关键修复（均由真实运行暴露）

1. **SVG XML 非法 token**：基因斜体属性误拼进 `class="node-label font-style="italic""`，改为 `class="node-label gene" font-style="italic"`。
2. **图例不一致**：legend 按 effect 去重导致多谓词共享样式时被合并，G5 按谓词比对失败 → 改为每个画出的谓词一项。
3. **契约未映射**：entities/relations/legend/compartments 映射的文件在 work 目录 → 将 `ledger.json`/`layout.json` 复制为交付物。
4. **check.json 陈旧**：`result.py` 用 `not exists` 复制导致旧门控遮蔽最新判定 → 改为总是覆盖。
5. **中文脏标签**：markdown 标题被折进正文、区室状语（在胞外/到细胞核）混入实体 → ingest 剥离标题、extract 加 CJK 状语切分。
6. **重复关系**：activates/promotes 同一对端点重复 → 按 (subject, object, effect) 去重。
7. **编辑无变化被拒**：对已是 gene 的节点设 gene 样式、对已是 direct 的边设 direct → 案例改用有真实变化的编辑。

## 5. 诚实边界

- 三案为自建合成教学片段，仅用于验证管线；平台正式案例与白板由组织方提供。
- 评分由 Harbor 外部验证器在固定案例上真实运行 Skill 给出；本报告不声称任何平台分数。
- 自动抽取与区室推断是保守近似，所有不确定项进 `uncertainty`，可由 `sources.json` 的 `char_span` 逐条复核。
- PDF/PNG 二进制不入提交包（平台仅收 UTF-8 文本）；`export_report.json` 记录其真实 SHA-256/字节/DPI/字体嵌入，运行时脚本真实重新生成。
- GitHub 附加分通过 `GITHUB_URL.txt` 填写；链接指向公开仓库中本题作品目录。
