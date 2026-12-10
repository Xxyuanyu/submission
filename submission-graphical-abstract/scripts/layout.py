"""Stage 3 - layout: deterministic single-page four-panel placement.

A graphical abstract is read left-to-right: Question -> Method -> Result ->
Conclusion. The layout therefore places four panels in one row, links them
with reading-order arrows, and reserves a bottom band for data encoding and
the legend. Geometry is derived only from the grounded panel map, so repeated
runs are byte-identical and nothing is silently clipped.

Node/edge/legend shapes stay compatible with the shared export and edit
modules; `panels` and the `datum` node type carry the graphical-abstract
specifics (panel frames, value bars).
"""
from __future__ import annotations

from pathlib import Path

from _common import clamp, dump_json, r2, text_width_mm, wrap_lines

DEFAULT_CANVAS = {"width_mm": 260.0, "height_mm": 170.0, "margin_mm": 8.0}
LABEL_PT = 7.0
TITLE_PT = 13.0
PANEL_TITLE_PT = 8.6
PANEL_GAP = 8.0

# Panel-role palette: soft fill + strong stroke, kept colour-blind safe.
PANEL_COLORS = {
    "question":   {"fill": "#EEF3FA", "stroke": "#2F5D8A", "ink": "#17324D"},
    "method":     {"fill": "#F0F7EF", "stroke": "#2E7D4F", "ink": "#19492F"},
    "result":     {"fill": "#FDF4E9", "stroke": "#B4741C", "ink": "#5A3B0B"},
    "conclusion": {"fill": "#F5F0F8", "stroke": "#6B4A8A", "ink": "#3C2550"},
}
# Node-type palette shared by SVG and export.
TYPE_FILL = {
    "panel": "#FFFFFF", "point": "#FFFFFF", "datum": "#D9E4F0",
    "header": "#17324D",
}
TYPE_STROKE = {
    "panel": "#B8C2CC", "point": "#9AA7B2", "datum": "#2F5D8A",
    "header": "#17324D",
}


def _panel_geometry(width_mm: float, height_mm: float,
                    margin: float) -> tuple[float, float, float, float]:
    """Return (title_top, panel_top, panel_bottom, data_top)."""
    title_top = margin + 4.0
    panel_top = margin + 14.0
    data_top = height_mm - margin - 48.0
    panel_bottom = data_top - 8.0
    return title_top, panel_top, panel_bottom, data_top


def build(ctx: dict, panels: dict, ledger: dict, work_dir: Path) -> dict:
    canvas_cfg = {**DEFAULT_CANVAS, **(ctx.get("canvas") or {})}
    width_mm = float(canvas_cfg.get("width_mm") or 260.0)
    height_mm = float(canvas_cfg.get("height_mm") or 170.0)
    margin = float(canvas_cfg.get("margin_mm") or 8.0)

    inner_w = width_mm - 2 * margin
    panel_w = (inner_w - PANEL_GAP * 3) / 4.0
    title_top, panel_top, panel_bottom, data_top = _panel_geometry(
        width_mm, height_mm, margin)
    panel_h = panel_bottom - panel_top

    nodes: list[dict] = []
    panel_frames: list[dict] = []
    edges: list[dict] = []

    # --- four panels -------------------------------------------------------
    for i, p in enumerate(panels["panels"]):
        role = p["role"]
        pal = PANEL_COLORS.get(role, PANEL_COLORS["question"])
        px = margin + i * (panel_w + PANEL_GAP)
        header_h = 11.0
        # Panel frame node (large rect, role-tinted header text at top-left).
        nodes.append({
            "id": p["id"], "label": p["label"], "type": "panel",
            "role": role, "x": r2(px), "y": r2(panel_top),
            "w": r2(panel_w), "h": r2(panel_h),
            "lines": [p["label"]], "wrapped": False,
            "fill": "#FFFFFF", "stroke": pal["stroke"],
        })
        panel_frames.append({
            "id": p["id"], "role": role, "label": p["label"],
            "x": r2(px), "y": r2(panel_top), "w": r2(panel_w), "h": r2(panel_h),
            "header_h": r2(header_h), "fill": pal["fill"],
            "stroke": pal["stroke"], "ink": pal["ink"],
        })
        # Header bar node.
        nodes.append({
            "id": p["id"] + "-H", "label": "%d  %s" % (i + 1, p["label"]),
            "type": "header", "role": role,
            "x": r2(px), "y": r2(panel_top), "w": r2(panel_w), "h": r2(header_h),
            "lines": ["%d  %s" % (i + 1, p["label"])], "wrapped": False,
            "fill": pal["stroke"], "stroke": pal["stroke"],
        })

        # Point boxes stacked inside the panel body. Height is shared by the
        # number of wrapped lines each point needs, so a long point gets more
        # room instead of overflowing a fixed-height slot.
        pts = [pt for pt in p["points"] if pt.get("status") in ("grounded", "partial")]
        body_top = panel_top + header_h + 4.0
        body_bottom = panel_bottom - 3.0
        body_h = max(6.0, body_bottom - body_top)
        inner_x = px + 3.0
        inner_w = panel_w - 6.0
        line_h = LABEL_PT * 0.3528 * 1.28
        wrapped = [(pt, wrap_lines(pt["text"], inner_w - 3.0, LABEL_PT))
                   for pt in pts]
        need = [max(2, len(ln)) for _, ln in wrapped]
        total_need = sum(need) or 1
        gap = 2.0
        available = max(1.0, body_h - gap * max(0, len(pts) - 1))
        by = body_top
        for j, (pt, lines) in enumerate(wrapped):
            h = r2(need[j] * line_h + 3.0)
            share = r2(available * need[j] / total_need)
            h = r2(min(h, share))
            nodes.append({
                "id": "%s-PT%d" % (p["id"], j + 1),
                "label": pt["text"], "type": "point", "role": role,
                "x": r2(inner_x), "y": r2(by), "w": r2(inner_w), "h": h,
                "lines": lines, "wrapped": len(lines) > 1,
                "fill": "#FFFFFF", "stroke": pal["stroke"],
                "source_quote": pt.get("source_quote", ""),
                "point_kind": pt.get("kind", "statement"),
            })
            by += h + gap
        p["box_count"] = len(pts)

    # --- reading-order arrows between panels ------------------------------
    arrow_y = panel_top - 5.0
    for i in range(3):
        x1 = margin + (i + 1) * panel_w + i * PANEL_GAP + 1.0
        x2 = x1 + PANEL_GAP - 2.0
        edges.append({
            "id": "FLOW%02d" % (i + 1), "from": "P%d" % (i + 1),
            "to": "P%d" % (i + 2), "predicate": "then", "glyph": "arrow",
            "polarity": "neutral", "direction": "forward", "condition": "",
            "kind": "flow", "x1": r2(x1), "y1": r2(arrow_y),
            "x2": r2(x2), "y2": r2(arrow_y),
            "label_x": r2((x1 + x2) / 2.0), "label_y": r2(arrow_y - 2.0),
        })

    # --- bottom data-encoding band ----------------------------------------
    bars = panels.get("data_bars") or []
    legend: list[dict] = []
    band_y = data_top
    band_h = height_mm - margin - band_y - 8.0
    if bars:
        bx = margin + 2.0
        bw = inner_w * 0.62
        n = len(bars)
        row_h = max(5.0, min((band_h - 8.0) / n, 11.0))
        max_w = bw * 0.62
        for i, bar in enumerate(bars):
            by = band_y + 8.0 + i * row_h
            frac = clamp(bar.get("fraction", 0.0), 0.02, 1.0)
            bar_w = r2(max_w * frac)
            label_lines = wrap_lines(bar["label"], bw * 0.52, LABEL_PT - 0.5)
            nodes.append({
                "id": "BAR%02d" % (i + 1), "label": bar["label"],
                "type": "datum", "role": "result",
                "x": r2(bx), "y": r2(by), "w": r2(bar_w), "h": r2(row_h - 1.6),
                "lines": label_lines, "wrapped": len(label_lines) > 1,
                "fill": "#D9E4F0", "stroke": "#2F5D8A",
                "value": bar["value"], "unit": bar.get("unit", ""),
                "column": bar.get("column"), "row": bar.get("row"),
                "source_file": bar.get("source_file"),
            })
            bars[i]["node_id"] = "BAR%02d" % (i + 1)

    # Legend: panel roles + one data-encoding key when bars exist.
    for role in ("question", "method", "result", "conclusion"):
        legend.append({"kind": "panel_role", "label": role,
                       "text": PANEL_COLORS[role]["ink"],
                       "fill": PANEL_COLORS[role]["fill"],
                       "stroke": PANEL_COLORS[role]["stroke"]})
    if bars:
        legend.append({"kind": "data_encoding", "label": "bar length = value",
                       "fill": "#D9E4F0", "stroke": "#2F5D8A"})

    units = sorted({b.get("unit", "") for b in bars if b.get("unit")})
    scale_note = ("Units as labelled: %s" % ", ".join(units)) if units else ""

    needed_bottom = band_y + 8.0 + max(1, len(bars)) * 11.0 + margin
    if needed_bottom > height_mm:
        height_mm = r2(needed_bottom)
        layout_h = r2(height_mm)
    else:
        layout_h = r2(height_mm)
    layout = {
        "schema": "graphical-abstract-layout/v1",
        "case_id": ctx.get("case_id"),
        "canvas": {"width_mm": r2(width_mm), "height_mm": layout_h,
                   "margin_mm": r2(margin)},
        "tokens": {"label_pt": LABEL_PT, "title_pt": TITLE_PT,
                   "panel_title_pt": PANEL_TITLE_PT},
        "panels": panel_frames,
        "layers": 1,
        "nodes": nodes,
        "edges": edges,
        "legend": legend,
        "data_band": {"top_mm": r2(band_y),
                      "height_mm": r2(layout_h - band_y - margin),
                      "bars": len(bars), "scale_note": scale_note},
        "figure": ctx.get("figure") or {},
        "title": panels.get("title") or (ctx.get("figure") or {}).get("id") or "",
    }
    dump_json(Path(work_dir) / "layout.json", layout)
    return layout


def overlaps(layout: dict) -> list[dict]:
    """Check point/datum boxes for overlap (panel frames are containers)."""
    boxes = [n for n in layout["nodes"] if n["type"] in ("point", "datum")]
    out = []
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            oy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            if ox > 0.05 and oy > 0.05:
                out.append({"a": a["id"], "b": b["id"],
                            "overlap_mm": [r2(ox), r2(oy)]})
    return out


if __name__ == "__main__":
    import argparse
    from ingest import normalise
    from panels import build as build_panels
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    c = normalise(Path(a.input), Path(a.work))
    p = build_panels(c, Path(a.work))
    lay = build(c, p, {}, Path(a.work))
    print('{"stage":"layout","panels":%d,"nodes":%d,"edges":%d,"overlaps":%d}'
          % (len(lay["panels"]), len(lay["edges"]), len(lay["nodes"]),
             len(overlaps(lay))))
