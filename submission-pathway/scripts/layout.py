"""Stage 3 - layout: compartment-band + topological flow placement.

Biological pathway correctness is structural: upstream/downstream direction,
receptor-membrane-cytoplasm-nucleus ordering, and feedback loops. The layout
therefore derives order from two sources, never from reading order:

  * compartment band (vertical): extracellular -> membrane -> cytoplasm -> ...
    from ontology.COMPARTMENTS.order; a node with no declared compartment is
    placed by a conservative inference from its type (receptor -> membrane,
    ligand -> extracellular, gene -> nucleus) and marked `compartment_inferred`.
  * topological layer (within band): longest path from sources, so arrows flow
    top-to-bottom; cycles (feedback) are detected and their edges routed as
    side loops instead of being silently linearised.

Guarantees: every box inside canvas; no two boxes overlap (repair pass); canvas
grows to fit; feedback edges carry `feedback=true` and a side lane.
"""
from __future__ import annotations

from pathlib import Path

from _common import dump_json, r2, text_width_mm, wrap_lines
from ontology import COMPARTMENTS, ENTITY_TYPES

DEFAULT_CANVAS = {"width_mm": 190.0, "height_mm": 0.0, "margin_mm": 8.0}
PAD_X_MM = 3.2
PAD_Y_MM = 2.4
MIN_BOX_W = 20.0
MAX_BOX_W = 44.0
NODE_GAP_X = 22.0
BAND_GAP_Y = 10.0
ROW_GAP_Y = 13.0
BAND_LABEL_W = 24.0
LABEL_PT = 8.0

# Conservative compartment inference; only used when the input says nothing.
TYPE_COMPARTMENT = {
    "receptor": "plasma_membrane",
    "ligand": "extracellular",
    "gene": "nucleus",
    "process": "cytoplasm",
}


def _box_size(label: str, italic: bool) -> tuple[float, float]:
    lines = wrap_lines(label, MAX_BOX_W - 2 * PAD_X_MM, LABEL_PT, bold=italic)
    w = max(MIN_BOX_W, max(text_width_mm(ln, LABEL_PT, italic) for ln in lines)
            + 2 * PAD_X_MM)
    h = len(lines) * (LABEL_PT * 0.3528 * 1.32) + 2 * PAD_Y_MM
    return r2(w), r2(max(h, 8.5))


def _assign_bands(ents: list[dict], ctx: dict) -> dict[str, str]:
    band: dict[str, str] = {}
    declared = {c.get("id") or c.get("name") for c in (ctx.get("compartments") or [])
                if isinstance(c, dict)}
    for e in ents:
        comp = e.get("compartment") or ""
        if comp in COMPARTMENTS:
            band[e["id"]] = comp
        elif e.get("type") in TYPE_COMPARTMENT:
            band[e["id"]] = TYPE_COMPARTMENT[e["type"]]
            e["compartment_inferred"] = True
        else:
            band[e["id"]] = "cytoplasm"
            e["compartment_inferred"] = True
    return band


def _topo_layers(ents: list[dict], rels: list[dict]) -> dict[str, int]:
    """Longest-path layering within the whole graph; cycles bounded by N+1."""
    ids = [e["id"] for e in ents]
    succ = {i: [] for i in ids}
    for r in rels:
        if r["direction"] == "none" or r.get("feedback"):
            continue
        s, o = r["subject"], r["object"]
        if s in succ and o in succ and o not in succ[s]:
            succ[s].append(o)
    for k in succ:
        succ[k].sort()
    layer = {i: 0 for i in ids}
    for _ in range(len(ids) + 1):
        changed = False
        for s in ids:
            for o in succ[s]:
                if layer[o] < layer[s] + 1:
                    layer[o] = layer[s] + 1
                    changed = True
        if not changed:
            break
    return layer


def _order(ids: list[str], rels: list[dict]) -> list[str]:
    score = {i: 0.0 for i in ids}
    for r in rels:
        if r["subject"] in score and r["object"] in score:
            score[r["object"]] += 1.0
    return sorted(ids, key=lambda i: (score[i], i))


def _mark_feedback(ents: list[dict], rels: list[dict], layer: dict[str, int]) -> None:
    for r in rels:
        if layer.get(r["object"], 0) <= layer.get(r["subject"], 0):
            r["feedback"] = True


def build(ctx: dict, ledger: dict, work_dir: Path) -> dict:
    cfg = {**DEFAULT_CANVAS, **(ctx.get("canvas") or {})}
    width_mm = float(cfg.get("width_mm") or 190.0)
    margin = float(cfg.get("margin_mm") or 8.0)
    target_h = float(cfg.get("height_mm") or 0.0)

    ents, rels = ledger["entities"], ledger["relations"]
    band = _assign_bands(ents, ctx)
    layer = _topo_layers(ents, rels)
    _mark_feedback(ents, rels, layer)
    sizes = {e["id"]: _box_size(e["label"],
             ENTITY_TYPES.get(e["type"], ENTITY_TYPES["entity"])[3]) for e in ents}

    # group nodes by (band order, topo layer)
    groups: dict[tuple[int, int], list[dict]] = {}
    for e in ents:
        bo = COMPARTMENTS[band[e["id"]]]["order"]
        groups.setdefault((bo, layer[e["id"]]), []).append(e)

    inner_w = width_mm - 2 * margin - BAND_LABEL_W
    nodes: list[dict] = []
    bands_meta: list[dict] = []
    y = margin + 6.0
    for bo in sorted({k[0] for k in groups}):
        band_key = next(k for k, meta in COMPARTMENTS.items() if meta["order"] == bo)
        band_meta = COMPARTMENTS[band_key]
        band_top = y
        bnodes = [e for (b, _l), row in groups.items() if b == bo for e in row]
        for li in sorted(k[1] for k in groups if k[0] == bo):
            row = groups[(bo, li)]
            ordered = _order([e["id"] for e in row], rels)
            row_ents = [next(e for e in row if e["id"] == i) for i in ordered]
            # wrap into sub-rows that fit
            sub_rows, cur, cur_w = [], [], 0.0
            for e in row_ents:
                w = sizes[e["id"]][0]
                need = w + (NODE_GAP_X if cur else 0.0)
                if cur and cur_w + need > inner_w:
                    sub_rows.append(cur)
                    cur, cur_w, need = [], 0.0, w
                cur.append(e)
                cur_w += need
            if cur:
                sub_rows.append(cur)
            for sub in sub_rows:
                row_w = sum(sizes[e["id"]][0] for e in sub)
                gaps = NODE_GAP_X if len(sub) > 1 else 0.0
                total = row_w + gaps * (len(sub) - 1)
                if total > inner_w and len(sub) > 1:
                    gaps = max(6.0, (inner_w - row_w) / (len(sub) - 1))
                    total = row_w + gaps * (len(sub) - 1)
                x = margin + BAND_LABEL_W + max(0.0, (inner_w - total) / 2.0)
                row_h = 0.0
                for e in sub:
                    w, h = sizes[e["id"]]
                    nodes.append({
                        "id": e["id"], "label": e["label"], "type": e["type"],
                        "compartment": band_key,
                        "compartment_inferred": bool(e.get("compartment_inferred")),
                        "species": e.get("species") or "",
                        "aliases": e.get("aliases") or [],
                        "italic": ENTITY_TYPES.get(e["type"], ENTITY_TYPES["entity"])[3],
                        "shape": ENTITY_TYPES.get(e["type"], ENTITY_TYPES["entity"])[2],
                        "layer": li, "band": band_key,
                        "x": r2(x), "y": r2(y), "w": r2(w), "h": r2(h),
                        "lines": wrap_lines(e["label"], w - 2 * PAD_X_MM, LABEL_PT),
                    })
                    x += w + gaps
                    row_h = max(row_h, h)
                y += row_h + ROW_GAP_Y
        band_bottom = y - ROW_GAP_Y / 2.0
        bands_meta.append({"key": band_key, "label": band_meta["label"],
                           "fill": band_meta["fill"], "order": bo,
                           "y": r2(band_top), "h": r2(max(6.0, band_bottom - band_top))})
        y += BAND_GAP_Y

    # overlap repair scoped to visual rows (layer + y)
    repairs = []
    rows: dict[tuple[str, float], list[dict]] = {}
    for n in nodes:
        rows.setdefault((n["band"], n["y"]), []).append(n)
    for (_b, _y), row in sorted(rows.items()):
        row = sorted(row, key=lambda n: n["x"])
        for a, b in zip(row, row[1:]):
            need = a["x"] + a["w"] + 4.0
            if b["x"] < need:
                shift = need - b["x"]
                for n in row:
                    if n["x"] >= b["x"]:
                        n["x"] = r2(n["x"] + shift)
                repairs.append({"band": _b, "between": [a["id"], b["id"]],
                                "shift_mm": r2(shift)})

    content_bottom = max((n["y"] + n["h"] for n in nodes), default=margin)
    height = max(target_h, content_bottom + margin + 12.0)
    # width clamp per visual row
    limit = width_mm - margin
    for (_b, _y), row in rows.items():
        over = max((n["x"] + n["w"] for n in row), default=0.0) - limit
        if over > 0:
            for n in row:
                n["x"] = r2(max(margin + BAND_LABEL_W, n["x"] - over))

    pos = {n["id"]: n for n in nodes}
    edges = []
    for r in rels:
        s, o = pos.get(r["subject"]), pos.get(r["object"])
        if not s or not o:
            continue
        feedback = bool(r.get("feedback"))
        same_row = s["y"] == o["y"]
        if feedback:
            # route feedback along the right gutter with a return arc
            gx = width_mm - margin - 2.0
            edges.append({
                "id": r["id"], "from": s["id"], "to": o["id"],
                "predicate": r["predicate"], "glyph": r["glyph"],
                "polarity": r["polarity"], "effect": r.get("effect", ""),
                "direction": r["direction"], "condition": r.get("condition") or "",
                "evidence_strength": r.get("evidence_strength", ""),
                "feedback": True, "kind": "feedback",
                "x1": r2(s["x"] + s["w"]), "y1": r2(s["y"] + s["h"] / 2.0),
                "x2": r2(o["x"] + o["w"]), "y2": r2(o["y"] + o["h"] / 2.0),
                "gx": r2(gx),
                "label_x": r2(gx - 10.0),
                "label_y": r2((s["y"] + o["y"]) / 2.0),
            })
        elif same_row:
            x1, x2 = s["x"] + s["w"], o["x"]
            side = "right"
            if x2 < x1:
                x1, x2 = s["x"], o["x"] + o["w"]
                side = "left"
            edges.append({
                "id": r["id"], "from": s["id"], "to": o["id"],
                "predicate": r["predicate"], "glyph": r["glyph"],
                "polarity": r["polarity"], "effect": r.get("effect", ""),
                "direction": r["direction"], "condition": r.get("condition") or "",
                "evidence_strength": r.get("evidence_strength", ""),
                "feedback": False, "kind": "sibling", "side": side,
                "x1": r2(x1), "y1": r2(s["y"] + s["h"] / 2.0),
                "x2": r2(x2), "y2": r2(o["y"] + o["h"] / 2.0),
                "label_x": r2((x1 + x2) / 2.0),
                "label_y": r2((s["y"] + o["y"]) / 2.0 - 2.0),
            })
        else:
            down = (s["band"] != o["band"] and
                    COMPARTMENTS[o["band"]]["order"] > COMPARTMENTS[s["band"]]["order"]) \
                or o["y"] > s["y"]
            edges.append({
                "id": r["id"], "from": s["id"], "to": o["id"],
                "predicate": r["predicate"], "glyph": r["glyph"],
                "polarity": r["polarity"], "effect": r.get("effect", ""),
                "direction": r["direction"], "condition": r.get("condition") or "",
                "evidence_strength": r.get("evidence_strength", ""),
                "feedback": False, "kind": "flow",
                "x1": r2(s["x"] + s["w"] / 2.0),
                "y1": r2(s["y"] + s["h"] if down else s["y"]),
                "x2": r2(o["x"] + o["w"] / 2.0),
                "y2": r2(o["y"] if down else o["y"] + o["h"]),
                "label_x": r2((s["x"] + o["x"]) / 2.0 + 3.0),
                "label_y": r2((s["y"] + o["y"]) / 2.0 + 2.0),
            })

    # Legend: one entry per drawn predicate (so legend keys equal figure edges),
    # each carrying its effect/glyph. Shared effects still show distinct verbs.
    legend = []
    seen_preds = []
    for e in edges:
        if e["predicate"] not in seen_preds:
            seen_preds.append(e["predicate"])
            legend.append({"kind": "relation", "label": e["predicate"],
                           "effect": e.get("effect") or "", "glyph": e["glyph"],
                           "polarity": e["polarity"]})
    seen_types = []
    for n in nodes:
        if n["type"] not in seen_types:
            seen_types.append(n["type"])
            legend.append({"kind": "entity_type", "label": n["type"], "glyph": "swatch",
                           "shape": n["shape"], "italic": n["italic"]})
    # compartment legend only for bands actually used
    used_bands = {n["band"] for n in nodes}
    for b in sorted(used_bands, key=lambda k: COMPARTMENTS[k]["order"]):
        legend.append({"kind": "compartment", "label": COMPARTMENTS[b]["label"],
                       "glyph": "band", "key": b})

    layout = {
        "schema": "pathway-layout/v1",
        "case_id": ctx.get("case_id"),
        "canvas": {"width_mm": r2(width_mm), "height_mm": r2(height),
                   "margin_mm": r2(margin)},
        "tokens": {"label_pt": LABEL_PT, "pad_x_mm": PAD_X_MM, "pad_y_mm": PAD_Y_MM,
                   "band_label_w": BAND_LABEL_W},
        "bands": bands_meta,
        "topo_layers": max(layer.values()) + 1 if layer else 0,
        "nodes": nodes, "edges": edges, "legend": legend, "repairs": repairs,
        "figure": ctx.get("figure") or {},
    }
    dump_json(Path(work_dir) / "layout.json", layout)
    return layout


def overlaps(layout: dict) -> list[dict]:
    nodes = layout["nodes"]
    out = []
    for i, a in enumerate(nodes):
        for b in nodes[i + 1:]:
            ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            oy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            if ox > 0.05 and oy > 0.05:
                out.append({"a": a["id"], "b": b["id"],
                            "overlap_mm": [r2(ox), r2(oy)]})
    return out
