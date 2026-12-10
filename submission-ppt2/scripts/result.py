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
    "evidence_map": "sources.json",
    "evidence_mapping": "sources.json",
    "sources": "sources.json",
    "speaker_notes": "presentation.pptx",
    "notes": "presentation.pptx",
    "render": "deck.pdf",
    "preview": "deck-preview.png",
    "pdf": "deck.pdf",
    "export_report": "export_report.json",
    "change_log": "change_log.json",
}
ADVISORY = {"G11_preview_png", "G15_determinism"}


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


_WORK_HINT: dict = {}


def _page_diff_record(out: Path) -> dict | None:
    """Per-page before/after diff when a starting deck was adapted.

    Look next to the output dir and in the usual work siblings so the record is
    found whether the caller passes work or out.
    """
    out = Path(out)
    candidates = [out / "page_edits.json", out.parent / "page_edits.json"]
    if ctx_work := _WORK_HINT.get("dir"):
        candidates.insert(0, Path(ctx_work) / "page_edits.json")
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


def build_result(ctx: dict, deck: dict, check_report: dict, out: Path) -> dict:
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
        reason = "advisory warnings only"
    else:
        status = "complete"
        reason = "all gates passed"

    contract = ctx.get("output_contract") or []
    artifacts = {}
    # When the deliverable is an adapted starting deck, the editable artefact
    # the reviewer must open is presentation_edited.pptx, not the rebuilt deck.
    adapted = (out / "presentation_edited.pptx").exists() and \
              (ctx.get("mode") == "adapt_deck" or (out / "page_edits.json").exists())
    for f in contract:
        key = f if isinstance(f, str) else (f.get("name") or f.get("field") or "")
        key = str(key).strip()
        target = FIELD_MAP.get(key)
        if adapted and key in ("editable_presentation", "presentation",
                               "speaker_notes", "notes"):
            target = "presentation_edited.pptx"
        if target and (out / target).exists():
            artifacts[key] = target

    result = {
        "schema": "result/v1",
        "case_id": ctx.get("case_id"),
        "status": status,
        "status_reason": reason,
        "presentation": "presentation.pptx" if has_pptx else None,
        "slide_count": deck.get("slide_count"),
        "audience": deck.get("audience"),
        "time_minutes": deck.get("time_minutes"),
        "narrative_coverage": deck.get("coverage") or {},
        "artifacts": artifacts,
        "output_contract": contract,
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
                "Page-level claims are grounded to char spans / data cells in sources.json.",
                "Speaker notes are generated to explain conditions, not to repeat on-slide text.",
                "PDF/PNG preview backend is recorded in export_report.json.",
            ],
            "missing_inputs": ctx.get("missing") or [],
        },
    }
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
    deck = load_json(w / "deck.json")
    rep = load_json(o / "check.json")
    r = build_result(ctx, deck, rep, o)
    print('{"stage":"result","status":"%s"}' % r["status"])
