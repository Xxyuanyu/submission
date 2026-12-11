"""Minimal, dependency-free OOXML (.pptx) writer.

Produces a genuine PowerPoint package with:
  * a theme (colours + fonts),
  * one slide master,
  * several named layouts (title / content / two-column / section / closing),
  * editable text shapes on every slide (real <a:t> runs, not images),
  * a notes slide per slide with speaker notes,
  * explicit slide size (16:9 / 4:3).

Everything is plain standard library (zipfile + string templates). The result
opens in PowerPoint / LibreOffice and is fully editable, and can be read back
by python-pptx for verification. No timestamps or random ids are emitted, so
output is byte-identical across runs.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from _common import EMU_PER_INCH, esc, mm_to_emu, pt_to_emu, wrap_lines

# Namespace declarations used across parts
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

LAYOUTS = {
    "title": "Title Slide",
    "content": "Title and Content",
    "two_col": "Two Content",
    "section": "Section Header",
    "closing": "Closing",
}


def _ct_override(part, typ):
    return f'<Override PartName="/{part}" ContentType="{typ}"/>'
    # Content types


CT_MAIN = "application/vnd.openxmlformats-officedocument.presentationml"
CT_DRAW = "application/vnd.openxmlformats-officedocument.drawingml"
CT_OFF = "application/vnd.openxmlformats-officedocument.officeDocument"
CT_PKG_REL = "application/vnd.openxmlformats-package.relationships+xml"
CT_XML = "application/xml"


def _content_types(n_slides, n_notes, n_layouts):
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="%s"/>' % CT_PKG_REL,
        '<Default Extension="xml" ContentType="%s"/>' % CT_XML,
        '<Default Extension="png" ContentType="%s"/>' % CT_PNG,
        '<Default Extension="jpeg" ContentType="%s"/>' % CT_JPEG,
        _ct_override("ppt/presentation.xml", CT_MAIN + ".presentation.main+xml"),
        _ct_override("ppt/slideMasters/slideMaster1.xml", CT_MAIN + ".slideMaster+xml"),
        _ct_override("ppt/notesMasters/notesMaster1.xml", CT_MAIN + ".notesMaster+xml"),
        _ct_override("ppt/theme/theme1.xml", CT_DRAW + ".theme+xml"),
        _ct_override("ppt/presProps.xml", CT_MAIN + ".presProps+xml"),
        _ct_override("ppt/viewProps.xml", CT_MAIN + ".viewProps+xml"),
        _ct_override("ppt/tableStyles.xml", CT_DRAW + ".tableStyles+xml"),
        _ct_override("docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
        _ct_override("docProps/app.xml", "application/vnd.openxmlformats-officedocument.extended-properties+xml"),
    ]
    for i in range(1, n_layouts + 1):
        parts.append(_ct_override("ppt/slideLayouts/slideLayout%d.xml" % i,
                                  CT_MAIN + ".slideLayout+xml"))
    for i in range(1, n_slides + 1):
        parts.append(_ct_override("ppt/slides/slide%d.xml" % i, CT_MAIN + ".slide+xml"))
    for i in range(1, n_notes + 1):
        parts.append(_ct_override("ppt/notesSlides/notesSlide%d.xml" % i,
                                  CT_MAIN + ".notesSlide+xml"))
    parts.append("</Types>")
    return "".join(parts)


def _rels(rels):
    """rels: list of (id, type, target)."""
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    for rid, typ, target in rels:
        out.append('<Relationship Id="%s" Type="%s" Target="%s"/>' % (rid, typ, esc(target)))
    out.append("</Relationships>")
    return "".join(out)


REL_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
REL_META = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
REL_EXT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties"
REL_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
REL_SLIDE_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
REL_NOTES_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster"
REL_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
REL_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
REL_NOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"


def _root_rels():
    return _rels([
        ("rId1", REL_OFFICE, "ppt/presentation.xml"),
        ("rId2", REL_META, "docProps/core.xml"),
        ("rId3", REL_EXT, "docProps/app.xml"),
    ])


def _core_props(title):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            '<dc:title>%s</dc:title><dc:creator>academic-ppt-skill</dc:creator>'
            '<cp:lastModifiedBy>academic-ppt-skill</cp:lastModifiedBy>'
            '</cp:coreProperties>') % esc(title)


def _app_props(n_slides):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
            'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            '<Application>Microsoft Office PowerPoint</Application>'
            '<Slides>%d</Slides><Notes>%d</Notes><HiddenSlides>0</HiddenSlides>'
            '</Properties>') % (n_slides, n_slides)


def _theme(colors, fonts, ea_font="Microsoft YaHei"):
    """colours: dict with dk1/lt1/dk2/lt2/accent1..6 ; fonts: (major, minor).

    ea_font covers East-Asian glyphs so Chinese text renders in PowerPoint
    instead of falling back to a substituted default.
    """
    major, minor = fonts
    def clr(tag, val):
        return '<a:%s><a:srgbClr val="%s"/></a:%s>' % (tag, val, tag)
    scheme = "".join([
        clr("dk1", colors.get("dk1", "1A1A1A")), clr("lt1", colors.get("lt1", "FFFFFF")),
        clr("dk2", colors.get("dk2", "44546A")), clr("lt2", colors.get("lt2", "E7E6E6")),
        clr("accent1", colors.get("accent1", "4472C4")), clr("accent2", colors.get("accent2", "ED7D31")),
        clr("accent3", colors.get("accent3", "A5A5A5")), clr("accent4", colors.get("accent4", "FFC000")),
        clr("accent5", colors.get("accent5", "5B9BD5")), clr("accent6", colors.get("accent6", "70AD47")),
        clr("hlink", "0563C1"), clr("folHlink", "954F72"),
    ])
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<a:theme xmlns:a="%s" name="AcademicTheme">'
            '<a:themeElements>'
            '<a:clrScheme name="Academic">%s</a:clrScheme>'
            '<a:fontScheme name="Academic">'
            '<a:majorFont><a:latin typeface="%s"/><a:ea typeface="%s"/><a:cs typeface=""/></a:majorFont>'
            '<a:minorFont><a:latin typeface="%s"/><a:ea typeface="%s"/><a:cs typeface=""/></a:minorFont>'
            '</a:fontScheme>'
            '<a:fmtScheme name="Academic">'
            '<a:fillStyleLst>'
            '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
            '<a:gradFill rotWithShape="1"><a:gsLst>'
            '<a:gs pos="0"><a:schemeClr val="phClr"/></a:gs>'
            '<a:gs pos="100000"><a:schemeClr val="phClr"><a:tint val="50000"/></a:schemeClr></a:gs>'
            '</a:gsLst><a:lin ang="5400000" scaled="0"/></a:gradFill>'
            '<a:blipFill><a:tileRect/></a:blipFill>'
            '</a:fillStyleLst>'
            '<a:lnStyleLst>'
            '<a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
            '<a:ln w="12700"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
            '<a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
            '</a:lnStyleLst>'
            '<a:effectStyleLst>'
            '<a:effectStyle><a:effectLst/></a:effectStyle>'
            '<a:effectStyle><a:effectLst/></a:effectStyle>'
            '<a:effectStyle><a:effectLst/></a:effectStyle>'
            '</a:effectStyleLst>'
            '<a:bgFillStyleLst>'
            '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
            '<a:solidFill><a:schemeClr val="phClr"><a:tint val="95000"/></a:schemeClr></a:solidFill>'
            '<a:solidFill><a:schemeClr val="phClr"><a:tint val="85000"/></a:schemeClr></a:solidFill>'
            '</a:bgFillStyleLst>'
            '</a:fmtScheme></a:themeElements></a:theme>'
        ) % (NS_A, scheme, esc(major), esc(ea_font), esc(minor), esc(ea_font))


def _lang_of(text: str) -> str:
    """Tag a run with zh-CN when it actually contains CJK characters."""
    return "zh-CN" if any("\u4e00" <= ch <= "\u9fff" for ch in str(text)) else "en-US"


def _txbody(lines, *, size_pt, color, bold=False, align="l", bullet=False,
            line_spacing=1.15, anchor=None):
    """Build an editable text body from a list of strings (or list of (text,level))."""
    body_attrs = ""
    if anchor:
        body_attrs = ' anchor="%s"' % anchor
    parts = ['<p:txBody><a:bodyPr wrap="square" lIns="91440" tIns="45720" '
             'rIns="91440" bIns="45720"%s><a:normAutofit/></a:bodyPr>' % body_attrs,
             '<a:lstStyle/>']
    for item in lines:
        if isinstance(item, tuple):
            text, level = item
        else:
            text, level = item, 0
        lvl = min(max(int(level), 0), 4)
        p_pr = ('<a:pPr lvl="%d" algn="%s"><a:lnSpc><a:spcPct val="%d"/></a:lnSpc>'
                '</a:pPr>') % (lvl, align, int(line_spacing * 100000))
        bullet_xml = ""
        if bullet:
            bullet_xml = ('<a:buFont typeface="Arial"/><a:buChar char="\u2022"/>')
            p_pr = p_pr.replace('<a:lnSpc>', bullet_xml + '<a:lnSpc>')
        r = ('<a:r><a:rPr lang="%s" altLang="en-US" sz="%d" b="%d" dirty="0">'
             '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>'
             '<a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/></a:rPr><a:t>%s</a:t></a:r>'
             ) % (_lang_of(text), int(size_pt * 100), 1 if bold else 0, color, esc(text))
        parts.append('<a:p>%s%s<a:endParaRPr lang="%s" altLang="en-US"/></a:p>'
                     % (p_pr, r, _lang_of(text)))
    parts.append("</p:txBody>")
    return "".join(parts)


REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
CT_PNG = "image/png"
CT_JPEG = "image/jpeg"


def image_size(data: bytes):
    """(width_px, height_px, ext) from PNG / JPEG bytes; (0, 0, None) if unknown."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24:
        w = int.from_bytes(data[16:20], "big")
        h = int.from_bytes(data[20:24], "big")
        return w, h, "png"
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB):
                h = int.from_bytes(data[i + 5:i + 7], "big")
                w = int.from_bytes(data[i + 7:i + 9], "big")
                return w, h, "jpeg"
            seg = int.from_bytes(data[i + 2:i + 4], "big")
            i += 2 + seg
        return 0, 0, "jpeg"
    return 0, 0, None


def aspect_fit(img_w: int, img_h: int, bx, by, bw, bh):
    """Scale an image into a box without distortion, then centre it."""
    if img_w <= 0 or img_h <= 0:
        return bx, by, bw, bh, 1.0
    scale = min(bw / float(img_w), bh / float(img_h))
    w, h = int(img_w * scale), int(img_h * scale)
    return int(bx + (bw - w) / 2), int(by + (bh - h) / 2), w, h, scale


def _pic(sid, name, x, y, w, h, rid, descr=""):
    return ('<p:pic><p:nvPicPr><p:cNvPr id="%d" name="%s" descr="%s"/>'
            '<p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/>'
            '</p:nvPicPr><p:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/>'
            '</a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="%d" y="%d"/>'
            '<a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/>'
            '</a:prstGeom></p:spPr></p:pic>') % (sid, esc(name), esc(descr), rid,
                                                 x, y, w, h)


def _caption(sid, x, y, w, text, color):
    """Figure caption: one small line under the media, editable text."""
    return _shape(sid, "Caption", x, y, w, mm_to_emu(7),
                  _txbody([text], size_pt=9, color=color))


def _rect(sid, name, x, y, w, h, fill=None, line=None, line_w=1.0):
    """A geometry-only shape (bars, axes) with no text body."""
    return _shape(sid, name, x, y, w, h, "", fill=fill, line=line, line_w=line_w)


def chart_shapes(sid, chart, x, y, w, h, colors):
    """Draw a native (editable) bar chart: axis, bars, value labels, legend.

    Nothing is rasterised: every bar is a shape, so the figure stays editable
    and the numbers come straight from the data table.
    """
    series = chart.get("series") or []
    if not series:
        return [], sid
    out = []
    label_h = mm_to_emu(9)
    value_h = mm_to_emu(7)
    plot_x = x + mm_to_emu(14)
    plot_y = y
    plot_w = max(mm_to_emu(20), w - mm_to_emu(16))
    plot_h = max(mm_to_emu(20), h - label_h - value_h - mm_to_emu(4))
    vmax = max([float(s.get("value") or 0) for s in series] + [1.0])
    base = plot_y + plot_h
    out.append(_rect(sid, "Axis", plot_x - mm_to_emu(1), base, plot_w + mm_to_emu(2),
                     pt_to_emu(1.2), line=colors.get("dk2", "44546A")))
    sid += 1
    slot = plot_w / float(len(series))
    bar_w = max(mm_to_emu(4), int(slot * 0.56))
    for i, item in enumerate(series):
        val = float(item.get("value") or 0)
        bh = max(pt_to_emu(2), int(plot_h * (val / vmax)))
        bx = int(plot_x + slot * i + (slot - bar_w) / 2)
        out.append(_rect(sid, "Bar %d" % (i + 1), bx, base - bh, bar_w, bh,
                         fill=chart.get("color") or colors.get("accent1", "1F3864")))
        sid += 1
        out.append(_shape(sid, "Value %d" % (i + 1), int(bx - slot * 0.12), base - bh - value_h,
                          int(bar_w + slot * 0.24), value_h,
                          _txbody([str(item.get("display") or val)], size_pt=9,
                                  color=colors.get("dk1", "1A1A1A"), align="ctr")))
        sid += 1
        out.append(_shape(sid, "Label %d" % (i + 1), int(bx - slot * 0.12), base + pt_to_emu(2),
                          int(bar_w + slot * 0.24), label_h,
                          _txbody([str(item.get("label") or "")], size_pt=9,
                                  color=colors.get("dk2", "44546A"), align="ctr")))
        sid += 1
    return out, sid


def _shape(sid, name, x, y, w, h, txbody, *, fill=None, line=None, line_w=1,
           ph=None, ph_idx=0):
    """A rectangular text shape positioned in EMU."""
    ph_xml = ""
    if ph:
        # <p:ph> belongs inside <p:nvPr>, not <p:cNvSpPr>.
        ph_xml = '<p:ph type="%s" idx="%d"/>' % (ph, ph_idx)
    sp_pr = ['<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
             '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>' % (x, y, w, h)]
    if fill:
        sp_pr.append('<a:solidFill><a:srgbClr val="%s"/></a:solidFill>' % fill)
    else:
        sp_pr.append('<a:noFill/>')
    if line:
        sp_pr.append('<a:ln w="%d"><a:solidFill><a:srgbClr val="%s"/></a:solidFill></a:ln>'
                     % (pt_to_emu(line_w), line))
    else:
        sp_pr.append('<a:ln><a:noFill/></a:ln>')
    sp_pr.append("</p:spPr>")
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/>'
            '<p:cNvSpPr txBox="1"/><p:nvPr>%s</p:nvPr></p:nvSpPr>'
            '%s%s</p:sp>') % (sid, esc(name), ph_xml, "".join(sp_pr), txbody)


def _sp_tree(shapes, *, bg=None):
    parts = ['<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
             '<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
             '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
             '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>']
    if bg:
        parts.append('<p:bg><p:bgPr><a:solidFill><a:srgbClr val="%s"/></a:solidFill>'
                     '<a:effectLst/></p:bgPr></p:bg>' % bg)
    parts.extend(shapes)
    parts.append("</p:spTree>")
    return "".join(parts)


def _slide_master(W, H, colors, bg):
    """Master with placeholder title/body and a footer line."""
    title = _shape(2, "Master Title", mm_to_emu(18), mm_to_emu(10),
                   W - mm_to_emu(36), mm_to_emu(20),
                   _txbody([""], size_pt=32, color=colors["dk1"]) .replace(
                       '<a:p><a:pPr', '<a:p><a:pPr'),
                   ph="title")
    body = _shape(3, "Master Body", mm_to_emu(18), mm_to_emu(34),
                  W - mm_to_emu(36), H - mm_to_emu(56),
                  _txbody([""], size_pt=20, color=colors["dk1"]), ph="body")
    footer = _shape(4, "Master Footer", mm_to_emu(18), H - mm_to_emu(13),
                    W - mm_to_emu(36), mm_to_emu(8),
                    _txbody([""], size_pt=9, color=colors["dk2"]), ph="ftr")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sldMaster xmlns:p="%s" xmlns:a="%s" xmlns:r="%s">'
            '<p:cSld name="Academic Master">%s</p:cSld>'
            '<p:clrMap accent1="accent1" accent2="accent2" accent3="accent3" '
            'accent4="accent4" accent5="accent5" accent6="accent6" '
            'hlink="hlink" folHlink="folHlink" bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2"/>'
            '<p:sldLayoutIdLst>%s</p:sldLayoutIdLst>'
            '<p:txStyles>'
            '<p:titleStyle><a:lvl1pPr algn="l"><a:defRPr sz="3200" b="1"/></a:lvl1pPr></p:titleStyle>'
            '<p:bodyStyle><a:lvl1pPr><a:defRPr sz="2000"/></a:lvl1pPr>'
            '<a:lvl2pPr><a:defRPr sz="1800"/></a:lvl2pPr></p:bodyStyle>'
            '<p:otherStyle/></p:txStyles></p:sldMaster>'
            ) % (NS_P, NS_A, NS_R, _sp_tree([title, body, footer], bg=bg),
                 "".join('<p:sldLayoutId id="%d" r:id="rId%d"/>' % (2147483649 + i, i + 1)
                         for i in range(len(LAYOUTS))))


def _layout(name, W, H, colors):
    """A layout carrying placeholder shapes; content slides inherit from these."""
    kind = name
    shapes = []
    if kind == "title":
        shapes.append(_shape(2, "Title Placeholder", mm_to_emu(20), mm_to_emu(50),
                             W - mm_to_emu(40), mm_to_emu(40),
                             _txbody([""], size_pt=40, color=colors["dk1"]), ph="title"))
        shapes.append(_shape(3, "Subtitle Placeholder", mm_to_emu(20), mm_to_emu(95),
                             W - mm_to_emu(40), mm_to_emu(28),
                             _txbody([""], size_pt=20, color=colors["dk2"]), ph="subTitle"))
    elif kind == "section":
        shapes.append(_shape(2, "Section Title", mm_to_emu(20), mm_to_emu(60),
                             W - mm_to_emu(40), mm_to_emu(35),
                             _txbody([""], size_pt=36, color=colors["accent1"]), ph="title"))
    else:
        shapes.append(_shape(2, "Title Placeholder", mm_to_emu(18), mm_to_emu(9),
                             W - mm_to_emu(36), mm_to_emu(18),
                             _txbody([""], size_pt=28, color=colors["dk1"]), ph="title"))
        if kind == "two_col":
            shapes.append(_shape(3, "Left Body", mm_to_emu(18), mm_to_emu(32),
                                 W // 2 - mm_to_emu(24), H - mm_to_emu(50),
                                 _txbody([""], size_pt=18, color=colors["dk1"]), ph="body", ph_idx=1))
            shapes.append(_shape(4, "Right Body", W // 2 + mm_to_emu(6), mm_to_emu(32),
                                 W // 2 - mm_to_emu(24), H - mm_to_emu(50),
                                 _txbody([""], size_pt=18, color=colors["dk1"]), ph="body", ph_idx=2))
        else:
            shapes.append(_shape(3, "Body Placeholder", mm_to_emu(18), mm_to_emu(32),
                                 W - mm_to_emu(36), H - mm_to_emu(50),
                                 _txbody([""], size_pt=20, color=colors["dk1"]), ph="body"))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sldLayout xmlns:p="%s" xmlns:a="%s" xmlns:r="%s" '
            'type="%s" preserve="1" showMasterSp="1">'
            '<p:cSld name="%s">%s</p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
            '</p:sldLayout>') % (NS_P, NS_A, NS_R,
                                 "title" if kind == "title" else "obj",
                                 esc(LAYOUTS[kind]), _sp_tree(shapes))


def _notes_master(W, H, colors):
    """Minimal notes master (required for notes slides to be valid)."""
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:notesMaster xmlns:p="%s" xmlns:a="%s" xmlns:r="%s">'
            '<p:cSld name="Notes Master">%s</p:cSld>'
            '<p:clrMap accent1="accent1" accent2="accent2" accent3="accent3" '
            'accent4="accent4" accent5="accent5" accent6="accent6" '
            'hlink="hlink" folHlink="folHlink" bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2"/>'
            '</p:notesMaster>') % (NS_P, NS_A, NS_R, _sp_tree([
                _shape(2, "Slide Image Placeholder", mm_to_emu(20), mm_to_emu(15),
                       W - mm_to_emu(40), mm_to_emu(90), _txbody([""], size_pt=10, color=colors["dk2"]), ph="sldImg"),
                _shape(3, "Notes Placeholder", mm_to_emu(20), mm_to_emu(115),
                       W - mm_to_emu(40), H - mm_to_emu(130), _txbody([""], size_pt=12, color=colors["dk1"]), ph="body"),
            ]))


def _notes_slide(slide_rid, notes, W, H, colors):
    body_lines = [ln for ln in notes.split("\n") if ln.strip()] or [""]
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:notes xmlns:p="%s" xmlns:a="%s" xmlns:r="%s"><p:cSld>%s</p:cSld>'
            '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'
            ) % (NS_P, NS_A, NS_R, _sp_tree([
                _shape(2, "Slide Image Placeholder", mm_to_emu(20), mm_to_emu(15),
                       W - mm_to_emu(40), mm_to_emu(90), _txbody([""], size_pt=10, color=colors["dk2"]), ph="sldImg"),
                _shape(3, "Notes Placeholder", mm_to_emu(20), mm_to_emu(115),
                       W - mm_to_emu(40), H - mm_to_emu(130),
                       _txbody(body_lines, size_pt=12, color=colors["dk1"]), ph="body"),
            ]))


def _presentation(W, H, n_slides):
    sld_ids = "".join('<p:sldId id="%d" r:id="rId%d"/>' % (256 + i, i + 1)
                      for i in range(n_slides))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:presentation xmlns:p="%s" xmlns:a="%s" xmlns:r="%s" '
            'saveSubsetFonts="1">'
            '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId%d"/></p:sldMasterIdLst>'
            '<p:notesMasterIdLst><p:notesMasterId r:id="rId%d"/></p:notesMasterIdLst>'
            '<p:sldIdLst>%s</p:sldIdLst>'
            '<p:sldSz cx="%d" cy="%d" type="screen16x9"/>'
            '<p:notesSz cx="%d" cy="%d"/>'
            '<p:defaultTextStyle/></p:presentation>'
            ) % (NS_P, NS_A, NS_R, n_slides + 1, n_slides + 2, sld_ids, W, H,
                 mm_to_emu(210), mm_to_emu(297))


def _pres_rels(n_slides, n_layouts):
    rels = []
    for i in range(n_slides):
        rels.append(("rId%d" % (i + 1), REL_SLIDE, "slides/slide%d.xml" % (i + 1)))
    rels.append(("rId%d" % (n_slides + 1), REL_SLIDE_MASTER, "slideMasters/slideMaster1.xml"))
    rels.append(("rId%d" % (n_slides + 2), REL_NOTES_MASTER, "notesMasters/notesMaster1.xml"))
    rels.append(("rId%d" % (n_slides + 3), REL_THEME, "theme/theme1.xml"))
    return _rels(rels)


def _slide(shapes_xml, bg, hidden=False):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:p="%s" xmlns:a="%s" xmlns:r="%s"%s>'
            '<p:cSld name="Slide">%s</p:cSld>'
            '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
            ) % (NS_P, NS_A, NS_R, ' show="0"' if hidden else '',
                 _sp_tree(shapes_xml, bg=bg))


def build_pptx(spec: dict, out_path: Path) -> dict:
    """Write a pptx from a deck spec.

    spec keys:
      title, subtitle, size ('16:9' or '4:3'), theme {colors, fonts},
      slides: list of dicts:
        {layout, title, subtitle?, bullets:[str], evidence:[str], notes:str,
         accent?, two_col:(left[list],right[list])?}
    Returns a manifest dict describing what was written.
    """
    size = spec.get("size", "16:9")
    if size == "4:3":
        W, H = mm_to_emu(254), mm_to_emu(190.5)
    else:
        W, H = mm_to_emu(338.67), mm_to_emu(190.5)
    theme = spec.get("theme") or {}
    colors = dict(theme.get("colors") or {})
    colors.setdefault("dk1", "1A1A1A")
    colors.setdefault("lt1", "FFFFFF")
    colors.setdefault("dk2", "44546A")
    colors.setdefault("lt2", "E7E6E6")
    for i, c in enumerate(["4472C4", "ED7D31", "A5A5A5", "FFC000", "5B9BD5", "70AD47"], 1):
        colors.setdefault("accent%d" % i, c)
    fonts = theme.get("fonts") or ["Arial", "Arial"]
    slides = spec.get("slides") or []
    n_slides = max(1, len(slides))
    n_layouts = len(LAYOUTS)

    files = {}
    files["[Content_Types].xml"] = _content_types(n_slides, n_slides, n_layouts)
    files["_rels/.rels"] = _root_rels()
    files["docProps/core.xml"] = _core_props(spec.get("title", "Academic Presentation"))
    files["docProps/app.xml"] = _app_props(n_slides)
    files["ppt/theme/theme1.xml"] = _theme(colors, fonts)
    files["ppt/presentation.xml"] = _presentation(W, H, n_slides)
    files["ppt/_rels/presentation.xml.rels"] = _pres_rels(n_slides, n_layouts)
    files["ppt/slideMasters/slideMaster1.xml"] = _slide_master(W, H, colors, colors["lt1"])
    files["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = _rels(
        [("rId%d" % (i + 1), REL_LAYOUT, "../slideLayouts/slideLayout%d.xml" % (i + 1))
         for i in range(n_layouts)] +
        [("rId%d" % (n_layouts + 1), REL_THEME, "../theme/theme1.xml")]
    )
    for i, kind in enumerate(LAYOUTS, 1):
        files["ppt/slideLayouts/slideLayout%d.xml" % i] = _layout(kind, W, H, colors)
        files["ppt/slideLayouts/_rels/slideLayout%d.xml.rels" % i] = _rels(
            [("rId1", REL_SLIDE_MASTER, "../slideMaster1.xml")]
        )
    files["ppt/notesMasters/notesMaster1.xml"] = _notes_master(W, H, colors)
    files["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = _rels(
        [("rId1", REL_THEME, "../theme/theme1.xml")]
    )
    files["ppt/presProps.xml"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                  '<p:presentationPr xmlns:p="%s"/>' % NS_P)
    files["ppt/viewProps.xml"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                  '<p:viewPr xmlns:p="%s" lastView="sldView"/>' % NS_P)
    files["ppt/tableStyles.xml"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                    '<a:tblStyleLst xmlns:a="%s" def="{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"/>'
                                    % NS_A)

    sid = 10
    for idx, s in enumerate(slides, 1):
        layout = s.get("layout", "content")
        if layout not in LAYOUTS:
            layout = "content"
        accent = s.get("accent") or colors["accent1"]
        shapes = []
        if layout in ("title", "section"):
            t = str(s.get("title") or "")
            cov = s.get("cover") or {}
            top = float(cov.get("title_top_mm") or (50 if layout == "title" else 60))
            box_h = float(cov.get("title_box_h_mm") or 45)
            pt = int(cov.get("title_pt") or s.get("title_pt") or 36)
            tw_mm = (W - mm_to_emu(40)) / float(mm_to_emu(1))
            shapes.append(_shape(sid, "Title", mm_to_emu(20), mm_to_emu(top),
                                 W - mm_to_emu(40), mm_to_emu(box_h),
                                 _txbody(wrap_lines(t, tw_mm, pt, True), size_pt=pt,
                                         color=accent, bold=True), ph="title"))
            sid += 1
            if s.get("subtitle"):
                sub_top = float(cov.get("subtitle_top_mm") or (top + box_h + 6))
                shapes.append(_shape(sid, "Subtitle", mm_to_emu(20), mm_to_emu(sub_top),
                                     W - mm_to_emu(40), mm_to_emu(30),
                                     _txbody(wrap_lines(s["subtitle"], tw_mm, 20),
                                             size_pt=20, color=colors["dk2"]), ph="subTitle"))
                sid += 1
            shapes.append(_shape(sid, "PageNo", W - mm_to_emu(28), H - mm_to_emu(13),
                                 mm_to_emu(18), mm_to_emu(8),
                                 _txbody([str(idx)], size_pt=9,
                                         color=colors["dk2"], align="r")))
            sid += 1
            # evidence line on title/section slides
            ev = s.get("evidence") or []
            if any(str(b).startswith(("Evidence:", "证据："))
                   for b in (s.get("bullets") or [])):
                ev = []
            if ev:
                shapes.append(_shape(sid, "Evidence", mm_to_emu(20), H - mm_to_emu(30),
                                     W - mm_to_emu(40), mm_to_emu(18),
                                     _txbody(["Source: " + " | ".join(ev[:3])],
                                             size_pt=10, color=colors["dk2"]), ph="ftr"))
                sid += 1
        else:
            # content / two_col / closing
            shapes.append(_shape(sid, "Title", mm_to_emu(18), mm_to_emu(9),
                                 W - mm_to_emu(36), mm_to_emu(18),
                                 _txbody(wrap_lines(s.get("title", ""), 300, 26, True),
                                         size_pt=int(s.get("title_pt") or 26),
                                         color=accent, bold=True), ph="title"))
            sid += 1
            if layout == "two_col" and s.get("two_col"):
                left, right = s["two_col"]
                shapes.append(_shape(sid, "Left", mm_to_emu(18), mm_to_emu(32),
                                     W // 2 - mm_to_emu(24), H - mm_to_emu(56),
                                     _txbody([(ln, 0) for ln in left], size_pt=16,
                                             color=colors["dk1"], bullet=True),
                                     ph="body", ph_idx=1))
                sid += 1
                shapes.append(_shape(sid, "Right", W // 2 + mm_to_emu(6), mm_to_emu(32),
                                     W // 2 - mm_to_emu(24), H - mm_to_emu(56),
                                     _txbody([(ln, 0) for ln in right], size_pt=16,
                                             color=colors["dk1"], bullet=True),
                                     ph="body", ph_idx=2))
                sid += 1
            else:
                bpts = s.get("bullets") or []
                media = bool(s.get("picture") or s.get("chart"))
                body_w = (W - mm_to_emu(36)) if not media else int((W - mm_to_emu(42)) * 0.48)
                bsize = int(s.get("body_pt") or 18)
                top_emu = mm_to_emu(32)
                total_h = H - mm_to_emu(58)
                rest = bpts
                if s.get("hero_pt") and len(bpts) > 1:
                    hero_h = min(mm_to_emu(30), int(total_h * 0.30))
                    shapes.append(_shape(sid, "Claim", mm_to_emu(18),
                                         top_emu + mm_to_emu(2), body_w, hero_h,
                                         _txbody([bpts[0]], size_pt=int(s["hero_pt"]),
                                                 bold=True, color=accent)))
                    sid += 1
                    top_emu = top_emu + hero_h + mm_to_emu(4)
                    total_h = max(mm_to_emu(20), total_h - hero_h - mm_to_emu(4))
                    rest = bpts[1:]
                shapes.append(_shape(sid, "Body", mm_to_emu(18), top_emu,
                                     body_w, total_h,
                                     _txbody([(ln, 0) for ln in rest], size_pt=bsize,
                                             color=colors["dk1"], bullet=True),
                                     ph="body"))
                sid += 1
                if s.get("chart"):
                    cx = mm_to_emu(18) + body_w + mm_to_emu(6)
                    cw = W - mm_to_emu(18) - cx
                    cshapes, sid = chart_shapes(sid, s["chart"], cx, mm_to_emu(34),
                                                cw, H - mm_to_emu(76), colors)
                    shapes.extend(cshapes)
                    if s.get("caption"):
                        shapes.append(_caption(sid, cx, H - mm_to_emu(40), cw,
                                               s["caption"], colors["dk2"]))
                        sid += 1
            shapes.append(_shape(sid, "PageNo", W - mm_to_emu(28), H - mm_to_emu(13),
                                 mm_to_emu(18), mm_to_emu(8),
                                 _txbody([str(idx)], size_pt=9,
                                         color=colors["dk2"], align="r")))
            sid += 1
            ev = s.get("evidence") or []
            if any(str(b).startswith(("Evidence:", "证据："))
                   for b in (" ".join(str(x) for x in (s.get("bullets") or [])),)):
                ev = []  # already stated as a bullet; a footer copy is noise
            if ev:
                shapes.append(_shape(sid, "Evidence", mm_to_emu(18), H - mm_to_emu(20),
                                     W - mm_to_emu(36), mm_to_emu(12),
                                     _txbody(["Evidence: " + " | ".join(ev[:3])],
                                             size_pt=9, color=colors["dk2"]), ph="ftr"))
                sid += 1
        rels = [
            ("rId1", REL_LAYOUT, "../slideLayouts/slideLayout%d.xml" % (list(LAYOUTS).index(layout) + 1)),
            ("rId2", REL_NOTES, "../notesSlides/notesSlide%d.xml" % idx),
        ]
        pic = s.get("picture") or {}
        if pic.get("data") and pic.get("width_px"):
            ext = pic.get("ext") or "png"
            name = "ppt/media/image%d.%s" % (idx, ext)
            files[name] = pic["data"]
            rels.append(("rId3", REL_IMAGE, "../media/image%d.%s" % (idx, ext)))
            pw, ph = int(pic["width_px"]), int(pic["height_px"])
            media = bool(s.get("picture") or s.get("chart"))
            body_w = (W - mm_to_emu(36)) if not s.get("chart") else int((W - mm_to_emu(42)) * 0.48)
            px = mm_to_emu(18) + body_w + mm_to_emu(6) if s.get("chart") else mm_to_emu(18)
            cw = W - mm_to_emu(18) - px
            bx, by, bw2, bh2, _ = aspect_fit(pw, ph, px, mm_to_emu(36), cw,
                                             H - mm_to_emu(74))
            shapes.append(_pic(sid, "Figure", bx, by, bw2, bh2, "rId3",
                               pic.get("descr") or ""))
            sid += 1
            if s.get("caption"):
                shapes.append(_caption(sid, bx, by + bh2 + mm_to_emu(2), bw2,
                                       s["caption"], colors["dk2"]))
                sid += 1
            files["ppt/slides/slide%d.xml" % idx] = _slide(shapes, colors["lt1"],
                                                          hidden=bool(s.get("backup")))
        else:
            files["ppt/slides/slide%d.xml" % idx] = _slide(shapes, colors["lt1"],
                                                          hidden=bool(s.get("backup")))
        files["ppt/slides/_rels/slide%d.xml.rels" % idx] = _rels(rels)
        files["ppt/notesSlides/notesSlide%d.xml" % idx] = _notes_slide(
            "rId1", s.get("notes", ""), W, H, colors)
        files["ppt/notesSlides/_rels/notesSlide%d.xml.rels" % idx] = _rels([
            ("rId1", REL_SLIDE, "../slides/slide%d.xml" % idx),
            ("rId2", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster",
             "../notesMasters/notesMaster1.xml"),
        ])

    out_path.parent.mkdir(parents=True, exist_ok=True)
    names = sorted(files)
    with zipfile.ZipFile(str(out_path), "w", zipfile.ZIP_DEFLATED) as z:
        for name in names:
            # Fixed timestamp: two runs of the same spec must be byte-identical.
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, files[name])

    return {
        "path": str(out_path),
        "slide_count": n_slides,
        "layouts": list(LAYOUTS.values()),
        "size": size,
        "part_count": len(files),
        "editable_text_runs": sum(1 for s in slides for _ in (s.get("bullets") or [])),
    }
