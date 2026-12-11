"""Stage 4 - deck: turn the talk plan into page-level slides.

Rules this stage enforces (they are checked again by gates G21-G28):

  * one page = one claim; the claim is a speakable sentence, not a paragraph;
  * support text is derived from the SAME grounded claim (clause split), never
    a new fact invented to fill a bullet;
  * every content page carries its evidence pointer on the page (figure/table/
    span), so the citation survives a screenshot;
  * speaker notes are a talk track: purpose, timing, transition and caveat.
    They are written NOT to repeat the slide sentence (gate G23 measures the
    overlap), because a note that echoes the page is useless when presenting;
  * pages the plan cut become hidden backup pages, not deleted evidence.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import ascii_summary, dump_json, load_json

ROLE_TITLE_ZH = {
    "title": "", "background": "背景与缺口", "question": "研究问题",
    "method": "方法", "result": "核心结果", "limitation": "局限与展望",
    "conclusion": "结论", "closing": "提问与追问",
}
ROLE_TITLE_EN = {
    "title": "", "background": "Background & Gap", "question": "The Question",
    "method": "Approach", "result": "Key Result", "limitation": "Limits & Outlook",
    "conclusion": "Conclusion", "closing": "Questions",
}


def _claim_limit(zh):
    return 56 if zh else 118


_STOP = {"by", "to", "in", "with", "for", "and", "of", "that", "which", "as", "at",
         "on", "from", "the", "a", "an", "is", "are", "was", "were", "be", "than",
         "into", "over", "under", "when", "while", "its", "their", "our"}
_STOP_ZH = ("的", "了", "在", "与", "和", "对", "把", "被", "而", "并", "其", "之")


def _speakable(text, zh, limit=None):
    """One line a presenter can say. Cut at a clause boundary, not mid-phrase."""
    limit = limit or _claim_limit(zh)
    t = re.sub(r"\s+", " ", str(text)).strip()
    t = re.sub(r"^(?:In this (?:study|paper|work),?\s*|Here,?\s*|Moreover,?\s*|Furthermore,?\s*"
               r"|However,?\s*|然而[，,]?\s*|此外[，,]?\s*|进一步[，,]?\s*|同时[，,]?\s*)", "", t, flags=re.I)
    if not zh and t[:1].islower():
        t = t[:1].upper() + t[1:]
    if len(t) <= limit:
        return t.rstrip("。.;；")
    window = t[:limit]
    cut = max(window.rfind("；"), window.rfind(";"), window.rfind("，"), window.rfind(", "))
    if cut >= limit * 0.45:
        return window[:cut].rstrip("，,；; ")
    if zh:
        head = window.rstrip("，,；; ")
        while head and head.endswith(_STOP_ZH):
            head = head[:-1]
        return head + "…"
    cut = window.rfind(" ")
    head = window[:cut] if cut > limit * 0.45 else window
    words = head.split()
    while words and words[-1].lower().strip(",;:") in _STOP:
        words.pop()
    return (" ".join(words).rstrip(" ,;:") + "…") if words else window + "…"


def _pretty_col(col, zh):
    c = str(col or "").replace("_", " ").strip()
    c = re.sub(r"(?i)\bpercent\b", "%", c)
    c = re.sub(r"(?i)\bpct\b", "%", c)
    c = re.sub(r"(?i)\bhours\b", "h", c)
    c = re.sub(r"(?i)\bseconds\b", "s", c)
    return c


def _split_metric(col):
    """('Conversion', '%') - the unit belongs to the number, not to the name."""
    c = _pretty_col(col, None)
    m = re.match(r"^(.*?)\s*(%|‰)$", c)
    if m:
        return m.group(1).strip(), m.group(2)
    m = re.match(r"^(.*?)\s+(h|s|ms|min|K|nm|mm|μm|mg|mL)$", c)
    if m:
        return m.group(1).strip(), m.group(2)
    return c.strip(), ""


def _join_num(val, unit):
    if not unit:
        return val
    return val + unit if unit in ("%", "‰") else "%s %s" % (val, unit)


def _data_claim(c, zh):
    """A measured cell read out loud, e.g. 'Cu-CHA-2wt · Conversion 48.2%'."""
    label = str(c.get("label") or "").strip()
    name, col_unit = _split_metric(c.get("column"))
    val = str(c.get("value") or "").strip()
    unit = str(c.get("unit") or "").strip() or col_unit
    num = _join_num(val, unit)
    if zh:
        body = ("%s 的%s为 %s" % (label, name, num)) if label else ("%s %s" % (name, num))
    else:
        body = ("%s · %s %s" % (label, name, num)) if label else ("%s %s" % (name, num))
    return re.sub(r"\s+", " ", body).strip()


def _strength(c):
    """How strong is the claim the page is built on?"""
    if c.get("kind") == "data":
        return "direct-quantitative"
    text = str(c.get("text") or "")
    hedge = re.search(r"\b(?:may|could|might|suggest|indicate|appears|likely|probably)\b"
                      r"|可能|或许|提示|似乎|有望", text, re.I)
    if c.get("role") == "conclusion":
        return "inferred"
    if hedge:
        return "indirect"
    if re.search(r"\d", text):
        return "direct-quantitative"
    return "direct-qualitative"


def _evidence_line(labels, zh):
    if not labels:
        return ""
    shown = " · ".join(dict.fromkeys([str(x) for x in labels]))[:70]
    return ("证据：%s" % shown) if zh else ("Evidence: %s" % shown)


DELIVERY_ZH = {
    "title": "先报题目与目标，一句说清听完能得到什么；不要念作者单位。",
    "background": "先给一句听众已知的事实，再指出它解释不了的地方；这一页只做铺垫，别抢结果的戏。",
    "question": "把铺垫收成一句可否证的问题，说完停两秒，让听众反应过来问题是什么。",
    "method": "先讲为什么这样设计，再讲关键对照与测量条件；参数留给答问，不在台上报流水账。",
    "result": "先报方向与量级，再立刻补条件（体系/时间/对照）；不要先讲图，再让听众自己找结论。",
    "limitation": "主动说出边界与未测量项，语气平稳；这会把最锋利的追问提前卸掉。",
    "conclusion": "只留一句要记住的话，动词强度跟证据走；不要在这里加新数字。",
    "closing": "停在这里，指向能回答追问的页，不重复陈述。",
}
DELIVERY_EN = {
    "title": "Give the title and the goal; one sentence on what the audience gets. Do not read affiliations.",
    "background": "Start from one fact the audience already accepts, then name what it cannot explain. This page only sets up the gap.",
    "question": "Compress the setup into one falsifiable question; pause after it so the question lands.",
    "method": "Say why this design answers the question, then the key control and the measured condition. Leave parameters for Q&A.",
    "result": "Direction and magnitude first, condition immediately after (system / time / control). Do not make the audience find the point in the plot.",
    "limitation": "State the boundary and what was not measured, calmly. This defuses the sharpest question before it is asked.",
    "conclusion": "One sentence to remember, verb strength matched to the evidence. Add no new numbers here.",
    "closing": "Stop. Point to the page that answers the follow-up instead of re-telling the talk.",
}


def _notes(beat, st, zh, seconds, strength, role="content"):
    """Talk track: purpose, timing, transition. Deliberately not the slide text."""
    purpose = st.get("purpose") or ""
    trans = st.get("transition") or ""
    caveat_zh, caveat_en = {
        "direct-quantitative": ("数字要连同条件一起说，不单独抛结论。",
                                "say the number together with its condition, never alone."),
        "direct-qualitative": ("说的是观察到的现象，不说成机制。",
                               "describe the observation; do not promote it to a mechanism."),
        "indirect": ("用“提示/支持”而不是“证明”，强度跟着证据走。",
                     "say 'suggests', not 'proves'; keep the verb at the evidence level."),
        "inferred": ("这是综合判断，不要在这里加新的数字。",
                     "this is a synthesis; add no new numbers here."),
    }.get(strength, ("", ""))
    delivery = (DELIVERY_ZH if zh else DELIVERY_EN).get(role) or ""
    caveat = (caveat_zh, caveat_en) if role not in ("title", "closing") else ("", "")
    if zh:
        parts = [
            "⏱ %d 秒｜本页目的：%s。" % (int(seconds or 30), purpose),
            delivery,
            caveat[0],
        ]
        if trans:
            parts.append("过渡：%s" % trans)
    else:
        parts = [
            "⏱ %ds | purpose: %s." % (int(seconds or 30), purpose),
            delivery,
            caveat[1],
        ]
        if trans:
            parts.append("Transition: %s" % trans)
    parts = [(p[:1].upper() + p[1:]) if p else p for p in parts]
    seen, out = set(), []
    for p in parts:
        key = re.sub(r"\W+", "", p.lower())[:40]
        if p and key not in seen:
            seen.add(key)
            out.append(p)
    return " ".join(out).strip()


def _material_name(ctx):
    for m in ctx.get("materials") or []:
        if m.get("kind") == "text" and m.get("name"):
            return str(m["name"])
    return str((ctx.get("case_id") or "material"))


def _title_pt(ctx, fallback=28):
    """Title size for the cover: step down when the title is long."""
    info = ctx.get("template_info") or {}
    sz = info.get("slide_size") or {}
    try:
        w_mm = int(sz.get("cx", 0)) / 36000.0
    except (TypeError, ValueError):
        w_mm = 338.7
    title = str((ctx.get("constraints") or {}).get("title") or "")
    if not w_mm:
        w_mm = 338.7
    if len(title) <= 60:
        return fallback
    if len(title) <= 90:
        return max(24, fallback - 6)
    return max(20, fallback - 10)


def _title_of(ctx, plan, zh):
    c = ctx.get("constraints") or {}
    if c.get("title"):
        return str(c["title"])
    q = next((s for s in plan["stage"] if s["role"] == "question" and s.get("claims")), None)
    if q:
        return _speakable(q["claims"][0].get("text"), zh, 60)
    return str(ctx.get("case_id") or "Research Talk")


def _subtitle(ctx, zh):
    c = ctx.get("constraints") or {}
    bits = []
    if c.get("venue"):
        bits.append(str(c["venue"]))
    aud = str(c.get("audience") or "").strip()
    if aud and aud.lower() != str(c.get("venue") or "").lower():
        bits.append(aud)
    if c.get("time_minutes"):
        bits.append(("%s 分钟" % c["time_minutes"]) if zh else ("%s min" % c["time_minutes"]))
    return " · ".join(bits)


def build(ctx: dict, ledger: dict, plan: dict, work_dir: Path) -> dict:
    zh = plan.get("language") == "zh"
    slides = []
    for st in plan.get("stage") or []:
        role = st.get("role")
        claims = st.get("claims") or []
        primary = claims[0] if claims else None
        if role == "title":
            import fit as fit_mod
            ttl = _title_of(ctx, plan, zh)
            box_w, box_h = fit_mod.title_box_mm(ctx, "title")
            sub = _subtitle(ctx, zh)
            cov = fit_mod.cover_layout(ttl, sub, box_w, box_h)
            slides.append({
                "layout": "title",
                "title_pt": cov["title_pt"],
                "title_lines": cov["title_lines"],
                "cover": cov,
                "title": _title_of(ctx, plan, zh),
                "subtitle": sub,
                "claim": plan["goal"]["statement"],
                "bullets": [],
                "evidence": [],
                "notes": _notes("open", st, zh, st.get("seconds", 30), "direct-qualitative", "title"),
                "role": role,
                "beat": st.get("beat"),
                "seconds": st.get("seconds"),
                "evidence_strength": "direct-qualitative",
            })
            continue
        if role == "closing":
            slides.append({
                "layout": "closing",
                "title": ROLE_TITLE_ZH["closing"] if zh else ROLE_TITLE_EN["closing"],
                "claim": plan["goal"]["statement"],
                "bullets": [],
                "evidence": [],
                "notes": _notes("close", st, zh, st.get("seconds", 20), "inferred", "closing"),
                "role": role,
                "beat": st.get("beat"),
                "seconds": st.get("seconds"),
                "evidence_strength": "inferred",
            })
            continue

        if not claims:
            continue
        label = (_data_claim(primary, zh) if primary.get("kind") == "data"
                 else _speakable(primary.get("text"), zh))
        ev = [_ev(primary)]
        cites = [_cite(primary, zh, _material_name(ctx))]
        bullets = [label]
        support = _same_claim_clause(primary.get("text") or "", label, zh)
        if support:
            bullets.append(support)
        ev_line = _evidence_line(cites, zh)
        if ev_line:
            bullets.append(ev_line)
        strength = _strength(primary)
        slides.append({
            "layout": "content",
            "title": (ROLE_TITLE_ZH if zh else ROLE_TITLE_EN).get(role, "Content"),
            "claim": label,
            "bullets": bullets,
            "evidence": ev,
            "citation": cites,
            "notes": _notes(st.get("beat"), st, zh, st.get("seconds", 60), strength, role),
            "role": role,
            "beat": st.get("beat"),
            "seconds": st.get("seconds"),
            "evidence_strength": strength,
            "claim_source": {"char_start": primary.get("char_start"),
                             "char_end": primary.get("char_end"),
                             "kind": primary.get("kind")},
        })

    deck = {
        "schema": "deck-structure/v2",
        "case_id": ctx.get("case_id"),
        "language": "zh" if zh else "en",
        "audience": (ctx.get("constraints") or {}).get("audience") or "",
        "time_minutes": (ctx.get("constraints") or {}).get("time_minutes"),
        "goal": plan["goal"]["statement"],
        "slide_count": len(slides),
        "stage_slide_count": len(slides),
        "slides": slides,
        "coverage": _coverage(slides),
    }
    dump_json(work_dir / "deck.json", deck)
    return deck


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
        "strengths": strengths,
    }


SECTION_ZH = {"background": "背景", "question": "研究问题", "method": "方法",
              "result": "结果", "conclusion": "结论", "limitation": "局限"}
SECTION_EN = {"background": "Background", "question": "Question", "method": "Methods",
              "result": "Results", "conclusion": "Conclusion", "limitation": "Limitations"}


def _cite(c, zh, default="source"):
    """Human-readable locator for the page ('Fig. 2', '§ Results'), not a byte span.

    A presenter can say "see Fig. 2"; nobody says "see source_text[898:1031]".
    The exact span stays in sources.json, where a reviewer can check it.
    """
    text = str(c.get("text") or "")
    m = re.search(r"\b(Fig(?:ure)?s?\.?\s*\d+[A-Za-z]?|Tables?\s*\d+)|([图表格]\s*\d+)", text)
    if m:
        return (m.group(1) or m.group(2)).strip()
    if c.get("kind") == "data":
        return "%s · %s" % (str(c.get("source_file") or "table").split("/")[-1],
                            _split_metric(c.get("column"))[0] or "value")
    sec = c.get("section")
    if sec in SECTION_EN:
        return "§ " + ((SECTION_ZH if zh else SECTION_EN)[sec])
    sf = str(c.get("source_file") or "")
    return sf if sf and sf != "source_text" else default


def _ev(c):
    if c.get("kind") == "data":
        return "%s!%s:r%d" % (c.get("source_file") or "table", c.get("column", "?"),
                              int(c.get("row") or 0))
    if c.get("source_file") == "source_text":
        return "source_text[%d:%d]" % (c.get("char_start", 0), c.get("char_end", 0))
    return str(c.get("source_file") or default)


def _same_claim_clause(text, shown, zh):
    """Second clause of the same sentence - verbatim, so no fact is added."""
    t = re.sub(r"\s+", " ", str(text)).strip()
    pieces = re.split(r"\s*[；;]\s*", t)
    if len(pieces) < 2:
        return ""
    for p in pieces[1:]:
        p = p.strip(" ，,")
        if p and p not in shown and len(p) >= 8:
            return _speakable(p, zh, _claim_limit(zh) - 6)
    return ""


def finalise(deck: dict, plan: dict, qa: dict, ctx: dict, work_dir: Path) -> dict:
    """Append the close page pointers and hidden backup pages, then recount."""
    zh = deck.get("language") == "zh"
    slides = deck.get("slides") or []

    closed = next((s for s in slides if s.get("role") == "closing"), None)
    if closed is not None:
        refs = []
        for q in (qa.get("questions") or [])[:3]:
            page = q.get("answered_on_slide")
            label = str(q.get("short") or "Q").strip()
            if page:
                refs.append(("问 %s → 第 %d 页" % (label, page)) if zh
                            else ("%s → slide %d" % (label.capitalize(), page)))
            elif q.get("backup_slide"):
                refs.append(("问 %s → %s" % (label, q["backup_slide"])) if zh
                            else ("%s → %s" % (label.capitalize(), q["backup_slide"])))
        closed["bullets"] = refs or ([("未报告的项直接说未测量，不临场补数字。")] if zh
                                     else ["Say 'not measured' instead of improvising a number."])
        closed["claim"] = plan["goal"]["statement"]

    for spec in plan.get("backup_specs") or []:
        bullets, ev, cites = [], [], []
        for c in spec.get("claims") or []:
            bullets.append(_data_claim(c, zh) if c.get("kind") == "data"
                           else _speakable(c.get("text"), zh, 110))
            ev.append(_ev(c))
            cites.append(_cite(c, zh, _material_name(ctx)))
        if not bullets:
            continue
        ev_line = _evidence_line(cites, zh)
        if ev_line:
            bullets.append(ev_line)
        slides.append({
            "layout": "content",
            "title": spec.get("title"),
            "claim": spec.get("purpose"),
            "bullets": bullets[:5],
            "evidence": ev,
            "citation": cites,
            "notes": spec.get("purpose"),
            "role": "backup",
            "beat": "backup",
            "seconds": 0,
            "evidence_strength": "direct-qualitative",
            "backup": True,
            "backup_id": spec.get("id"),
        })

    deck["slides"] = slides
    deck["slide_count"] = len(slides)
    deck["backup_count"] = sum(1 for s in slides if s.get("backup"))
    deck["stage_slide_count"] = len(slides) - deck["backup_count"]
    deck["coverage"] = _coverage(slides)
    dump_json(work_dir / "deck.json", deck)
    return deck


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    w = Path(a.work)
    d = build(load_json(w / "context.json"), load_json(w / "ledger.json"),
              load_json(w / "plan.json"), w)
    print('{"stage":"deck","slides":%d}' % d["slide_count"])
