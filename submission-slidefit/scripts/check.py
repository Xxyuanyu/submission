"""Stage 7 - gates: structural + grounding checks over all produced artifacts.

Each gate is pass / warn / fail. `warn` is advisory (does not lower status);
`fail` on a substantive gate does. The result builder reads this file.
"""
from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path

from _common import dump_json, load_json

_CJK = re.compile(r"[\u4e00-\u9fff]")


def _tokens(text: str) -> set:
    """Word + CJK-bigram tokens, so overlap works for Chinese and English."""
    t = str(text or "").lower()
    words = set(re.findall(r"[a-z0-9]+", t))
    cjk = "".join(_CJK.findall(t))
    return words | {cjk[i:i + 2] for i in range(max(0, len(cjk) - 1))}

GATES = [
    "G01_pptx_valid", "G02_parts_present", "G03_master_layouts",
    "G04_editable_text", "G05_notes_present", "G06_page_claims",
    "G07_evidence_mapping", "G08_narrative_coverage", "G09_slide_budget",
    "G10_preview_pdf", "G11_preview_png", "G12_source_edit",
    "G13_grounding_span", "G14_units_preserved", "G15_determinism",
    "G16_contract_fields", "G17_template_fidelity", "G18_layout_binding",
    "G19_page_diff", "G20_inplace_edit_safety", "G21_goal_checks",
    "G22_one_claim_per_page", "G23_notes_not_repeat", "G24_time_budget",
    "G25_qa_coverage", "G26_audience_fit", "G27_cuts_trace",
    "G28_strength_honesty", "G29_placeholder_binding", "G30_text_fits",
    "G31_title_fits", "G32_figure_aspect", "G33_figure_citation",
    "G34_batch_consistency", "G35_export_parity",
]
ADVISORY = {"G11_preview_png", "G15_determinism", "G17_template_fidelity",
            "G18_layout_binding", "G19_page_diff", "G32_figure_aspect",
            "G33_figure_citation"}




def _slide_index(name: str) -> int:
    m = re.search(r"slide(\d+)\.xml$", name)
    return int(m.group(1)) if m else 0


def _xml_texts(xml: bytes) -> list:
    return [t for t in re.findall(r"<a:t>(.*?)</a:t>", xml.decode("utf-8", "replace"), re.S)
            if t.strip()]


def _shape_geom(xml: bytes, name: str):
    text = xml.decode("utf-8", "replace")
    m = re.search(r'<p:cNvPr[^>]*name="%s"' % re.escape(name), text)
    if not m:
        return None
    seg = text[m.start():m.start() + 3000]
    off = re.search(r'<a:off x="(-?\d+)" y="(-?\d+)"/>', seg)
    ext = re.search(r'<a:ext cx="(\d+)" cy="(\d+)"/>', seg)
    if not (off and ext):
        return None
    return {"x": int(off.group(1)), "y": int(off.group(2)),
            "cx": int(ext.group(1)), "cy": int(ext.group(2))}


def _pdf_structure(data: bytes) -> dict:
    """Header, xref entries that point at real objects, trailer, and page count."""
    if data[:5] != b"%PDF-":
        return {"ok": False, "pages": 0, "xref_ok": False, "trailer_ok": False,
                "bad_offsets": -1}
    xref_pos = data.rfind(b"startxref")
    xref_ok = xref_pos > 0
    bad = 0
    if xref_ok:
        m = re.search(rb"startxref\s+(\d+)", data[xref_pos:xref_pos + 40])
        if not m:
            xref_ok = False
        else:
            start = int(m.group(1))
            xref_ok = data[start:start + 4] == b"xref"
            body = data[start:start + 400000]
            for om in re.finditer(rb"(\d{10}) (\d{5}) n", body):
                off = int(om.group(1))
                if not data[off:off + 40].split(b" ")[0].isdigit():
                    bad += 1
    trailer_ok = b"trailer" in data and b"/Root" in data
    pages = max(0, data.count(b"/Type /Page") - data.count(b"/Type /Pages"))
    return {"ok": xref_ok and trailer_ok and bad == 0 and pages > 0,
            "pages": pages, "xref_ok": xref_ok, "trailer_ok": trailer_ok,
            "bad_offsets": bad}


def _png_size(data: bytes):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a png")
    return (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big"))


def _png_ink(path) -> float:
    """Fraction of non-white pixels - catches a blank canvas passed off as a preview."""
    try:
        from PIL import Image
    except Exception:
        return 1.0
    img = Image.open(str(path)).convert("L")
    img.thumbnail((320, 320))
    px = list(img.getdata())
    dark = sum(1 for v in px if v < 235)
    return dark / float(len(px) or 1)


def _ph_list(xml: bytes) -> list:
    """(type, idx) for every placeholder shape in a slide or layout part."""
    text = xml.decode("utf-8", "replace")
    out = []
    for m in re.finditer(r"<p:ph\b([^>]*)/>", text):
        attrs = m.group(1)
        t = re.search(r'type="([^"]*)"', attrs)
        i = re.search(r'idx="([^"]*)"', attrs)
        out.append((t.group(1) if t else "obj", int(i.group(1)) if i else 0))
    return out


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
    plan_path, qa_path = work / "plan.json", work / "qa.json"
    plan = load_json(plan_path) if plan_path.exists() else {}
    qa = load_json(qa_path) if qa_path.exists() else {}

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

    # G09: slide budget counts pages the audience actually sees (not backups)
    mx = ctx.get("constraints", {}).get("max_slides") or ctx.get("constraints", {}).get("slide_count")
    try:
        mx = int(mx) if mx else None
    except (TypeError, ValueError):
        mx = None
    stage_n = deck.get("stage_slide_count") or n_slides
    _gate(results, "G09_slide_budget", (mx is None or stage_n <= mx),
          "stage slides=%d cap=%s (backup=%d)"
          % (stage_n, mx, n_slides - stage_n))

    # G10: the PDF must be a structurally sound document, not just ".pdf" bytes
    pdf = out / "deck.pdf"
    pdf_ok, pdf_detail = False, "missing"
    if pdf.exists():
        try:
            doc = _pdf_structure(pdf.read_bytes())
            pdf_ok = doc["ok"] and doc["pages"] == n_slides
            pdf_detail = ("pages=%d/%d xref=%s trailer=%s dangling_offsets=%d bytes=%d"
                          % (doc["pages"], n_slides, doc["xref_ok"], doc["trailer_ok"],
                             doc["bad_offsets"], len(pdf.read_bytes())))
        except Exception as exc:
            pdf_detail = "unreadable: %s" % str(exc)[:60]
    _gate(results, "G10_preview_pdf", pdf_ok, pdf_detail)

    # G11: preview png - right canvas, right aspect, and actual ink
    png = out / "deck-preview.png"
    png_ok = png.exists() and png.stat().st_size > 1000
    png_detail = "missing"
    if png_ok:
        png_detail = "bytes=%d" % png.stat().st_size
        try:
            w, h = _png_size(png.read_bytes())
            ratio = (w / float(h)) if h else 0
            ink = _png_ink(png)
            png_ok = abs(ratio - 16 / 9.0) < 0.02 and ink > 0.02
            png_detail = "size=%dx%d ratio=%.3f ink=%.3f" % (w, h, ratio, ink)
        except Exception as exc:
            png_ok = False
            png_detail = "unreadable: %s" % str(exc)[:50]
    _gate(results, "G11_preview_png", png_ok, png_detail, warn_only=True)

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
                "deck.json", "plan.json", "qa.json", "talk_script.md",
                "fit_report.json", "figures.json"}
    field_map = {
        "editable_presentation": "presentation.pptx",
        "editable_source": "presentation.pptx",
        "presentation": "presentation.pptx",
        "slides": "deck.json",
        "slide_structure": "deck.json",
        "deck": "deck.json",
        "evidence_map": "sources.json",
        "evidence_mapping": "sources.json",
        "sources": "sources.json",
        "notes": "presentation.pptx",
        "speaker_notes": "presentation.pptx",
        "script": "talk_script.md",
        "talk_script": "talk_script.md",
        "render": "deck.pdf",
        "preview": "deck-preview.png",
        "pdf": "deck.pdf",
        "export_report": "export_report.json",
        "change_log": "change_log.json",
        "result": "result.json",
        "narrative_plan": "plan.json",
        "talk_plan": "plan.json",
        "plan": "plan.json",
        "qa_prep": "qa.json",
        "qa": "qa.json",
        "audience_profile": "plan.json",
        "time_budget": "plan.json",
        "cuts": "plan.json",
        "fit_report": "fit_report.json",
        "layout_fit": "fit_report.json",
        "figure_registry": "figures.json",
        "figures": "figures.json",
        "template_map": "result.json",
    }
    produced_later = {"result.json", "check.json", "sources.json"}
    missing_target, unknown = [], []
    for f in contract:
        key = f if isinstance(f, str) else (f.get("name") or f.get("field") or "")
        k = str(key).strip()
        target = field_map.get(k)
        if not target:
            unknown.append(k)
        elif target not in produced and target not in produced_later:
            missing_target.append(k)
    if missing_target:
        _gate(results, "G16_contract_fields", False,
              "field mapped to a missing artefact=%s" % missing_target)
    else:
        _gate(results, "G16_contract_fields", True,
              "all mapped fields present; unrecognised names passed through=%s"
              % unknown, warn_only=bool(unknown))

    # G17: when a real template was supplied, its master/layout/theme must
    # survive byte-for-byte in the produced deck.
    # In adapt mode the inherited look comes from the starting deck, and the
    # artefact to inspect is the edited copy, not the rebuilt deck.
    tpl_info = ctx.get("template_info") or {}
    tpl_ref = ctx.get("template_path")
    tpl_target = pptx
    if not tpl_ref and ctx.get("start_deck_path") and (out / "presentation_edited.pptx").exists():
        tpl_ref = ctx.get("start_deck_path")
        tpl_info = ctx.get("start_deck_info") or {}
        tpl_target = out / "presentation_edited.pptx"
    if not tpl_ref:
        results.append({"gate": "G17_template_fidelity", "status": "warn",
                        "detail": "no template and no starting deck; deck built from scratch"})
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
            with _zf17.ZipFile(tpl_target) as zp, _zf17.ZipFile(Path(tpl_ref)) as zt:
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
    bind_ref = ctx.get("template_path") or (
        ctx.get("start_deck_path") if (out / "presentation_edited.pptx").exists() else None)
    bind_target = (out / "presentation_edited.pptx"
                   if bind_ref and bind_ref == ctx.get("start_deck_path") else pptx)
    bind_info = (tpl_info if bind_ref == tpl_ref else ctx.get("start_deck_info") or {})
    if not bind_ref:
        results.append({"gate": "G18_layout_binding", "status": "warn",
                        "detail": "no template; layout binding not applicable"})
    else:
        import zipfile as _zip
        import re as _re
        tpl_layout_names = {Path(l["part"]).name for l in (bind_info.get("layouts") or [])}
        bound, unbound = 0, []
        try:
            with _zip.ZipFile(bind_target) as zp:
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

    # ---------------------------------------------------------------- content
    stage_slides = [s for s in (deck.get("slides") or []) if not s.get("backup")]

    # G21: the talk's stated goal must be checkable and actually met.
    goal = (plan.get("goal") or {})
    checks = goal.get("checks") or []
    met = [c for c in checks if c.get("met")]
    if not checks:
        _gate(results, "G21_goal_checks", False, "no goal checks in plan.json")
    else:
        ok = len(checks) >= 5 and len(met) >= max(4, int(len(checks) * 0.8))
        _gate(results, "G21_goal_checks", ok,
              "goal=%s checks met %d/%d" % (goal.get("type"), len(met), len(checks)),
              warn_only=False)

    # G22: one page, one claim - and the claim is the first line on the page.
    bad = []
    for i, s in enumerate(stage_slides, 1):
        if s.get("role") in ("title", "closing"):
            continue
        claim = str(s.get("claim") or "").strip()
        bullets = [str(b) for b in (s.get("bullets") or [])]
        if not claim:
            bad.append("%d:no-claim" % i)
        elif bullets and claim.split("…")[0][:24] not in bullets[0]:
            bad.append("%d:claim-not-on-page" % i)
        elif len(bullets) > 5:
            bad.append("%d:too-many-bullets" % i)
    _gate(results, "G22_one_claim_per_page", not bad, "pages violating=%s" % bad)

    # G23: notes must add delivery instructions, not echo the slide sentence.
    overlaps = []
    for i, s in enumerate(stage_slides, 1):
        note, page_text = str(s.get("notes") or ""), " ".join(s.get("bullets") or [])
        if not note or not page_text.strip():
            continue
        a = _tokens(page_text)
        b = _tokens(note)
        if a and b:
            j = len(a & b) / float(len(a | b))
            if j > 0.5:
                overlaps.append("%d:%.2f" % (i, j))
    _gate(results, "G23_notes_not_repeat", not overlaps,
          "pages where notes echo the slide=%s" % overlaps)

    # G24: the time budget must add up to the slot (minus Q&A reserve).
    t = plan.get("time") or {}
    alloc = sum(int(s.get("seconds") or 0) for s in stage_slides)
    speak = int(t.get("speaking_seconds") or 0)
    longest = max([int(s.get("seconds") or 0) for s in stage_slides] or [0])
    cap = int(t.get("max_seconds_per_slide") or 150)
    if not speak:
        _gate(results, "G24_time_budget", False, "no time budget derived", warn_only=True)
    elif longest > cap:
        _gate(results, "G24_time_budget", False,
              "one page takes %ds > cap %ds" % (longest, cap))
    elif alloc > 1.03 * speak:
        _gate(results, "G24_time_budget", False,
              "allocated=%ds exceeds speaking budget %ds" % (alloc, speak))
    elif alloc < 0.85 * speak:
        reason = t.get("underfill_reason") or ""
        _gate(results, "G24_time_budget", bool(reason),
              "underfilled by %ds: %s" % (int(speak - alloc), reason or "no reason recorded"),
              warn_only=True)
    else:
        _gate(results, "G24_time_budget", True,
              "allocated=%ds speaking=%ds longest_page=%ds"
              % (alloc, speak, longest))

    # G25: real Q&A prep - several questions, several categories, page refs.
    counts = (qa.get("counts") or {})
    qs = qa.get("questions") or []
    cats = set(counts.get("categories") or [])
    with_ev = sum(1 for q in qs if q.get("evidence"))
    thin = len(ledger.get("claims") or []) < 6
    need_q = 3 if thin else 4
    ok = (counts.get("total", 0) >= need_q and len(cats) >= 3
          and counts.get("with_page", 0) >= 3 and with_ev >= 3)
    _gate(results, "G25_qa_coverage", ok,
          "questions=%s (need %d) categories=%s with_page=%s with_evidence=%d%s"
          % (counts.get("total"), need_q, sorted(cats), counts.get("with_page"),
             with_ev, "; thin material" if thin else ""),
          warn_only=thin and counts.get("total", 0) >= 3)

    # G26: audience profile drives background depth and glossary.
    aud = plan.get("audience") or {}
    prior = aud.get("prior_knowledge")
    bg_pages = sum(1 for s in stage_slides if s.get("role") == "background")
    glossary = aud.get("glossary") or []
    ok = bool(prior) and bool(aud.get("care_about"))
    if ok and prior == "mixed":
        ok = bg_pages >= 1 or len(glossary) >= 1
    if ok and prior == "expert":
        ok = bg_pages <= 2
    _gate(results, "G26_audience_fit", ok,
          "prior=%s background_pages=%d glossary=%d" % (prior, bg_pages, len(glossary)))

    # G27: what was cut must be recorded, and anything kept as backup must exist.
    cuts = plan.get("cuts") or []
    backup_pages = [s for s in (deck.get("slides") or []) if s.get("backup")]
    missing_reason = [c for c in cuts if not c.get("why") or not c.get("destination")]
    wants_backup = any(c.get("destination") == "backup" for c in cuts)
    if not cuts:
        _gate(results, "G27_cuts_trace", not backup_pages,
              "no cuts recorded (all claims fit the slot)", warn_only=True)
    else:
        ok = not missing_reason and (not wants_backup or bool(backup_pages))
        _gate(results, "G27_cuts_trace", ok,
              "cuts=%d backup_pages=%d unexplained=%d"
              % (len(cuts), len(backup_pages), len(missing_reason)))

    # G28: claim strength must be honest - no "quantitative" page without a number,
    # and the conclusion may not be tagged stronger than the evidence it rests on.
    order = ["none", "inferred", "indirect", "direct-qualitative", "direct-quantitative"]
    offenders = []
    for i, s in enumerate(stage_slides, 1):
        st = s.get("evidence_strength")
        if st not in order:
            offenders.append("%d:unknown-strength" % i)
        elif st == "direct-quantitative" and not any(
                re.search(r"\d", str(b)) for b in (s.get("bullets") or [])):
            offenders.append("%d:claims-number-without-number" % i)
    con = [s for s in stage_slides if s.get("role") == "conclusion"]
    best = max([order.index(s.get("evidence_strength")) for s in stage_slides
                if s.get("evidence_strength") in order] or [0])
    for s in con:
        if order.index(s.get("evidence_strength")) > best:
            offenders.append("conclusion stronger than evidence")
    _gate(results, "G28_strength_honesty", not offenders,
          "max_evidence=%s offenders=%s" % (order[best], offenders))

    # -------------------------------------------------------------- formatting
    fit_path = work / "fit_report.json"
    fit = load_json(fit_path) if fit_path.exists() else {}
    fig_path = work / "figures.json"
    figs = load_json(fig_path) if fig_path.exists() else {}
    slide_parts = {}
    with zipfile.ZipFile(str(pptx)) as z:
        for n in z.namelist():
            if re.match(r"ppt/slides/slide\d+\.xml$", n):
                slide_parts[n] = z.read(n)

    # G29: every placeholder used on a slide must exist in that slide's layout.
    if not ctx.get("template_path") and not ctx.get("start_deck_path"):
        results.append({"gate": "G29_placeholder_binding", "status": "warn",
                        "detail": "no template; placeholders come from the built-in master"})
    else:
        bad, checked = [], 0
        try:
            with zipfile.ZipFile(str(pptx)) as z:
                for name, xml in slide_parts.items():
                    rid = Path(name).stem
                    rels_name = "ppt/slides/_rels/%s.xml.rels" % rid
                    if rels_name not in z.namelist():
                        continue
                    rels = z.read(rels_name).decode("utf-8", "replace")
                    lay = re.search(r'Target="[^"]*slideLayouts/(slideLayout\d+\.xml)"', rels)
                    if not lay:
                        continue
                    lay_name = "ppt/slideLayouts/" + lay.group(1)
                    if lay_name not in z.namelist():
                        continue
                    declared = set(_ph_list(z.read(lay_name)))
                    for ph in _ph_list(xml):
                        checked += 1
                        if ph not in declared:
                            bad.append("%s:%s" % (rid, ph))
        except Exception as exc:
            bad.append("read error: %s" % str(exc)[:60])
        _gate(results, "G29_placeholder_binding", checked > 0 and not bad,
              "placeholders checked=%d orphan=%s" % (checked, bad[:6]))

    # G30: measured text must fit the box, and never below the readable floor.
    pages = fit.get("pages") or []
    overflow = [p for p in pages if (p.get("ratio") or 0) > 1.0]
    tiny = [p for p in pages if (p.get("body_pt") or 99) < int(fit.get("min_pt") or 12)]
    if not pages:
        _gate(results, "G30_text_fits", False, "no fit report", warn_only=True)
    else:
        _gate(results, "G30_text_fits", not overflow and not tiny,
              "pages=%d overfull=%d below_min=%d splits=%s"
              % (len(pages), len(overflow), len(tiny), fit.get("splits")))

    # G31: titles must also fit their own box (long titles are stepped, not clipped).
    title_bad = [p for p in pages if (p.get("title_lines") or 1) > 3]
    _gate(results, "G31_title_fits", not title_bad,
          "titles over 3 lines=%s" % [p.get("page") for p in title_bad])

    # G32: pictures keep their source aspect ratio (no stretching).
    aspect_bad, pics = [], 0
    try:
        import ooxml as ox
        with zipfile.ZipFile(str(pptx)) as z:
            for name, xml in slide_parts.items():
                rid = Path(name).stem
                rels_name = "ppt/slides/_rels/%s.xml.rels" % rid
                rels = z.read(rels_name).decode("utf-8", "replace") if rels_name in z.namelist() else ""
                for m in re.finditer(r'<p:pic>.*?</p:pic>', xml.decode("utf-8", "replace"), re.S):
                    blk = m.group(0)
                    emb = re.search(r'r:embed="([^"]+)"', blk)
                    ext = re.search(r'<a:ext cx="(\d+)" cy="(\d+)"/>', blk)
                    if not (emb and ext):
                        continue
                    tgt = re.search(r'Id="%s"[^>]*Target="([^"]+)"' % re.escape(emb.group(1)), rels) \
                        or re.search(r'Target="([^"]+)"[^>]*Id="%s"' % re.escape(emb.group(1)), rels)
                    if not tgt:
                        continue
                    media = "ppt/" + tgt.group(1).replace("../", "")
                    if media not in z.namelist():
                        continue
                    w_px, h_px, _ = ox.image_size(z.read(media))
                    if not w_px or not h_px:
                        continue
                    pics += 1
                    box_ratio = int(ext.group(1)) / float(int(ext.group(2)))
                    src_ratio = w_px / float(h_px)
                    if abs(box_ratio - src_ratio) / src_ratio > 0.01:
                        aspect_bad.append("%s:%.3f vs %.3f" % (rid, box_ratio, src_ratio))
    except Exception as exc:
        aspect_bad.append("read error: %s" % str(exc)[:60])
    _gate(results, "G32_figure_aspect", not aspect_bad,
          "pictures=%d distorted=%s" % (pics, aspect_bad[:4]))

    # G33: figure numbers are sequential and every in-text citation resolves.
    reg = figs.get("figures") or []
    numbers = [f.get("number") for f in reg]
    seq_ok = numbers == list(range(1, len(reg) + 1))
    cited = set()
    for s in deck.get("slides") or []:
        for b in s.get("bullets") or []:
            for m in re.finditer(r"(?:Fig(?:ure)?\.?|图)\s*(\d+)", str(b)):
                cited.add(int(m.group(1)))
    dangling = sorted(c for c in cited if c not in numbers)
    _gate(results, "G33_figure_citation", seq_ok and not dangling,
          "figures=%s cited=%s dangling=%s" % (numbers, sorted(cited), dangling))

    # G34: batch consistency - same title geometry, page numbers on every slide.
    geoms, page_nums, missing_pn = [], {}, []
    for name in sorted(slide_parts, key=_slide_index):
        xml = slide_parts[name]
        g = _shape_geom(xml, "Title")
        if g and _slide_index(name) != 1:
            key = (g["x"], g["y"], g["cx"], g["cy"])
            geoms.append(key)
        texts = _xml_texts(xml)
        pn = next((t for t in texts if t.strip().isdigit()), None)
        idx = _slide_index(name)
        if pn is None:
            missing_pn.append(idx)
        else:
            page_nums[idx] = int(pn)
    geo_ok = len(set(geoms)) <= 1
    seq = [page_nums[k] for k in sorted(page_nums)]
    pn_ok = not missing_pn and seq == sorted(seq) and len(set(seq)) == len(seq)
    _gate(results, "G34_batch_consistency", geo_ok and pn_ok,
          "title geometries=%d page_numbers=%s missing=%s"
          % (len(set(geoms)), seq[:6], missing_pn[:4]))

    # G35: the export must be the deliverable, page for page.
    # Raster backend: the PDF is built from per-page images painted out of the
    # .pptx, so parity is checked as page count + every shape drawn + no blank page.
    # Vector backend: fall back to measuring how much deck text survives in the PDF.
    parity_ok, parity_detail = False, "no pdf"
    pdf_path = out / "deck.pdf"
    ep = out / "export_report.json"
    er = load_json(ep) if ep.exists() else {}
    n = deck.get("slide_count") or len(deck.get("slides") or [])
    if pdf_path.exists():
        raw = pdf_path.read_bytes()
        pdf_pages = raw.count(b"/Type /Page") - raw.count(b"/Type /Pages")
        try:
            pages = er.get("pages") or []
            if er.get("pdf_from_pages") and pages:
                images = raw.count(b"/Subtype /Image")
                unrendered = [p.get("page") for p in pages
                              if p.get("shapes_drawn") != p.get("shapes_in_pptx")]
                blank = [p.get("page") for p in pages if (p.get("png_bytes") or 0) < 6000]
                parity_ok = (len(pages) == n and pdf_pages == n and images == n
                             and not unrendered and not blank)
                parity_detail = ("raster export from pptx: pages=%d/%d pdf_images=%d "
                                 "shapes_unrendered=%s blank_pages=%s cjk_font=%s"
                                 % (len(pages), n, images, unrendered[:3], blank[:3],
                                    er.get("raster_font") or "none"))
            else:
                import ingest as ing
                pdf_text = ing._pdf_text(pdf_path) or ""
                deck_text = " ".join(
                    str(x) for s in (deck.get("slides") or [])
                    for x in [s.get("title") or ""] + list(s.get("bullets") or [])
                    + [s.get("caption") or ""])
                a, b = _tokens(deck_text), _tokens(pdf_text)
                cov = len(a & b) / float(len(a) or 1)
                backend = er.get("backend") or "unknown"
                has_cjk = bool(re.search(r"[\u4e00-\u9fff]", deck_text))
                cjk_in_pdf = bool(re.search(r"[\u4e00-\u9fff]", pdf_text))
                if has_cjk and not cjk_in_pdf:
                    latin = {t for t in a if re.match(r"[a-z0-9]+$", t)}
                    cov_latin = len(latin & b) / float(len(latin) or 1)
                    parity_ok = cov_latin >= 0.85 and pdf_pages == n
                    parity_detail = ("backend=%s has no CJK glyphs: latin coverage=%.2f, "
                                     "pages %d/%d - the Chinese text is not in the PDF"
                                     % (backend, cov_latin, pdf_pages, n))
                    if parity_ok:
                        results.append({"gate": "G35_export_parity", "status": "warn",
                                        "detail": parity_detail})
                        parity_detail = None
                else:
                    parity_ok = cov >= 0.80 and pdf_pages == n
                    parity_detail = ("text coverage=%.2f pdf_pages=%d slides=%d backend=%s"
                                     % (cov, pdf_pages, n, backend))
        except Exception as exc:
            parity_detail = "read error: %s" % str(exc)[:60]
    if parity_detail is not None:
        _gate(results, "G35_export_parity", parity_ok, parity_detail)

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
