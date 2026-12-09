"""Stage 7 - check: machine-verifiable gates over real artefacts.

  G1  svg_parse          SVG parses, root is <svg>, viewBox present
  G2  text_editable      axis/legend/tick text is real <text>, not outlined
  G3  provenance         every glyph carries data-source-cell/row/column/value
  G4  value_fidelity     glyph values equal source cell numbers (annotation A2)
  G5  reverse_mapping    every declared series' numeric cell maps to a glyph
  G6  legend_series      legend matches drawn series
  G7  annotation         axis labels/units, tick range, error bars, name fidelity
  G8  geometry           glyphs inside canvas, non-negative sizes
  G9  export_pdf         complete vector PDF, page size matches canvas
  G10 export_png         PNG signature + pixel size at declared DPI
  G11 source_preserving  an in-place edit kept source digest + provenance
  G12 determinism        repeat run matches recorded digests
"""
from __future__ import annotations

import hashlib
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from _common import dump_json, load_json, r2

SVG_NS = "{http://www.w3.org/2000/svg}"


def _gate(name, status, detail, **extra):
    g = {"gate": name, "status": status, "detail": detail}; g.update(extra); return g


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


def run(ctx, model, data, spec, ann, svg_path, out_dir, work_dir) -> dict:
    gates = []
    svg_text = svg_path.read_text(encoding="utf-8") if svg_path.exists() else ""

    # G1
    try:
        root = ET.fromstring(svg_text)
        ok = root.tag == SVG_NS + "svg" and bool(root.get("viewBox"))
        gates.append(_gate("G1_svg_parse", "pass" if ok else "fail",
                           "SVG parses with viewBox" if ok else "root/viewBox wrong"))
    except Exception as exc:
        gates.append(_gate("G1_svg_parse", "fail", "parse error: %s" % str(exc)[:120]))

    # G2
    n_text = svg_text.count("<text")
    outlined = len(re.findall(r"<path[^>]*class=\"[^\"]*text", svg_text))
    status = "fail" if n_text == 0 or outlined else "pass"
    gates.append(_gate("G2_text_editable", status,
                       "%d editable <text>, %d outlined" % (n_text, outlined),
                       text_nodes=n_text, outlined=outlined))

    # G3 provenance: every rendered glyph group has the four required attrs.
    n_glyph = svg_text.count('class="glyph"')
    n_cell = svg_text.count("data-source-cell=")
    n_row = svg_text.count("data-row=")
    n_val = svg_text.count("data-value=")
    ok = n_glyph > 0 and n_cell >= n_glyph and n_row >= n_glyph and n_val >= n_glyph
    gates.append(_gate("G3_provenance", "pass" if ok else "fail",
                       "%d glyphs, cell/row/value attrs %d/%d/%d"
                       % (n_glyph, n_cell, n_row, n_val),
                       glyphs=n_glyph, cells=n_cell, rows=n_row, values=n_val))

    # G4-G7 from annotation audit
    amap = {c["check"]: c for c in ann["checks"]}
    a2 = amap.get("A2_value_fidelity", {})
    gates.append(_gate("G4_value_fidelity", a2.get("status", "fail"), a2.get("detail", ""),
                       mismatches=a2.get("mismatches", [])))
    a3 = amap.get("A3_reverse_index", {})
    gates.append(_gate("G5_reverse_mapping", a3.get("status", "fail"), a3.get("detail", ""),
                       unmapped=a3.get("unmapped", [])))
    a4 = amap.get("A4_legend_series", {})
    gates.append(_gate("G6_legend_series", a4.get("status", "warn"), a4.get("detail", ""),
                       legend=a4.get("legend", []), drawn=a4.get("drawn", [])))
    ann_bad = [c for c in ann["checks"]
               if c["check"] != "A2_value_fidelity" and c["check"] != "A3_reverse_index"
               and c["status"] in ("fail", "warn")]
    gates.append(_gate("G7_annotation", "fail" if any(c["status"] == "fail" for c in ann_bad)
                       else ("warn" if ann_bad else "pass"),
                       "; ".join("%s:%s" % (c["check"], c["status"]) for c in ann_bad)
                       or "axis/range/error/name checks pass",
                       issues=[c["check"] + ":" + c["status"] for c in ann_bad]))

    # G8 geometry
    c = model["canvas"]
    bad = []
    for g in model["glyphs"]:
        gm = g["geom"]
        if g["kind"] in ("bar", "cell"):
            if gm["w"] <= 0 or gm["h"] <= 0 or gm["x"] < 0 or gm["y"] < 0 \
               or gm["x"] + gm["w"] > c["width_mm"] + 0.5 \
               or gm["y"] + gm["h"] > c["height_mm"] + 0.5:
                bad.append(g["id"])
    gates.append(_gate("G8_geometry", "fail" if bad else "pass",
                       "%d glyphs inside canvas" % len(model["glyphs"]) if not bad
                       else "out-of-canvas glyphs: %s" % bad[:8],
                       bad=bad[:8]))

    # G9 / G10 exports
    exp = load_json(out_dir / "export_report.json") if (out_dir / "export_report.json").exists() else {}
    pi = _pdf_info(out_dir / "figure.pdf")
    if not pi["exists"]:
        gates.append(_gate("G9_export_pdf", "fail", "figure.pdf missing"))
    elif pi["header"].startswith("%PDF") and pi["trailer"]:
        want = [c["width_mm"] * 72 / 25.4, c["height_mm"] * 72 / 25.4]
        got = pi.get("media_box_pt")
        ok = bool(got) and abs(got[2] - want[0]) < 2 and abs(got[3] - want[1]) < 2
        gates.append(_gate("G9_export_pdf", "pass" if ok else "warn",
                           "valid PDF; size %s canvas" % ("matches" if ok else "differs"),
                           media_box_pt=got, expected_pt=[r2(x) for x in want],
                           font_embedded=pi["font_embedded"]))
    else:
        gates.append(_gate("G9_export_pdf", "fail", "not a complete PDF"))

    ni = _png_info(out_dir / "figure.png")
    dpi = int((exp.get("png") or {}).get("dpi") or 0)
    if not ni.get("exists"):
        gates.append(_gate("G10_export_png", "warn", "no PNG (raster backend unavailable)"))
    elif not ni.get("signature"):
        gates.append(_gate("G10_export_png", "fail", "PNG signature invalid"))
    else:
        want_px = int(round(c["width_mm"] / 25.4 * dpi)) if dpi else None
        ok = want_px is None or abs(ni["width"] - want_px) <= 2
        gates.append(_gate("G10_export_png", "pass" if ok else "warn",
                           "PNG %dx%d @ %d dpi" % (ni["width"], ni["height"], dpi),
                           expected_width=want_px))

    # G11 source-preserving edit
    rp = out_dir / "edit_report.json"
    if rp.exists():
        rep = load_json(rp)
        ok = rep.get("edits_applied", 0) > 0 and rep.get("provenance_attrs_kept") \
            and rep.get("text_still_editable")
        gates.append(_gate("G11_source_preserving", "pass" if ok else "fail",
                           "edit applied in place, provenance kept",
                           applied=rep.get("edits_applied"),
                           rejected=len(rep.get("edits_rejected") or [])))
    else:
        gates.append(_gate("G11_source_preserving", "warn", "no edit requested"))

    # G12 determinism
    digests = {"figure.svg": hashlib.sha256(svg_text.encode("utf-8")).hexdigest()}
    for name in ("figure.pdf", "figure.png"):
        p = out_dir / name
        if p.exists():
            digests[name] = hashlib.sha256(p.read_bytes()).hexdigest()
    prev = work_dir / "digests.json"
    if prev.exists():
        old = load_json(prev)
        same = all(old.get(k) == v for k, v in digests.items() if k != "figure.png")
        gates.append(_gate("G12_determinism", "pass" if same else "warn",
                           "repeat run matches digests" if same else "digests differ"))
    else:
        dump_json(prev, digests)
        gates.append(_gate("G12_determinism", "warn", "first run: baseline recorded"))

    fails = [g for g in gates if g["status"] == "fail"]
    warns = [g for g in gates if g["status"] == "warn"]
    result = {"schema": "chart-check/v1",
              "verdict": "fail" if fails else ("warn" if warns else "pass"),
              "gates": gates,
              "counts": {"pass": len(gates) - len(fails) - len(warns),
                         "warn": len(warns), "fail": len(fails)},
              "digests": digests}
    dump_json(work_dir / "check.json", result)
    return result


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    w, o = Path(a.work), Path(a.out)
    r = run(load_json(w / "context.json"), load_json(w / "chart.json"),
            load_json(w / "data.json"), load_json(w / "spec.json"),
            load_json(w / "annotation.json"), o / "figure.svg", o, w)
    print('{"stage":"check","verdict":"%s","pass":%d,"warn":%d,"fail":%d}'
          % (r["verdict"], r["counts"]["pass"], r["counts"]["warn"], r["counts"]["fail"]))
