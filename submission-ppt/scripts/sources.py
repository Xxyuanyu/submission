"""Build the page-level evidence map (sources.json).

Each deck slide maps to the exact paper figure / table / section / data cell
that supports it. Prose claims cite char spans in the canonical source text;
data claims cite file + column + row. This file is what makes every on-slide
statement independently checkable.
"""
from __future__ import annotations

from pathlib import Path

from _common import dump_json, load_json


def build_sources(ctx: dict, deck: dict, ledger: dict, out_dir: Path) -> dict:
    claims = ledger.get("claims") or []
    by_role = {}
    for c in claims:
        by_role.setdefault(c.get("role"), []).append(c)

    pages = []
    for i, s in enumerate(deck.get("slides") or [], 1):
        role = s.get("role")
        linked = []
        for c in by_role.get(role, [])[:3]:
            if c.get("kind") == "data":
                linked.append({
                    "type": "data_cell",
                    "source_file": c.get("source_file"),
                    "column": c.get("column"),
                    "row": c.get("row"),
                    "value": c.get("value"),
                    "unit": c.get("unit"),
                })
            else:
                linked.append({
                    "type": "text_span",
                    "source_file": c.get("source_file") or "source_text",
                    "char_start": c.get("char_start"),
                    "char_end": c.get("char_end"),
                    "quote": c.get("text"),
                })
        pages.append({
            "page": i,
            "title": s.get("title"),
            "role": role,
            "on_slide_evidence": s.get("evidence") or [],
            "source_links": linked,
            "notes": s.get("notes"),
        })

    doc = {
        "schema": "evidence-map/v1",
        "case_id": ctx.get("case_id"),
        "source_files": [m.get("name") or m.get("ref") for m in ctx.get("materials", [])],
        "missing": ctx.get("missing") or [],
        "pages": pages,
        "unmapped_claim_roles": [r for r in by_role if r not in
                                 ("question", "method", "result", "conclusion",
                                  "limitation", "background")],
    }
    dump_json(out_dir / "sources.json", doc)
    return doc


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    w, o = Path(a.work), Path(a.out)
    build_sources(load_json(w / "context.json"), load_json(w / "deck.json"),
                  load_json(w / "ledger.json"), o)
    print('{"stage":"sources"}')
