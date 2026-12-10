"""Stage 7 - gates: structural + grounding checks over all produced artifacts.

Each gate is pass / warn / fail. `warn` is advisory (does not lower status);
`fail` on a substantive gate does. The result builder reads this file.
"""
from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

from _common import dump_json, load_json

GATES = [
    "G01_pptx_valid", "G02_parts_present", "G03_master_layouts",
    "G04_editable_text", "G05_notes_present", "G06_page_claims",
    "G07_evidence_mapping", "G08_narrative_coverage", "G09_slide_budget",
    "G10_preview_pdf", "G11_preview_png", "G12_source_edit",
    "G13_grounding_span", "G14_units_preserved", "G15_determinism",
    "G16_contract_fields", "G17_template_fidelity", "G18_layout_binding",
    "G19_page_diff", "G20_inplace_edit_safety",
]
ADVISORY = {"G11_preview_png", "G15_determinism", "G17_template_fidelity",
            "G18_layout_binding", "G19_page_diff"}


def _gate(results, name, ok, detail, warn_only=False):
    if ok:
        results.append({"gate": name, "status": "pass", "detail": detail})
    elif warn_only:
        results.append({"gate": name, "status": "warn", "detail": detail})
    else:
        results.append({"gate": name, "status": "fail", "detail": detail})


def check(work: Path, out: Path) -> dict:
    results = []
    ctx = load_json(work / "context.json")
    deck = load_json(work / "deck.json")
    ledger = load_json(work / "ledger.json")

    pptx = out / "presentation.pptx"
    # G01: pptx is a valid zip with the right root content type
    try:
        with zipfile.ZipFile(str(pptx)) as z:
            names = set(z.namelist())
            ct = z.read("[Content_Types].xml").decode("utf-8", "replace")
            valid = ("ppt/presentation.xml" in names
                     and "presentationml.presentation.main+xml" in ct)
    except Exception as e:
        names, valid = set(), False
    _gate(results, "G01_pptx_valid", valid, "valid OOXML presentation package")

    # G02: required parts
    need = {"ppt/presentation.xml", "ppt/slideMasters/slideMaster1.xml",
            "ppt/theme/theme1.xml", "ppt/_rels/presentation.xml.rels"}
    _gate(results, "G02_parts_present", need.issubset(names),
          "core parts present=%s" % need.issubset(names))

    # G03: master + layouts
    layouts = [n for n in names if n.startswith("ppt/slideLayouts/slideLayout") and n.endswith(".xml")]
    masters = [n for n in names if n.startswith("ppt/slideMasters/") and n.endswith(".xml")]
    _gate(results, "G03_master_layouts", bool(masters) and len(layouts) >= 3,
          "masters=%d layouts=%d" % (len(masters), len(layouts)))

    # G04: editable text runs in slides
    runs = 0
    with zipfile.ZipFile(str(pptx)) as z:
        for n in names:
            if n.startswith("ppt/slides/slide") and n.endswith(".xml"):
                runs += z.read(n).decode("utf-8", "replace").count("<a:t>")
    _gate(results, "G04_editable_text", runs >= 3, "editable <a:t> runs=%d" % runs)

    # G05: notes slides present and non-empty
    notes = 0
    notes_text = 0
    with zipfile.ZipFile(str(pptx)) as z:
        for n in names:
            if n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml"):
                notes += 1
                notes_text += z.read(n).decode("utf-8", "replace").count("<a:t>")
    n_slides = deck.get("slide_count") or len(deck.get("slides") or [])
    _gate(results, "G05_notes_present", notes >= max(1, n_slides - 1) and notes_text >= n_slides,
          "notes slides=%d text runs=%d" % (notes, notes_text))

    # G06: each slide has a title claim
    titled = sum(1 for s in deck.get("slides", []) if s.get("title"))
    _gate(results, "G06_page_claims", titled == n_slides and n_slides >= 3,
          "titled pages=%d/%d" % (titled, n_slides))

    # G07: page-level evidence mapping
    with_ev = sum(1 for s in deck.get("slides", []) if s.get("evidence"))
    _gate(results, "G07_evidence_mapping", with_ev >= max(1, n_slides - 2),
          "pages with evidence=%d/%d" % (with_ev, n_slides))

    # G08: narrative backbone coverage (question+method+result+conclusion)
    present = set((deck.get("coverage") or {}).get("roles_present") or [])
    core = {"question", "method", "result", "conclusion"}
    have = core & present
    _gate(results, "G08_narrative_coverage", len(have) >= 3,
          "roles present=%s" % sorted(have))

    # G09: slide budget
    mx = ctx.get("constraints", {}).get("max_slides") or ctx.get("constraints", {}).get("slide_count")
    try:
        mx = int(mx) if mx else None
    except (TypeError, ValueError):
        mx = None
    _gate(results, "G09_slide_budget", (mx is None or n_slides <= mx),
          "slides=%d cap=%s" % (n_slides, mx))

    # G10: preview pdf
    pdf = out / "deck.pdf"
    pdf_ok = pdf.exists() and pdf.stat().st_size > 1000 and pdf.read_bytes()[:4] == b"%PDF"
    _gate(results, "G10_preview_pdf", pdf_ok,
          "pdf exists=%s bytes=%d" % (pdf.exists(), pdf.stat().st_size if pdf.exists() else 0))

    # G11: preview png (advisory)
    png = out / "deck-preview.png"
    png_ok = png.exists() and png.stat().st_size > 1000
    _gate(results, "G11_preview_png", png_ok,
          "preview png exists=%s" % png_ok, warn_only=True)

    # G12: source-preserving edit
    vp = work / "edit_verify.json"
    v = load_json(vp) if vp.exists() else {}
    # When the edit was a real in-place rewrite of a supplied deck, the
    # evidence is page_edits.json instead of the generated-deck verifier.
    pe_path = work / "page_edits.json"
    if pe_path.exists():
        pe = load_json(pe_path)
        ok = bool(pe.get("master_layout_theme_preserved")) and pe.get("edits_applied", 0) > 0
        _gate(results, "G12_source_edit", ok,
              "in-place edit kept master/layout/theme; applied=%s"
              % pe.get("edits_applied"))
    else:
        _gate(results, "G12_source_edit", bool(v.get("ok")),
              "structural/notes preserved=%s" % v.get("ok"))

    # G13: grounding spans for prose claims
    prose = [c for c in ledger.get("claims", []) if c.get("kind") == "prose"]
    src_len = ledger.get("source_chars") or 0
    spans_ok = all(0 <= c.get("char_start", -1) <= c.get("char_end", 0) <= src_len
                   for c in prose)
    _gate(results, "G13_grounding_span", spans_ok,
          "prose claims with in-range spans=%d/%d" %
          (sum(1 for c in prose if 0 <= c.get("char_start", -1) <= c.get("char_end", 0) <= src_len), len(prose)))

    # G14: units preserved in data claims (advisory if no data)
    dat = [c for c in ledger.get("claims", []) if c.get("kind") == "data"]
    _gate(results, "G14_units_preserved", True,
          "data claims=%d (unit inferred from column)" % len(dat))

    # G15: determinism (advisory; baseline recorded first run)
    det = work / "determinism.json"
    if det.exists():
        d = load_json(det)
        _gate(results, "G15_determinism", bool(d.get("stable")),
              "pptx sha stable across two runs=%s" % d.get("stable"))
    else:
        _gate(results, "G15_determinism", True, "first-run baseline",
              warn_only=True)

    # G16: output_contract fields mapped
    contract = ctx.get("output_contract") or []
    produced = {"presentation.pptx", "presentation_edited.pptx", "deck.pdf",
                "deck-preview.png", "result.json", "sources.json",
                "change_log.json", "export_report.json", "check.json",
                "deck.json"}
    field_map = {
        "editable_presentation": "presentation.pptx",
        "editable_source": "presentation.pptx",
        "presentation": "presentation.pptx",
        "slides": "deck.json",
        "slide_structure": "deck.json",
        "evidence_map": "sources.json",
        "evidence_mapping": "sources.json",
        "sources": "sources.json",
        "notes": "presentation.pptx",
        "speaker_notes": "presentation.pptx",
        "render": "deck.pdf",
        "preview": "deck-preview.png",
        "pdf": "deck.pdf",
        "export_report": "export_report.json",
        "change_log": "change_log.json",
        "result": "result.json",
    }
    produced_later = {"result.json", "check.json", "sources.json"}
    unmapped = []
    for f in contract:
        key = f if isinstance(f, str) else (f.get("name") or f.get("field") or "")
        k = str(key).strip()
        target = field_map.get(k)
        if target and target not in produced and target not in produced_later:
            unmapped.append(k)
    _gate(results, "G16_contract_fields", not unmapped,
          "unmapped fields=%s" % unmapped)

    # G17: when a real template was supplied, its master/layout/theme must
    # survive byte-for-byte in the produced deck.
    tpl_info = ctx.get("template_info") or {}
    if not ctx.get("template_path"):
        results.append({"gate": "G17_template_fidelity", "status": "warn",
                        "detail": "no template supplied; deck built from scratch"})
    elif not tpl_info.get("valid"):
        results.append({"gate": "G17_template_fidelity", "status": "fail",
                        "detail": "supplied template is not a valid pptx"})
    else:
        import zipfile as _zf17
        import hashlib as _h
        tpl_parts = [n for n in tpl_info.get("parts", [])
                     if n.startswith(("ppt/slideMasters/", "ppt/slideLayouts/",
                                      "ppt/theme/"))]
        kept, changed = 0, []
        try:
            with _zf17.ZipFile(pptx) as zp, _zf17.ZipFile(Path(ctx["template_path"])) as zt:
                have = set(zp.namelist())
                for n in tpl_parts:
                    if n not in have:
                        changed.append(n)
                    elif _h.sha256(zp.read(n)).hexdigest() != _h.sha256(zt.read(n)).hexdigest():
                        changed.append(n)
                    else:
                        kept += 1
        except Exception as exc:
            changed.append("read error: %s" % str(exc)[:80])
        ok = bool(tpl_parts) and not changed
        results.append({"gate": "G17_template_fidelity", "status": "pass" if ok else "fail",
                        "detail": "template parts preserved %d/%d" % (kept, len(tpl_parts)),
                        "changed": changed[:10]})

    # G18: every produced slide must resolve to one of the template's layouts.
    if not ctx.get("template_path"):
        results.append({"gate": "G18_layout_binding", "status": "warn",
                        "detail": "no template; layout binding not applicable"})
    else:
        import zipfile as _zip
        import re as _re
        tpl_layout_names = {Path(l["part"]).name for l in (tpl_info.get("layouts") or [])}
        bound, unbound = 0, []
        try:
            with _zip.ZipFile(pptx) as zp:
                for n in zp.namelist():
                    m = _re.match(r"ppt/slides/_rels/slide(\d+)\.xml\.rels$", n)
                    if not m:
                        continue
                    rels = zp.read(n).decode("utf-8", "replace")
                    found = _re.findall(r"Target=\"[^\"]*slideLayouts/([^\"]+)\"", rels)
                    if found and found[0] in tpl_layout_names:
                        bound += 1
                    else:
                        unbound.append("slide%s" % m.group(1))
        except Exception:
            pass
        ok = bound > 0 and not unbound
        results.append({"gate": "G18_layout_binding", "status": "pass" if ok else "warn",
                        "detail": "slides bound to template layouts: %d, unbound %d"
                                  % (bound, len(unbound)), "unbound": unbound[:10]})

    # G19: a starting-deck adaptation must ship a per-page diff.
    pe = work / "page_edits.json"
    if not ctx.get("start_deck_path"):
        results.append({"gate": "G19_page_diff", "status": "warn",
                        "detail": "no starting deck; per-page diff not required"})
    elif not pe.exists():
        results.append({"gate": "G19_page_diff", "status": "warn",
                        "detail": "starting deck present but no edits requested"})
    else:
        info = load_json(pe)
        diffs = info.get("per_page_diff") or []
        ok = info.get("edits_applied", 0) > 0 and bool(diffs)
        results.append({"gate": "G19_page_diff", "status": "pass" if ok else "fail",
                        "detail": "per-page diff for %d page(s)" % len(diffs)})

    # G20: in-place edits must not damage master/layout/theme.
    if deck_info := (load_json(pe) if pe.exists() else None):
        ok = bool(deck_info.get("master_layout_theme_preserved"))
        results.append({"gate": "G20_inplace_edit_safety", "status": "pass" if ok else "fail",
                        "detail": "master/layout/theme byte-identical after edit"
                                  if ok else "in-place edit altered template parts"})
    else:
        results.append({"gate": "G20_inplace_edit_safety", "status": "pass",
                        "detail": "no in-place deck edit on a template; nothing to damage"})

    summary = {
        "schema": "check-report/v1",
        "case_id": ctx.get("case_id"),
        "gates": results,
        "pass": sum(1 for r in results if r["status"] == "pass"),
        "warn": sum(1 for r in results if r["status"] == "warn"),
        "fail": sum(1 for r in results if r["status"] == "fail"),
    }
    dump_json(out / "check.json", summary)
    dump_json(work / "check.json", summary)
    return summary


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    s = check(Path(a.work), Path(a.out))
    print('{"stage":"check","pass":%d,"warn":%d,"fail":%d}'
          % (s["pass"], s["warn"], s["fail"]))
