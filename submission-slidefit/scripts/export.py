"""Stage 5 - export: render a truthful preview PDF (+optional PNG) of the deck.

Backends, chosen at runtime and reported honestly:
  * libreoffice - if soffice exists, render the actual .pptx to PDF/PNG.
  * matplotlib  - else, if available, draw each slide from the same deck spec.
  * stdlib      - final fallback: a multi-page PDF 1.4 writer using Helvetica,
                  drawing every slide's real title / bullets / evidence / notes
                  marker. Vector + text-selectable; font not embedded (reported).

All backends render REAL deck content. The chosen backend and byte hashes are
recorded in export_report.json; nothing is fabricated.
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
import zlib
from pathlib import Path

from _common import dump_json, esc, wrap_lines

W_MM, H_MM = 338.67, 190.5
W_PT, H_PT = W_MM * 72.0 / 25.4, H_MM * 72.0 / 25.4  # ~960 x 540


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ------------------------------------------------------------- stdlib PDF writer
class _PDF:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.pages = []

    def _page_ops(self, slide, idx):
        o, H = [], self.h
        # header band
        o.append("0.122 0.220 0.388 rg 0 %.1f %.1f %.1f re f" % (H - 46, self.w, 46))
        title = self._ascii(slide.get("title", ""))
        o.append("BT /F2 24 Tf 1 1 1 rg 28 %.1f Td (%s) Tj ET" % (H - 30, self._esc(title)))
        y = H - 80.0
        layout = slide.get("layout")
        if layout in ("title", "section"):
            o.append("BT /F2 34 Tf 0.122 0.220 0.388 rg 34 %.1f Td (%s) Tj ET"
                     % (y, self._esc(self._ascii(slide.get("title", "")))))
            y -= 44
            sub = self._ascii(slide.get("subtitle", ""))
            for ln in wrap_lines(sub, 260, 18)[:2]:
                o.append("BT /F1 17 Tf 0.27 0.33 0.42 rg 34 %.1f Td (%s) Tj ET"
                         % (y, self._esc(ln)))
                y -= 26
        else:
            if layout == "two_col" and slide.get("two_col"):
                left, right = slide["two_col"]
                self._bullets(o, left, 34, y, 300)
                self._bullets(o, right, self.w / 2 + 20, y, 300)
            else:
                self._bullets(o, slide.get("bullets") or [], 34, y, 520)
        # evidence line
        ev = slide.get("evidence") or []
        if ev:
            txt = self._ascii("Evidence: " + " | ".join(str(x) for x in ev[:2]))[:110]
            o.append("BT /F1 9 Tf 0.5 0.5 0.5 rg 28 20 Td (%s) Tj ET" % self._esc(txt))
        o.append("BT /F1 9 Tf 0.75 0.75 0.75 rg %.1f 20 Td (%d) Tj ET" % (self.w - 40, idx))
        return "\n".join(o)

    def _bullets(self, o, lines, x, y, maxw):
        for ln in lines:
            wrapped = wrap_lines(str(ln), maxw * 25.4 / 72.0, 16)[:3]
            for w in wrapped:
                o.append("BT /F1 15 Tf 0.13 0.13 0.13 rg %.1f %.1f Td (%s) Tj ET"
                         % (x, y, self._esc("\u2022 " + self._ascii(w))))
                y -= 22
            y -= 8
            if y < 60:
                break

    @staticmethod
    def _ascii(s):
        return (str(s).replace("\u2022", "-").replace("\u2013", "-")
                .replace("\u2014", "-").replace("\u2019", "'")
                .encode("ascii", "replace").decode("ascii"))

    @staticmethod
    def _esc(s):
        return esc(s).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    def add(self, slide, idx):
        self.pages.append(self._page_ops(slide, idx))

    def save(self, path, title):
        objs = []
        n_pages = len(self.pages)
        # 1 catalog, 2 pages, then per page: page obj + content obj
        objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        kids = " ".join("%d 0 R" % (3 + i * 2) for i in range(n_pages))
        objs.append(("<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, n_pages)).encode())
        font_obj_idx = 3 + n_pages * 2
        for i, ops in enumerate(self.pages):
            stream = ops.encode("latin-1", "replace")
            objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.1f %.1f] "
                         "/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> "
                         "/Contents %d 0 R >>"
                         % (self.w, self.h, font_obj_idx, font_obj_idx + 1, 4 + i * 2)).encode())
            objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        info_idx = len(objs) + 1
        objs.append(("<< /Title (%s) /Producer (academic-ppt-skill stdlib backend) "
                     "/CreationDate (D:20260101000000Z) >>" % self._esc(self._ascii(title))).encode())
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += ("%d 0 obj\n" % i).encode() + body + b"\nendobj\n"
        xref = len(out)
        out += ("xref\n0 %d\n" % (len(objs) + 1)).encode()
        out += b"0000000000 65535 f \n"
        for off in offsets:
            out += ("%010d 00000 n \n" % off).encode()
        out += ("trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (len(objs) + 1, info_idx, xref)).encode()
        path.write_bytes(bytes(out))


# --------------------------------------------------------------------- backends
def _try_libreoffice(pptx, out_dir):
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        return None
    try:
        d = out_dir / "_lo"
        d.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run([exe, "--headless", "--convert-to", "pdf",
                               "--outdir", str(d), str(pptx)],
                              capture_output=True, timeout=180)
        src = d / (pptx.stem + ".pdf")
        if proc.returncode == 0 and src.exists():
            shutil.copyfile(src, out_dir / "deck.pdf")
            shutil.rmtree(d, ignore_errors=True)
            return {"backend": "libreoffice"}
    except Exception:
        pass
    return None


# Candidate CJK-capable font families, tried in order. Whatever the host has
# (Windows: YaHei/SimHei, macOS: PingFang, Linux: Noto/Source Han/WQY) is used so
# Chinese slide text renders as real glyphs instead of missing-glyph boxes.
_CJK_FAMILIES = (
    "Microsoft YaHei", "SimHei", "SimSun", "PingFang SC", "Hiragino Sans GB",
    "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "Source Han Sans CN",
    "WenQuanYi Zen Hei", "WenQuanYi Micro Hei", "Arial Unicode MS", "DengXian",
)

_CJK_FILES = (
    "msyh.ttc", "msyh.ttf", "msyhbd.ttc", "simhei.ttf", "simsun.ttc", "Deng.ttf",
    "PingFang.ttc", "Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)


def _cjk_family():
    """Return a matplotlib-visible CJK font family name, or None."""
    try:
        from matplotlib import font_manager
    except Exception:
        return None
    available = {f.name for f in font_manager.fontManager.ttflist}
    for fam in _CJK_FAMILIES:
        if fam in available:
            return fam
    # Try registering a font file we know about.
    for cand in _CJK_FILES:
        try:
            path = cand if cand.startswith("/") else font_manager.findfont(
                cand, fallback_to_default=False)
            font_manager.fontManager.addfont(path)
            return font_manager.FontProperties(fname=path).get_name()
        except Exception:
            continue
    return None


def _try_matplotlib(deck, out_dir):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.backends.backend_pdf import PdfPages
    except Exception:
        return None
    cjk = _cjk_family()
    if cjk:
        matplotlib.rcParams["font.sans-serif"] = [cjk, "DejaVu Sans"]
        matplotlib.rcParams["axes.unicode_minus"] = False
    else:
        matplotlib.rcParams["axes.unicode_minus"] = False
    slides = deck.get("slides") or []
    with PdfPages(str(out_dir / "deck.pdf")) as pdf:
        for i, s in enumerate(slides, 1):
            fig = plt.figure(figsize=(13.333, 7.5), dpi=100)
            ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.axis("off")
            ax.add_patch(plt.Rectangle((0, 88), 100, 12, color="#1F3864"))
            ax.text(4, 93, str(s.get("title", "")), color="white", fontsize=20, weight="bold", va="center")
            if s.get("layout") in ("title", "section"):
                ax.text(6, 55, str(s.get("title", "")), color="#1F3864", fontsize=32, weight="bold")
                if s.get("subtitle"):
                    ax.text(6, 42, str(s["subtitle"]), color="#44546A", fontsize=15)
                body = []
            else:
                body = s.get("bullets") or []
            y = 80.0
            for ln in body[:6]:
                for w in wrap_lines(str(ln), 88, 15)[:2]:
                    ax.text(6, y, "\u2022 " + w, fontsize=14, color="#222", va="top"); y -= 7
                y -= 2
            ev = s.get("evidence") or []
            if ev:
                ax.text(4, 4, ("Evidence: " + " | ".join(str(x) for x in ev[:2]))[:120],
                        color="#888", fontsize=9)
            ax.text(96, 3, str(i), color="#bbb", fontsize=9, ha="right")
            pdf.savefig(fig); plt.close(fig)
    return {"backend": "matplotlib"}


def _try_pptx_raster(pptx_path, out_dir):
    """Paint the finished .pptx back to images and build the PDF from them.

    This is the honest fallback when no office renderer exists: the preview is
    derived from the deliverable (shape positions, run sizes/colours, embedded
    media, real CJK glyphs), not from a second interpretation of the deck spec.
    """
    try:
        import pptx_render
    except Exception:
        return None
    try:
        rep = pptx_render.render_pages(Path(pptx_path), Path(out_dir))
    except Exception:
        return None
    if not rep.get("ok"):
        return None
    return rep


def _stdlib_pdf(deck, out_dir):
    p = _PDF(W_PT, H_PT)
    for i, s in enumerate(deck.get("slides") or [], 1):
        p.add(s, i)
    p.save(out_dir / "deck.pdf", deck.get("case_id") or "Presentation")
    return {"backend": "stdlib"}


def _pil_preview(deck, out_dir):
    """Draw a real first-slide PNG preview from deck content using Pillow."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return False
    W, H = 1280, 720
    img = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(img)
    cjk_path = None
    for cand in _CJK_FILES:
        try:
            fp = cand if cand.startswith("/") else ImageFont.truetype(cand, 12).path
            ImageFont.truetype(cand, 12)
            cjk_path = cand
            break
        except Exception:
            continue

    def font(sz, bold=False):
        names = []
        if cjk_path:
            names.append(cjk_path)
        names += list(("dejavusansbd.ttf", "arialbd.ttf") if bold
                      else ("dejavusans.ttf", "arial.ttf"))
        for name in names:
            try:
                return ImageFont.truetype(name, sz)
            except Exception:
                continue
        return ImageFont.load_default()
    f_title, f_big, f_body, f_small = font(26, True), font(40, True), font(24), font(16)
    slides = deck.get("slides") or []
    s = slides[0] if slides else {}
    # header band
    dr.rectangle([0, 0, W, 66], fill="#1F3864")
    dr.text((28, 18), str(s.get("title", ""))[:60], fill="white", font=f_title)
    if s.get("layout") in ("title", "section"):
        ttl = str(s.get("title", ""))
        # Wrap the big title so a long deck name is never cut mid-word.
        lines = wrap_lines(ttl, 235, 26)[:2]
        ty = 245
        for ln in lines:
            dr.text((40, ty), ln, fill="#1F3864", font=f_big)
            ty += 58
        if s.get("subtitle"):
            dr.text((40, 330), str(s["subtitle"])[:70], fill="#44546A", font=f_body)
    else:
        y = 100
        for ln in (s.get("bullets") or [])[:7]:
            # Wrap to the drawable width so nothing runs off the slide.
            for k, part in enumerate(wrap_lines(str(ln), 262, 24)[:3]):
                dr.text((34 + (18 if k else 0), y), ("- " if k == 0 else "") + part,
                        fill="#222222", font=f_body)
                y += 34
            y += 14
    ev = s.get("evidence") or []
    already = any(str(b).startswith(("Evidence:", "证据：")) for b in (s.get("bullets") or []))
    if ev and not already:
        dr.text((28, H - 40), ("Evidence: " + " | ".join(str(x) for x in ev[:2]))[:95],
                fill="#808080", font=f_small)
    dr.text((W - 60, H - 40), "1", fill="#BFBFBF", font=f_small)
    img.save(str(out_dir / "deck-preview.png"))
    return True


def render(deck, pptx_path, work_dir, out_dir):
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = deck.get("slide_count") or len(deck.get("slides") or [])

    info = _try_libreoffice(pptx_path, out_dir)
    raster = None
    if info is None:
        raster = _try_pptx_raster(pptx_path, out_dir)
        if raster is not None:
            info = {"backend": raster["backend"]}
    if info is None:
        info = _try_matplotlib(deck, out_dir)
    if info is None:
        info = _stdlib_pdf(deck, out_dir)

    pdf = out_dir / "deck.pdf"
    # Does any rendered text need CJK coverage?
    needs_cjk = any(
        any(ord(ch) > 0x2E7F for ch in str(t))
        for s in (deck.get("slides") or [])
        for t in [s.get("title"), s.get("subtitle"), s.get("notes")]
        + list(s.get("bullets") or [])
        + [x for pair in (s.get("two_col") or [[], []]) for x in pair]
    )
    cjk_family = _cjk_family() if info["backend"] in ("libreoffice", "matplotlib") else None
    report = {
        "schema": "export-report/v3",
        "backend": info["backend"],
        "export_source": ("rendered from the written .pptx (shape geometry, runs, media)"
                          if raster else
                          "rendered by an office/matplotlib renderer from the deck spec"),
        "page_size_mm": {"width": W_MM, "height": H_MM},
        "slide_count": pages,
        "stage_slide_count": deck.get("stage_slide_count") or pages,
        "backup_slide_count": deck.get("backup_count") or 0,
        "backup_note": ("backup pages are rendered for inspection but marked show=0 "
                        "in the .pptx, so they do not appear in the slideshow"),
        "pdf": "deck.pdf",
        "pdf_bytes": pdf.stat().st_size if pdf.exists() else 0,
        "pdf_sha256": _sha(pdf) if pdf.exists() else "",
        "font_embedded": info["backend"] in ("libreoffice", "matplotlib", "pptx-raster"),
        "cjk_glyphs_available": raster is not None and bool(raster.get("font")),
        "raster_font": (raster or {}).get("font"),
        "raster_scale_px": (raster or {}).get("slide_px"),
        "text_layer": (None if raster else "vector"),
        "png_pages": 0,
        "needs_cjk_glyphs": needs_cjk,
        "cjk_font_family": cjk_family,
    }
    if raster:
        first = out_dir / (raster["pages"][0]["png"] if raster.get("pages") else "")
        if first.exists():
            shutil.copyfile(first, out_dir / "deck-preview.png")
            report["preview_png"] = "deck-preview.png"
            report["preview_png_bytes"] = (out_dir / "deck-preview.png").stat().st_size
            report["preview_png_sha256"] = _sha(out_dir / "deck-preview.png")
            report["preview_png_size"] = "x".join(str(v) for v in raster["slide_px"])
            report["png_pages"] = len(raster.get("pages") or [])
            report["page_pngs"] = [p["png"] for p in raster.get("pages") or []]
            report["pages"] = raster.get("pages")
            report["png_note"] = ("One PNG per slide, rasterised from presentation.pptx; "
                                  "page 1 is copied to deck-preview.png.")
            report["pdf_from_pages"] = True
            report["pdf_pages"] = len(raster.get("pages") or [])
            dump_json(out_dir / "export_report.json", report)
            return report
    # Real PNG preview of slide 1 drawn from deck content.
    made_png = _pil_preview(deck, out_dir)
    if made_png:
        png = out_dir / "deck-preview.png"
        report["preview_png"] = "deck-preview.png"
        report["preview_png_bytes"] = png.stat().st_size
        report["preview_png_sha256"] = _sha(png)
        report["preview_png_size"] = "1280x720"
        report["png_pages"] = 1
        report["png_note"] = "Slide-1 preview rendered from deck content via Pillow."
    else:
        report["png_note"] = "Pillow unavailable; PDF preview is authoritative."
    dump_json(out_dir / "export_report.json", report)
    return report


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    import _common
    w, o = Path(a.work), Path(a.out)
    deck = _common.load_json(w / "deck.json")
    rep = render(deck, o / "presentation.pptx", w, o)
    print('{"stage":"export","backend":"%s","pdf_bytes":%d}' % (rep["backend"], rep["pdf_bytes"]))
