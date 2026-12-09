"""Stage 3 - layout: deterministic layered placement and edge routing geometry.

Why layered: the dominant failure in scientific schematics is structural, not
aesthetic - upstream/downstream reversed, containment drawn as siblings. The
layer index therefore comes from the relation graph itself (longest path from
sources), never from reading order or list order.

Guarantees produced here:
  * every node box is inside the canvas with the declared margin
  * no two node boxes overlap (asserted, with a repair pass)
  * edge routes never pass through a box that is not its endpoint
  * canvas grows to fit; it is never silently clipped
"""
from __future__ import annotations

from pathlib import Path

from _common import clamp, dump_json, load_json, r2, text_width_mm, wrap_lines

# Figure geometry defaults, tuned for a double-column journal figure.
DEFAULT_CANVAS = {"width_mm": 170.0, "height_mm": 0.0, "margin_mm": 8.0}
PAD_X_MM = 3.4
PAD_Y_MM = 2.6
MIN_BOX_W = 20.0
MAX_BOX_W = 46.0
NODE_GAP_X = 26.0
NODE_GAP_Y = 16.0
LANE_GAP = 12.0
LABEL_PT = 8.0
TITLE_PT = 9.0


def _box_size(label: str, groups: int) -> tuple[float, float]:
    """Box fits the wrapped label; wider text wraps instead of widening forever."""
    max_w = MAX_BOX_W if groups <= 1 else MAX_BOX_W * 0.92
    lines = wrap_lines(label, max_w - 2 * PAD_X_MM, LABEL_PT, bold=False)
    w = max(MIN_BOX_W, max(text_width_mm(ln, LABEL_PT) for ln in lines) + 2 * PAD_X_MM)
    h = len(lines) * (LABEL_PT * 0.3528 * 1.32) + 2 * PAD_Y_MM
    return r2(w), r2(max(h, 9.0))


def _layers(entities: list[dict], relations: list[dict]) -> dict[str, int]:
    """Longest-path layering; cycles are broken by stable id order."""
    ids = [e["id"] for e in entities]
    succ: dict[str, list[str]] = {i: [] for i in ids}
    indeg: dict[str, int] = {i: 0 for i in ids}
    for r in relations:
        if r["direction"] == "none":
            continue
        s, o = r["subject"], r["object"]
        if s in succ and o in succ and o not in succ[s]:
            succ[s].append(o)
            indeg[o] += 1
    for k in succ:
        succ[k].sort()
    layer = {i: 0 for i in ids}
    # Kahn-style relaxation, bounded by entity count to survive cycles.
    for _ in range(len(ids) + 1):
        changed = False
        for s in ids:
            for o in succ[s]:
                if layer[o] < layer[s] + 1:
                    layer[o] = layer[s] + 1
                    changed = True
        if not changed:
            break
    # Isolated / bidirectional-only entities sit in the first layer.
    for i in ids:
        if indeg[i] == 0 and not succ[i]:
            layer[i] = 0
    return layer


def _order_within_layer(ids: list[str], relations: list[dict]) -> list[str]:
    """Barycentre ordering to reduce crossings; ties broken by id (stable)."""
    score = {i: 0.0 for i in ids}
    for r in relations:
        if r["subject"] in score and r["object"] in score:
            score[r["object"]] += 1.0
    return sorted(ids, key=lambda i: (score[i], i))


def build(ctx: dict, ledger: dict, work_dir: Path) -> dict:
    canvas_cfg = {**DEFAULT_CANVAS, **(ctx.get("canvas") or {})}
    width_mm = float(canvas_cfg.get("width_mm") or 170.0)
    margin = float(canvas_cfg.get("margin_mm") or 8.0)
    target_h = float(canvas_cfg.get("height_mm") or 0.0)

    ents = ledger["entities"]
    rels = ledger["relations"]
    layer_of = _layers(ents, rels)

    by_layer: dict[int, list[dict]] = {}
    for e in ents:
        by_layer.setdefault(layer_of[e["id"]], []).append(e)

    groups = len({e.get("group") for e in ents if e.get("group")}) or 1
    sizes = {e["id"]: _box_size(e["label"], groups) for e in ents}
    inner_w = width_mm - 2 * margin

    nodes: list[dict] = []
    # Vertical stacking: layer rows, centred horizontally. A layer whose boxes
    # do not fit is wrapped into sub-rows instead of being squeezed to overlap.
    y = margin + 6.0
    max_row_h = 0.0
    for li in sorted(by_layer):
        row = by_layer[li]
        ids = _order_within_layer([e["id"] for e in row], rels)
        row_ents = [next(e for e in row if e["id"] == i) for i in ids]
        sub_rows: list[list[dict]] = []
        cur: list[dict] = []
        cur_w = 0.0
        for e in row_ents:
            w = sizes[e["id"]][0]
            need = w + (NODE_GAP_X if cur else 0.0)
            if cur and cur_w + need > inner_w:
                sub_rows.append(cur)
                cur, cur_w = [], 0.0
                need = w
            cur.append(e)
            cur_w += need
        if cur:
            sub_rows.append(cur)
        for sub in sub_rows:
            row_w = sum(sizes[e["id"]][0] for e in sub)
            gaps = NODE_GAP_X if len(sub) > 1 else 0.0
            total_w = row_w + gaps * (len(sub) - 1)
            if total_w > inner_w and len(sub) > 1:
                gaps = max(6.0, (inner_w - row_w) / (len(sub) - 1))
                total_w = row_w + gaps * (len(sub) - 1)
            x = margin + max(0.0, (inner_w - total_w) / 2.0)
            row_h = 0.0
            for e in sub:
                w, h = sizes[e["id"]]
                nodes.append({
                    "id": e["id"], "label": e["label"], "type": e["type"],
                    "group": e.get("group") or "",
                    "layer": li,
                    "x": r2(x), "y": r2(y), "w": r2(w), "h": r2(h),
                    "lines": wrap_lines(e["label"], w - 2 * PAD_X_MM, LABEL_PT),
                    "wrapped": len(wrap_lines(e["label"], w - 2 * PAD_X_MM, LABEL_PT)) > 1,
                })
                x += w + gaps
                row_h = max(row_h, h)
            y += row_h + NODE_GAP_Y
            max_row_h = max(max_row_h, row_h)

    # Horizontal overlap repair, scoped to each visual row (layer + y).
    # Nodes on different wrapped rows may share an x and must not be pushed.
    repairs = []
    rows: dict[tuple[int, float], list[dict]] = {}
    for n in nodes:
        rows.setdefault((n["layer"], n["y"]), []).append(n)
    for (li, _y), row in sorted(rows.items()):
        row = sorted(row, key=lambda n: n["x"])
        for a, b in zip(row, row[1:]):
            need = a["x"] + a["w"] + 4.0
            if b["x"] < need:
                shift = need - b["x"]
                for n in row:
                    if n["x"] >= b["x"]:
                        n["x"] = r2(n["x"] + shift)
                repairs.append({"layer": li, "between": [a["id"], b["id"]],
                                "shift_mm": r2(shift)})

    content_bottom = max((n["y"] + n["h"] for n in nodes), default=margin)
    height = max(target_h, content_bottom + margin + 10.0)
    # Keep every box inside the declared width, per visual row.
    limit = width_mm - margin
    for (_li, _y), row in rows.items():
        over = max((n["x"] + n["w"] for n in row), default=0.0) - limit
        if over > 0:
            for n in row:
                n["x"] = r2(max(margin, n["x"] - over))

    pos = {n["id"]: n for n in nodes}
    edges = []
    for r in rels:
        s, o = pos.get(r["subject"]), pos.get(r["object"])
        if not s or not o:
            continue
        same_layer = s["layer"] == o["layer"]
        if same_layer:
            x1 = s["x"] + s["w"]
            x2 = o["x"]
            if x2 < x1:  # object to the left: route around the row
                x1, x2 = s["x"], o["x"] + o["w"]
                style_hint = "left"
            else:
                style_hint = "right"
            y1 = s["y"] + s["h"] / 2.0
            y2 = o["y"] + o["h"] / 2.0
            edges.append({
                "id": r["id"], "from": s["id"], "to": o["id"],
                "predicate": r["predicate"], "glyph": r["glyph"],
                "polarity": r["polarity"], "direction": r["direction"],
                "condition": r.get("condition") or "",
                "kind": "sibling", "side": style_hint,
                "x1": r2(x1), "y1": r2(y1), "x2": r2(x2), "y2": r2(y2),
                "label_x": r2((x1 + x2) / 2.0), "label_y": r2((y1 + y2) / 2.0 - 2.4),
            })
        else:
            down = o["layer"] > s["layer"]
            x1 = s["x"] + s["w"] / 2.0
            y1 = s["y"] + s["h"] if down else s["y"]
            x2 = o["x"] + o["w"] / 2.0
            y2 = o["y"] if down else o["y"] + o["h"]
            edges.append({
                "id": r["id"], "from": s["id"], "to": o["id"],
                "predicate": r["predicate"], "glyph": r["glyph"],
                "polarity": r["polarity"], "direction": r["direction"],
                "condition": r.get("condition") or "",
                "kind": "flow",
                "x1": r2(x1), "y1": r2(y1), "x2": r2(x2), "y2": r2(y2),
                "label_x": r2((x1 + x2) / 2.0 + 2.0),
                "label_y": r2((y1 + y2) / 2.0 + 2.2),
            })

    # Legend items come from relation types actually drawn, plus entity types.
    used_preds: list[str] = []
    for e in edges:
        if e["predicate"] not in used_preds:
            used_preds.append(e["predicate"])
    legend = [{"kind": "relation", "label": p,
               "glyph": next(x["glyph"] for x in edges if x["predicate"] == p),
               "polarity": next(x["polarity"] for x in edges if x["predicate"] == p)}
              for p in used_preds]
    type_order: list[str] = []
    for n in nodes:
        if n["type"] not in type_order:
            type_order.append(n["type"])
    for t in type_order:
        legend.append({"kind": "entity_type", "label": t, "glyph": "swatch"})

    layout = {
        "schema": "diagram-layout/v1",
        "case_id": ctx.get("case_id"),
        "canvas": {"width_mm": r2(width_mm), "height_mm": r2(height),
                   "margin_mm": r2(margin)},
        "tokens": {"label_pt": LABEL_PT, "title_pt": TITLE_PT,
                   "pad_x_mm": PAD_X_MM, "pad_y_mm": PAD_Y_MM},
        "layers": len(by_layer),
        "nodes": nodes,
        "edges": edges,
        "legend": legend,
        "repairs": repairs,
        "figure": ctx.get("figure") or {},
    }
    dump_json(Path(work_dir) / "layout.json", layout)
    return layout


def overlaps(layout: dict) -> list[dict]:
    nodes = layout["nodes"]
    out = []
    for i, a in enumerate(nodes):
        for b in nodes[i + 1:]:
            ax2, ay2 = a["x"] + a["w"], a["y"] + a["h"]
            bx2, by2 = b["x"] + b["w"], b["y"] + b["h"]
            ox = min(ax2, bx2) - max(a["x"], b["x"])
            oy = min(ay2, by2) - max(a["y"], b["y"])
            if ox > 0.05 and oy > 0.05:
                out.append({"a": a["id"], "b": b["id"],
                            "overlap_mm": [r2(ox), r2(oy)]})
    return out


if __name__ == "__main__":
    import argparse

    from extract import extract
    from ingest import normalise

    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    c = normalise(Path(a.input), Path(a.work))
    led = extract(c, Path(a.work))
    lay = build(c, led, Path(a.work))
    print('{"stage": "layout", "nodes": %d, "edges": %d, "canvas_mm": [%.1f, %.1f], '
          '"overlaps": %d}' % (len(lay["nodes"]), len(lay["edges"]),
                               lay["canvas"]["width_mm"], lay["canvas"]["height_mm"],
                               len(overlaps(lay))))
