"""Stage 4 - svg source: emit an editable, layered biological pathway SVG.

Editability rules (verified by check.py):
  * text stays as <text>/<tspan> with a real font-family; never outlined
  * genes render with font-style="italic" (a named naming-convention rule)
  * each node/edge is a <g id> with data-* provenance (entity id, relation id,
    source span, semantic effect, compartment, evidence strength)
  * explicit layers: layer-bands, layer-edges, layer-nodes, layer-legend, layer-title
  * regulation semantics live in attributes (data-glyph/data-effect/data-polarity)
    so inhibition vs activation can be restyled without redrawing

A single layout dict feeds svg_edit, export_pdf and export_png so all products
agree element for element.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from _common import esc, r2, write_text
from ontology import ENTITY_TYPES

FONT_STACK = ("'Helvetica Neue', Helvetica, Arial, 'Noto Sans', "
              "'Noto Sans CJK SC', 'Microsoft YaHei', 'PingFang SC', "
              "'WenQuanYi Micro Hei', sans-serif")
GLYPH_COLOR = {"negative": "#B3261E", "positive": "#1B6B3A", "neutral": "#3F5566"}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _defs() -> str:
    return """  <defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5"
            markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="context-stroke"/>
    </marker>
    <marker id="diamond" viewBox="0 0 10 10" refX="8" refY="5"
            markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 5 L 5 0 L 10 5 L 5 10 z" fill="context-stroke"/>
    </marker>
    <style type="text/css"><![CDATA[
      text { font-family: %s; }
      .node-label { font-size: 8px; fill: #16202A; }
      .edge-label { font-size: 6.4px; fill: #3A444C; }
      .legend-label { font-size: 7px; fill: #1B2126; }
      .band-label { font-size: 7px; fill: #6B7480; }
      .title { font-size: 9px; font-weight: 600; fill: #10161B; }
      .gene { font-style: italic; }
    ]]></style>
  </defs>
""" % FONT_STACK


def _bands(layout: dict) -> str:
    parts = []
    for b in layout.get("bands", []):
        parts.append(
            '    <g id="band-%s" class="band" data-compartment="%s" '
            'data-band-order="%d">\n'
            '      <rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
            'fill="%s" stroke="#E3E7EC" stroke-width="0.5" rx="2"/>\n'
            '      <text class="band-label" x="%.2f" y="%.2f">%s</text>\n'
            '    </g>\n'
            % (b["key"], b["key"], b["order"],
               layout["canvas"]["margin_mm"], b["y"],
               layout["canvas"]["width_mm"] - 2 * layout["canvas"]["margin_mm"],
               b["h"], b["fill"],
               layout["canvas"]["margin_mm"] + 1.5, b["y"] + 4.2, esc(b["label"])))
    return "".join(parts)


def _shape(n: dict) -> str:
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    shape = n.get("shape") or "round"
    if shape == "ellipse":
        return ('      <ellipse class="node-box" cx="%.2f" cy="%.2f" rx="%.2f" '
                'ry="%.2f" fill="%s" stroke="%s"/>\n'
                % (x + w / 2, y + h / 2, w / 2, h / 2,
                   ENTITY_TYPES.get(n["type"], ENTITY_TYPES["entity"])[0],
                   ENTITY_TYPES.get(n["type"], ENTITY_TYPES["entity"])[1]))
    if shape == "hexagon":
        cut = min(4.0, w / 4.0)
        pts = "%.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f" % (
            x + cut, y, x + w - cut, y, x + w, y + h / 2,
            x + w - cut, y + h, x + cut, y + h, x, y + h / 2)
        return ('      <polygon class="node-box" points="%s" fill="%s" stroke="%s"/>\n'
                % (pts, ENTITY_TYPES.get(n["type"], ENTITY_TYPES["entity"])[0],
                   ENTITY_TYPES.get(n["type"], ENTITY_TYPES["entity"])[1]))
    rx = 4.0 if shape == "round" else 1.0
    return ('      <rect class="node-box" x="%.2f" y="%.2f" width="%.2f" '
            'height="%.2f" rx="%.1f" fill="%s" stroke="%s"/>\n'
            % (x, y, w, h, rx,
               ENTITY_TYPES.get(n["type"], ENTITY_TYPES["entity"])[0],
               ENTITY_TYPES.get(n["type"], ENTITY_TYPES["entity"])[1]))


def _node(n: dict) -> str:
    cx = n["x"] + n["w"] / 2.0
    line_h = 8 * 0.3528 * 1.32
    total = len(n["lines"]) * line_h
    y0 = n["y"] + (n["h"] - total) / 2.0 + line_h * 0.78
    is_gene = bool(n.get("italic"))
    text_class = "node-label gene" if is_gene else "node-label"
    italic_attr = ' font-style="italic"' if is_gene else ""
    tspans = "".join('<tspan x="%.2f" y="%.2f">%s</tspan>'
                     % (cx, y0 + i * line_h, esc(ln))
                     for i, ln in enumerate(n["lines"]))
    conf = "inferred" if n.get("compartment_inferred") else "declared"
    return (
        '    <g id="node-%s" class="node" data-entity-id="%s" data-type="%s" '
        'data-compartment="%s" data-compartment-source="%s" data-layer="%d" '
        'data-species="%s" data-aliases="%s" data-label="%s">\n'
        '%s'
        '      <text class="%s"%s text-anchor="middle">%s</text>\n'
        '    </g>\n'
        % (n["id"], n["id"], n["type"], n.get("compartment") or "",
           conf, n["layer"], esc(n.get("species") or ""),
           esc("|".join(n.get("aliases") or [])), esc(n["label"]),
           _shape(n), text_class, italic_attr, tspans))


def _edge_path(e: dict) -> tuple[str, str]:
    """Return (path d, extra markup) for the relation glyph."""
    colour = GLYPH_COLOR.get(e["polarity"], GLYPH_COLOR["neutral"])
    glyph = e["glyph"]
    if e["kind"] == "feedback":
        gx = e["gx"]
        d = ("M %.2f %.2f L %.2f %.2f L %.2f %.2f L %.2f %.2f"
             % (e["x1"], e["y1"], gx, e["y1"], gx, e["y2"], e["x2"], e["y2"]))
    elif e["kind"] == "sibling":
        d = "M %.2f %.2f L %.2f %.2f" % (e["x1"], e["y1"], e["x2"], e["y2"])
    else:
        mx = (e["x1"] + e["x2"]) / 2.0
        d = ("M %.2f %.2f C %.2f %.2f, %.2f %.2f, %.2f %.2f"
             % (e["x1"], e["y1"], mx, e["y1"], mx, e["y2"], e["x2"], e["y2"]))
    marker = ""
    extra = ""
    dash = ' stroke-dasharray="2.4,1.6"' if glyph == "dashed" else ""
    if glyph == "arrow":
        marker = ' marker-end="url(#arrow)"'
    elif glyph == "diamond":
        marker = ' marker-end="url(#diamond)"'
    elif glyph == "tee":
        dx, dy = e["x2"] - e["x1"], e["y2"] - e["y1"]
        ln = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        px, py = -dy / ln * 2.6, dx / ln * 2.6
        extra = ('      <path d="M %.2f %.2f L %.2f %.2f" stroke="%s" '
                 'stroke-width="1.2"/>\n'
                 % (e["x2"] - px, e["y2"] - py, e["x2"] + px, e["y2"] + py, colour))
    elif glyph == "line":
        extra = ('      <circle cx="%.2f" cy="%.2f" r="1.2" fill="%s"/>\n'
                 % (e["x2"], e["y2"], colour))
    elif glyph == "contain":
        extra = ('      <circle cx="%.2f" cy="%.2f" r="0.9" fill="none" '
                 'stroke="%s"/>\n' % (e["x2"], e["y2"], colour))
    path = ('      <path class="edge-path" d="%s" fill="none" stroke="%s" '
            'stroke-width="1.0"%s%s/>\n' % (d, colour, dash, marker))
    return path, extra


def _edge(e: dict) -> str:
    path, extra = _edge_path(e)
    label = e["predicate"].replace("_", " ")
    if e.get("condition"):
        label += " [%s]" % e["condition"]
    fb = " feedback=\"true\"" if e.get("feedback") else ""
    return (
        '    <g id="edge-%s" class="edge" data-relation-id="%s" data-from="%s" '
        'data-to="%s" data-predicate="%s" data-effect="%s" data-polarity="%s" '
        'data-glyph="%s" data-evidence="%s"%s>\n'
        '%s%s'
        '      <text class="edge-label" x="%.2f" y="%.2f" text-anchor="middle">%s</text>\n'
        '    </g>\n'
        % (e["id"], e["id"], e["from"], e["to"], esc(e["predicate"]),
           esc(e.get("effect") or ""), e["polarity"], e["glyph"],
           esc(e.get("evidence_strength") or ""), fb, path, extra,
           e["label_x"], e["label_y"], esc(label)))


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
            marker = ' marker-end="url(#%s)"' % item["glyph"] \
                if item["glyph"] in ("arrow", "diamond") else ""
            dash = ' stroke-dasharray="2.4,1.6"' if item["glyph"] == "dashed" else ""
            parts.append(
                '    <g data-legend-kind="relation" data-key="%s" data-effect="%s">\n'
                '      <path d="M %.2f %.2f L %.2f %.2f" stroke="%s" '
                'stroke-width="1.0"%s%s/>\n'
                '      <text class="legend-label" x="%.2f" y="%.2f">%s</text>\n'
                '    </g>\n'
                % (esc(item["label"]), esc(item.get("effect") or ""),
                   x, yy - 1.2, x + 9, yy - 1.2, colour, dash, marker,
                   x + 12, yy, esc(item["label"].replace("_", " "))))
        elif item["kind"] == "entity_type":
            meta = ENTITY_TYPES.get(item["label"], ENTITY_TYPES["entity"])
            fill, stroke, shape = meta[0], meta[1], meta[2]
            italic = " gene" if meta[3] else ""
            if shape == "ellipse":
                sw = ('      <ellipse cx="%.2f" cy="%.2f" rx="3.5" ry="2.4" '
                      'fill="%s" stroke="%s" stroke-width="0.8"/>\n'
                      % (x + 3.5, yy - 1.2, fill, stroke))
            elif shape == "hexagon":
                sw = ('      <rect x="%.2f" y="%.2f" width="7" height="4.8" '
                      'fill="%s" stroke="%s" stroke-width="0.8"/>\n'
                      % (x, yy - 3.6, fill, stroke))
            else:
                sw = ('      <rect x="%.2f" y="%.2f" width="7" height="4.8" rx="1.2" '
                      'fill="%s" stroke="%s" stroke-width="0.8"/>\n'
                      % (x, yy - 3.6, fill, stroke))
            parts.append(
                '    <g data-legend-kind="entity_type" data-key="%s">\n%s'
                '      <text class="legend-label%s" x="%.2f" y="%.2f">%s</text>\n'
                '    </g>\n'
                % (esc(item["label"]), sw, italic, x + 10, yy, esc(item["label"])))
        else:
            fill = "#FAFAFA"
            for b in layout.get("bands", []):
                if b["key"] == item.get("key"):
                    fill = b["fill"]
                    break
            parts.append(
                '    <g data-legend-kind="compartment" data-key="%s">\n'
                '      <rect x="%.2f" y="%.2f" width="7" height="4.8" '
                'fill="%s" stroke="#E3E7EC" stroke-width="0.6"/>\n'
                '      <text class="legend-label" x="%.2f" y="%.2f">%s</text>\n'
                '    </g>\n'
                % (esc(item.get("key") or ""), x, yy - 3.6, fill,
                   x + 10, yy, esc(item["label"])))
        yy += 6.2
    parts.append("  </g>\n")
    return "".join(parts)


def render(layout: dict, out_path: Path) -> dict:
    c = layout["canvas"]
    w, h = c["width_mm"], c["height_mm"]
    fig = layout.get("figure") or {}
    title = fig.get("caption") or fig.get("id") or ""
    nodes = layout["nodes"]
    right_edge = max((n["x"] + n["w"] for n in nodes), default=0.0)
    if any(e.get("feedback") for e in layout["edges"]):
        right_edge = max(right_edge, w - c["margin_mm"] - 8.0)
    bottom = max((n["y"] + n["h"] for n in nodes), default=0.0)
    legend_rows = max(1, len(layout["legend"]))
    legend_h = 6.0 + legend_rows * 6.2
    if right_edge + 44.0 <= w - c["margin_mm"]:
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
        'data-schema="pathway-svg/v1" data-case="%s" '
        'data-units="mm" shape-rendering="geometricPrecision">\n'
        % (w, h, w, h, esc(str(layout.get("case_id") or ""))),
        _defs(),
    ]
    if title:
        body.append('  <g id="layer-title" class="figure-title">\n')
        body.append('    <text class="title" x="%.2f" y="%.2f">%s</text>\n'
                    % (c["margin_mm"], c["margin_mm"] - 2.0, esc(title)))
        body.append("  </g>\n")
    body.append('  <g id="layer-bands" class="bands">\n')
    body.append(_bands(layout))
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
        "path": str(out_path), "bytes": len(svg.encode("utf-8")),
        "width_mm": r2(w), "height_mm": r2(h),
        "legend_placed": "right" if lx > right_edge else "below",
        "sha256": hashlib.sha256(svg.encode("utf-8")).hexdigest(),
        "text_nodes": svg.count("<text"), "groups": svg.count('<g id="'),
        "italic_genes": svg.count('class="node-label gene"'),
        "bands": len(layout.get("bands", [])),
        "glyphs": {g: sum(1 for e in layout["edges"] if e["glyph"] == g)
                   for g in sorted({e["glyph"] for e in layout["edges"]})},
    }
