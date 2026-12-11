"""Stage 8 - result.json: honest, contract-compliant summary."""
from __future__ import annotations

from pathlib import Path

from _common import dump_json, load_json

FIELD_MAP = {
    "editable_presentation": "presentation.pptx",
    "editable_source": "presentation.pptx",
    "presentation": "presentation.pptx",
    "slides": "deck.json",
    "slide_structure": "deck.json",
    "deck": "deck.json",
    "evidence_map": "sources.json",
    "evidence_mapping": "sources.json",
    "sources": "sources.json",
    "speaker_notes": "presentation.pptx",
    "notes": "presentation.pptx",
    "script": "talk_script.md",
    "talk_script": "talk_script.md",
    "render": "deck.pdf",
    "preview": "deck-preview.png",
    "pdf": "deck.pdf",
    "export_report": "export_report.json",
    "change_log": "change_log.json",
    "result": "result.json",
    "narrative_plan": "plan.json",
    "talk_plan": "plan.json",
    "plan": "plan.json",
    "qa_prep": "qa.json",
    "qa": "qa.json",
    "audience_profile": "plan.json",
    "time_budget": "plan.json",
    "cuts": "plan.json",
    "fit_report": "fit_report.json",
    "layout_fit": "fit_report.json",
    "figure_registry": "figures.json",
    "figures": "figures.json",
    "template_map": "result.json",
}

_WORK_HINT: dict = {}


def _template_record(ctx: dict) -> dict | None:
    """What real template the deck inherited from, and what it declared."""
    path = ctx.get("template_path")
    if not path:
        return None
    info = ctx.get("template_info") or {}
    sz = info.get("slide_size") or {}
    return {
        "file": ctx.get("template_name"),
        "slide_size_emu": sz,
        "theme_colors": (info.get("theme") or {}).get("colors") or {},
        "theme_fonts": (info.get("theme") or {}).get("fonts") or {},
        "layouts": [l.get("name") for l in (info.get("layouts") or [])],
        "masters": len(info.get("masters") or []),
        "template_valid": bool(info.get("valid")),
    }


def _page_diff_record(out: Path) -> dict | None:
    """Per-page before/after diff when a starting deck was adapted."""
    out = Path(out)
    candidates = [out / "page_edits.json", out.parent / "page_edits.json"]
    if _WORK_HINT.get("dir"):
        candidates.insert(0, Path(_WORK_HINT["dir"]) / "page_edits.json")
    p = next((c for c in candidates if c.exists()), None)
    if p is None:
        return None
    info = load_json(p)
    return {
        "source_deck": info.get("source"),
        "slides_total": info.get("slides_total"),
        "edits_applied": info.get("edits_applied"),
        "edits_rejected": info.get("edits_rejected"),
        "master_layout_theme_preserved": info.get("master_layout_theme_preserved"),
        "pages": [{"page": d["page"], "mode": d["mode"],
                   "before": d["before"], "after": d["after"],
                   "changed_runs": d.get("changed_runs")}
                  for d in (info.get("per_page_diff") or [])],
    }


def _plan_record(work: Path) -> dict | None:
    p = work / "plan.json"
    if not p.exists():
        return None
    plan = load_json(p)
    t = plan.get("time") or {}
    g = plan.get("goal") or {}
    a = plan.get("audience") or {}
    return {
        "goal_type": g.get("type"),
        "goal_statement": g.get("statement"),
        "checks_met": g.get("checks_met"),
        "checks_total": g.get("checks_total"),
        "checks": g.get("checks"),
        "audience": {"label": a.get("label"), "prior_knowledge": a.get("prior_knowledge"),
                     "care_about": a.get("care_about"), "evidence_depth": a.get("evidence_depth"),
                     "background_budget": a.get("background_budget")},
        "time": {"total_minutes": t.get("total_minutes"),
                 "qa_reserve_minutes": t.get("qa_reserve_minutes"),
                 "allocated_seconds": t.get("allocated_seconds"),
                 "actual_slide_count": t.get("actual_slide_count")},
        "beats": [{"beat": s.get("beat"), "role": s.get("role"),
                   "seconds": s.get("seconds"), "claims": len(s.get("claims") or [])}
                  for s in (plan.get("stage") or [])],
        "cuts": plan.get("cuts") or [],
        "cut_count": len(plan.get("cuts") or []),
        "backup_count": len(plan.get("backup_specs") or []),
        "evidence_strength_max": plan.get("evidence_strength_max"),
    }


def _fit_record(work: Path) -> dict | None:
    p = work / "fit_report.json"
    if not p.exists():
        return None
    fit = load_json(p)
    pages = fit.get("pages") or []
    sizes = sorted({p.get("body_pt") for p in pages if p.get("body_pt")})
    ratios = [p.get("ratio") for p in pages if isinstance(p.get("ratio"), (int, float))]
    return {
        "rule": fit.get("rule"),
        "ladder": fit.get("ladder"),
        "min_pt": fit.get("min_pt"),
        "splits": fit.get("splits"),
        "stepped_pages": fit.get("stepped_pages"),
        "body_sizes_used": sizes,
        "max_fill_ratio": round(max(ratios), 2) if ratios else None,
        "pages": [{"page": p.get("page"), "title": p.get("title"),
                   "box_mm": p.get("box_mm"), "title_pt": p.get("title_pt"),
                   "body_pt": p.get("body_pt"), "ratio": p.get("ratio"),
                   "status": p.get("status")} for p in pages],
    }


def _figures_record(work: Path) -> dict | None:
    p = work / "figures.json"
    if not p.exists():
        return None
    reg = load_json(p)
    return {"count": reg.get("count"), "figures": reg.get("figures"),
            "images_available": reg.get("images_available")}


def _qa_record(work: Path) -> dict | None:
    p = work / "qa.json"
    if not p.exists():
        return None
    qa = load_json(p)
    return {
        "counts": qa.get("counts"),
        "questions": [{"id": q.get("id"), "category": q.get("category"),
                       "question": q.get("question"),
                       "answered_on_slide": q.get("answered_on_slide"),
                       "backup_slide": q.get("backup_slide"),
                       "answerable": q.get("answerable")}
                      for q in (qa.get("questions") or [])],
        "unhandled_challenges": qa.get("unhandled_challenges") or [],
        "policy": qa.get("policy"),
    }


def build_result(ctx: dict, deck: dict, check_report: dict, out: Path) -> dict:
    work = Path(ctx.get("_work_dir") or out.parent)
    if ctx.get("_work_dir"):
        _WORK_HINT["dir"] = ctx["_work_dir"]
    pptx = out / "presentation.pptx"
    has_pptx = pptx.exists() and pptx.stat().st_size > 1000
    gates = check_report.get("gates") or []
    substantive_fail = [g for g in gates if g["status"] == "fail"]
    warnings = [g for g in gates if g["status"] == "warn"]

    if not has_pptx or (deck.get("slide_count") or 0) < 2 or substantive_fail:
        status = "failed" if not has_pptx else "partial"
        reason = ("no presentation" if not has_pptx else
                  "substantive gate failures: %s" % [g["gate"] for g in substantive_fail])
    elif warnings:
        status = "complete"
        reason = "advisory warnings only: %s" % [g["gate"] for g in warnings]
    else:
        status = "complete"
        reason = "all gates passed"

    contract = ctx.get("output_contract") or []
    artifacts = {}
    adapted = (out / "presentation_edited.pptx").exists() and \
              (ctx.get("mode") == "adapt_deck" or (out / "page_edits.json").exists())
    unmapped_fields = {}
    for f in contract:
        key = f if isinstance(f, str) else (f.get("name") or f.get("field") or "")
        key = str(key).strip()
        target = FIELD_MAP.get(key)
        if adapted and key in ("editable_presentation", "presentation",
                               "speaker_notes", "notes"):
            target = "presentation_edited.pptx"
        if target and ((out / target).exists() or target == "result.json"):
            artifacts[key] = target
        elif not target:
            # The organiser's contract may name a field we have no artefact for.
            # Say so in-band instead of silently dropping the field.
            unmapped_fields[key] = {"available": False,
                                    "note": "no artefact mapped to this contract field; "
                                            "the deck, plan and evidence map are the closest "
                                            "deliverables"}

    plan_rec = _plan_record(work)
    qa_rec = _qa_record(work)
    result = {
        "schema": "result/v2",
        "case_id": ctx.get("case_id"),
        "status": status,
        "status_reason": reason,
        "presentation": (("presentation_edited.pptx" if adapted else "presentation.pptx")
                         if has_pptx else None),
        "slide_count": deck.get("slide_count"),
        "stage_slide_count": deck.get("stage_slide_count"),
        "backup_slide_count": deck.get("backup_count"),
        "audience": deck.get("audience"),
        "time_minutes": deck.get("time_minutes"),
        "goal": (plan_rec or {}).get("goal_statement"),
        "narrative_coverage": deck.get("coverage") or {},
        "plan": plan_rec,
        "qa": qa_rec,
        "formatting": {
            "fit": _fit_record(work),
            "figures": _figures_record(work),
            "parity": next((g.get("detail") for g in gates
                            if g.get("gate") == "G35_export_parity"), None),
            "template_map": _template_record(ctx),
        },
        "artifacts": artifacts,
        "output_contract": contract,
        "unmapped_contract_fields": unmapped_fields,
        "check": {
            "pass": check_report.get("pass"),
            "warn": check_report.get("warn"),
            "fail": check_report.get("fail"),
        },
        "mode": ctx.get("mode") or "build",
        "template": _template_record(ctx),
        "page_diff": _page_diff_record(out),
        "uncertainty": {
            "notes": [
                "Every on-slide claim is grounded to a char span, data cell or figure/table label in sources.json.",
                "Speaker notes are a talk track (purpose / timing / transition), not a copy of the slide text.",
                "Pages cut from the stage are kept as hidden backup pages; the cut list is in plan.json.",
                "PDF/PNG preview backend and effective DPI are recorded in export_report.json.",
            ],
            "missing_inputs": ctx.get("missing") or [],
            "not_measured": list((qa_rec or {}).get("unhandled_challenges") or []),
        },
    }
    for k in unmapped_fields:
        result.setdefault(k, unmapped_fields[k])
    dump_json(out / "result.json", result)
    return result


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    w, o = Path(a.work), Path(a.out)
    ctx = load_json(w / "context.json")
    ctx["_work_dir"] = str(w)
    deck = load_json(w / "deck.json")
    rep = load_json(o / "check.json")
    r = build_result(ctx, deck, rep, o)
    print('{"stage":"result","status":"%s"}' % r["status"])
