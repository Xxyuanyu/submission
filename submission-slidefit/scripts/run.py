#!/usr/bin/env python3
"""Paper-to-academic-PPT skill pipeline.

Stages: ingest -> extract -> deck -> build(pptx) -> sources -> edit -> export
        -> check -> result

Runs on Python 3.8+ standard library only. matplotlib is optional (used only
for the preview fallback when no office renderer is present). Any exception
still produces a parseable result.json with status=failed.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common
import ingest
import extract
import plan as plan_mod
import qa as qa_mod
import fit as fit_mod
import media as media_mod
import deck as deck_mod
import ooxml
import sources as sources_mod
import edit as edit_mod
import export as export_mod
import check as check_mod
import result as result_mod
import template as tpl_mod


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fallback(result_json: Path, reason: str):
    result_json.parent.mkdir(parents=True, exist_ok=True)
    _common.dump_json(result_json, {
        "schema": "result/v1",
        "status": "failed",
        "status_reason": "run aborted: %s" % reason,
        "presentation": None,
        "slide_count": 0,
        "check": {"pass": 0, "warn": 0, "fail": 0},
    })


def _hydrate(slides, work: Path):
    """Load picture bytes just before writing; deck.json stays text-only."""
    out = []
    for s in slides:
        pic = s.get("picture")
        if pic and pic.get("file"):
            p = Path(work) / pic["file"]
            if p.exists():
                s = dict(s)
                s["picture"] = dict(pic, data=p.read_bytes())
        out.append(s)
    return out


def _write_script(deck: dict, plan: dict, qa: dict, out: Path):
    """Human-readable talk script: what to say, when, and what backs it."""
    zh = deck.get("language") == "zh"
    lines = []
    g = plan.get("goal") or {}
    a = plan.get("audience") or {}
    t = plan.get("time") or {}
    lines.append("# %s" % ("讲稿与页级映射" if zh else "Talk script and page map"))
    lines.append("")
    lines.append(("**案例**：%s  " % deck.get("case_id")))
    lines.append(("**目标**：%s  " % g.get("statement")))
    lines.append(("**听众**：%s（先验知识：%s）  " % (a.get("label"), a.get("prior_knowledge"))))
    lines.append(("**时长**：%s 分钟，台上 %s 秒，预留问答 %s 分钟；共 %s 页（含 %s 页备用）  "
                  % (t.get("total_minutes"), t.get("allocated_seconds"),
                     t.get("qa_reserve_minutes"), deck.get("slide_count"),
                     deck.get("backup_count"))))
    lines.append("")
    lines.append("| # | %s | %s | %s | %s |" % (
        "时间" if zh else "time", "页面主张" if zh else "claim",
        "怎么讲" if zh else "delivery", "证据" if zh else "evidence"))
    lines.append("|---|---|---|---|---|")
    for i, s in enumerate(deck.get("slides") or [], 1):
        tag = ("(备用)" if zh else "(backup)") if s.get("backup") else ""
        claim = str(s.get("claim") or (s.get("bullets") or [""])[0]).replace("|", "/")
        note = str(s.get("notes") or "").replace("|", "/")
        ev = ", ".join(s.get("evidence") or []) or "-"
        lines.append("| %d%s | %ss | %s | %s | %s |"
                     % (i, tag, s.get("seconds") or 0, claim, note, ev))
    lines.append("")
    lines.append(("## 预判追问与答法" if zh else "## Anticipated questions"))
    lines.append("")
    for q in (qa.get("questions") or []):
        where = ("第 %s 页" % q["answered_on_slide"]) if q.get("answered_on_slide") else "-"
        if q.get("backup_slide"):
            where += " / %s" % q["backup_slide"]
        lines.append("- **%s（%s，%s）** %s" % (q.get("id"), q.get("label"), where,
                                               q.get("question")))
        for p in q.get("answer_points") or []:
            lines.append("  - %s" % p)
        if not q.get("answerable") and q.get("fallback"):
            lines.append("  - %s" % q["fallback"])
    if qa.get("unhandled_challenges"):
        lines.append("")
        lines.append(("## 未覆盖的追问（如实说明）" if zh else "## Uncovered challenges (state honestly)"))
        for u in qa["unhandled_challenges"]:
            lines.append("- %s → %s" % (u.get("challenge"), u.get("why")))
    lines.append("")
    lines.append(("## 从台上剪掉的内容" if zh else "## Cut from the stage"))
    lines.append("")
    for c in (plan.get("cuts") or []):
        dest = ("备用页" if zh else "backup") if c.get("destination") == "backup" else ("不使用" if zh else "omitted")
        lines.append("- %s → %s（%s）" % (c.get("claim"), dest, c.get("why")))
    _common.write_text(out / "talk_script.md", "\n".join(lines) + "\n")


def run_all(input_dir: Path, work: Path, out: Path):
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    result_json = out / "result.json"

    ctx = ingest.normalise(input_dir, work)
    led = extract.extract(ctx, work)
    pln = plan_mod.build(ctx, led, work)
    dk = deck_mod.build(ctx, led, pln, work)
    figs = media_mod.assign(dk, ctx, work, input_dir)
    fdoc = fit_mod.apply(dk, ctx, work)
    qadoc = qa_mod.build(ctx, led, pln, dk, work)
    dk = deck_mod.finalise(dk, pln, qadoc, ctx, work)
    qadoc = qa_mod.attach_backups(qadoc, dk, pln, work)
    pln = plan_mod.finalise(pln, dk, qadoc, work)
    _write_script(dk, pln, qadoc, out)

    # Build the deck spec for the OOXML writer.
    theme = ctx.get("template") or {}
    spec = {
        "title": dk.get("audience") or ctx.get("constraints", {}).get("title") or ctx["case_id"],
        "size": "16:9",
        "theme": {
            "colors": theme.get("colors") or {},
            "fonts": theme.get("fonts") or ["Arial", "Arial"],
        },
        "slides": _hydrate(dk.get("slides") or [], work),
    }
    mode = ctx.get("mode") or "build"
    build_info = {"mode": mode}
    tpl_path = ctx.get("template_path")
    tpl_valid = bool((ctx.get("template_info") or {}).get("valid"))
    if mode in ("apply_template", "adapt_deck") and tpl_path and not tpl_valid:
        build_info["mode"] = "build_invalid_template"
        build_info["template_error"] = (ctx.get("template_info") or {}).get("error")
    if mode in ("apply_template", "adapt_deck") and tpl_path and tpl_valid:
        # Keep the real template's master / layout / theme; append new slides
        # that reference the template's own layouts.
        build_info.update(tpl_mod.clone_with_deck(
            Path(tpl_path), spec, out / "presentation.pptx"))
        build_info["template_name"] = ctx.get("template_name")
        build_info["template_slide_size"] = (ctx.get("template_info") or {}).get("slide_size")
    else:
        manifest = ooxml.build_pptx(spec, out / "presentation.pptx")
        build_info["slides_added"] = manifest.get("slides", len(spec["slides"]))
    _common.dump_json(work / "pptx_manifest.json", build_info)

    # If the case supplies a starting deck AND asks to adapt it, produce the
    # edited copy from that deck so the diff is page-accurate.
    deck_edits = None
    start_deck = ctx.get("start_deck_path")
    ctx["_work_dir"] = str(work)
    if start_deck and (ctx.get("edits") or mode == "adapt_deck"):
        ops = ctx.get("edits") or []
        if ops:
            deck_edits = tpl_mod.apply_page_edits(
                Path(start_deck), ops, out / "presentation_edited.pptx")
            _common.dump_json(work / "page_edits.json", deck_edits)
            # change_log is a contract artefact: record what changed, per page.
            _common.dump_json(out / "change_log.json", {
                "schema": "ppt-change-log/v1",
                "case_id": ctx.get("case_id"),
                "mode": "adapt_deck",
                "source_deck": ctx.get("start_deck_name"),
                "version": 2,
                "edits_applied": deck_edits.get("edits_applied"),
                "edits_rejected": deck_edits.get("edits_rejected"),
                "master_layout_theme_preserved":
                    deck_edits.get("master_layout_theme_preserved"),
                "pages": [{"page": d["page"], "mode": d["mode"],
                           "before": d["before"], "after": d["after"]}
                          for d in (deck_edits.get("per_page_diff") or [])],
            })

    sources_mod.build_sources(ctx, dk, led, out, qadoc)

    # Source-preserving edit (skip when the starting deck already supplied it).
    if deck_edits is None:
        edits = ctx.get("edits") or []
        edit_result = edit_mod.apply_edits(out / "presentation.pptx", edits, work, out)
        v = edit_mod.verify_source_preserving(out / "presentation.pptx",
                                              out / "presentation_edited.pptx")
        _common.dump_json(work / "edit_verify.json", v)

    # Determinism check: rebuild to a temp path and compare SHA.
    tmp = work / "_det.pptx"
    if mode in ("apply_template", "adapt_deck") and tpl_path and tpl_valid:
        tpl_mod.clone_with_deck(Path(tpl_path), spec, tmp)
    else:
        ooxml.build_pptx(spec, tmp)
    stable = _sha(tmp) == _sha(out / "presentation.pptx")
    tmp.unlink(missing_ok=True)
    _common.dump_json(work / "determinism.json", {"stable": stable})

    export_mod.render(dk, out / "presentation.pptx", work, out)

    rep = check_mod.check(work, out)
    # Contract artefacts live next to the deliverable, not only in the work dir.
    for name in ("deck.json", "plan.json", "qa.json", "fit_report.json", "figures.json"):
        src = work / name
        if src.exists():
            shutil.copyfile(src, out / name)
    result_mod.build_result(ctx, dk, rep, out)
    # Ensure check.json in out is authoritative.
    shutil.copyfile(work / "check.json", out / "check.json")
    r = _common.load_json(result_json)
    print('{"stage":"run","status":"%s","slides":%d,"pass":%d,"warn":%d,"fail":%d}'
          % (r.get("status"), dk.get("slide_count") or 0,
             rep["pass"], rep["warn"], rep["fail"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", default="all")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    input_dir, work, out = Path(a.input), Path(a.work), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        if a.command == "all":
            run_all(input_dir, work, out)
        elif a.command == "prep":
            work.mkdir(parents=True, exist_ok=True)
            ctx = ingest.normalise(input_dir, work)
            led = extract.extract(ctx, work)
            pln = plan_mod.build(ctx, led, work)
            dk = deck_mod.build(ctx, led, pln, work)
            print('{"stage":"prep","slides":%d,"beats":%d}' % (dk["slide_count"], len(pln["stage"])))
        else:
            # Already-built artifacts: just re-check / re-result.
            ctx = _common.load_json(work / "context.json")
            dk = _common.load_json(work / "deck.json")
            rep = check_mod.check(work, out)
            result_mod.build_result(ctx, dk, rep, out)
            print('{"stage":"%s","pass":%d,"warn":%d,"fail":%d}'
                  % (a.command, rep["pass"], rep["warn"], rep["fail"]))
    except Exception as e:
        traceback.print_exc()
        _fallback(out / "result.json", "%s: %s" % (type(e).__name__, e))
        sys.exit(1)


if __name__ == "__main__":
    main()
