"""Stage 2 - extract: build a grounded biological entity/relation ledger.

Two modes:
  * spec mode  - case provides graph.json; entities/relations/compartments come
                 from it but every label and evidence quote is still checked
                 against the source text. Unproven items are demoted, never fixed.
  * auto mode  - deterministic pattern extraction from prose (EN + ZH) using
                 the biological regulation vocabulary in ontology.py.

Ledger fields:
  entities[]  {id,label,type,compartment,species,aliases,source,status}
  relations[] {id,subject,predicate,object,glyph,polarity,effect,direction,
               evidence_strength,condition,feedback,evidence,status}
  aliases[]   merged synonyms / former names with their evidence
Nothing is invented: an entity whose label is absent from the source is marked
`ungrounded` and excluded from the figure, and reported in uncertainty.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import dump_json
from ontology import (
    RELATION_TYPES, SURFACE, EVIDENCE_STRENGTH, EVIDENCE_ORDER,
    entity_type, compartment_of, canonical_predicate, relation_attrs,
)

# phrase-level helpers reused from the verified generic extractor -------------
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
# Abstract process nouns are not entities: "expression", "cleavage" and
# "degradation" name an event in the sentence, not a node in the diagram.
NOISE_LABELS = {
    "expression", "activation", "cleavage", "degradation", "phosphorylation",
    "ubiquitination", "inhibition", "repression", "translocation", "signalling",
    "signaling", "accumulation", "complex", "signalling complex", "cascade",
    "pathway", "response", "effect", "level", "levels", "activity", "function",
    "proteins", "protein", "genes", "gene", "cells", "cell", "factor",
}
# "the expression of IL6" -> the entity is IL6, not the word "expression".
OF_LEAD_RE = re.compile(
    r"^(?:the\s+)?(?:expression|transcription|production|secretion|"
    r"accumulation|activation|cleavage|degradation|phosphorylation)\s+of\s+",
    re.I)
CLAUSE_RE = re.compile(
    r"(?:\b(?:and|but|so|while|whereas|then|which|that|who|because|since)\b"
    r"|并且|但是|同时|因此|其中|然而)", re.I)
SENT_SPLIT_RE = re.compile(r"(?<=[。！？])|(?<=[.!?])\s+|\n{2,}")
PHASE_SPLIT_RE = re.compile(r"[,;:。，、；：]")
LEAD_RE = re.compile(
    r"^(?:In parallel|In contrast|In addition|Finally|First|Second|Next|"
    r"Moreover|Furthermore|However|Therefore|Thus|Specifically|Notably|"
    r"Importantly|Because|Since|While|In)\b[,]?\s*", re.I)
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


def _strip_event_suffix(label: str) -> str:
    toks = label.split()
    if len(toks) > 1 and toks[-1].lower() in NOISE_LABELS:
        return " ".join(toks[:-1])
    return label


def _pick_comma_segment(s: str) -> str:
    parts = [p.strip() for p in PHASE_SPLIT_RE.split(s) if p.strip()]
    if not parts:
        return s
    for p in parts:
        if _is_clean_phrase(p) and len(p.split()) <= MAX_TOKENS:
            return p
    return parts[-1]


def _trim_tokens(tokens: list[str], head: bool) -> list[str]:
    out = list(tokens)
    while len(out) > 1:
        edge = out[0].lower().strip(",;:()") if head else out[-1].lower().strip(",;:().")
        stop = (STOP_HEAD | VERB_GLUE) if head else (STOP_TAIL | VERB_GLUE)
        if edge in stop:
            out = out[1:] if head else out[:-1]
        else:
            break
    return out


LOCATIVE_TAIL_RE = re.compile(
    r"\s+(?:to|into|within|inside|in)\s+(?:the\s+)?(?:nucleus|cytoplasm|"
    r"cytosol|membrane|plasma membrane|mitochondri\w*|organelle)\s*$", re.I)
AUX_TAIL_RE = re.compile(r"\s+(?:is|are|was|were|be|been|gets|get)\s*$", re.I)


TRAIL_CONJ_RE = re.compile(
    r"\s+(?:and|but|while|whereas|then|so|which|that)\s*$", re.I)


def _head_phrase(left: str) -> str:
    s = LEAD_RE.sub("", left.strip())
    # A trailing coordinator belongs to the next clause, not to this subject.
    prev = None
    while prev != s:
        prev = s
        s = TRAIL_CONJ_RE.sub("", s)
        # "NF-kB translocates to the nucleus" -> the mover is the subject, the
        # compartment is only a destination.
        s = LOCATIVE_TAIL_RE.sub("", s)
    # Passive voice: "CASP8 is activated" -> subject is CASP8, not the auxiliary.
    s = AUX_TAIL_RE.sub("", s)
    spans = list(_pred_boundary_re().finditer(s))
    if spans:
        rest = s[spans[-1].end():].strip(" ,;:")
        if rest.lower().startswith("by ") and "," not in rest and len(rest.split()) <= 4:
            # "CASP8 is activated by TNFR1 and cleaves ..." -> the clause
            # subject is CASP8; the agent belongs to the passive predicate.
            s = s[:spans[0].start()]
        elif rest:
            s = rest
        else:
            # Nothing but a predicate remains: the subject sits before it.
            s = s[:spans[0].start()]
    parts = [p for p in CLAUSE_RE.split(s) if p.strip()]
    if parts:
        s = parts[-1]
    s = _pick_comma_segment(s)
    if re.search(r"[\u4e00-\u9fff]", s) and not re.search(r"[A-Za-z]", s):
        head = re.split(r"[\s]", s)[-1]
        return _clean_label(head.strip("的了和并在"))
    toks = _trim_tokens(s.split()[-MAX_TOKENS:], head=False)
    for i, t in enumerate(toks):
        if i > 0 and t.lower().strip(",;:()") in (VERB_GLUE | set(RELATION_TYPES)):
            toks = toks[:i]
            break
    toks = _trim_tokens(toks, head=True)
    toks = _trim_tokens(toks, head=False)
    return _clean_label(" ".join(toks))


def _tail_phrase(right: str) -> str:
    s = right
    spans = list(_pred_boundary_re().finditer(s))
    if spans:
        s = s[:spans[0].start()]
    parts = [p for p in CLAUSE_RE.split(s) if p.strip()]
    if parts:
        s = parts[0]
    s = PHASE_SPLIT_RE.split(s)[0]
    s = OF_LEAD_RE.sub("", s)
    keep: list[str] = []
    for tok in s.split()[:MAX_TOKENS]:
        low = tok.lower().strip(",;:()")
        if keep and low in (STOP_TAIL | VERB_GLUE | set(RELATION_TYPES)):
            break
        keep.append(tok)
    keep = _trim_tokens(keep, head=False)
    return _clean_label(" ".join(keep))


def _phrase_re(canon: str) -> re.Pattern:
    forms = sorted(SURFACE.get(canon, [canon]), key=len, reverse=True)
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


# Leading Chinese locative/adverbial phrases belong to a clause, not to the
# biological entity (e.g. "在胞外结合" -> subject is not "在胞外").
_CJK_LEAD = re.compile(
    r"^(?:在胞外|到细胞核|到核内|在核内|核内|胞内|胞质内|胞质|胞外|膜上|"
    r"在膜上|在细胞质|在细胞核|同时|然后|其中|此外|并且|因此|从而|进而)")
_CJK_PAREN = re.compile(r"[（(][^）)]*[）)]")


def _clean_label(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw).strip(" \t.,;:()[]{}\"'")
    s = re.sub(r"^(?:the|a|an)\s+", "", s, flags=re.I)
    s = _CJK_PAREN.sub("", s).strip()
    # Repeat: a leading locative may be followed by another.
    for _ in range(3):
        s2 = _CJK_LEAD.sub("", s).strip()
        if s2 == s:
            break
        s = s2
    # A CJK clause often carries a trailing locative/comitative modifier
    # ("Wnt 配体在胞外", "DKK1 在胞外", "Wnt 与 Frizzled"). Cut at the modifier
    # when an ASCII/entity head is already present. Only for CJK-containing
    # strings, so English labels are untouched.
    if re.search(r"[\u4e00-\u9fff]", s):
        m = re.split(r"\s*(?:在胞外|在胞内|在核内|在膜上|在细胞质|在细胞核|"
                     r"在与|与|和)\s*", s, maxsplit=1)
        if len(m) > 1 and len(m[0].strip()) >= 2:
            s = m[0].strip()
    return s.strip(" \t.,;:()[]{}\"',，。、；：的了和并在")


def _ground_label(source_text: str, label: str) -> tuple[str, tuple[int, int] | None]:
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


def _strength(value, source_text: str, evidence: str) -> str:
    v = str(value or "").strip().lower()
    if v in EVIDENCE_STRENGTH:
        return v
    # Honest default: a verbatim evidence quote is direct, otherwise inferred.
    if evidence and _find_span(source_text, evidence):
        return "direct"
    return "inferred"


def from_spec(spec: dict, ctx: dict) -> tuple[list, list, list, list]:
    text = ctx.get("source_text") or ""
    ents, rels, notes, alias_rows = [], [], [], []
    declarations = ctx.get("declarations") or {}
    alias_map = {str(k).lower(): str(v) for k, v in (ctx.get("aliases") or {}).items()}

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
        span = _find_span(text, label) or _find_span(text, quote)
        status = "grounded" if span else "ungrounded"
        if status == "ungrounded":
            notes.append({"kind": "entity_ungrounded", "id": "E%02d" % i,
                          "label": label,
                          "detail": "label does not occur in the source text"})
        etype = entity_type(label, str(extra.get("type") or ""))
        comp = compartment_of(extra.get("compartment") or
                              declarations.get(label, {}).get("compartment")
                              if isinstance(declarations.get(label), dict) else
                              extra.get("compartment"))
        species = str(extra.get("species") or ctx.get("species") or "")
        aliases = extra.get("aliases") or extra.get("alias") or []
        if isinstance(aliases, str):
            aliases = [aliases]
        # canonical alias map applied to any declared synonym too
        canon_alias = alias_map.get(label.lower())
        if canon_alias and canon_alias not in aliases:
            aliases.append(canon_alias)
        ents.append({
            "id": str(extra.get("id") or "E%02d" % i),
            "label": label, "type": etype,
            "compartment": comp or "",
            "species": species,
            "aliases": [str(a) for a in aliases],
            "source": {"quote": quote, "char_span": list(span) if span else None},
            "status": status,
        })
        for a in aliases:
            alias_rows.append({"entity": str(extra.get("id") or "E%02d" % i),
                               "alias": str(a),
                               "in_source": bool(_find_span(text, str(a)))})

    by_id = {e["id"]: e for e in ents}
    by_label = {e["label"].lower(): e for e in ents}
    # alias lookup lets relations reference former names / synonyms
    for e in ents:
        for a in e["aliases"]:
            by_label.setdefault(str(a).lower(), e)

    raw_rels = spec.get("relations") or spec.get("edges") or []
    for i, r in enumerate(raw_rels, start=1):
        if not isinstance(r, dict):
            notes.append({"kind": "relation_malformed", "id": "R%02d" % i})
            continue
        subj = next((str(r[k]) for k in ("subject", "source", "from", "head") if r.get(k)), "")
        obj = next((str(r[k]) for k in ("object", "target", "to", "tail") if r.get(k)), "")
        pred_raw = str(r.get("predicate") or r.get("type") or r.get("relation") or "")
        s_ent = by_id.get(subj) or by_label.get(subj.lower())
        o_ent = by_id.get(obj) or by_label.get(obj.lower())
        if not s_ent or not o_ent:
            notes.append({"kind": "relation_dangling", "id": "R%02d" % i,
                          "subject": subj, "object": obj,
                          "detail": "endpoint not present in the entity list"})
            continue
        canon = canonical_predicate(pred_raw)
        if canon is None:
            notes.append({"kind": "relation_type_unknown", "id": "R%02d" % i,
                          "predicate": pred_raw,
                          "detail": "predicate not in biological ontology"})
            continue
        attrs = relation_attrs(canon)
        quote = str(r.get("evidence") or r.get("quote") or "")
        span = _find_span(text, quote) if quote else None
        if quote and span is None:
            notes.append({"kind": "evidence_not_in_source", "id": "R%02d" % i,
                          "quote": quote,
                          "detail": "declared evidence quote absent from source"})
        rels.append({
            "id": str(r.get("id") or "R%02d" % i),
            "subject": s_ent["id"], "object": o_ent["id"],
            "predicate": canon,
            "direction": str(r.get("direction") or attrs["direction"]),
            "glyph": str(r.get("glyph") or attrs["glyph"]),
            "polarity": attrs["polarity"], "effect": attrs["effect"],
            "evidence_strength": _strength(r.get("evidence_strength"), text, quote),
            "condition": str(r.get("condition") or ""),
            "feedback": bool(r.get("feedback", False)),
            "evidence": {"quote": quote, "char_span": list(span) if span else None},
            "status": "grounded" if (span or not quote) else "partial",
        })
    return ents, rels, notes, alias_rows


def auto_extract(ctx: dict, max_items: int = 30) -> tuple[list, list, list, list]:
    text = ctx.get("source_text") or ""
    notes: list[dict] = []
    ents: dict[str, dict] = {}
    rels: list[dict] = []
    alias_rows: list[dict] = []
    alias_map = {str(k).lower(): str(v) for k, v in (ctx.get("aliases") or {}).items()}

    declarations = ctx.get("declarations") or {}
    decl_comp = {}
    for k, v in declarations.items():
        if isinstance(v, dict) and v.get("compartment"):
            decl_comp[str(k).lower()] = v.get("compartment")
        elif isinstance(v, str):
            c = compartment_of(v)
            if c:
                decl_comp[str(k).lower()] = c

    def add_ent(label: str, span) -> dict:
        key = label.lower()
        if key not in ents:
            comp = compartment_of(decl_comp.get(key)) if decl_comp.get(key) else None
            ents[key] = {
                "id": "E%02d" % (len(ents) + 1),
                "label": label, "type": entity_type(label),
                "compartment": comp or "",
                "species": str(ctx.get("species") or ""),
                "aliases": [alias_map[key]] if key in alias_map else [],
                "source": {"quote": label, "char_span": list(span) if span else None},
                "status": "grounded" if span else "ungrounded",
            }
            if key in alias_map:
                alias_rows.append({"entity": ents[key]["id"],
                                   "alias": alias_map[key],
                                   "in_source": bool(_find_span(text, alias_map[key]))})
        return ents[key]

    for sent in SENT_SPLIT_RE.split(text):
        if len(rels) >= max_items:
            break
        sent = sent.strip()
        if not sent or len(sent) > 600:
            continue
        for canon in RELATION_TYPES:
            pat = _phrase_re(canon)
            for m in pat.finditer(sent):
                left = sent[:m.start()].strip(" ,;:")
                right = sent[m.end():].strip(" ,;:.")
                if not left or not right:
                    continue
                # Passive voice carries the agent in "by X"; the semantic
                # direction is X -> subject, so the endpoints are swapped.
                passive = bool(re.match(r"^by\s+", right)) and bool(
                    re.search(r"\b(?:is|are|was|were|be|been|gets|get)\s*$", left))
                if passive:
                    s_label = _head_phrase(re.sub(r"^by\s+", "", right))
                    o_label = _head_phrase(re.sub(
                        r"\s+(?:is|are|was|were|be|been|gets|get)\s*$", "", left))
                else:
                    s_label = _head_phrase(left)
                    o_label = _tail_phrase(right)
                if len(s_label) < 2 or len(o_label) < 2:
                    continue
                if not _is_clean_phrase(s_label) or not _is_clean_phrase(o_label):
                    continue
                if len(s_label.split()) > MAX_TOKENS or len(o_label.split()) > MAX_TOKENS:
                    continue
                s_label = alias_map.get(s_label.lower(), s_label)
                o_label = alias_map.get(o_label.lower(), o_label)
                s_label, s_span = _ground_label(text, s_label)
                o_label, o_span = _ground_label(text, o_label)
                if not s_span or not o_span:
                    continue
                # "NF-kB activation" -> the node is NF-kB; the event word is not
                # part of the entity name.
                s_label = _strip_event_suffix(s_label)
                o_label = _strip_event_suffix(o_label)
                if s_label.lower() in NOISE_LABELS or o_label.lower() in NOISE_LABELS:
                    notes.append({"kind": "noise_label_skipped",
                                  "label": s_label if s_label.lower() in NOISE_LABELS
                                           else o_label,
                                  "predicate": canon,
                                  "detail": "abstract process noun, not an entity"})
                    continue
                if s_label.lower() == o_label.lower():
                    notes.append({"kind": "self_relation", "predicate": canon,
                                  "label": s_label})
                    continue
                s_is_comp = entity_type(s_label) == "compartment"
                o_is_comp = entity_type(o_label) == "compartment"
                if (s_is_comp or o_is_comp) and canon != "localizes_in":
                    # "NF-kB translocates to the nucleus" names a destination,
                    # not a second molecule; keep the mover, drop the location.
                    notes.append({"kind": "compartment_not_entity",
                                  "label": s_label if s_is_comp else o_label,
                                  "predicate": canon,
                                  "detail": "compartment used as a location, not a node"})
                    if s_is_comp and not o_is_comp:
                        continue
                    if o_is_comp and not s_is_comp:
                        continue
                    continue
                s_ent = add_ent(s_label, s_span)
                o_ent = add_ent(o_label, o_span)
                attrs = relation_attrs(canon)
                # Collapse near-duplicate edges: same endpoints + same effect
                # (e.g. activates/promotes) is one relation, not two. Distinct
                # effects on the same pair (phosphorylates + inhibits) survive.
                key = (s_ent["id"], o_ent["id"], attrs["effect"])
                if any((r["subject"], r["object"], r.get("effect")) == key
                       for r in rels):
                    continue
                quote = sent[max(0, m.start() - 60):m.end() + 60].strip()
                qspan = _find_span(text, quote)
                rels.append({
                    "id": "R%02d" % (len(rels) + 1),
                    "subject": s_ent["id"], "object": o_ent["id"],
                    "predicate": canon, "direction": attrs["direction"],
                    "glyph": attrs["glyph"], "polarity": attrs["polarity"],
                    "effect": attrs["effect"], "evidence_strength": "direct",
                    "condition": "", "feedback": False,
                    "evidence": {"quote": quote,
                                 "char_span": list(qspan) if qspan else None},
                    "status": "grounded" if qspan else "partial",
                })
    if not rels:
        notes.append({"kind": "no_relation_found",
                      "detail": "prose did not contain a recognisable biological "
                                "predicate; supply graph.json or extend the vocabulary"})
    return list(ents.values()), rels, notes, alias_rows


def extract(ctx: dict, work_dir: Path) -> dict:
    text = ctx.get("source_text") or ""
    spec = ctx.get("spec")
    if isinstance(spec, dict) and (spec.get("entities") or spec.get("nodes")
                                   or spec.get("relations") or spec.get("edges")):
        ents, rels, notes, aliases = from_spec(spec, ctx)
        mode = "spec"
    else:
        ents, rels, notes, aliases = auto_extract(ctx)
        mode = "auto"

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
        "schema": "pathway-ledger/v1",
        "case_id": ctx.get("case_id"),
        "mode": mode,
        "entities": ents,
        "relations": rels,
        "aliases": aliases,
        "notes": notes,
        "counts": {
            "entities": len(ents),
            "relations": len(rels),
            "isolated": len(isolates),
            "grounded_relations": sum(1 for r in rels if r["status"] == "grounded"),
            "modifications": sum(1 for r in rels if r.get("effect") == "modification"),
            "transport": sum(1 for r in rels if r.get("effect") == "transport"),
            "inhibitions": sum(1 for r in rels if r.get("effect") == "inhibition"),
        },
    }
    dump_json(Path(work_dir) / "ledger.json", ledger)
    return ledger
