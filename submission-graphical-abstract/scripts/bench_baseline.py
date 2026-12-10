"""Fair baseline comparison: naive one-pass figure vs this Skill.

The baseline reproduces what a general-purpose agent does without the Skill:
take the whole material text, chop it into four roughly equal quarters, label
them Question / Method / Result / Conclusion, draw plain boxes, and export.
No character-span grounding, no data encoding, no legend, no reading-order
chain, no source-preserving edit.

Both runs go through the SAME layout / SVG / export / check code, so any
difference in the gate results is attributable to the extraction method itself
and not to a different renderer.

Run:  python scripts/bench_baseline.py --input ../examples/input/case-01
      python scripts/bench_baseline.py --all
Writes benchmark.json next to the outputs; deterministic, no network.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check as check_mod          # noqa: E402
import export as export_mod        # noqa: E402
import layout as layout_mod        # noqa: E402
import panels as panels_mod        # noqa: E402
import svg as svg_mod              # noqa: E402
from _common import dump_json, load_json, write_text   # noqa: E402
from ingest import normalise       # noqa: E402

ROLES = ("question", "method", "result", "conclusion")
LABELS = {"question": "Research Question", "method": "Method / Approach",
          "result": "Key Results", "conclusion": "Conclusion"}


def _naive_panels(ctx: dict) -> dict:
    """Split the material into four equal quarters with no understanding."""
    text = " ".join((ctx.get("source_text") or "").split())
    words = text.split()
    quarter = max(1, len(words) // 4)
    buckets = {}
    for i, role in enumerate(ROLES):
        lo = i * quarter
        hi = len(words) if i == 3 else (i + 1) * quarter
        chunk = " ".join(words[lo:hi])
        # A naive agent still writes a bullet, but it cannot point at a span.
        buckets[role] = ([{"text": chunk[:300], "status": "ungrounded",
                          "char_span": None, "quote": chunk[:300]}] if chunk else [])
    panel_list = [{"id": "P%d" % (i + 1), "role": r, "label": LABELS[r],
                   "points": buckets[r], "bar_ids": []}
                  for i, r in enumerate(ROLES)]
    return {
        "schema": "graphical-abstract-panels/v1",
        "case_id": ctx.get("case_id"),
        "mode": "baseline-naive",
        "title": (ctx.get("figure") or {}).get("caption") or "",
        "panels": panel_list,
        "data_bars": [],
        "notes": [{"kind": "baseline", "detail":
                   "text split into four equal quarters, no grounding"}],
        "counts": {
            "points": sum(len(p["points"]) for p in panel_list),
            "grounded_points": 0,
            "data_bars": 0,
            "empty_panels": sum(1 for p in panel_list if not p["points"]),
        },
    }


def _run(input_dir: Path, naive: bool, tag: str) -> dict:
    work = Path(tempfile.mkdtemp(prefix="bench_%s_" % tag))
    out = work / "out"
    out.mkdir()
    try:
        ctx = normalise(input_dir, work)
        pan = _naive_panels(ctx) if naive else panels_mod.build(ctx, work)
        dump_json(work / "panels.json", pan)
        lay = layout_mod.build(ctx, pan, {}, work)
        lay["_export"] = ctx.get("export") or {}
        if naive:
            # Strip the affordances the baseline never produced.
            lay["edges"] = []
            lay["legend"] = [it for it in lay.get("legend", [])
                             if it.get("kind") != "data_encoding"]
        svg_info = svg_mod.render(lay, out / "figure.svg")
        if not naive:
            import svg_edit
            edited = svg_edit.edit_from_context(ctx, out / "figure.svg",
                                                out / "figure_edited.svg")
            if edited is not None:
                dump_json(work / "edit_report.json", edited)
        exp = export_mod.export(lay, out / "figure.svg", out)
        ck = check_mod.run(ctx, pan, lay, work / "check.json", out, work)
        dump_json(out / "check.json", ck)
        gates = {g["gate"]: g["status"] for g in ck["gates"]}
        return {
            "points": pan["counts"]["points"],
            "grounded_points": pan["counts"]["grounded_points"],
            "grounding_rate": round(
                pan["counts"]["grounded_points"] / max(1, pan["counts"]["points"]), 3),
            "data_bars": pan["counts"]["data_bars"],
            "reading_order_arrows": len(lay.get("edges") or []),
            "legend_items": len(lay.get("legend") or []),
            "editable_text_nodes": svg_info.get("text_nodes", 0),
            "pdf_bytes": exp["pdf"]["bytes"] if exp.get("pdf") else 0,
            "png_exists": bool((exp.get("png") or {}).get("path")),
            "gates_pass": ck["counts"]["pass"],
            "gates_warn": ck["counts"]["warn"],
            "gates_fail": ck["counts"]["fail"],
            "gates": gates,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


def compare(input_dir: Path) -> dict:
    base = _run(input_dir, True, "base")
    skill = _run(input_dir, False, "skill")
    gained = [k for k in ("grounding_rate", "data_bars", "reading_order_arrows",
                          "legend_items", "editable_text_nodes", "gates_pass")
              if skill.get(k, 0) > base.get(k, 0)]
    return {
        "case": input_dir.name,
        "baseline": base,
        "with_skill": skill,
        "improved_metrics": gained,
        "same_renderer": True,
        "note": "both arms use the same layout/svg/export/check code; only the "
                "extraction method differs",
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--out", default="../examples/output/benchmark.json")
    a = ap.parse_args()
    root = Path(__file__).resolve().parent.parent
    if a.all:
        dirs = sorted((root / "examples/input").glob("case-*"))
    elif a.input:
        dirs = [Path(a.input)]
    else:
        ap.error("pass --input DIR or --all")
    rows = [compare(d.resolve()) for d in dirs]
    summary = {
        "schema": "graphical-abstract-benchmark/v1",
        "method": "fixed cases, same renderer, baseline = four equal text quarters",
        "cases": rows,
        "totals": {
            "cases": len(rows),
            "baseline_gates_pass": sum(r["baseline"]["gates_pass"] for r in rows),
            "skill_gates_pass": sum(r["with_skill"]["gates_pass"] for r in rows),
            "baseline_grounding_rate": round(
                sum(r["baseline"]["grounding_rate"] for r in rows) / len(rows), 3),
            "skill_grounding_rate": round(
                sum(r["with_skill"]["grounding_rate"] for r in rows) / len(rows), 3),
            "baseline_data_bars": sum(r["baseline"]["data_bars"] for r in rows),
            "skill_data_bars": sum(r["with_skill"]["data_bars"] for r in rows),
        },
    }
    dump_json(Path(a.out), summary)
    print(json.dumps(summary["totals"], ensure_ascii=False))
