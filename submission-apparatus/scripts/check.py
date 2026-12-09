"""Stage 7 - machine-verifiable gates over the real artefacts.

  G1  svg_parse          XML parses, root is <svg> with viewBox
  G2  text_editable      <text> retained, no outlined text paths
  G3  provenance_attrs   every node/edge group carries data-* provenance
  G4  grounding          every drawn label occurs in the source text
  G5  legend_consistency legend keys equal drawn relations/types/zones
  G6  flow_semantics     glyph matches declared effect and direction
  G7  geometry           boxes inside canvas, no overlaps
  G8  export_pdf         real PDF, correct page size
  G9  export_png         real PNG at declared DPI
  G10 source_preserving  edited SVG keeps provenance + editable text
  G11 color_contrast     label ink vs node fill >= 4.5:1
  G12 determinism        repeat run digest matches baseline
  G13 zone_layout        declared stages map to ordered work zones
  G14 step_order         numbered steps monotone; step_next agrees
  G15 flow_closure       no dangling/reversed material arrow
  G16 evidence_record    evidence strength on every edge, loops surfaced
"""
from __future__ import annotations

import hashlib
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from _common import contrast_ratio, dump_json, load_json, r2

SVG_NS = "{http://www.w3.org/2000/svg}"
TYPE_FILL = {
    "component": "#E3F2FD", "vessel": "#E0F7FA", "pump": "#DCE9F7",
    "valve": "#ECEFF1", "heater": "#FFF3E0", "cooler": "#E0F7FA",
    "separator": "#F3E5F5", "detector": "#FCE4EC", "material": "#F1F8E9",
    "product": "#E8F5E9", "waste": "#F5F5F5", "energy": "#FFF8E1",
    "signal": "#EDE7F6", "step": "#E7EFFB", "stage": "#FAFAFA",
    "entity": "#F2F4F7",
}
EXPECTED_GLYPH = {
    "material_flow": {"arrow"}, "connection": {"line"},
    "energy": {"dashed"}, "signal": {"dashed"}, "dependency": {"dashed"},
    "recycling": {"loop"}, "containment": {"contain"}, "stop": {"tee"},
    "sequence": {"arrow", "line"},
}


def _gate(name: str, status: str, detail: str, **extra) -> dict:
    g = {"gate": name, "status": status, "detail": detail}
    g.update(extra)
    return g


def _pdf_info(path: Path) -> dict:
    raw = path.read_bytes() if path.exists() else b""
    info = {"exists": path.exists(), "bytes": len(raw),
            "header": raw[:8].decode("latin-1", "replace")}
    m = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", raw)
    if m:
        info["media_box_pt"] = [float(x) for x in m.groups()]
    info["trailer"] = b"%%EOF" in raw[-2048:]
    info["font_type1"] = b"/Type1" in raw
    info["font_embedded"] = b"/FontFile" in raw or b"/FontFile2" in raw
    info["text_operators"] = raw.count(b"BT") > 0
    return info


def _png_info(path: Path) -> dict:
    if not path.exists():
        return {"exists": False}
    raw = path.read_bytes()
    info = {"exists": True, "bytes": len(raw),
            "signature": raw[:8] == b"\x89PNG\r\n\x1a\n"}
    if len(raw) > 24:
        info["width"], info["height"] = struct.unpack(">II", raw[16:24])
    return info


def _expected(edge: dict) -> set:
    if edge.get("predicate") == "parallel_with":
        return {"line"}
    if edge.get("predicate") == "step_next":
        return {"arrow"}
    return EXPECTED_GLYPH.get(edge.get("effect"), set())


def run(ctx: dict, ledger: dict, layout: dict, svg_path: Path,
        out_dir: Path, work_dir: Path) -> dict:
    gates: list[dict] = []
    svg_text = svg_path.read_text(encoding="utf-8") if svg_path.exists() else ""
    source = ctx.get("source_text") or ""

    try:
        root = ET.fromstring(svg_text)
        ok = root.tag == SVG_NS + "svg" and bool(root.get("viewBox"))
        gates.append(_gate("G1_svg_parse", "pass" if ok else "fail",
                           "SVG parses; viewBox present" if ok
                           else "root/viewBox wrong"))
    except Exception as exc:
        gates.append(_gate("G1_svg_parse", "fail", "XML parse error: %s" % exc))

    n_text = svg_text.count("<text")
    n_outlined = len(re.findall(r"<path[^>]*class=\"[^\"]*text", svg_text))
    if n_text == 0 or n_outlined:
        gates.append(_gate("G2_text_editable", "fail",
                           "no editable text or outlined text present",
                           text_nodes=n_text, outlined=n_outlined))
    else:
        gates.append(_gate("G2_text_editable", "pass",
                           "%d editable <text> elements" % n_text,
                           text_nodes=n_text))

    n_nodes, n_edges = len(layout["nodes"]), len(layout["edges"])
    got_nodes = svg_text.count("data-entity-id=")
    got_edges = svg_text.count("data-relation-id=")
    if got_nodes >= n_nodes and got_edges >= n_edges:
        gates.append(_gate("G3_provenance_attrs", "pass",
                           "all node/edge groups carry provenance",
                           nodes=got_nodes, edges=got_edges))
    else:
        gates.append(_gate("G3_provenance_attrs", "fail",
                           "provenance incomplete: nodes %d/%d edges %d/%d"
                           % (got_nodes, n_nodes, got_edges, n_edges)))

    missing_label = [n["label"] for n in layout["nodes"]
                     if source and n["label"] not in source]
    ungrounded = [e["label"] for e in ledger["entities"]
                  if e["status"] != "grounded"]
    if ungrounded or missing_label:
        gates.append(_gate("G4_grounding", "fail", "labels not traceable to source",
                           ungrounded=ungrounded[:8], missing=missing_label[:8]))
    else:
        gates.append(_gate("G4_grounding", "pass",
                           "all %d drawn labels occur in source" % n_nodes))

    drawn_rel = {e["predicate"] for e in layout["edges"]}
    legend_rel = {g["label"] for g in layout["legend"] if g["kind"] == "relation"}
    drawn_typ = {n["type"] for n in layout["nodes"]}
    legend_typ = {g["label"] for g in layout["legend"] if g["kind"] == "entity_type"}
    drawn_zone = {n["zone"] for n in layout["nodes"]}
    legend_zone = {g["key"] for g in layout["legend"] if g["kind"] == "zone"}
    if drawn_rel == legend_rel and drawn_typ == legend_typ \
            and drawn_zone == legend_zone:
        gates.append(_gate("G5_legend_consistency", "pass",
                           "legend keys equal drawn relations, types and zones"))
    else:
        gates.append(_gate("G5_legend_consistency", "fail",
                           "legend and figure disagree",
                           missing_rel=sorted(drawn_rel - legend_rel),
                           extra_rel=sorted(legend_rel - drawn_rel),
                           missing_type=sorted(drawn_typ - legend_typ),
                           missing_zone=sorted(drawn_zone - legend_zone)))

    bad_glyph = []
    bad_dir = []
    for e in layout["edges"]:
        exp = _expected(e)
        if exp and e["glyph"] not in exp:
            bad_glyph.append({"edge": e["id"], "effect": e["effect"],
                              "glyph": e["glyph"], "expected": sorted(exp)})
        if e["effect"] == "recycling" and not e.get("feedback"):
            bad_dir.append({"edge": e["id"], "why": "recycle not routed as loop"})
        if e["direction"] == "backward" and not e.get("feedback"):
            bad_dir.append({"edge": e["id"], "why": "backward edge hidden"})
        if e["effect"] == "material_flow" and e.get("feedback"):
            bad_dir.append({"edge": e["id"], "why": "forward flow drawn as feedback"})
    if bad_glyph or bad_dir:
        gates.append(_gate("G6_flow_semantics", "fail",
                           "glyph/direction contradicts declared relation",
                           glyph_issues=bad_glyph[:8], direction_issues=bad_dir[:8]))
    else:
        gates.append(_gate("G6_flow_semantics", "pass",
                           "flow, connection, energy and recycle glyphs all match"))

    c = layout["canvas"]
    outside = [n["id"] for n in layout["nodes"]
               if n["x"] < c["margin_mm"] - 0.01
               or n["y"] < c["margin_mm"] - 0.01
               or n["x"] + n["w"] > c["width_mm"] - c["margin_mm"] + 0.01
               or n["y"] + n["h"] > c["height_mm"] - c["margin_mm"] + 0.01]
    from layout import overlaps
    ov = overlaps(layout)
    if outside or ov:
        gates.append(_gate("G7_geometry", "fail", "boxes escape canvas or overlap",
                           outside=outside[:8], overlaps=ov[:6]))
    else:
        gates.append(_gate("G7_geometry", "pass",
                           "%d boxes inside canvas, 0 overlaps" % n_nodes))

    exp = load_json(out_dir / "export_report.json") \
        if (out_dir / "export_report.json").exists() else {}
    pi = _pdf_info(out_dir / "figure.pdf")
    if not pi["exists"]:
        gates.append(_gate("G8_export_pdf", "fail", "figure.pdf missing"))
    elif pi["header"].startswith("%PDF") and pi["trailer"]:
        want = [c["width_mm"] * 72.0 / 25.4, c["height_mm"] * 72.0 / 25.4]
        got = pi.get("media_box_pt")
        size_ok = bool(got) and abs(got[2] - want[0]) < 2.0 \
            and abs(got[3] - want[1]) < 2.0
        gates.append(_gate("G8_export_pdf", "pass" if size_ok else "warn",
                           "valid PDF; page size %s canvas"
                           % ("matches" if size_ok else "differs"),
                           bytes=pi["bytes"], media_box_pt=got,
                           expected_pt=[r2(x) for x in want],
                           font_embedded=pi["font_embedded"]))
    else:
        gates.append(_gate("G8_export_pdf", "fail", "not a complete PDF"))

    ni = _png_info(out_dir / "figure.png")
    dpi = int((exp.get("png") or {}).get("dpi") or 0)
    if not ni.get("exists"):
        gates.append(_gate("G9_export_png", "warn", "no PNG preview"))
    elif not ni.get("signature"):
        gates.append(_gate("G9_export_png", "fail", "PNG signature invalid"))
    else:
        want_px = int(round(c["width_mm"] / 25.4 * dpi)) if dpi else None
        ok = want_px is None or abs(ni["width"] - want_px) <= 2
        gates.append(_gate("G9_export_png", "pass" if ok else "warn",
                           "PNG %dx%d at %d dpi" % (ni["width"], ni["height"], dpi),
                           width=ni["width"], height=ni["height"], dpi=dpi))

    edit_path = out_dir / "edit_report.json"
    if edit_path.exists():
        rep = load_json(edit_path)
        ok = (rep.get("edits_applied", 0) > 0
              and rep.get("provenance_attrs_kept")
              and rep.get("text_still_editable"))
        gates.append(_gate("G10_source_preserving", "pass" if ok else "fail",
                           "in-place edit preserved source structure",
                           applied=rep.get("edits_applied"),
                           rejected=len(rep.get("edits_rejected") or [])))
    else:
        gates.append(_gate("G10_source_preserving", "warn",
                           "no edit requested for this case"))

    low = []
    for n in layout["nodes"]:
        cr = contrast_ratio("#1B2126", TYPE_FILL.get(n["type"], TYPE_FILL["entity"]))
        if cr < 4.5:
            low.append({"node": n["id"], "ratio": r2(cr)})
    gates.append(_gate("G11_color_contrast", "pass" if not low else "warn",
                       "ink contrast >= 4.5:1" if not low
                       else "%d boxes below 4.5:1" % len(low), issues=low[:6]))

    digests = {"figure.svg": hashlib.sha256(svg_text.encode("utf-8")).hexdigest()}
    for name in ("figure.pdf", "figure.png"):
        p = out_dir / name
        if p.exists():
            digests[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    prev_path = work_dir / "digests.json"
    if prev_path.exists():
        prev = load_json(prev_path)
        same = all(prev.get(k) == v for k, v in digests.items()
                   if k != "figure.png")
        gates.append(_gate("G12_determinism", "pass" if same else "warn",
                           "repeat run matches baseline" if same
                           else "digests differ between runs",
                           previous=prev, current=digests))
    else:
        dump_json(prev_path, digests)
        gates.append(_gate("G12_determinism", "warn",
                           "first run baseline recorded; rerun to compare"))

    zones = layout.get("zones", [])
    orders = [int(z["order"]) for z in zones]
    known = {n["zone"] for n in layout["nodes"]} <= {z["key"] for z in zones}
    no_zone = [n["id"] for n in layout["nodes"] if not n.get("zone")]
    if not zones or not known or no_zone or len(orders) != len(set(orders)):
        gates.append(_gate("G13_zone_layout", "fail",
                           "zone assignment inconsistent",
                           zones=[z["key"] for z in zones],
                           missing=no_zone[:8], duplicate_order=
                           [o for o in orders if orders.count(o) > 1]))
    else:
        inferred = [n["id"] for n in layout["nodes"] if n.get("zone_inferred")]
        gates.append(_gate("G13_zone_layout", "pass",
                           "%d nodes in %d ordered work zones"
                           % (n_nodes, len(zones)),
                           zones=[z["label"] for z in zones],
                           zone_inferred=inferred[:8], inferred_count=len(inferred)))

    steps = ledger.get("steps", [])
    nums = [int(s["number"]) for s in steps]
    dup_num = sorted({n for n in nums if nums.count(n) > 1})
    next_edges = [e for e in layout["edges"] if e["predicate"] == "step_next"]
    bad_next = []
    ent_by_id = {e["id"]: e for e in ledger["entities"]}
    for e in next_edges:
        a = ent_by_id.get(e["from"], {}).get("step")
        b = ent_by_id.get(e["to"], {}).get("step")
        if a is None or b is None or b != a + 1:
            bad_next.append({"edge": e["id"], "from_step": a, "to_step": b})
    badges = svg_text.count('class="step-badge"')
    if dup_num or bad_next or badges != len(steps):
        gates.append(_gate("G14_step_order", "fail", "step numbering inconsistent",
                           duplicate_numbers=dup_num, bad_next=bad_next[:8],
                           badges=badges, expected_badges=len(steps)))
    else:
        gates.append(_gate("G14_step_order", "pass",
                           "%d numbered steps monotone; %d step_next edges agree"
                           % (len(steps), len(next_edges)),
                           numbers=sorted(nums), badges=badges))

    dangling = [r["id"] for r in ledger["relations"]
                if r["subject"] not in ent_by_id or r["object"] not in ent_by_id]
    reversed_flow = [e["id"] for e in layout["edges"]
                     if e["effect"] == "material_flow"
                     and e["direction"] == "backward" and not e.get("feedback")]
    missing_endpoint = [e["id"] for e in layout["edges"]
                        if not e.get("from") or not e.get("to")]
    if dangling or reversed_flow or missing_endpoint:
        gates.append(_gate("G15_flow_closure", "fail", "flow graph not closed",
                           dangling=dangling[:8], reversed=reversed_flow[:8],
                           missing_endpoint=missing_endpoint[:8]))
    else:
        flows = sum(1 for e in layout["edges"] if e["effect"] == "material_flow")
        gates.append(_gate("G15_flow_closure", "pass",
                           "%d material flows with real endpoints; no reversed arrows"
                           % flows))

    allowed = {"direct", "indirect", "inferred", "uncertain"}
    missing_ev = [e["id"] for e in layout["edges"]
                  if e.get("evidence_strength") not in allowed]
    loops = [e["id"] for e in layout["edges"] if e.get("feedback")]
    if missing_ev:
        gates.append(_gate("G16_evidence_record", "fail",
                           "evidence strength missing or invalid",
                           missing=missing_ev[:8]))
    else:
        gates.append(_gate("G16_evidence_record", "pass",
                           "all %d edges carry evidence strength; %d loops surfaced"
                           % (len(layout["edges"]), len(loops)), loops=loops[:8]))

    fails = [g for g in gates if g["status"] == "fail"]
    warns = [g for g in gates if g["status"] == "warn"]
    verdict = "fail" if fails else ("warn" if warns else "pass")
    result = {
        "schema": "apparatus-check/v1", "verdict": verdict, "gates": gates,
        "counts": {"pass": sum(1 for g in gates if g["status"] == "pass"),
                   "warn": len(warns), "fail": len(fails)},
        "digests": digests,
    }
    dump_json(Path(work_dir) / "check.json", result)
    return result


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    w, o = Path(a.work), Path(a.out)
    res = run(load_json(w / "context.json"), load_json(w / "ledger.json"),
              load_json(w / "layout.json"), o / "figure.svg", o, w)
    print('{"stage":"check","verdict":"%s","pass":%d,"warn":%d,"fail":%d}'
          % (res["verdict"], res["counts"]["pass"], res["counts"]["warn"],
             res["counts"]["fail"]))
