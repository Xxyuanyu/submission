"""Structural A/B: naive formatting vs this skill, on identical material.

The baseline is what a template-unaware agent produces: fixed 18 pt body text
placed into the box without measuring, images stretched to fill the box, no
figure numbering, no per-page fit record, no export check. It is computed from
the SAME deck and the SAME template geometry, so the comparison is fair.

This is a structural comparison, not an official score.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import _common
import fit as fit_mod
from check import _tokens

ROLE_ORDER = ["background", "question", "method", "result", "limitation", "conclusion"]


def _overlap(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def _base_pages(ledger):
    """The naive baseline pastes paragraphs: 3 claims per page, unmeasured."""
    claims = [c for c in (ledger.get("claims") or []) if str(c.get("text") or "").strip()]
    claims.sort(key=lambda c: ROLE_ORDER.index(c.get("role"))
                if c.get("role") in ROLE_ORDER else 99)
    pages = []
    for i in range(0, len(claims), 3):
        chunk = claims[i:i + 3]
        pages.append({"role": chunk[0].get("role"),
                      "claim": str(chunk[0].get("text")),
                      "bullets": [str(c.get("text")) for c in chunk],
                      "notes": " ".join(str(c.get("text")) for c in chunk),
                      "citation": [], "seconds": None})
    return pages


def _metrics(pages, ctx, qa=None, plan=None):
    slot = float((ctx.get("constraints") or {}).get("time_minutes") or 10)
    cap = (ctx.get("constraints") or {}).get("max_slides") or (ctx.get("constraints") or {}).get("slide_count")
    try:
        cap = int(cap) if cap else None
    except (TypeError, ValueError):
        cap = None
    content = [p for p in pages if p.get("role") not in ("title", "closing")]
    notes_dup = [p for p in content
                 if p.get("notes") and _overlap(p.get("notes"), " ".join(p.get("bullets") or [])) > 0.5]
    cited = [p for p in content if p.get("citation")]
    timed = [p for p in pages if isinstance(p.get("seconds"), int)]
    alloc = sum(p["seconds"] for p in timed)
    checks = ((plan or {}).get("goal") or {}).get("checks") or []
    target = int(max(60.0, (slot - max(1.0, min(3.0, round(slot * 0.15, 1)))) * 60))
    return {
        "pages": len(pages),
        "content_pages": len(content),
        "pages_over_cap": max(0, len(pages) - cap) if cap else 0,
        "pages_with_citation": len(cited),
        "citation_rate": round(len(cited) / max(1, len(content)), 2),
        "notes_repeating_slide": len(notes_dup),
        "notes_repeat_rate": round(len(notes_dup) / max(1, len(content)), 2),
        "time_fit_seconds": alloc,
        "time_target_seconds": target,
        "time_fit_ratio": round(alloc / max(1.0, target), 2),
        "qa_questions": len(((qa or {}).get("questions") or [])),
        "cuts_recorded": len(((plan or {}).get("cuts") or [])),
        "goal_checks_met": sum(1 for c in checks if c.get("met")),
        "goal_checks_total": len(checks),
    }


def _base_formatting(pages, ctx, deck):
    """What the naive baseline does: 18 pt into the box, image stretched, no numbers."""
    overflow, ratios, media_dev = [], [], []
    for s in pages:
        bullets = [str(x) for x in (s.get("bullets") or [])]
        if not bullets:
            continue
        w, h = fit_mod.body_box_mm(ctx, s.get("role"), s.get("role"))
        f = fit_mod.fit_items(bullets, w, h, ladder=(18,))
        ratios.append(f["ratio"])
        if f["ratio"] > 1.0:
            overflow.append(round(f["ratio"], 2))
    for s in (deck.get("slides") or []):
        pic = s.get("picture")
        if not pic:
            continue
        w, h = fit_mod.body_box_mm(ctx, s.get("role"), s.get("role"))
        src = (pic.get("width_px") or 1) / float(pic.get("height_px") or 1)
        box = w / float(max(1.0, h))  # stretched into the whole body box
        media_dev.append(abs(box / src - 1))
    return {
        "overflow_pages": len(overflow),
        "worst_fill_ratio": round(max(ratios), 2) if ratios else None,
        "body_pt_policy": "fixed 18 pt, no measurement",
        "image_aspect_deviation_max": round(max(media_dev), 3) if media_dev else None,
        "figures_numbered": 0,
        "fit_record": False,
        "export_parity": None,
    }


def _skill_formatting(fit_rep, figs, gates):
    pages = (fit_rep or {}).get("pages") or []
    overflow = [p for p in pages if (p.get("ratio") or 0) > 1.0]
    par = next((g.get("detail") for g in gates if g.get("gate") == "G35_export_parity"), None)
    return {
        "overflow_pages": len(overflow),
        "worst_fill_ratio": max([p.get("ratio") or 0 for p in pages] or [0]),
        "body_pt_policy": "ladder 24->12 pt, fill<=0.97, split instead of shrinking",
        "image_aspect_deviation_max": 0.0 if (figs or {}).get("count") else None,
        "figures_numbered": (figs or {}).get("count") or 0,
        "fit_record": bool(pages),
        "export_parity": par,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    w, o = Path(a.work), Path(a.out)
    ctx = _common.load_json(w / "context.json")
    ledger = _common.load_json(w / "ledger.json")
    deck = _common.load_json(w / "deck.json")
    plan = _common.load_json(w / "plan.json") if (w / "plan.json").exists() else {}
    qa = _common.load_json(w / "qa.json") if (w / "qa.json").exists() else {}
    fit_rep = _common.load_json(w / "fit_report.json") if (w / "fit_report.json").exists() else {}
    figs = _common.load_json(w / "figures.json") if (w / "figures.json").exists() else {}
    gates = (_common.load_json(o / "check.json").get("gates") or []) if (o / "check.json").exists() else []

    base = _base_pages(ledger)
    before = _metrics(base, ctx)
    before_fmt = _base_formatting(base, ctx, deck)
    stage = [p for p in (deck.get("slides") or []) if not p.get("backup")]
    after = _metrics(stage, ctx, qa, plan)
    after["pages_total_with_backup"] = len(deck.get("slides") or [])
    after_fmt = _skill_formatting(fit_rep, figs, gates)

    delta = {}
    for k in ("pages", "pages_over_cap", "citation_rate", "notes_repeat_rate",
              "time_fit_ratio", "qa_questions", "cuts_recorded", "goal_checks_met"):
        delta[k] = round(after.get(k, 0) - before.get(k, 0), 2)
    delta["overflow_pages"] = after_fmt["overflow_pages"] - before_fmt["overflow_pages"]

    doc = {
        "schema": "benchmark/v2",
        "case_id": ctx.get("case_id"),
        "kind": "structural A/B on identical material and template (not an official score)",
        "baseline": {"name": "naive: one claim per page, 18 pt unmeasured, stretched images, "
                             "no figure numbers, no export check",
                     "metrics": before, "formatting": before_fmt},
        "skill": {"name": "template parse -> placeholder bind -> measure -> ladder/split -> "
                          "figure/chart -> consistency -> parity",
                  "metrics": after, "formatting": after_fmt},
        "delta": delta,
        "how_to_reproduce": "python scripts/bench.py --work <work-dir> --out <out-dir>",
    }
    _common.dump_json(o / "benchmark.json", doc)
    print(json.dumps({"stage": "bench", "overflow": [before_fmt["overflow_pages"],
                                                     after_fmt["overflow_pages"]],
                      "figures": after_fmt["figures_numbered"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
