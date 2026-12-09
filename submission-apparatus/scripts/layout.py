"""Stage 3 - layout: work-zone bands + step-aware topological routing.

Two independent orders are preserved and made visible:

  * work zone (vertical band): feed -> preparation -> reaction -> separation
    -> detection -> collection -> control. Declared stages may supply custom
    bands with an explicit order; nothing is inferred from reading order.
  * operation order: a numbered step carries `step`; step_next edges are laid
    out forward and checked numerically, never silently reordered.

Material flows go forward, recycle streams are routed through the right
gutter as explicit loops, and non-directional pipe connections stay as lines.
"""
from __future__ import annotations

from pathlib import Path

from _common import dump_json, r2, text_width_mm, wrap_lines
from ontology import ENTITY_TYPES, ZONES, zone_of

DEFAULT_CANVAS = {"width_mm": 190.0, "height_mm": 0.0, "margin_mm": 8.0}
PAD_X_MM = 3.2
PAD_Y_MM = 2.4
MIN_BOX_W = 20.0
MAX_BOX_W = 44.0
NODE_GAP_X = 22.0
BAND_GAP_Y = 10.0
ROW_GAP_Y = 13.0
BAND_LABEL_W = 26.0
LABEL_PT = 8.0

TYPE_ZONE = {
    "material": "feed", "pump": "feed", "valve": "preparation",
    "heater": "reaction", "cooler": "reaction", "vessel": "reaction",
    "separator": "separation", "detector": "detection",
    "product": "collection", "waste": "collection",
    "energy": "control", "signal": "control", "step": "reaction",
}


def _box_size(label: str, step: int | None) -> tuple[float, float]:
    lines = wrap_lines(label, MAX_BOX_W - 2 * PAD_X_MM, LABEL_PT)
    w = max(MIN_BOX_W, max(text_width_mm(ln, LABEL_PT) for ln in lines)
            + 2 * PAD_X_MM)
    if step is not None:
        w = max(w, 22.0)
    h = len(lines) * (LABEL_PT * 0.3528 * 1.32) + 2 * PAD_Y_MM
    return r2(w), r2(max(h, 8.5))


def _zones(ledger: dict) -> list[dict]:
    zones = ledger.get("zones") or []
    if not zones:
        zones = [{"key": k, "label": m["label"], "order": m["order"],
                  "fill": m["fill"]} for k, m in ZONES.items()]
    return sorted(zones, key=lambda z: int(z.get("order", 0)))


def _assign_zones(ents: list[dict], zones: list[dict]) -> dict[str, str]:
    valid = {z["key"] for z in zones}
    by_label = {z["label"].lower(): z["key"] for z in zones}
    by_label.update({z["key"].lower(): z["key"] for z in zones})
    out: dict[str, str] = {}
    for e in ents:
        z = e.get("zone") or ""
        key = z if z in valid else by_label.get(str(z).lower()) or zone_of(z)
        if key not in valid:
            key = TYPE_ZONE.get(e.get("type"))
        if key not in valid and zones:
            key = zones[min(2, len(zones) - 1)]["key"]
        e["zone_inferred"] = key != (e.get("zone") or "")
        out[e["id"]] = key or ""
    return out


def _topo_layers(ents: list[dict], rels: list[dict]) -> dict[str, int]:
    ids = [e["id"] for e in ents]
    succ = {i: [] for i in ids}
    for r in rels:
        if r.get("feedback") or r["effect"] in ("connection", "containment",
                                                "sequence", "signal", "energy"):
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


def build(ctx: dict, ledger: dict, work_dir: Path) -> dict:
    cfg = {**DEFAULT_CANVAS, **(ctx.get("canvas") or {})}
    width_mm = float(cfg.get("width_mm") or 190.0)
    margin = float(cfg.get("margin_mm") or 8.0)
    target_h = float(cfg.get("height_mm") or 0.0)

    ents, rels = ledger["entities"], ledger["relations"]
    zones = _zones(ledger)
    zone_of_ent = _assign_zones(ents, zones)
    layer = _topo_layers(ents, rels)
    for r in rels:
        if layer.get(r["object"], 0) <= layer.get(r["subject"], 0) \
                and r["effect"] in ("material_flow", "recycling"):
            r["feedback"] = True

    sizes = {e["id"]: _box_size(e["label"], e.get("step")) for e in ents}
    groups: dict[tuple[str, int], list[dict]] = {}
    for e in ents:
        groups.setdefault((zone_of_ent[e["id"]], layer[e["id"]]), []).append(e)

    inner_w = width_mm - 2 * margin - BAND_LABEL_W
    nodes: list[dict] = []
    bands_meta: list[dict] = []
    y = margin + 6.0
    zone_order = {z["key"]: int(z.get("order", 0)) for z in zones}
    for z in zones:
        zkey = z["key"]
        bnodes = [e for (zk, _l), row in groups.items() if zk == zkey
                  for e in row]
        if not bnodes:
            continue
        band_top = y
        for li in sorted(k[1] for k in groups if k[0] == zkey):
            row = groups[(zkey, li)]
            ordered = _order([e["id"] for e in row], rels)
            row_ents = [next(e for e in row if e["id"] == i) for i in ordered]
            if any(e.get("step") for e in row_ents):
                row_ents.sort(key=lambda e: (e.get("step") or 999, e["id"]))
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
                    meta = ENTITY_TYPES.get(e["type"], ENTITY_TYPES["entity"])
                    nodes.append({
                        "id": e["id"], "label": e["label"], "type": e["type"],
                        "zone": zkey, "zone_inferred": bool(e.get("zone_inferred")),
                        "step": e.get("step"), "aliases": e.get("aliases") or [],
                        "shape": meta[2], "layer": li,
                        "x": r2(x), "y": r2(y), "w": r2(w), "h": r2(h),
                        "lines": wrap_lines(e["label"], w - 2 * PAD_X_MM, LABEL_PT),
                    })
                    x += w + gaps
                    row_h = max(row_h, h)
                y += row_h + ROW_GAP_Y
        band_bottom = y - ROW_GAP_Y / 2.0
        bands_meta.append({"key": zkey, "label": z["label"], "order": zone_order[zkey],
                           "fill": z.get("fill") or "#F7F8FA",
                           "y": r2(band_top),
                           "h": r2(max(6.0, band_bottom - band_top))})
        y += BAND_GAP_Y

    # Repair overlaps within a visual row, then clamp to the canvas.
    repairs = []
    rows: dict[tuple[str, float], list[dict]] = {}
    for n in nodes:
        rows.setdefault((n["zone"], n["y"]), []).append(n)
    for (_b, _y), row in sorted(rows.items()):
        row = sorted(row, key=lambda n: n["x"])
        for a, b in zip(row, row[1:]):
            need = a["x"] + a["w"] + 4.0
            if b["x"] < need:
                shift = need - b["x"]
                for n in row:
                    if n["x"] >= b["x"]:
                        n["x"] = r2(n["x"] + shift)
                repairs.append({"zone": _b, "between": [a["id"], b["id"]],
                                "shift_mm": r2(shift)})

    content_bottom = max((n["y"] + n["h"] for n in nodes), default=margin)
    height = max(target_h, content_bottom + margin + 12.0)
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
        base = {
            "id": r["id"], "from": s["id"], "to": o["id"],
            "predicate": r["predicate"], "glyph": r["glyph"],
            "polarity": r["polarity"], "effect": r["effect"],
            "direction": r["direction"], "condition": r.get("condition") or "",
            "evidence_strength": r.get("evidence_strength", ""),
            "feedback": feedback,
        }
        if feedback:
            gx = width_mm - margin - 2.0
            edges.append({**base, "kind": "feedback", "gx": r2(gx),
                          "x1": r2(s["x"] + s["w"]),
                          "y1": r2(s["y"] + s["h"] / 2.0),
                          "x2": r2(o["x"] + o["w"]),
                          "y2": r2(o["y"] + o["h"] / 2.0),
                          "label_x": r2(gx - 10.0),
                          "label_y": r2((s["y"] + o["y"]) / 2.0)})
        elif same_row:
            x1, x2 = s["x"] + s["w"], o["x"]
            side = "right"
            if x2 < x1:
                x1, x2 = s["x"], o["x"] + o["w"]
                side = "left"
            edges.append({**base, "kind": "sibling", "side": side,
                          "x1": r2(x1), "y1": r2(s["y"] + s["h"] / 2.0),
                          "x2": r2(x2), "y2": r2(o["y"] + o["h"] / 2.0),
                          "label_x": r2((x1 + x2) / 2.0),
                          "label_y": r2((s["y"] + o["y"]) / 2.0 - 2.0)})
        else:
            down = o["y"] > s["y"]
            edges.append({**base, "kind": "flow",
                          "x1": r2(s["x"] + s["w"] / 2.0),
                          "y1": r2(s["y"] + s["h"] if down else s["y"]),
                          "x2": r2(o["x"] + o["w"] / 2.0),
                          "y2": r2(o["y"] if down else o["y"] + o["h"]),
                          "label_x": r2((s["x"] + o["x"]) / 2.0 + 3.0),
                          "label_y": r2((s["y"] + o["y"]) / 2.0 + 2.0)})

    # Legend keys are derived from what was actually drawn.
    legend = []
    seen_preds = []
    for e in edges:
        k = (e["predicate"], e["glyph"], e["effect"])
        if k not in seen_preds:
            seen_preds.append(k)
            legend.append({"kind": "relation", "label": e["predicate"],
                           "effect": e["effect"], "glyph": e["glyph"],
                           "polarity": e["polarity"]})
    seen_types = []
    for n in nodes:
        if n["type"] not in seen_types:
            seen_types.append(n["type"])
            legend.append({"kind": "entity_type", "label": n["type"],
                           "glyph": "swatch", "shape": n["shape"]})
    used_zones = {n["zone"] for n in nodes}
    for z in zones:
        if z["key"] in used_zones:
            legend.append({"kind": "zone", "label": z["label"],
                           "glyph": "band", "key": z["key"]})

    layout = {
        "schema": "apparatus-layout/v1", "case_id": ctx.get("case_id"),
        "canvas": {"width_mm": r2(width_mm), "height_mm": r2(height),
                   "margin_mm": r2(margin)},
        "tokens": {"label_pt": LABEL_PT, "pad_x_mm": PAD_X_MM,
                   "pad_y_mm": PAD_Y_MM, "band_label_w": BAND_LABEL_W},
        "zones": bands_meta, "bands": bands_meta,
        "steps": ledger.get("steps", []),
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
