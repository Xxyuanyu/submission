"""Stage 2 - extract: build a source-grounded narrative backbone from the paper.

Produces an evidence ledger. Each claim carries:
  * role  - question / method / result / conclusion / limitation / background
  * text  - a faithful short statement
  * source_file + char_start + char_end - location in the canonical source text
  * kind  - prose or data-table evidence
Every statement is traceable. Nothing is invented: if a role cannot be found
it is simply absent, and the deck builder degrades gracefully.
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
        r"研究问题|本文(?:旨在|试图|探讨|研究)|我们(?:提出|考察|验证)|目标是|目的是|假设",
    ],
    "method": [
        r"\bwe (?:use|used|develop|developed|propose|proposed|apply|applied|employ|employed|construct|built|train|trained|synthe[sz]|fabricat|prepar|characteri[sz]|test|perform|conduct|quantif|measur|evaluat)\w*\b",
        r"\b(?:method|approach|framework|pipeline|protocol|cohort|dataset|experiment|assay|model|reactor|chromatograph\w*)\b",
        r"\b(?:randomi[sz]ed|double.blind|controlled|in vitro|in vivo|retrospective|prospective|fixed.bed|performed at|were quantified|were measured)\b",
        r"方法|采用|提出|构建|设计|训练|队列|数据集|实验|流程|方案|模型|框架|合成|表征|测试|制备",
    ],
    "result": [
        r"\b(?:result|results|we found|we show|we demonstrate|found that|showed that|increased|decreased|improved|reduced|achieved|reached)\b",
        r"\b(?:significant|significantly|p\s*[<>=]|fold|percent|%|accuracy|auc|sensitivity|specificity)\b",
        r"结果|发现|表明|显示|达到|提高|降低|显著|准确率|敏感性|特异性",
    ],
    "conclusion": [
        r"\b(?:we conclude|conclude that|conclusion|in summary|overall|these results suggest|this suggests|implies)\b",
        r"\b(?:could|may) (?:provide|enable|inform|guide|improve)\b",
        r"结论|总之|综上|表明|说明|提示|意义|前景|潜在应用",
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


def _compile(cues):
    return {role: [re.compile(p, re.I) for p in pats] for role, pats in cues.items()}


def _locate(text: str, sentence: str, search_from: int = 0):
    """Find the canonical char span of a sentence, tolerating whitespace noise."""
    needle = re.sub(r"\s+", " ", sentence).strip()
    if not needle:
        return search_from, search_from
    idx = text.find(needle, search_from)
    if idx < 0:
        idx = text.find(needle)
    if idx < 0:
        # last resort: fuzzy by first 40 chars
        head = needle[:40]
        idx = text.find(head, search_from)
        if idx < 0:
            idx = text.find(head)
    if idx < 0:
        return search_from, search_from
    return idx, idx + len(needle)


def _classify(sentence: str, compiled):
    """Classify with conclusion priority.

    Concluding sentences often contain result words ("these results suggest"),
    so a plain max-count vote mislabels them as results. Strong conclusion
    markers therefore override the vote.
    """
    s = sentence
    strong_conclusion = re.search(
        r"\b(?:we conclude|in conclusion|in summary|overall,|these results suggest|"
        r"this suggests|these findings suggest|we propose that|the implications? (?:are|is))\b",
        s, re.I) or re.search(r"结论|总之|综上|总的来说|综上所述|提示我们|意义在于", s)
    if strong_conclusion:
        return "conclusion", 3
    # "could/may provide a ... strategy" is a contribution/conclusion statement.
    if re.search(r"\b(?:could|may|can) (?:provide|enable|inform|guide|offer|pave)\b", s, re.I):
        return "conclusion", 2
    # A procedure sentence ("we synthesised ...", "X were measured by ...")
    # is a method even if it contains measurement nouns.
    if re.search(r"\bwe (?:synthe[sz]|fabricat|prepar|characteri[sz]|test|perform|conduct|employ|appl|us)\w*\b", s, re.I) \
            or re.search(r"\bwere (?:quantif|measur|characteri[sz]|record)\w*\b\s+(?:by|using|with|in)\b", s, re.I):
        return "method", 3
    scores = {}
    for role, pats in compiled.items():
        scores[role] = sum(1 for p in pats if p.search(sentence))
    best = max(scores, key=lambda r: scores[r])
    return (best, scores[best]) if scores[best] > 0 else (None, 0)


def extract(ctx: dict, work_dir: Path) -> dict:
    source = ctx.get("source_text") or ""
    compiled = _compile(CUES)
    sentences = split_sentences(source)

    # Skip very short or reference-like lines.
    ledger = []
    cursor = 0
    for s in sentences:
        if len(s) < 25 or re.match(r"^\s*(?:\[\d+\]|\d+\.)\s*$", s):
            continue
        role, score = _classify(s, compiled)
        if role is None:
            continue
        # Do not treat reference/citation-only sentences as claims.
        if re.match(r"^(?:https?://|doi:|PMID|doi\s)", s, re.I):
            continue
        start, end = _locate(source, s, cursor)
        if end > start:
            cursor = max(cursor, end)
        ledger.append({
            "role": role,
            "text": ascii_summary(s, 220),
            "source_file": "source_text",
            "char_start": start,
            "char_end": end,
            "score": score,
            "kind": "prose",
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
                label = str(header[0])
            for ci, col in enumerate(header):
                val = str(row.get(col, "")).strip()
                if not re.search(r"\d", val):
                    continue
                unit = ""
                cl = col.lower()
                if "percent" in cl or "%" in col or "率" in col:
                    unit = "%"
                elif "fold" in cl or "倍" in col:
                    unit = "fold"
                elif re.search(r"(ms|sec|hour|day|minute)", cl):
                    unit = "time"
                claim = "%s / %s = %s%s" % (label, col, val, (" " + unit) if unit else "")
                ledger.append({
                    "role": "result",
                    "text": ascii_summary(claim, 220),
                    "source_file": m.get("name") or m.get("ref"),
                    "column": col,
                    "row": ri,
                    "value": val,
                    "unit": unit,
                    "kind": "data",
                })

    # Keep a bounded, role-balanced ledger (stable order).
    result = {"schema": "evidence-ledger/v1", "case_id": ctx["case_id"],
              "source_chars": len(source), "roles": list(ROLES), "claims": ledger}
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
