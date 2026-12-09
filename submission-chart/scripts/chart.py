"""Stage 4 - chart: map source cells to graphic glyphs with a two-way index.

This is the scientific core. A glyph's value is read from a *real* source cell;
the glyph never carries an invented number. The forward map (glyph -> cell) and
the reverse index (cell -> glyphs) are both emitted so a reviewer can walk from
any bar/point/cell back to file+column+row, and from any source cell to the
glyph(s) it produced.

Geometry is derived from the same numbers with a documented linear scale, so
value fidelity is machine-checkable: a bar's height re-divides to its value.
"""
from __future__ import annotations

import math
from pathlib import Path

from _common import dump_json, r2, wrap_lines

PALETTE = ["#2F6DA8", "#C0563C", "#2E7D4F", "#7A5AA6", "#B8862B", "#3A8F8F"]
W = 180.0   # canvas width, mm
H = 118.0   # canvas height, mm
MARGIN = 16.0


def _cell(data: dict, cell_id: str) -> dict | None:
    return (data.get("cell_index") or {}).get(cell_id)


def _col_cells(table: dict, col_name: str) -> list[dict]:
    return [c for c in table["cells"]
            if c["column"] == col_name and c["kind"] == "number"]


def _nice_ticks(lo: float, hi: float, target: int = 5) -> tuple[float, float, list[float]]:
    if hi <= lo:
        hi = lo + 1.0
    raw = (hi - lo) / max(1, target)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    for m in (1, 2, 2.5, 5, 10):
        if mag * m >= raw:
            step = mag * m
            break
    else:
        step = mag * 10
    nlo = math.floor(lo / step) * step
    nhi = math.ceil(hi / step) * step
    ticks, v = [], nlo
    while v <= nhi + step * 1e-6:
        ticks.append(r2(v))
        v += step
    return r2(nlo), r2(nhi), ticks


def _table(data: dict, spec: dict) -> dict | None:
    tid = spec.get("table")
    for t in data.get("tables", []):
        if t["id"] == tid:
            return t
    return data["tables"][0] if data.get("tables") else None


def _color(i: int, spec: dict) -> str:
    custom = (spec.get("series") or [])
    if i < len(custom) and custom[i].get("color"):
        return custom[i]["color"]
    return PALETTE[i % len(PALETTE)]


def build(ctx: dict, data: dict, spec: dict, work_dir: Path) -> dict:
    work_dir = Path(work_dir)
    table = _table(data, spec)
    glyphs, reverse = [], {}
    issues = list(data.get("issues") or []) + list(spec.get("notes") or [])
    for s in spec.get("unbound_series", []):
        issues.append({"kind": "unbound_series", "detail": s.get("reason", "unbound")})

    def add_glyph(g: dict) -> None:
        gid = "g%02d" % (len(glyphs) + 1)
        g["id"] = gid
        for cid in g.get("source_cells", []):
            reverse.setdefault(cid, []).append(gid)
        glyphs.append(g)

    if table is None:
        model = {"schema": "chart-model/v1", "case_id": ctx.get("case_id"),
                 "type": spec.get("type"), "canvas": {"width_mm": W, "height_mm": H, "margin_mm": MARGIN},
                 "plot": None, "x": {}, "y": {}, "glyphs": [], "reverse": {},
                 "legend": [], "issues": issues, "empty": True}
        dump_json(work_dir / "chart.json", model)
        return model

    x_name = spec["x"]["column"]
    x_cells = [c for c in table["cells"] if c["column"] == x_name]
    # Category labels: one per data row, blank row -> positional label (documented).
    cats, cat_cells = [], []
    for row in table["rows"]:
        row_cells = [c for c in table["cells"] if c["row"] == row["index"] and c["column"] == x_name]
        c = row_cells[0] if row_cells else None
        if c and c["raw"]:
            cats.append(c["raw"]); cat_cells.append(c["id"])
        else:
            cats.append("row %d" % row["index"]); cat_cells.append(c["id"] if c else "")
            issues.append({"kind": "blank_category", "detail": "row %d has no x label" % row["index"]})

    series = spec.get("series") or []
    all_values = []
    for si, s in enumerate(series):
        col_cells = _col_cells(table, s["column"])
        for c in col_cells:
            if c["number"] is not None:
                all_values.append(c["number"])

    ymin_s = spec["y"].get("min")
    ymax_s = spec["y"].get("max")
    if all_values:
        lo = float(ymin_s) if ymin_s is not None else min(0.0, min(all_values))
        hi = float(ymax_s) if ymax_s is not None else max(all_values)
        if ctype_is_pie := (spec.get("type") == "pie"):
            lo, hi = 0.0, max(all_values) or 1.0
        ylo, yhi, yticks = _nice_ticks(lo, hi)
    else:
        ylo, yhi, yticks = 0.0, 1.0, [0.0, 0.5, 1.0]

    plot = {"x": MARGIN + 14, "y": MARGIN + 6,
            "w": W - 2 * MARGIN - 22, "h": H - 2 * MARGIN - 24}
    ctype = spec.get("type")

    def ypix(v: float) -> float:
        return r2(plot["y"] + plot["h"] - (v - ylo) / (yhi - ylo) * plot["h"])

    n = len(cats) or 1
    ns = max(1, len(series))
    group_w = plot["w"] / n
    bar_w = min(16.0, group_w * 0.72 / ns)

    for si, s in enumerate(series):
        col = s["column"]
        by_row = {c["row"]: c for c in _col_cells(table, col)}
        err_by_row = {}
        if s.get("error_column"):
            err_by_row = {c["row"]: c for c in _col_cells(table, s["error_column"])}
        colour = _color(si, spec)
        for ri, cat in enumerate(cats, start=1):
            c = by_row.get(ri)
            if c is None or c["number"] is None:
                issues.append({"kind": "missing_value", "detail":
                               "%s row %d has no numeric value" % (col, ri)})
                continue
            v = c["number"]
            src = [c["id"]]
            if cat_cells[ri - 1]:
                src.append(cat_cells[ri - 1])
            err = None
            if ri in err_by_row and err_by_row[ri]["number"] is not None:
                ec = err_by_row[ri]
                err = {"value": ec["number"], "source_cells": [ec["id"]],
                       "meaning": "error bar (unit as declared)"}
                src.append(ec["id"])

            base = {
                "series": s["name"], "series_index": si, "color": colour,
                "category": cat, "row": ri, "value": r2(v),
                "unit": s.get("unit", ""), "source_cells": src,
                "value_cell": c["id"], "x_cell": cat_cells[ri - 1],
                "error": err,
            }
            if ctype in ("bar", "box"):
                cx = plot["x"] + group_w * (ri - 1) + group_w / 2
                x0 = cx - (ns * bar_w) / 2 + si * bar_w
                yv = ypix(v)
                y0 = ypix(max(ylo, 0.0))
                g = {**base, "kind": "bar",
                     "geom": {"x": r2(x0 + 0.6), "y": r2(min(yv, y0)),
                              "w": r2(bar_w - 1.2), "h": r2(abs(y0 - yv))},
                     "baseline_y": r2(y0)}
            elif ctype in ("line", "scatter"):
                cx = plot["x"] + (group_w * (ri - 1) + group_w / 2)
                g = {**base, "kind": "point",
                     "geom": {"cx": r2(cx), "cy": ypix(v), "r": 2.2}}
            elif ctype == "heatmap":
                g = {**base, "kind": "cell",
                     "geom": {"x": r2(plot["x"] + group_w * (ri - 1) + 1),
                              "y": r2(plot["y"] + si * (plot["h"] / ns) + 1),
                              "w": r2(group_w - 2), "h": r2(plot["h"] / ns - 2)},
                     "norm": r2((v - min(all_values)) / (max(all_values) - min(all_values)))
                              if all_values and max(all_values) > min(all_values) else 0.0}
            else:  # pie -> represent as a bar-like wedge proxy with value kept
                g = {**base, "kind": "wedge",
                     "geom": {"cx": r2(plot["x"] + plot["w"] / 2),
                              "cy": r2(plot["y"] + plot["h"] / 2),
                              "value": r2(v)}}
            add_glyph(g)

    # Axis ticks are annotations of the numeric scale, tied to real y range.
    x = {"label": spec["x"].get("label") or x_name, "unit": spec["x"].get("unit", ""),
         "categories": cats, "category_cells": cat_cells}
    y = {"label": spec["y"].get("label") or
         (series[0]["name"] if series else ""),
         "unit": spec["y"].get("unit") or (series[0].get("unit", "") if series else ""),
         "min": ylo, "max": yhi, "ticks": [
             {"value": t, "label": ("%g" % t), "ypix": ypix(t)} for t in yticks]}

    legend = [{"name": s["name"], "color": _color(i, spec), "column": s["column"]}
              for i, s in enumerate(series)] if spec.get("legend") else []

    model = {
        "schema": "chart-model/v1",
        "case_id": ctx.get("case_id"),
        "type": ctype,
        "title": spec.get("title", ""),
        "canvas": {"width_mm": W, "height_mm": H, "margin_mm": MARGIN},
        "plot": plot,
        "x": x, "y": y,
        "glyphs": glyphs,
        "reverse": reverse,
        "legend": legend,
        "scale": {"kind": "linear", "y_min": ylo, "y_max": yhi,
                  "formula": "ypix = plot.y + plot.h - (v - y_min)/(y_max - y_min)*plot.h"},
        "source": {"table": table["id"], "ref": table["ref"], "name": table["name"],
                   "digest": data.get("digest")},
        "issues": issues,
        "empty": not glyphs,
    }
    dump_json(work_dir / "chart.json", model)
    return model


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    w = Path(a.work)
    m = build(load_json(w / "context.json"), load_json(w / "data.json"),
              load_json(w / "spec.json"), w)
    print('{"stage":"chart","type":"%s","glyphs":%d,"mapped_cells":%d,"empty":%s}'
          % (m["type"], len(m["glyphs"]), len(m["reverse"]),
             "true" if m["empty"] else "false"))
