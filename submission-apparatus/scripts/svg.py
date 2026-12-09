"""Stage 4 - editable layered SVG source.

Every drawn item is a <g id> carrying data-* provenance; text stays as
<text>/<tspan>, zones are separate layers, and a numbered step gets a visible
badge. The same layout dict drives svg_edit, PDF and PNG export.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from _common import esc, r2, write_text
from ontology import ENTITY_TYPES

FONT_STACK = ("'Helvetica Neue', Helvetica, Arial, 'Noto Sans', "
              "'Noto Sans CJK SC', 'Microsoft YaHei', 'PingFang SC', "
              "'WenQuanYi Micro Hei', sans-serif")
EFFECT_COLOR = {
    "material_flow": "#1565C0", "connection": "#546E7A",
    "energy": "#EF6C00", "signal": "#6A1B9A", "sequence": "#1D5FA8",
    "dependency": "#5E35B1", "containment": "#7B8A97",
    "recycling": "#00838F", "stop": "#B3261E",
}
GLYPH_COLOR = {"positive": "#1B6B3A", "negative": "#B3261E", "neutral": "#3F5566"}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _defs() -> str:
    return """  <defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5"
            markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="context-stroke"/>
    </marker>
    <marker id="loop" viewBox="0 0 10 10" refX="9" refY="5"
            markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="context-stroke"/>
    </marker>
    <style type="text/css"><![CDATA[
      text { font-family: %s; }
      .node-label { font-size: 8px; fill: #16202A; }
      .step-badge { font-size: 6.2px; font-weight: 700; fill: #FFFFFF; }
      .edge-label { font-size: 6.3px; fill: #3A444C; }
      .legend-label { font-size: 7px; fill: #1B2126; }
      .zone-label { font-size: 7px; fill: #6B7480; }
      .title { font-size: 9px; font-weight: 600; fill: #10161B; }
    ]]></style>
  </defs>
""" % FONT_STACK


def _zones(layout: dict) -> str:
    parts = []
    for b in layout.get("zones", []):
        parts.append(
            '    <g id="band-%s" class="zone-band" data-zone="%s" '
            'data-zone-order="%d">\n'
            '      <rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
            'fill="%s" stroke="#E3E7EC" stroke-width="0.5" rx="2"/>\n'
            '      <text class="zone-label" x="%.2f" y="%.2f">%s</text>\n'
            '    </g>\n'
            % (esc(str(b["key"])), esc(str(b["key"])), b["order"],
               layout["canvas"]["margin_mm"], b["y"],
               layout["canvas"]["width_mm"] - 2 * layout["canvas"]["margin_mm"],
               b["h"], b.get("fill") or "#F7F8FA",
               layout["canvas"]["margin_mm"] + 1.5, b["y"] + 4.2,
               esc(b["label"])))
    return "".join(parts)


def _shape(n: dict) -> str:
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    meta = ENTITY_TYPES.get(n["type"], ENTITY_TYPES["entity"])
    fill, stroke, shape = meta[0], meta[1], meta[2]
    if shape == "ellipse":
        return ('      <ellipse class="node-box" cx="%.2f" cy="%.2f" rx="%.2f" '
                'ry="%.2f" fill="%s" stroke="%s" stroke-width="0.9"/>\n'
                % (x + w / 2, y + h / 2, w / 2, h / 2, fill, stroke))
    if shape == "hexagon":
        cut = min(4.0, w / 4.0)
        pts = "%.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f" % (
            x + cut, y, x + w - cut, y, x + w, y + h / 2,
            x + w - cut, y + h, x + cut, y + h, x, y + h / 2)
        return ('      <polygon class="node-box" points="%s" fill="%s" '
                'stroke="%s" stroke-width="0.9"/>\n' % (pts, fill, stroke))
    rx = 3.2 if shape == "round" else 0.8
    return ('      <rect class="node-box" x="%.2f" y="%.2f" width="%.2f" '
            'height="%.2f" rx="%.1f" fill="%s" stroke="%s" stroke-width="0.9"/>\n'
            % (x, y, w, h, rx, fill, stroke))


def _node(n: dict) -> str:
    cx = n["x"] + n["w"] / 2.0
    line_h = 8 * 0.3528 * 1.32
    total = len(n["lines"]) * line_h
    y0 = n["y"] + (n["h"] - total) / 2.0 + line_h * 0.78
    tspans = "".join('<tspan x="%.2f" y="%.2f">%s</tspan>'
                     % (cx, y0 + i * line_h, esc(ln))
                     for i, ln in enumerate(n["lines"]))
    badge = ""
    if n.get("step") is not None:
        bx, by = n["x"] + 1.0, n["y"] + 1.0
        badge = (
            '      <circle class="step-badge-circle" cx="%.2f" cy="%.2f" '
            'r="3.2" fill="#1D5FA8"/>\n'
            '      <text class="step-badge" x="%.2f" y="%.2f" '
            'text-anchor="middle">%s</text>\n'
            % (bx + 3.2, by + 3.2, bx + 3.2, by + 4.4, int(n["step"])))
    zone_src = "declared" if not n.get("zone_inferred") else "inferred"
    return (
        '    <g id="node-%s" class="node" data-entity-id="%s" data-type="%s" '
        'data-zone="%s" data-zone-source="%s" data-step="%s" '
        'data-aliases="%s" data-label="%s">\n'
        '%s%s'
        '      <text class="node-label" text-anchor="middle">%s</text>\n'
        '    </g>\n'
        % (n["id"], n["id"], n["type"], esc(str(n.get("zone") or "")),
           zone_src, n.get("step") if n.get("step") is not None else "",
           esc("|".join(n.get("aliases") or [])), esc(n["label"]),
           badge, _shape(n), tspans))


def _edge_path(e: dict) -> tuple[str, str]:
    colour = EFFECT_COLOR.get(e["effect"], GLYPH_COLOR["neutral"])
    glyph = e["glyph"]
    if e["kind"] == "feedback":
        d = ("M %.2f %.2f L %.2f %.2f L %.2f %.2f L %.2f %.2f"
             % (e["x1"], e["y1"], e["gx"], e["y1"],
                e["gx"], e["y2"], e["x2"], e["y2"]))
    elif e["kind"] == "sibling":
        d = "M %.2f %.2f L %.2f %.2f" % (e["x1"], e["y1"], e["x2"], e["y2"])
    else:
        mx = (e["x1"] + e["x2"]) / 2.0
        d = ("M %.2f %.2f C %.2f %.2f, %.2f %.2f, %.2f %.2f"
             % (e["x1"], e["y1"], mx, e["y1"], mx, e["y2"], e["x2"], e["y2"]))
    marker = ' marker-end="url(#arrow)"' if glyph in ("arrow", "loop", "dashed") else ""
    extra = ""
    dash = ' stroke-dasharray="2.6,1.7"' if glyph in ("dashed", "loop") else ""
    if glyph == "tee":
        dx, dy = e["x2"] - e["x1"], e["y2"] - e["y1"]
        ln = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        px, py = -dy / ln * 2.6, dx / ln * 2.6
        extra = ('      <path d="M %.2f %.2f L %.2f %.2f" stroke="%s" '
                 'stroke-width="1.3"/>\n'
                 % (e["x2"] - px, e["y2"] - py, e["x2"] + px, e["y2"] + py, colour))
    elif glyph == "contain":
        extra = ('      <circle cx="%.2f" cy="%.2f" r="1.1" fill="none" '
                 'stroke="%s" stroke-width="1.0"/>\n' % (e["x2"], e["y2"], colour))
    elif glyph == "line":
        extra = ('      <circle cx="%.2f" cy="%.2f" r="1.1" fill="%s"/>\n'
                 % (e["x2"], e["y2"], colour))
    path = ('      <path class="edge-path" d="%s" fill="none" stroke="%s" '
            'stroke-width="1.05"%s%s/>\n' % (d, colour, dash, marker))
    return path, extra


def _edge(e: dict) -> str:
    path, extra = _edge_path(e)
    label = e["predicate"].replace("_", " ")
    if e.get("condition"):
        label += " [%s]" % e["condition"]
    fb = ' feedback="true"' if e.get("feedback") else ""
    return (
        '    <g id="edge-%s" class="edge" data-relation-id="%s" data-from="%s" '
        'data-to="%s" data-predicate="%s" data-effect="%s" data-glyph="%s" '
        'data-direction="%s" data-evidence="%s"%s>\n'
        '%s%s'
        '      <text class="edge-label" x="%.2f" y="%.2f" '
        'text-anchor="middle">%s</text>\n'
        '    </g>\n'
        % (e["id"], e["id"], e["from"], e["to"], esc(e["predicate"]),
           esc(e["effect"]), e["glyph"], e["direction"],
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
            colour = EFFECT_COLOR.get(item.get("effect"), GLYPH_COLOR["neutral"])
            glyph = item["glyph"]
            marker = (' marker-end="url(#arrow)"'
                      if glyph in ("arrow", "loop", "dashed") else "")
            dash = ' stroke-dasharray="2.6,1.7"' if glyph in ("dashed", "loop") else ""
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
            if shape == "ellipse":
                sw = ('      <ellipse cx="%.2f" cy="%.2f" rx="3.5" ry="2.4" '
                      'fill="%s" stroke="%s" stroke-width="0.8"/>\n'
                      % (x + 3.5, yy - 1.2, fill, stroke))
            else:
                sw = ('      <rect x="%.2f" y="%.2f" width="7" height="4.8" '
                      'rx="%.1f" fill="%s" stroke="%s" stroke-width="0.8"/>\n'
                      % (x, yy - 3.6, 0.8 if shape == "round" else 0.2,
                         fill, stroke))
            parts.append(
                '    <g data-legend-kind="entity_type" data-key="%s">\n%s'
                '      <text class="legend-label" x="%.2f" y="%.2f">%s</text>\n'
                '    </g>\n'
                % (esc(item["label"]), sw, x + 10, yy, esc(item["label"])))
        else:
            fill = "#FAFAFA"
            for b in layout.get("zones", []):
                if b["key"] == item.get("key"):
                    fill = b.get("fill") or fill
                    break
            parts.append(
                '    <g data-legend-kind="zone" data-key="%s">\n'
                '      <rect x="%.2f" y="%.2f" width="7" height="4.8" '
                'fill="%s" stroke="#E3E7EC" stroke-width="0.6"/>\n'
                '      <text class="legend-label" x="%.2f" y="%.2f">%s</text>\n'
                '    </g>\n'
                % (esc(str(item.get("key") or "")), x, yy - 3.6, fill,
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
    legend_h = 6.0 + max(1, len(layout["legend"])) * 6.2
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
        'data-schema="apparatus-svg/v1" data-case="%s" '
        'data-units="mm" shape-rendering="geometricPrecision">\n'
        % (w, h, w, h, esc(str(layout.get("case_id") or ""))),
        _defs(),
    ]
    if title:
        body.append('  <g id="layer-title" class="figure-title">\n')
        body.append('    <text class="title" x="%.2f" y="%.2f">%s</text>\n'
                    % (c["margin_mm"], c["margin_mm"] - 2.0, esc(title)))
        body.append("  </g>\n")
    body.append('  <g id="layer-zones" class="zones">\n')
    body.append(_zones(layout))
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
        "step_badges": svg.count('class="step-badge"'),
        "zones": len(layout.get("zones", [])),
        "glyphs": {g: sum(1 for e in layout["edges"] if e["glyph"] == g)
                   for g in sorted({e["glyph"] for e in layout["edges"]})},
    }
