"""Stage 2 - data: parse raw materials into typed, source-traceable tables.

Every cell keeps its origin: source file, 1-based data row, column name, and the
verbatim raw token. A numeric parse is a *view* over the raw token, never a
replacement: if a token cannot be parsed it is recorded as missing, not fixed.

Unit is extracted from a column header when present, e.g. `OD600 (a.u.)` ->
unit `a.u.`. Nothing is invented: a header without a unit has unit "".
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from _common import dump_json, load_json, r2

NUM_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")
UNIT_RE = re.compile(r"[\(\[（]\s*([^)\]）]{1,24})\s*[\) \]）]\s*$")


def _num(token: str):
    t = token.strip().replace("\u2212", "-").replace(",", "")
    t = t.replace("\u00a0", "")
    if NUM_RE.match(t):
        try:
            v = float(t)
            return v if v == v and abs(v) != float("inf") else None
        except ValueError:
            return None
    return None


def _split_unit(header: str) -> tuple[str, str]:
    h = header.strip()
    m = UNIT_RE.search(h)
    if m:
        unit = m.group(1).strip()
        name = h[:m.start()].strip()
        return (name or header.strip()), unit
    return h, ""


def _table_from_rows(rows_raw: list, name: str, ref: str) -> dict | None:
    """Parse a rectangular grid whose first row is the header."""
    if not rows_raw:
        return None
    grid = []
    for r in rows_raw:
        if isinstance(r, dict):
            raise ValueError("dict rows need keyed path")
        grid.append(["" if c is None else str(c).strip() for c in r])
    width = max(len(r) for r in grid)
    header = grid[0] + [""] * (width - len(grid[0]))
    names, units = [], []
    for i, h in enumerate(header):
        n, u = _split_unit(h or ("col%d" % (i + 1)))
        names.append(n); units.append(u)
    body = grid[1:]
    cells, rows = [], []
    for ri, row in enumerate(body):
        row_cells = []
        for ci in range(width):
            raw = row[ci] if ci < len(row) else ""
            num = _num(raw)
            cell = {
                "id": "c%d-%d-%d" % (0, ri + 1, ci + 1),  # table id set by caller
                "row": ri + 1, "col": ci + 1,
                "column": names[ci], "unit": units[ci],
                "raw": raw, "number": num,
                "kind": "number" if num is not None else ("blank" if raw == "" else "text"),
            }
            cells.append(cell); row_cells.append(cell["id"])
        rows.append({"index": ri + 1, "cells": row_cells})
    return {"name": name, "ref": ref, "header": names, "raw_header": header,
            "units": units, "cells": cells, "rows": rows,
            "row_count": len(rows), "col_count": width}


def _table_from_objects(objs: list, name: str, ref: str) -> dict | None:
    if not objs or not isinstance(objs[0], dict):
        return None
    names = list(objs[0].keys())
    for o in objs[1:]:
        for k in o:
            if k not in names:
                names.append(k)
    cells, rows = [], []
    for ri, o in enumerate(objs):
        row_cells = []
        for ci, key in enumerate(names):
            val = o.get(key, "")
            raw = "" if val is None else str(val).strip()
            num = _num(raw)
            cell = {"id": "c0-%d-%d" % (ri + 1, ci + 1), "row": ri + 1,
                    "col": ci + 1, "column": key, "unit": _split_unit(key)[1],
                    "raw": raw, "number": num,
                    "kind": "number" if num is not None else ("blank" if raw == "" else "text")}
            cells.append(cell); row_cells.append(cell["id"])
        rows.append({"index": ri + 1, "cells": row_cells})
    return {"name": name, "ref": ref, "header": names, "raw_header": names,
            "units": [_split_unit(k)[1] for k in names],
            "cells": cells, "rows": rows,
            "row_count": len(rows), "col_count": len(names)}


def _markdown_table(text: str, name: str, ref: str) -> list[dict]:
    """Extract pipe tables: header |---|---| rows, possibly several."""
    tables, cur = [], []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("|") and s.endswith("|"):
            cur.append([c.strip() for c in s.strip("|").split("|")])
        else:
            if len(cur) >= 2:
                sep = cur[1]
                if all(re.fullmatch(r":?-{2,}:?", x or "") for x in sep):
                    tables.append([cur[0]] + cur[2:])
            cur = []
    if len(cur) >= 2 and all(re.fullmatch(r":?-{2,}:?", x or "") for x in cur[1]):
        tables.append([cur[0]] + cur[2:])
    out = []
    for grid in tables:
        t = _table_from_rows(grid, name, ref)
        if t:
            out.append(t)
    return out


def build(ctx: dict, work_dir: Path) -> dict:
    """Return a canonical dataset with stable cell ids and an integrity digest."""
    work_dir = Path(work_dir)
    tables, issues = [], []
    tid = 0
    for m in ctx.get("materials", []):
        kind = m.get("kind")
        try:
            if kind == "table":
                t = _table_from_rows(m["rows_raw"], m["name"], m["ref"])
                candidates = [t] if t else []
            elif kind == "inline":
                rows = m["rows_raw"]
                if rows and isinstance(rows[0], dict):
                    candidates = [_table_from_objects(rows, m["name"], m["ref"])]
                else:
                    t = _table_from_rows(rows, m["name"], m["ref"])
                    candidates = [t] if t else []
            elif kind == "json":
                obj = m.get("object")
                if isinstance(obj, list) and obj and isinstance(obj[0], (dict, list)):
                    t = (_table_from_objects(obj, m["name"], m["ref"])
                         if isinstance(obj[0], dict)
                         else _table_from_rows(obj, m["name"], m["ref"]))
                elif isinstance(obj, dict):
                    t = None
                    for v in obj.values():
                        if isinstance(v, list) and v and isinstance(v[0], (dict, list)):
                            t = (_table_from_objects(v, m["name"], m["ref"])
                                 if isinstance(v[0], dict)
                                 else _table_from_rows(v, m["name"], m["ref"]))
                            break
                    if t is None:
                        t = _table_from_objects([obj], m["name"], m["ref"])
                else:
                    t = None
                candidates = [t] if t else []
            elif kind == "text":
                candidates = _markdown_table(m.get("raw", ""), m["name"], m["ref"])
            else:
                candidates = []
        except Exception as exc:
            issues.append({"kind": "parse_error", "ref": m.get("ref"),
                           "detail": str(exc)[:180]})
            candidates = []
        for t in candidates:
            if not t:
                continue
            tid += 1
            prefix = "t%d" % tid
            t["id"] = prefix
            for ci, cell in enumerate(t["cells"]):
                cell["id"] = "%s-%s" % (prefix, cell["id"].split("-", 1)[1])
            # Per-column type: numeric iff every non-blank cell parses.
            for ci, col in enumerate(t["header"]):
                col_cells = [c for c in t["cells"] if c["col"] == ci + 1]
                nonblank = [c for c in col_cells if c["kind"] != "blank"]
                numeric = bool(nonblank) and all(c["kind"] == "number" for c in nonblank)
                blanks = sum(1 for c in col_cells if c["kind"] == "blank")
                t.setdefault("columns", []).append({
                    "index": ci + 1, "name": col, "unit": t["units"][ci],
                    "dtype": "number" if numeric else "category",
                    "nonblank": len(nonblank), "blanks": blanks,
                })
                if blanks:
                    issues.append({"kind": "blank_cells", "ref": m.get("ref"),
                                   "detail": "%s: %d blank cell(s)" % (col, blanks)})
                if numeric and nonblank:
                    vals = [c["number"] for c in nonblank]
                    mx = max(abs(v) for v in vals)
                    if mx >= 1e6:
                        issues.append({"kind": "magnitude", "ref": m.get("ref"),
                                       "detail": "%s: max |value| %.3g (check unit/scale)" % (col, mx)})
            tables.append(t)

    if not tables:
        issues.append({"kind": "no_table", "detail":
                       "no rectangular data table found in materials; "
                       "chart elements cannot be grounded to source values"})

    flat = [c for t in tables for c in t["cells"]]
    payload = "\n".join("%s|%s|%s" % (c["column"], c["row"], c["raw"]) for c in flat)
    dataset = {
        "schema": "chartdata/v1",
        "case_id": ctx.get("case_id"),
        "tables": tables,
        "cell_index": {c["id"]: {"table": t["id"], **c}
                       for t in tables for c in t["cells"]},
        "counts": {"tables": len(tables), "cells": len(flat),
                   "numeric_cells": sum(1 for c in flat if c["kind"] == "number")},
        "digest": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "issues": issues,
    }
    dump_json(work_dir / "data.json", dataset)
    return dataset


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    w = Path(a.work)
    d = build(load_json(w / "context.json"), w)
    print('{"stage":"data","tables":%d,"cells":%d,"issues":%d,"digest":"%s"}'
          % (d["counts"]["tables"], d["counts"]["cells"],
             len(d["issues"]), d["digest"][:12]))
