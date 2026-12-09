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
                    "export_report.json", "mapping.json", "annotation.json"):
            if not (out / art).exists():
                errs.append("missing output %s/%s" % (case, art))
        # Binary PDF/PNG are runtime outputs, not Skill resources (only UTF-8
        # text may be submitted).  Their real rendering is evidenced by
        # export_report.json: sha256, byte count, DPI and font embedding.
        exp_p = out / "export_report.json"
        if exp_p.exists():
            try:
                exp = json.loads(exp_p.read_text(encoding="utf-8"))
            except Exception as exc:
                errs.append("bad export_report.json %s: %s" % (case, exc))
            else:
                import re as _re
                for kind in ("pdf", "png"):
                    info = exp.get(kind) or {}
                    sha = str(info.get("sha256") or "")
                    if not _re.fullmatch(r"[0-9a-f]{64}", sha):
                        errs.append("missing %s sha256 in %s" % (kind, case))
                    if not isinstance(info.get("bytes"), int) or info["bytes"] <= 0:
                        errs.append("missing %s byte count in %s" % (kind, case))
                if not exp.get("backend"):
                    errs.append("missing export backend in %s" % case)
        # case-02 demonstrates source-preserving editing; its edited SVG and
        # edit report must both be present and consistent.
        if case == "case-02":
            for art in ("figure_edited.svg", "edit_report.json"):
                if not (out / art).exists():
                    errs.append("missing edit artefact %s" % art)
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
