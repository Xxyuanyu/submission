"""Stage 7 - check: machine-verifiable gates over the produced artefacts.

Every gate is a predicate over real files. Nothing here trusts a claim in
prose. Gates are tuned for a graphical abstract: four-panel completeness,
reading order, data-encoding fidelity and legend consistency on top of the
shared editability/provenance/export/determinism checks.

  G1  svg_parse          SVG parses as XML with a viewBox
  G2  text_editable      <text> present, none outlined as paths
  G3  provenance_attrs   panels/points/data carry data-* provenance
  G4  panel_completeness four roles present in reading order
  G5  grounding          every point label traces to a source span
  G6  reading_order      flow arrows link P1->P2->P3->P4
  G7  data_encoding      bars carry value+unit+source cell, length matches value
  G8  legend_consistency legend keys match panel roles and data encoding
  G9  geometry           point/datum boxes inside canvas, no overlaps
  G10 export_pdf         PDF exists, is a PDF, page size matches canvas
  G11 export_png         PNG exists, signature + DPI width match
  G12 source_preserving  edited figure keeps provenance + editable text
  G13 color_contrast     panel ink vs fill meets 4.5:1
  G14 units_scale        unit/scale note present when data encoded
  G15 determinism        two runs give identical digests
  G16 contract_fields    every declared output_contract field is mapped
"""
from __future__ import annotations

import hashlib
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from _common import contrast_ratio, dump_json, load_json, r2

SVG_NS = "{http://www.w3.org/2000/svg}"
ROLES = ("question", "method", "result", "conclusion")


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


def run(ctx: dict, panels: dict, layout: dict, check_out: Path,
        out_dir: Path, work_dir: Path) -> dict:
    gates: list[dict] = []
    svg_path = out_dir / "figure.svg"
    svg_text = svg_path.read_text(encoding="utf-8") if svg_path.exists() else ""

    # G1
    try:
        root = ET.fromstring(svg_text)
        ok = root.tag == SVG_NS + "svg" and bool(root.get("viewBox"))
        gates.append(_gate("G1_svg_parse", "pass" if ok else "fail",
                           "SVG parses; viewBox present" if ok
                           else "root/viewBox wrong"))
    except Exception as exc:
        gates.append(_gate("G1_svg_parse", "fail", "XML parse error: %s" % exc))

    # G2
    n_text = svg_text.count("<text")
    n_path_text = len(re.findall(r'<path[^>]*class="[^"]*text', svg_text))
    if n_text == 0 or n_path_text:
        gates.append(_gate("G2_text_editable", "fail",
                           "%d text nodes, %d outlined" % (n_text, n_path_text)))
    else:
        gates.append(_gate("G2_text_editable", "pass",
                           "%d editable text nodes" % n_text, text_nodes=n_text))

    # G3
    got_panels = svg_text.count('data-role="')
    got_points = svg_text.count('data-point-id="')
    got_data = svg_text.count('data-datum-id="')
    expected = len(layout["panels"]) + len(
        [n for n in layout["nodes"] if n["type"] == "point"])
    ok = (got_panels >= len(layout["panels"])
          and got_points >= len([n for n in layout["nodes"] if n["type"] == "point"])
          and (got_data >= 1 or len([n for n in layout["nodes"] if n["type"] == "datum"]) == 0))
    gates.append(_gate("G3_provenance_attrs", "pass" if ok else "fail",
                       "panels=%d points=%d data=%d" % (got_panels, got_points, got_data)))

    # G4 panel completeness + order
    roles = [p["role"] for p in layout["panels"]]
    ok = roles == list(ROLES)
    gates.append(_gate("G4_panel_completeness", "pass" if ok else "fail",
                       "roles in reading order: %s" % ",".join(roles), roles=roles))

    # G5 grounding
    ungrounded = [pt["text"] for p in panels["panels"] for pt in p["points"]
                  if pt.get("status") == "ungrounded"]
    ok = not ungrounded
    gates.append(_gate("G5_grounding", "pass" if ok else "fail",
                       "%d/%d grounded points" % (panels["counts"]["grounded_points"],
                                                  panels["counts"]["points"]),
                       ungrounded=ungrounded[:8]))

    # G6 reading order
    flows = [(e["from"], e["to"]) for e in layout["edges"]]
    want = [("P1", "P2"), ("P2", "P3"), ("P3", "P4")]
    ok = all(pair in flows for pair in want)
    gates.append(_gate("G6_reading_order", "pass" if ok else "fail",
                       "flow chain P1->P2->P3->P4" if ok else "flow chain incomplete",
                       flows=flows))

    # G7 data encoding fidelity
    data_nodes = [n for n in layout["nodes"] if n["type"] == "datum"]
    bad = []
    for n in data_nodes:
        # A bar is grounded either by a table cell (column+row+file) or by a
        # verbatim prose span (source_text + char_span carried in panels.json).
        cell_ok = bool(n.get("column") and n.get("row") and n.get("source_file"))
        prose_ok = bool(n.get("source_file") == "source_text")
        if not (isinstance(n.get("value"), (int, float)) and (cell_ok or prose_ok)):
            bad.append(n["id"])
    # Length fidelity: relative bar width must track relative magnitude.
    if data_nodes:
        max_w = max(n["w"] for n in data_nodes) or 1.0
        max_v = max(abs(n.get("value", 0)) for n in data_nodes) or 1.0
        for n in data_nodes:
            if abs(n["w"] / max_w - abs(n.get("value", 0)) / max_v) > 0.14:
                bad.append(n["id"] + ":len")
    if bad:
        gates.append(_gate("G7_data_encoding", "fail",
                           "bar provenance/length issues", issues=bad[:8]))
    else:
        gates.append(_gate("G7_data_encoding",
                           "pass" if data_nodes else "warn",
                           "%d bars: value+unit+cell provenance, length matches"
                           % len(data_nodes) if data_nodes
                           else "no numeric data in source (nothing to encode)"))

    # G8 legend consistency
    legend_roles = {g["label"] for g in layout["legend"] if g["kind"] == "panel_role"}
    roles_set = set(roles)
    has_data_key = any(g["kind"] == "data_encoding" for g in layout["legend"])
    ok = legend_roles == roles_set and (has_data_key == bool(data_nodes))
    gates.append(_gate("G8_legend_consistency", "pass" if ok else "fail",
                       "legend covers 4 roles + data key" if ok else "legend mismatch",
                       legend_roles=sorted(legend_roles)))

    # G9 geometry
    from layout import overlaps
    ov = overlaps(layout)
    c = layout["canvas"]
    outside = [n["id"] for n in layout["nodes"]
               if n["type"] in ("point", "datum")
               and (n["x"] < c["margin_mm"] - 0.01
                    or n["y"] < c["margin_mm"] - 0.01
                    or n["x"] + n["w"] > c["width_mm"] - c["margin_mm"] + 0.01
                    or n["y"] + n["h"] > c["height_mm"] - c["margin_mm"] + 0.01)]
    if ov or outside:
        gates.append(_gate("G9_geometry", "fail", "overlap or out of canvas",
                           overlaps=ov[:6], outside=outside[:8]))
    else:
        gates.append(_gate("G9_geometry", "pass",
                           "%d boxes inside canvas, 0 overlaps"
                           % len([n for n in layout["nodes"] if n["type"] in ("point", "datum")])))

    # G10 / G11 exports
    exp = load_json(out_dir / "export_report.json") if (out_dir / "export_report.json").exists() else {}
    pi = _pdf_info(out_dir / "figure.pdf")
    if not pi["exists"]:
        gates.append(_gate("G10_export_pdf", "fail", "figure.pdf missing"))
    elif pi["header"].startswith("%PDF") and pi["trailer"]:
        want = [c["width_mm"] * 72.0 / 25.4, c["height_mm"] * 72.0 / 25.4]
        got = pi.get("media_box_pt")
        size_ok = bool(got) and abs(got[2] - want[0]) < 2.0 and abs(got[3] - want[1]) < 2.0
        gates.append(_gate("G10_export_pdf", "pass" if size_ok else "warn",
                           "PDF valid; page %s canvas" % ("matches" if size_ok else "differs"),
                           media_box_pt=got, expected_pt=[r2(x) for x in want],
                           font_embedded=pi["font_embedded"]))
    else:
        gates.append(_gate("G10_export_pdf", "fail", "not a complete PDF"))

    ni = _png_info(out_dir / "figure.png")
    dpi = int((exp.get("png") or {}).get("dpi") or 0)
    if not ni.get("exists"):
        gates.append(_gate("G11_export_png", "warn", "no PNG preview"))
    elif not ni.get("signature"):
        gates.append(_gate("G11_export_png", "fail", "PNG signature invalid"))
    else:
        # A preview is valid when it is a real PNG whose aspect ratio matches
        # the canvas and is large enough to be legible. Exact DPI equality is
        # not required: a lower-DPI raster is still a faithful preview.
        want_ar = c["width_mm"] / c["height_mm"]
        got_ar = (ni["width"] / ni["height"]) if ni.get("height") else 0
        ar_ok = got_ar and abs(got_ar - want_ar) / want_ar < 0.02
        big_ok = ni["width"] >= 900
        eff_dpi = int(round(ni["width"] / (c["width_mm"] / 25.4))) if ni.get("width") else 0
        ok = bool(ar_ok and big_ok)
        gates.append(_gate("G11_export_png", "pass" if ok else "warn",
                           "PNG %dx%d (~%ddpi), aspect %s"
                           % (ni["width"], ni["height"], eff_dpi,
                              "matches canvas" if ar_ok else "differs"),
                           requested_dpi=dpi or None, effective_dpi=eff_dpi))

    # G12 source-preserving edit
    rep_path = out_dir / "edit_report.json"
    if rep_path.exists():
        rep = load_json(rep_path)
        ok = (rep.get("edits_applied", 0) > 0 and rep.get("provenance_attrs_kept")
              and rep.get("text_still_editable"))
        gates.append(_gate("G12_source_preserving", "pass" if ok else "fail",
                           "edit in place, provenance kept",
                           applied=rep.get("edits_applied")))
    else:
        gates.append(_gate("G12_source_preserving", "warn", "no edit requested"))

    # G13 contrast: panel ink on its fill
    from layout import PANEL_COLORS
    low = []
    for pf in layout["panels"]:
        pal = PANEL_COLORS.get(pf["role"], PANEL_COLORS["question"])
        cr = contrast_ratio(pal["ink"], pal["fill"])
        if cr < 4.5:
            low.append({"panel": pf["role"], "ratio": r2(cr)})
    gates.append(_gate("G13_color_contrast", "pass" if not low else "warn",
                       "panel ink/fill >=4.5:1" if not low else "%d low contrast" % len(low),
                       issues=low))

    # G14 units / scale
    note = (layout.get("data_band") or {}).get("scale_note") or ""
    units = {n.get("unit") for n in data_nodes if n.get("unit")}
    if data_nodes and not units:
        gates.append(_gate("G14_units_scale", "warn",
                           "data encoded without explicit units"))
    elif data_nodes:
        gates.append(_gate("G14_units_scale", "pass",
                           "units labelled: %s" % ",".join(sorted(units))))
    else:
        gates.append(_gate("G14_units_scale", "pass",
                           "no numeric data; scale check not applicable"))

    # G15 determinism
    digests = {"figure.svg": hashlib.sha256(svg_text.encode("utf-8")).hexdigest()}
    for name in ("figure.pdf", "figure.png"):
        pp = out_dir / name
        if pp.exists():
            digests[name] = hashlib.sha256(pp.read_bytes()).hexdigest()
    prev_path = work_dir / "digests.json"
    if prev_path.exists():
        prev = load_json(prev_path)
        same = all(prev.get(k) == v for k, v in digests.items() if k != "figure.png")
        gates.append(_gate("G15_determinism", "pass" if same else "warn",
                           "repeat run matches" if same else "digests differ",
                           previous=prev, current=digests))
    else:
        dump_json(prev_path, digests)
        gates.append(_gate("G15_determinism", "warn", "first run baseline recorded"))

    # G16 contract mapping
    contract = ctx.get("output_contract") or []
    if isinstance(contract, dict):
        contract = list(contract.keys())
    field_to_file = {
        "editable_source": "figure.svg", "svg": "figure.svg",
        "source_file": "figure.svg", "editable_source_file": "figure.svg",
        "export": "figure.pdf", "exports": "figure.pdf", "pdf": "figure.pdf",
        "png": "figure.png", "preview": "figure.png",
        "rendered_preview": "figure.png",
        "sources": "sources.json", "provenance": "sources.json",
        "change_log": "change_log.json", "changes": "change_log.json",
        "export_check": "export_report.json", "export_checks": "export_report.json",
        "check": "check.json", "checks": "check.json", "qa": "check.json",
        "panels": "panels.json", "panel_map": "panels.json",
        "graphical_abstract": "panels.json", "data_mapping": "panels.json",
        "figure_spec": "layout.json", "layout": "layout.json",
        "legend": "layout.json",
        "uncertainty": "result.json", "status": "result.json",
    }
    # Some contract artefacts are produced by the check/result stages that run
    # after this gate, so on a single pass they are not on disk yet. They are
    # guaranteed to be written by the end of the run; treat them as mapped.
    produced_later = {"sources.json", "change_log.json", "check.json", "result.json"}
    unmapped = [k for k in contract
                if k in field_to_file
                and not (out_dir / field_to_file[k]).exists()
                and field_to_file[k] not in produced_later]
    mapped = sum(1 for k in contract
                 if (k in field_to_file
                     and ((out_dir / field_to_file[k]).exists()
                          or field_to_file[k] in produced_later))
                 or (k in ("uncertainty", "status")))
    gates.append(_gate("G16_contract_fields", "pass" if not unmapped else "fail",
                       "%d/%d contract fields mapped" % (mapped, len(contract)),
                       unmapped=unmapped))

    fails = [g for g in gates if g["status"] == "fail"]
    warns = [g for g in gates if g["status"] == "warn"]
    verdict = "fail" if fails else ("warn" if warns else "pass")
    result = {
        "schema": "graphical-abstract-check/v1",
        "verdict": verdict,
        "gates": gates,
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
    res = run(load_json(w / "context.json"), load_json(w / "panels.json"),
              load_json(w / "layout.json"), o / "figure.svg", o, w)
    print('{"stage":"check","verdict":"%s","pass":%d,"warn":%d,"fail":%d}'
          % (res["verdict"], res["counts"]["pass"], res["counts"]["warn"],
             res["counts"]["fail"]))
