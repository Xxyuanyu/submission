"""Entry point: one command runs the whole graphical-abstract pipeline.

  python scripts/run.py all --input /input --work /app/work --out /app/output

Stages emit one JSON line each; every stage persists its artefact before the
next begins, so a partial run stays inspectable. The failure path always
writes a parseable result.json so the evaluator never reads an empty output.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import dump_json                       # noqa: E402
from check import run as run_check                  # noqa: E402
from export import export as run_export             # noqa: E402
from ingest import normalise                        # noqa: E402
from layout import build as build_layout            # noqa: E402
from panels import build as build_panels            # noqa: E402
from result import build as build_result            # noqa: E402
from svg import render as render_svg                # noqa: E402
from svg_edit import edit_from_context              # noqa: E402


def _log(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))


def _fallback_result(args, reason: str) -> None:
    """Always leave a structured, parseable result on the failure path."""
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        contract = []
        case_id = Path(args.input).name
        ctx_path = Path(args.work) / "context.json"
        if ctx_path.exists():
            ctx = json.loads(ctx_path.read_text(encoding="utf-8"))
            contract = ctx.get("output_contract") or []
            case_id = ctx.get("case_id") or case_id
        if isinstance(contract, dict):
            contract = list(contract.keys())
        dump_json(out / "result.json", {
            "case_id": case_id,
            "status": "failed",
            "status_reason": "run aborted: %s" % reason,
            "figure": {"kind": "graphical_abstract", "panels": [], "panel_count": 0},
            "output_contract": {k: None for k in contract},
            "output_contract_map": [
                {"field": k, "artifact": None, "status": "unmapped",
                 "detail": "run aborted: %s" % reason} for k in contract],
            "artifacts": {},
            "counts": {"points": 0, "grounded_points": 0, "data_bars": 0,
                       "empty_panels": 4, "gates_pass": 0, "gates_warn": 0,
                       "gates_fail": 0},
            "verification": {"verdict": "fail", "gates": []},
            "sources": {"panel_points": 0, "data_bars": 0},
            "uncertainty": [{"kind": "run_aborted", "detail": reason}],
            "unmapped_contract_fields": list(contract),
            "produced_by": "graphical-abstract-editor skill",
        })
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", nargs="?", default="all",
                    choices=["prep", "build", "check", "all"])
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    args = ap.parse_args()
    work, out = Path(args.work), Path(args.out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    try:
        ctx = normalise(Path(args.input), work)
        _log({"stage": "ingest", "case_id": ctx["case_id"],
              "materials": len(ctx["materials"]), "missing": len(ctx["missing"])})
        panels = build_panels(ctx, work)
        _log({"stage": "panels", "mode": panels["mode"],
              "points": panels["counts"]["points"],
              "bars": panels["counts"]["data_bars"]})
        lay = build_layout(ctx, panels, {}, work)
        _log({"stage": "layout", "panels": len(lay["panels"]),
              "nodes": len(lay["nodes"]), "edges": len(lay["edges"])})

        if args.stage == "prep":
            return 0

        lay["_export"] = ctx.get("export") or {}
        info = render_svg(lay, out / "figure.svg")
        _log({"stage": "svg", "bytes": info["bytes"],
              "text_nodes": info["text_nodes"]})
        edited = edit_from_context(ctx, out / "figure.svg", out / "figure_edited.svg")
        if edited is not None:
            dump_json(out / "edit_report.json", edited)
            _log({"stage": "edit", "applied": edited["edits_applied"],
                  "rejected": len(edited["edits_rejected"])})
        exp = run_export(lay, out / "figure.svg", out)
        _log({"stage": "export", "backend": exp["backend"],
              "pdf": bool(exp["pdf"].get("path")), "png": bool(exp["png"].get("path"))})

        # Publish structural artefacts before check so contract gates can see
        # the files they validate (G16 reads from out_dir).
        import shutil as _shutil
        for _name in ("panels.json", "layout.json"):
            _src = work / _name
            if _src.exists() and not (out / _name).exists():
                _shutil.copyfile(_src, out / _name)

        if args.stage == "build":
            return 0

        chk = run_check(ctx, panels, lay, out / "figure.svg", out, work)
        # check.json is a deliverable: always publish the freshest result.
        _shutil.copyfile(work / "check.json", out / "check.json")
        _log({"stage": "check", "verdict": chk["verdict"], **chk["counts"]})
        res = build_result(ctx, panels, lay, chk, out, work)
        _log({"stage": "result", "status": res["status"],
              "artifacts": len(res["artifacts"]),
              "unmapped": len(res["unmapped_contract_fields"])})
        return 0 if res["status"] != "failed" else 1
    except SystemExit as exc:
        _log({"stage": "abort", "error": str(exc)})
        _fallback_result(args, "abort: %s" % exc)
        return 1
    except Exception:
        tb = traceback.format_exc()[-2000:]
        _log({"stage": "error", "traceback": tb})
        _fallback_result(args, "exception: %s" % tb.splitlines()[-1][:200])
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
