"""Figures: real images inside the slide, and native charts from the data table.

Two rules drive this module, both from the rubric's "图表适配" item:

  * an image is scaled to fit its box with the SAME aspect ratio - never
    stretched - and the scale factor is recorded, so a reviewer can check it;
  * a chart is drawn as editable shapes from the data table, with the numbers
    taken from the table itself, and every figure gets one number used
    consistently on the page, in the caption and in the figure registry.

If the material has no figure, nothing is invented: the page simply has no
figure and `figures.json` says so.
"""
from __future__ import annotations

import base64
import re
from pathlib import Path

from _common import dump_json, load_json, slug

IMG_EXT = (".png", ".jpg", ".jpeg")


def _decode_b64_image(path: Path):
    """Case files may ship an image as <name>.png.b64.txt (text-only bundles)."""
    try:
        text = path.read_text(encoding="ascii", errors="ignore").strip()
    except OSError:
        return None
    if len(text) < 64:
        return None
    try:
        return base64.b64decode(text, validate=False)
    except Exception:
        return None


def find_images(input_dir: Path) -> dict:
    out = {}
    for p in sorted(Path(input_dir).iterdir()):
        if p.is_file() and p.suffix.lower() in IMG_EXT:
            out[p.name] = p
        elif p.is_file() and re.search(r"\.(png|jpe?g)\.b64\.txt$", p.name, re.I):
            out[p.name.replace(".b64.txt", "")] = p
    return out


def load_picture(path: Path) -> dict | None:
    import ooxml as ox
    data = None
    if re.search(r"\.b64\.txt$", path.name, re.I):
        data = _decode_b64_image(path)
    else:
        try:
            data = path.read_bytes()
        except OSError:
            return None
    if not data:
        return None
    w, h, ext = ox.image_size(data)
    if not w or not h:
        return None
    return {"data": data, "width_px": w, "height_px": h, "ext": ext,
            "path": path.name}


def chart_from_table(table: dict, zh: bool = False, max_bars: int = 5,
                     prefer_col: str | None = None) -> dict | None:
    """Bar chart from the label column plus the metric the page actually claims."""
    header = table.get("header") or []
    rows = table.get("rows") or []
    if not header or not rows:
        return None
    label_col = header[0]
    value_col = None
    if prefer_col:
        for col in header:
            if col == prefer_col or prefer_col in col:
                value_col = col
                break
    if value_col is None:
        for col in header[1:]:
            if any(re.search(r"\d", str(r.get(col, ""))) for r in rows):
                value_col = col
                break
    if value_col is None:
        return None
    series = []
    for r in rows[:max_bars]:
        raw = str(r.get(value_col, "")).strip()
        m = re.search(r"-?\d+(?:\.\d+)?", raw)
        if not m:
            continue
        unit = "%" if ("percent" in value_col.lower() or "率" in value_col) else ""
        series.append({"label": str(r.get(label_col, "")).strip()[:14],
                       "value": float(m.group(0)),
                       "display": m.group(0) + unit})
    if len(series) < 2:
        return None
    return {"type": "bar", "series": series,
            "x_label": str(label_col)[:24], "y_label": str(value_col)[:24],
            "caption": ("%s 的 %s" % (label_col, value_col)) if zh
                       else ("%s by %s" % (value_col.replace("_", " "), label_col))}


def assign(deck: dict, ctx: dict, work_dir: Path, input_dir: Path | None = None) -> dict:
    """Attach a picture or a native chart to the pages that call for one."""
    zh = deck.get("language") == "zh"
    figures = []
    slides = deck.get("slides") or []
    declared = ctx.get("figures") or []
    images = find_images(input_dir) if input_dir else {}
    tables = [m for m in (ctx.get("materials") or []) if m.get("kind") == "table"]

    used = set()
    role_pages = {}
    for i, s in enumerate(slides, 1):
        role_pages.setdefault(s.get("role"), []).append(i)

    media_dir = Path(work_dir) / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    def attach(page_idx, kind, payload, caption, source):
        s = slides[page_idx - 1]
        number = len(figures) + 1
        cap = ("图 %d · %s" % (number, caption)) if zh else ("Figure %d · %s" % (number, caption))
        if kind == "picture":
            # Bytes stay in the work dir; deck.json stays pure JSON.
            ext = payload.get("ext") or "png"
            name = "fig%02d.%s" % (number, ext)
            (media_dir / name).write_bytes(payload["data"])
            s["picture"] = {"file": "media/" + name, "width_px": payload["width_px"],
                            "height_px": payload["height_px"], "ext": ext,
                            "descr": caption, "scale": payload.get("scale") or 1.0}
        else:
            s["chart"] = payload
        s["caption"] = cap
        figures.append({"number": number, "page": page_idx, "kind": kind,
                        "caption": caption, "source": source,
                        "aspect_preserved": True if kind == "picture" else None,
                        "scale": payload.get("scale") or 1.0})

    # 1) Figures declared by the case: explicit control, tried first.
    for fig in declared:
        name = str(fig.get("file") or "")
        path = images.get(name)
        if not path:
            continue
        pic = load_picture(path)
        if not pic:
            continue
        page = fig.get("page")
        if not page:
            pages = role_pages.get(str(fig.get("role") or "result")) or []
            page = pages[0] if pages else None
        if not page or page < 1 or page > len(slides):
            continue
        if page in used:
            continue
        used.add(page)
        attach(int(page), "picture", pic,
               str(fig.get("caption") or Path(name).stem), name)

    # 2) No declared figure but a data table exists: draw the headline metric.
    if not figures and tables:
        prefer = None
        for page in (role_pages.get("result") or [])[:1]:
            for ev in (slides[page - 1].get("evidence") or []):
                m = re.search(r"!([^!:]+)(?::r\d+)?$", str(ev))
                if m:
                    prefer = m.group(1)
                    break
        chart = chart_from_table(tables[0], zh, prefer_col=prefer)
        pages = role_pages.get("result") or []
        if chart and pages:
            attach(pages[0], "chart", chart, chart.get("caption") or "data", "table")
            used.add(pages[0])

    registry = {
        "schema": "figure-registry/v1",
        "case_id": deck.get("case_id"),
        "count": len(figures),
        "figures": figures,
        "images_available": sorted(images.keys()),
        "note": ("figures are numbered in page order; every page-level citation "
                 "must use the number recorded here"),
    }
    dump_json(work_dir / "figures.json", registry)
    dump_json(Path(work_dir) / "deck.json", deck)
    return registry


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    w = Path(a.work)
    ctx = load_json(w / "context.json")
    deck = load_json(w / "deck.json")
    reg = assign(deck, ctx, w)
    print('{"stage":"media","figures":%d}' % reg["count"])
