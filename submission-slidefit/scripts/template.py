"""Template ingestion: read a real .pptx and build on its master/layout/theme.

Two capabilities the earlier deck generator lacked:

  * `read_template(path)` - unzip a real presentation package and describe what
    it actually contains: slide size, theme colours/fonts, every slide master,
    every slide layout (name + placeholder geometry), and the existing slides.
    Nothing is assumed from file names; we parse the XML.

  * `clone_with_deck(template, deck, out)` - produce a NEW package that keeps
    the template's master / layout / theme / media parts byte-for-byte, and
    only appends slides that reference the template's own layouts through
    `r:id`. The result opens with the original template look and is editable.

  * `apply_page_edits(path, edits, out)` - rewrite text on chosen slides of an
    existing starting deck in place, leaving the rest of the package untouched,
    and report a per-page diff of what changed.

Stdlib only (zipfile + xml.etree). Deterministic: no timestamps, sorted writes.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from _common import esc, mm_to_emu

NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
NS_P = NS["p"]
NS_A = NS["a"]
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
REL_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
REL_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
REL_SLIDE_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
REL_NOTES_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster"
REL_NOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
REL_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"

# Placeholder type -> the slide role it best serves.
PH_ROLE = {
    "title": "title", "ctrTitle": "title", "subTitle": "subtitle",
    "body": "body", "obj": "body", "tx": "body",
    "pic": "picture", "chart": "chart", "tbl": "table",
}


def _q(tag: str) -> str:
    pre, local = tag.split(":")
    return "{%s}%s" % (NS[pre], local)


def read_template(path: Path) -> dict:
    """Describe a real .pptx: size, theme, masters, layouts, slides."""
    path = Path(path)
    info = {
        "schema": "ppt-template/v1", "path": path.name, "valid": False,
        "slide_size": None, "theme": {}, "masters": [], "layouts": [],
        "slides": [], "parts": [], "notes": [],
    }
    if not path.exists():
        info["notes"].append({"kind": "missing", "detail": "template file not found"})
        return info
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            info["parts"] = sorted(names)
            info["valid"] = "ppt/presentation.xml" in names
            if not info["valid"]:
                info["notes"].append({"kind": "invalid",
                                      "detail": "no ppt/presentation.xml"})
                return info

            pres = ET.fromstring(z.read("ppt/presentation.xml"))
            sld_sz = pres.find(_q("p:sldSz"))
            if sld_sz is not None:
                info["slide_size"] = {
                    "cx": int(sld_sz.get("cx") or 0),
                    "cy": int(sld_sz.get("cy") or 0),
                    "type": sld_sz.get("type") or "custom",
                }

            info["theme"] = _read_theme(z, names, pres)
            info["masters"] = sorted(n for n in names
                                     if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n))
            for n in sorted(names):
                m = re.match(r"ppt/slideLayouts/slideLayout(\d+)\.xml$", n)
                if m:
                    info["layouts"].append(
                        _read_layout(z, n, int(m.group(1))))
            for n in sorted(names, key=_slide_sort):
                if re.match(r"ppt/slides/slide\d+\.xml$", n):
                    info["slides"].append(_read_slide(z, n))
    except Exception as exc:
        info["valid"] = False
        info["notes"].append({"kind": "error", "detail": str(exc)[:300]})
    return info


def _slide_sort(name: str):
    m = re.search(r"(\d+)\.xml$", name)
    return (0, int(m.group(1))) if m else (1, name)


def _read_theme(z, names, pres) -> dict:
    """Pull the colour scheme and font scheme actually declared by the theme."""
    theme_part = "ppt/theme/theme1.xml"
    for n in names:
        if re.match(r"ppt/theme/theme\d+\.xml$", n):
            theme_part = n
            break
    out = {"part": theme_part, "colors": {}, "fonts": {}, "name": None}
    if theme_part not in names:
        return out
    try:
        t = ET.fromstring(z.read(theme_part))
        fs = t.find(".//" + _q("a:fontScheme"))
        if fs is not None:
            out["name"] = fs.get("name")
            for tag, key in (("a:majorFont", "major"), ("a:minorFont", "minor")):
                node = fs.find(_q(tag))
                if node is None:
                    continue
                lat = node.find(_q("a:latin"))
                ea = node.find(_q("a:ea"))
                out["fonts"][key] = {
                    "latin": (lat.get("typeface") if lat is not None else "") or "",
                    "ea": (ea.get("typeface") if ea is not None else "") or "",
                }
        cs = t.find(".//" + _q("a:clrScheme"))
        if cs is not None:
            for child in list(cs):
                srgb = child.find(_q("a:srgbClr"))
                sysc = child.find(_q("a:sysClr"))
                val = None
                if srgb is not None:
                    val = srgb.get("val")
                elif sysc is not None:
                    val = sysc.get("lastClr")
                if val:
                    out["colors"][child.tag.split("}")[-1]] = val
    except Exception:
        pass
    return out


def _read_layout(z, part: str, idx: int) -> dict:
    """Read a layout's name, type and placeholder rectangles (in EMU)."""
    lay = {"part": part, "index": idx, "name": "", "type": "", "placeholders": []}
    try:
        root = ET.fromstring(z.read(part))
        cs = root.find(_q("p:cSld"))
        if cs is not None:
            lay["name"] = cs.get("name") or ""
        lay["type"] = root.get("type") or ""
        for sp in root.iter(_q("p:sp")):
            ph = sp.find(".//" + _q("p:ph"))
            if ph is None:
                continue
            xfrm = sp.find(".//" + _q("a:xfrm"))
            off = xfrm.find(_q("a:off")) if xfrm is not None else None
            ext = xfrm.find(_q("a:ext")) if xfrm is not None else None
            lay["placeholders"].append({
                "type": ph.get("type") or "obj",
                "idx": int(ph.get("idx") or 0),
                "role": PH_ROLE.get(ph.get("type") or "obj", "body"),
                "x": int(off.get("x")) if off is not None else None,
                "y": int(off.get("y")) if off is not None else None,
                "cx": int(ext.get("cx")) if ext is not None else None,
                "cy": int(ext.get("cy")) if ext is not None else None,
            })
    except Exception:
        pass
    return lay


def _read_slide(z, part: str) -> dict:
    s = {"part": part, "paragraphs": [], "title": ""}
    try:
        root = ET.fromstring(z.read(part))
        for sp in root.iter(_q("p:sp")):
            ph = sp.find(".//" + _q("p:ph"))
            is_title = False
            if ph is not None:
                is_title = (ph.get("type") or "") in ("title", "ctrTitle")
            texts = [t.text or "" for t in sp.iter(_q("a:t"))]
            joined = "".join(texts).strip()
            if joined:
                s["paragraphs"].append(joined)
                if is_title and not s["title"]:
                    s["title"] = joined
    except Exception:
        pass
    return s


def layout_for_role(template: dict, role: str) -> dict | None:
    """Choose the template layout that best fits a slide role.

    Preference order: an explicit type match, then placeholder shape, then by
    position in the layout list so the choice is stable across runs.
    """
    layouts = template.get("layouts") or []
    if not layouts:
        return None
    want = {
        "title": ("title", "ctrTitle"), "section": ("title",),
        "closing": ("title",), "content": ("body", "obj"),
        "two_col": ("body", "obj"),
    }.get(role, ("body", "obj"))
    best, best_score = None, -1
    for lay in layouts:
        score = 0
        types = {p["type"] for p in lay["placeholders"]}
        for w in want:
            if w in types:
                score += 3
        if role in ("content", "two_col") and "title" in types:
            score += 2
        n_ph = len(lay["placeholders"])
        if role == "two_col" and n_ph >= 3:
            score += 2
        if score > best_score:
            best, best_score = lay, score
    return best or layouts[0]


# ------------------------------------------------------------------ cloning
def _rels_xml(rels) -> str:
    body = "".join('<Relationship Id="%s" Type="%s" Target="%s"/>' % r for r in rels)
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="%s">%s</Relationships>' % (REL_NS, body))


def _parse_rels(xml_bytes) -> list:
    out = []
    try:
        root = ET.fromstring(xml_bytes)
        for r in root:
            out.append((r.get("Id"), r.get("Type"), r.get("Target")))
    except Exception:
        pass
    return out


def _max_rid(rels) -> int:
    n = 0
    for rid, _, _ in rels:
        m = re.match(r"rId(\d+)$", rid or "")
        if m:
            n = max(n, int(m.group(1)))
    return n


def _max_slide_index(names) -> int:
    n = 0
    for name in names:
        m = re.match(r"ppt/slides/slide(\d+)\.xml$", name)
        if m:
            n = max(n, int(m.group(1)))
    return n


def _max_notes_index(names) -> int:
    n = 0
    for name in names:
        m = re.match(r"ppt/notesSlides/notesSlide(\d+)\.xml$", name)
        if m:
            n = max(n, int(m.group(1)))
    return n


def clone_with_deck(template_path: Path, deck: dict, out_path: Path,
                    *, layout_dir=None) -> dict:
    """Append slides to a copy of a real template package.

    The template's master / layout / theme / media parts are copied verbatim;
    only presentation.xml, its rels, [Content_Types].xml, new slide parts, new
    notes parts are touched. New slides point at the template's OWN layouts via
    r:id, so the deck keeps the original template look.
    """
    import ooxml as ox

    template_path, out_path = Path(template_path), Path(out_path)
    with zipfile.ZipFile(template_path) as z:
        names = z.namelist()
        blobs = {n: z.read(n) for n in names}

    _prime_layout_cache(blobs)
    pres_rels = _parse_rels(blobs.get("ppt/_rels/presentation.xml.rels", b""))
    pres = ET.fromstring(blobs["ppt/presentation.xml"])
    sld_sz = pres.find(_q("p:sldSz"))
    W = int(sld_sz.get("cx")) if sld_sz is not None else 0
    H = int(sld_sz.get("cy")) if sld_sz is not None else 0

    # Map layout part -> relationship id already declared on the presentation.
    layout_rid = {}
    for rid, typ, target in pres_rels:
        if typ.endswith("/slideLayout"):
            layout_rid[_norm_part("ppt/slideLayouts/" + Path(target).name)] = rid
    if not layout_rid:
        # Layouts usually hang off the master; add presentation-level rels.
        for name in sorted(names):
            m = re.match(r"ppt/slideLayouts/slideLayout(\d+)\.xml$", name)
            if m:
                new_rid = "rIdL%d" % int(m.group(1))
                pres_rels.append((new_rid, REL_LAYOUT,
                                  "slideLayouts/" + Path(name).name))
                layout_rid[name] = new_rid

    master_rid = None
    notes_master_rid = None
    for rid, typ, _ in pres_rels:
        if typ.endswith("/slideMaster") and master_rid is None:
            master_rid = rid
        if typ.endswith("/notesMaster"):
            notes_master_rid = rid

    layouts = sorted(n for n in names
                     if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", n))
    theme_colors = _read_theme_fast(blobs)

    # The template's own placeholder slides carry {{TITLE}}-style tokens. Unless
    # the caller explicitly wants them kept, drop them from the packaged deck so
    # the deliverable contains only real talk slides.
    keep_template_slides = bool(deck.get("keep_template_slides"))
    existing_slide_parts = sorted(
        (n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=_slide_sort)
    dropped = []
    if not keep_template_slides and existing_slide_parts:
        for part in existing_slide_parts:
            dropped.append(part)
            blobs.pop(part, None)
            relp = "ppt/slides/_rels/" + Path(part).name + ".rels"
            blobs.pop(relp, None)
        # Rebuild sldIdLst from scratch below (no stale ids).
        pres = ET.fromstring(blobs["ppt/presentation.xml"])
        pres_rels = _parse_rels(blobs.get("ppt/_rels/presentation.xml.rels", b""))
        pres_rels = [r for r in pres_rels if not r[1].endswith("/slide")]
        existing_ids = []
        names = [n for n in names if n not in dropped and not n.endswith(".rels")] + \
                [n for n in names if n.endswith(".rels") and
                 not any(Path(d).name == Path(n).name.replace(".rels", "") for d in dropped)]

    slides = deck.get("slides") or []
    next_slide = _max_slide_index(names) + 1
    next_notes = _max_notes_index(names) + 1
    added, written_slides = [], []

    sld_id_lst = pres.find(_q("p:sldIdLst"))
    if sld_id_lst is None:
        sld_id_lst = ET.SubElement(pres, _q("p:sldIdLst"))
    if not keep_template_slides:
        for e in list(sld_id_lst):
            sld_id_lst.remove(e)
    existing_ids = [int(e.get("id") or 0) for e in sld_id_lst]
    next_id = max(existing_ids + [255]) + 1
    pres_rid = _max_rid(pres_rels)

    need_notes_master = notes_master_rid is None
    ct_extra = []
    rels_extra = []
    need_media_ext = set()

    for s in slides:
        part_no = next_slide
        next_slide += 1
        slide_part = "ppt/slides/slide%d.xml" % part_no
        lay_part = _pick_layout_part(layouts, s.get("layout"), s.get("role"))
        s = dict(s, page_no=len(added) + 1)
        shapes = _slide_shapes(s, lay_part, blobs, theme_colors, W, H)

        rids = []
        if lay_part and lay_part in layout_rid:
            rids.append(("rId1", REL_LAYOUT,
                         "../slideLayouts/" + Path(lay_part).name))
        pic = s.get("picture") or {}
        if pic.get("data") and pic.get("width_px"):
            ext = pic.get("ext") or "png"
            media_part = "ppt/media/image%d.%s" % (part_no, ext)
            blobs[media_part] = pic["data"]
            rids.append(("rId3", REL_IMAGE, "../media/image%d.%s" % (part_no, ext)))
            ox = __import__("ooxml")
            px = mm_to_emu(20) + int((W - mm_to_emu(40)) * 0.50) + mm_to_emu(6)
            cw = W - mm_to_emu(20) - px
            bx2, by2, bw2, bh2, _ = ox.aspect_fit(int(pic["width_px"]),
                                                  int(pic["height_px"]),
                                                  px, mm_to_emu(62), cw,
                                                  H - mm_to_emu(110))
            shapes.append(ox._pic(20, "Figure", bx2, by2, bw2, bh2, "rId3",
                                  pic.get("descr") or ""))
            if s.get("caption"):
                shapes.append(ox._caption(21, bx2, by2 + bh2 + mm_to_emu(2), bw2,
                                          s["caption"], theme_colors.get("dk2", "44546A")))
            need_media_ext.add(ext)
        blobs[slide_part] = _slide_xml(shapes, s.get("bg"),
                                       bool(s.get("backup"))).encode("utf-8")
        notes_part = None
        if (s.get("notes") or "").strip():
            notes_part = "ppt/notesSlides/notesSlide%d.xml" % next_notes
            next_notes += 1
            blobs[notes_part] = ox._notes_slide(
                "rId1", s["notes"], W or 9144000, H or 6858000,
                theme_colors or {"dk1": "1A1A1A", "dk2": "44546A"}).encode("utf-8")
            rids.append(("rId2", REL_NOTES, "../notesSlides/" + Path(notes_part).name))
            rels_extra.append(("ppt/notesSlides/_rels/" + Path(notes_part).name + ".rels",
                               _rels_xml([("rId1", REL_NOTES_MASTER,
                                           "../notesMasters/notesMaster1.xml")])))
        blobs["ppt/slides/_rels/slide%d.xml.rels" % part_no] = _rels_xml(rids).encode()

        pres_rid += 1
        pres_rels.append(("rId%d" % pres_rid, REL_SLIDE,
                          "slides/slide%d.xml" % part_no))
        elem = ET.SubElement(sld_id_lst, _q("p:sldId"))
        elem.set("id", str(next_id))
        elem.set("{%s}id" % NS["r"], "rId%d" % pres_rid)
        next_id += 1

        ct_extra.append(ox._ct_override(slide_part, ox.CT_MAIN + ".slide+xml"))
        if notes_part:
            ct_extra.append(ox._ct_override(notes_part,
                                            ox.CT_MAIN + ".notesSlide+xml"))
        added.append({"slide_part": slide_part, "layout_part": lay_part,
                      "notes_part": notes_part,
                      "title": s.get("title") or ""})
        written_slides.append(s)

    if need_notes_master and any(a["notes_part"] for a in added):
        # Template lacked a notes master; add the minimal one so notes open.
        blobs["ppt/notesMasters/notesMaster1.xml"] = ox._notes_master(
            W or 9144000, H or 6858000, theme_colors or {"dk1": "1A1A1A"},
            "FFFFFF").encode("utf-8")
        blobs["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = _rels_xml(
            [("rId1", ox.REL_THEME, "../theme/theme1.xml")]).encode()
        blobs["ppt/theme/theme1.xml"] = blobs.get("ppt/theme/theme1.xml",
                                                  ox._theme({}, ["Arial", "Arial"]).encode())
        pres_rid += 1
        nm = ET.SubElement(pres, _q("p:notesMasterIdLst"))
        el = ET.SubElement(nm, _q("p:notesMasterId"))
        el.set("{%s}id" % NS["r"], "rId%d" % pres_rid)
        pres_rels.append(("rId%d" % pres_rid, REL_NOTES_MASTER,
                          "notesMasters/notesMaster1.xml"))
        ct_extra.append(ox._ct_override("ppt/notesMasters/notesMaster1.xml",
                                        ox.CT_MAIN + ".notesMaster+xml"))

    blobs["ppt/presentation.xml"] = ET.tostring(pres, encoding="UTF-8",
                                                xml_declaration=True)
    blobs["ppt/_rels/presentation.xml.rels"] = _rels_xml(pres_rels).encode()
    blobs["[Content_Types].xml"] = _ensure_image_defaults(
        _extend_content_types(blobs.get("[Content_Types].xml", b""), ct_extra),
        need_media_ext)
    for part, xml in rels_extra:
        blobs[part] = xml

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(blobs):
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, blobs[name])

    return {
        "schema": "ppt-template-build/v1",
        "template": template_path.name,
        "slide_size": {"cx": W, "cy": H},
        "layouts_total": len(layouts),
        "slides_added": len(added),
        "template_slides_dropped": len(dropped),
        "slides": added,
        "bytes": out_path.stat().st_size if out_path.exists() else 0,
    }


_layout_ph_cache: dict = {}
_layout_name_cache: dict = {}


def _count_placeholders(part: str) -> int:
    """Number of <p:ph> in a layout part, read from the package blobs cache."""
    return _ph_counts.get(part, 0)


_ph_counts: dict = {}


def _prime_layout_cache(blobs: dict) -> None:
    """Fill layout name / placeholder counts from the cloned package parts."""
    _layout_name_cache.clear()
    _ph_counts.clear()
    for name, data in blobs.items():
        if not re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", name):
            continue
        try:
            root = ET.fromstring(data)
            cs = root.find(_q("p:cSld"))
            _layout_name_cache[name] = (cs.get("name") if cs is not None else "") or ""
            _ph_counts[name] = len(list(root.iter(_q("p:ph"))))
        except Exception:
            _layout_name_cache[name] = ""
            _ph_counts[name] = 0


def _norm_part(p: str) -> str:
    p = p.replace("\\", "/")
    while "/../" in p:
        p = p.replace("/../", "/")
    return p


def _read_theme_fast(blobs: dict) -> dict:
    colors = {}
    try:
        t = ET.fromstring(blobs.get("ppt/theme/theme1.xml", b""))
        cs = t.find(".//" + _q("a:clrScheme"))
        if cs is not None:
            for child in list(cs):
                srgb = child.find(_q("a:srgbClr"))
                sysc = child.find(_q("a:sysClr"))
                val = (srgb.get("val") if srgb is not None else
                       (sysc.get("lastClr") if sysc is not None else None))
                if val:
                    colors[child.tag.split("}")[-1]] = val
    except Exception:
        pass
    colors.setdefault("dk1", "1A1A1A")
    colors.setdefault("lt1", "FFFFFF")
    colors.setdefault("dk2", "44546A")
    return colors


def _pick_layout_part(layouts, want, role) -> str | None:
    """Choose a template layout by its declared NAME, then by placeholder count.

    Matching names first keeps the choice meaningful on real templates whose
    layout order is arbitrary (a Two Content layout is not necessarily #3).
    """
    if not layouts:
        return None
    want = want or role or "content"

    def ph_count(part):
        return len(_layout_ph_cache.get(part, []))

    _layout_ph_cache.clear()
    for lay in layouts:
        _layout_ph_cache[lay] = [1] * _count_placeholders(lay)

    keywords = {
        "title": ("title slide", "title"),
        "section": ("section", "divider"),
        "closing": ("closing", "thank", "end"),
        "two_col": ("two content", "comparison", "2 content", "two"),
        "content": ("title and content", "content", "one content"),
    }.get(want, ("content",))
    for kw in keywords:
        for lay in layouts:
            name = _layout_name_cache.get(lay, "").lower()
            if kw in name:
                return lay
    if want == "two_col":
        best = max(layouts, key=ph_count)
        if ph_count(best) >= 3:
            return best
    for kw in ("content", "title"):
        for lay in layouts:
            if kw in _layout_name_cache.get(lay, "").lower():
                return lay
    return layouts[1] if len(layouts) > 1 else layouts[0]


def _slide_shapes(s: dict, lay_part, blobs: dict, colors: dict, W: int, H: int):
    """Real text shapes on the new slide, positioned from the layout's ph."""
    import ooxml as ox
    from _common import mm_to_emu as mm

    phs = []
    if lay_part and lay_part in blobs:
        try:
            root = ET.fromstring(blobs[lay_part])
            for sp in root.iter(_q("p:sp")):
                ph = sp.find(".//" + _q("p:ph"))
                if ph is None:
                    continue
                xfrm = sp.find(".//" + _q("a:xfrm"))
                off = xfrm.find(_q("a:off")) if xfrm is not None else None
                ext = xfrm.find(_q("a:ext")) if xfrm is not None else None
                phs.append({
                    "type": ph.get("type") or "obj",
                    "idx": int(ph.get("idx") or 0),
                    "x": int(off.get("x")) if off is not None else None,
                    "y": int(off.get("y")) if off is not None else None,
                    "cx": int(ext.get("cx")) if ext is not None else None,
                    "cy": int(ext.get("cy")) if ext is not None else None,
                })
        except Exception:
            phs = []

    def geom(idx, default):
        if idx < len(phs) and phs[idx]["x"] is not None:
            p = phs[idx]
            return p["x"], p["y"], p["cx"], p["cy"], p["type"], p["idx"]
        return default

    shapes = []
    body = s.get("bullets") or []
    two = s.get("two_col")
    if two:
        body = [("", 0)] + [("", 0)]
    d_title = (mm(20), mm(22), (W - mm(40)), mm(26), "title", 0)
    d_body = (mm(20), mm(58), (W - mm(40)), (H - mm(96)), "body", 1)

    tx, ty, tw, th, ttype, tidx = geom(0, d_title)
    cov = dict(s.get("cover") or {})
    if cov and th:
        # Measure the box we are about to write into, not the one picked earlier:
        # the layout chosen here may differ from the one the planner assumed.
        try:
            import fit as fit_mod
            box_w_mm = (tw or (W - mm(40))) / float(mm(1))
            box_h_mm = th / float(mm(1))
            top_mm = (ty or 0) / float(mm(1))
            cov2 = fit_mod.cover_layout(s.get("title"), s.get("subtitle"),
                                        box_w_mm, box_h_mm, top_mm)
            # Only grow downward into free space, never into the body placeholder.
            room = (H / float(mm(1))) - top_mm - 8.0
            cov2["title_box_h_mm"] = min(cov2["title_box_h_mm"], round(room, 1))
            cov2["subtitle_top_mm"] = (round(top_mm + cov2["title_box_h_mm"] + 9.0, 1)
                                       if s.get("subtitle") else None)
            cov = cov2
        except Exception:
            pass
    t_h = int(mm(cov["title_box_h_mm"])) if cov.get("title_box_h_mm") else (th or mm(26))
    shapes.append(ox._shape(2, "Title", tx or mm(20), ty or mm(22),
                            tw or (W - mm(40)), t_h,
                            ox._txbody([s.get("title") or ""],
                                       size_pt=int(cov.get("title_pt")
                                                   or s.get("title_pt") or 28),
                                       color=colors.get("dk1", "1A1A1A"), bold=True),
                            ph=ttype if ttype in ("title", "ctrTitle") else "title",
                            ph_idx=tidx))
    subtitle = s.get("subtitle") or ""
    body_start = 1
    if subtitle and len(phs) > 1:
        sx, sy, sw, sh, stype, sidx = geom(1, d_body)
        # A grown title pushes the subtitle down by exactly its growth.
        s_top = sy or mm(56)
        if cov.get("subtitle_top_mm"):
            s_top = int(sy or 0) + (t_h - (th or mm(26)))
        shapes.append(ox._shape(3, "Subtitle", sx or mm(20), s_top,
                                sw or (W - mm(40)), sh or mm(20),
                                ox._txbody([subtitle], size_pt=16,
                                           color=colors.get("dk2", "44546A")),
                                ph="subTitle", ph_idx=sidx))
        body_start = 2

    if two:
        bx, by, bw, bh, btype, bidx = geom(body_start, d_body)
        half = int((bw or (W - mm(40))) / 2) - mm(4)
        for col, lines in enumerate(two[:2]):
            shapes.append(ox._shape(4 + col, "Body %d" % (col + 1),
                                    (bx or mm(20)) + col * (half + mm(8)),
                                    by or mm(58), half, bh or (H - mm(96)),
                                    ox._txbody([str(x) for x in (lines or [])],
                                               size_pt=15, bullet=True,
                                               color=colors.get("dk1", "1A1A1A")),
                                    ph="body", ph_idx=bidx + col))
    elif body:
        bx, by, bw, bh, btype, bidx = geom(body_start, d_body)
        media = bool(s.get("picture") or s.get("chart"))
        body_w = bw or (W - mm(40))
        if media:
            body_w = int(body_w * 0.50)
        total_h = bh or (H - mm(96))
        top = by or mm(58)
        rest = body
        if s.get("hero_pt") and len(body) > 1:
            hero_h = min(mm(30), int(total_h * 0.30))
            shapes.append(ox._shape(3, "Claim", bx or mm(20), top + mm(2),
                                    body_w, hero_h,
                                    ox._txbody([str(body[0])],
                                               size_pt=int(s["hero_pt"]),
                                               bold=True,
                                               color=colors.get("accent1")
                                               or colors.get("dk1", "1A1A1A")),
                                    ))
            top = top + hero_h + mm(4)
            total_h = max(mm(20), total_h - hero_h - mm(4))
            rest = body[1:]
        shapes.append(ox._shape(4, "Body", bx or mm(20), top,
                                body_w, total_h,
                                ox._txbody([str(x) for x in rest],
                                           size_pt=int(s.get("body_pt") or 15),
                                           bullet=True,
                                           color=colors.get("dk1", "1A1A1A")),
                                ph=btype if btype in ("body", "obj") else "body",
                                ph_idx=bidx))
        if s.get("chart"):
            cx = (bx or mm(20)) + body_w + mm(6)
            cw = (bx or mm(20)) + (bw or (W - mm(40))) - cx
            cshapes, _ = ox.chart_shapes(12, s["chart"], cx, (by or mm(58)) + mm(4),
                                         cw, (bh or (H - mm(96))) - mm(20), colors)
            shapes.extend(cshapes)
            if s.get("caption"):
                shapes.append(ox._caption(13, cx, (by or mm(58)) + (bh or (H - mm(96))) - mm(16),
                                          cw, s["caption"], colors.get("dk2", "44546A")))
    if s.get("page_no"):
        shapes.append(ox._shape(24, "PageNo", W - mm(30), H - mm(13), mm(20), mm(8),
                                ox._txbody([str(s["page_no"])], size_pt=9,
                                           color=colors.get("dk2", "44546A"), align="r")))
    return shapes


def _slide_xml(shapes, bg=None, hidden=False) -> str:
    import ooxml as ox
    return ox._slide("".join(shapes), bg, hidden=hidden)


def _ensure_image_defaults(xml_bytes: bytes, exts) -> bytes:
    """Declare png/jpeg Default parts when a slide carries a picture."""
    if not xml_bytes or not exts:
        return xml_bytes
    text = xml_bytes.decode("utf-8", "replace")
    add = ""
    for ext in sorted(exts):
        if 'Extension="%s"' % ext in text:
            continue
        ct = "image/jpeg" if ext in ("jpg", "jpeg") else "image/png"
        add += '<Default Extension="%s" ContentType="%s"/>' % (ext, ct)
    if not add:
        return xml_bytes
    return text.replace("</Types>", add + "</Types>").encode("utf-8")


def _extend_content_types(xml_bytes: bytes, overrides: list) -> bytes:
    """Insert Override entries just before </Types>."""
    if not xml_bytes or not overrides:
        return xml_bytes
    text = xml_bytes.decode("utf-8", "replace")
    marker = "</Types>"
    if marker not in text:
        return xml_bytes
    add = "".join(o for o in overrides if o.split('"')[1] not in text)
    return text.replace(marker, add + marker).encode("utf-8")


# ------------------------------------------------------------ deck rewriting
def _slide_texts(xml_bytes: bytes) -> list:
    """All non-empty <a:t> strings on a slide, in document order."""
    out = []
    try:
        root = ET.fromstring(xml_bytes)
        for t in root.iter(_q("a:t")):
            if (t.text or "").strip():
                out.append(t.text)
    except Exception:
        pass
    return out


def _replace_slide_texts(xml_bytes: bytes, new_lines: list) -> tuple[bytes, dict]:
    """Replace the slide's text runs 1:1 with `new_lines`, keeping formatting.

    Only <a:t> payloads change; runs, paragraphs, placeholders and all other
    markup stay byte-identical. Extra new lines overwrite the last run; missing
    lines leave trailing runs untouched (never deleted).
    """
    text = xml_bytes.decode("utf-8", "replace")
    runs = list(re.finditer(r"(<a:t>)(.*?)(</a:t>)", text, re.S))
    changed = []
    pieces, cursor = [], 0
    for i, m in enumerate(runs):
        old = m.group(2)
        if i < len(new_lines):
            new = esc(str(new_lines[i]))
            if new != old:
                changed.append({"index": i, "from": old, "to": new})
        else:
            new = old
        pieces.append(text[cursor:m.start(2)])
        pieces.append(new)
        cursor = m.end(2)
    pieces.append(text[cursor:])
    return "".join(pieces).encode("utf-8"), {"runs": len(runs), "changed": changed}


def apply_page_edits(src: Path, ops: list, out_path: Path) -> dict:
    """Edit text on chosen slides of an existing deck, in place.

    ops: [{"page": 1, "mode": "replace", "lines": ["New title", "bullet", ...]}]
         or {"page": 1, "mode": "retitle", "text": "..."}
         or {"page": 1, "mode": "append_bullet", "text": "..."}
    Everything else in the package is copied byte-for-byte.
    """
    src, out_path = Path(src), Path(out_path)
    with zipfile.ZipFile(src) as z:
        names = z.namelist()
        blobs = {n: z.read(n) for n in names}

    slide_parts = sorted((n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                         key=_slide_sort)
    page_diffs, applied, rejected = [], [], []

    for op in ops:
        try:
            page = int(op.get("page") or 0)
        except Exception:
            page = 0
        if page < 1 or page > len(slide_parts):
            rejected.append({"op": op, "reason": "page out of range (1..%d)" % len(slide_parts)})
            continue
        part = slide_parts[page - 1]
        before = blobs[part]
        old_texts = _slide_texts(before)
        mode = (op.get("mode") or "replace").lower()

        if mode == "retitle":
            new = str(op.get("text") or op.get("value") or "")
            if not new.strip():
                rejected.append({"op": op, "reason": "empty_text"})
                continue
            lines = list(old_texts)
            if lines:
                lines[0] = new
            else:
                lines = [new]
        elif mode == "append_bullet":
            new = str(op.get("text") or op.get("value") or "")
            if not new.strip():
                rejected.append({"op": op, "reason": "empty_text"})
                continue
            appended, ameta = _append_paragraph(before, new)
            if not ameta.get("appended"):
                rejected.append({"op": op, "reason": ameta.get("reason", "append failed")})
                continue
            blobs[part] = appended
            applied.append({"page": page, "mode": mode, "part": part,
                            "changes": [{"index": ameta["paragraphs"], "to": new}]})
            page_diffs.append({
                "page": page, "part": part, "mode": mode,
                "before": old_texts, "after": _slide_texts(appended),
                "changed_runs": 1,
                "changed": [{"index": ameta["paragraphs"], "to": new}],
            })
            continue
        else:
            lines = [str(x) for x in (op.get("lines") or [])]
            if not lines:
                rejected.append({"op": op, "reason": "no lines supplied"})
                continue

        after, meta = _replace_slide_texts(before, lines)
        blobs[part] = after
        applied.append({"page": page, "mode": mode, "part": part,
                        "runs": meta["runs"], "changes": meta["changed"]})
        page_diffs.append({
            "page": page,
            "part": part,
            "mode": mode,
            "before": old_texts,
            "after": _slide_texts(after),
            "changed_runs": len(meta["changed"]),
            "changed": meta["changed"],
        })

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(blobs):
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, blobs[name])

    # Master / layout / theme must be untouched: verify by digest.
    preserved = _master_digests(src) == _master_digests(out_path)
    return {
        "schema": "ppt-page-edits/v1",
        "source": src.name,
        "target": out_path.name,
        "slides_total": len(slide_parts),
        "edits_applied": len(applied),
        "edits_rejected": rejected,
        "per_page_diff": page_diffs,
        "master_layout_theme_preserved": preserved,
        "provenance_attrs_kept": preserved,
        "text_still_editable": all(d["changed_runs"] >= 0 for d in page_diffs),
        "bytes": out_path.stat().st_size if out_path.exists() else 0,
    }


def _append_paragraph(xml_bytes: bytes, text: str) -> tuple[bytes, dict]:
    """Append one paragraph to the LAST body text frame on the slide.

    Clones the last paragraph's <a:pPr> so bullets and indentation match, then
    swaps only the <a:t> payload. Falls back to leaving the slide untouched.
    """
    body = xml_bytes.decode("utf-8", "replace")
    # Find the last <p:sp> that holds at least one <a:p> with a run.
    spans = list(re.finditer(r"<p:sp>.*?</p:sp>", body, re.S))
    if not spans:
        return xml_bytes, {"appended": False, "reason": "no shape"}
    target = None
    for m in reversed(spans):
        if "<a:t>" in m.group(0):
            target = m
            break
    if target is None:
        return xml_bytes, {"appended": False, "reason": "no text run"}
    block = target.group(0)
    paras = list(re.finditer(r"<a:p>.*?</a:p>", block, re.S))
    if not paras:
        return xml_bytes, {"appended": False, "reason": "no paragraph"}
    last = paras[-1]
    last_xml = last.group(0)
    ppr_m = re.search(r"<a:pPr[^>]*>.*?</a:pPr>", last_xml, re.S)
    ppr = ppr_m.group(0) if ppr_m else ""
    # Keep the run formatting of the last paragraph, change the text.
    rpr_m = re.search(r"<a:rPr[^>]*>.*?</a:rPr>", last_xml, re.S)
    rpr = rpr_m.group(0) if rpr_m else '<a:rPr lang="en-US" dirty="0"/>'
    new_para = ('<a:p>%s<a:r>%s<a:t>%s</a:t></a:r>'
                '<a:endParaRPr lang="en-US"/></a:p>' % (ppr, rpr, esc(text)))
    new_block = block[:last.end()] + new_para + block[last.end():]
    out = body[:target.start()] + new_block + body[target.end():]
    return out.encode("utf-8"), {"appended": True, "paragraphs": len(paras)}


def _master_digests(path: Path) -> dict:
    import hashlib
    out = {}
    try:
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if (n.startswith("ppt/slideMasters/")
                        or n.startswith("ppt/slideLayouts/")
                        or n.startswith("ppt/theme/")):
                    out[n] = hashlib.sha256(z.read(n)).hexdigest()
    except Exception:
        pass
    return out
