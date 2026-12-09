"""Entry point: one command runs the whole chart pipeline.

  python scripts/run.py all --input /input --work /app/work --out /app/output

Stages emit one JSON line each; every stage persists its artefact before the
next begins, so a partial run stays inspectable.
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from annotation import audit as run_annotation          # noqa: E402
from chart import build as build_chart                  # noqa: E402
from check import run as run_check                      # noqa: E402
from data import build as build_data                    # noqa: E402
from export import export as run_export                 # noqa: E402
from ingest import normalise                            # noqa: E402
from result import build as build_result                # noqa: E402
from spec import build as build_spec                    # noqa: E402
from svg import render as render_svg                    # noqa: E402
from svg_edit import edit_from_context                  # noqa: E402


def _log(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))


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
        data = build_data(ctx, work)
        _log({"stage": "data", "tables": data["counts"]["tables"],
              "cells": data["counts"]["cells"], "issues": len(data["issues"])})
        spec = build_spec(ctx, data, work)
        _log({"stage": "spec", "type": spec["type"], "series": len(spec["series"]),
              "inferred": spec["inference_used"]})
        model = build_chart(ctx, data, spec, work)
        _log({"stage": "chart", "type": model["type"], "glyphs": len(model["glyphs"]),
              "mapped_cells": len(model["reverse"]), "empty": model["empty"]})

        if args.stage == "prep":
            return 0

        model["_export"] = ctx.get("export") or {}
        info = render_svg(model, out / "figure.svg")
        _log({"stage": "svg", "glyphs": info["glyphs"],
              "text_nodes": info["text_nodes"], "provenance": info["provenance_attrs"]})
        edited = edit_from_context(ctx, out / "figure.svg", out / "figure_edited.svg")
        if edited is not None:
            dump_json_local = __import__("_common", fromlist=["dump_json"]).dump_json
            dump_json_local(out / "edit_report.json", edited)
            _log({"stage": "edit", "applied": edited["edits_applied"],
                  "rejected": len(edited["edits_rejected"])})
        exp = run_export(model, out)
        _log({"stage": "export", "backend": exp["backend"],
              "pdf": bool(exp["pdf"].get("path")), "png": bool(exp["png"].get("path"))})

        ann = run_annotation(model, data, spec, ctx)
        dump_json_local = __import__("_common", fromlist=["dump_json"]).dump_json
        dump_json_local(work / "annotation.json", ann)
        _log({"stage": "annotation", **ann["counts"]})

        if args.stage == "build":
            return 0

        chk = run_check(ctx, model, data, spec, ann, out / "figure.svg", out, work)
        _log({"stage": "check", "verdict": chk["verdict"], **chk["counts"]})
        res = build_result(ctx, data, spec, model, ann, chk, out, work)
        _log({"stage": "result", "status": res["status"],
              "artifacts": len(res["artifacts"]),
              "unmapped": len(res["unmapped_contract_fields"]),
              "uncertainty": len(res["uncertainty"])})
        return 0 if res["status"] != "failed" else 1
    except SystemExit as exc:
        _log({"stage": "abort", "error": str(exc)})
        return 1
    except Exception:
        _log({"stage": "error", "traceback": traceback.format_exc()[-2000:]})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
