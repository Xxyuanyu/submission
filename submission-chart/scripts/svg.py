"""Stage 5 - svg: emit an editable, layered, source-traceable SVG chart.

Editability rules:
  * every axis label, tick, title and legend entry is a real <text> (never a path)
  * every glyph is a <g id="glyph-.."> carrying data-source-cell, data-row,
    data-column, data-value, data-series and data-unit attributes, so the figure
    itself -- not a sidecar -- documents where each mark came from
  * layers are explicit <g id="layer-.."> groups for axes / grid / data / legend
  * mm units with a matching viewBox make scaling lossless
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from _common import esc, r2, write_text

FONT_STACK = ("'Helvetica Neue', Helvetica, Arial, 'Noto Sans', "
              "'Noto Sans CJK SC', 'Microsoft YaHei', 'PingFang SC', "
              "'WenQuanYi Micro Hei', sans-serif")


def _defs() -> str:
    return """  <defs>
    <style type="text/css"><![CDATA[
      text { font-family: %s; }
      .title { font-size: 7.4px; font-weight: 600; fill: #10161B; }
      .axis-label { font-size: 6.4px; fill: #2A333B; }
      .tick { font-size: 5.8px; fill: #4A5560; }
      .legend-label { font-size: 6px; fill: #1B2126; }
      .grid { stroke: #DDE3E8; stroke-width: 0.4; }
      .axis-line { stroke: #5A6672; stroke-width: 0.7; }
    ]]></style>
  </defs>
""" % FONT_STACK


def _grid(model: dict) -> str:
    p, y = model["plot"], model["y"]
    out = []
    for t in y["ticks"]:
        yy = t["ypix"]
        out.append('    <line class="grid" x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f"/>'
                   % (p["x"], yy, p["x"] + p["w"], yy))
    return "\n".join(out) + "\n"


def _axes(model: dict) -> str:
    p, x, y = model["plot"], model["x"], model["y"]
    out = [
        '    <line class="axis-line" x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f"/>\n'
        % (p["x"], p["y"] + p["h"], p["x"] + p["w"], p["y"] + p["h"]),
        '    <line class="axis-line" x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f"/>\n'
        % (p["x"], p["y"], p["x"], p["y"] + p["h"]),
    ]
    for t in y["ticks"]:
        out.append('    <text class="tick" x="%.2f" y="%.2f" text-anchor="end">%s</text>\n'
                   % (p["x"] - 2.0, t["ypix"] + 1.8, esc(t["label"])))
    n = max(1, len(x["categories"]))
    gw = p["w"] / n
    show_every = 1 if n <= 14 else 2
    for i, cat in enumerate(x["categories"]):
        if i % show_every:
            continue
        cx = p["x"] + gw * (i + 0.5)
        out.append('    <text class="tick" x="%.2f" y="%.2f" text-anchor="middle">%s</text>\n'
                   % (cx, p["y"] + p["h"] + 4.2, esc(cat)))
    yl = y["label"] + ((" (" + y["unit"] + ")") if y["unit"] else "")
    xl = x["label"] + ((" (" + x["unit"] + ")") if x["unit"] else "")
    out.append('    <text class="axis-label" x="%.2f" y="%.2f" text-anchor="middle" '
               'transform="rotate(-90 %.2f %.2f)">%s</text>\n'
               % (4.5, p["y"] + p["h"] / 2, 4.5, p["y"] + p["h"] / 2, esc(yl)))
    out.append('    <text class="axis-label" x="%.2f" y="%.2f" text-anchor="middle">%s</text>\n'
               % (p["x"] + p["w"] / 2, H_BOTTOM, esc(xl)))
    return "".join(out)


H_BOTTOM = 118.0 - 2.0


def _glyph(g: dict, model: dict) -> str:
    attrs = ('data-source-cell="%s" data-row="%d" data-column="%s" '
             'data-value="%s" data-series="%s" data-unit="%s" data-kind="%s"'
             % (esc(g.get("value_cell", "")), int(g.get("row", 0)),
                esc(g.get("series", "")), g.get("value", 0),
                esc(g.get("series", "")), esc(g.get("unit", "")),
                esc(g.get("kind", ""))))
    parts = ['    <g id="glyph-%s" class="glyph" %s>\n' % (g["id"], attrs)]
    geom = g["geom"]
    if g["kind"] in ("bar", "cell"):
        parts.append('      <rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" '
                     'fill="%s" fill-opacity="0.88" stroke="%s" stroke-width="0.45"/>\n'
                     % (geom["x"], geom["y"], geom["w"], geom["h"],
                        g["color"], g["color"]))
        if g["kind"] == "bar" and geom["h"] >= 6:
            parts.append('      <text class="tick" x="%.2f" y="%.2f" text-anchor="middle">%s</text>\n'
                         % (geom["x"] + geom["w"] / 2, geom["y"] - 1.2,
                            esc("%g" % g["value"])))
    elif g["kind"] == "point":
        parts.append('      <circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s" '
                     'stroke="#FFFFFF" stroke-width="0.5"/>\n'
                     % (geom["cx"], geom["cy"], geom["r"], g["color"]))
    err = g.get("error")
    if err and g["kind"] in ("bar", "point"):
        if g["kind"] == "bar":
            cx = geom["x"] + geom["w"] / 2
            top = geom["y"]
            span = err["value"] / (model_scale(model) or 1.0) * model["plot"]["h"]
        else:
            cx, top = geom["cx"], geom["cy"]
            span = err["value"] / (model_scale(model) or 1.0) * model["plot"]["h"]
        parts.append('      <g class="error-bar" data-error-cell="%s" data-error-value="%s">\n'
                     % (esc(err["source_cells"][0] if err.get("source_cells") else ""),
                        err["value"]))
        parts.append('        <line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" '
                     'stroke="#2A333B" stroke-width="0.6"/>\n'
                     % (cx, top - span, cx, top + span))
        parts.append('        <line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" '
                     'stroke="#2A333B" stroke-width="0.6"/>\n'
                     % (cx - 1.6, top - span, cx + 1.6, top - span))
        parts.append('        <line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" '
                     'stroke="#2A333B" stroke-width="0.6"/>\n'
                     % (cx - 1.6, top + span, cx + 1.6, top + span))
        parts.append('      </g>\n')
    parts.append("    </g>\n")
    return "".join(parts)


def model_scale(model: dict) -> float:
    y = model.get("y") or {}
    return float(y.get("max", 1)) - float(y.get("min", 0)) or 1.0


def _legend(model: dict) -> str:
    if not model.get("legend"):
        return ""
    p = model["plot"]
    out = ['  <g id="layer-legend" class="legend" data-role="legend">\n',
           '    <text class="legend-label" x="%.2f" y="%.2f" font-weight="600">Legend</text>\n'
           % (p["x"] + p["w"] - 34, p["y"] - 3.0)]
    yy = p["y"] + 1.6
    for item in model["legend"]:
        out.append('    <g data-legend-column="%s">\n'
                   '      <rect x="%.2f" y="%.2f" width="4" height="3" fill="%s"/>\n'
                   '      <text class="legend-label" x="%.2f" y="%.2f">%s</text>\n'
                   '    </g>\n'
                   % (esc(item["column"]), p["x"] + p["w"] - 34, yy - 2.4,
                      item["color"], p["x"] + p["w"] - 28, yy, esc(item["name"])))
        yy += 4.6
    out.append("  </g>\n")
    return "".join(out)


def render(model: dict, out_path: Path) -> dict:
    c = model["canvas"]
    w, h = c["width_mm"], c["height_mm"]
    body = [
        '<?xml version="1.0" encoding="UTF-8"?>\n',
        '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
        'width="%.2fmm" height="%.2fmm" viewBox="0 0 %.2f %.2f" '
        'data-schema="chart-svg/v1" data-case="%s" data-chart-type="%s" '
        'data-source-digest="%s" data-units="mm" shape-rendering="geometricPrecision">\n'
        % (w, h, w, h, esc(str(model.get("case_id") or "")),
           esc(model.get("type", "")), esc((model.get("source") or {}).get("digest", ""))),
        _defs(),
    ]
    if model.get("title"):
        body.append('  <g id="layer-title">\n'
                    '    <text class="title" x="%.2f" y="%.2f">%s</text>\n  </g>\n'
                    % (c["margin_mm"], c["margin_mm"] - 3.0, esc(model["title"])))
    body.append('  <g id="layer-grid" class="grid-layer">\n' + _grid(model) + '  </g>\n')
    body.append('  <g id="layer-axes" class="axis-layer">\n' + _axes(model) + '  </g>\n')
    body.append('  <g id="layer-data" class="data-layer">\n')
    for g in model["glyphs"]:
        if g["kind"] in ("bar", "cell", "point"):
            body.append(_glyph(g, model))
    body.append('  </g>\n')
    body.append(_legend(model))
    body.append('</svg>\n')
    svg = "".join(body)
    write_text(out_path, svg)
    return {
        "path": str(out_path),
        "bytes": len(svg.encode("utf-8")),
        "sha256": hashlib.sha256(svg.encode("utf-8")).hexdigest(),
        "glyphs": len(model["glyphs"]),
        "text_nodes": svg.count("<text"),
        "provenance_attrs": svg.count("data-source-cell="),
    }


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    w = Path(a.work)
    info = render(load_json(w / "chart.json"), Path(a.out) / "figure.svg")
    print('{"stage":"svg","glyphs":%d,"text_nodes":%d,"provenance":%d}'
          % (info["glyphs"], info["text_nodes"], info["provenance_attrs"]))
