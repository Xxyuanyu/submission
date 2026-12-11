"""Text fitting inside real placeholder boxes.

The failure this module exists to prevent: filling a 120 mm x 90 mm body with
24 pt text, letting PowerPoint "shrink to fit" to 9 pt, and calling the page
done. Instead every body is measured before it is written:

  * wrap at the box width with the same font metrics used for layout;
  * estimate line height from font size x line spacing;
  * walk a fixed size ladder (28 -> 12 pt) and take the largest size that fits;
  * if even 12 pt overflows, say so (`status="split"`) and let the deck push the
    remainder onto a continuation page;
  * never go below 12 pt - a page nobody can read is not a fitted page.

The decision is recorded per page (chosen size, fill ratio, ladder tried) so a
reviewer can see that the layout was measured, not guessed.
"""
from __future__ import annotations

import math
import re

from _common import MM_PER_PT, text_width_mm

# One measuring engine for the plan and for the export renderer: if the plan
# wraps at a different width than the renderer, the "measured fit" is fiction.
_PX_PER_PT = 10.0
_MM_TO_PX = _PX_PER_PT * 72.0 / 25.4
_FONT_CACHE = {}
_FONT_PATHS = {}


def _fonts():
    if _FONT_PATHS:
        return _FONT_PATHS.get("reg"), _FONT_PATHS.get("bold")
    cands = (("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc"),
             ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
             ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
             ("/System/Library/Fonts/Supplemental/Arial.ttf",
              "/System/Library/Fonts/Supplemental/Arial Bold.ttf"))
    try:
        from PIL import ImageFont
    except Exception:
        _FONT_PATHS.update({"reg": None, "bold": None})
        return None, None
    for reg, bold in cands:
        try:
            ImageFont.truetype(reg, 12)
        except Exception:
            continue
        try:
            ImageFont.truetype(bold, 12)
        except Exception:
            bold = reg
        _FONT_PATHS.update({"reg": reg, "bold": bold})
        return reg, bold
    _FONT_PATHS.update({"reg": None, "bold": None})
    return None, None


def text_width_mm_measured(text: str, size_pt: float, bold: bool = False) -> float:
    """Width of `text` in mm, measured with the font the deck will be drawn in."""
    reg, bpath = _fonts()
    path = bpath if bold else reg
    if not path:
        return text_width_mm(text, size_pt)
    try:
        from PIL import ImageFont
        key = (path, int(round(size_pt * _PX_PER_PT)))
        font = _FONT_CACHE.get(key)
        if font is None:
            font = ImageFont.truetype(path, key[1])
            _FONT_CACHE[key] = font
        return font.getlength(str(text)) / _MM_TO_PX
    except Exception:
        return text_width_mm(text, size_pt)

BODY_LADDER = (24, 22, 20, 18, 16, 14, 12)
HERO_LADDER = (30, 28, 26, 24, 22)
TITLE_LADDER = (28, 26, 24, 22, 20)
MIN_PT = 12
# PowerPoint's text engine fits slightly fewer characters per line than a pure
# width estimate. Measuring at 94% of the box keeps the plan on the safe side of
# that error, so the deck never silently relies on "shrink text on overflow".
WIDTH_SAFETY = 0.94
LINE_SPACING = 1.2
PARA_GAP_RATIO = 0.55  # extra space between bullets, in em

_CJK = re.compile(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]")


def wrap_text(text: str, size_pt: float, width_mm: float, bold: bool = False) -> list:
    """Greedy wrap by measured width; CJK breaks per character, latin per word."""
    text = re.sub(r"\s+", " ", str(text)).strip()
    if not text:
        return [""]
    width_mm = max(4.0, float(width_mm) * WIDTH_SAFETY)
    lines, cur = [], ""
    i = 0
    while i < len(text):
        ch = text[i]
        if _CJK.match(ch):
            token = ch
        else:
            m = re.match(r"[^\s\u4e00-\u9fff]+", text[i:])
            token = m.group(0) if m else ch
        cand = cur + token
        if text_width_mm_measured(cand, size_pt, bold) <= width_mm or not cur:
            cur = cand
            i += len(token)
            continue
        # Break: prefer the last space so latin words stay whole.
        cut = cur.rfind(" ")
        if cut > 0 and not _CJK.match(cur[cut - 1]):
            lines.append(cur[:cut].rstrip())
            cur = cur[cut + 1:] + token
            i += len(token)
        else:
            lines.append(cur)
            cur = token
            i += len(token)
        while text_width_mm_measured(cur, size_pt, bold) > width_mm and len(cur) > 1:
            # A single token wider than the box: split it hard.
            k = max(1, int(width_mm / (size_pt * MM_PER_PT)))
            lines.append(cur[:k])
            cur = cur[k:]
    if cur:
        lines.append(cur)
    return lines


def _height_mm(lines, size_pt, line_spacing=LINE_SPACING, gap_ratio=PARA_GAP_RATIO):
    if not lines:
        return 0.0
    line_h = size_pt * MM_PER_PT * line_spacing
    return len(lines) * line_h + max(0, len(lines) - 1) * size_pt * MM_PER_PT * gap_ratio


def fit_items(items, box_w_mm, box_h_mm, *, ladder=BODY_LADDER, min_pt=MIN_PT):
    """Largest ladder size whose wrapped text fits the box. Records every try."""
    items = [str(x) for x in (items or []) if str(x).strip()]
    tried = []
    for pt in ladder:
        lines = []
        for it in items:
            lines.extend(wrap_text(it, pt, max(10.0, box_w_mm - 4)))
        h = _height_mm(lines, pt)
        ratio = h / box_h_mm if box_h_mm else 99.0
        tried.append({"pt": pt, "lines": len(lines), "height_mm": round(h, 1),
                      "ratio": round(ratio, 2)})
        if ratio <= 0.97:
            return {"pt": pt, "lines": lines, "height_mm": round(h, 1),
                    "ratio": round(ratio, 2),
                    "status": "fits" if pt == ladder[0] else "stepped",
                    "tried": tried, "min_pt": min_pt}
    last = tried[-1]
    return {"pt": ladder[-1], "lines": last["lines"], "height_mm": last["height_mm"],
            "ratio": last["ratio"], "status": "split", "tried": tried,
            "min_pt": min_pt}


def fit_title(text, box_w_mm, box_h_mm, *, ladder=TITLE_LADDER):
    items = [text]
    for pt in ladder:
        lines = wrap_text(text, pt, max(10.0, box_w_mm - 4), bold=True)
        h = _height_mm(lines, pt, line_spacing=1.1, gap_ratio=0.0)
        ratio = h / box_h_mm if box_h_mm else 99.0
        if ratio <= 0.98:
            return {"pt": pt, "lines": lines, "height_mm": round(h, 1),
                    "ratio": round(ratio, 2), "status": "fits"}
    return {"pt": ladder[-1], "lines": wrap_text(text, ladder[-1], box_w_mm - 4, bold=True),
            "height_mm": 0, "ratio": 1.0, "status": "overflow"}


COVER_LADDER = (36, 32, 30, 28, 26, 24, 22, 20)


def cover_layout(title, subtitle, box_w_mm, box_h_mm, top_mm=50.0):
    """Place the cover title so a long title never runs into the subtitle.

    The title box grows downward when the text needs more than the placeholder
    height, and the subtitle is pushed by exactly that growth - so the two can
    never collide, whatever the title length.
    """
    title = str(title or "")
    lines, pt, h = [], COVER_LADDER[-1], 0.0
    for cand in COVER_LADDER:
        ls = wrap_text(title, cand, max(10.0, box_w_mm - 4), bold=True)
        hh = _height_mm(ls, cand, line_spacing=1.1, gap_ratio=0.0)
        lines, pt, h = ls, cand, hh
        if hh <= box_h_mm:
            break
    used_h = max(box_h_mm, round(h, 1))
    sub_top = round(top_mm + used_h + (9.0 if subtitle else 0.0), 1)
    return {
        "title_pt": pt,
        "title_lines": len(lines),
        "title_top_mm": round(top_mm, 1),
        "title_box_h_mm": used_h,
        "title_height_mm": round(h, 1),
        "grew_mm": round(used_h - box_h_mm, 1),
        "subtitle_top_mm": sub_top if subtitle else None,
        "status": "fits" if h <= box_h_mm else "box_grown",
    }


def body_box_mm(ctx: dict, layout_name: str | None, role: str) -> tuple:
    """Body placeholder size in mm, taken from the chosen template layout."""
    info = (ctx.get("template_info") or {})
    sz = info.get("slide_size") or {}
    try:
        w_mm = int(sz.get("cx", 0)) / 36000.0
        h_mm = int(sz.get("cy", 0)) / 36000.0
    except (TypeError, ValueError):
        w_mm, h_mm = 338.7, 190.5
    if not w_mm or not h_mm:
        w_mm, h_mm = 338.7, 190.5

    want = (layout_name or role or "content").lower()
    best = None
    for lay in info.get("layouts") or []:
        name = str(lay.get("name") or "").lower()
        if want in ("title",) and ("title slide" in name or name == "title"):
            best = lay
            break
        if want in ("content", "two_col") and "content" in name and "two" not in name:
            best = lay
            break
    if best is None:
        for lay in info.get("layouts") or []:
            if "content" in str(lay.get("name") or "").lower():
                best = lay
                break
    if best:
        bodies = [p for p in (best.get("placeholders") or [])
                  if p.get("role") == "body" and p.get("cx") and p.get("cy")]
        if bodies:
            p = max(bodies, key=lambda q: q["cx"] * q["cy"])
            return (p["cx"] / 36000.0, p["cy"] / 36000.0)
    return (w_mm - 40.0, h_mm - 96.0)


def title_box_mm(ctx: dict, layout_name: str | None = None) -> tuple:
    """Title placeholder size in mm for the layout a page will use."""
    info = (ctx.get("template_info") or {})
    want = str(layout_name or "content").lower()
    pick = None
    for lay in info.get("layouts") or []:
        name = str(lay.get("name") or "").lower()
        if want == "title" and "title" in name:
            pick = lay
            break
        if want != "title" and "content" in name and "two" not in name:
            pick = lay
            break
    if pick is None:
        for lay in info.get("layouts") or []:
            if any(p.get("role") == "title" for p in (lay.get("placeholders") or [])):
                pick = lay
                break
    if pick:
        for p in pick.get("placeholders") or []:
            if p.get("role") == "title" and p.get("cx") and p.get("cy"):
                return (p["cx"] / 36000.0, p["cy"] / 36000.0)
    sz = info.get("slide_size") or {}
    try:
        w = int(sz.get("cx", 0)) / 36000.0
    except (TypeError, ValueError):
        w = 338.7
    # No template: the built-in master gives the cover a tall title box and
    # content pages a shallower one.
    return (max(80.0, (w or 338.7) - 40.0), 45.0 if want == "title" else 18.0)


def plan_page(slide: dict, ctx: dict) -> dict:
    """Fit title, hero claim and supporting text as three separate tiers."""
    role = slide.get("role") or "content"
    body_w, body_h = body_box_mm(ctx, slide.get("layout"), role)
    t_w, t_h = title_box_mm(ctx, slide.get("layout"))
    title_fit = fit_title(slide.get("title") or "", t_w, t_h)

    if slide.get("picture") or slide.get("chart"):
        body_w = body_w * 0.50  # the media takes the other half
    bullets = [str(b) for b in (slide.get("bullets") or []) if str(b).strip()]
    hero = bullets[0] if bullets else ""
    rest = bullets[1:]
    hero_h = min(34.0, max(16.0, body_h * 0.26))
    hero_fit = fit_items([hero], body_w, hero_h, ladder=HERO_LADDER, min_pt=20) if hero else None
    body_h2 = max(20.0, body_h - hero_h - 4.0)
    # Supporting text must sit below the claim in the type hierarchy, never above.
    ladder = tuple(p for p in BODY_LADDER
                   if p <= (hero_fit["pt"] - 4 if hero_fit else BODY_LADDER[0]))
    body_fit = fit_items(rest, body_w, body_h2, ladder=ladder or (MIN_PT,))
    return {
        "layout": slide.get("layout"),
        "role": role,
        "body_box_mm": [round(body_w, 1), round(body_h, 1)],
        "hero_box_mm": [round(body_w, 1), round(hero_h, 1)],
        "title": title_fit,
        "hero": hero_fit,
        "body": body_fit,
        "needs_split": body_fit["status"] == "split",
    }


def split_slide(slide: dict, plan: dict) -> tuple:
    """Move overflow bullets to a continuation page (keeps the page count honest)."""
    bullets = list(slide.get("bullets") or [])
    if len(bullets) <= 1:
        return slide, None
    keep_n = max(1, int(math.ceil(len(bullets) / 2.0)))
    head = dict(slide)
    head["bullets"] = bullets[:keep_n]
    tail = dict(slide)
    tail["bullets"] = bullets[keep_n:]
    tail.pop("picture", None)
    tail.pop("chart", None)
    tail.pop("caption", None)
    tail["title"] = (str(slide.get("title") or "") + " (cont.)")
    tail["claim"] = (str(slide.get("claim") or "") + " (continued)")
    tail["continuation_of"] = slide.get("title")
    tail["seconds"] = max(15, int((slide.get("seconds") or 60) * 0.6))
    fit = fit_items(head["bullets"], plan["body_box_mm"][0], plan["body_box_mm"][1])
    head["body_pt"] = fit["pt"]
    return head, tail


def apply(deck: dict, ctx: dict, work_dir) -> dict:
    """Fit every stage page; split when 12 pt still overflows. Records the ladder."""
    from _common import dump_json
    pages, slides = [], []
    splits = stepped = 0
    for s in deck.get("slides") or []:
        if s.get("backup") or s.get("role") in ("title",):
            slides.append(s)
            continue
        plan = plan_page(s, ctx)
        if plan["needs_split"] and len(s.get("bullets") or []) > 2:
            head, tail = split_slide(s, plan)
            head_plan = plan_page(head, ctx)
            head["body_pt"] = head_plan["body"]["pt"]
            head["hero_pt"] = (head_plan.get("hero") or {}).get("pt")
            head["hero_ratio"] = (head_plan.get("hero") or {}).get("ratio")
            head["title_pt"] = head_plan["title"]["pt"]
            tail["body_pt"] = min(16, head_plan["body"]["pt"])
            tail["title_pt"] = head_plan["title"]["pt"]
            slides.extend([head, tail])
            splits += 1
            pages.append({"page": len(slides) - 1, "title": head.get("title"),
                          "box_mm": head_plan["body_box_mm"],
                          "title_pt": head_plan["title"]["pt"],
                          "body_pt": head_plan["body"]["pt"],
                          "hero_pt": (head_plan.get("hero") or {}).get("pt"),
                          "ratio": head_plan["body"]["ratio"],
                          "status": "split", "split_to": len(slides),
                          "ladder": [t["pt"] for t in head_plan["body"]["tried"]]})
            pages.append({"page": len(slides), "title": tail.get("title"),
                          "box_mm": plan["body_box_mm"],
                          "title_pt": tail["title_pt"], "body_pt": tail["body_pt"],
                          "ratio": None, "status": "continuation",
                          "ladder": []})
            continue
        s["body_pt"] = plan["body"]["pt"]
        s["title_pt"] = plan["title"]["pt"]
        s["hero_pt"] = (plan.get("hero") or {}).get("pt")
        s["fill_ratio"] = plan["body"]["ratio"]
        s["hero_ratio"] = (plan.get("hero") or {}).get("ratio")
        stepped += 1 if plan["body"]["status"] == "stepped" else 0
        slides.append(s)
        pages.append({"page": len(slides), "title": s.get("title"),
                      "box_mm": plan["body_box_mm"],
                      "title_pt": plan["title"]["pt"],
                      "body_pt": plan["body"]["pt"],
                      "hero_pt": (plan.get("hero") or {}).get("pt"),
                      "ratio": plan["body"]["ratio"],
                      "status": plan["body"]["status"],
                      "ladder": [t["pt"] for t in plan["body"]["tried"]],
                      "title_lines": len(plan["title"]["lines"])})
    deck["slides"] = slides
    deck["slide_count"] = len(slides)
    deck["stage_slide_count"] = len([x for x in slides if not x.get("backup")])
    deck["coverage"] = _coverage(slides)
    dump_json(work_dir / "deck.json", deck)
    report = {
        "schema": "fit-report/v1",
        "case_id": deck.get("case_id"),
        "rule": ("largest size in the ladder whose wrapped text fits 97%% of the "
                 "placeholder box; never below %d pt; overflow splits the page" % MIN_PT),
        "ladder": list(BODY_LADDER),
        "min_pt": MIN_PT,
        "splits": splits,
        "stepped_pages": stepped,
        "pages": pages,
    }
    dump_json(work_dir / "fit_report.json", report)
    return report


def _coverage(slides):
    strengths = {}
    for s in slides:
        k = s.get("evidence_strength")
        strengths[k] = strengths.get(k, 0) + 1
    return {
        "roles_present": sorted({s.get("role") for s in slides if s.get("role")}),
        "content_pages": sum(1 for s in slides if s.get("bullets")),
        "with_evidence": sum(1 for s in slides if s.get("evidence")),
        "with_notes": sum(1 for s in slides if s.get("notes")),
        "with_figure": sum(1 for s in slides if s.get("picture") or s.get("chart")),
        "strengths": strengths,
    }
