"""Structural A/B: the same material organised by a naive baseline vs this skill.

The baseline is what an agent without the plan stage produces: every extracted
claim becomes its own page, notes repeat the page, no figure/section citation,
no time budget, no Q&A prep, no cut record. It is computed from the SAME ledger
the skill uses, so the comparison is on identical source material.

This is a structural comparison, not an official score. It exists so the gain
claim can be re-run and checked (see examples/output/benchmark.json).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import _common
from check import _tokens

ROLE_ORDER = ["background", "question", "method", "result", "limitation", "conclusion"]


def _overlap(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def _base_pages(ledger, ctx):
    claims = [c for c in (ledger.get("claims") or []) if str(c.get("text") or "").strip()]
    claims.sort(key=lambda c: ROLE_ORDER.index(c.get("role"))
                if c.get("role") in ROLE_ORDER else 99)
    pages = []
    for c in claims:
        text = str(c.get("text"))
        pages.append({
            "role": c.get("role"),
            "claim": text,
            "bullets": [text],
            "notes": text,                      # baseline: notes = the slide
            "citation": [],
            "seconds": None,
        })
    return pages


def _metrics(pages, ctx, qa=None, plan=None):
    slot = float((ctx.get("constraints") or {}).get("time_minutes") or 10)
    cap = (ctx.get("constraints") or {}).get("max_slides") or (ctx.get("constraints") or {}).get("slide_count")
    try:
        cap = int(cap) if cap else None
    except (TypeError, ValueError):
        cap = None
    content = [p for p in pages if p.get("role") not in ("title", "closing")]
    notes_dup = [p for p in content if p.get("notes") and _overlap(p.get("notes"), " ".join(p.get("bullets") or [])) > 0.5]
    cited = [p for p in content if p.get("citation")]
    timed = [p for p in pages if isinstance(p.get("seconds"), int)]
    alloc = sum(p["seconds"] for p in timed)
    checks = ((plan or {}).get("goal") or {}).get("checks") or []
    return {
        "pages": len(pages),
        "content_pages": len(content),
        "pages_over_cap": max(0, len(pages) - cap) if cap else 0,
        "avg_bullets_per_page": round(sum(len(p.get("bullets") or []) for p in content)
                                      / max(1, len(content)), 2),
        "pages_with_citation": len(cited),
        "citation_rate": round(len(cited) / max(1, len(content)), 2),
        "notes_repeating_slide": len(notes_dup),
        "notes_repeat_rate": round(len(notes_dup) / max(1, len(content)), 2),
        "time_fit_seconds": alloc,
        "time_target_seconds": int(max(60.0, (slot - max(1.0, min(3.0, round(slot * 0.15, 1)))) * 60)),
        "time_fit_ratio": round(alloc / max(1.0, max(60.0, (slot - max(1.0, min(3.0, round(slot * 0.15, 1)))) * 60)), 2),
        "seconds_per_page_max": max([p["seconds"] for p in timed] or [0]),
        "qa_questions": len(((qa or {}).get("questions") or [])),
        "qa_with_page": ((qa or {}).get("counts") or {}).get("with_page", 0),
        "qa_unanswerable_marked": ((qa or {}).get("counts") or {}).get("unanswerable", 0),
        "cuts_recorded": len(((plan or {}).get("cuts") or [])),
        "goal_checks_met": sum(1 for c in checks if c.get("met")),
        "goal_checks_total": len(checks),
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

    base = _base_pages(ledger, ctx)
    before = _metrics(base, ctx)
    stage = [p for p in (deck.get("slides") or []) if not p.get("backup")]
    after = _metrics(stage, ctx, qa, plan)
    after["pages_total_with_backup"] = len(deck.get("slides") or [])

    deltas = {}
    for k in ("pages", "pages_over_cap", "avg_bullets_per_page", "citation_rate",
              "notes_repeat_rate", "time_fit_ratio", "seconds_per_page_max",
              "qa_questions", "qa_with_page", "cuts_recorded", "goal_checks_met"):
        b, f = before.get(k, 0), after.get(k, 0)
        deltas[k] = (round(f - b, 2) if isinstance(b, float) or isinstance(f, float) else f - b)
    doc = {
        "schema": "benchmark/v1",
        "case_id": ctx.get("case_id"),
        "kind": "structural A/B on identical source material (not an official score)",
        "baseline": {"name": "naive: one claim per page, notes = slide text, no citation, no time budget, no Q&A",
                     "metrics": before, "pages_sample": base[:3]},
        "skill": {"name": "plan -> deck -> qa -> gates", "metrics": after},
        "delta": deltas,
        "how_to_reproduce": "python scripts/bench.py --work <work-dir> --out <out-dir>",
    }
    _common.dump_json(o / "benchmark.json", doc)
    print(json.dumps({"stage": "bench", "before_pages": before["pages"],
                      "after_pages": after["pages"],
                      "citation_rate": [before["citation_rate"], after["citation_rate"]]},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
