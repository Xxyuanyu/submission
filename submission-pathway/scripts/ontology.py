"""Biological mechanism / pathway ontology.

This module is the single source of truth for the semantic vocabulary the
Skill enforces. It is intentionally explicit and data-only so a reviewer can
audit every mapping:

  * ENTITY_TYPES   - biological entity classes and their visual encoding
  * RELATION_TYPES - regulation verbs -> (arrow style, polarity, effect)
  * COMPARTMENTS   - subcellular compartments and their vertical band order
  * GENE_STYLE     - naming convention rules (gene vs protein, species prefix)
  * ENCODING       - how colour / line width / node size map to data

Nothing here invents scientific facts. It only declares how a *given* input
token is rendered. Whether a token occurs in the source is decided by extract.
"""
from __future__ import annotations

# ---------------------------------------------------------------- entity types
# name -> (fill, stroke, shape, italic, note)
# shape: rect | round | ellipse | hexagon | band
ENTITY_TYPES = {
    "gene":          ("#EDE7F6", "#5E35B1", "round",   True,  "gene: italic label"),
    "protein":       ("#E3F2FD", "#1565C0", "round",   False, "protein: upright label"),
    "complex":       ("#FFF3E0", "#EF6C00", "hexagon", False, "complex / multi-subunit"),
    "receptor":      ("#FCE4EC", "#AD1457", "round",   False, "membrane receptor"),
    "ligand":        ("#F1F8E9", "#558B2F", "ellipse", False, "extracellular ligand"),
    "enzyme":        ("#E0F7FA", "#00838F", "round",   False, "enzyme / kinase"),
    "small_molecule":("#F5F5F5", "#616161", "ellipse", False, "small molecule / drug"),
    "cell_type":     ("#E8F5E9", "#2E7D32", "round",   False, "cell type"),
    "compartment":   ("#FAFAFA", "#9E9E9E", "band",    False, "subcellular compartment"),
    "process":       ("#FFF8E1", "#F9A825", "round",   False, "biological process"),
    "entity":        ("#F2F4F7", "#5A6672", "round",   False, "unclassified entity"),
}

# ---------------------------------------------------------------- compartments
# order is topology: extracellular -> membrane -> cytoplasm -> nucleus -> organelle
COMPARTMENTS = {
    "extracellular":   {"order": 0, "label": "Extracellular", "fill": "#F4F9F4"},
    "plasma_membrane": {"order": 1, "label": "Plasma membrane", "fill": "#FDECEF"},
    "cytoplasm":       {"order": 2, "label": "Cytoplasm", "fill": "#F2F7FD"},
    "nucleus":         {"order": 3, "label": "Nucleus", "fill": "#F6F0FB"},
    "mitochondrion":   {"order": 4, "label": "Mitochondrion", "fill": "#FDF6EC"},
    "organelle":       {"order": 5, "label": "Organelle", "fill": "#F5F5F5"},
}
COMPARTMENT_ALIASES = {
    "membrane": "plasma_membrane", "cell membrane": "plasma_membrane",
    "cytosol": "cytoplasm", "cytosolic": "cytoplasm",
    "nuclear": "nucleus", "cytosolic/nuclear": "cytoplasm",
    "mitochondria": "mitochondrion", "mitochondrial": "mitochondrion",
    "outside cell": "extracellular", "extracellular space": "extracellular",
    "胞外": "extracellular", "细胞膜": "plasma_membrane", "质膜": "plasma_membrane",
    "胞质": "cytoplasm", "细胞质": "cytoplasm", "胞浆": "cytoplasm",
    "细胞核": "nucleus", "核内": "nucleus", "线粒体": "mitochondrion",
}

# ---------------------------------------------------------------- relations
# canonical -> (glyph, polarity, effect, direction, note)
# glyph: arrow | tee | diamond | circle | line | dashed | contain
# effect: activation | inhibition | binding | modification | transport | localization | association
RELATION_TYPES = {
    "activates":        ("arrow",   "positive", "activation",   "forward",       "activates / promotes activity"),
    "upregulates":      ("arrow",   "positive", "activation",   "forward",       "increases abundance"),
    "promotes":         ("arrow",   "positive", "activation",   "forward",       "promotes"),
    "enhances":         ("arrow",   "positive", "activation",   "forward",       "enhances"),
    "induces":          ("arrow",   "positive", "activation",   "forward",       "induces"),
    "inhibits":         ("tee",     "negative", "inhibition",   "forward",       "inhibits"),
    "suppresses":       ("tee",     "negative", "inhibition",   "forward",       "suppresses"),
    "represses":        ("tee",     "negative", "inhibition",   "forward",       "represses"),
    "blocks":           ("tee",     "negative", "inhibition",   "forward",       "blocks"),
    "phosphorylates":   ("diamond", "neutral",  "modification","forward",       "adds phosphate group"),
    "dephosphorylates": ("diamond", "neutral",  "modification","forward",       "removes phosphate group"),
    "ubiquitinates":    ("diamond", "neutral",  "modification","forward",       "adds ubiquitin; often degradation"),
    "acetylates":       ("diamond", "neutral",  "modification","forward",       "adds acetyl group"),
    "methylates":       ("diamond", "neutral",  "modification","forward",       "adds methyl group"),
    "glycosylates":     ("diamond", "neutral",  "modification","forward",       "adds sugar group"),
    "degrades":         ("tee",     "negative", "inhibition",   "forward",       "promotes degradation"),
    "binds":            ("line",    "neutral",  "binding",      "bidirectional", "physical binding"),
    "interacts_with":   ("line",    "neutral",  "binding",      "bidirectional", "physical interaction"),
    "forms_complex_with":("line",   "neutral",  "binding",      "bidirectional", "forms a complex"),
    "recruits":         ("dashed",  "neutral",  "association",  "forward",       "recruits to a site"),
    "translocates":     ("dashed",  "neutral",  "transport",    "forward",       "moves between compartments"),
    "transports":       ("dashed",  "neutral",  "transport",    "forward",       "transports"),
    "localizes_in":     ("contain", "neutral",  "localization", "forward",       "located in compartment"),
    "part_of":          ("contain", "neutral",  "localization", "forward",       "subunit of"),
    "expresses":        ("arrow",   "positive", "activation",   "forward",       "expresses / produces"),
    "measured_by":      ("dashed",  "neutral",  "association",  "forward",       "measured by assay"),
}

# Surface forms -> canonical predicate (case-insensitive, whole token).
SURFACE = {
    "activates":        ["activates", "activate", "activated", "activation of", "激活", "促进"],
    "upregulates":      ["upregulates", "upregulate", "up-regulated", "上调"],
    "promotes":         ["promotes", "promote", "promoted", "促进"],
    "enhances":         ["enhances", "enhance", "enhanced", "增强"],
    "induces":          ["induces", "induce", "induced", "诱导"],
    "inhibits":         ["inhibits", "inhibit", "inhibited", "inhibition of", "抑制"],
    "suppresses":       ["suppresses", "suppress", "suppressed", "阻遏"],
    "represses":        ["represses", "repress", "repressed", "阻抑"],
    "blocks":           ["blocks", "block", "blocked", "阻断"],
    "phosphorylates":   ["phosphorylates", "phosphorylate", "phosphorylated",
                         "phosphorylation of", "phosphorylates", "磷酸化"],
    "dephosphorylates": ["dephosphorylates", "dephosphorylate", "dephosphorylated", "去磷酸化"],
    "ubiquitinates":    ["ubiquitinates", "ubiquitinate", "ubiquitinated",
                         "ubiquitination of", "泛素化"],
    "acetylates":       ["acetylates", "acetylate", "acetylated", "乙酰化"],
    "methylates":       ["methylates", "methylate", "methylated", "甲基化"],
    "glycosylates":     ["glycosylates", "glycosylate", "glycosylated", "糖基化"],
    "degrades":         ["degrades", "degrade", "degraded", "degradation of", "降解"],
    "binds":            ["binds", "bind", "binds to", "binding to", "结合"],
    "interacts_with":   ["interacts with", "interact with", "相互作用"],
    "forms_complex_with":["forms a complex with", "form a complex with", "complexes with", "形成复合物"],
    "recruits":         ["recruits", "recruit", "recruited by", "募集", "招募"],
    "translocates":     ["translocates", "translocate", "translocated to",
                         "translocates to", "translocation to", "转运", "易位"],
    "transports":       ["transports", "transport", "transported to", "运输"],
    "localizes_in":     ["localizes in", "localized in", "localises in", "located in", "定位于"],
    "part_of":          ["part of", "subunit of", "belongs to", "属于", "组成部分"],
    "expresses":        ["expresses", "express", "expressed", "表达"],
    "measured_by":      ["measured by", "quantified by", "detected by", "测定"],
}

# ---------------------------------------------------------------- evidence strength
EVIDENCE_STRENGTH = ["direct", "indirect", "inferred", "uncertain"]
EVIDENCE_ORDER = {k: i for i, k in enumerate(EVIDENCE_STRENGTH)}

# ---------------------------------------------------------------- naming rules
SPECIES_PREFIX = {"h": "human", "m": "mouse", "r": "rat", "z": "zebrafish"}
# A gene label that is all-uppercase and short (TP53, MTOR) is a gene symbol;
# a protein keeps mixed case or the species-prefixed form (p53, hATM).
GENE_PATTERN = __import__("re").compile(r"^[A-Z][A-Z0-9]{1,9}$")
SPECIES_PREFIXED = __import__("re").compile(r"^(h|m|r|z)[A-Z][A-Za-z0-9]{1,12}$")


def entity_type(label: str, declared: str = "") -> str:
    """Classify a label into a biological entity type (declared wins)."""
    if declared:
        key = declared.strip().lower().replace(" ", "_")
        if key in ENTITY_TYPES:
            return key
        if key in ("genes",):
            return "gene"
        if key in ("proteins", "kinases", "factors"):
            return "protein"
    low = label.lower()
    if any(k in low for k in ("complex", "composed of", "subunit")):
        return "complex"
    if any(k in low for k in ("receptor",)):
        return "receptor"
    if any(k in low for k in ("ligand", "cytokine", "growth factor")):
        return "ligand"
    if any(k in low for k in ("kinase",)):
        return "enzyme"
    if any(k in low for k in ("pathway", "process", "cycle", "response", "apoptosis")):
        return "process"
    if any(k in low for k in ("cell", "tissue", "fibroblast", "neuron", " macrophage")):
        return "cell_type"
    if any(k in low for k in ("drug", "inhibitor", "compound", "antibody",
                               "small molecule", "atp", "glucose")):
        return "small_molecule"
    if low in COMPARTMENTS or low in COMPARTMENT_ALIASES:
        return "compartment"
    if GENE_PATTERN.match(label.strip()):
        return "gene"
    return "protein" if len(label.split()) == 1 else "entity"


def compartment_of(value: str) -> str | None:
    """Map a declared compartment string to a canonical compartment key."""
    if not value:
        return None
    key = str(value).strip().lower().replace(" ", "_")
    if key in COMPARTMENTS:
        return key
    if key in COMPARTMENT_ALIASES:
        return COMPARTMENT_ALIASES[key]
    plain = key.replace("_", " ")
    return COMPARTMENT_ALIASES.get(plain)


def canonical_predicate(pred: str) -> str | None:
    """Resolve a declared or surface predicate to a canonical relation type."""
    if not pred:
        return None
    key = str(pred).strip().lower().replace(" ", "_").replace("-", "_")
    if key in RELATION_TYPES:
        return key
    for canon, surfaces in SURFACE.items():
        if key == canon or key in [s.lower().replace(" ", "_") for s in surfaces]:
            return canon
    # substring fallback, longest key first
    for canon in sorted(RELATION_TYPES, key=len, reverse=True):
        if key and (key in canon or canon in key):
            return canon
    return None


def relation_attrs(pred: str) -> dict:
    glyph, polarity, effect, direction, note = RELATION_TYPES[pred]
    return {"glyph": glyph, "polarity": polarity, "effect": effect,
            "direction": direction, "note": note}


def is_feedback(subject: dict, obj: dict) -> bool:
    """A relation is a feedback edge when it points to an earlier layer."""
    return (subject.get("_layer") is not None and obj.get("_layer") is not None
            and obj["_layer"] < subject["_layer"])
