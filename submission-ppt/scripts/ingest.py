"""Stage 1 - ingest: normalise a case directory into a self-contained context.

Reads /input/case.json plus declared or discovered materials. Materials may be
prose (md/txt), data (csv), structured JSON, or the actual paper as PDF (text
layer extracted best-effort). Presentation constraints and an explicit slide
spec are preserved verbatim. Every unresolved reference is recorded in
`context.missing`; nothing is fabricated.
"""
from __future__ import annotations

import csv
import io
import re
import shutil
import subprocess
from pathlib import Path

from _common import dump_json, load_json, read_text, slug

TEXT_EXT = (".md", ".markdown", ".txt", ".text", ".rst")


def _pdf_text(p: Path):
    exe = shutil.which("pdftotext")
    if exe:
        try:
            proc = subprocess.run([exe, "-layout", "-enc", "UTF-8", str(p), "-"],
                                  capture_output=True, timeout=60)
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout.decode("utf-8", "replace")
        except Exception:
            pass
    for mod in ("pypdf", "PyPDF2", "fitz"):
        try:
            m = __import__(mod)
            if mod == "fitz":
                doc = m.open(str(p))
                return "\n".join(page.get_text() for page in doc)
            reader = m.PdfReader(str(p))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception:
            continue
    return None


def _resolve(base: Path, ref: str):
    if not ref:
        return None
    cand = (base / ref).resolve()
    try:
        cand.relative_to(base.resolve())
    except ValueError:
        return None
    return cand if cand.is_file() else None


def _load_materials(base: Path, refs: list):
    mats, missing = [], []
    for ref in refs:
        p = _resolve(base, ref)
        if p is None:
            missing.append({"kind": "material", "ref": ref,
                            "detail": "declared material not found under the case directory"})
            continue
        ext = p.suffix.lower()
        if ext in TEXT_EXT:
            text = read_text(p)
            mats.append({"ref": ref, "kind": "text", "path": p.name,
                         "name": p.name, "chars": len(text), "text": text})
        elif ext == ".csv":
            raw = read_text(p)
            rows = list(csv.DictReader(io.StringIO(raw)))
            header = list(rows[0].keys()) if rows else []
            mats.append({"ref": ref, "kind": "table", "path": p.name,
                         "name": p.name, "chars": len(raw), "header": header,
                         "rows": rows, "raw": raw})
        elif ext == ".json":
            mats.append({"ref": ref, "kind": "json", "path": p.name,
                         "name": p.name, "chars": len(read_text(p)),
                         "object": load_json(p)})
        elif ext == ".pdf":
            text = _pdf_text(p)
            if text and text.strip():
                mats.append({"ref": ref, "kind": "text", "path": p.name,
                             "name": p.name, "chars": len(text), "text": text,
                             "detail": "extracted PDF text layer"})
            else:
                missing.append({"kind": "material", "ref": ref,
                                "detail": "PDF text layer unavailable; pdftotext/pypdf/fitz "
                                          "not present or the PDF has no text layer"})
        else:
            missing.append({"kind": "material", "ref": ref,
                            "detail": "unsupported material type %s" % ext})
    return mats, missing


def _fold_soft_wraps(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for block in re.split(r"\n{2,}", text):
        out.append(re.sub(r"[ \t]*\n[ \t]*", " ", block).strip())
    return "\n".join(b for b in out if b)


def _refs_from_case(case: dict):
    refs = []
    decl = case.get("material") or case.get("materials") or case.get("sources") or case.get("paper") or []
    if isinstance(decl, str):
        refs.append(decl)
    elif isinstance(decl, list):
        for item in decl:
            if isinstance(item, str):
                refs.append(item)
            elif isinstance(item, dict):
                for key in ("file", "path", "ref", "name"):
                    if item.get(key):
                        refs.append(str(item[key]))
                        break
    elif isinstance(decl, dict):
        for item in decl.values():
            if isinstance(item, str):
                refs.append(item)
            elif isinstance(item, dict) and item.get("file"):
                refs.append(str(item["file"]))
    for extra in ("data", "table", "tables", "figure_data", "template_file"):
        v = case.get(extra)
        if isinstance(v, str):
            refs.append(v)
        elif isinstance(v, list):
            refs.extend([x for x in v if isinstance(x, str)])
        elif isinstance(v, dict):
            for key in ("file", "path", "ref"):
                if v.get(key):
                    refs.append(str(v[key]))
    seen, ordered = set(), []
    for r in refs:
        if r and r not in seen:
            seen.add(r)
            ordered.append(r)
    return ordered


def normalise(input_dir: Path, work_dir: Path) -> dict:
    input_dir = Path(input_dir).resolve()
    work_dir = Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    case_path = _resolve(input_dir, "case.json")
    if case_path is None:
        raise SystemExit("ingest: no case.json in %s" % input_dir)
    case = load_json(case_path)

    case_id = str(case.get("case_id") or input_dir.name)
    task = str(case.get("task") or case.get("instruction") or "")

    mats, missing = _load_materials(input_dir, _refs_from_case(case))

    inline = (case.get("material_text") or case.get("source_text")
              or case.get("paper_text") or case.get("text"))
    if isinstance(inline, (list, tuple)):
        inline = "\n".join(str(x) for x in inline)
    if inline and str(inline).strip():
        mats.append({"ref": "inline://case.json", "kind": "text",
                     "name": "case.json", "chars": len(str(inline)),
                     "text": str(inline), "detail": "inline material from case.json"})

    for key in ("data_rows", "table_rows", "data"):
        dv = case.get(key)
        if isinstance(dv, list) and dv and isinstance(dv[0], dict):
            header = list(dv[0].keys())
            mats.append({"ref": "inline://case.json#%s" % key, "kind": "table",
                         "name": "case.json", "chars": 0, "header": header,
                         "rows": dv, "raw": "", "detail": "inline table from case.json"})
            break

    if not mats and not inline:
        for cand in sorted(input_dir.iterdir()):
            if (not cand.is_file() or cand.name == "case.json"
                    or cand.name.lower().startswith("task")):
                continue
            ext = cand.suffix.lower()
            if ext in TEXT_EXT:
                txt = read_text(cand)
                mats.append({"ref": cand.name, "kind": "text", "path": cand.name,
                             "name": cand.name, "chars": len(txt), "text": txt,
                             "detail": "picked up from case directory"})
                break
            if ext == ".pdf":
                txt = _pdf_text(cand)
                if txt and txt.strip():
                    mats.append({"ref": cand.name, "kind": "text", "path": cand.name,
                                 "name": cand.name, "chars": len(txt), "text": txt,
                                 "detail": "picked up PDF text layer"})
                    break
                missing.append({"kind": "material", "ref": cand.name,
                                "detail": "PDF found but no text layer could be extracted"})

    # Presentation constraints (organizer-frozen where present).
    constraints = {
        "audience": case.get("audience") or "",
        "time_minutes": case.get("time_minutes") or case.get("duration_minutes"),
        "slide_count": case.get("slide_count") or case.get("num_slides"),
        "max_slides": case.get("max_slides"),
        "language": case.get("language") or "auto",
        "title": case.get("title") or case.get("deck_title") or "",
        "venue": case.get("venue") or "",
    }
    template = case.get("template") or {}
    if isinstance(template, str):
        template = {"name": template}

    spec = case.get("slides") or case.get("deck") or case.get("spec")
    spec_path = case.get("slides_file") or case.get("deck_file") or case.get("spec_file")
    if spec_path:
        p = _resolve(input_dir, str(spec_path))
        if p is None:
            missing.append({"kind": "spec", "ref": str(spec_path),
                            "detail": "declared slide spec not found"})
        else:
            spec = load_json(p)
    if spec is None:
        p = _resolve(input_dir, "slides.json")
        if p is not None:
            spec = load_json(p)
    if isinstance(spec, dict):
        inner = spec.get("slides") or spec.get("deck")
        if inner is not None:
            spec = inner

    ctx = {
        "schema": "ppt-context/v1",
        "case_id": case_id,
        "slug": slug(case_id),
        "task": task,
        "constraints": constraints,
        "template": template,
        "output_contract": case.get("output_contract") or [],
        "edits": case.get("edits") or [],
        "materials": mats,
        "spec": spec,
        "missing": missing,
        "source_text": _fold_soft_wraps(
            "\n".join(m["text"] for m in mats if m.get("kind") == "text")),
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
    print('{"stage":"ingest","case_id":"%s","materials":%d,"missing":%d}'
          % (c["case_id"], len(c["materials"]), len(c["missing"])))
