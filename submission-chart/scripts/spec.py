"""Stage 3 - spec: resolve an explicit chart spec or infer one from the data.

A declared spec is authoritative. Inference is deterministic and *reported as
inferred*, so reviewers can tell a guessed series mapping from a declared one.
No scientific claim is added here: only chart mechanics (which column is x,
which columns are numeric series) are decided.
"""
from __future__ import annotations

from pathlib import Path

from _common import dump_json, load_json

TYPES = {"bar", "line", "scatter", "box", "heatmap", "pie"}


def _canon(name: str) -> str:
    """Canonical column key: strip unit parentheses, lower, collapse spaces."""
    import re
    s = re.sub(r"[\(\[（][^)\]）]*[\)\]）]", "", str(name))
    return re.sub(r"[\s_]+", "", s).lower()


# Columns that describe uncertainty are error bars, not independent series.
ERROR_HINT = ("sd", "se", "std", "stdev", "error", "err", "ci",
              "标准差", "误差", "标准误", "方差", "置信区间")


def _is_error_col(name: str) -> bool:
    key = _canon(name)
    return any(h in key for h in ERROR_HINT)

# Chinese + English aliases the harness may use for a chart type.
TYPE_ALIAS = {
    "柱状图": "bar", "柱形图": "bar", "条形图": "bar", "bar": "bar",
    "折线图": "line", "line": "line",
    "散点图": "scatter", "scatter": "scatter",
    "箱线图": "box", "boxplot": "box", "box": "box",
    "热图": "heatmap", "热力图": "heatmap", "heatmap": "heatmap",
    "饼图": "pie", "pie": "pie",
}


def _norm_type(raw) -> tuple[str | None, bool]:
    if raw is None:
        return None, False
    s = str(raw).strip().lower()
    return TYPE_ALIAS.get(s), True


def _infer(data: dict, ctx: dict) -> tuple[dict, list[str]]:
    notes: list[str] = []
    tables = data.get("tables") or []
    if not tables:
        return {}, ["no table available to infer a chart spec"]
    # Prefer the table with the most numeric columns.
    t = max(tables, key=lambda tb: sum(1 for c in tb["columns"]
                                        if c["dtype"] == "number"))
    cols = t["columns"]
    numeric = [c for c in cols if c["dtype"] == "number"]
    cat = [c for c in cols if c["dtype"] == "category"]
    if not numeric:
        return {}, ["no numeric column found; cannot infer value series"]
    x_col = cat[0]["name"] if cat else numeric[0]["name"]
    value_cols = [c["name"] for c in numeric
                  if c["name"] != x_col and not _is_error_col(c["name"])]
    error_cols = [c["name"] for c in numeric if _is_error_col(c["name"])]
    series = value_cols or [numeric[0]["name"]]
    # Attach an inferred error column to matching or sole value series.
    series_specs = []
    for s in series:
        d = {"column": s}
        if error_cols:
            match = next((e for e in error_cols
                          if _canon(e).startswith(_canon(s))
                          or _canon(s).startswith(_canon(e))), None)
            if match is None and len(series) == 1:
                match = error_cols[0]
            if match:
                d["error_column"] = match
        series_specs.append(d)
    # A single numeric category axis with two numeric columns suggests scatter.
    ctype = "bar"
    if x_col in {c["name"] for c in numeric} and len(series) >= 1:
        ctype = "scatter"
    notes.append("chart type inferred as %s (no explicit spec)" % ctype)
    notes.append("x inferred as %r, series inferred as %s"
                 % (x_col, series))
    if error_cols:
        notes.append("uncertainty columns treated as error bars, not series: %s" % error_cols)
    return {
        "type": ctype,
        "table": t["id"],
        "x": {"column": x_col},
        "series": series_specs,
    }, notes


def build(ctx: dict, data: dict, work_dir: Path) -> dict:
    work_dir = Path(work_dir)
    raw = ctx.get("spec")
    notes, inferred = [], False
    if isinstance(raw, str):
        raw = {"type": raw}
    if isinstance(raw, list):
        raw = {"series": [{"column": s} if isinstance(s, str) else s for s in raw]}
    if not isinstance(raw, dict) or not raw:
        raw, notes = _infer(data, ctx)
        inferred = True

    ctype, declared_type = _norm_type(raw.get("type") or raw.get("chart_type"))
    if ctype is None and inferred:
        ctype = "bar"
    if ctype not in TYPES:
        ctype = "bar"
        notes.append("unrecognised chart type; defaulted to bar")

    # Series: explicit list wins; else infer numeric columns.
    tables = data.get("tables") or []
    table_id = str(raw.get("table") or (tables[0]["id"] if tables else ""))
    table = next((t for t in tables if t["id"] == table_id), tables[0] if tables else None)
    cols = table["columns"] if table else []
    numeric_names = [c["name"] for c in cols if c["dtype"] == "number"]

    series_raw = raw.get("series") or raw.get("y") or []
    if isinstance(series_raw, str):
        series_raw = [series_raw]
    series = []
    for s in series_raw:
        if isinstance(s, str):
            series.append({"column": s})
        elif isinstance(s, dict):
            d = dict(s)
            if "name" not in d and "column" in d:
                d["name"] = d["column"]
            series.append(d)
    if not series and numeric_names:
        series = [{"column": n, "name": n} for n in numeric_names]
        inferred = True
        notes.append("series inferred from numeric columns")

    # Bind each series to a real numeric column, never fabricate one.
    bound, unbound = [], []
    # Index every physical column by its canonical key, including the raw header.
    col_index = {}
    for c in cols:
        col_index[_canon(c["name"])] = c
    for h in (table.get("raw_header") or []):
        col_index.setdefault(_canon(h), {"name": h, "dtype": next(
            (c["dtype"] for c in cols if _canon(c["name"]) == _canon(h)), "category"),
            "unit": ""})
        # Keep dtype from the parsed column when raw header had a unit suffix.
        for c in cols:
            if _canon(c["name"]) == _canon(h):
                col_index[_canon(h)] = c
    for s in series:
        col_name = str(s.get("column") or s.get("name") or "")
        match = col_index.get(_canon(col_name))
        if match is None or match.get("dtype") != "number":
            unbound.append({"series": s, "reason":
                            "column %r is absent or non-numeric" % col_name})
            continue
        # Always bind to the physical parsed column name.
        physical = match["name"]
        err_raw = str(s.get("error_column") or s.get("error") or "")
        err_match = col_index.get(_canon(err_raw)) if err_raw else None
        bound.append({
            "name": str(s.get("name") or physical),
            "column": physical,
            "unit": str(s.get("unit") or match.get("unit") or ""),
            "color": str(s.get("color") or ""),
            "error_column": err_match["name"] if err_match else None,
            "n_column": str(s.get("n_column") or "") or None,
        })

    x_raw = raw.get("x") or {}
    x_col = ""
    if isinstance(x_raw, dict):
        x_col = str(x_raw.get("column") or x_raw.get("name") or "")
    elif isinstance(x_raw, str):
        x_col = x_raw
    if x_col:
        xm = col_index.get(_canon(x_col))
        if xm:
            x_col = xm["name"]
    if not x_col:
        cat_cols = [c["name"] for c in cols if c["dtype"] == "category"]
        x_col = cat_cols[0] if cat_cols else (cols[0]["name"] if cols else "")
        inferred = True
        notes.append("x column inferred as %r" % x_col)

    spec = {
        "schema": "chart-spec/v1",
        "case_id": ctx.get("case_id"),
        "type": ctype,
        "type_declared": declared_type and not inferred,
        "inference_used": inferred,
        "table": table_id,
        "x": {"column": x_col,
              "label": str(x_raw.get("label") if isinstance(x_raw, dict) else "") or "",
              "unit": str(x_raw.get("unit") if isinstance(x_raw, dict) else "") or ""},
        "series": bound,
        "unbound_series": unbound,
        "y": {
            "label": str((raw.get("y") or {}).get("label", "") if isinstance(raw.get("y"), dict) else ""),
            "unit": str((raw.get("y") or {}).get("unit", "") if isinstance(raw.get("y"), dict) else ""),
            "min": (raw.get("y") or {}).get("min") if isinstance(raw.get("y"), dict) else None,
            "max": (raw.get("y") or {}).get("max") if isinstance(raw.get("y"), dict) else None,
        },
        "title": str(raw.get("title") or ctx.get("figure", {}).get("caption") or ""),
        "legend": bool(raw.get("legend", True)) and len(bound) > 1,
        "style": {**(ctx.get("style") or {}), **(raw.get("style") or {})},
        "annotations": raw.get("annotations") or {},
        "notes": notes,
    }
    dump_json(work_dir / "spec.json", spec)
    return spec


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    w = Path(a.work)
    sp = build(load_json(w / "context.json"), load_json(w / "data.json"), w)
    print('{"stage":"spec","type":"%s","series":%d,"inferred":%s}'
          % (sp["type"], len(sp["series"]), "true" if sp["inference_used"] else "false"))
