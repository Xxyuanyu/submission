"""Stage 5b - edit: source-preserving in-place modification of the chart SVG.

Not a redraw. Each edit patches exactly one <g id="..."> block's bytes; every
byte outside it stays verbatim. The edit is rejected when the target is
missing/ambiguous or a new label is not grounded in the source text. Provenance
attributes (data-source-cell/row/column/value) must survive untouched.

Supported ops: retitle, relabel_tick, relabel_axis, recolor_series, move_glyph.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from _common import dump_json, esc, load_json, write_text


class EditError(Exception):
    pass


def _block_span(svg: str, gid: str) -> tuple[int, int]:
    opens = list(re.finditer(r'<g\b[^>]*\bid="%s"' % re.escape(gid), svg))
    if not opens:
        raise EditError("block_not_found: %s" % gid)
    if len(opens) > 1:
        raise EditError("block_ambiguous: %s (%d)" % (gid, len(opens)))
    start = opens[0].start()
    depth = 0
    for m in re.finditer(r"<g\b|</g>", svg[start:]):
        if m.group(0) == "</g>":
            depth -= 1
            if depth == 0:
                return start, start + m.end()
        else:
            depth += 1
    raise EditError("block_unterminated: %s" % gid)


def _patch_text(blk: str, value: str) -> str:
    """Replace the visible text inside a block, preserving all attributes."""
    patched = re.sub(r'(<text[^>]*>)(.*?)(</text>)',
                     lambda m: m.group(1) + esc(value) + m.group(3),
                     blk, count=1, flags=re.S)
    if patched == blk:
        raise EditError("no_text_in_block")
    return patched


def apply_edits(svg_path: Path, edits: list[dict], source_text: str,
                out_path: Path) -> dict:
    original = svg_path.read_text(encoding="utf-8")
    current = original
    records, rejected = [], []

    for i, ed in enumerate(edits, 1):
        op = str(ed.get("op") or ed.get("action") or "")
        gid = str(ed.get("target") or ed.get("id") or "")
        value = str(ed.get("value") or ed.get("text") or "")
        try:
            if op == "retitle":
                start, end = _block_span(current, "layer-title")
                patched = _patch_text(current[start:end], value)
                current = current[:start] + patched + current[end:]
                records.append({"op": op, "target": "layer-title", "value": value,
                                "status": "applied"})
                continue
            if not gid:
                raise EditError("missing_target")

            start, end = _block_span(current, gid)
            blk = current[start:end]
            if op == "relabel_tick":
                if value and value not in source_text:
                    raise EditError("label_not_in_source: %s" % value)
                patched = _patch_text(blk, value)
            elif op == "relabel_axis":
                # Axis label may combine label+unit; require the base label grounded.
                base = value.split("(")[0].strip()
                if base and base not in source_text:
                    raise EditError("axis_label_not_in_source: %s" % base)
                patched = _patch_text(blk, value)
            elif op == "recolor_series":
                if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
                    raise EditError("bad_colour: %s" % value)
                patched = re.sub(r'(fill|stroke)="#[0-9A-Fa-f]{6}"',
                                 lambda m: '%s="%s"' % (m.group(1), value), blk)
                if patched == blk:
                    raise EditError("no_colour_attr")
            elif op == "move_glyph":
                dx = float(ed.get("dx") or 0)
                dy = float(ed.get("dy") or 0)

                def shift(m):
                    key = m.group(1)
                    return '%s="%.2f"' % (key, float(m.group(2))
                                          + (dx if key in ("x", "cx", "x1", "x2") else dy))

                patched = re.sub(r'\b(x|y|cx|cy)="([-\d.]+)"', shift, blk)
                if patched == blk:
                    raise EditError("no_geometry_attr")
            else:
                raise EditError("unknown_op: %s" % op)

            if patched == blk:
                raise EditError("no_change")
            current = current[:start] + patched + current[end:]
            records.append({"op": op, "target": gid, "value": value,
                            "status": "applied",
                            "changed_bytes": len(patched) - (end - start)})
        except EditError as exc:
            rejected.append({"edit": i, "op": op, "target": gid, "error": str(exc)})

    write_text(out_path, current)

    def count(attr: str) -> int:
        return current.count(attr) - original.count(attr)

    return {
        "schema": "chart-edit-report/v1",
        "source": svg_path.name, "output": out_path.name,
        "edits_requested": len(edits), "edits_applied": len(records),
        "edits_rejected": rejected, "records": records,
        "source_sha256": hashlib.sha256(original.encode()).hexdigest(),
        "output_sha256": hashlib.sha256(current.encode()).hexdigest(),
        "bytes_before": len(original.encode()), "bytes_after": len(current.encode()),
        "changed": current != original,
        "provenance_attrs_kept": count("data-source-cell=") == 0,
        "text_still_editable": current.count("<text") >= original.count("<text"),
    }


def edit_from_context(ctx: dict, svg_path: Path, out_path: Path):
    edits = ctx.get("edits") or []
    if not edits and isinstance(ctx.get("spec"), dict):
        edits = ctx["spec"].get("edits") or []
    if not edits:
        return None
    return apply_edits(svg_path, edits, ctx.get("source_text") or "", out_path)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--svg", required=True)
    ap.add_argument("--edits", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rep = apply_edits(Path(a.svg), load_json(Path(a.edits)).get("edits", []),
                      Path(a.source).read_text(encoding="utf-8"), Path(a.out))
    print('{"stage":"edit","applied":%d,"rejected":%d}'
          % (rep["edits_applied"], len(rep["edits_rejected"])))
