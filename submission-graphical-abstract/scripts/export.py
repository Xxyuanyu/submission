"""Stage 6 - export: PDF (vector, text selectable) and PNG (inspection raster).

Two independent backends, chosen at runtime and reported honestly:

  A. matplotlib  - preferred. Emits a true vector PDF with an embedded font
                   and a raster PNG at the requested DPI. Deterministic because
                   dates and metadata are pinned.
  B. stdlib      - fallback PDF writer built on the PDF 1.4 reference syntax
                   using a standard-14 Helvetica. This path is genuinely
                   vector and text-selectable, but the font is NOT embedded, so
                   the compliance check reports `font_embedded=false` instead
                   of pretending otherwise.

PNG has no stdlib path. If matplotlib is absent the PNG is skipped and the
reason is written to `export_report.json`; the PDF is still produced.
"""
from __future__ import annotations

import hashlib
import os
import zlib
from pathlib import Path

from _common import dump_json, esc, fmt_unit, r2, write_text

MM = 72.0 / 25.4  # points per millimetre
TYPE_FILL = {
    "molecule": (0.910, 0.945, 0.984), "cell": (0.918, 0.965, 0.925),
    "process": (0.992, 0.949, 0.890), "subject": (0.953, 0.918, 0.965),
    "reagent": (0.984, 0.918, 0.918), "entity": (0.949, 0.957, 0.969),
}
TYPE_STROKE = {
    "molecule": (0.184, 0.427, 0.659), "cell": (0.180, 0.490, 0.310),
    "process": (0.706, 0.455, 0.110), "subject": (0.420, 0.290, 0.541),
    "reagent": (0.651, 0.231, 0.231), "entity": (0.353, 0.400, 0.447),
}
GLYPH_RGB = {"negative": (0.702, 0.149, 0.118),
             "positive": (0.106, 0.420, 0.227),
             "neutral": (0.290, 0.333, 0.376)}


# --------------------------------------------------------------------- backend B
class _PDF:
    """Minimal PDF 1.4 writer: vector paths + real text, one page."""

    def __init__(self, w_pt: float, h_pt: float):
        self.w, self.h = w_pt, h_pt
        self.ops: list[str] = []

    def rect(self, x, y, w, h, fill=None, stroke=None, lw=1.0, rx=0.0):
        # PDF origin is bottom-left; layout origin is top-left.
        Y = self.h - (y + h)
        o = ["%.2f w" % lw]
        if fill:
            o.append("%.3f %.3f %.3f rg" % fill)
        if stroke:
            o.append("%.3f %.3f %.3f RG" % stroke)
        cmd = "re" if rx <= 0 else "re"
        o.append("%.2f %.2f %.2f %.2f %s" % (x, Y, w, h, cmd))
        o.append("B" if (fill and stroke) else ("f" if fill else "S"))
        if rx > 0:  # rounded corners are a cosmetic nicety; square is compliant
            pass
        self.ops.append(" ".join(o))

    def line(self, x1, y1, x2, y2, rgb, lw=1.0, dash=None):
        o = ["%.2f w" % lw, "%.3f %.3f %.3f RG" % rgb]
        if dash:
            o.append("[%s] 0 d" % " ".join(str(d) for d in dash))
        o.append("%.2f %.2f m %.2f %.2f l S"
                 % (x1, self.h - y1, x2, self.h - y2))
        self.ops.append(" ".join(o))

    def curve(self, x1, y1, cx1, cy1, cx2, cy2, x2, y2, rgb, lw=1.0):
        self.ops.append(
            "%.2f w %.3f %.3f %.3f RG %.2f %.2f m %.2f %.2f %.2f %.2f "
            "%.2f %.2f c S" % (lw, *rgb, x1, self.h - y1, cx1, self.h - cy1,
                               cx2, self.h - cy2, x2, self.h - y2))

    def triangle(self, x, y, size, angle_deg, rgb):
        import math
        a = math.radians(angle_deg)
        pts = []
        for ddx, ddy in ((0.0, 0.0), (-size, size * 0.42), (-size, -size * 0.42)):
            pts.append((x + ddx * math.cos(a) - ddy * math.sin(a),
                        y + ddx * math.sin(a) + ddy * math.cos(a)))
        o = ["%.3f %.3f %.3f rg" % rgb]
        o.append("%.2f %.2f m %.2f %.2f l %.2f %.2f l f"
                 % (pts[0][0], self.h - pts[0][1], pts[1][0], self.h - pts[1][1],
                    pts[2][0], self.h - pts[2][1]))
        self.ops.append(" ".join(o))

    def text(self, x, y, size, s, rgb=(0.06, 0.08, 0.09), bold=False):
        fam = "F2" if bold else "F1"
        self.ops.append(
            "BT /%s %.2f Tf %.3f %.3f %.3f rg %.2f %.2f Td (%s) Tj ET"
            % (fam, size, *rgb, x, self.h - y, esc(s).replace("\\", "\\\\")
               .replace("(", "\\(").replace(")", "\\)")))

    def save(self, path: Path, title: str):
        stream = "\n".join(self.ops).encode("latin-1", "replace")
        objs: list[bytes] = []
        objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
        objs.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] "
                     "/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> "
                     "/Contents 4 0 R >>" % (self.w, self.h)).encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        for base in (b"Helvetica", b"Helvetica-Bold"):
            objs.append(("<< /Type /Font /Subtype /Type1 /BaseFont /%s "
                         "/Encoding /WinAnsiEncoding >>" % base.decode()).encode())
        n = len(objs)
        info_idx = n + 1
        objs.append(("<< /Title (%s) /Producer (diagram-editor skill, stdlib backend) "
                     "/Creator (diagram-editor) /CreationDate (D:20260101000000Z) >>"
                     % esc(title)).encode())

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, start=1):
            offsets.append(len(out))
            out += ("%d 0 obj\n" % i).encode() + body + b"\nendobj\n"
        xref_pos = len(out)
        out += ("xref\n0 %d\n" % (n + 1)).encode()
        out += b"0000000000 65535 f \n"
        for off in offsets:
            out += ("%010d 00000 n \n" % off).encode()
        out += ("trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (n + 1, info_idx, xref_pos)).encode()
        path.write_bytes(bytes(out))
        return len(out)


# --------------------------------------------------------------------- backend A
def _mpl_available() -> bool:
    try:
        import matplotlib  # noqa: F401
        return True
    except Exception:
        return False


# Candidate CJK font files on common CI/desktop images. The first existing
# path is used; none of these is bundled, so nothing here fabricates a glyph.
CJK_FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
]


def _pick_cjk_font(layout: dict) -> str | None:
    """Return a usable CJK font path only when the figure actually needs one."""
    text = " ".join(n.get("label", "") for n in layout.get("nodes", []))
    text += " ".join(g.get("label", "") for g in layout.get("legend", []))
    if not any("\u4e00" <= ch <= "\u9fff" for ch in text):
        return None
    for path in CJK_FONT_CANDIDATES:
        if Path(path).is_file():
            return path
    return None


def _hex_rgb(value: str):
    v = value.strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    return tuple(int(v[i:i+2], 16) / 255.0 for i in (0, 2, 4))


def render_mpl(layout: dict, pdf_path: Path, png_path: Path, dpi: int) -> dict:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, Rectangle

    cjk_font = _pick_cjk_font(layout)
    if cjk_font:
        from matplotlib import font_manager
        font_manager.fontManager.addfont(cjk_font)
        name = font_manager.FontProperties(fname=cjk_font).get_name()
        plt.rcParams["font.family"] = [name]
        plt.rcParams["axes.unicode_minus"] = False

    os.environ.setdefault("SOURCE_DATE_EPOCH", "1767225600")
    c = layout["canvas"]
    w_in, h_in = c["width_mm"] / 25.4, c["height_mm"] / 25.4
    fig = plt.figure(figsize=(w_in, h_in))
    fig.patch.set_facecolor("white")
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, c["width_mm"])
    ax.set_ylim(c["height_mm"], 0)
    ax.set_axis_off()

    # panel frames (background)
    for p in layout.get("panels", []):
        ax.add_patch(FancyBboxPatch(
            (p["x"], p["y"]), p["w"], p["h"],
            boxstyle="round,pad=0,rounding_size=1.0",
            linewidth=0.9, edgecolor=_hex_rgb(p["stroke"]),
            facecolor=_hex_rgb(p["fill"]), zorder=1))

    # reading-order arrows
    for e in layout["edges"]:
        ax.annotate("", xy=(e["x2"], e["y2"]), xytext=(e["x1"], e["y1"]),
                    arrowprops=dict(arrowstyle="-|>", color="#5A6672",
                                    lw=1.0, mutation_scale=8), zorder=2)

    for n in layout["nodes"]:
        nt = n["type"]
        if nt == "panel":
            continue
        fill = _hex_rgb(n.get("fill") or "#FFFFFF")
        stroke = _hex_rgb(n.get("stroke") or "#B8C2CC")
        if nt == "header":
            ax.add_patch(FancyBboxPatch(
                (n["x"], n["y"]), n["w"], n["h"],
                boxstyle="round,pad=0,rounding_size=0.8",
                linewidth=0.5, edgecolor=stroke, facecolor=fill, zorder=3))
            ax.text(n["x"] + 3.0, n["y"] + n["h"] - 2.6, n["label"],
                    fontsize=8.4, color="#FFFFFF", fontweight="bold",
                    ha="left", va="center", zorder=4)
        elif nt == "point":
            ax.add_patch(FancyBboxPatch(
                (n["x"], n["y"]), n["w"], n["h"],
                boxstyle="round,pad=0,rounding_size=0.6",
                linewidth=0.5, edgecolor=stroke, facecolor=fill, zorder=3))
            # Draw pre-wrapped lines explicitly; matplotlib's wrap=True does
            # not respect the box width and lets long text run across panels.
            lines = n.get("lines") or [n["label"]]
            lh = 6.2 * 0.3528 * 1.28
            total = len(lines) * lh
            y0 = n["y"] + (n["h"] - total) / 2.0 + lh * 0.85
            for i, ln in enumerate(lines):
                ax.text(n["x"] + 1.5, y0 + i * lh, ln,
                        fontsize=6.2, color="#1B2126", ha="left", va="center",
                        zorder=4)
        elif nt == "datum":
            ax.add_patch(Rectangle((n["x"], n["y"]), n["w"], n["h"],
                                   linewidth=0.5, edgecolor=stroke,
                                   facecolor=fill, zorder=3))
            val = n.get("value")
            unit = n.get("unit") or ""
            valtxt = fmt_unit(val, unit) if isinstance(val, (int, float)) else str(val or "")
            ax.text(n["x"] + n["w"] + 2.0, n["y"] + n["h"] - 1.0,
                    "%s  %s" % (n["label"], valtxt),
                    fontsize=5.6, color="#17324D", ha="left", va="center", zorder=4)

    # title
    if layout.get("title"):
        ax.text(c["margin_mm"], c["margin_mm"] + 8.0, layout["title"],
                fontsize=12.5, color="#10161B", fontweight="bold",
                ha="left", va="center", zorder=5)

    # legend in right portion of the bottom band
    band = layout.get("data_band") or {}
    lx = c["margin_mm"] + (c["width_mm"] - 2 * c["margin_mm"]) * 0.66
    ly = band.get("top_mm", c["height_mm"] - 50.0) + 8.0
    ax.text(lx, ly, "Legend", fontsize=6.4, color="#10161B", fontweight="bold",
            ha="left", va="center", zorder=5)
    yy = ly + 4.6
    for item in layout["legend"]:
        ax.add_patch(Rectangle((lx, yy - 2.0), 5.5, 3.6,
                               facecolor=_hex_rgb(item["fill"]),
                               edgecolor=_hex_rgb(item["stroke"]), lw=0.5, zorder=5))
        ax.text(lx + 7.5, yy, item["label"].replace("_", " "),
                fontsize=5.6, color="#1B2126", ha="left", va="center", zorder=5)
        yy += 6.0
    note = band.get("scale_note") or ""
    if note:
        ax.text(lx, yy + 1.0, note, fontsize=5.2, color="#4A5560",
                ha="left", va="center", zorder=5)

    fig.savefig(pdf_path, format="pdf", dpi=max(300, dpi),
                facecolor="white", metadata={"CreationDate": None,
                                             "ModDate": None,
                                             "Creator": "graphical-abstract-editor",
                                             "Producer": "graphical-abstract-editor (matplotlib)"})
    png_ok = True
    try:
        fig.savefig(png_path, format="png", dpi=dpi, facecolor="white")
    except Exception:
        png_ok = False
    plt.close(fig)
    return {"pdf": pdf_path.exists(), "png": png_ok}


def render_stdlib(layout: dict, pdf_path: Path) -> dict:
    c = layout["canvas"]
    p = _PDF(c["width_mm"] * MM, c["height_mm"] * MM)
    for pf in layout.get("panels", []):
        p.rect(pf["x"] * MM, pf["y"] * MM, pf["w"] * MM, pf["h"] * MM,
               _hex_rgb(pf["fill"]), _hex_rgb(pf["stroke"]), 0.9)
    for e in layout["edges"]:
        p.line(e["x1"] * MM, e["y1"] * MM, e["x2"] * MM, e["y2"] * MM,
               (0.35, 0.40, 0.45), 1.0)
        import math
        ang = math.degrees(math.atan2(-(e["y2"] - e["y1"]), e["x2"] - e["x1"]))
        p.triangle(e["x2"] * MM, e["y2"] * MM, 4.0, ang, (0.35, 0.40, 0.45))
    for n in layout["nodes"]:
        nt = n["type"]
        if nt == "panel":
            continue
        fill = _hex_rgb(n.get("fill") or "#FFFFFF")
        stroke = _hex_rgb(n.get("stroke") or "#B8C2CC")
        p.rect(n["x"] * MM, n["y"] * MM, n["w"] * MM, n["h"] * MM, fill, stroke, 0.6)
        from _common import text_width_pt
        if nt == "header":
            p.text(n["x"] * MM + 2.0, (n["y"] + n["h"] - 2.6) * MM, 7.6,
                   n["label"], (1, 1, 1), bold=True)
        elif nt == "point":
            for i, ln in enumerate(n.get("lines") or [n["label"]]):
                p.text(n["x"] * MM + 1.5, (n["y"] + 3.0 + i * 3.6) * MM,
                       5.6, ln, (0.11, 0.13, 0.15))
        elif nt == "datum":
            val = n.get("value"); unit = n.get("unit") or ""
            valtxt = fmt_unit(val, unit) if isinstance(val, (int, float)) else str(val or "")
            p.text((n["x"] + n["w"] + 2.0) * MM, (n["y"] + n["h"] - 1.0) * MM,
                   5.2, "%s %s" % (n["label"], valtxt), (0.09, 0.20, 0.30))
    if layout.get("title"):
        p.text(c["margin_mm"] * MM, (c["margin_mm"] + 8.0) * MM, 12.0,
               layout["title"], (0.06, 0.08, 0.09), bold=True)
    band = layout.get("data_band") or {}
    lx = c["margin_mm"] + (c["width_mm"] - 2 * c["margin_mm"]) * 0.66
    ly = band.get("top_mm", c["height_mm"] - 50.0) + 8.0
    p.text(lx * MM, ly * MM, 6.0, "Legend", (0.06, 0.08, 0.09), bold=True)
    yy = ly + 4.6
    for item in layout["legend"]:
        p.rect(lx * MM, (yy - 2.0) * MM, 5.5 * MM, 3.6 * MM,
               _hex_rgb(item["fill"]), _hex_rgb(item["stroke"]), 0.6)
        p.text((lx + 7.5) * MM, yy * MM, 5.0,
               item["label"].replace("_", " "), (0.11, 0.13, 0.15))
        yy += 6.0
    note = band.get("scale_note") or ""
    if note:
        p.text(lx * MM, (yy + 1.0) * MM, 5.0, note, (0.29, 0.33, 0.38))
    size = p.save(pdf_path, str(layout.get("case_id") or "figure"))
    return {"pdf": True, "png": False, "pdf_bytes": size}


def _svg_to_png(svg_path: Path, png_path: Path, width_px: int) -> bool:
    """Optional SVG-native raster path when a converter is installed."""
    try:
        import cairosvg
        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path),
                         output_width=width_px)
        return png_path.exists()
    except Exception:
        return False


def _pil_font_path():
    """Locate a CJK-capable TTF/TTC for Pillow, if the host has one."""
    for cand in ("msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc", "Deng.ttf",
                 "PingFang.ttc", "Hiragino Sans GB.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                 "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            from PIL import ImageFont
            ImageFont.truetype(cand, 10)
            return cand
        except Exception:
            continue
    return None


def render_pil(layout: dict, png_path: Path, dpi: int = 150) -> bool:
    """Raster preview drawn straight from layout.json with Pillow.

    Used when neither matplotlib nor cairosvg is installed, so a genuine PNG
    preview exists on any host that has Pillow. It draws the same panel boxes,
    wrapped point lines, data bars and legend that the SVG/PDF contain.
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return False
    c = layout["canvas"]
    scale = dpi / 25.4                      # px per mm
    W = int(round(c["width_mm"] * scale))
    H = int(round(c["height_mm"] * scale))
    img = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(img)
    fp = _pil_font_path()

    def font(pt, bold=False):
        px = max(6, int(round(pt * 0.3528 * scale * 1.0)))
        if fp:
            try:
                return ImageFont.truetype(fp, px)
            except Exception:
                pass
        try:
            return ImageFont.load_default()
        except Exception:
            return None

    def P(v):
        return v * scale

    for p in layout.get("panels", []):
        dr.rounded_rectangle([P(p["x"]), P(p["y"]), P(p["x"] + p["w"]),
                              P(p["y"] + p["h"])], radius=P(1.0),
                             fill=p["fill"], outline=p["stroke"], width=1)

    for e in layout.get("edges", []):
        dr.line([P(e["x1"]), P(e["y1"]), P(e["x2"]), P(e["y2"])],
                fill="#5A6672", width=1)

    for n in layout.get("nodes", []):
        nt = n["type"]
        if nt == "panel":
            continue
        if nt == "header":
            dr.rounded_rectangle([P(n["x"]), P(n["y"]), P(n["x"] + n["w"]),
                                  P(n["y"] + n["h"])], radius=P(0.8),
                                 fill=n.get("fill") or "#2F5D8A",
                                 outline=n.get("stroke") or "#2F5D8A", width=1)
            dr.text((P(n["x"] + 3.0), P(n["y"] + n["h"] / 2.0)),
                    str(n.get("label") or ""), font=font(8.4, True),
                    fill="white", anchor="lm")
        elif nt == "point":
            dr.rounded_rectangle([P(n["x"]), P(n["y"]), P(n["x"] + n["w"]),
                                  P(n["y"] + n["h"])], radius=P(0.6),
                                 fill=n.get("fill") or "#FFFFFF",
                                 outline=n.get("stroke") or "#B8C2CC", width=1)
            lines = n.get("lines") or [n.get("label") or ""]
            lh = P(6.2 * 0.3528 * 1.28)
            total = len(lines) * lh
            y0 = P(n["y"]) + (P(n["h"]) - total) / 2.0 + lh * 0.5
            for i, ln in enumerate(lines):
                dr.text((P(n["x"] + 1.5), y0 + i * lh), str(ln),
                        font=font(6.2), fill="#1B2126", anchor="lm")
        elif nt == "datum":
            dr.rectangle([P(n["x"]), P(n["y"]), P(n["x"] + n["w"]),
                          P(n["y"] + n["h"])],
                         fill=n.get("fill") or "#E8D5B7",
                         outline=n.get("stroke") or "#B4741C", width=1)
            val = n.get("value")
            unit = n.get("unit") or ""
            valtxt = fmt_unit(val, unit) if isinstance(val, (int, float)) else str(val or "")
            dr.text((P(n["x"] + n["w"] + 2.0), P(n["y"] + n["h"] / 2.0)),
                    "%s  %s" % (n.get("label") or "", valtxt),
                    font=font(5.6), fill="#17324D", anchor="lm")

    if layout.get("title"):
        dr.text((P(c["margin_mm"]), P(c["margin_mm"] + 8.0)), str(layout["title"]),
                font=font(12.5, True), fill="#10161B", anchor="lm")

    band = layout.get("data_band") or {}
    lx = c["margin_mm"] + (c["width_mm"] - 2 * c["margin_mm"]) * 0.66
    ly = band.get("top_mm", c["height_mm"] - 50.0) + 8.0
    dr.text((P(lx), P(ly)), "Legend", font=font(6.4, True), fill="#10161B", anchor="lm")
    yy = ly + 4.6
    for item in layout.get("legend", []):
        dr.rectangle([P(lx), P(yy - 2.0), P(lx + 5.5), P(yy + 1.6)],
                     fill=item["fill"], outline=item["stroke"], width=1)
        dr.text((P(lx + 7.5), P(yy)), str(item["label"]).replace("_", " "),
                font=font(5.6), fill="#1B2126", anchor="lm")
        yy += 6.0
    note = band.get("scale_note") or ""
    if note:
        dr.text((P(lx), P(yy + 1.0)), str(note), font=font(5.2), fill="#4A5560", anchor="lm")

    img.save(str(png_path), format="PNG", optimize=False)
    return png_path.exists()


def export(layout: dict, svg_path: Path, out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    exp_cfg = layout.get("_export") or {}
    dpi = int(exp_cfg.get("png_dpi") or 300)
    pdf_path = out_dir / "figure.pdf"
    png_path = out_dir / "figure.png"

    backend = "none"
    result = {"pdf": False, "png": False}
    if _mpl_available():
        try:
            result = render_mpl(layout, pdf_path, png_path, dpi)
            backend = "matplotlib"
        except Exception as exc:
            result = {"pdf": False, "png": False, "error": str(exc)[:300]}
    if not result.get("pdf"):
        try:
            result = render_stdlib(layout, pdf_path)
            backend = "stdlib"
        except Exception as exc:
            return {"schema": "diagram-export/v1", "backend": "none",
                    "pdf": None, "png": None,
                    "error": "pdf_export_failed: %s" % str(exc)[:300]}
    if not result.get("png"):
        # Rasterise from the layout itself when no vector rasteriser exists.
        if render_pil(layout, png_path, dpi=min(150, max(96, dpi // 2))):
            result["png"] = True
            backend += "+pillow"
    if not result.get("png"):
        # Last resort: rasterise the SVG if a converter exists.
        c = layout["canvas"]
        px = int(round(c["width_mm"] / 25.4 * dpi))
        if _svg_to_png(svg_path, png_path, px):
            result["png"] = True
            backend += "+cairosvg"

    def hash_of(p: Path) -> str | None:
        return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None

    # Read the PNG back so the report states the size it actually has.
    px_w = px_h = None
    eff_dpi = None
    if png_path.exists():
        try:
            from PIL import Image
            with Image.open(png_path) as im:
                px_w, px_h = im.size
            eff_dpi = int(round(px_w / (layout["canvas"]["width_mm"] / 25.4)))
        except Exception:
            pass
        if px_w is None:
            try:                      # PNG IHDR: width/height at bytes 16..23
                head = png_path.read_bytes()[:24]
                if head[12:16] == b"IHDR":
                    px_w = int.from_bytes(head[16:20], "big")
                    px_h = int.from_bytes(head[20:24], "big")
                    eff_dpi = int(round(px_w / (layout["canvas"]["width_mm"] / 25.4)))
            except Exception:
                pass

    report = {
        "schema": "diagram-export/v1",
        "backend": backend,
        "pdf": {
            "path": "figure.pdf" if pdf_path.exists() else None,
            "bytes": pdf_path.stat().st_size if pdf_path.exists() else None,
            "sha256": hash_of(pdf_path),
            "vector": True,
            "text_selectable": backend != "none",
            "font_embedded": backend == "matplotlib",
            "page_size_mm": [layout["canvas"]["width_mm"],
                             layout["canvas"]["height_mm"]],
        },
        "png": {
            "path": "figure.png" if png_path.exists() else None,
            "bytes": png_path.stat().st_size if png_path.exists() else None,
            "sha256": hash_of(png_path),
            "requested_dpi": dpi,
            "dpi": eff_dpi or dpi,
            "width": px_w,
            "height": px_h,
            "pixel_width": px_w,
        },
        "notes": [],
    }
    if backend == "stdlib":
        report["notes"].append(
            "matplotlib unavailable: PDF uses standard-14 Helvetica, font not embedded.")
    if not png_path.exists():
        report["notes"].append(
            "PNG skipped: no raster backend available (install matplotlib or cairosvg).")
    dump_json(out_dir / "export_report.json", report)
    return report


if __name__ == "__main__":
    import argparse

    from extract import extract
    from ingest import normalise
    from layout import build
    from svg import render as render_svg

    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    c = normalise(Path(a.input), Path(a.work))
    led = extract(c, Path(a.work))
    lay = build(c, led, Path(a.work))
    lay["_export"] = c.get("export") or {}
    out = Path(a.out)
    svg_info = render_svg(lay, out / "figure.svg")
    rep = export(lay, out / "figure.svg", out)
    print('{"stage": "export", "backend": "%s", "pdf": %s, "png": %s}'
          % (rep["backend"], bool(rep["pdf"]["path"]), bool(rep["png"]["path"])))
