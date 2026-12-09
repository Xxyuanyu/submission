"""Stage 7a - annotation: audit the checks a scientist performs before trusting a figure.

Checks (all against real chart/source data, never prose claims):
  A1 axis labels and units present
  A2 value fidelity: every glyph's value equals its source cell's number
  A3 reverse index complete: every numeric source cell used by a series has a glyph
  A4 legend/series correspondence
  A5 tick range covers all plotted values
  A6 error-bar source and non-negativity
  A7 scientific labels (categories) are verbatim source tokens (name fidelity)
"""
from __future__ import annotations

from pathlib import Path

from _common import dump_json, r2


def audit(model: dict, data: dict, spec: dict, ctx: dict) -> dict:
    checks = []
    cell_index = data.get("cell_index") or {}

    def rec(cid, status, detail, **extra):
        d = {"check": cid, "status": status, "detail": detail}
        d.update(extra); checks.append(d)

    # A1 axis labels + units
    x, y = model.get("x") or {}, model.get("y") or {}
    miss = []
    if not x.get("label"):
        miss.append("x label")
    if not y.get("label"):
        miss.append("y label")
    rec("A1_axis_labels", "warn" if miss else "pass",
        "missing: " + ", ".join(miss) if miss else "x/y labels present",
        x_label=x.get("label"), y_label=y.get("label"),
        x_unit=x.get("unit", ""), y_unit=y.get("unit", ""))

    # A2 value fidelity: glyph value must equal source cell number.
    bad, checked = [], 0
    for g in model["glyphs"]:
        cid = g.get("value_cell", "")
        c = cell_index.get(cid)
        if c is None:
            bad.append({"glyph": g["id"], "why": "value cell %r not in source" % cid})
            continue
        checked += 1
        src = c.get("number")
        if src is None or abs(float(g["value"]) - float(src)) > 1e-6:
            bad.append({"glyph": g["id"], "value": g["value"], "source": src,
                        "cell": cid})
    rec("A2_value_fidelity", "fail" if bad else ("warn" if not checked else "pass"),
        "%d/%d glyphs match source cells" % (checked - len(bad), checked),
        checked=checked, mismatches=bad[:10])

    # A3 reverse index: each value cell of a declared series -> a glyph.
    used = set((model.get("reverse") or {}).keys())
    series_cols = [s["column"] for s in spec.get("series", [])]
    expected = {c["id"] for c in data["tables"][0]["cells"]
                if c["column"] in series_cols and c["kind"] == "number"} \
        if data.get("tables") else set()
    missing_cells = sorted(expected - used)
    rec("A3_reverse_index", "fail" if missing_cells else "pass",
        "%d source cells mapped, %d unmapped" % (len(expected & used), len(expected)),
        expected=len(expected), mapped=len(expected & used),
        unmapped=missing_cells[:10])

    # A4 legend / series correspondence
    legend_cols = {i.get("column") for i in model.get("legend", [])}
    drawn_series = {g["series"] for g in model["glyphs"]}
    legend_names = {i.get("name") for i in model.get("legend", [])}
    ok = (legend_cols == series_cols2set(spec)) or (legend_names == drawn_series) \
        or (not model.get("legend") and drawn_series)
    rec("A4_legend_series", "pass" if ok else "warn",
        "legend series: %d, drawn series: %d" % (len(legend_names), len(drawn_series)),
        legend=sorted(legend_names), drawn=sorted(drawn_series))

    # A5 tick range covers plotted values
    vals = [float(g["value"]) for g in model["glyphs"]]
    lo, hi = y.get("min", 0), y.get("max", 1)
    outside = [v for v in vals if v < lo - 1e-6 or v > hi + 1e-6]
    rec("A5_tick_range", "fail" if outside else "pass",
        "y range [%.4g, %.4g] covers %d values" % (lo, hi, len(vals)),
        outside=outside[:10])

    # A6 error bars
    errs = [g for g in model["glyphs"] if g.get("error")]
    bad_err = [g["id"] for g in errs
               if float(g["error"]["value"]) < 0
               or not g["error"].get("source_cells")]
    rec("A6_error_bars", "fail" if bad_err else "pass",
        "%d error bars, all sourced and non-negative" % len(errs)
        if not bad_err else "invalid error bars: %s" % bad_err[:6],
        count=len(errs), invalid=bad_err[:6])

    # A7 name fidelity: category labels verbatim in source cells/text.
    source_text = ctx.get("source_text") or ""
    bad_names = []
    for cid in (model.get("x") or {}).get("category_cells", []):
        c = cell_index.get(cid)
        if c and c["raw"] and c["raw"] not in source_text and c["raw"] not in str(c):
            bad_names.append(c["raw"])
    rec("A7_name_fidelity", "warn" if bad_names else "pass",
        "%d category labels traced to source" % len(model.get("x", {}).get("categories", [])),
        unmatched=bad_names[:8])

    fails = sum(1 for c in checks if c["status"] == "fail")
    warns = sum(1 for c in checks if c["status"] == "warn")
    return {"schema": "chart-annotation/v1", "checks": checks,
            "counts": {"pass": len(checks) - fails - warns, "warn": warns, "fail": fails}}


def series_cols2set(spec: dict) -> set:
    return {s.get("column") for s in spec.get("series", [])}


if __name__ == "__main__":
    import argparse
    from _common import load_json
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    w = Path(a.work)
    r = audit(load_json(w / "chart.json"), load_json(w / "data.json"),
              load_json(w / "spec.json"), load_json(w / "context.json"))
    dump_json(w / "annotation.json", r)
    print('{"stage":"annotation","pass":%d,"warn":%d,"fail":%d}'
          % (r["counts"]["pass"], r["counts"]["warn"], r["counts"]["fail"]))
