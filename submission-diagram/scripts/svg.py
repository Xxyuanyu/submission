"""Stage 4 - svg source: emit an editable, layered SVG.

Design rules that make the file genuinely editable (not a picture of a figure):
  * text stays as <text> with a real font-family and font-size; never outlined
  * every node/edge is a <g id="..."> with data-* attributes carrying
    provenance (entity id, relation id, source quote hash, semantic type)
  * layers are explicit <g id="layer-*"> groups so an editor can toggle them
  * relation semantics live in attributes (data-polarity, data-glyph) so a
    downstream tool can restyle inhibition vs activation without redrawing
  * units are millimetres with a matching viewBox, so scaling is lossless

The same layout dict also feeds `svg_edit`, `export_pdf` and `export_png`, so
all products agree cell for cell.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from _common import esc, r2, write_text

FONT_STACK = ("'Helvetica Neue', Helvetica, Arial, 'Noto Sans', "
              "'Noto Sans CJK SC', 'Microsoft YaHei', 'PingFang SC', "
              "'WenQuanYi Micro Hei', sans-serif")

TYPE_FILL = {
    "molecule": "#E8F1FB", "cell": "#EAF6EC", "process": "#FDF2E3",
    "subject": "#F3EAF6", "reagent": "#FBEAEA", "entity": "#F2F4F7",
}
TYPE_STROKE = {
    "molecule": "#2F6DA8", "cell": "#2E7D4F", "process": "#B4741C",
    "subject": "#6B4A8A", "reagent": "#A63B3B", "entity": "#5A6672",
}
GLYPH_COLOR = {"negative": "#B3261E", "positive": "#1B6B3A", "neutral": "#4A5560"}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _defs() -> str:
    return """  <defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5"
            markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="context-stroke"/>
    </marker>
    <style type="text/css"><![CDATA[
      text { font-family: %s; }
      .node-label { font-size: 8px; fill: #1B2126; }
      .edge-label { font-size: 6.6px; fill: #3A444C; }
      .legend-label { font-size: 7px; fill: #1B2126; }
      .title { font-size: 9px; font-weight: 600; fill: #10161B; }
      .node-box { stroke-width: 0.9; }
    ]]></style>
  </defs>
""" % FONT_STACK


def _node(n: dict) -> str:
    fill = TYPE_FILL.get(n["type"], TYPE_FILL["entity"])
    stroke = TYPE_STROKE.get(n["type"], TYPE_STROKE["entity"])
    cx = n["x"] + n["w"] / 2.0
    line_h = 8 * 0.3528 * 1.32
    total = len(n["lines"]) * line_h
    y0 = n["y"] + (n["h"] - total) / 2.0 + line_h * 0.78
    tspans = []
    for i, ln in enumerate(n["lines"]):
        tspans.append('<tspan x="%.2f" y="%.2f">%s</tspan>'
                      % (cx, y0 + i * line_h, esc(ln)))
    return (
        '    <g id="node-%s" class="node" data-entity-id="%s" data-type="%s" '
        'data-group="%s" data-layer="%d" data-label="%s">\n'
        '      <rect class="node-box" x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
        'rx="2.2" fill="%s" stroke="%s"/>\n'
        '      <text class="node-label" text-anchor="middle">%s</text>\n'
        '    </g>\n'
    ) % (n["id"], n["id"], n["type"], esc(n.get("group") or ""), n["layer"],
         esc(n["label"]), n["x"], n["y"], n["w"], n["h"], fill, stroke,
         "".join(tspans))


def _edge(e: dict) -> str:
    colour = GLYPH_COLOR.get(e["polarity"], GLYPH_COLOR["neutral"])
    marker = ' marker-end="url(#arrow)"' if e["glyph"] == "arrow" else ""
    if e["kind"] == "sibling":
        d = "M %.2f %.2f L %.2f %.2f" % (e["x1"], e["y1"], e["x2"], e["y2"])
    else:
        # Gentle S curve keeps the run clear of box corners.
        mx = (e["x1"] + e["x2"]) / 2.0
        d = "M %.2f %.2f C %.2f %.2f, %.2f %.2f, %.2f %.2f" % (
            e["x1"], e["y1"], mx, e["y1"], mx, e["y2"], e["x2"], e["y2"])
    extra = ""
    if e["glyph"] == "tee":
        # Inhibition bar drawn as a short perpendicular segment at the target.
        dx, dy = e["x2"] - e["x1"], e["y2"] - e["y1"]
        ln = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        px, py = -dy / ln * 2.6, dx / ln * 2.6
        extra = ('      <path d="M %.2f %.2f L %.2f %.2f" stroke="%s" '
                 'stroke-width="1.1"/>\n'
                 % (e["x2"] - px, e["y2"] - py, e["x2"] + px, e["y2"] + py, colour))
    if e["glyph"] == "contain":
        extra += ('      <rect x="%.2f" y="%.2f" width="0" height="0" '
                  'data-note="containment"/>\n' % (e["x2"], e["y2"]))
    label = e["predicate"].replace("_", " ")
    return (
        '    <g id="edge-%s" class="edge" data-relation-id="%s" data-from="%s" '
        'data-to="%s" data-predicate="%s" data-polarity="%s" data-glyph="%s">\n'
        '      <path class="edge-path" d="%s" fill="none" stroke="%s" '
        'stroke-width="1.0"%s/>\n'
        '%s'
        '      <text class="edge-label" x="%.2f" y="%.2f" text-anchor="middle">%s</text>\n'
        '    </g>\n'
    ) % (e["id"], e["id"], e["from"], e["to"], esc(e["predicate"]),
         e["polarity"], e["glyph"], d, colour, marker, extra,
         e["label_x"], e["label_y"], esc(label))


def _legend(layout: dict, x: float, y: float) -> str:
    rows = layout["legend"]
    if not rows:
        return ""
    parts = ['  <g id="layer-legend" class="legend" data-role="legend">\n',
             '    <text class="title" x="%.2f" y="%.2f">Legend</text>\n' % (x, y)]
    yy = y + 4.6
    for item in rows:
        if item["kind"] == "relation":
            colour = GLYPH_COLOR.get(item["polarity"], GLYPH_COLOR["neutral"])
            marker = ' marker-end="url(#arrow)"' if item["glyph"] == "arrow" else ""
            parts.append(
                '    <g data-legend-kind="relation" data-key="%s">\n'
                '      <path d="M %.2f %.2f L %.2f %.2f" stroke="%s" stroke-width="1.0"%s/>\n'
                '      <text class="legend-label" x="%.2f" y="%.2f">%s</text>\n'
                '    </g>\n' % (esc(item["label"]), x, yy - 1.2, x + 9, yy - 1.2,
                               colour, marker, x + 12, yy,
                               esc(item["label"].replace("_", " "))))
        else:
            fill = TYPE_FILL.get(item["label"], TYPE_FILL["entity"])
            stroke = TYPE_STROKE.get(item["label"], TYPE_STROKE["entity"])
            parts.append(
                '    <g data-legend-kind="entity_type" data-key="%s">\n'
                '      <rect x="%.2f" y="%.2f" width="7" height="5" rx="1.2" '
                'fill="%s" stroke="%s" stroke-width="0.8"/>\n'
                '      <text class="legend-label" x="%.2f" y="%.2f">%s</text>\n'
                '    </g>\n' % (esc(item["label"]), x, yy - 4.2, fill, stroke,
                               x + 10, yy, esc(item["label"])))
        yy += 6.4
    parts.append("  </g>\n")
    return "".join(parts)


def render(layout: dict, out_path: Path) -> dict:
    c = layout["canvas"]
    w, h = c["width_mm"], c["height_mm"]
    fig = layout.get("figure") or {}
    title = fig.get("caption") or fig.get("id") or ""

    # Legend is placed in the gutter right of the tallest column when it fits,
    # otherwise below the content. Placement is recorded for the preview.
    nodes = layout["nodes"]
    right_edge = max((n["x"] + n["w"] for n in nodes), default=0.0)
    bottom = max((n["y"] + n["h"] for n in nodes), default=0.0)
    legend_rows = max(1, len(layout["legend"]))
    legend_h = 6.0 + legend_rows * 6.4
    if right_edge + 42.0 <= w - c["margin_mm"]:
        lx, ly = right_edge + 8.0, c["margin_mm"] + 4.0
    else:
        lx, ly = c["margin_mm"] + 1.0, bottom + 8.0
        if ly + legend_h > h:
            h = ly + legend_h + c["margin_mm"]
            c["height_mm"] = r2(h)

    body = [
        '<?xml version="1.0" encoding="UTF-8"?>\n',
        '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
        'width="%.2fmm" height="%.2fmm" viewBox="0 0 %.2f %.2f" '
        'data-schema="diagram-svg/v1" data-case="%s" '
        'data-units="mm" shape-rendering="geometricPrecision">\n'
        % (w, h, w, h, esc(str(layout.get("case_id") or ""))),
        _defs(),
    ]
    if title:
        body.append('  <g id="layer-title" class="figure-title">\n')
        body.append('    <text class="title" x="%.2f" y="%.2f">%s</text>\n'
                    % (c["margin_mm"], c["margin_mm"] - 2.0, esc(title)))
        body.append("  </g>\n")
    body.append('  <g id="layer-edges" class="edges">\n')
    body.extend(_edge(e) for e in layout["edges"])
    body.append("  </g>\n")
    body.append('  <g id="layer-nodes" class="nodes">\n')
    body.extend(_node(n) for n in nodes)
    body.append("  </g>\n")
    body.append(_legend(layout, lx, ly))
    body.append("</svg>\n")

    svg = "".join(body)
    write_text(out_path, svg)
    return {
        "path": str(out_path),
        "bytes": len(svg.encode("utf-8")),
        "width_mm": r2(w), "height_mm": r2(h),
        "legend_placed": "right" if lx > right_edge else "below",
        "sha256": hashlib.sha256(svg.encode("utf-8")).hexdigest(),
        "text_nodes": svg.count("<text"),
        "groups": svg.count('<g id="'),
    }


if __name__ == "__main__":
    import argparse

    from extract import extract
    from ingest import normalise
    from layout import build

    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    c = normalise(Path(a.input), Path(a.work))
    led = extract(c, Path(a.work))
    lay = build(c, led, Path(a.work))
    out = Path(a.out) / "figure.svg"
    info = render(lay, out)
    print('{"stage": "svg", "path": "figure.svg", "bytes": %d, "text_nodes": %d}'
          % (info["bytes"], info["text_nodes"]))
