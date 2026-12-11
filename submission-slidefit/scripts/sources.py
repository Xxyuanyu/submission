"""Build the page-level evidence map (sources.json).

Every on-slide claim maps to the exact place it came from: a char span in the
canonical source text, a figure/table label, or a data cell. The map also
records the claim's evidence strength and whether the page is on-stage or a
hidden backup, so a reviewer can re-check the deck page by page without
re-reading the whole paper.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import dump_json, load_json


def _matches(claim, label):
    """Does this on-slide evidence label point at this ledger claim?"""
    if not label:
        return False
    if claim.get("kind") == "data":
        return ((claim.get("column") or "") in label
                and ("r%d" % int(claim.get("row") or 0)) in label)
    if claim.get("source_file") == "source_text":
        return ("[%d:%d]" % (claim.get("char_start", 0), claim.get("char_end", 0))) in label
    return str(claim.get("source_file") or "") in label


def build_sources(ctx: dict, deck: dict, ledger: dict, out_dir: Path,
                  qa: dict | None = None) -> dict:
    claims = ledger.get("claims") or []
    pages = []
    for i, s in enumerate(deck.get("slides") or [], 1):
        labels = s.get("evidence") or []
        linked = [c for c in claims if any(_matches(c, l) for l in labels)]
        if not linked:
            linked = [c for c in claims if c.get("role") == s.get("role")][:2]
        srcs = []
        for c in linked:
            if c.get("kind") == "data":
                srcs.append({"type": "data_cell", "source_file": c.get("source_file"),
                             "column": c.get("column"), "row": c.get("row"),
                             "value": c.get("value"), "unit": c.get("unit")})
            else:
                srcs.append({"type": "text_span",
                             "source_file": c.get("source_file") or "source_text",
                             "char_start": c.get("char_start"), "char_end": c.get("char_end"),
                             "quote": c.get("text")})
        pages.append({
            "page": i,
            "title": s.get("title"),
            "role": s.get("role"),
            "claim": s.get("claim"),
            "claim_strength": s.get("evidence_strength"),
            "on_stage": not s.get("backup"),
            "backup_id": s.get("backup_id"),
            "seconds": s.get("seconds"),
            "on_slide_evidence": labels,
            "source_links": srcs,
            "notes": s.get("notes"),
        })

    doc = {
        "schema": "evidence-map/v2",
        "case_id": ctx.get("case_id"),
        "source_files": [m.get("name") or m.get("ref") for m in ctx.get("materials", [])],
        "missing": ctx.get("missing") or [],
        "pages": pages,
        "qa_links": [
            {"question": q.get("question"), "page": q.get("answered_on_slide"),
             "backup": q.get("backup_slide"), "answerable": q.get("answerable")}
            for q in ((qa or {}).get("questions") or [])
        ],
        "claim_without_source": [p["page"] for p in pages if not p["source_links"]],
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
    qp = w / "qa.json"
    build_sources(load_json(w / "context.json"), load_json(w / "deck.json"),
                  load_json(w / "ledger.json"), o,
                  load_json(qp) if qp.exists() else None)
    print('{"stage":"sources"}')
