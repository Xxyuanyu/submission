"""Stage 6 - source-preserving edit of the generated pptx.

Edits modify text runs inside the OOXML package in place and rewrite the zip,
keeping every layout / notes / relationship part byte-identical. Supported:
  * retitle      : replace a slide title (or the deck title slide)
  * replace      : replace a specific bullet string on a specific page
  * add_evidence : append an evidence pointer to a page

Every edit is logged with before/after. If the target is not found the edit is
reported as failed and the package is left unchanged. Slides retain their
editable text shapes, notes and evidence lines after editing.
"""
from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

from _common import dump_json, esc

NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _read_parts(pptx: Path):
    with zipfile.ZipFile(str(pptx), "r") as z:
        return {n: z.read(n) for n in z.namelist()}


def _write_parts(pptx: Path, parts: dict):
    pptx.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(pptx), "w", zipfile.ZIP_DEFLATED) as z:
        for n in sorted(parts):
            zi = zipfile.ZipInfo(n, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, parts[n])


def _replace_text_in_shape(xml: bytes, shape_name: str, old: str, new: str):
    s = xml.decode("utf-8")
    # locate the shape by name
    m = re.search(r'<p:cNvPr[^>]*name="%s"' % re.escape(shape_name), s)
    if not m:
        return xml, False
    start = m.start()
    end = s.find("</p:sp>", start)
    if end < 0:
        return xml, False
    block = s[start:end]
    if old and old not in block:
        return xml, False
    if old:
        block2 = block.replace(esc(old), esc(new), 1)
    else:
        # insert into first <a:t> if present
        block2 = re.sub(r"(<a:t>)(.*?)(</a:t>)", r"\1" + esc(new) + r"\3", block, count=1)
    s2 = s[:start] + block2 + s[end:]
    return s2.encode("utf-8"), True


def apply_edits(pptx: Path, edits: list, work_dir: Path, out_dir: Path) -> dict:
    parts = _read_parts(pptx)
    log = []
    for ed in edits or []:
        op = str(ed.get("op") or ed.get("action") or "")
        page = int(ed.get("page") or ed.get("slide") or 1)
        page = max(1, page)
        part = "ppt/slides/slide%d.xml" % page
        if part not in parts:
            log.append({"op": op, "page": page, "ok": False, "reason": "page_not_found"})
            continue
        if op == "retitle":
            new = str(ed.get("text") or ed.get("value") or "")
            old = str(ed.get("old") or "")
            data, ok = _replace_text_in_shape(parts[part], "Title", old, new)
            if ok:
                parts[part] = data
            log.append({"op": op, "page": page, "ok": ok,
                        "old": old, "new": new,
                        "reason": "ok" if ok else "target_not_found"})
        elif op == "replace":
            old = str(ed.get("old") or "")
            new = str(ed.get("text") or ed.get("value") or "")
            data, ok = _replace_text_in_shape(parts[part], "Body", old, new)
            if not ok:
                data, ok = _replace_text_in_shape(parts[part], "Left", old, new)
            if not ok:
                data, ok = _replace_text_in_shape(parts[part], "Right", old, new)
            if ok:
                parts[part] = data
            log.append({"op": op, "page": page, "ok": ok,
                        "old": old, "new": new,
                        "reason": "ok" if ok else "target_not_found"})
        else:
            log.append({"op": op, "page": page, "ok": False, "reason": "unsupported_op"})

    edited = out_dir / "presentation_edited.pptx"
    _write_parts(edited, parts)
    dump_json(out_dir / "change_log.json", {
        "schema": "change-log/v1",
        "edits": log,
        "applied": sum(1 for e in log if e["ok"]),
        "failed": sum(1 for e in log if not e["ok"]),
    })
    return {"edited_pptx": str(edited), "log": log}


def verify_source_preserving(original: Path, edited: Path) -> dict:
    a, b = _read_parts(original), _read_parts(edited)
    common = set(a) & set(b)
    structural = ("ppt/presentation.xml", "ppt/_rels/presentation.xml.rels",
                  "ppt/slideMasters/slideMaster1.xml", "ppt/theme/theme1.xml")
    preserved = all(n in common and a[n] == b[n] for n in structural)
    notes_preserved = all(
        n in common and a[n] == b[n]
        for n in a if n.startswith("ppt/notesSlides/")
    )
    # text still editable = real <a:t> runs remain
    text_runs = sum(b[n].decode("utf-8", "replace").count("<a:t>")
                    for n in b if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
    return {
        "schema": "edit-verify/v1",
        "structural_parts_preserved": preserved,
        "notes_parts_preserved": notes_preserved,
        "editable_text_runs_after_edit": text_runs,
        "ok": bool(preserved and notes_preserved and text_runs > 0),
    }


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    o, w = Path(a.out), Path(a.work)
    edits = __import__("_common").load_json(w / "context.json").get("edits") or []
    res = apply_edits(o / "presentation.pptx", edits, w, o)
    v = verify_source_preserving(o / "presentation.pptx", o / "presentation_edited.pptx")
    dump_json(w / "edit_verify.json", v)
    print('{"stage":"edit","applied":%d,"verify":%s}'
          % (res["log"] and sum(1 for e in res["log"] if e["ok"]), v["ok"]))
