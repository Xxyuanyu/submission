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


def run_all(input_dir: Path, work: Path, out: Path):
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    result_json = out / "result.json"

    ctx = ingest.normalise(input_dir, work)
    led = extract.extract(ctx, work)
    dk = deck_mod.build(ctx, led, work)

    # Build the deck spec for the OOXML writer.
    theme = ctx.get("template") or {}
    spec = {
        "title": dk.get("audience") or ctx.get("constraints", {}).get("title") or ctx["case_id"],
        "size": "16:9",
        "theme": {
            "colors": theme.get("colors") or {},
            "fonts": theme.get("fonts") or ["Arial", "Arial"],
        },
        "slides": dk.get("slides") or [],
    }
    mode = ctx.get("mode") or "build"
    build_info = {"mode": mode}
    tpl_path = ctx.get("template_path")
    if mode in ("apply_template", "adapt_deck") and tpl_path:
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

    sources_mod.build_sources(ctx, dk, led, out)

    # Source-preserving edit (skip when the starting deck already supplied it).
    if deck_edits is None:
        edits = ctx.get("edits") or []
        edit_result = edit_mod.apply_edits(out / "presentation.pptx", edits, work, out)
        v = edit_mod.verify_source_preserving(out / "presentation.pptx",
                                              out / "presentation_edited.pptx")
        _common.dump_json(work / "edit_verify.json", v)

    # Determinism check: rebuild to a temp path and compare SHA.
    tmp = work / "_det.pptx"
    if mode in ("apply_template", "adapt_deck") and tpl_path:
        tpl_mod.clone_with_deck(Path(tpl_path), spec, tmp)
    else:
        ooxml.build_pptx(spec, tmp)
    stable = _sha(tmp) == _sha(out / "presentation.pptx")
    tmp.unlink(missing_ok=True)
    _common.dump_json(work / "determinism.json", {"stable": stable})

    export_mod.render(dk, out / "presentation.pptx", work, out)

    rep = check_mod.check(work, out)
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
            dk = deck_mod.build(ctx, led, work)
            print('{"stage":"prep","slides":%d}' % dk["slide_count"])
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
