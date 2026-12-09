"""Stage 1 - ingest: normalise a case directory into a self-contained context.

Reads case.json (entry point) plus declared materials (CSV/TSV/JSON/Markdown/text)
and an optional explicit chart specification. Nothing is guessed about file
contents: every unresolved declaration is recorded in `context.missing`.

Tolerant of the field spellings a harness may use, because the fixed official
cases are not visible to us. All decisions are recorded, never hidden.
"""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from _common import dump_json, load_json, read_text, slug

TEXT_EXT = (".md", ".markdown", ".txt", ".text", ".rst")
TABLE_EXT = (".csv", ".tsv", ".tab")


def _resolve(base: Path, ref: str) -> Path | None:
    if not ref:
        return None
    p = (base / ref).resolve()
    try:
        p.relative_to(base.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


def _fold_soft_wraps(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for block in re.split(r"\n{2,}", text):
        out.append(re.sub(r"[ \t]*\n[ \t]*", " ", block).strip())
    return "\n".join(b for b in out if b)


def _load_one(base: Path, ref: str) -> tuple[dict | None, dict | None]:
    """Return (material, missing). Never raises on a bad material."""
    p = _resolve(base, ref)
    if p is None:
        return None, {"kind": "material", "ref": ref,
                      "detail": "declared material not found under case directory"}
    ext = p.suffix.lower()
    raw = read_text(p)
    if ext in TEXT_EXT:
        return {"ref": ref, "name": p.name, "kind": "text", "chars": len(raw),
                "text": raw, "raw": raw}, None
    if ext in TABLE_EXT:
        delim = "\t" if ext in (".tsv", ".tab") else ","
        rows = list(csv.reader(io.StringIO(raw), delimiter=delim))
        return {"ref": ref, "name": p.name, "kind": "table", "chars": len(raw),
                "rows_raw": rows, "raw": raw}, None
    if ext == ".json":
        try:
            obj = load_json(p)
        except Exception as exc:
            return None, {"kind": "material", "ref": ref,
                          "detail": "invalid JSON: %s" % str(exc)[:120]}
        return {"ref": ref, "name": p.name, "kind": "json", "chars": len(raw),
                "object": obj, "raw": raw}, None
    return None, {"kind": "material", "ref": ref,
                  "detail": "unsupported material type %s" % ext}


def _refs_from(case: dict) -> list[str]:
    refs: list[str] = []
    decl = (case.get("materials") or case.get("material")
            or case.get("sources") or case.get("files") or [])
    items = decl if isinstance(decl, list) else ([decl] if isinstance(decl, (str, dict)) else [])
    for it in items:
        if isinstance(it, str):
            refs.append(it)
        elif isinstance(it, dict):
            for k in ("file", "path", "ref", "name", "location", "uri"):
                if isinstance(it.get(k), str) and not it[k].startswith("http"):
                    refs.append(it[k]); break
    # Data may be declared separately from prose material.
    for key in ("data", "data_file", "table", "tables", "dataset", "source_data"):
        v = case.get(key)
        if isinstance(v, str):
            refs.append(v)
        elif isinstance(v, list):
            refs += [x for x in v if isinstance(x, str)]
        elif isinstance(v, dict):
            for k in ("file", "path", "ref"):
                if isinstance(v.get(k), str):
                    refs.append(v[k]); break
    seen, ordered = set(), []
    for r in refs:
        if r and r not in seen:
            seen.add(r); ordered.append(r)
    return ordered


def _spec_from(case: dict, base: Path, missing: list) -> dict | None:
    spec = None
    for k in ("chart_spec", "chart", "spec", "graph", "figure_spec"):
        if isinstance(case.get(k), (dict, list)):
            spec = case[k]; break
    for k in ("chart_spec_file", "chart_file", "spec_file", "graph_file"):
        if case.get(k):
            p = _resolve(base, str(case[k]))
            if p is None:
                missing.append({"kind": "spec", "ref": str(case[k]),
                                "detail": "declared spec file not found"})
            else:
                spec = load_json(p)
            break
    if spec is None:
        for name in ("chart.json", "chart_spec.json", "spec.json", "graph.json"):
            p = _resolve(base, name)
            if p is not None:
                spec = load_json(p); break
    return spec


def normalise(input_dir: Path, work_dir: Path) -> dict:
    input_dir, work_dir = Path(input_dir).resolve(), Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    case_path = _resolve(input_dir, "case.json")
    if case_path is None:
        raise SystemExit("ingest: no case.json in %s" % input_dir)
    case = load_json(case_path)

    case_id = str(case.get("case_id") or case.get("id") or input_dir.name)
    task = str(case.get("task") or case.get("instruction")
               or case.get("question") or "")

    mats, missing = [], []
    for ref in _refs_from(case):
        mat, miss = _load_one(input_dir, ref)
        (mats if mat else missing).append(mat if mat else miss)

    # Inline tables/rows embedded directly in case.json are first-class inputs.
    inline = []
    for key in ("inline_data", "rows", "values", "table_data"):
        v = case.get(key)
        if isinstance(v, list) and v and isinstance(v[0], (list, dict)):
            inline.append({"ref": "@case.json#" + key, "name": key, "kind": "inline",
                           "rows_raw": v, "chars": len(str(v))})
    mats.extend(inline)

    spec = _spec_from(case, input_dir, missing)
    prose = "\n".join(m["text"] for m in mats if m.get("kind") == "text")
    # Task text is authoritative prose too (axis labels/units often live here).
    source_text = _fold_soft_wraps("\n".join(x for x in (task, prose) if x))

    ctx = {
        "schema": "chart-context/v1",
        "case_id": case_id,
        "slug": slug(case_id),
        "task": task,
        "figure": {
            "id": str(case.get("figure_id") or "Figure 1"),
            "caption": str(case.get("caption") or case.get("title") or ""),
            "panels": int(case.get("panels") or 1),
        },
        "canvas": case.get("canvas") or {},
        "export": case.get("export") or {},
        "style": case.get("style") or {},
        "output_contract": case.get("output_contract") or [],
        "labels": case.get("labels") or {},
        "edits": case.get("edits") or [],
        "materials": mats,
        "spec": spec,
        "missing": missing,
        "source_text": source_text,
        "task_text": task,
    }
    dump_json(work_dir / "context.json", ctx)
    return ctx


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    c = normalise(Path(a.input), Path(a.work))
    print('{"stage":"ingest","case_id":"%s","materials":%d,"missing":%d,"spec":%s}'
          % (c["case_id"], len(c["materials"]), len(c["missing"]),
             "true" if c.get("spec") else "false"))
