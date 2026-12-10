"""Stage 4 - svg source: emit an editable, layered single-page SVG.

Design rules that make the file genuinely editable (not a picture):
  * every label stays a <text> node with a real font stack; never outlined
  * each panel / point / datum is a <g id=...> with data-* provenance:
    panel role, source quote hash, data column+row+value for bars
  * layers are explicit <g id="layer-*"> groups: panels, flow, points, data,
    legend, so an editor can restyle one layer without touching the others
  * units are millimetres with a matching viewBox, so scaling is lossless

The same layout dict feeds svg_edit, export_pdf and export_png, so every
product agrees panel for panel.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from _common import esc, fmt_unit, r2, write_text
from layout import LABEL_PT, TITLE_PT, PANEL_TITLE_PT

FONT_STACK = ("'Helvetica Neue', Helvetica, Arial, 'Noto Sans', "
              "'Noto Sans CJK SC', 'Microsoft YaHei', 'PingFang SC', "
              "'WenQuanYi Micro Hei', sans-serif")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _defs() -> str:
    return """  <defs>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 0 L 10 5 L 0 10 z" fill="context-stroke"/>
    </marker>
    <style type="text/css"><![CDATA[
      text { font-family: %s; }
      .ga-title { font-size: %.1fpx; font-weight: 700; fill: #10161B; }
      .panel-title { font-size: %.1fpx; font-weight: 700; }
      .point-label { font-size: %.1fpx; fill: #1B2126; }
      .datum-label { font-size: %.1fpx; fill: #1B2126; }
      .value-label { font-size: 6.2px; fill: #17324D; font-weight: 600; }
      .legend-label { font-size: 6.6px; fill: #1B2126; }
      .note-label { font-size: 6.2px; fill: #4A5560; }
    ]]></style>
  </defs>
""" % (FONT_STACK, TITLE_PT, PANEL_TITLE_PT, LABEL_PT, LABEL_PT)


def _panel(p: dict) -> str:
    return (
        '    <g id="panel-%s" class="panel" data-panel-id="%s" '
        'data-role="%s" data-label="%s">\n'
        '      <rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="2.4" '
        'fill="%s" stroke="%s" stroke-width="1.0"/>\n'
        '    </g>\n'
    ) % (p["id"], p["id"], p["role"], esc(p["label"]),
         p["x"], p["y"], p["w"], p["h"], p["fill"], p["stroke"])


def _header(n: dict) -> str:
    cx = n["x"] + 3.0
    cy = n["y"] + n["h"] - 2.6
    return (
        '    <g id="node-%s" class="panel-header" data-panel-id="%s" '
        'data-role="%s" data-label="%s">\n'
        '      <rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="2.0" '
        'fill="%s" stroke="%s" stroke-width="0.6"/>\n'
        '      <text class="panel-title" x="%.2f" y="%.2f" fill="#FFFFFF">%s</text>\n'
        '    </g>\n'
    ) % (n["id"], n["id"].replace("-H", ""), n.get("role", ""), esc(n["label"]),
         n["x"], n["y"], n["w"], n["h"], n["fill"], n["stroke"],
         cx, cy, esc(n["label"]))


def _point(n: dict) -> str:
    line_h = LABEL_PT * 0.3528 * 1.28
    total = len(n["lines"]) * line_h
    y0 = n["y"] + (n["h"] - total) / 2.0 + line_h * 0.82
    tspans = []
    for i, ln in enumerate(n["lines"]):
        tspans.append('<tspan x="%.2f" y="%.2f">%s</tspan>'
                      % (n["x"] + 1.5, y0 + i * line_h, esc(ln)))
    h = _sha(n.get("source_quote") or n["label"])
    return (
        '    <g id="node-%s" class="point" data-point-id="%s" data-role="%s" '
        'data-source-hash="%s" data-kind="%s" data-label="%s">\n'
        '      <rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="1.6" '
        'fill="%s" stroke="%s" stroke-width="0.6"/>\n'
        '      <text class="point-label">%s</text>\n'
        '    </g>\n'
    ) % (n["id"], n["id"], n.get("role", ""), h, n.get("point_kind", "statement"),
         esc(n["label"]), n["x"], n["y"], n["w"], n["h"],
         n["fill"], n["stroke"], "".join(tspans))


def _datum(n: dict) -> str:
    val = n.get("value")
    unit = n.get("unit") or ""
    valtxt = fmt_unit(val, unit) if isinstance(val, (int, float)) else str(val or "")
    src = " | ".join(x for x in (n.get("source_file"),
                     ("%s!%s" % (n.get("column"), n.get("row")))
                     if n.get("column") else "") if x)
    return (
        '    <g id="node-%s" class="datum" data-datum-id="%s" '
        'data-value="%s" data-unit="%s" data-source="%s" data-label="%s">\n'
        '      <rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="1.0" '
        'fill="%s" stroke="%s" stroke-width="0.6"/>\n'
        '      <text class="datum-label" x="%.2f" y="%.2f">%s</text>\n'
        '      <text class="value-label" x="%.2f" y="%.2f">%s</text>\n'
        '    </g>\n'
    ) % (n["id"], n["id"], esc(str(val)), esc(unit), esc(src), esc(n["label"]),
         n["x"], n["y"], n["w"], n["h"], n["fill"], n["stroke"],
         n["x"] + n["w"] + 2.0, n["y"] + n["h"] - 1.0, esc(n["label"]),
         n["x"] + n["w"] + 2.0, n["y"] + n["h"] - 1.0, esc(valtxt))


def _flow(e: dict) -> str:
    return (
        '    <g id="edge-%s" class="flow" data-relation-id="%s" data-from="%s" '
        'data-to="%s" data-predicate="%s">\n'
        '      <path d="M %.2f %.2f L %.2f %.2f" fill="none" stroke="#5A6672" '
        'stroke-width="1.1" marker-end="url(#arrow)"/>\n'
        '    </g>\n'
    ) % (e["id"], e["id"], e["from"], e["to"], esc(e["predicate"]),
         e["x1"], e["y1"], e["x2"], e["y2"])


def _legend(layout: dict, lx: float, ly: float) -> str:
    rows = layout["legend"]
    if not rows:
        return ""
    parts = ['  <g id="layer-legend" class="legend" data-role="legend">\n',
             '    <text class="legend-label" x="%.2f" y="%.2f" '
             'font-weight="700">Legend</text>\n' % (lx, ly)]
    yy = ly + 4.6
    for item in rows:
        parts.append(
            '    <g data-legend-kind="%s" data-key="%s">\n'
            '      <rect x="%.2f" y="%.2f" width="6.5" height="4.2" rx="1.0" '
            'fill="%s" stroke="%s" stroke-width="0.6"/>\n'
            '      <text class="legend-label" x="%.2f" y="%.2f">%s</text>\n'
            '    </g>\n'
            % (item["kind"], esc(item["label"]), lx, yy - 3.6,
               item["fill"], item["stroke"], lx + 8.5, yy,
               esc(item["label"].replace("_", " ").replace("panel_role:",""))))
        yy += 6.2
    note = (layout.get("data_band") or {}).get("scale_note") or ""
    if note:
        parts.append('    <text class="note-label" x="%.2f" y="%.2f">%s</text>\n'
                     % (lx, yy + 1.0, esc(note)))
    parts.append("  </g>\n")
    return "".join(parts)


def render(layout: dict, out_path: Path) -> dict:
    c = layout["canvas"]
    w, h = c["width_mm"], c["height_mm"]
    title = layout.get("title") or ""

    body = [
        '<?xml version="1.0" encoding="UTF-8"?>\n',
        '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
        'width="%.2fmm" height="%.2fmm" viewBox="0 0 %.2f %.2f" '
        'data-schema="graphical-abstract-svg/v1" data-case="%s" '
        'data-units="mm" shape-rendering="geometricPrecision">\n'
        % (w, h, w, h, esc(str(layout.get("case_id") or ""))),
        _defs(),
    ]
    if title:
        body.append('  <g id="layer-title" class="figure-title">\n')
        body.append('    <text class="ga-title" x="%.2f" y="%.2f">%s</text>\n'
                    % (c["margin_mm"], c["margin_mm"] + 8.0, esc(title)))
        body.append("  </g>\n")

    body.append('  <g id="layer-panels" class="panels">\n')
    body.extend(_panel(p) for p in layout["panels"])
    body.append("  </g>\n")

    body.append('  <g id="layer-flow" class="flow">\n')
    body.extend(_flow(e) for e in layout["edges"])
    body.append("  </g>\n")

    body.append('  <g id="layer-points" class="points">\n')
    body.extend(_header(n) for n in layout["nodes"] if n["type"] == "header")
    body.extend(_point(n) for n in layout["nodes"] if n["type"] == "point")
    body.append("  </g>\n")

    body.append('  <g id="layer-data" class="data">\n')
    body.extend(_datum(n) for n in layout["nodes"] if n["type"] == "datum")
    body.append("  </g>\n")

    # Legend sits in the right portion of the bottom band.
    band = layout.get("data_band") or {}
    lx = c["margin_mm"] + (w - 2 * c["margin_mm"]) * 0.66
    ly = band.get("top_mm", h - 50.0) + 8.0
    body.append(_legend(layout, lx, ly))
    body.append("</svg>\n")

    svg = "".join(body)
    write_text(out_path, svg)
    return {
        "path": str(out_path),
        "bytes": len(svg.encode("utf-8")),
        "width_mm": r2(w), "height_mm": r2(h),
        "sha256": hashlib.sha256(svg.encode("utf-8")).hexdigest(),
        "text_nodes": svg.count("<text"),
        "groups": svg.count('<g id="'),
        "provenance_attrs": svg.count("data-"),
    }


if __name__ == "__main__":
    import argparse
    from ingest import normalise
    from panels import build as build_panels
    from layout import build as build_layout
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    c = normalise(Path(a.input), Path(a.work))
    p = build_panels(c, Path(a.work))
    lay = build_layout(c, p, {}, Path(a.work))
    out = Path(a.out) / "figure.svg"
    info = render(lay, out)
    print('{"stage":"svg","bytes":%d,"text_nodes":%d}'
          % (info["bytes"], info["text_nodes"]))
