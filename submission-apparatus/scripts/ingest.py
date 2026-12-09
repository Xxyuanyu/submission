"""Stage 1 - ingest: normalise the case directory into a self-contained context.

Reads, in order of preference:
  <input>/case.json          required entry point
  <input>/<material files>   prose / markdown / txt / csv as declared
  <input>/graph.json         optional explicit node-edge spec (authoritative)

Nothing is guessed. Every path that cannot be resolved is recorded in
`context.missing` together with the field that referenced it.
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import subprocess
from pathlib import Path

from _common import dump_json, load_json, read_text, slug

TEXT_EXT = (".md", ".markdown", ".txt", ".text", ".rst")


def _pdf_text(p: Path) -> str | None:
    """Best-effort PDF text extraction; never fabricate a line if it fails."""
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


def _resolve(base: Path, ref: str) -> Path | None:
    """Resolve a declared reference without escaping the case directory."""
    if not ref:
        return None
    cand = (base / ref).resolve()
    try:
        cand.relative_to(base.resolve())
    except ValueError:
        return None
    return cand if cand.is_file() else None


def _load_materials(base: Path, refs: list[str]) -> tuple[list[dict], list[str]]:
    mats, missing = [], []
    for ref in refs:
        p = _resolve(base, ref)
        if p is None:
            missing.append({"kind": "material", "ref": ref,
                            "detail": "declared material not found under the case directory"})
            continue
        if p.suffix.lower() in TEXT_EXT:
            text = read_text(p)
            mats.append({"ref": ref, "kind": "text", "path": str(p.name),
                         "name": p.name, "chars": len(text), "text": text})
        elif p.suffix.lower() == ".csv":
            raw = read_text(p)
            rows = list(csv.DictReader(io.StringIO(raw)))
            header = list(rows[0].keys()) if rows else []
            mats.append({"ref": ref, "kind": "table", "path": str(p.name),
                         "name": p.name, "chars": len(raw), "header": header,
                         "rows": rows, "raw": raw, "text": raw})
        elif p.suffix.lower() == ".json":
            raw = read_text(p)
            obj = load_json(p)
            mats.append({"ref": ref, "kind": "json", "path": str(p.name),
                         "name": p.name, "chars": len(raw), "object": obj,
                         "text": json.dumps(obj, ensure_ascii=False, indent=2)})
        elif p.suffix.lower() == ".pdf":
            text = _pdf_text(p)
            if text:
                mats.append({"ref": ref, "kind": "pdf_text", "path": str(p.name),
                             "name": p.name, "chars": len(text), "text": text,
                             "detail": "extracted PDF text layer"})
            else:
                missing.append({"kind": "material", "ref": ref,
                                "detail": "pdf text layer unavailable; install "
                                          "pdftotext/pypdf or supply a text material"})
        else:
            missing.append({"kind": "material", "ref": ref,
                            "detail": "unsupported material type %s" % p.suffix})
    return mats, missing


def _fold_soft_wraps(text: str) -> str:
    """Join wrapped lines inside a paragraph, keep paragraph breaks.

    Prose extracted from PDF/Markdown is line-wrapped at arbitrary widths.
    Grounding must compare against one canonical text, so a single newline
    becomes a space while a blank line stays a paragraph boundary.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Markdown headings are structural, not source sentences: drop them so a
    # title never gets folded into the first prose sentence as a fake entity.
    lines = [ln for ln in text.split("\n") if not re.match(r"^\s*#{1,6}\s", ln)]
    text = "\n".join(lines)
    out = []
    for block in re.split(r"\n{2,}", text):
        out.append(re.sub(r"[ \t]*\n[ \t]*", " ", block).strip())
    return "\n".join(b for b in out if b)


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

    # Materials may be declared as a single path, a list, or a dict of roles.
    refs: list[str] = []
    decl = case.get("material") or case.get("materials") or case.get("sources") or []
    if isinstance(decl, str):
        refs = [decl]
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
    for extra in ("data", "table", "tables", "figure_data"):
        v = case.get(extra)
        if isinstance(v, str):
            refs.append(v)
        elif isinstance(v, list):
            refs.extend([x for x in v if isinstance(x, str)])
        elif isinstance(v, dict):
            for key in ("file", "path", "ref"):
                if v.get(key):
                    refs.append(str(v[key]))

    # Deterministic de-duplication, original order preserved.
    seen, ordered = set(), []
    for r in refs:
        if r and r not in seen:
            seen.add(r)
            ordered.append(r)

    mats, missing = _load_materials(input_dir, ordered)

    # Inline source text is allowed so a minimal example needs only case.json.
    inline = case.get("material_text") or case.get("source_text") or case.get("text")
    if isinstance(inline, (list, tuple)):
        inline = "\n".join(str(x) for x in inline)
    if inline:
        mats.append({"ref": "inline://case.json", "kind": "inline_text",
                     "path": "case.json", "name": "case.json",
                     "chars": len(str(inline)), "text": str(inline)})

    # An explicit spec wins over any extraction; it is still grounding-checked.
    # For this topic the spec can also be expressed as components/connections,
    # steps/flows, or stages/milestones without a graph.json wrapper.
    spec = case.get("graph") or case.get("diagram") or case.get("spec")
    if spec is None and any(case.get(k) for k in
                            ("components", "connections", "steps", "flows",
                             "stages", "zones", "milestones")):
        spec = {k: case.get(k) for k in
                ("components", "connections", "steps", "flows",
                 "stages", "zones", "milestones") if case.get(k)}
    spec_path = (case.get("graph_file") or case.get("diagram_file")
                 or case.get("spec_file") or case.get("components_file")
                 or case.get("workflow_file"))
    if spec_path:
        p = _resolve(input_dir, str(spec_path))
        if p is None:
            missing.append({"kind": "spec", "ref": str(spec_path),
                            "detail": "declared graph spec not found"})
        else:
            spec = load_json(p)
    if spec is None:
        p = _resolve(input_dir, "graph.json")
        if p is not None:
            spec = load_json(p)

    ctx = {
        "schema": "diagram-context/v1",
        "case_id": case_id,
        "slug": slug(case_id),
        "task": task,
        "figure": {
            "id": str(case.get("figure_id") or "Figure 1"),
            "kind": str(case.get("figure_kind") or "relationship_schematic"),
            "caption": str(case.get("caption") or ""),
            "panels": int(case.get("panels") or 1),
        },
        "canvas": case.get("canvas") or {},
        "export": case.get("export") or {},
        "style": case.get("style") or {},
        "output_contract": case.get("output_contract") or [],
        "labels": case.get("labels") or {},
        "edits": case.get("edits") or [],
        # Biological pathway specific, all optional and honestly defaulted.
        "species": str(case.get("species") or ""),
        "compartments": case.get("compartments") or [],
        # Apparatus/route topic: ordered work zones and numbered steps.
        "zones": (case.get("zones") or case.get("stages")
                  or case.get("compartments") or []),
        "components": case.get("components") or [],
        "connections": case.get("connections") or [],
        "steps": case.get("steps") or [],
        "flows": case.get("flows") or [],
        "milestones": case.get("milestones") or [],
        "encoding": case.get("encoding") or {},
        "naming_rules": case.get("naming_rules") or {},
        "aliases": case.get("aliases") or {},
        "declarations": case.get("declarations") or {},
        "materials": mats,
        "spec": spec,
        "missing": missing,
        "source_text": _fold_soft_wraps(
            "\n".join(m.get("text", "") for m in mats)),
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
    print('{"stage": "ingest", "case_id": "%s", "materials": %d, "missing": %d}'
          % (c["case_id"], len(c["materials"]), len(c["missing"])))
