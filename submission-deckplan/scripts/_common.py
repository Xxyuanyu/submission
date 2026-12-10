"""Shared utilities for the paper-to-academic-PPT skill.

Pure Python standard library only. No timestamps, no random ids, no absolute
paths are ever written into products, so repeated runs are byte-identical.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

EMU_PER_INCH = 914400
EMU_PER_PT = 12700
MM_PER_PT = 25.4 / 72.0
PT_PER_MM = 72.0 / 25.4


# ---------------------------------------------------------------- text metrics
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
_WIDE = re.compile(r"[\u1100-\u115F\u2E80-\uA4CF\uAC00-\uD7A3"
                   r"\uF900-\uFAFF\uFE30-\uFE4F\uFF00-\uFF60\uFFE0-\uFFE6]")


def text_width_pt(text: str, size_pt: float, bold: bool = False) -> float:
    total = 0.0
    for ch in text:
        total += 1000.0 if _WIDE.match(ch) else _HELV.get(ch, 556)
    if bold:
        total *= 1.06
    return total / 1000.0 * size_pt


def text_width_mm(text: str, size_pt: float, bold: bool = False) -> float:
    return text_width_pt(text, size_pt, bold) * MM_PER_PT


def wrap_lines(text: str, max_mm: float, size_pt: float, bold: bool = False) -> list:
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


def wrap_cjk(text: str, max_chars: int) -> list:
    """Hard-wrap CJK-ish strings by character count."""
    if len(text) <= max_chars:
        return [text]
    return [text[i:i + max_chars] for i in range(0, len(text), max_chars)]


# ------------------------------------------------------------------------ colour
def hex_to_rgb(value: str):
    v = value.strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def relative_luminance(hex_colour: str) -> float:
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = hex_to_rgb(hex_colour)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(a: str, b: str) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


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
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def slug(text: str) -> str:
    s = re.sub(r"[^0-9A-Za-z]+", "-", str(text)).strip("-").lower()
    return s or "item"


def clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def r2(v: float) -> float:
    return round(float(v) + 0.0, 2)


def mm_to_emu(mm: float) -> int:
    return int(round(mm / 25.4 * EMU_PER_INCH))


def pt_to_emu(pt: float) -> int:
    return int(round(pt * EMU_PER_PT))


# ------------------------------------------------------------------ sentence split
_ABBREV = {"e.g", "i.e", "et al", "fig", "Fig", "vs", "Dr", "Prof", "No", "ca"}


def split_sentences(text: str) -> list:
    """Split prose into sentences while protecting decimal points and common abbreviations."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    # protect decimals and abbreviations with sentinel
    def _dot(m):
        return m.group(0).replace(".", "\x00")
    text = re.sub(r"\b\d+\.\d+\b", _dot, text)
    for ab in _ABBREV:
        text = text.replace(ab + ".", ab + "\x00")
    parts = re.split(r"(?<=[.!?])\s+|(?<=[。！？])", text)
    out = []
    for p in parts:
        p = p.replace("\x00", ".").strip()
        if len(p) >= 4:
            out.append(p)
    return out


def ascii_summary(text: str, limit: int = 80) -> str:
    """Produce a stable, short label from arbitrary text."""
    s = re.sub(r"\s+", " ", text).strip()
    if len(s) <= limit:
        return s
    return s[:limit - 1].rstrip() + "…"
