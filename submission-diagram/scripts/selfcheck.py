"""Pre-submission self-check: resource limits, syntax, encoding, paths.

Read-only: never writes a file. Prints one JSON summary line and exits
non-zero if any hard check fails.
"""
from __future__ import annotations

import ast
import argparse
import json
import sys
from pathlib import Path

MAX_FILES = 50
MAX_BYTES = 500 * 1024
MAX_TOTAL = 2 * 1024 * 1024
BAD_SUFFIX = {".pdf", ".png", ".log", ".jsonl", ".jsonld", ".dot", ".pyc"}
PERSONAL_HINTS = ("C:" + "\\Users\\", "/" + "Users/", "WorkBuddy/202" + "6-")


def _utf8(p: Path) -> bool:
    try:
        p.read_text(encoding="utf-8")
        return True
    except Exception:
        return False


def check(skill_dir: Path) -> dict:
    skill_dir = Path(skill_dir).resolve()
    files = [p for p in skill_dir.rglob("*") if p.is_file()]
    errs, warns = [], []

    if len(files) > MAX_FILES:
        errs.append("file_count %d > %d" % (len(files), MAX_FILES))

    big = []
    for p in files:
        n = p.stat().st_size
        if n > MAX_BYTES:
            big.append({"file": str(p.relative_to(skill_dir)), "bytes": n})
        if p.suffix.lower() in BAD_SUFFIX:
            errs.append("unsupported suffix: %s" % p.relative_to(skill_dir))
    if big:
        errs.append("oversized files: %s" % json.dumps(big))
    if sum(p.stat().st_size for p in files) > MAX_TOTAL:
        errs.append("total bytes exceed 2MB")

    # Python syntax + UTF-8 for text resources.
    text_ext = {".py", ".md", ".json", ".csv", ".txt", ".yaml", ".svg"}
    for p in files:
        if p.suffix.lower() not in text_ext:
            continue
        if not _utf8(p):
            errs.append("not utf-8: %s" % p.relative_to(skill_dir))
        if p.suffix.lower() == ".py":
            try:
                ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            except SyntaxError as exc:
                errs.append("syntax error in %s: %s" % (p.relative_to(skill_dir), exc))

    # No personal / absolute workspace paths inside deliverable text.
    for p in files:
        if p.suffix.lower() not in text_ext:
            continue
        try:
            txt = p.read_text(encoding="utf-8")
        except Exception:
            continue
        for hint in PERSONAL_HINTS:
            if hint in txt and p.name not in ("BUILD_REPORT.md",):
                warns.append("personal path hint %r in %s"
                             % (hint, p.relative_to(skill_dir)))
                break

    # Required entry points.
    for need in ("SKILL.md", "README.md", "BUILD_REPORT.md",
                 "scripts/run.py", "scripts/selfcheck.py"):
        if not (skill_dir / need).exists():
            errs.append("missing %s" % need)

    # Examples must have declared inputs and real outputs.
    for case in ("case-01", "case-02", "case-03"):
        inp = skill_dir / "examples/input" / case / "case.json"
        out = skill_dir / "examples/output" / case
        if not inp.exists():
            errs.append("missing input %s/case.json" % case)
        for art in ("figure.svg", "result.json", "check.json", "sources.json",
                    "export_report.json"):
            if not (out / art).exists():
                errs.append("missing output %s/%s" % (case, art))
        # PDF/PNG previews are stored as base64 text (binary is not a valid
        # Skill resource); verify they decode back to real files.
        import base64
        for art in ("figure.pdf", "figure.png"):
            b64 = out / (art + ".b64.txt")
            if not b64.exists():
                errs.append("missing preview %s/%s.b64.txt" % (case, art))
                continue
            try:
                payload = "".join(
                    ln for ln in b64.read_text(encoding="utf-8").splitlines()
                    if ln and not ln.startswith("#"))
                raw = base64.b64decode(payload, validate=True)
            except Exception as exc:
                errs.append("bad base64 %s/%s: %s" % (case, art, exc))
                continue
            if art.endswith(".pdf") and not raw.startswith(b"%PDF"):
                errs.append("decoded preview is not a PDF: %s" % case)
            if art.endswith(".png") and not raw.startswith(b"\x89PNG"):
                errs.append("decoded preview is not a PNG: %s" % case)
        res_p = out / "result.json"
        if res_p.exists():
            try:
                res = json.loads(res_p.read_text(encoding="utf-8"))
            except Exception as exc:
                errs.append("bad result.json %s: %s" % (case, exc))
            else:
                if res.get("unmapped_contract_fields"):
                    errs.append("unmapped contract fields in %s" % case)
                chk = json.loads((out / "check.json").read_text(encoding="utf-8"))
                if chk.get("counts", {}).get("fail", 0) != 0:
                    errs.append("fail gate in %s" % case)

    total = sum(p.stat().st_size for p in files)
    return {
        "ok": not errs,
        "files": len(files),
        "total_bytes": total,
        "kib": round(total / 1024.0, 1),
        "errors": errs,
        "warnings": warns,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill", default=".")
    a = ap.parse_args()
    rep = check(Path(a.skill))
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
