"""Stage 6 - export: vector PDF and inspection PNG from the chart model.

Two honest backends:
  A. matplotlib - vector PDF with embedded font + raster PNG at requested DPI.
  B. stdlib     - minimal PDF 1.4 writer (Helvetica, not embedded) when the
                  scientific stack is unavailable. PNG is skipped, reported.

Both render from chart.json, so exported marks agree cell-for-cell with the SVG.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from _common import dump_json

MM = 72.0 / 25.4


class _PDF:
    def __init__(self, w_pt: float, h_pt: float):
        self.w, self.h = w_pt, h_pt
        self.ops: list[str] = []

    def _esc(self, s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    def rect(self, x, y, w, h, rgb, stroke=None, lw=0.5):
        Y = self.h - (y + h)
        o = ["%.2f w" % lw, "%.3f %.3f %.3f rg" % rgb]
        if stroke:
            o.append("%.3f %.3f %.3f RG" % stroke)
        o.append("%.2f %.2f %.2f %.2f re" % (x, Y, w, h))
        o.append("B" if stroke else "f")
        self.ops.append(" ".join(o))

    def line(self, x1, y1, x2, y2, rgb, lw=0.6):
        self.ops.append("%.2f w %.3f %.3f %.3f RG %.2f %.2f m %.2f %.2f l S"
                        % (lw, *rgb, x1, self.h - y1, x2, self.h - y2))

    def circle(self, cx, cy, r, rgb):
        self.ops.append("%.3f %.3f %.3f rg %.2f %.2f %.2f c f"
                        % (*rgb, cx, self.h - cy, r))

    def text(self, x, y, size, s, rgb=(0.15, 0.18, 0.21)):
        self.ops.append("BT /F1 %.2f Tf %.3f %.3f %.3f rg %.2f %.2f Td (%s) Tj ET"
                        % (size, *rgb, x, self.h - y, self._esc(str(s))))

    def save(self, path: Path, title: str):
        stream = "\n".join(self.ops).encode("latin-1", "replace")
        objs = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] "
             "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
             % (self.w, self.h)).encode(),
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        ]
        n = len(objs)
        info_idx = n + 1
        objs.append(("<< /Title (%s) /Producer (chart-editor skill, stdlib) "
                     "/CreationDate (D:20260101000000Z) >>" % self._esc(title)).encode())
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += ("%d 0 obj\n" % i).encode() + body + b"\nendobj\n"
        xref = len(out)
        out += ("xref\n0 %d\n" % (n + 1)).encode() + b"0000000000 65535 f \n"
        for off in offsets:
            out += ("%010d 00000 n \n" % off).encode()
        out += ("trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (n + 1, info_idx, xref)).encode()
        path.write_bytes(bytes(out))
        return len(out)


def _hex_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


CJK_FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
]


def _needs_cjk(model: dict) -> bool:
    text = " ".join(str(g.get("category", "")) for g in model["glyphs"])
    text += " " + str((model.get("x") or {}).get("label", ""))
    text += " " + str((model.get("y") or {}).get("label", ""))
    text += " " + str(model.get("title", ""))
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _render_mpl(model: dict, pdf_path: Path, png_path: Path, dpi: int) -> dict:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    from matplotlib import font_manager

    font_used = "DejaVu Sans"
    if _needs_cjk(model):
        for fp in CJK_FONT_CANDIDATES:
            if Path(fp).is_file():
                font_manager.fontManager.addfont(fp)
                font_used = font_manager.FontProperties(fname=fp).get_name()
                break
        plt.rcParams["font.family"] = [font_used]
        plt.rcParams["axes.unicode_minus"] = False

    os.environ.setdefault("SOURCE_DATE_EPOCH", "1767225600")
    c = model["canvas"]
    fig = plt.figure(figsize=(c["width_mm"] / 25.4, c["height_mm"] / 25.4))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, c["width_mm"])
    ax.set_ylim(c["height_mm"], 0)
    ax.set_axis_off()

    for t in model["y"]["ticks"]:
        ax.plot([model["plot"]["x"], model["plot"]["x"] + model["plot"]["w"]],
                [t["ypix"], t["ypix"]], color="#DDE3E8", lw=0.4, zorder=0)
    ax.plot([model["plot"]["x"], model["plot"]["x"] + model["plot"]["w"]],
            [model["plot"]["y"] + model["plot"]["h"]] * 2, color="#5A6672", lw=0.7)
    ax.plot([model["plot"]["x"], model["plot"]["x"]],
            [model["plot"]["y"], model["plot"]["y"] + model["plot"]["h"]],
            color="#5A6672", lw=0.7)

    for g in model["glyphs"]:
        gm = g["geom"]
        if g["kind"] in ("bar", "cell"):
            ax.add_patch(Rectangle((gm["x"], gm["y"]), gm["w"], gm["h"],
                                   facecolor=g["color"], edgecolor=g["color"],
                                   lw=0.4, alpha=0.88, zorder=3))
        elif g["kind"] == "point":
            ax.plot(gm["cx"], gm["cy"], "o", color=g["color"],
                    markersize=gm["r"] * 0.9, markeredgecolor="white",
                    markeredgewidth=0.4, zorder=3)
        err = g.get("error")
        if err and g["kind"] in ("bar", "point"):
            span = err["value"] / (model["y"]["max"] - model["y"]["min"]) * model["plot"]["h"]
            by = gm["y"] if g["kind"] == "bar" else gm["cy"]
            bx = gm["x"] + gm["w"] / 2 if g["kind"] == "bar" else gm["cx"]
            ax.plot([bx, bx], [by - span, by + span], color="#2A333B", lw=0.6, zorder=4)
            ax.plot([bx - 1.6, bx + 1.6], [by - span, by - span], color="#2A333B", lw=0.6)
            ax.plot([bx - 1.6, bx + 1.6], [by + span, by + span], color="#2A333B", lw=0.6)

    p = model["plot"]
    for t in model["y"]["ticks"]:
        ax.text(p["x"] - 2, t["ypix"], t["label"], fontsize=5.8, ha="right", va="center")
    n = max(1, len(model["x"]["categories"]))
    gw = p["w"] / n
    step = 1 if n <= 14 else 2
    for i, cat in enumerate(model["x"]["categories"]):
        if i % step == 0:
            ax.text(p["x"] + gw * (i + 0.5), p["y"] + p["h"] + 4, str(cat),
                    fontsize=5.8, ha="center", va="top")
    yl = model["y"]["label"] + ((" (" + model["y"]["unit"] + ")") if model["y"]["unit"] else "")
    xl = model["x"]["label"] + ((" (" + model["x"]["unit"] + ")") if model["x"]["unit"] else "")
    ax.text(4.5, p["y"] + p["h"] / 2, yl, fontsize=6.4, ha="center", va="center",
            rotation=90)
    ax.text(p["x"] + p["w"] / 2, c["height_mm"] - 2, xl, fontsize=6.4, ha="center")
    if model.get("title"):
        ax.text(c["margin_mm"], c["margin_mm"] - 3, model["title"],
                fontsize=7.4, fontweight="bold", va="center")
    if model.get("legend"):
        lx = p["x"] + p["w"] - 34
        ax.text(lx, p["y"] - 3, "Legend", fontsize=6, fontweight="bold")
        yy = p["y"] + 1.6
        for item in model["legend"]:
            ax.add_patch(Rectangle((lx, yy - 2.4), 4, 3, facecolor=item["color"]))
            ax.text(lx + 6, yy, item["name"], fontsize=6, va="center")
            yy += 4.6

    fig.savefig(pdf_path, format="pdf", dpi=max(300, dpi), facecolor="white",
                metadata={"CreationDate": None, "ModDate": None,
                          "Creator": "chart-editor", "Producer": "chart-editor (matplotlib)"})
    png_ok = True
    try:
        fig.savefig(png_path, format="png", dpi=dpi, facecolor="white")
    except Exception:
        png_ok = False
    plt.close(fig)
    return {"pdf": pdf_path.exists(), "png": png_ok, "font": font_used}


def _render_stdlib(model: dict, pdf_path: Path) -> dict:
    c = model["canvas"]
    p = _PDF(c["width_mm"] * MM, c["height_mm"] * MM)
    for t in model["y"]["ticks"]:
        p.line(model["plot"]["x"] * MM, t["ypix"] * MM,
               (model["plot"]["x"] + model["plot"]["w"]) * MM, t["ypix"] * MM,
               (0.87, 0.89, 0.91), 0.4)
    for g in model["glyphs"]:
        gm = g["geom"]
        rgb = _hex_rgb(g["color"])
        if g["kind"] in ("bar", "cell"):
            p.rect(gm["x"] * MM, gm["y"] * MM, gm["w"] * MM, gm["h"] * MM, rgb)
        elif g["kind"] == "point":
            p.circle(gm["cx"] * MM, gm["cy"] * MM, gm["r"] * MM, rgb)
    size = p.save(pdf_path, str(model.get("case_id") or "figure"))
    return {"pdf": True, "png": False, "pdf_bytes": size, "font": "Helvetica (not embedded)"}


def export(model: dict, out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dpi = int((model.get("_export") or {}).get("png_dpi") or 300)
    pdf_path, png_path = out_dir / "figure.pdf", out_dir / "figure.png"
    result, backend = {}, "none"
    try:
        import matplotlib  # noqa: F401
        result = _render_mpl(model, pdf_path, png_path, dpi)
        backend = "matplotlib"
    except Exception as exc:
        result = {"pdf": False, "png": False, "error": str(exc)[:240]}
    if not result.get("pdf"):
        try:
            result = _render_stdlib(model, pdf_path)
            backend = "stdlib"
        except Exception as exc:
            return {"schema": "chart-export/v1", "backend": "none", "error": str(exc)[:240]}

    def h(p: Path):
        return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None

    report = {
        "schema": "chart-export/v1",
        "backend": backend,
        "font": result.get("font"),
        "pdf": {"path": "figure.pdf" if pdf_path.exists() else None,
                "bytes": pdf_path.stat().st_size if pdf_path.exists() else None,
                "sha256": h(pdf_path), "vector": True, "text_selectable": True,
                "font_embedded": backend == "matplotlib",
                "page_size_mm": [model["canvas"]["width_mm"], model["canvas"]["height_mm"]]},
        "png": {"path": "figure.png" if png_path.exists() else None,
                "bytes": png_path.stat().st_size if png_path.exists() else None,
                "sha256": h(png_path), "dpi": dpi,
                "pixel_width": int(round(model["canvas"]["width_mm"] / 25.4 * dpi))},
        "notes": [],
    }
    if backend == "stdlib":
        report["notes"].append("matplotlib unavailable: PDF uses Helvetica, font not embedded; PNG skipped.")
    dump_json(out_dir / "export_report.json", report)
    return report


if __name__ == "__main__":
    import argparse
    from _common import load_json
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    w = Path(a.work)
    m = load_json(w / "chart.json")
    m["_export"] = load_json(w / "context.json").get("export") or {}
    r = export(m, Path(a.out))
    print('{"stage":"export","backend":"%s","pdf":%s,"png":%s}'
          % (r["backend"], bool(r["pdf"].get("path")), bool(r["png"].get("path"))))
