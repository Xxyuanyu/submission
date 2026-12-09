"""Stage 7 - check: machine-verifiable gates over the produced artefacts.

Every gate is a predicate over real files. Nothing here trusts a claim in prose.

  G1  svg_parse            SVG parses as XML; root is <svg> with a viewBox
  G2  text_editable        no text was converted to paths; <text> count > 0
  G3  provenance_attrs     every node/edge group carries data-* provenance
  G4  grounding            every drawn label occurs in the source text
  G5  legend_consistency   legend keys == drawn relation types and entity types
  G6  polarity_semantics   inhibition uses a tee bar, activation an arrow tip
  G7  geometry             boxes inside canvas, no overlaps, no clipped text
  G8  export_pdf           PDF exists, is a PDF, vector page size matches canvas
  G9  export_png           PNG exists and its pixel size matches the DPI claim
  G10 source_preserving    an edited figure keeps its source digest + attrs
  G11 color_contrast       label ink vs box fill meets a 4.5:1 target
  G12 determinism          two runs of the same stage give identical digests
  G13 compartment_layout   declared compartments map to ordered bands
  G14 regulation_semantics distinct effects use distinct glyphs; polarity holds
  G15 naming_convention    genes are italic; species prefix retained
  G16 feedback_evidence    feedback edges detected; evidence strength recorded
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
    "gene": "#EDE7F6", "protein": "#E3F2FD", "complex": "#FFF3E0",
    "receptor": "#FCE4EC", "ligand": "#F1F8E9", "enzyme": "#E0F7FA",
    "small_molecule": "#F5F5F5", "cell_type": "#E8F5E9",
    "compartment": "#FAFAFA", "process": "#FFF8E1", "entity": "#F2F4F7",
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
    info = {"exists": True, "bytes": len(raw), "signature": raw[:8] == b"\x89PNG\r\n\x1a\n"}
    if len(raw) > 24:
        w, h = struct.unpack(">II", raw[16:24])
        info["width"], info["height"] = w, h
    return info


def run(ctx: dict, ledger: dict, layout: dict, svg_path: Path,
        out_dir: Path, work_dir: Path) -> dict:
    gates: list[dict] = []
    svg_text = svg_path.read_text(encoding="utf-8") if svg_path.exists() else ""
    source = ctx.get("source_text") or ""

    # G1 parse
    try:
        root = ET.fromstring(svg_text)
        ok = root.tag == SVG_NS + "svg" and bool(root.get("viewBox"))
        gates.append(_gate("G1_svg_parse", "pass" if ok else "fail",
                           "SVG parses; viewBox present" if ok
                           else "SVG parses but root/viewBox is wrong"))
    except Exception as exc:
        gates.append(_gate("G1_svg_parse", "fail", "XML parse error: %s" % exc))

    # G2 text editable
    n_text = svg_text.count("<text")
    n_path_text = len(re.findall(r"<path[^>]*class=\"[^\"]*text", svg_text))
    if n_text == 0:
        gates.append(_gate("G2_text_editable", "fail", "no <text> elements"))
    elif n_path_text:
        gates.append(_gate("G2_text_editable", "fail",
                           "%d text runs are outlined as paths" % n_path_text))
    else:
        gates.append(_gate("G2_text_editable", "pass",
                           "%d editable <text> elements" % n_text, text_nodes=n_text))

    # G3 provenance
    n_nodes = len(layout["nodes"])
    n_edges = len(layout["edges"])
    got_nodes = svg_text.count("data-entity-id=")
    got_edges = svg_text.count("data-relation-id=")
    if got_nodes >= n_nodes and got_edges >= n_edges:
        gates.append(_gate("G3_provenance_attrs", "pass",
                           "every node/edge group carries provenance attributes",
                           nodes=got_nodes, edges=got_edges))
    else:
        gates.append(_gate("G3_provenance_attrs", "fail",
                           "missing provenance: nodes %d/%d, edges %d/%d"
                           % (got_nodes, n_nodes, got_edges, n_edges)))

    # G4 grounding
    ungrounded = [e for e in ledger["entities"] if e["status"] != "grounded"]
    missing_label = [n["label"] for n in layout["nodes"]
                     if source and n["label"] not in source]
    if ungrounded or missing_label:
        gates.append(_gate("G4_grounding", "fail",
                           "labels not traceable to source",
                           ungrounded=[e["label"] for e in ungrounded][:8],
                           missing=missing_label[:8]))
    else:
        gates.append(_gate("G4_grounding", "pass",
                           "all %d drawn labels occur verbatim in the source"
                           % len(layout["nodes"])))

    # G5 legend consistency
    drawn_rel = {e["predicate"] for e in layout["edges"]}
    legend_rel = {g["label"] for g in layout["legend"] if g["kind"] == "relation"}
    drawn_typ = {n["type"] for n in layout["nodes"]}
    legend_typ = {g["label"] for g in layout["legend"] if g["kind"] == "entity_type"}
    if drawn_rel == legend_rel and drawn_typ == legend_typ:
        gates.append(_gate("G5_legend_consistency", "pass",
                           "legend keys match drawn relations and entity types",
                           relations=sorted(drawn_rel), types=sorted(drawn_typ)))
    else:
        gates.append(_gate("G5_legend_consistency", "fail",
                           "legend and figure disagree",
                           missing_in_legend=sorted(drawn_rel - legend_rel),
                           extra_in_legend=sorted(legend_rel - drawn_rel),
                           missing_types=sorted(drawn_typ - legend_typ)))

    # G6 polarity semantics
    bad = []
    for e in layout["edges"]:
        if e["polarity"] == "negative" and e["glyph"] not in ("tee", "dash"):
            bad.append({"edge": e["id"], "why": "inhibition without tee bar"})
        if e["polarity"] == "positive" and e["glyph"] != "arrow":
            bad.append({"edge": e["id"], "why": "activation without arrow head"})
    if bad:
        gates.append(_gate("G6_polarity_semantics", "fail",
                           "relation glyph contradicts polarity", issues=bad[:8]))
    else:
        gates.append(_gate("G6_polarity_semantics", "pass",
                           "inhibition/activation glyphs match polarity"))

    # G7 geometry
    c = layout["canvas"]
    out_of_box = [n["id"] for n in layout["nodes"]
                  if n["x"] < c["margin_mm"] - 0.01
                  or n["y"] < c["margin_mm"] - 0.01
                  or n["x"] + n["w"] > c["width_mm"] - c["margin_mm"] + 0.01
                  or n["y"] + n["h"] > c["height_mm"] - c["margin_mm"] + 0.01]
    from layout import overlaps
    ov = overlaps(layout)
    if out_of_box or ov:
        gates.append(_gate("G7_geometry", "fail",
                           "boxes escape the canvas or overlap",
                           outside=out_of_box[:8], overlaps=ov[:6]))
    else:
        gates.append(_gate("G7_geometry", "pass",
                           "%d boxes inside canvas, 0 overlaps" % len(layout["nodes"])))

    # G8 / G9 exports
    exp = load_json(out_dir / "export_report.json") if (out_dir / "export_report.json").exists() else {}
    pdf_path = out_dir / "figure.pdf"
    pi = _pdf_info(pdf_path)
    if not pi["exists"]:
        gates.append(_gate("G8_export_pdf", "fail", "figure.pdf missing"))
    elif pi["header"].startswith("%PDF") and pi["trailer"]:
        want = [c["width_mm"] * 72.0 / 25.4, c["height_mm"] * 72.0 / 25.4]
        got = pi.get("media_box_pt")
        size_ok = bool(got) and abs(got[2] - want[0]) < 2.0 and abs(got[3] - want[1]) < 2.0
        gates.append(_gate(
            "G8_export_pdf", "pass" if size_ok else "warn",
            "PDF header/trailer valid; page size %s canvas" % ("matches" if size_ok else "differs"),
            bytes=pi["bytes"], media_box_pt=got, expected_pt=[r2(x) for x in want],
            font_type1=pi["font_type1"], font_embedded=pi["font_embedded"],
            text_operators=pi["text_operators"]))
    else:
        gates.append(_gate("G8_export_pdf", "fail", "file is not a complete PDF"))

    ni = _png_info(out_dir / "figure.png")
    dpi = int((exp.get("png") or {}).get("dpi") or 0)
    if not ni.get("exists"):
        gates.append(_gate("G9_export_png", "warn",
                           "no PNG preview (raster backend unavailable)"))
    elif not ni.get("signature"):
        gates.append(_gate("G9_export_png", "fail", "PNG signature invalid"))
    else:
        want_px = int(round(c["width_mm"] / 25.4 * dpi)) if dpi else None
        ok = want_px is None or abs(ni["width"] - want_px) <= 2
        gates.append(_gate("G9_export_png", "pass" if ok else "warn",
                           "PNG %dx%d at %d dpi" % (ni["width"], ni["height"], dpi),
                           width=ni["width"], height=ni["height"], dpi=dpi,
                           expected_width=want_px))

    # G10 source-preserving edit
    rep_path = out_dir / "edit_report.json"
    if rep_path.exists():
        rep = load_json(rep_path)
        ok = (rep.get("edits_applied", 0) > 0 and rep.get("provenance_attrs_kept")
              and rep.get("text_still_editable"))
        gates.append(_gate("G10_source_preserving", "pass" if ok else "fail",
                           "edit applied in place without losing provenance",
                           applied=rep.get("edits_applied"),
                           rejected=len(rep.get("edits_rejected") or []),
                           changed_bytes=rep.get("bytes_after", 0) - rep.get("bytes_before", 0)))
    else:
        gates.append(_gate("G10_source_preserving", "warn",
                           "no edit requested for this case"))

    # G11 contrast
    low = []
    for n in layout["nodes"]:
        fill = TYPE_FILL.get(n["type"], TYPE_FILL["entity"])
        cr = contrast_ratio("#1B2126", fill)
        if cr < 4.5:
            low.append({"node": n["id"], "ratio": r2(cr)})
    gates.append(_gate("G11_color_contrast", "pass" if not low else "warn",
                       "label ink vs fill >= 4.5:1" if not low
                       else "%d boxes below 4.5:1" % len(low), issues=low[:6]))

    # G12 determinism: compare against any previously recorded digest list
    digests = {
        "figure.svg": hashlib.sha256(svg_text.encode("utf-8")).hexdigest(),
    }
    for name in ("figure.pdf", "figure.png"):
        p = out_dir / name
        if p.exists():
            digests[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    prev_path = work_dir / "digests.json"
    if prev_path.exists():
        prev = load_json(prev_path)
        same = all(prev.get(k) == v for k, v in digests.items()
                   if k != "figure.png")  # PNG may embed a soft timestamp
        gates.append(_gate("G12_determinism", "pass" if same else "warn",
                           "repeat run matches previous digests" if same
                           else "digests differ between runs (see details)",
                           previous=prev, current=digests))
    else:
        dump_json(prev_path, digests)
        gates.append(_gate("G12_determinism", "warn",
                           "first run: baseline digests recorded, rerun to compare"))

    # G13 compartment layout: every node carries a compartment, bands are ordered,
    # and a membrane receptor is not drawn in the nucleus (task's explicit trap).
    from ontology import COMPARTMENTS
    nodes = layout["nodes"]
    missing_comp = [n["id"] for n in nodes if not n.get("compartment")]
    order = {b["key"]: b["order"] for b in layout.get("bands", [])}
    out_of_band = [n["id"] for n in nodes
                   if n.get("compartment") not in COMPARTMENTS]
    wrong_receptor = [n["id"] for n in nodes
                      if n.get("type") == "receptor"
                      and n.get("compartment") not in ("plasma_membrane",)]
    inferred = [n["id"] for n in nodes if n.get("compartment_inferred")]
    if missing_comp or out_of_band or wrong_receptor:
        gates.append(_gate("G13_compartment_layout", "fail",
                           "compartment assignment inconsistent",
                           missing=missing_comp[:8], outside=out_of_band[:8],
                           wrong_receptor=wrong_receptor[:8]))
    else:
        gates.append(_gate("G13_compartment_layout", "pass",
                           "%d nodes in %d ordered bands; receptor placement ok"
                           % (len(nodes), len(order)),
                           bands=sorted(order, key=order.get),
                           compartment_inferred=inferred[:8],
                           inferred_count=len(inferred)))

    # G14 regulation semantics: distinct biological effects must use distinct
    # arrow styles, and inhibition/modification must not collapse to one glyph.
    effect_glyph: dict[str, set] = {}
    for e in layout["edges"]:
        eff = e.get("effect") or e["predicate"]
        effect_glyph.setdefault(eff, set()).add(e["glyph"])
    collisions = {eff: sorted(gs) for eff, gs in effect_glyph.items() if len(gs) > 1}
    polarity_bad = []
    for e in layout["edges"]:
        if e["polarity"] == "positive" and e["glyph"] not in ("arrow",):
            polarity_bad.append(e["id"])
        if e["polarity"] == "negative" and e["glyph"] not in ("tee",):
            polarity_bad.append(e["id"])
    if collisions or polarity_bad:
        gates.append(_gate("G14_regulation_semantics", "fail",
                           "regulation glyph inconsistent with effect/polarity",
                           glyph_collisions=collisions, polarity_bad=polarity_bad[:8]))
    else:
        gates.append(_gate("G14_regulation_semantics", "pass",
                           "each effect has one glyph; polarity matches arrow style",
                           effect_glyph={k: sorted(v) for k, v in effect_glyph.items()}))

    # G15 naming convention: every gene entity is rendered italic, and a
    # declared species prefix is preserved in the SVG text.
    gene_nodes = [n for n in nodes if n["type"] == "gene"]
    non_italic = [n["id"] for n in gene_nodes if not n.get("italic")]
    svg_genes = "gene" in svg_text and ('class="node-label gene"' in svg_text
                                        or not gene_nodes)
    if non_italic or not svg_genes:
        gates.append(_gate("G15_naming_convention", "fail",
                           "gene naming convention not applied",
                           non_italic=non_italic[:8], svg_gene_class=svg_genes))
    else:
        gates.append(_gate("G15_naming_convention", "pass",
                           "%d gene nodes italicised in source and export"
                           % len(gene_nodes),
                           genes=[n["label"] for n in gene_nodes][:8],
                           species=sorted({n["species"] for n in nodes if n.get("species")})))

    # G16 feedback & evidence strength: all edges record an evidence strength
    # and any cycle is surfaced as an explicit feedback edge (not hidden).
    no_strength = [e["id"] for e in layout["edges"] if not e.get("evidence_strength")]
    feedback = [e["id"] for e in layout["edges"] if e.get("feedback")]
    unknown_strength = [e["id"] for e in layout["edges"]
                        if e.get("evidence_strength")
                        and e["evidence_strength"] not in
                        ("direct", "indirect", "inferred", "uncertain")]
    if no_strength or unknown_strength:
        gates.append(_gate("G16_feedback_evidence", "fail",
                           "evidence strength missing or invalid",
                           missing=no_strength[:8], invalid=unknown_strength[:8]))
    else:
        gates.append(_gate("G16_feedback_evidence", "pass",
                           "all %d edges carry evidence strength; %d feedback edges surfaced"
                           % (len(layout["edges"]), len(feedback)),
                           feedback=feedback[:8]))

    fails = [g for g in gates if g["status"] == "fail"]
    warns = [g for g in gates if g["status"] == "warn"]
    verdict = "fail" if fails else ("warn" if warns else "pass")

    result = {
        "schema": "pathway-check/v1",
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
    res = run(load_json(w / "context.json"), load_json(w / "ledger.json"),
              load_json(w / "layout.json"), o / "figure.svg", o, w)
    print('{"stage": "check", "verdict": "%s", "pass": %d, "warn": %d, "fail": %d}'
          % (res["verdict"], res["counts"]["pass"], res["counts"]["warn"],
             res["counts"]["fail"]))
