"""Apparatus & technical-route ontology.

This module is the single auditable source of truth for this skill:

  * ENTITY_TYPES  - drawn classes and their visual encoding
  * ZONES         - ordered work zones / technical-route stages
  * RELATION_TYPES- verbs -> (glyph, polarity, effect, direction, note)
  * SURFACE       - English and Chinese surface forms for deterministic parsing
  * STEP_MARKERS  - numbered-step / stage markers recognised in prose

It declares *how a given input token is rendered*; it never asserts that a
token exists in a case. Grounding is decided by extract.py against the real
source text.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------- entity types
# name -> (fill, stroke, shape, italic, note)
# shape: rect | round | ellipse | hexagon | band
ENTITY_TYPES = {
    "component":  ("#E3F2FD", "#1565C0", "rect",    False, "apparatus component"),
    "vessel":     ("#E0F7FA", "#00838F", "round",   False, "tank / reactor / vessel"),
    "pump":       ("#DCE9F7", "#0D47A1", "ellipse", False, "pump / drive unit"),
    "valve":      ("#ECEFF1", "#546E7A", "rect",    False, "valve / switching element"),
    "heater":     ("#FFF3E0", "#EF6C00", "hexagon", False, "heater / thermal unit"),
    "cooler":     ("#E0F7FA", "#00838F", "hexagon", False, "cooler / condenser"),
    "separator":  ("#F3E5F5", "#6A1B9A", "hexagon", False, "separation / purification unit"),
    "detector":   ("#FCE4EC", "#AD1457", "ellipse", False, "sensor / detector / analyser"),
    "material":   ("#F1F8E9", "#558B2F", "ellipse", False, "input material / reagent / sample"),
    "product":    ("#E8F5E9", "#2E7D32", "round",   False, "declared product / output"),
    "waste":      ("#F5F5F5", "#616161", "rect",    False, "waste / by-product outlet"),
    "energy":     ("#FFF8E1", "#F9A825", "ellipse", False, "energy / heat / pressure"),
    "signal":     ("#EDE7F6", "#5E35B1", "ellipse", False, "control signal / information"),
    "step":       ("#E7EFFB", "#1D5FA8", "round",   False, "numbered operation step"),
    "stage":      ("#FAFAFA", "#9E9E9E", "band",    False, "technical-route stage"),
    "entity":     ("#F2F4F7", "#5A6672", "round",   False, "unclassified entity"),
}

# ------------------------------------------------------------------ work zones
# order follows the physical/route progression, never reading order.
ZONES = {
    "feed":        {"order": 0, "label": "Feed / source",      "fill": "#F4F9F4"},
    "preparation": {"order": 1, "label": "Preparation",        "fill": "#F2F7FD"},
    "reaction":    {"order": 2, "label": "Reaction / process", "fill": "#FDF6EC"},
    "separation":  {"order": 3, "label": "Separation",         "fill": "#F8F2FB"},
    "detection":   {"order": 4, "label": "Detection / analysis", "fill": "#FDECF2"},
    "collection":  {"order": 5, "label": "Collection / outlet","fill": "#F5F7F5"},
    "control":     {"order": 6, "label": "Control & monitoring","fill": "#F7F6FB"},
}
ZONE_ALIASES = {
    "source": "feed", "input": "feed", "原料": "feed", "进料": "feed",
    "供料": "feed", "样品入口": "feed", "feedstock": "feed",
    "prep": "preparation", "预处理": "preparation", "配制": "preparation",
    "前处理": "preparation", "预处理单元": "preparation",
    "process": "reaction", "reaction unit": "reaction", "反应": "reaction",
    "反应单元": "reaction", "处理": "reaction", "合成": "reaction",
    "purification": "separation", "分离": "separation", "纯化": "separation",
    "过滤": "separation", "separation unit": "separation",
    "analysis": "detection", "检测": "detection", "分析": "detection",
    "表征": "detection", "measurement": "detection",
    "product": "collection", "output": "collection", "收集": "collection",
    "产品": "collection", "废料": "collection", "出口": "collection",
    "waste": "collection", "outlet": "collection",
    "monitoring": "control", "控制": "control", "监测": "control",
    "control system": "control", "控制系统": "control",
}

# ------------------------------------------------------------------- relations
# canonical -> (glyph, polarity, effect, direction, note)
# glyph: arrow | line | dashed | tee | contain | loop
# effect: material_flow | connection | energy | signal | sequence |
#         dependency | containment | recycling | stop
RELATION_TYPES = {
    "flows_to":        ("arrow",   "neutral",  "material_flow", "forward",       "material/sample flows onward"),
    "feeds":           ("arrow",   "neutral",  "material_flow", "forward",       "feeds the next unit"),
    "transfers_to":    ("arrow",   "neutral",  "material_flow", "forward",       "transfers material"),
    "pumped_into":     ("arrow",   "neutral",  "material_flow", "forward",       "pumped into a unit"),
    "enters":          ("arrow",   "neutral",  "material_flow", "forward",       "enters a unit"),
    "produces":        ("arrow",   "neutral",  "material_flow", "forward",       "produces an output"),
    "yields":          ("arrow",   "neutral",  "material_flow", "forward",       "yields an output"),
    "generates":       ("arrow",   "neutral",  "material_flow", "forward",       "generates an output"),
    "separates_into":  ("arrow",   "neutral",  "material_flow", "forward",       "splits into fractions"),
    "drains_to":       ("arrow",   "neutral",  "material_flow", "forward",       "drains to an outlet"),
    "recycles_to":     ("loop",    "neutral",  "recycling",     "backward",      "return / recycle stream"),
    "returns_to":      ("loop",    "neutral",  "recycling",     "backward",      "return line"),
    "connects_to":     ("line",    "neutral",  "connection",    "bidirectional", "physical connection, no flow direction asserted"),
    "coupled_to":      ("line",    "neutral",  "connection",    "bidirectional", "coupled / linked units"),
    "heats":           ("dashed",  "neutral",  "energy",        "forward",       "thermal input"),
    "cools":           ("dashed",  "neutral",  "energy",        "forward",       "cooling input"),
    "pressurizes":     ("dashed",  "neutral",  "energy",        "forward",       "pressure input"),
    "controls":        ("dashed",  "neutral",  "signal",        "forward",       "control signal"),
    "monitors":        ("dashed",  "neutral",  "signal",        "forward",       "measurement / monitoring"),
    "measures":        ("dashed",  "neutral",  "signal",        "forward",       "measured by"),
    "depends_on":      ("dashed",  "neutral",  "dependency",    "forward",       "stage dependency"),
    "step_next":       ("arrow",   "neutral",  "sequence",      "forward",       "next numbered step"),
    "parallel_with":   ("line",    "neutral",  "sequence",      "none",          "parallel branch"),
    "part_of":         ("contain", "neutral",  "containment",   "forward",       "subunit of"),
    "contains":        ("contain", "neutral",  "containment",   "forward",       "contains / houses"),
    "blocks":          ("tee",     "negative", "stop",          "forward",       "blocks / stops flow"),
    "stops":           ("tee",     "negative", "stop",          "forward",       "stops flow"),
}

# Surface forms -> canonical predicate. The auto extractor matches these as
# whole tokens/phrases, so a generic "in" will never create a fake connection.
SURFACE = {
    "flows_to":        ["flows to", "flow to", "flow into", "flows into",
                        "flows through", "passed to", "sent to", "流向", "流入",
                        "进入", "输送到", "送至", "流经"],
    "feeds":           ["feeds", "feed into", "feed to", "供料给", "供给", "进料至"],
    "transfers_to":    ["transfers to", "transferred to", "transfer to", "转移到", "转运至"],
    "pumped_into":     ["pumped into", "pumped to", "pump into", "泵入", "泵送至"],
    "enters":          ["enters", "enter", "entering", "进入"],
    "produces":        ["produces", "produce", "produced", "generates", "产生", "生成"],
    "yields":          ["yields", "yield", "yielded", "产出", "得到"],
    "generates":       ["generates", "generate", "generated", "生成"],
    "separates_into":  ["separates into", "separated into", "split into", "分离为", "分成"],
    "drains_to":       ["drains to", "drained to", "排出至", "排放到"],
    "recycles_to":     ["recycles to", "recycled to", "returns to", "returned to",
                        "回流至", "返回到", "循环至", "回用至"],
    "returns_to":      ["returns to", "returned to", "回到", "返回"],
    "connects_to":     ["connects to", "connected to", "connected with", "is connected to",
                        "fitted to", "mounted on", "attached to", "joined to",
                        "linked to", "linked with", "连接到", "相连", "连接至"],
    "coupled_to":      ["coupled to", "coupled with", "耦合到", "联接"],
    "heats":           ["heats", "heat", "heated by", "heated to", "加热", "加热至"],
    "cools":           ["cools", "cool", "cooled by", "冷却", "冷凝至"],
    "pressurizes":     ["pressurizes", "pressurised by", "pressurized by", "加压至", "增压"],
    "controls":        ["controls", "controlled by", "regulates", "控制", "调控"],
    "monitors":        ["monitors", "monitored by", "监测", "监控"],
    "measures":        ["measured by", "measures", "quantified by", "测定", "测量"],
    "depends_on":      ["depends on", "dependent on", "requires completion of",
                        "依赖于", "取决于", "依赖"],
    "step_next":       ["then", "next", "followed by", "subsequently", "然后", "接着", "随后", "下一步"],
    "parallel_with":   ["in parallel with", "parallel to", "simultaneously with",
                        "并行", "同步"],
    "part_of":         ["part of", "subunit of", "belongs to", "属于", "组成部分"],
    "contains":        ["contains", "housing", "houses", "equipped with",
                        "fitted with", "mounted with", "provided with",
                        "包含", "装有", "配有", "配备"],
    "blocks":          ["blocks", "blocked by", "stops", "阻断", "阻止"],
    "stops":           ["stops", "stopped by", "停止"],
}

# Numbered step / stage markers, exactly as they appear in a source paragraph.
STEP_MARKERS = [
    r"^步骤\s*(\d+)\s*[：:.)、]",
    r"^第\s*(\d+)\s*步\s*[：:.)、]?",
    r"^\(?(\d{1,2})[\).、]\s+",
    r"^Stage\s*(\d+)\s*[：:.)-]",
    r"^Phase\s*(\d+)\s*[：:.)-]",
    r"^Step\s*(\d+)\s*[：:.)-]",
    r"^阶段\s*([一二三四五六七八九十\d]+)\s*[：:.)、]",
]
STEP_MARKER_RE = [re.compile(p, re.I) for p in STEP_MARKERS]

# Evidence strength is deliberately conservative: only a verbatim quote from
# the source may be called `direct`; everything else is inferred or uncertain.
EVIDENCE_STRENGTH = ["direct", "indirect", "inferred", "uncertain"]
EVIDENCE_ORDER = {k: i for i, k in enumerate(EVIDENCE_STRENGTH)}


def entity_type(label: str, declared: str = "") -> str:
    """Classify a label into a drawn class; a declaration always wins."""
    if declared:
        key = str(declared).strip().lower().replace(" ", "_").replace("-", "_")
        if key in ENTITY_TYPES:
            return key
        alias = {
            "units": "component", "apparatus": "component", "device": "component",
            "instrument": "component", "columns": "separator", "chromatography": "separator",
            "sensors": "detector", "analyser": "detector", "analyzer": "detector",
            "reagents": "material", "samples": "material", "feed": "material",
            "pumps": "pump", "valves": "valve", "container": "vessel",
            "operations": "step", "operations_step": "step", "stage": "stage",
        }
        if key in alias:
            return alias[key]
    low = str(label).lower()
    rules = [
        ("pump", ("pump", "泵")),
        ("valve", ("valve", "阀门", "三通")),
        ("heater", ("heater", "heating", "加热", "控温")),
        ("cooler", ("cooler", "condenser", "冷凝", "冷却")),
        ("separator", ("separator", "chromatograph", "column", "filter", "分离", "纯化", "过滤", "色谱", "层析")),
        ("detector", ("detector", "sensor", "spectrometer", "electrode", "检测", "监测", "传感", "光谱", "电极")),
        ("vessel", ("reactor", "vessel", "tank", "flask", "container", "反应釜", "反应器", "罐", "烧杯")),
        ("waste", ("waste", "by-product", "residue", "废液", "废料", "废气", "残渣")),
        ("product", ("product", "final product", "产物", "成品", "目标产物")),
        ("material", ("sample", "reagent", "solution", "buffer", "feedstock",
                      "样品", "试剂", "溶液", "缓冲液", "原料", "物料", "溶剂")),
        ("energy", ("heat", "pressure", "power", "热量", "压力", "电源")),
        ("signal", ("signal", "feedback", "data", "信号", "反馈", "数据")),
        ("step", ("step", "步骤", "操作")),
        ("stage", ("stage", "phase", "阶段", "里程碑", "milestone")),
    ]
    for typ, keys in rules:
        if any(k in low for k in keys):
            return typ
    return "entity" if len(str(label).split()) > 1 else "component"


def zone_of(value: str) -> str | None:
    """Map a declared zone / stage string to a canonical work-zone key."""
    if not value:
        return None
    key = str(value).strip().lower().replace(" ", "_").replace("-", "_")
    if key in ZONES:
        return key
    plain = key.replace("_", " ")
    if plain in ZONES:
        return plain
    if key in ZONE_ALIASES:
        return ZONE_ALIASES[key]
    if plain in ZONE_ALIASES:
        return ZONE_ALIASES[plain]
    # "stage 2" style declarations map to the first five ordered zones.
    m = re.search(r"(?:stage|阶段|phase)\s*(\d+)", plain)
    if m:
        n = int(m.group(1))
        ordered = sorted(ZONES, key=lambda k: ZONES[k]["order"])
        return ordered[min(max(n - 1, 0), len(ordered) - 1)]
    return None


def canonical_predicate(pred: str) -> str | None:
    """Resolve a declared or surface predicate to a canonical relation type."""
    if not pred:
        return None
    key = str(pred).strip().lower().replace(" ", "_").replace("-", "_")
    if key in RELATION_TYPES:
        return key
    for canon, forms in SURFACE.items():
        for f in forms:
            fk = f.lower().replace(" ", "_").replace("-", "_").replace("…", "")
            if key == fk or key == canon:
                return canon
    for canon in sorted(RELATION_TYPES, key=len, reverse=True):
        if key and (key in canon or canon in key):
            return canon
    return None


def relation_attrs(pred: str) -> dict:
    glyph, polarity, effect, direction, note = RELATION_TYPES[pred]
    return {"glyph": glyph, "polarity": polarity, "effect": effect,
            "direction": direction, "note": note}


def step_value(text: str) -> int | None:
    """Return the number of a marker-prefixed step line, if present."""
    s = str(text or "").strip()
    for rx in STEP_MARKER_RE:
        m = rx.match(s)
        if not m:
            continue
        raw = m.group(1)
        digits = re.findall(r"\d+", raw)
        if digits:
            return int(digits[0])
        cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
        return cn.get(raw)
    return None


def strip_marker(text: str) -> str:
    s = str(text or "").strip()
    for rx in STEP_MARKER_RE:
        m = rx.match(s)
        if m:
            return s[m.end():].strip()
    return s
