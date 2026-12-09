"""Stage 5 - source-preserving SVG edits.

An edit patches one <g id="..."> block in the existing SVG text. Everything
outside that block is byte-identical. Unknown targets, ambiguous ids and
un-grounded replacement labels are rejected with an explicit reason.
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


def _relabel(block: str, label: str, size_pt: float, box_w: float) -> str:
    from _common import wrap_lines
    pad = 3.4
    lines = wrap_lines(label, box_w - 2 * pad, size_pt)
    m = re.search(r'<(?:rect|ellipse)[^>]*\b(?:x|cx)="([-\d.]+)"[^>]*\b(?:y|cy)="([-\d.]+)"'
                  r'[^>]*\b(?:width|rx)="([-\d.]+)"[^>]*\b(?:height|ry)="([-\d.]+)"', block)
    if not m:
        m = re.search(r'<rect[^>]*\bx="([-\d.]+)"[^>]*\by="([-\d.]+)"'
                      r'[^>]*\bwidth="([-\d.]+)"[^>]*\bheight="([-\d.]+)"', block)
    if not m:
        raise EditError("relabel_needs_box")
    x, y, w, h = (float(m.group(i)) for i in range(1, 5))
    if "<ellipse" in block[m.start():m.end()]:
        x, w = x - w, w * 2
        y, h = y - h, h * 2
    cx = x + w / 2.0
    line_h = size_pt * 0.3528 * 1.32
    total = len(lines) * line_h
    y0 = y + (h - total) / 2.0 + line_h * 0.78
    tspans = "".join('<tspan x="%.2f" y="%.2f">%s</tspan>'
                     % (cx, y0 + i * line_h, esc(ln)) for i, ln in enumerate(lines))
    patched = re.sub(r'(<text class="node-label"[^>]*>)(.*?)(</text>)',
                     lambda mm: mm.group(1) + tspans + mm.group(3),
                     block, flags=re.S)
    patched = re.sub(r'data-label="[^"]*"', 'data-label="%s"' % esc(label), patched)
    return patched


def apply_edits(svg_path: Path, edits: list[dict], source_text: str,
                out_path: Path) -> dict:
    original = svg_path.read_text(encoding="utf-8")
    current = original
    records, rejected = [], []

    for i, ed in enumerate(edits, start=1):
        op = ed.get("op") or ed.get("action")
        gid = str(ed.get("target") or ed.get("id") or "")
        try:
            if op == "retitle":
                new = str(ed.get("text") or "")
                if not new:
                    raise EditError("empty_text")
                start, end = _block_span(current, "layer-title")
                blk = current[start:end]
                patched = re.sub(r'(<text class="title"[^>]*>)(.*?)(</text>)',
                                 lambda m: m.group(1) + esc(new) + m.group(3),
                                 blk, flags=re.S)
                if patched == blk:
                    raise EditError("title_text_missing")
                current = current[:start] + patched + current[end:]
                records.append({"op": op, "target": "layer-title",
                                "value": new, "status": "applied"})
                continue
            if not gid:
                raise EditError("missing_target")

            start, end = _block_span(current, gid)
            blk = current[start:end]
            if op == "relabel_node":
                label = str(ed.get("value") or ed.get("label") or "").strip()
                if not label or label not in source_text:
                    raise EditError("label_not_in_source: %s" % label)
                m = re.search(r'data-label="([^"]*)"', blk)
                if (m and m.group(1) == esc(label)):
                    raise EditError("no_change")
                mw = re.search(r'<rect[^>]*\bwidth="([-\d.]+)"', blk)
                box_w = float(mw.group(1)) if mw else 40.0
                patched = _relabel(blk, label, 8.0, box_w)
            elif op == "set_zone":
                zone = str(ed.get("value") or "").strip()
                if not zone:
                    raise EditError("empty_zone")
                patched = re.sub(r'data-zone="[^"]*"',
                                 'data-zone="%s"' % esc(zone), blk)
                patched = re.sub(r'data-zone-source="[^"]*"',
                                 'data-zone-source="declared"', patched)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "set_step_number":
                num = int(ed.get("value") or 0)
                if num <= 0:
                    raise EditError("bad_step_number")
                patched = re.sub(r'data-step="[^"]*"',
                                 'data-step="%d"' % num, blk)
                patched = re.sub(r'(<text class="step-badge"[^>]*>)[^<]*(</text>)',
                                 lambda m: m.group(1) + str(num) + m.group(2),
                                 patched)
                if 'class="step-badge"' not in patched:
                    raise EditError("no_step_badge")
                if patched == blk:
                    raise EditError("no_change")
            elif op == "set_flow_direction":
                value = str(ed.get("value") or "").strip().lower()
                if value not in ("forward", "backward"):
                    raise EditError("bad_direction: %s" % value)
                patched = re.sub(r'data-direction="[^"]*"',
                                 'data-direction="%s"' % value, blk)
                if value == "backward":
                    patched = re.sub(r'data-glyph="[^"]*"',
                                     'data-glyph="loop"', patched)
                    patched = patched.replace("<g ", '<g feedback="true" ', 1)
                else:
                    patched = re.sub(r' data-glyph="loop"',
                                     ' data-glyph="arrow"', patched)
                    patched = patched.replace(' feedback="true"', "", 1)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "set_edge_condition":
                cond = str(ed.get("value") or "")
                if "data-condition=" in blk:
                    patched = re.sub(r'data-condition="[^"]*"',
                                     'data-condition="%s"' % esc(cond), blk)
                else:
                    patched = blk.replace("<g ",
                                          '<g data-condition="%s" ' % esc(cond), 1)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "set_evidence":
                ev = str(ed.get("value") or "")
                if ev not in ("direct", "indirect", "inferred", "uncertain"):
                    raise EditError("bad_evidence: %s" % ev)
                patched = re.sub(r'data-evidence="[^"]*"',
                                 'data-evidence="%s"' % ev, blk)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "move_node":
                dx, dy = float(ed.get("dx") or 0.0), float(ed.get("dy") or 0.0)

                def shift(m):
                    return '%s="%.2f"' % (
                        m.group(1), float(m.group(2)) + (dx if m.group(1) in ("x", "cx") else dy))

                patched = re.sub(r'\b(x|y)="([-\d.]+)"', shift, blk)
                patched = re.sub(r'<tspan x="([-\d.]+)" y="([-\d.]+)"',
                                 lambda m: '<tspan x="%.2f" y="%.2f"'
                                           % (float(m.group(1)) + dx,
                                              float(m.group(2)) + dy), patched)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "delete_edge":
                if not gid.startswith("edge-"):
                    raise EditError("not_an_edge: %s" % gid)
                current = current[:start] + current[end:]
                records.append({"op": op, "target": gid, "status": "applied",
                                "bytes_removed": end - start})
                continue
            else:
                raise EditError("unknown_op: %s" % op)

            current = current[:start] + patched + current[end:]
            records.append({"op": op, "target": gid, "status": "applied",
                            "value": ed.get("value", ""),
                            "changed_bytes": len(patched) - (end - start)})
        except EditError as exc:
            rejected.append({"edit": i, "op": op, "target": gid,
                             "error": str(exc)})

    write_text(out_path, current)
    return {
        "schema": "apparatus-edit-report/v1",
        "source": svg_path.name, "output": out_path.name,
        "edits_requested": len(edits), "edits_applied": len(records),
        "edits_rejected": rejected, "records": records,
        "source_sha256": hashlib.sha256(original.encode("utf-8")).hexdigest(),
        "output_sha256": hashlib.sha256(current.encode("utf-8")).hexdigest(),
        "changed": current != original,
        "bytes_before": len(original.encode("utf-8")),
        "bytes_after": len(current.encode("utf-8")),
        "provenance_attrs_kept": current.count("data-entity-id")
                                 == original.count("data-entity-id"),
        "text_still_editable": current.count("<text") >= original.count("<text"),
    }


def edit_from_context(ctx: dict, svg_path: Path, out_path: Path) -> dict | None:
    edits = (ctx.get("spec") or {}).get("edits") \
        if isinstance(ctx.get("spec"), dict) else None
    if not edits:
        edits = ctx.get("edits") or []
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
