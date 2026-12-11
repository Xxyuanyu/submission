"""Stage 2 - extract: build a source-grounded narrative backbone from the paper.

Produces an evidence ledger. Each claim carries:
  * role  - question / method / result / conclusion / limitation / background
  * text  - a faithful short statement
  * source_file + char_start + char_end - location in the canonical source text
  * kind  - prose or data-table evidence

Two signals decide the role, in this order:
  1. the section a sentence sits in ("Methods.", "3 Results", "背景。"), when the
     material actually labels its sections - this recovers results that carry no
     cue word of their own;
  2. otherwise bilingual cue words, with concluding sentences given priority
     because "these results suggest ..." looks like a result but is not.

Every statement is traceable. Nothing is invented: a sentence whose span cannot
be located is dropped rather than given a guessed offset.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import ascii_summary, dump_json, load_json, split_sentences

ROLES = ("background", "question", "method", "result", "conclusion", "limitation")

# Cues are deliberately bilingual; the harness material may be English or Chinese.
CUES = {
    "question": [
        r"\bwe (?:ask|asked|investigate|investigated|test|tested|examine|examined|aim|aimed|seek|sought)\b",
        r"\b(?:research question|question is|objective|goal is|hypothesi[sz]e)\b",
        r"\b(?:whether|whether or not|is it possible|can we|do(?:es)? .+ improve)\b",
        r"研究问题|本文(?:旨在|试图|探讨|研究)|我们(?:提出|考察|验证|旨在)|目标是|目的是|假设",
    ],
    "method": [
        r"\bwe (?:use|used|develop|developed|propose|proposed|apply|applied|employ|employed|construct|built|train|trained|synthe[sz]|fabricat|prepar|characteri[sz]|test|perform|conduct|quantif|measur|evaluat)\w*\b",
        r"\b(?:method|approach|framework|pipeline|protocol|cohort|dataset|experiment|assay|model|reactor|chromatograph\w*)\b",
        r"\b(?:randomi[sz]ed|double.blind|controlled|in vitro|in vivo|retrospective|prospective|fixed.bed|performed at|were quantified|were measured)\b",
        r"方法|采用|提出|构建|设计|训练|队列|数据集|实验|流程|方案|模型|框架|合成|表征|测试|制备|设置",
    ],
    "result": [
        r"\b(?:result|results|we found|we show|we demonstrate|found that|showed that|increased|decreased|improved|reduced|achieved|reached)\b",
        r"\b(?:significant|significantly|p\s*[<>=]|fold|percent|%|accuracy|auc|sensitivity|specificity)\b",
        r"结果|发现|表明|显示|达到|提高|降低|显著|准确率|敏感性|特异性|保持|优于",
    ],
    "conclusion": [
        r"\b(?:we conclude|conclude that|conclusion|in summary|overall|these results suggest|this suggests|implies)\b",
        r"\b(?:could|may) (?:provide|enable|inform|guide|improve)\b",
        r"结论|总之|综上|表明|说明|提示|意义|提供了?可能",
    ],
    "limitation": [
        r"\b(?:limitation|however|nevertheless|caveat|future work|remains unclear|not addressed|small sample)\b",
        r"局限|不足|然而|此外|未来|尚未|有待|样本量小|未解决",
    ],
    "background": [
        r"\b(?:background|previous|prior|known|widely|remains a challenge|important role|little is known)\b",
        r"背景|目前|已有|既往|广泛|仍然|挑战|重要",
    ],
}

# Section labels that carry a role. Longest first so "research question" wins
# over "results" style prefixes. Kept bilingual.
SECTION_RULES = [
    ("limitation", [r"limitations?", r"future work", r"outlook", r"局限", r"不足", r"展望"]),
    ("conclusion", [r"conclusions?", r"discussion", r"结论", r"讨论", r"总结"]),
    ("method", [r"methods?", r"materials and methods", r"experimental(?: section)?",
                r"methodology", r"方法", r"实验方法", r"材料与方法"]),
    ("result", [r"results?", r"findings?", r"结果", r"研究结果"]),
    ("question", [r"research question", r"objective", r"aims?", r"研究问题", r"研究目标"]),
    ("background", [r"background", r"introduction", r"related work", r"背景", r"引言", r"前言"]),
]


def _compile(cues):
    return {role: [re.compile(p, re.I) for p in pats] for role, pats in cues.items()}


def _locate(text: str, sentence: str, search_from: int = 0):
    """Find the canonical char span of a sentence, tolerating whitespace noise."""
    needle = re.sub(r"\s+", " ", sentence).strip()
    if not needle:
        return None
    idx = text.find(needle, search_from)
    if idx < 0:
        idx = text.find(needle)
    if idx < 0:
        head = needle[:40]
        idx = text.find(head, search_from)
        if idx < 0:
            idx = text.find(head)
    if idx < 0:
        return None
    return idx, idx + len(needle)


def _section_map(text: str):
    """Locate section labels once; sentences inherit the nearest preceding one.

    Handles both stand-alone headings ("3 Results") and inline labels that a
    Chinese abstract-style text writes inside the paragraph ("结论。").
    """
    marks = []
    seen = set()
    for m in re.finditer(r"(?m)^[ \t]*(?:\d+(?:\.\d+)*\.?[ \t]*)?([A-Z][A-Za-z ]{2,40}|[\u4e00-\u9fff]{2,8})"
                         r"[ \t]*[.:：。][ \t]*$", text):
        role = _label_role(m.group(1))
        if role and m.start() not in seen:
            seen.add(m.start())
            marks.append((m.start(), role))
    for m in re.finditer(r"(?:^|[。；;！？]\s*)([A-Z][A-Za-z ]{1,39}|[\u4e00-\u9fff]{2,8})[.:：。]",
                         text):
        role = _label_role(m.group(1))
        at = m.start(1)
        if role and at not in seen:
            seen.add(at)
            marks.append((at, role))
    return sorted(marks)


def _role_from_section(marks, pos):
    role = None
    for at, r in marks:
        if at <= pos:
            role = r
        else:
            break
    return role


def _label_role(label: str):
    lab = label.strip().lower()
    for role, pats in SECTION_RULES:
        if any(re.fullmatch(p, lab) for p in pats):
            return role
    return None


def _strip_label(s: str):
    """Drop a leading section label ('Results. The ...' / '方法。我们...').

    Returns (text, role_from_label) so an explicitly labelled sentence is
    classified by its label instead of by cue words.
    """
    m = re.match(r"^([A-Za-z][A-Za-z ]{1,39}|[\u4e00-\u9fff]{2,8})[.:：。]\s*", s)
    if m:
        role = _label_role(m.group(1))
        if role:
            return s[m.end():], role
    return s, None


def _is_headinglike(s: str) -> bool:
    """A document title or a bare label, not a claim."""
    t = s.strip().rstrip(".:：。")
    words = t.split()
    if len(words) > 12:
        return False
    caps = sum(1 for w in words if w[:1].isupper())
    has_verbish = bool(re.search(r"\b(?:is|are|was|were|be|can|could|do|does|may|"
                                 r"we|our|this|these|it|there)\b", t, re.I))
    return len(words) >= 2 and caps / max(1, len(words)) > 0.6 and not has_verbish


def _classify(sentence: str, compiled):
    """Classify with conclusion priority over the raw cue vote."""
    s = sentence
    strong_conclusion = re.search(
        r"\b(?:we conclude|in conclusion|in summary|overall,|these results suggest|"
        r"this suggests|these findings suggest|we propose that|the implications? (?:are|is))\b",
        s, re.I) or re.search(r"结论|总之|综上|总的来说|综上所述|提示我们|意义在于", s)
    if strong_conclusion:
        return "conclusion", 3
    if re.search(r"\b(?:could|may|can) (?:provide|enable|inform|guide|offer|pave)\b", s, re.I) \
            or re.search(r"提供了?可能|为.{2,12}提供", s):
        return "conclusion", 2
    if re.search(r"\bwe (?:synthe[sz]|fabricat|prepar|characteri[sz]|test|perform|conduct|employ|appl|us)\w*\b", s, re.I) \
            or re.search(r"\bwere (?:quantif|measur|characteri[sz]|record)\w*\s+(?:by|using|with|in)\b", s, re.I) \
            or re.search(r"我们(?:引入|采用|设置|构建|制备|测试|表征|进行)", s):
        return "method", 3
    scores = {}
    for role, pats in compiled.items():
        scores[role] = sum(1 for p in pats if p.search(sentence))
    best = max(scores, key=lambda r: scores[r])
    return (best, scores[best]) if scores[best] > 0 else (None, 0)


def _min_len(s: str) -> int:
    """Chinese sentences carry more per character, so the floor is lower."""
    cjk = len(re.findall(r"[\u4e00-\u9fff]", s))
    return 12 if cjk >= 8 and cjk / max(1, len(s)) > 0.3 else 25


def extract(ctx: dict, work_dir: Path) -> dict:
    source = ctx.get("source_text") or ""
    compiled = _compile(CUES)
    sentences = split_sentences(source)
    marks = _section_map(source)

    ledger = []
    cursor = 0
    current = None  # sticky section: a labelled sentence sets the section for
                    # the sentences that follow until the next label appears
    for s in sentences:
        s, label_role = _strip_label(s)
        if label_role:
            current = label_role
        if len(s) < _min_len(s) or _is_headinglike(s):
            continue
        if re.match(r"^\s*(?:\[\d+\]|\d+\.)\s*$", s):
            continue
        if re.match(r"^(?:https?://|doi:|PMID|doi\s)", s, re.I):
            continue
        span = _locate(source, s, cursor)
        if span is None:
            continue
        start, end = span
        cursor = max(cursor, end)
        role, score = _classify(s, compiled)
        section_role = label_role or _role_from_section(marks, start) or current
        if label_role:
            role = label_role
        elif section_role and (role is None or score < 2):
            role = section_role
        if role is None:
            continue
        ledger.append({
            "role": role,
            "text": ascii_summary(s, 260),
            "source_file": "source_text",
            "char_start": start,
            "char_end": end,
            "score": score,
            "kind": "prose",
            "section": section_role,
        })

    # Data-table evidence: each numeric cell becomes a grounded data claim.
    for m in ctx.get("materials", []):
        if m.get("kind") != "table":
            continue
        header = m.get("header") or []
        for ri, row in enumerate(m.get("rows", [])):
            label = ""
            for k in ("metric", "measure", "name", "group", "variable", "指标", "组别"):
                if k in row and str(row[k]).strip():
                    label = str(row[k]).strip()
                    break
            if not label and header:
                label = str(row[header[0]]).strip()
            for col in header:
                val = str(row.get(col, "")).strip()
                if not re.search(r"\d", val):
                    continue
                # A label column ("Cu-CHA-2wt") contains digits but is not a
                # measurement; keep it out of the numeric ledger.
                if col.strip().lower() in ("formulation", "sample", "name", "group",
                                           "id", "指标", "组别", "样品", "label"):
                    continue
                if label and val == label:
                    continue
                unit = ""
                cl = col.lower()
                if "percent" in cl or "%" in col or "率" in col:
                    unit = "%"
                elif "fold" in cl or "倍" in col:
                    unit = "fold"
                elif re.search(r"(ms|sec|hour|day|minute)", cl):
                    unit = "time"
                probe = label.split()[0] if label else ""
                num = re.search(r"\d+(?:\.\d+)?", label or "")
                mentioned = bool(label and re.search(re.escape(label), source, re.I)) or \
                    bool(probe and len(probe) >= 4 and probe.lower() in source.lower())
                if not mentioned and num:
                    tok = num.group(0)
                    mentioned = bool(re.search(r"(?<![\d.])%s\s*(?:wt|%%|percent|倍|mg|ml)"
                                               % re.escape(tok), source, re.I))
                claim = "%s / %s = %s%s" % (label, col, val, (" " + unit) if unit else "")
                ledger.append({
                    "role": "result",
                    "label": label,
                    "text": ascii_summary(claim, 220),
                    "source_file": m.get("name") or m.get("ref"),
                    "column": col,
                    "row": ri,
                    "value": val,
                    "unit": unit,
                    "mentioned_in_text": mentioned,
                    "kind": "data",
                })

    result = {"schema": "evidence-ledger/v2", "case_id": ctx["case_id"],
              "source_chars": len(source), "roles": list(ROLES),
              "sections": [{"at": a, "role": r} for a, r in marks],
              "claims": ledger}
    dump_json(work_dir / "ledger.json", result)
    return result


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    ctx = load_json(Path(a.work) / "context.json")
    led = extract(ctx, Path(a.work))
    print('{"stage":"extract","claims":%d}' % len(led["claims"]))
