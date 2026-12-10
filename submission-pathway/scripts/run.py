"""Entry point: one command runs the whole pipeline.

  python scripts/run.py all --input /input --work /app/work --out /app/output
  python scripts/run.py prep|build|check --input ... --work ... --out ...

`all` is stage-by-stage and prints one JSON line per stage, so a partial run is
still inspectable if a later stage fails. Every stage writes its own artefact
before the next one starts.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check import run as run_check                    # noqa: E402
from export import export                             # noqa: E402
from extract import extract                           # noqa: E402
from ingest import normalise                          # noqa: E402
from layout import build as build_layout              # noqa: E402
from result import build as build_result              # noqa: E402
from svg import render as render_svg                  # noqa: E402
from svg_edit import edit_from_context                # noqa: E402


def _log(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def stage_prep(args) -> tuple[dict, dict]:
    ctx = normalise(Path(args.input), Path(args.work))
    _log({"stage": "ingest", "case_id": ctx["case_id"],
          "materials": len(ctx["materials"]), "missing": len(ctx["missing"]),
          "spec": bool(ctx.get("spec"))})
    led = extract(ctx, Path(args.work))
    _log({"stage": "extract", "mode": led["mode"],
          "entities": led["counts"]["entities"],
          "relations": led["counts"]["relations"],
          "isolated": led["counts"]["isolated"]})
    return ctx, led


def stage_build(args, ctx: dict, led: dict) -> dict:
    lay = build_layout(ctx, led, Path(args.work))
    _log({"stage": "layout", "nodes": len(lay["nodes"]),
          "edges": len(lay["edges"]), "bands": len(lay.get("bands", [])),
          "topo_layers": lay.get("topo_layers", 0),
          "canvas_mm": [lay["canvas"]["width_mm"], lay["canvas"]["height_mm"]]})
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    info = render_svg(lay, out / "figure.svg")
    _log({"stage": "svg", "bytes": info["bytes"],
          "text_nodes": info["text_nodes"], "groups": info["groups"]})

    edited = edit_from_context(ctx, out / "figure.svg", out / "figure_edited.svg")
    if edited is not None:
        from _common import dump_json
        dump_json(out / "edit_report.json", edited)
        _log({"stage": "edit", "applied": edited["edits_applied"],
              "rejected": len(edited["edits_rejected"]),
              "bytes_before": edited["bytes_before"],
              "bytes_after": edited["bytes_after"]})

    lay["_export"] = ctx.get("export") or {}
    rep = export(lay, out / "figure.svg", out)
    _log({"stage": "export", "backend": rep.get("backend"),
          "pdf": bool((rep.get("pdf") or {}).get("path")),
          "png": bool((rep.get("png") or {}).get("path"))})
    return lay


def stage_check(args, ctx: dict, led: dict, lay: dict) -> dict:
    res = run_check(ctx, led, lay, Path(args.out) / "figure.svg",
                    Path(args.out), Path(args.work))
    _log({"stage": "check", "verdict": res["verdict"],
          "pass": res["counts"]["pass"], "warn": res["counts"]["warn"],
          "fail": res["counts"]["fail"]})
    return res


def _fallback_result(args, reason: str) -> None:
    """Always leave a parseable result.json, even when the run aborts.

    The evaluator reads result.json regardless of outcome. Writing an honest
    failed record here keeps a broken case inspectable instead of producing
    no artefact at all.
    """
    from _common import dump_json, load_json

    out = Path(args.out)
    try:
        out.mkdir(parents=True, exist_ok=True)
    except Exception:
        return
    ctx = {}
    cand = Path(args.work) / "context.json"
    if cand.exists():
        try:
            ctx = load_json(cand)
        except Exception:
            ctx = {}
    case_id = str(ctx.get("case_id") or "")
    if not case_id:
        try:
            case = load_json(Path(args.input) / "case.json")
            case_id = str(case.get("case_id") or Path(args.input).resolve().name)
        except Exception:
            case_id = Path(args.input).resolve().name
    contract = ctx.get("output_contract") or []
    if isinstance(contract, dict):
        contract = list(contract.keys())
    dump_json(out / "result.json", {
        "case_id": case_id,
        "status": "failed",
        "status_reason": "run aborted before artefacts were produced: %s" % reason,
        "figure": {},
        "output_contract": {k: None for k in contract},
        "output_contract_map": [{"field": k, "artifact": None,
                                 "status": "unmapped",
                                 "detail": "run aborted: %s" % reason}
                                for k in contract],
        "artifacts": [],
        "counts": {"entities": 0, "relations": 0, "compartments": 0},
        "verification": {"verdict": "failed", "gates": [],
                         "detail": "no figure produced; see status_reason"},
        "sources": {},
        "uncertainty": ["run aborted: %s" % reason],
        "unmapped_contract_fields": list(contract),
        "produced_by": "pathway-editor skill failure path (run.py)",
    })


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", nargs="?", default="all",
                    choices=["prep", "build", "check", "all"])
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    args = ap.parse_args()

    Path(args.work).mkdir(parents=True, exist_ok=True)
    Path(args.out).mkdir(parents=True, exist_ok=True)

    try:
        if args.stage == "prep":
            stage_prep(args)
            return 0
        if args.stage == "build":
            from _common import load_json
            ctx = load_json(Path(args.work) / "context.json")
            led = load_json(Path(args.work) / "ledger.json")
            stage_build(args, ctx, led)
            return 0
        if args.stage == "check":
            from _common import load_json
            ctx = load_json(Path(args.work) / "context.json")
            led = load_json(Path(args.work) / "ledger.json")
            lay = load_json(Path(args.work) / "layout.json")
            stage_check(args, ctx, led, lay)
            return 0

        ctx, led = stage_prep(args)
        lay = stage_build(args, ctx, led)
        chk = stage_check(args, ctx, led, lay)
        res = build_result(ctx, led, lay, chk, Path(args.out), Path(args.work))
        _log({"stage": "result", "status": res["status"],
              "artifacts": len(res["artifacts"]),
              "unmapped": len(res["unmapped_contract_fields"]),
              "uncertainty": len(res["uncertainty"])})
        return 0 if res["status"] != "failed" else 1
    except SystemExit as exc:
        _log({"stage": "abort", "error": str(exc)})
        _fallback_result(args, str(exc))
        return 1
    except Exception:
        tb = traceback.format_exc()[-2000:]
        _log({"stage": "error", "traceback": tb})
        _fallback_result(args, tb.strip().splitlines()[-1] if tb.strip() else "unknown error")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
