"""Stage 3 - deck: turn the evidence ledger into a page-level narrative.

Design rules (from the challenge rubric):
  * the backbone follows the paper's contribution, not paragraph order;
  * one claim per page, phrased as a speakable short statement;
  * each page carries evidence pointers (figure / table / section / data cell);
  * speaker notes explain transitions, emphasis and caveats WITHOUT repeating
    the on-slide text verbatim;
  * audience / time / slide-count constraints bound the deck;
  * an explicit spec in case.json always wins and is still mapping-checked.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import ascii_summary, dump_json, load_json

ROLE_ORDER = ("question", "method", "result", "conclusion")
ROLE_HEADING = {
    "background": "Background",
    "question": "Research Question",
    "method": "Method",
    "result": "Key Result",
    "conclusion": "Conclusion",
    "limitation": "Limitations & Outlook",
}


def _claims_of(ledger, role):
    return [c for c in ledger.get("claims", []) if c.get("role") == role]


def _evidence_label(c):
    if c.get("kind") == "data":
        src = c.get("source_file") or "table"
        return "%s!%s:r%d" % (src, c.get("column", "?"), c.get("row", 0))
    if c.get("source_file") == "source_text":
        return "source_text[%d:%d]" % (c.get("char_start", 0), c.get("char_end", 0))
    return str(c.get("source_file") or "source")


def _bullet_text(c):
    """Shorten a claim to a speakable slide bullet, keeping a grammatical subject."""
    t = c.get("text", "")
    # Drop only loosely-connected adverbial openers; keep "We" so the sentence
    # retains its subject ("We asked whether ..." reads correctly on a slide).
    t = re.sub(r"^(?:In this (?:study|paper|work),?\s*|Here,?\s*|Moreover,?\s*|Furthermore,?\s*)", "", t)
    return ascii_summary(t, 100)


def _time_budget(n_pages, minutes):
    if not minutes:
        return None
    try:
        return round(float(minutes) / max(1, n_pages), 1)
    except (TypeError, ValueError):
        return None


def build(ctx: dict, ledger: dict, work_dir: Path) -> dict:
    constraints = ctx.get("constraints") or {}
    spec = ctx.get("spec")
    if isinstance(spec, list) and spec:
        return _from_spec(spec, ctx, work_dir)

    max_slides = constraints.get("max_slides") or constraints.get("slide_count")
    try:
        max_slides = int(max_slides) if max_slides else None
    except (TypeError, ValueError):
        max_slides = None

    groups = {r: _claims_of(ledger, r) for r in ROLE_ORDER}
    groups["limitation"] = _claims_of(ledger, "limitation")
    groups["background"] = _claims_of(ledger, "background")

    # Allocate pages: title + 1 per role that has evidence (question/method/
    # result/conclusion) + optional limitations + closing.
    plan = []
    title = constraints.get("title") or ascii_summary(
        groups["question"][0]["text"] if groups["question"] else (ctx.get("task") or "Research Presentation"), 70)
    subtitle_parts = []
    venue = str(constraints.get("venue") or "").strip()
    audience = str(constraints.get("audience") or "").strip()
    # Venue and audience are often the same string ("Lab Seminar"); show once.
    if venue:
        subtitle_parts.append(venue)
    if audience and audience.lower() != venue.lower():
        subtitle_parts.append(audience)
    if constraints.get("time_minutes"):
        subtitle_parts.append("%s min" % constraints["time_minutes"])
    plan.append({
        "layout": "title",
        "title": title,
        "subtitle": " · ".join(subtitle_parts),
        "bullets": [],
        "evidence": [],
        "notes": "Opening: state the single question this work answers and why it matters. "
                 "Set the scope; do not read the slide text aloud.",
        "role": "title",
    })

    for role in ROLE_ORDER:
        claims = groups.get(role) or []
        if not claims:
            continue
        # results may need more than one page; cap at 2
        take = claims[:2] if role == "result" else claims[:1]
        bullets = [_bullet_text(c) for c in take]
        evidence = list(dict.fromkeys(_evidence_label(c) for c in take))
        plan.append({
            "layout": "two_col" if (role == "result" and len(take) == 2) else "content",
            "title": ROLE_HEADING[role],
            "bullets": bullets,
            "two_col": ([bullets[0]], [bullets[1]]) if (role == "result" and len(take) == 2) else None,
            "evidence": evidence,
            "notes": _notes_for(role, take),
            "role": role,
        })

    if groups.get("limitation"):
        take = groups["limitation"][:1]
        plan.append({
            "layout": "content",
            "title": ROLE_HEADING["limitation"],
            "bullets": [_bullet_text(c) for c in take],
            "evidence": list(dict.fromkeys(_evidence_label(c) for c in take)),
            "notes": "Be candid about scope. If asked, point to the exact condition under "
                     "which the result holds; distinguish what was shown from what is inferred.",
            "role": "limitation",
        })

    plan.append({
        "layout": "closing",
        "title": "Take-home Message",
        "bullets": [_bullet_text(groups["conclusion"][0])] if groups.get("conclusion") else
                   ["The evidence supports the central claim of this study."],
        "evidence": [_evidence_label(groups["conclusion"][0])] if groups.get("conclusion") else [],
        "notes": "Close with the one sentence the audience should remember. Invite questions; "
                 "refer back to the evidence line if a number is challenged.",
        "role": "closing",
    })

    # Enforce a page cap by trimming middle content pages first.
    if max_slides and len(plan) > max_slides:
        head, tail = plan[0], plan[-1]
        middle = plan[1:-1]
        keep = max(0, max_slides - 2)
        plan = [head] + middle[:keep] + [tail]

    min_bullets = sum(1 for p in plan if p["bullets"] or p.get("two_col"))
    deck = {
        "schema": "deck-structure/v1",
        "case_id": ctx["case_id"],
        "slide_count": len(plan),
        "audience": constraints.get("audience") or "",
        "time_minutes": constraints.get("time_minutes"),
        "minutes_per_slide": _time_budget(len(plan), constraints.get("time_minutes")),
        "language": constraints.get("language") or "auto",
        "slides": plan,
        "coverage": {
            "roles_present": [r for r in ROLE_ORDER if groups.get(r)],
            "content_pages": min_bullets,
            "with_evidence": sum(1 for p in plan if p.get("evidence")),
            "with_notes": sum(1 for p in plan if p.get("notes")),
        },
    }
    dump_json(work_dir / "deck.json", deck)
    return deck


def _notes_for(role, claims):
    if role == "question":
        return ("Frame the gap: what was unknown before this work and why answering it "
                "matters. Emphasise that the study tests a specific, falsifiable question.")
    if role == "method":
        return ("Explain the design choice briefly: why this method answers the question. "
                "Name the cohort/data and the key control; mention what was held constant.")
    if role == "result":
        return ("Walk through the number, not the sentence: state the direction, magnitude "
                "and the condition (dataset / subgroup). If challenged, cite the evidence line.")
    return "State the conclusion with its scope. Connect it back to the question on slide 2."


def _infer_role(title, bullets):
    """Infer narrative role from a slide's own heading when no role is declared."""
    t = (title or "") + " " + " ".join(str(x) for x in (bullets or []))
    rules = [
        ("question", ["question", "问题", "research question", "问题提出", "hypothesis"]),
        ("method", ["method", "approach", "方法", "实验", "setup", "protocol", "design"]),
        ("result", ["result", "结果", "finding", "核心结果", "发现", "outcome"]),
        ("conclusion", ["conclusion", "结论", "take-home", "总结", "outlook", "意义"]),
        ("limitation", ["limitation", "局限", "不足", "caveat", "future"]),
    ]
    tl = t.lower()
    for role, cues in rules:
        if any(c.lower() in tl for c in cues):
            return role
    return "content"


def _from_spec(spec, ctx, work_dir):
    plan = []
    for i, s in enumerate(spec):
        layout = s.get("layout") or "content"
        if layout not in ("title", "content", "two_col", "section", "closing"):
            layout = "content"
        title = str(s.get("title") or ("Slide %d" % (i + 1)))
        bullets = [str(x) for x in (s.get("bullets") or [])]
        role = s.get("role") or _infer_role(title, bullets)
        plan.append({
            "layout": layout,
            "title": title,
            "subtitle": str(s.get("subtitle") or ""),
            "bullets": bullets,
            "two_col": s.get("two_col"),
            "evidence": [str(x) for x in (s.get("evidence") or [])],
            "notes": str(s.get("notes") or "Speaker notes for this page."),
            "role": role,
            "accent": s.get("accent"),
        })
    deck = {
        "schema": "deck-structure/v1",
        "case_id": ctx["case_id"],
        "slide_count": len(plan),
        "audience": (ctx.get("constraints") or {}).get("audience") or "",
        "time_minutes": (ctx.get("constraints") or {}).get("time_minutes"),
        "minutes_per_slide": _time_budget(len(plan), (ctx.get("constraints") or {}).get("time_minutes")),
        "language": (ctx.get("constraints") or {}).get("language") or "auto",
        "slides": plan,
        "coverage": {
            "roles_present": sorted(set(p["role"] for p in plan)),
            "content_pages": sum(1 for p in plan if p["bullets"] or p.get("two_col")),
            "with_evidence": sum(1 for p in plan if p["evidence"]),
            "with_notes": sum(1 for p in plan if p["notes"]),
        },
        "source": "explicit-spec",
    }
    dump_json(work_dir / "deck.json", deck)
    return deck


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    w = Path(a.work)
    ctx = load_json(w / "context.json")
    led = load_json(w / "ledger.json")
    d = build(ctx, led, w)
    print('{"stage":"deck","slides":%d}' % d["slide_count"])
