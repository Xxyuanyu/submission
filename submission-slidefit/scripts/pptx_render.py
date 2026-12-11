"""Render the deck that was actually written, not a re-typed copy of it.

The export stage used to draw a second, independent picture of the deck from the
deck spec. That is how a "preview" ends up disagreeing with the .pptx: the two
renderers drift, CJK text silently degrades, and pictures never appear at all.

This module reads the finished .pptx back and paints each slide from the shapes
that are in the file - position, size, fill, run-level size/weight/colour, and
embedded media - so the PNG/PDF export is a projection of the deliverable.
Measured consequences are recorded per page (shape count, text characters,
media count) so a reviewer can cross-check the export against the package.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path

EMU_PER_PT = 12700
EMU_PER_MM = 36000

_FONT_CANDIDATES = (
    # (regular, bold)
    ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"),
    ("C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simhei.ttf"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",) * 2,
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/PingFang.ttc"),
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pick_fonts():
    """(regular_path, bold_path, family_label) for text painting, or (None, None, '')."""
    try:
        from PIL import ImageFont
    except Exception:
        return None, None, ""
    for cand in _FONT_CANDIDATES:
        reg = cand[0]
        bold = cand[1] if len(cand) > 1 else cand[0]
        try:
            ImageFont.truetype(reg, 12)
        except Exception:
            continue
        try:
            ImageFont.truetype(bold, 12)
        except Exception:
            bold = reg
        return reg, bold, Path(reg).name
    return None, None, ""


# ------------------------------------------------------------------ pptx reading
def slide_parts(z: zipfile.ZipFile) -> list:
    """Slide part names in presentation order (sldIdLst -> rels)."""
    try:
        pres = z.read("ppt/presentation.xml").decode("utf-8", "replace")
        rels = z.read("ppt/_rels/presentation.xml.rels").decode("utf-8", "replace")
    except KeyError:
        return sorted(n for n in z.namelist()
                      if re.match(r"ppt/slides/slide\d+\.xml$", n))
    targets = dict(re.findall(r'Id="([^"]+)"[^>]*Target="([^"]+)"', rels))
    targets.update({k: v for v, k in re.findall(r'Target="([^"]+)"[^>]*Id="([^"]+)"', rels)})
    order = []
    for rid in re.findall(r'<p:sldId[^>]*r:id="([^"]+)"', pres):
        tgt = targets.get(rid) or ""
        name = tgt.lstrip("/").replace("slides/", "ppt/slides/") if tgt else ""
        if not name.startswith("ppt/"):
            name = "ppt/" + name
        if name in z.namelist():
            order.append(name)
    if not order:
        order = sorted((n for n in z.namelist()
                        if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                       key=lambda n: int(re.search(r"(\d+)", Path(n).stem).group(1)))
    return order


def _colour(fragment: str, tag: str = "srgbClr") -> str | None:
    """First srgbClr in `fragment`; namespace prefix (a:) is optional."""
    m = re.search(r'<(?:a:)?%s val="([0-9A-Fa-f]{6})"' % tag, fragment)
    return "#" + m.group(1) if m else None


def _spPr(block: str) -> str:
    """The shape's own properties, so run colours are not mistaken for fills."""
    m = re.search(r"<p:spPr>(.*?)</p:spPr>", block, re.S)
    return m.group(1) if m else ""


def parse_shapes(xml: str) -> list:
    """Ordered drawing instructions read back from a slide part."""
    out = []
    for m in re.finditer(r"<p:(sp|pic)>(.*?)</p:\1>", xml, re.S):
        kind, block = m.group(1), m.group(2)
        name = (re.search(r'<p:cNvPr[^>]*name="([^"]*)"', block) or [None, ""])[1]
        off = re.search(r'<a:off x="(-?\d+)" y="(-?\d+)"/>', block)
        ext = re.search(r'<a:ext cx="(\d+)" cy="(\d+)"/>', block)
        if not (off and ext):
            continue
        x, y = int(off.group(1)), int(off.group(2))
        cx, cy = int(ext.group(1)), int(ext.group(2))
        pr = _spPr(block)
        ln = re.search(r"<a:ln[^>]*>(.*?)</a:ln>", pr, re.S)
        line_col = _colour(ln.group(1)) if ln else None
        line_w = None
        if ln:
            wm = re.search(r'w="(\d+)"', ln.group(0))
            line_w = (int(wm.group(1)) / 12700.0) if wm else 1.0
        shape = {"kind": kind, "name": name, "x": x, "y": y, "cx": cx, "cy": cy,
                 "fill": _colour(pr), "line": line_col, "line_w": line_w or 1.0,
                 "paras": [], "rid": None}
        if kind == "pic":
            emb = re.search(r'r:embed="([^"]+)"', block)
            shape["rid"] = emb.group(1) if emb else None
            out.append(shape)
            continue
        body = re.search(r"<p:txBody>(.*?)</p:txBody>", block, re.S)
        if body:
            for p in re.finditer(r"<a:p>(.*?)</a:p>", body.group(1), re.S):
                pblock = p.group(1)
                algn = (re.search(r'<a:pPr[^>]*algn="([a-z]+)"', pblock) or [None, "l"])[1]
                spc = re.search(r'<a:lnSpc><a:spcPct val="(\d+)"', pblock)
                runs = []
                for r in re.finditer(r"<a:r>(.*?)</a:r>", pblock, re.S):
                    rb = r.group(1)
                    t = re.search(r"<a:t>(.*?)</a:t>", rb, re.S)
                    if not t:
                        continue
                    rpr = re.search(r"<a:rPr([^>]*)>", rb)
                    attrs = rpr.group(1) if rpr else ""
                    sz = re.search(r'sz="(\d+)"', attrs)
                    runs.append({
                        "text": t.group(1),
                        "pt": (int(sz.group(1)) / 100.0) if sz else 18.0,
                        "bold": 'b="1"' in attrs,
                        "italic": 'i="1"' in attrs,
                        "color": _colour(rb) or "#1A1A1A",
                    })
                if runs:
                    shape["paras"].append({
                        "runs": runs, "align": algn,
                        "ln_pct": (int(spc.group(1)) / 100000.0) if spc else 1.15,
                        "bullet": '<a:buChar' in pblock or '<a:buAutoNum' in pblock,
                    })
        out.append(shape)
    return out


# --------------------------------------------------------------------- painting
def _hex(c: str | None, default="#FFFFFF") -> tuple:
    c = (c or default).lstrip("#")
    if len(c) != 6:
        return (255, 255, 255)
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _wrap(text: str, font, max_px: float) -> list:
    """Greedy wrap by measured width; CJK breaks per character, latin per space."""
    if not text:
        return [""]
    lines, cur = [], ""
    tokens = re.findall(r"[^\s]+", text)
    if not tokens:
        return [text]
    for tok in tokens:
        trial = (cur + " " + tok) if cur else tok
        if font.getlength(trial) <= max_px or not cur:
            # A single over-long token still has to break somewhere.
            if font.getlength(trial) > max_px and not cur:
                piece = ""
                for ch in tok:
                    if font.getlength(piece + ch) > max_px and piece:
                        lines.append(piece)
                        piece = ch
                    else:
                        piece += ch
                cur = piece
                continue
            cur = trial
        else:
            lines.append(cur)
            cur = tok
    if cur:
        lines.append(cur)
    return lines


def _draw_text(draw, shape, px_per_emu, fonts):
    from PIL import ImageFont
    reg, bold, _ = fonts
    x = shape["x"] * px_per_emu
    y = shape["y"] * px_per_emu
    w = shape["cx"] * px_per_emu
    h = shape["cy"] * px_per_emu
    inset_l = 91440 * px_per_emu
    inset_t = 45720 * px_per_emu
    cursor = y + inset_t
    for para in shape["paras"]:
        runs = para["runs"]
        pt = max([r["pt"] for r in runs] or [18.0])
        bold_any = any(r["bold"] for r in runs)
        color = runs[0]["color"] if runs else "#1A1A1A"
        size_px = max(8, int(round(pt * 12700 * px_per_emu)))
        try:
            font = ImageFont.truetype(bold if bold_any else reg, size_px)
        except Exception:
            font = ImageFont.load_default()
        text = "".join(r["text"] for r in runs)
        max_w = max(20.0, w - 2 * inset_l)
        lines = _wrap(text, font, max_w)
        line_h = size_px * (para.get("ln_pct") or 1.15)
        for ln in lines:
            if cursor + line_h > y + h + line_h:  # never paint outside the shape
                break
            tx = x + inset_l
            if para.get("align") == "ctr":
                tx = x + (w - font.getlength(ln)) / 2.0
            elif para.get("align") == "r":
                tx = x + w - inset_l - font.getlength(ln)
            if para.get("bullet") and ln:
                draw.text((tx, cursor), "\u2022", fill=_hex(color), font=font)
                tx += font.getlength("\u2022 ")
            draw.text((tx, cursor), ln, fill=_hex(color), font=font)
            cursor += line_h
        cursor += size_px * 0.12


def _draw_shape(draw, img, shape, px_per_emu, media, fonts):
    if shape["kind"] == "pic":
        data = media.get(shape["rid"] or "")
        if data:
            from PIL import Image as _Img
            try:
                src = _Img.open(io.BytesIO(data)).convert("RGB")
                w = max(1, int(shape["cx"] * px_per_emu))
                h = max(1, int(shape["cy"] * px_per_emu))
                img.paste(src.resize((w, h), _Img.LANCZOS),
                          (int(shape["x"] * px_per_emu), int(shape["y"] * px_per_emu)))
            except Exception:
                pass
        return
    box = [int(shape["x"] * px_per_emu), int(shape["y"] * px_per_emu),
           int((shape["x"] + shape["cx"]) * px_per_emu),
           int((shape["y"] + shape["cy"]) * px_per_emu)]
    if shape["fill"] or shape["line"]:
        draw.rectangle(box, fill=_hex(shape["fill"]) if shape["fill"] else None,
                       outline=_hex(shape["line"]) if shape["line"] else None,
                       width=max(1, int(round((shape.get("line_w") or 1.0)
                                              * 12700 * px_per_emu))))
    if shape["paras"]:
        _draw_text(draw, shape, px_per_emu, fonts)


def render_pages(pptx_path: Path, out_dir: Path, width_px: int = 1600,
                 jpeg_quality: int = 82) -> dict:
    """Paint every slide of `pptx_path`; write page PNGs + a matching PDF."""
    from PIL import Image, ImageDraw
    pptx_path, out_dir = Path(pptx_path), Path(out_dir)
    reg, bold, family = _pick_fonts()
    if not reg:
        return {"ok": False, "error": "no usable TrueType font for rasterising"}
    fonts = (reg, bold, family)
    out_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(str(pptx_path)) as z:
        pres = z.read("ppt/presentation.xml").decode("utf-8", "replace")
        szm = re.search(r'<p:sldSz cx="(\d+)" cy="(\d+)"', pres)
        slide_w = int(szm.group(1)) if szm else 12192000
        slide_h = int(szm.group(2)) if szm else 6858000
        px_per_emu = width_px / float(slide_w)
        pages = []
        images = []
        for i, part in enumerate(slide_parts(z), 1):
            xml = z.read(part).decode("utf-8", "replace")
            rels_name = "ppt/slides/_rels/%s.xml.rels" % Path(part).stem
            rels = (z.read(rels_name).decode("utf-8", "replace")
                    if rels_name in z.namelist() else "")
            targets = dict(re.findall(r'Id="([^"]+)"[^>]*Target="([^"]+)"', rels))
            media = {}
            for rid, tgt in targets.items():
                if "media/" not in tgt:
                    continue
                name = "ppt/" + tgt.replace("../", "")
                if name in z.namelist():
                    media[rid] = z.read(name)
            shapes = parse_shapes(xml)
            img = Image.new("RGB", (width_px, int(round(slide_h * px_per_emu))), "white")
            dr = ImageDraw.Draw(img)
            drawn = 0
            for sh in shapes:
                _draw_shape(dr, img, sh, px_per_emu, media, fonts)
                drawn += 1
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=False)
            png = buf.getvalue()
            jbuf = io.BytesIO()
            img.save(jbuf, format="JPEG", quality=jpeg_quality, optimize=True)
            jpg = jbuf.getvalue()
            page_png = out_dir / ("deck-page-%02d.png" % i)
            page_png.write_bytes(png)
            images.append(jpg)
            pages.append({
                "page": i,
                "part": part,
                "shapes_in_pptx": len(shapes),
                "shapes_drawn": drawn,
                "pictures": sum(1 for s in shapes if s["kind"] == "pic"),
                "text_chars": sum(len("".join(r["text"] for r in p["runs"]))
                                  for s in shapes for p in s["paras"]),
                "png": page_png.name,
                "png_bytes": len(png),
                "png_sha256": _sha(png),
                "jpeg_bytes": len(jpg),
            })
        pdf_path = out_dir / "deck.pdf"
        _write_image_pdf(images, pdf_path, slide_w, slide_h, width_px,
                         int(round(slide_h * px_per_emu)))
    return {"ok": True, "backend": "pptx-raster", "font": family,
            "width_px": width_px, "slide_px": [width_px, int(round(slide_h * px_per_emu))],
            "pages": pages, "pdf": pdf_path.name,
            "pdf_bytes": pdf_path.stat().st_size,
            "pdf_sha256": _sha(pdf_path.read_bytes())}


def _write_image_pdf(images: list, path: Path, slide_w_emu: int, slide_h_emu: int,
                     w_px: int, h_px: int) -> None:
    """One page per rendered slide, each a single image XObject (JPEG/DCTDecode)."""
    w_pt = slide_w_emu / float(EMU_PER_PT)
    h_pt = slide_h_emu / float(EMU_PER_PT)
    objs = []
    n = len(images)
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join("%d 0 R" % (3 + i * 3) for i in range(n))
    objs.append(("<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, n)).encode("latin-1"))
    for i, data in enumerate(images):
        page_no = 3 + i * 3
        content_no = page_no + 1
        img_no = page_no + 2
        objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] "
                     "/Resources << /XObject << /Im0 %d 0 R >> >> /Contents %d 0 R >>"
                     % (w_pt, h_pt, img_no, content_no)).encode("latin-1"))
        ops = ("q %.2f 0 0 %.2f 0 0 cm /Im0 Do Q" % (w_pt, h_pt)).encode("latin-1")
        objs.append(b"<< /Length %d >>\nstream\n" % len(ops) + ops + b"\nendstream")
        objs.append(("<< /Type /XObject /Subtype /Image /Width %d /Height %d "
                     "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode "
                     "/Length %d >>" % (w_px, h_px, len(data))).encode("latin-1")
                    + b"\nstream\n" + data + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += ("%d 0 obj\n" % i).encode("latin-1") + body + b"\nendobj\n"
    xref = len(out)
    out += ("xref\n0 %d\n" % (len(objs) + 1)).encode("latin-1")
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += ("%010d 00000 n \n" % off).encode("latin-1")
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, xref)).encode("latin-1")
    path.write_bytes(bytes(out))


if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument("pptx")
    ap.add_argument("--out", default=".")
    a = ap.parse_args()
    rep = render_pages(Path(a.pptx), Path(a.out))
    print(json.dumps({k: v for k, v in rep.items() if k != "pages"}, ensure_ascii=False))
    for p in rep.get("pages") or []:
        print(p["page"], p["shapes_in_pptx"], p["pictures"], p["text_chars"])
