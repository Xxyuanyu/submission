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

from _common import dump_json, esc, r2, write_text

MM = 72.0 / 25.4  # points per millimetre
TYPE_FILL = {
    "component": (0.890, 0.949, 0.992), "vessel": (0.878, 0.969, 0.980),
    "pump": (0.863, 0.914, 0.969), "valve": (0.925, 0.937, 0.945),
    "heater": (1.000, 0.953, 0.878), "cooler": (0.878, 0.969, 0.980),
    "separator": (0.953, 0.902, 0.965), "detector": (0.988, 0.894, 0.925),
    "material": (0.945, 0.973, 0.902), "product": (0.910, 0.965, 0.918),
    "waste": (0.961, 0.961, 0.961), "energy": (1.000, 0.973, 0.878),
    "signal": (0.929, 0.906, 0.965), "step": (0.906, 0.937, 0.984),
    "stage": (0.980, 0.980, 0.980), "entity": (0.949, 0.957, 0.969),
}
TYPE_STROKE = {
    "component": (0.086, 0.396, 0.753), "vessel": (0.000, 0.522, 0.561),
    "pump": (0.051, 0.278, 0.631), "valve": (0.329, 0.431, 0.478),
    "heater": (0.937, 0.404, 0.000), "cooler": (0.000, 0.522, 0.561),
    "separator": (0.416, 0.106, 0.600), "detector": (0.678, 0.082, 0.341),
    "material": (0.333, 0.545, 0.184), "product": (0.180, 0.490, 0.310),
    "waste": (0.380, 0.380, 0.380), "energy": (0.976, 0.647, 0.145),
    "signal": (0.369, 0.208, 0.694), "step": (0.114, 0.373, 0.659),
    "stage": (0.620, 0.620, 0.620), "entity": (0.353, 0.400, 0.447),
}
EFFECT_RGB = {
    "material_flow": (0.086, 0.396, 0.753), "connection": (0.329, 0.431, 0.478),
    "energy": (0.937, 0.404, 0.000), "signal": (0.416, 0.106, 0.600),
    "sequence": (0.114, 0.373, 0.659), "dependency": (0.369, 0.208, 0.694),
    "containment": (0.482, 0.541, 0.592), "recycling": (0.000, 0.522, 0.561),
    "stop": (0.702, 0.149, 0.118),
}
GLYPH_RGB = EFFECT_RGB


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
        objs.append(("<< /Title (%s) /Producer (apparatus-route skill, stdlib backend) "
                     "/Creator (apparatus-route) /CreationDate (D:20260101000000Z) >>"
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


def render_mpl(layout: dict, pdf_path: Path, png_path: Path, dpi: int) -> dict:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle
    from matplotlib import font_manager

    cjk_font = _pick_cjk_font(layout)
    if cjk_font:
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

    def col(t, fallback):
        return t if t else fallback

    # compartment bands (drawn first, behind everything)
    for b in layout.get("bands", []):
        rgb = tuple(int(b["fill"].lstrip("#")[i:i + 2], 16) / 255.0
                    for i in (0, 2, 4))
        ax.add_patch(Rectangle((c["margin_mm"], b["y"]),
                               c["width_mm"] - 2 * c["margin_mm"], b["h"],
                               facecolor=rgb, edgecolor="#E3E7EC", lw=0.4,
                               zorder=0))
        ax.text(c["margin_mm"] + 1.2, b["y"] + 3.0, b["label"],
                fontsize=4.8, color="#6B7480", va="top", zorder=1)

    for e in layout["edges"]:
        rgb = EFFECT_RGB.get(e["effect"], EFFECT_RGB["connection"])
        dash = (0, (2, 1.5)) if e["glyph"] == "dashed" else None
        if e["kind"] == "feedback":
            gx = e["gx"]
            ax.plot([e["x1"], gx, gx, e["x2"]],
                    [e["y1"], e["y1"], e["y2"], e["y2"]],
                    color=rgb, lw=0.68, ls=(0, (2, 1.2)), zorder=1)
        elif e["kind"] == "sibling":
            ax.plot([e["x1"], e["x2"]], [e["y1"], e["y2"]], color=rgb,
                    lw=0.72, ls=dash, solid_capstyle="butt", zorder=1)
        else:
            arrow = FancyArrowPatch(
                (e["x1"], e["y1"]), (e["x2"], e["y2"]),
                connectionstyle="arc3,rad=0.0", arrowstyle="-",
                color=rgb, lw=0.72, linestyle=dash or "solid",
                shrinkA=0, shrinkB=0, zorder=1)
            ax.add_patch(arrow)
        if e["glyph"] in ("arrow", "loop", "dashed"):
            ax.annotate("", xy=(e["x2"], e["y2"]),
                        xytext=(e["x2"] - 0.6, e["y2"]),
                        arrowprops=dict(arrowstyle="-|>", color=rgb,
                                        lw=0.72, mutation_scale=6), zorder=2)
        elif e["glyph"] == "diamond":
            ax.plot(e["x2"], e["y2"], marker="D", color=rgb,
                    markersize=3.2, zorder=2)
        elif e["glyph"] == "tee":
            dx, dy = e["x2"] - e["x1"], e["y2"] - e["y1"]
            ln = max(1e-6, (dx * dx + dy * dy) ** 0.5)
            px, py = -dy / ln * 1.0, dx / ln * 1.0
            ax.plot([e["x2"] - px, e["x2"] + px], [e["y2"] - py, e["y2"] + py],
                    color=rgb, lw=0.9, zorder=2)
        elif e["glyph"] == "line":
            ax.plot(e["x2"], e["y2"], marker="o", color=rgb,
                    markersize=2.4, zorder=2)
        elabel = e["predicate"].replace("_", " ")
        ax.text(e["label_x"], e["label_y"], elabel,
                fontsize=5.0, color="#3A444C", ha="center", va="center", zorder=3)

    for n in layout["nodes"]:
        fill = col(TYPE_FILL.get(n["type"]), TYPE_FILL["entity"])
        stroke = col(TYPE_STROKE.get(n["type"]), TYPE_STROKE["entity"])
        ax.add_patch(FancyBboxPatch(
            (n["x"], n["y"]), n["w"], n["h"],
            boxstyle="round,pad=0,rounding_size=0.8",
            linewidth=0.68, edgecolor=stroke, facecolor=fill, zorder=4))
        ax.text(n["x"] + n["w"] / 2.0, n["y"] + n["h"] / 2.0, n["label"],
                fontsize=5.6, color="#1B2126", ha="center", va="center",
                wrap=True, zorder=5,
                fontstyle="italic" if n.get("italic") else "normal")

    # Legend from the same layout data so图例 and图 never disagree.
    nodes = layout["nodes"]
    right_edge = max((n["x"] + n["w"] for n in nodes), default=0.0)
    bottom = max((n["y"] + n["h"] for n in nodes), default=0.0)
    if right_edge + 42.0 <= c["width_mm"] - c["margin_mm"]:
        lx, ly = right_edge + 8.0, c["margin_mm"] + 4.0
    else:
        lx, ly = c["margin_mm"] + 1.0, bottom + 8.0
    ax.text(lx, ly, "Legend", fontsize=5.8, fontweight="bold", color="#10161B")
    yy = ly + 3.4
    for item in layout["legend"]:
        if item["kind"] == "relation":
            rgb = EFFECT_RGB.get(item.get("effect"), EFFECT_RGB["connection"])
            ax.plot([lx, lx + 6], [yy, yy], color=rgb, lw=0.7)
            if item["glyph"] in ("arrow", "loop", "dashed"):
                ax.annotate("", xy=(lx + 6, yy), xytext=(lx + 5.2, yy),
                            arrowprops=dict(arrowstyle="-|>", color=rgb,
                                            lw=0.7, mutation_scale=5))
            ax.text(lx + 8, yy, item["label"].replace("_", " "), fontsize=5.0,
                    color="#1B2126", va="center")
        else:
            ax.add_patch(Rectangle((lx, yy - 1.0), 4.4, 2.6,
                                   facecolor=TYPE_FILL.get(item["label"],
                                                           TYPE_FILL["entity"]),
                                   edgecolor=TYPE_STROKE.get(item["label"],
                                                             TYPE_STROKE["entity"]),
                                   lw=0.6))
            ax.text(lx + 6.4, yy, item["label"], fontsize=5.0, color="#1B2126",
                    va="center")
        yy += 4.6

    fig.savefig(pdf_path, format="pdf", dpi=max(300, dpi),
                facecolor="white", metadata={"CreationDate": None,
                                             "ModDate": None,
                                             "Creator": "apparatus-route",
                                             "Producer": "apparatus-route (matplotlib)"})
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
    for e in layout["edges"]:
        rgb = EFFECT_RGB.get(e["effect"], EFFECT_RGB["connection"])
        if e["kind"] == "sibling":
            p.line(e["x1"] * MM, e["y1"] * MM, e["x2"] * MM, e["y2"] * MM, rgb, 0.72)
        else:
            mx = (e["x1"] + e["x2"]) / 2.0
            p.curve(e["x1"] * MM, e["y1"] * MM, mx * MM, e["y1"] * MM,
                    mx * MM, e["y2"] * MM, e["x2"] * MM, e["y2"] * MM, rgb, 0.72)
        if e["glyph"] in ("arrow", "loop", "dashed"):
            import math
            ang = math.degrees(math.atan2(e["y2"] - e["y1"], e["x2"] - e["x1"]))
            p.triangle(e["x2"] * MM, e["y2"] * MM, 5.2, ang, rgb)
        p.text(e["label_x"] * MM, e["label_y"] * MM + 2.0, 5.0,
               e["predicate"].replace("_", " "), (0.23, 0.27, 0.30))

    for n in layout["nodes"]:
        p.rect(n["x"] * MM, n["y"] * MM, n["w"] * MM, n["h"] * MM,
               TYPE_FILL.get(n["type"], TYPE_FILL["entity"]),
               TYPE_STROKE.get(n["type"], TYPE_STROKE["entity"]), 0.68, rx=0.8)
        from _common import text_width_pt
        lines = n.get("lines") or [n["label"]]
        lh = 8.0 * 0.3528 * 1.32 * MM
        total = len(lines) * lh
        y0 = (n["y"] + n["h"] / 2.0) * MM - total / 2.0 + lh * 0.78
        for i, ln in enumerate(lines):
            wpt = text_width_pt(ln, 5.6)
            p.text((n["x"] + n["w"] / 2.0) * MM - wpt / 2.0,
                   y0 + i * lh, 5.6, ln)

    nodes = layout["nodes"]
    right_edge = max((n["x"] + n["w"] for n in nodes), default=0.0)
    bottom = max((n["y"] + n["h"] for n in nodes), default=0.0)
    if right_edge + 42.0 <= c["width_mm"] - c["margin_mm"]:
        lx, ly = right_edge + 8.0, c["margin_mm"] + 4.0
    else:
        lx, ly = c["margin_mm"] + 1.0, bottom + 8.0
    p.text(lx * MM, ly * MM, 5.8, "Legend", (0.06, 0.08, 0.09), bold=True)
    yy = ly + 3.4
    for item in layout["legend"]:
        if item["kind"] == "relation":
            rgb = EFFECT_RGB.get(item.get("effect"), EFFECT_RGB["connection"])
            p.line(lx * MM, yy * MM, (lx + 6) * MM, yy * MM, rgb, 0.7)
            p.text((lx + 8) * MM, yy * MM + 1.6, 5.0,
                   item["label"].replace("_", " "), (0.11, 0.13, 0.15))
        else:
            p.rect(lx * MM, (yy - 1.0) * MM, 4.4 * MM, 2.6 * MM,
                   TYPE_FILL.get(item["label"], TYPE_FILL["entity"]),
                   TYPE_STROKE.get(item["label"], TYPE_STROKE["entity"]), 0.6)
            p.text((lx + 6.4) * MM, yy * MM + 1.6, 5.0, item["label"],
                   (0.11, 0.13, 0.15))
        yy += 4.6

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
            return {"schema": "apparatus-export/v1", "backend": "none",
                    "pdf": None, "png": None,
                    "error": "pdf_export_failed: %s" % str(exc)[:300]}
    if not result.get("png"):
        # Last resort: rasterise the SVG if a converter exists.
        c = layout["canvas"]
        px = int(round(c["width_mm"] / 25.4 * dpi))
        if _svg_to_png(svg_path, png_path, px):
            result["png"] = True
            backend += "+cairosvg"

    def hash_of(p: Path) -> str | None:
        return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None

    report = {
        "schema": "apparatus-export/v1",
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
            "dpi": dpi,
            "pixel_width": int(round(layout["canvas"]["width_mm"] / 25.4 * dpi)),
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
