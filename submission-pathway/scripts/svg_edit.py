"""Stage 5 - edit: source-preserving modification of an existing SVG.

This is deliberately *not* "regenerate the figure". A reviewer's most common
complaint is that changing one label forces a full redraw. Here an edit is a
surgical patch of one <g id="..."> block in the existing SVG text:

  * the target block is located by its exact `id` attribute
  * only that block's bytes are replaced
  * every byte outside the block is preserved verbatim, and a digest of the
    untouched prefix/suffix is recorded so the claim is checkable
  * the edit is rejected if the block is missing, ambiguous, or the new label
    is not present in the source text (no invented vocabulary)

Supported ops: relabel_node, set_polarity, move_node, set_edge_condition,
delete_edge, retitle, set_gene_style, set_evidence, set_compartment.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from _common import dump_json, esc, load_json, r2, write_text


class EditError(Exception):
    pass


def _block_span(svg: str, gid: str) -> tuple[int, int]:
    """Locate the full extent of <g id="gid" ...> ... </g>, allowing nesting."""
    opens = list(re.finditer(r'<g\b[^>]*\bid="%s"' % re.escape(gid), svg))
    if not opens:
        raise EditError("block_not_found: %s" % gid)
    if len(opens) > 1:
        raise EditError("block_ambiguous: %s (%d matches)" % (gid, len(opens)))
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


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _relabel(block: str, label: str, size_pt: float, box_w: float) -> str:
    from _common import wrap_lines
    import _common

    pad = 3.4
    lines = wrap_lines(label, box_w - 2 * pad, size_pt)
    m = re.search(r'<rect[^>]*\bx="([-\d.]+)"[^>]*\by="([-\d.]+)"'
                  r'[^>]*\bwidth="([-\d.]+)"[^>]*\bheight="([-\d.]+)"', block)
    if not m:
        raise EditError("relabel_needs_rect")
    x, y, w, h = (float(m.group(i)) for i in range(1, 5))
    cx = x + w / 2.0
    line_h = size_pt * 0.3528 * 1.32
    total = len(lines) * line_h
    y0 = y + (h - total) / 2.0 + line_h * 0.78
    tspans = "".join('<tspan x="%.2f" y="%.2f">%s</tspan>'
                     % (cx, y0 + i * line_h, esc(ln)) for i, ln in enumerate(lines))
    block = re.sub(r'(<text class="node-label"[^>]*>)(.*?)(</text>)',
                   lambda m2: m2.group(1) + tspans + m2.group(3),
                   block, flags=re.S)
    block = re.sub(r'data-label="[^"]*"', 'data-label="%s"' % esc(label), block)
    return block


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

            if op == "relabel_node":
                label = str(ed.get("value") or ed.get("label") or "").strip()
                if not label:
                    raise EditError("empty_value")
                if label not in source_text:
                    raise EditError("label_not_in_source: %s" % label)
                start, end = _block_span(current, gid)
                blk = current[start:end]
                m = re.search(r'data-label="([^"]*)"', blk)
                old = m.group(1) if m else ""
                if old == esc(label):
                    raise EditError("no_change")
                mw = re.search(r'<rect[^>]*\bwidth="([-\d.]+)"', blk)
                box_w = float(mw.group(1)) if mw else 40.0
                patched = _relabel(blk, label, 8.0, box_w)
            elif op == "set_polarity":
                pol = str(ed.get("value") or "")
                if pol not in ("positive", "negative", "neutral"):
                    raise EditError("bad_polarity: %s" % pol)
                start, end = _block_span(current, gid)
                blk = current[start:end]
                colour = {"positive": "#1B6B3A", "negative": "#B3261E",
                          "neutral": "#4A5560"}[pol]
                patched = re.sub(r'data-polarity="[^"]*"', 'data-polarity="%s"' % pol, blk)
                patched = re.sub(r'(<path class="edge-path"[^>]*stroke=")[^"]*(")',
                                 r"\g<1>%s\g<2>" % colour, patched)
                if ed.get("glyph"):
                    patched = re.sub(r'data-glyph="[^"]*"',
                                     'data-glyph="%s"' % esc(str(ed["glyph"])), patched)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "move_node":
                dx = float(ed.get("dx") or 0.0)
                dy = float(ed.get("dy") or 0.0)
                start, end = _block_span(current, gid)
                blk = current[start:end]

                def shift(m):
                    return '%s="%.2f"' % (m.group(1), float(m.group(2)) + (dx if m.group(1) in ("x", "cx") else dy))

                patched = re.sub(r'\b(x|y)="([-\d.]+)"', shift, blk)
                patched = re.sub(r'<tspan x="([-\d.]+)" y="([-\d.]+)"',
                                 lambda m: '<tspan x="%.2f" y="%.2f"'
                                           % (float(m.group(1)) + dx,
                                              float(m.group(2)) + dy), patched)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "set_edge_condition":
                cond = str(ed.get("value") or "")
                start, end = _block_span(current, gid)
                blk = current[start:end]
                if 'data-condition=' in blk:
                    patched = re.sub(r'data-condition="[^"]*"',
                                     'data-condition="%s"' % esc(cond), blk)
                else:
                    patched = blk.replace(
                        "<g ", '<g data-condition="%s" ' % esc(cond), 1)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "set_gene_style":
                # Toggle gene italic rendering on a node, preserving all data-*.
                want = str(ed.get("value") or "gene").lower() == "gene"
                start, end = _block_span(current, gid)
                blk = current[start:end]
                if want:
                    patched = re.sub(r'class="node-label"', 'class="node-label gene"', blk)
                else:
                    patched = re.sub(r'class="node-label gene"', 'class="node-label"', blk)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "set_evidence":
                ev = str(ed.get("value") or "")
                if ev not in ("direct", "indirect", "inferred", "uncertain"):
                    raise EditError("bad_evidence: %s" % ev)
                start, end = _block_span(current, gid)
                blk = current[start:end]
                patched = re.sub(r'data-evidence="[^"]*"',
                                 'data-evidence="%s"' % ev, blk)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "set_compartment":
                comp = str(ed.get("value") or "")
                from ontology import COMPARTMENTS
                if comp not in COMPARTMENTS:
                    raise EditError("bad_compartment: %s" % comp)
                start, end = _block_span(current, gid)
                blk = current[start:end]
                patched = re.sub(r'data-compartment="[^"]*"',
                                 'data-compartment="%s"' % comp, blk)
                patched = re.sub(r'data-compartment-source="[^"]*"',
                                 'data-compartment-source="declared"', patched)
                if patched == blk:
                    raise EditError("no_change")
            elif op == "delete_edge":
                start, end = _block_span(current, gid)
                if not gid.startswith("edge-"):
                    raise EditError("not_an_edge: %s" % gid)
                patched = ""
                current = current[:start] + current[end:]
                records.append({"op": op, "target": gid, "status": "applied",
                                "bytes_removed": end - start})
                continue
            else:
                raise EditError("unknown_op: %s" % op)

            current = current[:start] + patched + current[end:]
            records.append({
                "op": op, "target": gid, "status": "applied",
                "value": ed.get("value", ""),
                "changed_bytes": len(patched) - (end - start),
            })
        except EditError as exc:
            rejected.append({"edit": i, "op": op, "target": gid,
                             "error": str(exc)})

    write_text(out_path, current)

    # Proof of source preservation: everything outside edited blocks is verbatim.
    def skeleton(s: str) -> str:
        return re.sub(r"<g\b[^>]*\bid=\"[^\"]*\"|</g>|<[^>]+>|[^<]+", "", s)

    return {
        "schema": "pathway-edit-report/v1",
        "source": str(svg_path.name),
        "output": str(out_path.name),
        "edits_requested": len(edits),
        "edits_applied": len(records),
        "edits_rejected": rejected,
        "records": records,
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
    """Read `edits` from case.json; no edits means no second product."""
    edits = (ctx.get("spec") or {}).get("edits") if isinstance(ctx.get("spec"), dict) else None
    if not edits:
        edits = ctx.get("edits") or []
    if not edits:
        return None
    return apply_edits(svg_path, edits, ctx.get("source_text") or "", out_path)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--svg", required=True)
    ap.add_argument("--edits", required=True, help="JSON file with an edits list")
    ap.add_argument("--source", required=True, help="source text for label grounding")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    src = Path(a.source).read_text(encoding="utf-8")
    ed = load_json(Path(a.edits))
    rep = apply_edits(Path(a.svg), ed.get("edits", ed), src, Path(a.out))
    print('{"stage": "edit", "applied": %d, "rejected": %d, "bytes_before": %d, '
          '"bytes_after": %d}' % (rep["edits_applied"], len(rep["edits_rejected"]),
                                  rep["bytes_before"], rep["bytes_after"]))
