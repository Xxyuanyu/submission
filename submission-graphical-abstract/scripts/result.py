"""Stage 8 - result: assemble result.json against the case output_contract.

Every contract field maps to a real file or a real field. A contract key that
cannot be satisfied is reported as `unmapped` with a reason, never silently
filled with a placeholder. Status is honest: advisory warnings (no edit,
first-pass determinism baseline) do not downgrade a complete figure.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from _common import dump_json, load_json

FIELD_MAP = {
    "editable_source": ("figure.svg", "layered SVG with data-* provenance"),
    "editable_source_file": ("figure.svg", "layered SVG with data-* provenance"),
    "source_file": ("figure.svg", "layered SVG with data-* provenance"),
    "svg": ("figure.svg", "layered SVG with data-* provenance"),
    "export": ("figure.pdf", "vector PDF; preview in figure.png"),
    "exports": ("figure.pdf", "vector PDF; preview in figure.png"),
    "pdf": ("figure.pdf", "vector PDF"),
    "png": ("figure.png", "raster preview at declared DPI"),
    "preview": ("figure.png", "raster preview at declared DPI"),
    "rendered_preview": ("figure.png", "raster preview at declared DPI"),
    "sources": ("sources.json", "per-element source quotes and spans"),
    "provenance": ("sources.json", "per-element source quotes and spans"),
    "change_log": ("change_log.json", "version, panel edits, confirmations"),
    "changes": ("change_log.json", "version, panel edits, confirmations"),
    "export_check": ("export_report.json", "backend, size, font embedding, DPI"),
    "export_checks": ("export_report.json", "backend, size, font embedding, DPI"),
    "check": ("check.json", "16 gates with pass/warn/fail"),
    "checks": ("check.json", "16 gates with pass/warn/fail"),
    "qa": ("check.json", "16 gates with pass/warn/fail"),
    "uncertainty": ("result.json#uncertainty", "explicit unresolved items"),
    "status": ("result.json#status", "complete | partial | failed"),
    "panels": ("panels.json", "panel -> grounded points + data bars"),
    "panel_map": ("panels.json", "panel -> grounded points + data bars"),
    "graphical_abstract": ("panels.json", "panel -> grounded points + data bars"),
    "data_mapping": ("panels.json#data_bars", "bar -> source cell"),
    "figure_spec": ("layout.json", "panels, bars, arrows, legend"),
    "layout": ("layout.json", "panels, bars, arrows, legend"),
    "legend": ("layout.json#legend", "legend keys tied to panels/data"),
}
DEFAULT_CONTRACT = ["editable_source", "export", "sources", "change_log",
                    "export_check", "check", "uncertainty", "status"]
ADVISORY = {"G12_source_preserving", "G15_determinism", "G14_units_scale"}


def build(ctx: dict, panels: dict, layout: dict, check: dict,
          out_dir: Path, work_dir: Path) -> dict:
    out_dir, work_dir = Path(out_dir), Path(work_dir)
    contract = ctx.get("output_contract") or list(DEFAULT_CONTRACT)
    if isinstance(contract, dict):
        contract = list(contract.keys())

    check_src = work_dir / "check.json"
    if check_src.exists() and not (out_dir / "check.json").exists():
        shutil.copyfile(check_src, out_dir / "check.json")
    # Contract-referenced structural artefacts are published verbatim.
    for name in ("panels.json", "layout.json"):
        src = work_dir / name
        if src.exists() and not (out_dir / name).exists():
            shutil.copyfile(src, out_dir / name)

    # Per-element source ledger.
    elements = []
    for p in panels["panels"]:
        for pt in p["points"]:
            elements.append({
                "kind": "panel_point", "panel": p["role"], "id": p["id"],
                "text": pt["text"], "quote": pt.get("source_quote", ""),
                "char_span": pt.get("char_span"), "status": pt.get("status"),
            })
    for bar in panels.get("data_bars") or []:
        elements.append({
            "kind": "data_bar", "label": bar["label"], "value": bar["value"],
            "unit": bar.get("unit", ""), "column": bar.get("column"),
            "row": bar.get("row"), "source_file": bar.get("source_file"),
            "status": bar.get("status", "grounded"),
        })
    sources = {
        "schema": "graphical-abstract-sources/v1",
        "case_id": ctx.get("case_id"),
        "elements": elements,
        "counts": {
            "panel_points": sum(len(p["points"]) for p in panels["panels"]),
            "data_bars": len(panels.get("data_bars") or []),
        },
    }
    dump_json(out_dir / "sources.json", sources)

    edit_report = load_json(out_dir / "edit_report.json") \
        if (out_dir / "edit_report.json").exists() else None
    change_log = {
        "schema": "graphical-abstract-changelog/v1",
        "case_id": ctx.get("case_id"),
        "version": "1.0",
        "generated_by": "graphical-abstract-editor skill (deterministic scripts)",
        "pipeline": ["ingest", "panels", "layout", "svg", "edit", "export", "check"],
        "panel_mode": panels["mode"],
        "element_edits": (edit_report or {}).get("records", []),
        "rejected_edits": (edit_report or {}).get("edits_rejected", []),
        "human_confirmation_required": [
            "confirm panel assignment where cue phrases are ambiguous",
            "confirm units for bars whose unit was inferred from a column header",
        ],
        "inputs_digest": {m["name"]: m.get("chars") for m in ctx.get("materials", [])},
    }
    dump_json(out_dir / "change_log.json", change_log)

    # Status: fails or missing deliverables downgrade; advisory warns do not.
    gates = check.get("gates", [])
    fails = [g for g in gates if g["status"] == "fail"]
    warns = [g for g in gates if g["status"] == "warn"]
    blocking_warns = [g for g in warns if g["gate"] not in ADVISORY]
    has_pdf = (out_dir / "figure.pdf").exists()
    has_png = (out_dir / "figure.png").exists()
    has_svg = (out_dir / "figure.svg").exists()
    n_points = panels["counts"]["points"]
    if not has_svg or n_points == 0:
        status = "failed"
    elif fails or blocking_warns or not has_pdf or not has_png:
        status = "partial"
    else:
        status = "complete"

    uncertainty = []
    for m in ctx.get("missing", []):
        uncertainty.append({"kind": "missing_input", "ref": m.get("ref"),
                            "detail": m.get("detail"),
                            "action": "figure built from remaining materials"})
    for note in panels.get("notes", []):
        uncertainty.append({"kind": note.get("kind"), "detail": note,
                            "action": "recorded; review if required"})
    if edit_report:
        for rej in edit_report.get("edits_rejected", []):
            uncertainty.append({"kind": "edit_rejected", "detail": rej,
                                "action": "edit not applied; source unchanged"})
    for g in warns:
        uncertainty.append({"kind": "gate_warn", "gate": g["gate"],
                            "detail": g["detail"],
                            "action": "acceptable for inspection; not claimed fully compliant"})

    artifact_map = {p.name: {"path": p.name, "bytes": p.stat().st_size}
                    for p in sorted(out_dir.iterdir())
                    if p.is_file() and p.name != "result.json"}

    manifest_rows, unmapped = [], []
    for key in contract:
        art, how = FIELD_MAP.get(key, (None, None))
        self_ref = bool(art and "#" in art and art.split("#")[0] == "result.json")
        if self_ref or (art and (out_dir / art.split("#")[0]).exists()):
            manifest_rows.append({"field": key, "artifact": art, "from": how,
                                  "status": "mapped"})
        else:
            unmapped.append({"field": key,
                             "reason": "no artefact produced for this field",
                             "action": "declared unresolved"})
            manifest_rows.append({"field": key, "artifact": None, "from": how,
                                  "status": "unmapped"})

    reason = (
        ("no grounded panel point could be extracted from the input; figure is empty")
        if n_points == 0 else
        (("%d/%d gates pass" % (len(gates) - len(warns) - len(fails), len(gates)))
         + ("; %d advisory warnings" % len(warns) if warns else "")
         if status == "complete" else
         "%d fail / %d warn gates: %s" % (len(fails), len(warns),
                                          ", ".join(g["gate"] for g in (fails + warns))[:240]))
    )

    result = {
        "case_id": ctx.get("case_id"),
        "status": status,
        "status_reason": reason,
        "figure": {
            "id": (ctx.get("figure") or {}).get("id"),
            "kind": "graphical_abstract",
            "canvas_mm": [layout["canvas"]["width_mm"], layout["canvas"]["height_mm"]],
            "panels": [p["role"] for p in layout["panels"]],
            "panel_count": len(layout["panels"]),
            "nodes": len(layout["nodes"]),
            "flow_arrows": len(layout["edges"]),
            "legend_items": len(layout["legend"]),
            "data_bars": len([n for n in layout["nodes"] if n["type"] == "datum"]),
        },
        "output_contract": {r["field"]: r["artifact"] for r in manifest_rows},
        "output_contract_map": manifest_rows,
        "artifacts": artifact_map,
        "counts": {
            "points": panels["counts"]["points"],
            "grounded_points": panels["counts"]["grounded_points"],
            "data_bars": panels["counts"]["data_bars"],
            "empty_panels": panels["counts"]["empty_panels"],
            "gates_pass": check["counts"]["pass"],
            "gates_warn": check["counts"]["warn"],
            "gates_fail": check["counts"]["fail"],
            "edits_applied": (edit_report or {}).get("edits_applied", 0),
        },
        "verification": {
            "verdict": check["verdict"],
            "gates": [{"gate": g["gate"], "status": g["status"]} for g in gates],
        },
        "sources": sources["counts"],
        "uncertainty": uncertainty,
        "unmapped_contract_fields": unmapped,
        "produced_by": "graphical-abstract-editor skill",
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
    res = build(load_json(w / "context.json"), load_json(w / "panels.json"),
                load_json(w / "layout.json"), load_json(w / "check.json"), o, w)
    print('{"stage":"result","status":"%s","artifacts":%d,"unmapped":%d}'
          % (res["status"], len(res["artifacts"]), len(res["unmapped_contract_fields"])))
