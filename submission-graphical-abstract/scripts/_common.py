"""Shared utilities: deterministic IO, text metrics, colour and geometry helpers.

Pure Python standard library only. No timestamps, no random ids, no absolute paths
are ever written into products, so repeated runs are byte-identical.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

MM_PER_PT = 25.4 / 72.0
PT_PER_MM = 72.0 / 25.4


# ---------------------------------------------------------------- text metrics
# Helvetica advance widths (units per 1000 em). Used only for layout/overflow
# checks, never embedded. Unknown characters fall back to a wide estimate.
_HELV = {
    " ": 278, "!": 278, '"': 355, "#": 556, "$": 556, "%": 889, "&": 667,
    "'": 191, "(": 333, ")": 333, "*": 389, "+": 584, ",": 278, "-": 333,
    ".": 278, "/": 278, ":": 278, ";": 278, "<": 584, "=": 584, ">": 584,
    "?": 556, "@": 1015, "[": 278, "\\": 278, "]": 278, "^": 469, "_": 556,
    "`": 333, "{": 334, "|": 260, "}": 334, "~": 584,
    "0": 556, "1": 556, "2": 556, "3": 556, "4": 556, "5": 556, "6": 556,
    "7": 556, "8": 556, "9": 556,
    "A": 667, "B": 667, "C": 722, "D": 722, "E": 667, "F": 611, "G": 778,
    "H": 722, "I": 278, "J": 500, "K": 667, "L": 556, "M": 833, "N": 722,
    "O": 778, "P": 667, "Q": 778, "R": 722, "S": 667, "T": 611, "U": 722,
    "V": 667, "W": 944, "X": 667, "Y": 667, "Z": 611,
    "a": 556, "b": 556, "c": 500, "d": 556, "e": 556, "f": 278, "g": 556,
    "h": 556, "i": 222, "j": 222, "k": 500, "l": 222, "m": 833, "n": 556,
    "o": 556, "p": 556, "q": 556, "r": 333, "s": 500, "t": 278, "u": 556,
    "v": 500, "w": 722, "x": 500, "y": 500, "z": 500,
}
# CJK and other wide glyphs are laid out on a 1 em square.
_WIDE = re.compile(r"[\u1100-\u115F\u2E80-\uA4CF\uAC00-\uD7A3"
                   r"\uF900-\uFAFF\uFE30-\uFE4F\uFF00-\uFF60\uFFE0-\uFFE6]")


def text_width_pt(text: str, size_pt: float, bold: bool = False) -> float:
    """Advance width of a single line, in points."""
    total = 0.0
    for ch in text:
        if _WIDE.match(ch):
            total += 1000.0
        else:
            total += _HELV.get(ch, 556)
    if bold:
        total *= 1.06
    return total / 1000.0 * size_pt


def text_width_mm(text: str, size_pt: float, bold: bool = False) -> float:
    return text_width_pt(text, size_pt, bold) * MM_PER_PT


def fmt_unit(value, unit: str) -> str:
    """Format a numeric value with its unit the way a figure should read.

    '38 percent' -> '38%' ; '2.4 fold' -> '2.4-fold' ; otherwise '12 nm'.
    """
    if value is None:
        return ""
    try:
        num = ("%g" % float(value))
    except Exception:
        return str(value)
    u = (unit or "").strip()
    if not u:
        return num
    low = u.lower()
    if low in ("%", "percent", "pct"):
        return num + "%"
    if low in ("fold", "times", "x", "倍", "倍率"):
        return num + "-fold"
    if low in ("°c", "celsius"):
        return num + " \u00b0C"
    return num + " " + u


def wrap_lines(text: str, max_mm: float, size_pt: float, bold: bool = False) -> list[str]:
    """Greedy wrap on spaces; a single over-long token is split hard."""
    words = text.split()
    if not words:
        return [""]
    lines, cur = [], words[0]
    for w in words[1:]:
        cand = cur + " " + w
        if text_width_mm(cand, size_pt, bold) <= max_mm:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    out = []
    for ln in lines:
        while text_width_mm(ln, size_pt, bold) > max_mm and len(ln) > 1:
            cut = len(ln)
            while cut > 1 and text_width_mm(ln[:cut], size_pt, bold) > max_mm:
                cut -= 1
            out.append(ln[:cut])
            ln = ln[cut:]
        out.append(ln)
    return out


# ------------------------------------------------------------------------ colour
def hex_to_rgb(value: str) -> tuple[int, int, int]:
    v = value.strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def relative_luminance(hex_colour: str) -> float:
    def lin(c: float) -> float:
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = hex_to_rgb(hex_colour)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(a: str, b: str) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def color_distance(a: str, b: str) -> float:
    ar, ag, ab = hex_to_rgb(a)
    br, bg, bb = hex_to_rgb(b)
    return math.sqrt((ar - br) ** 2 + (ag - bg) ** 2 + (ab - bb) ** 2)


# ---------------------------------------------------------------------------- io
def read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "big5"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def load_json(path: Path):
    return json.loads(read_text(path))


def dump_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not text.endswith("\n"):
        text += "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def slug(text: str) -> str:
    s = re.sub(r"[^0-9A-Za-z]+", "-", text).strip("-").lower()
    return s or "item"


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def r2(v: float) -> float:
    return round(float(v) + 0.0, 2)
