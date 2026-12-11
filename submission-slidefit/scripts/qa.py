"""Stage 5 - qa: anticipate the questions this audience will actually ask.

A question is only useful if it is (a) tied to a page the audience just saw,
(b) answered with wording taken from the source, and (c) honest when the
material does not contain the answer. So every entry carries:

  * the page it defends (answered_on_slide) and/or a hidden backup page,
  * answer_points quoted verbatim from grounded claims (never invented),
  * answerable = false + a fallback line when the material is silent,
  * the evidence strength of the page, so the answer verb cannot outrun it.

Categories mirror what reviewers press on: numbers, mechanism, controls,
generalisability, method detail, and novelty versus prior work.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import ascii_summary, dump_json, load_json

ZH_LABELS = {
    "data": "数字与条件", "mechanism": "机制", "control": "对照与混杂",
    "limitation": "外推与局限", "method": "方法细节", "novelty": "与已有工作差别",
}
EN_LABELS = {
    "data": "numbers", "mechanism": "mechanism", "control": "controls",
    "limitation": "generalisation", "method": "method detail", "novelty": "novelty",
}
SHORT_ZH = {"data": "数字", "mechanism": "机制", "control": "对照",
            "limitation": "外推", "method": "细节", "novelty": "创新点"}
SHORT_EN = {"data": "numbers", "mechanism": "mechanism", "control": "controls",
            "limitation": "scope", "method": "detail", "novelty": "novelty"}


def _has_number(t):
    return bool(re.search(r"\d", str(t)))


def _claim_text(c, zh):
    if c.get("kind") == "data":
        unit = c.get("unit") or ""
        return "%s：%s = %s%s" % (c.get("label") or "", c.get("column") or "",
                                  c.get("value") or "", (" " + unit) if unit else "")
    return ascii_summary(c.get("text"), 200)


def _src(c):
    if c.get("kind") == "data":
        return {"type": "data_cell", "source_file": c.get("source_file"),
                "column": c.get("column"), "row": c.get("row"),
                "value": c.get("value"), "unit": c.get("unit")}
    return {"type": "text_span", "source_file": c.get("source_file") or "source_text",
            "char_start": c.get("char_start"), "char_end": c.get("char_end"),
            "quote": c.get("text")}


def _by_role(ledger):
    out = {}
    for c in ledger.get("claims") or []:
        out.setdefault(c.get("role"), []).append(c)
    return out


def _page_of(deck, role):
    for i, s in enumerate(deck.get("slides") or [], 1):
        if s.get("role") == role and not s.get("backup"):
            return i
    return None


def _key(t):
    return re.sub(r"\s+", " ", str(t or "")).strip()[:40]


def _fallback(zh, what):
    if zh:
        return ("材料未报告%s。如实说“我们没有测/没有报告这一项”，并说明需要什么数据才能回答；"
                "不要临场给一个数字。" % what)
    return ("The material does not report %s. Say that it was not measured or not reported, "
            "state what data would answer it, and add no number on the spot." % what)


def build(ctx: dict, ledger: dict, plan: dict, deck: dict, work_dir: Path) -> dict:
    zh = deck.get("language") == "zh"
    by = _by_role(ledger)
    slides = [s for s in (deck.get("slides") or []) if not s.get("backup")]
    on_stage = {_key(c.get("text")) for st in (plan.get("stage") or [])
                for c in (st.get("claims") or [])}
    numbers = [s for s in slides if s.get("evidence_strength") == "direct-quantitative"]
    qs = []

    def add(cat, question, claims, page, backup_key, answerable, why, fallback=None):
        q = {
            "id": "Q%d" % (len(qs) + 1),
            "category": cat,
            "label": (ZH_LABELS if zh else EN_LABELS)[cat],
            "short": (SHORT_ZH if zh else SHORT_EN)[cat],
            "question": question,
            "why_asked": why,
            "answer_points": [_claim_text(c, zh) for c in claims],
            "answered_on_slide": page,
            "backup_slide": None,
            "answerable": bool(answerable),
            "evidence": [_src(c) for c in claims],
        }
        if fallback:
            q["fallback"] = fallback
        if backup_key:
            q["backup_key"] = backup_key
        qs.append(q)
        return q

    # Q1 - the headline number: condition, repeats, comparability.
    if numbers:
        # Ask about the number the audience actually saw, not the first in the file.
        seen = [c for st in (plan.get("stage") or []) if st.get("role") == "result"
                for c in (st.get("claims") or [])]
        num_claim = next((c for c in seen if _has_number(c.get("text")) or
                          _has_number(c.get("value"))), None) \
            or next((c for c in (by.get("result") or []) if _has_number(c.get("text"))), None)
        cond = next((c for c in (by.get("method") or [])
                     if re.search(r"ph\s*\d|measured|randomi|controlled|n\s*=|对照|测试|测量|条件",
                                  str(c.get("text")), re.I)), None) \
            or (by.get("method") or [None])[0]
        lim = (by.get("limitation") or [None])[0]
        claims = [c for c in (num_claim, cond, lim) if c]
        add("data",
            ("这个数字是在什么条件下得到的？重复了几次、对照是什么？" if zh else
             "Under what condition was that number obtained, what were the repeats and controls?"),
            claims, numbers[0] and _page_of(deck, "result"), "data",
            bool(num_claim and (cond or lim)),
            ("评委会先确认数字可比，再谈结论" if zh else "reviewers check comparability before the claim"),
            None if (cond or lim) else _fallback(zh, "重复次数与对照设置" if zh else "repeats and controls"))

    # Q2 - mechanism: why should this method support that conclusion?
    if by.get("method"):
        m = by["method"][0]
        add("mechanism",
            ("为什么这个方法能支撑这个结论？关键假设是什么？" if zh else
             "Why does this method support the conclusion, and what is the key assumption?"),
            [m], _page_of(deck, "method"), "method", True,
            ("方法页给了设计，但听众仍会追问假设" if zh else
             "the method page shows the design; the assumption still needs stating"))

    # Q3 - control / confounder.
    ctrl = next((c for c in (by.get("method") or [])
                 if re.search(r"control|对照|compared|versus|vs\.?\b|baseline|blank",
                              str(c.get("text")), re.I)), None)
    if ctrl:
        add("control",
            ("对照是怎么设的？有没有混杂因素没排除？" if zh else
             "How was the control set up, and which confounders remain?"),
            [ctrl], _page_of(deck, "method"), "method", True,
            ("对照是这类工作最常被攻击的点" if zh else "controls are the usual attack surface"))

    # Q4 - generalisation / limits.
    lim = (by.get("limitation") or [None])[0]
    if lim:
        add("limitation",
            ("这个结论能外推到别的体系或条件吗？" if zh else
             "Does this hold outside the tested system or condition?"),
            [lim], _page_of(deck, "limitation"), "limit", True,
            ("答辩与评审都会问边界" if zh else "both defense and review ask where it stops"))
    else:
        add("limitation",
            ("这个结论能外推到什么范围？" if zh else "How far does the claim generalise?"),
            [], _page_of(deck, "conclusion"), "limit", False,
            ("材料没有写局限，必须如实说明" if zh else "the material states no limits; say so"),
            _fallback(zh, "适用范围或外推验证" if zh else "any test outside the studied condition"))

    # Q5 - novelty versus prior work, only where the goal demands it.
    if plan["goal"]["type"] in ("defense", "review", "proposal", "grant"):
        con = (by.get("conclusion") or [None])[0]
        cmp_claim = next((c for c in (by.get("background") or []) + (by.get("result") or [])
                          if re.search(r"\b(?:prior|previous|earlier|existing|state.of.the.art|"
                                       r"baseline|literature)\b|已有|此前|现有|文献|前人",
                                       str(c.get("text")), re.I)), None)
        claims = [c for c in (cmp_claim, con) if c]
        add("novelty",
            ("和你之前或已有的方法比，差别在哪里？" if zh else
             "How is this different from your earlier or the existing approach?"),
            claims, _page_of(deck, "conclusion"), "data", bool(cmp_claim),
            ("评委要判断增量，而不是工作量" if zh else "the panel judges the delta, not the effort"),
            None if cmp_claim else _fallback(zh, "与具体基线的直接对照" if zh else "a direct comparison against a named baseline"))

    # Q6 - method detail kept off-stage: answered by the hidden backup page.
    cut_method = [c for c in (by.get("method") or []) if _key(c.get("text")) not in on_stage]
    if cut_method:
        c = cut_method[0]
        add("method",
            ("具体参数、样品量或流程细节是什么？" if zh else
             "What were the exact parameters, sample sizes and protocol steps?"),
            [c], _page_of(deck, "method"), "method", True,
            ("这些细节台上不讲，但一定会被问" if zh else
             "detail kept off-stage is exactly what gets asked"))

    # Map plan backup keys to the hidden pages the deck actually produced.
    id_by_key = {s.get("key"): s.get("id") for s in (plan.get("backup_specs") or [])}
    page_by_id = {s.get("backup_id"): i for i, s in enumerate(deck.get("slides") or [], 1)
                  if s.get("backup") and s.get("backup_id")}
    for q in qs:
        bid = id_by_key.get(q.get("backup_key"))
        if bid and bid in page_by_id:
            q["backup_slide"] = bid
            q["backup_page"] = page_by_id[bid]

    # The page's evidence strength travels with the answer.
    by_page = {i: s for i, s in enumerate(deck.get("slides") or [], 1)}
    for q in qs:
        p = q.get("answered_on_slide")
        s = by_page.get(p) if p else None
        q["page_strength"] = (s or {}).get("evidence_strength")
        q["answer_verb"] = ("suggests" if q["page_strength"] in ("indirect", "inferred") else "shows")

    # Audience-declared challenges that no category covered remain open items.
    covered = {q["category"] for q in qs}
    open_items = []
    for ch in (plan.get("audience", {}).get("likely_challenges") or []):
        cat = ("novelty" if re.search(r"区别|不同|novel|differ", ch, re.I) else
               "control" if re.search(r"对照|control|样本|sample", ch, re.I) else
               "limitation" if re.search(r"推广|外推|general|局限", ch, re.I) else
               "mechanism" if re.search(r"为什么|机制|mechanism", ch, re.I) else None)
        if cat and cat not in covered:
            open_items.append({"challenge": ch, "category": cat, "handled": False,
                               "why": ("材料中没有对应证据，台上直接说明未做" if zh
                                       else "no matching evidence; say it was not done")})

    doc = {
        "schema": "qa-prep/v1",
        "case_id": ctx.get("case_id"),
        "language": "zh" if zh else "en",
        "counts": {
            "total": len(qs),
            "answerable": sum(1 for q in qs if q.get("answerable")),
            "unanswerable": sum(1 for q in qs if not q.get("answerable")),
            "categories": sorted({q["category"] for q in qs}),
            "with_page": sum(1 for q in qs if q.get("answered_on_slide")),
            "with_backup": sum(1 for q in qs if q.get("backup_slide")),
        },
        "questions": qs,
        "unhandled_challenges": open_items,
        "policy": ("答问只用本页已讲的数字与材料里能定位的句子；材料没有的，说“未测量”，不补数字。"
                   if zh else
                   "Answers reuse numbers already on the page and sentences locatable in the material; "
                   "if the material is silent, say 'not measured' and add no number."),
    }
    dump_json(work_dir / "qa.json", doc)
    return doc


def attach_backups(doc: dict, deck: dict, plan: dict, work_dir: Path) -> dict:
    """Link questions to the hidden backup pages once the deck has them."""
    id_by_key = {s.get("key"): s.get("id") for s in (plan.get("backup_specs") or [])}
    page_by_id = {s.get("backup_id"): i
                  for i, s in enumerate(deck.get("slides") or [], 1)
                  if s.get("backup") and s.get("backup_id")}
    for q in doc.get("questions") or []:
        bid = id_by_key.get(q.get("backup_key"))
        if bid and bid in page_by_id:
            q["backup_slide"] = bid
            q["backup_page"] = page_by_id[bid]
    counts = doc.setdefault("counts", {})
    counts["with_backup"] = sum(1 for q in (doc.get("questions") or [])
                                if q.get("backup_slide"))
    dump_json(work_dir / "qa.json", doc)
    return doc


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    w = Path(a.work)
    d = build(load_json(w / "context.json"), load_json(w / "ledger.json"),
              load_json(w / "plan.json"), load_json(w / "deck.json"), w)
    print('{"stage":"qa","questions":%d}' % d["counts"]["total"])
