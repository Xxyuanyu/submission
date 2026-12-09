"""Stage 2 - extract: build a grounded entity/relation ledger.

Two modes:
  * spec mode  - case provides graph.json; entities and relations are taken
                 from it but every label and evidence quote is still checked
                 against the source text. Unproven items are demoted, not fixed.
  * auto mode  - deterministic pattern extraction from prose (EN + ZH).

Output `ledger.json`:
  entities[]  {id, label, type, group, source{quote,char_span}, status}
  relations[] {id, subject, predicate, object, direction, polarity,
               evidence{quote,char_span}, status}
Nothing is invented: an entity whose label is absent from the source is marked
`ungrounded` and excluded from the figure, and is reported in uncertainty.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import dump_json, load_json, slug

# Canonical relation types: predicate -> (direction, polarity, glyph)
RELATION_TYPES = {
    "activates": ("forward", "positive", "arrow"),
    "upregulates": ("forward", "positive", "arrow"),
    "promotes": ("forward", "positive", "arrow"),
    "enhances": ("forward", "positive", "arrow"),
    "induces": ("forward", "positive", "arrow"),
    "inhibits": ("forward", "negative", "tee"),
    "suppresses": ("forward", "negative", "tee"),
    "represses": ("forward", "negative", "tee"),
    "reduces": ("forward", "negative", "tee"),
    "blocks": ("forward", "negative", "tee"),
    "binds": ("forward", "neutral", "line"),
    "interacts_with": ("bidirectional", "neutral", "line"),
    "converts_to": ("forward", "neutral", "arrow"),
    "transforms_to": ("forward", "neutral", "arrow"),
    "part_of": ("forward", "neutral", "contain"),
    "composed_of": ("forward", "neutral", "contain"),
    "contains": ("forward", "neutral", "contain"),
    "parallel_with": ("none", "neutral", "dash"),
    "precedes": ("forward", "neutral", "arrow"),
    "follows": ("forward", "neutral", "arrow"),
    "measured_by": ("forward", "neutral", "dash"),
    "expressed_in": ("forward", "neutral", "dash"),
}

# Surface forms -> canonical predicate. Matched case-insensitively on whole words.
SURFACE = {
    "activates": ["activates", "activate", "activated", "activation of", "激活"],
    "upregulates": ["upregulates", "upregulate", "up-regulation", "上调"],
    "promotes": ["promotes", "promote", "promoted", "促进"],
    "enhances": ["enhances", "enhance", "enhanced", "增强"],
    "induces": ["induces", "induce", "induced", "诱导"],
    "inhibits": ["inhibits", "inhibit", "inhibited", "inhibition of", "抑制"],
    "suppresses": ["suppresses", "suppress", "suppressed", "阻遏", "压制"],
    "represses": ["represses", "repress", "repressed", "阻抑"],
    "reduces": ["reduces", "reduce", "reduced", "decreases", "降低", "减少"],
    "blocks": ["blocks", "block", "blocked", "阻断"],
    "binds": ["binds", "bind", "binds to", "binding to", "结合"],
    "interacts_with": ["interacts with", "interact with", "相互作用"],
    "converts_to": ["converts to", "converted to", "转化为"],
    "part_of": ["part of", "subunit of", "belongs to", "属于", "组成部分"],
    "composed_of": ["composed of", "consists of", "由", "组成"],
    "contains": ["contains", "contain", "包含", "含有"],
    "parallel_with": ["in parallel", "parallel to", "并列"],
    "precedes": ["precedes", "precede", "prior to", "先于"],
    "follows": ["follows", "follow", "subsequent to", "随后"],
    "measured_by": ["measured by", "quantified by", "测定"],
    "expressed_in": ["expressed in", "express in", "表达于"],
}

ENTITY_HINT = re.compile(
    r"\b([A-Z][A-Za-z0-9\-]{1,}(?:\s+[A-Za-z0-9\-]{1,}){0,3})\b")

# Leading/trailing function words belong to the sentence, not to the entity.
STOP_HEAD = {
    "and", "or", "but", "the", "a", "an", "of", "in", "on", "at", "by", "with",
    "which", "that", "so", "thus", "then", "whereas", "while", "because",
    "since", "as", "to", "from", "for", "into", "onto", "than", "also", "both",
    "thereby", "hence", "therefore", "however", "moreover", "furthermore",
    "finally", "next", "this", "these", "those", "its", "their", "is", "are",
    "was", "were", "be", "has", "have", "had", "can", "may", "might", "will",
    "would", "could", "does", "do", "did", "not", "no", "we", "our", "it",
}
STOP_TAIL = {
    "and", "or", "the", "a", "an", "of", "in", "on", "at", "by", "with", "which",
    "that", "to", "from", "for", "into", "onto", "than", "as", "is", "are",
    "was", "were", "be", "been", "has", "have", "had", "can", "may", "might",
    "will", "would", "could", "does", "do", "did", "not", "no", "also", "both",
    "thereby", "hence", "therefore", "however", "so", "thus", "then", "its",
    "their", "this", "these", "those",
}
MAX_TOKENS = 5

# Sentence-level boundaries. A subject never crosses a coordinating conjunction
# or another predicate; an object never runs past the next one either.
CLAUSE_RE = re.compile(
    r"(?:\b(?:and|but|so|while|whereas|then|which|that|who|because|since)\b"
    r"|并且|但是|同时|因此|其中|然而)", re.I)
# Sentence terminators: CJK full stops do not require following whitespace.
SENT_SPLIT_RE = re.compile(r"(?<=[。！？])|(?<=[.!?])\s+|\n{2,}")
# Clause punctuation, both ASCII and CJK.
PHASE_SPLIT_RE = re.compile(r"[,;:。，、；：]")
LEAD_RE = re.compile(
    r"^(?:In parallel|In contrast|In addition|Finally|First|Second|Next|"
    r"Moreover|Furthermore|However|Therefore|Thus|Specifically|Notably|"
    r"Importantly|Because|Since|While|In)\b[,]?\s*", re.I)
# Verbs/glue that can never be part of an entity label.
VERB_GLUE = {
    "accumulates", "accumulate", "antagonises", "antagonizes", "becomes",
    "become", "causes", "cause", "keeps", "keep", "kept", "leads", "lead",
    "makes", "make", "made", "occurring", "occurs", "occur", "reinforces",
    "reinforce", "remains", "remain", "requires", "require", "results",
    "result", "suggests", "suggest", "indicates", "indicate", "shows", "show",
    "found", "observed", "required", "turn", "comes", "come", "goes", "go",
}

_PRED_BOUNDARY = None


def _pred_boundary_re() -> re.Pattern:
    """Any known predicate surface form, used as a phrase boundary."""
    global _PRED_BOUNDARY
    if _PRED_BOUNDARY is None:
        forms = sorted({f for surfaces in SURFACE.values() for f in surfaces},
                       key=len, reverse=True)
        alt = "|".join(re.escape(f) for f in forms)
        _PRED_BOUNDARY = re.compile(
            r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % alt, re.I)
    return _PRED_BOUNDARY


def _is_clean_phrase(s: str) -> bool:
    toks = s.split()
    if not toks:
        return False
    low = [t.lower().strip(",;:()") for t in toks]
    if low[0] in STOP_HEAD or low[-1] in STOP_TAIL:
        return False
    if any(w in VERB_GLUE for w in low):
        return False
    return True


def _pick_comma_segment(s: str) -> str:
    """Pick the apposition-free comma segment (subjects are usually first)."""
    parts = [p.strip() for p in PHASE_SPLIT_RE.split(s) if p.strip()]
    if not parts:
        return s
    for p in parts:
        if _is_clean_phrase(p) and len(p.split()) <= MAX_TOKENS:
            return p
    return parts[-1]


def _trim_tokens(tokens: list[str], head: bool) -> list[str]:
    """Drop sentence glue from one end, keeping at least one content token."""
    out = list(tokens)
    while len(out) > 1:
        edge = out[0].lower().strip(",;:()") if head else out[-1].lower().strip(",;:().")
        stop = (STOP_HEAD | VERB_GLUE) if head else (STOP_TAIL | VERB_GLUE)
        if edge in stop:
            out = out[1:] if head else out[:-1]
        else:
            break
    return out


def _head_phrase(left: str) -> str:
    """Subject phrase: after the last earlier predicate and conjunction."""
    s = LEAD_RE.sub("", left.strip())
    spans = list(_pred_boundary_re().finditer(s))
    if spans:
        s = s[spans[-1].end():]
    parts = [p for p in CLAUSE_RE.split(s) if p.strip()]
    if parts:
        s = parts[-1]
    s = _pick_comma_segment(s)
    # CJK text has no word spaces; _cjk_head cuts at the closest particle.
    if re.search(r"[\u4e00-\u9fff]", s) and not re.search(r"[A-Za-z]", s):
        head = re.split(r"[\s]", s)[-1]
        return _clean_label(head.strip("的了和并在"))
    toks = _trim_tokens(s.split()[-MAX_TOKENS:], head=False)
    # A verb inside the phrase means the real subject ended before it.
    for i, t in enumerate(toks):
        if i > 0 and t.lower().strip(",;:()") in (VERB_GLUE | set(RELATION_TYPES)):
            toks = toks[:i]
            break
    toks = _trim_tokens(toks, head=True)
    toks = _trim_tokens(toks, head=False)
    return _clean_label(" ".join(toks))


def _tail_phrase(right: str) -> str:
    """Object phrase: before the next predicate or conjunction."""
    s = right
    spans = list(_pred_boundary_re().finditer(s))
    if spans:
        s = s[:spans[0].start()]
    parts = [p for p in CLAUSE_RE.split(s) if p.strip()]
    if parts:
        s = parts[0]
    s = PHASE_SPLIT_RE.split(s)[0]
    keep: list[str] = []
    for tok in s.split()[:MAX_TOKENS]:
        low = tok.lower().strip(",;:()")
        if keep and low in (STOP_TAIL | VERB_GLUE | set(RELATION_TYPES)):
            break
        keep.append(tok)
    keep = _trim_tokens(keep, head=False)
    return _clean_label(" ".join(keep))




def _phrase_re(pred: str) -> re.Pattern:
    forms = sorted(SURFACE.get(pred, [pred]), key=len, reverse=True)
    alt = "|".join(re.escape(f) for f in forms)
    return re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % alt, re.I)


def _find_span(text: str, quote: str) -> tuple[int, int] | None:
    if not quote:
        return None
    i = text.find(quote)
    if i < 0:
        flat = re.sub(r"\s+", " ", text)
        j = flat.find(re.sub(r"\s+", " ", quote))
        if j < 0:
            return None
        return j, j + len(quote)
    return i, i + len(quote)


def _clean_label(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw).strip(" \t.,;:()[]{}\"'")
    # Drop a leading article / CJK sentence glue.
    s = re.sub(r"^(?:the|a|an)\s+", "", s, flags=re.I)
    s = s.strip(" \t.,;:()[]{}\"',，。、；：的了和并在")
    return s


def _classify(label: str) -> str:
    low = label.lower()
    if re.search(r"\b(gene|mrna|protein|kinase|factor|receptor|p53|nf-?kb|mtor)\b", low):
        return "molecule"
    if re.search(r"\b(cell|cell line|tissue|organ|neuron|fibroblast)\b", low):
        return "cell"
    if re.search(r"\b(pathway|process|program|response|cycle|stage|phase)\b", low):
        return "process"
    if re.search(r"\b(mice|mouse|rat|patient|cohort|sample)\b", low):
        return "subject"
    if re.search(r"\b(compound|drug|inhibitor|agonist|antibody|nanoparticle)\b", low):
        return "reagent"
    return "entity"


def from_spec(spec: dict, source_text: str) -> tuple[list, list, list]:
    ents, rels, notes = [], [], []
    src_flat = re.sub(r"\s+", " ", source_text)
    raw_ents = spec.get("entities") or spec.get("nodes") or []
    for i, e in enumerate(raw_ents, start=1):
        if isinstance(e, str):
            label, extra = e, {}
        else:
            label = str(e.get("label") or e.get("name") or e.get("id") or "")
            extra = e
        label = _clean_label(label)
        if not label:
            notes.append({"kind": "entity_empty", "id": "E%02d" % i})
            continue
        quote = str(extra.get("source") or extra.get("quote") or label)
        span = _find_span(source_text, label) or _find_span(source_text, quote)
        status = "grounded" if span else "ungrounded"
        if status == "ungrounded":
            notes.append({"kind": "entity_ungrounded", "id": "E%02d" % i,
                          "label": label,
                          "detail": "label does not occur in the source text"})
        ents.append({
            "id": str(extra.get("id") or "E%02d" % i),
            "label": label,
            "type": str(extra.get("type") or _classify(label)),
            "group": str(extra.get("group") or ""),
            "source": {"quote": quote, "char_span": list(span) if span else None},
            "status": status,
        })

    by_id = {e["id"]: e for e in ents}
    by_label = {e["label"].lower(): e for e in ents}
    raw_rels = spec.get("relations") or spec.get("edges") or []
    for i, r in enumerate(raw_rels, start=1):
        if not isinstance(r, dict):
            notes.append({"kind": "relation_malformed", "id": "R%02d" % i})
            continue
        keys = ("subject", "source", "from", "head")
        subj = next((str(r[k]) for k in keys if r.get(k)), "")
        keys_o = ("object", "target", "to", "tail")
        obj = next((str(r[k]) for k in keys_o if r.get(k)), "")
        pred = str(r.get("predicate") or r.get("type") or r.get("relation") or "")
        s_ent = by_id.get(subj) or by_label.get(subj.lower())
        o_ent = by_id.get(obj) or by_label.get(obj.lower())
        if not s_ent or not o_ent:
            notes.append({"kind": "relation_dangling", "id": "R%02d" % i,
                          "subject": subj, "object": obj,
                          "detail": "endpoint not present in the entity list"})
            continue
        canon = pred.lower().replace(" ", "_")
        if canon not in RELATION_TYPES:
            for key in RELATION_TYPES:
                if canon and (canon in key or key in canon):
                    canon = key
                    break
        if canon not in RELATION_TYPES:
            notes.append({"kind": "relation_type_unknown", "id": "R%02d" % i,
                          "predicate": pred})
            continue
        quote = str(r.get("evidence") or r.get("quote") or "")
        span = _find_span(source_text, quote) if quote else None
        if quote and span is None:
            notes.append({"kind": "evidence_not_in_source", "id": "R%02d" % i,
                          "quote": quote,
                          "detail": "declared evidence quote absent from source"})
        direction, polarity, glyph = RELATION_TYPES[canon]
        rels.append({
            "id": str(r.get("id") or "R%02d" % i),
            "subject": s_ent["id"], "object": o_ent["id"],
            "predicate": canon,
            "direction": str(r.get("direction") or direction),
            "polarity": polarity,
            "glyph": str(r.get("glyph") or glyph),
            "condition": str(r.get("condition") or ""),
            "evidence": {"quote": quote, "char_span": list(span) if span else None},
            "status": "grounded" if (span or not quote) else "partial",
        })
    return ents, rels, notes


def _ground_label(source_text: str, label: str) -> tuple[str, tuple[int, int] | None]:
    """Shrink a label until it is a verbatim substring of the source."""
    cand = label
    for _ in range(6):
        span = _find_span(source_text, cand)
        if span:
            return cand, span
        toks = cand.split()
        if len(toks) <= 1:
            break
        cand = " ".join(toks[:-1]).strip(" ,;:")
    return label, None


def auto_extract(source_text: str, max_items: int = 24) -> tuple[list, list, list]:
    """Pattern extraction: '<A> <predicate> <B>' with capitalised or quoted heads."""
    notes: list[dict] = []
    ents: dict[str, dict] = {}
    rels: list[dict] = []

    def add_ent(label: str, span) -> dict:
        key = label.lower()
        if key not in ents:
            ents[key] = {
                "id": "E%02d" % (len(ents) + 1),
                "label": label,
                "type": _classify(label),
                "group": "",
                "source": {"quote": label, "char_span": list(span) if span else None},
                "status": "grounded" if span else "ungrounded",
            }
        return ents[key]

    sentences = SENT_SPLIT_RE.split(source_text)
    for sent in sentences:
        if len(rels) >= max_items:
            break
        sent = sent.strip()
        if not sent or len(sent) > 600:
            continue
        for pred in RELATION_TYPES:
            pat = _phrase_re(pred)
            for m in pat.finditer(sent):
                left = sent[:m.start()].strip(" ,;:")
                right = sent[m.end():].strip(" ,;:.")
                if not left or not right:
                    continue
                s_label = _head_phrase(left)
                o_label = _tail_phrase(right)
                if len(s_label) < 2 or len(o_label) < 2:
                    continue
                if not _is_clean_phrase(s_label) or not _is_clean_phrase(o_label):
                    continue
                if len(s_label.split()) > MAX_TOKENS or len(o_label.split()) > MAX_TOKENS:
                    continue
                s_label, s_span = _ground_label(source_text, s_label)
                o_label, o_span = _ground_label(source_text, o_label)
                if not s_span or not o_span:
                    continue
                if s_label.lower() == o_label.lower():
                    notes.append({"kind": "self_relation", "predicate": pred,
                                  "label": s_label})
                    continue
                s_ent = add_ent(s_label, s_span)
                o_ent = add_ent(o_label, o_span)
                key = (s_ent["id"], pred, o_ent["id"])
                if any((r["subject"], r["predicate"], r["object"]) == key for r in rels):
                    continue
                direction, polarity, glyph = RELATION_TYPES[pred]
                quote = sent[max(0, m.start() - 60):m.end() + 60].strip()
                qspan = _find_span(source_text, quote)
                rels.append({
                    "id": "R%02d" % (len(rels) + 1),
                    "subject": s_ent["id"], "object": o_ent["id"],
                    "predicate": pred, "direction": direction,
                    "polarity": polarity, "glyph": glyph, "condition": "",
                    "evidence": {"quote": quote,
                                 "char_span": list(qspan) if qspan else None},
                    "status": "grounded" if qspan else "partial",
                })
    if not rels:
        notes.append({"kind": "no_relation_found",
                      "detail": "prose did not contain a recognisable predicate; "
                                "supply graph.json or extend the vocabulary"})
    return list(ents.values()), rels, notes


def extract(ctx: dict, work_dir: Path) -> dict:
    text = ctx.get("source_text") or ""
    spec = ctx.get("spec")
    if isinstance(spec, dict) and (spec.get("entities") or spec.get("nodes")
                                   or spec.get("relations") or spec.get("edges")):
        ents, rels, notes = from_spec(spec, text)
        mode = "spec"
    else:
        ents, rels, notes = auto_extract(text)
        mode = "auto"

    # Only grounded entities enter the figure.
    keep = {e["id"] for e in ents if e["status"] == "grounded"}
    rels = [r for r in rels if r["subject"] in keep and r["object"] in keep]
    used = {r["subject"] for r in rels} | {r["object"] for r in rels}
    ents = [e for e in ents if e["id"] in keep]
    isolates = [e["id"] for e in ents if e["id"] not in used]
    for e in ents:
        if e["id"] in isolates:
            notes.append({"kind": "isolated_entity", "id": e["id"],
                          "label": e["label"],
                          "detail": "entity has no grounded relation"})

    ledger = {
        "schema": "diagram-ledger/v1",
        "case_id": ctx.get("case_id"),
        "mode": mode,
        "entities": ents,
        "relations": rels,
        "notes": notes,
        "counts": {
            "entities": len(ents),
            "relations": len(rels),
            "isolated": len(isolates),
            "grounded_relations": sum(1 for r in rels if r["status"] == "grounded"),
        },
    }
    dump_json(Path(work_dir) / "ledger.json", ledger)
    return ledger


if __name__ == "__main__":
    import argparse

    from ingest import normalise

    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    c = normalise(Path(a.input), Path(a.work))
    led = extract(c, Path(a.work))
    print('{"stage": "extract", "mode": "%s", "entities": %d, "relations": %d, '
          '"isolated": %d}' % (led["mode"], led["counts"]["entities"],
                               led["counts"]["relations"],
                               led["counts"]["isolated"]))
