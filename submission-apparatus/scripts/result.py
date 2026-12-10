"""Stage 8 - assemble result.json against the case output_contract.

Every contract field maps to a real file or a real field. A contract key with
no produced artefact is reported as unmapped with a reason, never filled with
a placeholder.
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
    "diagram": ("figure.svg", "layered SVG with data-* provenance"),
    "figure": ("figure.svg", "layered SVG with data-* provenance"),
    "export": ("figure.pdf", "vector PDF; preview in figure.png"),
    "exports": ("figure.pdf", "vector PDF; preview in figure.png"),
    "pdf": ("figure.pdf", "vector PDF"),
    "png": ("figure.png", "raster preview at declared DPI"),
    "preview": ("figure.png", "raster preview at declared DPI"),
    "rendered_preview": ("figure.png", "raster preview at declared DPI"),
    "sources": ("sources.json", "per-element source quotes and char spans"),
    "provenance": ("sources.json", "per-element source quotes and char spans"),
    "change_log": ("change_log.json", "version, element-level edits, confirmations"),
    "changes": ("change_log.json", "version, element-level edits, confirmations"),
    "export_check": ("export_report.json", "backend, page size, font embedding, DPI"),
    "export_checks": ("export_report.json", "backend, page size, font embedding, DPI"),
    "check": ("check.json", "16 gates with pass/warn/fail"),
    "checks": ("check.json", "16 gates with pass/warn/fail"),
    "qa": ("check.json", "16 gates with pass/warn/fail"),
    "uncertainty": ("result.json#uncertainty", "explicit unresolved items"),
    "status": ("result.json#status", "complete | partial | failed"),
    "graph": ("ledger.json", "grounded entities, relations, steps and zones"),
    "entities": ("ledger.json#entities", "grounded entity list"),
    "relations": ("ledger.json#relations", "grounded relation list"),
    "components": ("ledger.json#entities", "grounded apparatus components"),
    "connections": ("ledger.json#relations", "grounded connections and flows"),
    "workflow": ("ledger.json#steps", "numbered operation steps"),
    "steps": ("ledger.json#steps", "numbered operation steps"),
    "stages": ("ledger.json#zones", "ordered work zones / technical-route stages"),
    "zones": ("ledger.json#zones", "ordered work zones / technical-route stages"),
    "figure_spec": ("layout.json", "zones, boxes, routes, step badges, legend"),
    "layout": ("layout.json", "zones, boxes, routes, step badges, legend"),
    "legend": ("layout.json#legend", "legend keys tied to drawn relations"),
    "aliases": ("sources.json", "synonym merges with evidence"),
}

DEFAULT_CONTRACT = ["editable_source", "export", "sources", "change_log",
                    "export_check", "check", "uncertainty", "status"]


def build(ctx: dict, ledger: dict, layout: dict, check: dict,
          out_dir: Path, work_dir: Path) -> dict:
    out_dir, work_dir = Path(out_dir), Path(work_dir)
    contract = ctx.get("output_contract") or list(DEFAULT_CONTRACT)
    if isinstance(contract, dict):
        contract = list(contract.keys())

    for name in ("check.json", "ledger.json", "layout.json"):
        src = work_dir / name
        if src.exists():
            shutil.copyfile(src, out_dir / name)

    kept = [e for e in ledger["entities"] if e["status"] == "grounded"]
    kept_ids = {e["id"] for e in kept}
    rels = [r for r in ledger["relations"]
            if r["subject"] in kept_ids and r["object"] in kept_ids]

    sources = {
        "schema": "apparatus-sources/v1", "case_id": ctx.get("case_id"),
        "elements": [
            {"kind": "entity", "id": e["id"], "label": e["label"],
             "type": e["type"], "zone": e.get("zone") or "",
             "zone_inferred": bool(e.get("zone_inferred")),
             "step": e.get("step"), "aliases": e.get("aliases") or [],
             "quote": e["source"]["quote"],
             "char_span": e["source"]["char_span"]}
            for e in kept
        ] + [
            {"kind": "relation", "id": r["id"], "predicate": r["predicate"],
             "effect": r.get("effect") or "", "glyph": r.get("glyph") or "",
             "direction": r.get("direction") or "", "feedback": bool(r.get("feedback")),
             "subject": r["subject"], "object": r["object"],
             "evidence_strength": r.get("evidence_strength") or "",
             "quote": r["evidence"]["quote"],
             "char_span": r["evidence"]["char_span"], "status": r["status"]}
            for r in rels
        ] + [
            {"kind": "step", "number": s["number"], "label": s["label"],
             "entity": s["entity"], "quote": s["source"]["quote"],
             "char_span": s["source"]["char_span"]}
            for s in ledger.get("steps", [])
        ] + [
            {"kind": "zone", "key": z["key"], "label": z["label"],
             "order": z["order"]}
            for z in ledger.get("zones", [])
        ] + [
            {"kind": "alias", "entity": a["entity"], "alias": a["alias"],
             "in_source": a.get("in_source")}
            for a in ledger.get("aliases", [])
        ],
        "counts": {"entities": len(kept), "relations": len(rels),
                   "steps": len(ledger.get("steps", [])),
                   "zones": len(ledger.get("zones", [])),
                   "aliases": len(ledger.get("aliases", []))},
    }
    dump_json(out_dir / "sources.json", sources)

    edit_report = load_json(out_dir / "edit_report.json") \
        if (out_dir / "edit_report.json").exists() else None
    change_log = {
        "schema": "apparatus-changelog/v1", "case_id": ctx.get("case_id"),
        "version": "1.0", "generated_by": "apparatus-route skill (deterministic scripts)",
        "pipeline": ["ingest", "extract", "layout", "svg", "edit", "export", "check"],
        "extraction_mode": ledger["mode"],
        "element_edits": (edit_report or {}).get("records", []),
        "rejected_edits": (edit_report or {}).get("edits_rejected", []),
        "human_confirmation_required": [
            "confirm whether a neutral connector implies a material-flow direction",
            "confirm inferred work zones where the source gives no stage declaration",
            "confirm recycle lines and waste outlets against the original protocol",
        ],
        "inputs_digest": {m["name"]: m.get("chars")
                          for m in ctx.get("materials", [])},
    }
    dump_json(out_dir / "change_log.json", change_log)

    gates = check.get("gates", [])
    fails = [g for g in gates if g["status"] == "fail"]
    warns = [g for g in gates if g["status"] == "warn"]
    has_pdf = (out_dir / "figure.pdf").exists()
    # Advisory warnings describe conditions of the run itself rather than a
    # defect in the figure: no edit was requested, or the first pass has no
    # determinism baseline yet. Substantive warnings still downgrade status.
    advisory = {"G10_source_preserving", "G12_determinism"}
    blocking_warns = [g for g in warns if g["gate"] not in advisory]
    has_png = (out_dir / "figure.png").exists()
    has_svg = (out_dir / "figure.svg").exists()
    # Status reflects missing or failed deliverables, not advisory warnings.
    # A warn gate is a self-check note that is recorded in check.json and in
    # `uncertainty`; it does not mean an artefact is absent, so it must not
    # downgrade a run that produced every required output.
    n_ent, n_rel = len(kept), len(rels)
    if not has_svg or n_ent == 0:
        # An empty canvas is not a finished figure: say so instead of claiming
        # completeness because every gate that could run happened to pass.
        status = "failed"
    elif fails or blocking_warns or not has_pdf or not has_png or n_rel == 0:
        status = "partial"
    else:
        status = "complete"

    uncertainty = []
    for m in ctx.get("missing", []):
        uncertainty.append({"kind": "missing_input", "ref": m.get("ref"),
                            "detail": m.get("detail"),
                            "action": "figure built from remaining materials; "
                                      "this input is not represented"})
    for note in ledger.get("notes", []):
        uncertainty.append({"kind": note.get("kind"), "detail": note,
                            "action": "excluded from the figure; review if required"})
    for rej in (edit_report or {}).get("edits_rejected", []):
        uncertainty.append({"kind": "edit_rejected", "detail": rej,
                            "action": "edit not applied; source unchanged for that block"})
    for g in warns:
        uncertainty.append({"kind": "gate_warn", "gate": g["gate"],
                            "detail": g["detail"],
                            "action": "inspectable, but not claimed as fully compliant"})
    if not has_pdf:
        uncertainty.append({"kind": "export_missing", "detail": "figure.pdf absent",
                            "action": "install a PDF backend before submission"})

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

    result = {
        "case_id": ctx.get("case_id"), "status": status,
        "status_reason": (
            ("no grounded element could be extracted from the input; "
             "the figure is empty")
            if n_ent == 0 else
            (("all required artefacts produced; %d/%d gates pass" % (len(gates) - len(warns), len(gates)))
             + ((" (%d advisory warnings)" % len(warns)) if warns else ""))
            if status == "complete"
            else "%d fail / %d warn gates: %s"
                 % (len(fails), len(warns),
                    ", ".join(g["gate"] for g in (fails + warns))[:240])),
        "figure": {
            "id": (ctx.get("figure") or {}).get("id"),
            "kind": (ctx.get("figure") or {}).get("kind"),
            "canvas_mm": [layout["canvas"]["width_mm"],
                          layout["canvas"]["height_mm"]],
            "zones": len(layout.get("zones", [])),
            "steps": len(layout.get("steps", [])),
            "nodes": len(layout["nodes"]), "edges": len(layout["edges"]),
            "legend_items": len(layout["legend"]),
        },
        "output_contract": {r["field"]: r["artifact"] for r in manifest_rows},
        "output_contract_map": manifest_rows,
        "artifacts": artifact_map,
        "counts": {
            "entities": len(kept), "relations": len(rels),
            "material_flows": sum(1 for r in rels if r["effect"] == "material_flow"),
            "connections": sum(1 for r in rels if r["effect"] == "connection"),
            "energy_signals": sum(1 for r in rels
                                  if r["effect"] in ("energy", "signal")),
            "recycles": sum(1 for r in rels if r["effect"] == "recycling"),
            "steps": len(ledger.get("steps", [])),
            "zones": len(ledger.get("zones", [])),
            "grounded_relations": sum(1 for r in rels if r["status"] == "grounded"),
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
        "produced_by": "apparatus-route skill",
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
    res = build(load_json(Path(a.work) / "context.json"),
                load_json(Path(a.work) / "ledger.json"),
                load_json(Path(a.work) / "layout.json"),
                load_json(Path(a.work) / "check.json"),
                Path(a.out), Path(a.work))
    print('{"stage":"result","status":"%s","artifacts":%d,"unmapped":%d}'
          % (res["status"], len(res["artifacts"]),
             len(res["unmapped_contract_fields"])))
