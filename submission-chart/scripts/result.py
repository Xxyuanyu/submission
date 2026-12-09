"""Stage 8 - result: assemble result.json against the case output_contract.

Each contract field maps to a real produced artefact or a real field. An
unsatisfiable field is reported as unmapped with a reason, never filled with a
placeholder. A self-reference (result.json#field) is satisfied by this document.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from _common import dump_json, load_json

FIELD_MAP = {
    "editable_source": ("figure.svg", "layered SVG with data-source provenance"),
    "editable_source_file": ("figure.svg", "layered SVG with data-source provenance"),
    "source_file": ("figure.svg", "layered SVG with data-source provenance"),
    "svg": ("figure.svg", "editable SVG chart"),
    "chart": ("figure.svg", "editable SVG chart"),
    "export": ("figure.pdf", "vector PDF; PNG preview in figure.png"),
    "exports": ("figure.pdf", "vector PDF + PNG preview"),
    "pdf": ("figure.pdf", "vector PDF"),
    "png": ("figure.png", "raster preview at declared DPI"),
    "preview": ("figure.png", "raster preview"),
    "rendered_preview": ("figure.png", "raster preview"),
    "sources": ("sources.json", "per-cell source: file, column, row, raw value"),
    "provenance": ("sources.json", "per-cell source mapping"),
    "mapping": ("mapping.json", "bidirectional glyph <-> source-cell index"),
    "data_mapping": ("mapping.json", "bidirectional glyph <-> source-cell index"),
    "change_log": ("change_log.json", "version, edits, version of source data"),
    "changes": ("change_log.json", "version, edits, source version"),
    "export_check": ("export_report.json", "backend, size, font, DPI"),
    "export_checks": ("export_report.json", "backend, size, font, DPI"),
    "check": ("check.json", "12 gates with pass/warn/fail"),
    "checks": ("check.json", "12 gates"),
    "qa": ("check.json", "12 gates"),
    "annotation": ("annotation.json", "axis/value/legend/range/error/name audit"),
    "annotations": ("annotation.json", "annotation audit"),
    "uncertainty": ("result.json#uncertainty", "explicit unresolved items"),
    "status": ("result.json#status", "complete | partial | failed"),
    "chart_spec": ("spec.json", "resolved chart specification"),
    "figure_spec": ("spec.json", "resolved chart specification"),
    "dataset": ("data.json", "parsed typed source tables"),
    "source_data": ("data.json", "parsed typed source tables"),
    "chart_model": ("chart.json", "glyphs and linear scale"),
}
DEFAULT_CONTRACT = ["editable_source", "export", "sources", "mapping",
                    "change_log", "export_check", "annotation", "check",
                    "uncertainty", "status"]


def build(ctx, data, spec, model, ann, check, out_dir: Path, work_dir: Path) -> dict:
    out_dir, work_dir = Path(out_dir), Path(work_dir)
    contract = ctx.get("output_contract") or DEFAULT_CONTRACT
    if isinstance(contract, dict):
        contract = list(contract.keys())

    for name in ("check.json", "annotation.json"):
        src = work_dir / name
        # Always refresh from the current run's work artefact: a stale copy
        # in out/ (e.g. from a first run) otherwise masks the latest verdict.
        if src.exists():
            shutil.copyfile(src, out_dir / name)

    # sources.json: per-glyph trace back to file + column + row + raw value.
    idx = data.get("cell_index") or {}
    sources = {"schema": "chart-sources/v1", "case_id": ctx.get("case_id"),
               "source": model.get("source"), "elements": [], "counts": {}}
    for g in model["glyphs"]:
        c = idx.get(g.get("value_cell", ""))
        if c is None:
            continue
        sources["elements"].append({
            "glyph": g["id"], "kind": g["kind"], "series": g["series"],
            "category": g["category"], "value": g["value"],
            "source_file": (model.get("source") or {}).get("ref"),
            "column": c["column"], "row": c["row"], "raw": c["raw"],
            "char_span": None, "cell_id": c["id"],
        })
    sources["counts"] = {"mapped": len(sources["elements"]),
                         "glyphs": len(model["glyphs"])}
    dump_json(out_dir / "sources.json", sources)

    # mapping.json: both directions, explicit and checkable.
    mapping = {"schema": "chart-mapping/v1", "case_id": ctx.get("case_id"),
               "forward": {g["id"]: g.get("source_cells", []) for g in model["glyphs"]},
               "reverse": model.get("reverse") or {},
               "scale": model.get("scale"),
               "counts": {"glyphs": len(model["glyphs"]),
                          "cells_mapped": len(model.get("reverse") or {})}}
    dump_json(out_dir / "mapping.json", mapping)

    rep = load_json(out_dir / "edit_report.json") if (out_dir / "edit_report.json").exists() else None
    change_log = {
        "schema": "chart-changelog/v1", "case_id": ctx.get("case_id"),
        "version": "1.0", "generated_by": "chart-editor skill (deterministic scripts)",
        "pipeline": ["ingest", "data", "spec", "chart", "svg", "edit", "export",
                     "annotation", "check"],
        "chart_type": model.get("type"),
        "spec_source": "explicit" if not spec.get("inference_used") else "inferred",
        "source_version": {"digest": data.get("digest"),
                           "ref": (model.get("source") or {}).get("ref")},
        "element_edits": (rep or {}).get("records", []),
        "rejected_edits": (rep or {}).get("edits_rejected", []),
        "human_confirmation_required": [
            "verify error-bar meaning (SD/SE/CI) against the source legend",
            "confirm significance markers if present in the original任务说明",
        ],
    }
    dump_json(out_dir / "change_log.json", change_log)

    gates = check.get("gates", [])
    fails = [g for g in gates if g["status"] == "fail"]
    warns = [g for g in gates if g["status"] == "warn"]
    has_pdf = (out_dir / "figure.pdf").exists()
    has_svg = (out_dir / "figure.svg").exists()
    if fails or not has_svg:
        status = "partial" if has_svg else "failed"
    elif warns or not has_pdf:
        status = "partial"
    else:
        status = "complete"

    uncertainty = []
    for m in ctx.get("missing", []):
        uncertainty.append({"kind": "missing_input", "ref": m.get("ref"),
                            "detail": m.get("detail")})
    for it in data.get("issues", []):
        uncertainty.append({"kind": it.get("kind"), "detail": it.get("detail")})
    if spec.get("inference_used"):
        for n in spec.get("notes", []):
            uncertainty.append({"kind": "spec_inferred", "detail": n})
    for c in ann.get("checks", []):
        if c["status"] in ("fail", "warn"):
            uncertainty.append({"kind": "annotation_" + c["check"],
                                "detail": c["detail"]})
    if rep:
        for rj in rep.get("edits_rejected", []):
            uncertainty.append({"kind": "edit_rejected", "detail": rj})

    artifact_map = {p.name: {"path": p.name, "bytes": p.stat().st_size}
                    for p in sorted(out_dir.iterdir())
                    if p.is_file() and p.name != "result.json"}

    rows, unmapped = [], []
    for key in contract:
        art, how = FIELD_MAP.get(key, (None, None))
        self_ref = bool(art and "#" in art and art.split("#")[0] == "result.json")
        if self_ref or (art and (out_dir / art.split("#")[0]).exists()):
            rows.append({"field": key, "artifact": art, "from": how, "status": "mapped"})
        else:
            unmapped.append({"field": key, "reason": "no artefact produced"})
            rows.append({"field": key, "artifact": None, "from": how, "status": "unmapped"})

    result = {
        "case_id": ctx.get("case_id"), "status": status,
        "status_reason": ("all %d gates pass" % len(gates) if status == "complete"
                          else "%d fail / %d warn gates: %s"
                               % (len(fails), len(warns),
                                  ", ".join(g["gate"] for g in fails + warns)[:240])),
        "figure": {"id": (ctx.get("figure") or {}).get("id"),
                   "type": model.get("type"),
                   "canvas_mm": [model["canvas"]["width_mm"], model["canvas"]["height_mm"]],
                   "glyphs": len(model["glyphs"]),
                   "series": len(model.get("legend") or spec.get("series") or []),
                   "source": model.get("source")},
        "output_contract": {r["field"]: r["artifact"] for r in rows},
        "output_contract_map": rows,
        "artifacts": artifact_map,
        "counts": {
            "tables": data.get("counts", {}).get("tables", 0),
            "cells": data.get("counts", {}).get("cells", 0),
            "glyphs": len(model["glyphs"]),
            "mapped_cells": len(model.get("reverse") or {}),
            "gates_pass": check["counts"]["pass"],
            "gates_warn": check["counts"]["warn"],
            "gates_fail": check["counts"]["fail"],
            "edits_applied": (rep or {}).get("edits_applied", 0),
        },
        "verification": {"verdict": check["verdict"],
                         "gates": [{"gate": g["gate"], "status": g["status"]} for g in gates],
                         "annotation": ann.get("counts")},
        "uncertainty": uncertainty,
        "unmapped_contract_fields": unmapped,
        "produced_by": "chart-editor skill",
    }
    dump_json(work_dir / "result.json", result)
    dump_json(out_dir / "result.json", result)
    return result


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    w, o = Path(a.work), Path(a.out)
    res = build(load_json(w / "context.json"), load_json(w / "data.json"),
                load_json(w / "spec.json"), load_json(w / "chart.json"),
                load_json(w / "annotation.json"), load_json(w / "check.json"), o, w)
    print('{"stage":"result","status":"%s","unmapped":%d,"uncertainty":%d}'
          % (res["status"], len(res["unmapped_contract_fields"]), len(res["uncertainty"])))
