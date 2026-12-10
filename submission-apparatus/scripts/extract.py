"""Stage 2 - extract a grounded apparatus / workflow ledger.

Two modes, both evidence-bound:

  * spec mode  - case supplies an explicit graph/components/connections,
                 steps/flows or stages/milestones spec. Every label and every
                 evidence quote must still occur in the source text; anything
                 unproven is demoted and excluded from the figure.
  * auto mode  - deterministic extraction of numbered steps, declared component
                 lists and typed connection/flow verbs from prose (ZH + EN).

A drawn label is *never* invented from a topic label or a domain prior.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import dump_json
from ontology import (
    RELATION_TYPES, SURFACE, EVIDENCE_STRENGTH, ZONES,
    entity_type, zone_of, canonical_predicate, relation_attrs,
    step_value, strip_marker,
)

CLAUSE_RE = re.compile(
    r"(?:\b(?:and|but|so|while|whereas|then|which|that|who|because|since)\b"
    r"|并且|但是|同时|因此|其中|然而|随后|然后)", re.I)
SENT_SPLIT_RE = re.compile(r"(?<=[。！？])|(?<=[.!?])\s+|\n{2,}|\n")
PHASE_SPLIT_RE = re.compile(r"[,;:。，、；：]")
# "Step 1:", "1)", "(1)", "步骤 1", "第 1 步" - a step may start mid-paragraph.
STEP_MARK_RE = re.compile(
    r"(?:\bStep\s*\d+\b\s*[:：.]?|步骤\s*\d+|第\s*\d+\s*步"
    r"|\(\d+\)|\b\d+[.)]\s)", re.I)
STOP_HEAD = {
    "and", "or", "but", "the", "a", "an", "of", "in", "on", "at", "by", "with",
    "which", "that", "so", "then", "while", "because", "since", "as", "to",
    "from", "for", "into", "onto", "than", "also", "both", "thereby", "thus",
    "therefore", "however", "finally", "next", "this", "these", "those", "its",
    "their", "is", "are", "was", "were", "be", "has", "have", "had", "can",
    "may", "might", "will", "would", "could", "does", "do", "did", "not",
    "we", "our", "it", "through", "after", "before", "via", "using",
}
STOP_TAIL = {
    "and", "or", "the", "a", "an", "of", "in", "on", "at", "by", "with",
    "which", "that", "to", "from", "for", "into", "onto", "than", "as",
    "is", "are", "was", "were", "be", "been", "has", "have", "had", "can",
    "may", "might", "will", "would", "could", "does", "do", "did", "not",
    "also", "both", "thereby", "hence", "therefore", "however", "so", "thus",
    "then", "its", "their", "this", "these", "those", "and the",
}
VERB_GLUE = {
    "accumulates", "accumulate", "becomes", "become", "causes", "cause",
    "keeps", "keep", "leads", "lead", "makes", "make", "made", "occurring",
    "occurs", "occur", "remains", "remain", "requires", "require", "results",
    "result", "suggests", "suggest", "indicates", "shows", "show", "found",
    "observed", "required", "takes", "place", "performed", "used", "using",
}
MAX_TOKENS = 6
MAX_CJK = 18
_PRED_BOUNDARY = None


def _pred_boundary_re() -> re.Pattern:
    global _PRED_BOUNDARY
    if _PRED_BOUNDARY is None:
        forms = sorted({f for forms in SURFACE.values() for f in forms},
                       key=len, reverse=True)
        alt = "|".join(re.escape(f) for f in forms)
        _PRED_BOUNDARY = re.compile(
            r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % alt, re.I)
    return _PRED_BOUNDARY


def _phrase_re(canon: str) -> re.Pattern:
    forms = sorted(SURFACE.get(canon, [canon]), key=len, reverse=True)
    alt = "|".join(re.escape(f) for f in forms)
    pat = r"(?<![A-Za-z0-9])(?:%s)" % alt
    if all(re.match(r"[A-Za-z]", f) for f in forms):
        pat += r"(?![A-Za-z0-9])"
    return re.compile(pat, re.I)


def _find_span(text: str, quote: str) -> tuple[int, int] | None:
    if not quote:
        return None
    i = text.find(quote)
    if i >= 0:
        return i, i + len(quote)
    flat = re.sub(r"\s+", " ", text)
    j = flat.find(re.sub(r"\s+", " ", quote))
    if j >= 0:
        return j, j + len(quote)
    return None


def _clean_label(raw: str) -> str:
    s = strip_marker(raw)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.strip(" \t.,;:()[]{}\"'，。、；：")
    s = re.sub(r"^(?:the|a|an)\s+", "", s, flags=re.I)
    for _ in range(2):
        s2 = re.sub(r"^(?:在|然后|接着|随后|首先|其次|最后|通过|经由|将|把)\s*", "", s)
        if s2 == s:
            break
        s = s2.strip()
    return s.strip(" \t.,;:()[]{}\"'，。、；：的了和并在")


def _ground_label(text: str, label: str) -> tuple[str, tuple[int, int] | None]:
    cand = label
    for _ in range(5):
        span = _find_span(text, cand)
        if span:
            return cand, span
        toks = cand.split()
        if len(toks) <= 1:
            break
        cand = " ".join(toks[:-1]).strip(" ,;:")
    return label, None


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


PARTICIPLE_LEAD_RE = re.compile(
    r"^(?:fitted|placed|mounted|connected|attached|equipped|heated|cooled|"
    r"charged|added|held|stirred|sealed|capped|inserted|immersed|"
    r"positioned|suspended|linked|joined|fed|filled|driven|pumped)\b",
    re.I)


def _reject_label(label: str) -> str:
    """Return a reason when a candidate label is not an apparatus noun."""
    if not label:
        return "empty"
    if STEP_MARK_RE.match(label) or re.match(r"^(?:Step|步骤|第\s*\d+\s*步)\b", label, re.I):
        return "step_marker"
    if PARTICIPLE_LEAD_RE.match(label):
        return "participial_phrase"
    toks = [x.lower().strip(",;:().") for x in label.split()]
    if any(x in VERB_GLUE for x in toks):
        return "verb_glue"
    if len(toks) > MAX_TOKENS:
        return "too_many_tokens"
    if re.search(r"[.!?。！？]\s", label):
        return "sentence_fragment"
    # Measurements are conditions, not apparatus: "80 C", "2 mL/min", "10 g".
    if re.fullmatch(r"[\d.,]+\s*(?:[CFK]|mL|ml|L|g|mg|kg|min|h|s|rpm|bar|kPa|MPa|%)"
                    r"(?:\s*/\s*\w+)?", label):
        return "measurement"
    if re.fullmatch(r"[\d.,]+", label):
        return "measurement"
    # Ports/positions of a vessel are places on a component, not components.
    if re.fullmatch(r"(?:the\s+)?(?:central|left|right|side|upper|lower|top|bottom)"
                    r"\s+(?:neck|arm|port|inlet|outlet|end|side)", label, re.I):
        return "port_location"
    return ""


PASSIVE_RE = re.compile(
    r"^(?P<subj>.+?)\s+(?:was|were|is|are|has been|have been|been)\s+"
    r"\w+(?:ed|ted|led|ted|wn|en)\b", re.I)
PARTICIPLE_PP_RE = re.compile(
    r"^(?:.*?\b(?P<part>fitted|placed|mounted|connected|attached|equipped|heated|"
    r"cooled|charged|added|held|stirred|sealed|capped|inserted|immersed|"
    r"positioned|suspended|linked|joined|fed|filled|driven|pumped)\b)\s+"
    r"(?:in|on|to|at|into|onto|through|with)\s+", re.I)


def _recover_subject(label: str) -> str:
    """Turn a passive/participial fragment into the noun it describes.

    "fitted to the central neck"        -> ""            (no subject)
    "A condenser was fitted to ..."     -> "A condenser"
    "an oil bath heated to 80 C"        -> "an oil bath"
    """
    s = label.strip()
    m = PASSIVE_RE.match(s)
    if m:
        return m.group("subj").strip()
    m = PARTICIPLE_PP_RE.match(s)
    if m:
        return s[m.end():].strip()
    return s


def _head_phrase(left: str) -> str:
    s = left.strip()
    spans = list(_pred_boundary_re().finditer(s))
    if spans:
        s = s[spans[-1].end():]
    parts = [p for p in CLAUSE_RE.split(s) if p.strip()]
    if parts:
        s = parts[-1]
    s = PHASE_SPLIT_RE.split(s)[-1].strip()
    if re.search(r"[\u4e00-\u9fff]", s) and not re.search(r"[A-Za-z]{2,}", s):
        return _clean_label(s[-MAX_CJK:])
    toks = _trim_tokens(s.split()[-MAX_TOKENS:], head=True)
    toks = _trim_tokens(toks, head=False)
    return _clean_label(_recover_subject(" ".join(toks)))


def _tail_phrase(right: str) -> str:
    s = right.strip()
    spans = list(_pred_boundary_re().finditer(s))
    if spans:
        s = s[:spans[0].start()]
    parts = [p for p in CLAUSE_RE.split(s) if p.strip()]
    if parts:
        s = parts[0]
    s = PHASE_SPLIT_RE.split(s)[0].strip()
    if re.search(r"[\u4e00-\u9fff]", s) and not re.search(r"[A-Za-z]{2,}", s):
        return _clean_label(s[:MAX_CJK])
    keep = []
    for tok in s.split()[:MAX_TOKENS]:
        low = tok.lower().strip(",;:()")
        if keep and low in (STOP_TAIL | VERB_GLUE | set(RELATION_TYPES)):
            break
        keep.append(tok)
    keep = _trim_tokens(keep, head=False)
    return _clean_label(" ".join(keep))


def _strength(value, text: str, evidence: str) -> str:
    v = str(value or "").strip().lower()
    if v in EVIDENCE_STRENGTH:
        return v
    if evidence and _find_span(text, evidence):
        return "direct"
    return "inferred"


def _zones_from_spec(spec: dict, ctx: dict) -> list[dict]:
    raw = spec.get("zones") or spec.get("stages") or ctx.get("zones") or []
    out = []
    if isinstance(raw, dict):
        raw = [{"id": k, **(v if isinstance(v, dict) else {"label": v})}
               for k, v in raw.items()]
    for i, item in enumerate(raw, start=1):
        if isinstance(item, str):
            key, label, order = f"Z{i:02d}", item, i
        elif isinstance(item, dict):
            label = str(item.get("label") or item.get("name") or
                        item.get("id") or "")
            order = item.get("order", i)
            key = str(item.get("id") or item.get("key") or
                      zone_of(label) or f"Z{i:02d}")
        else:
            continue
        if not label:
            continue
        canonical = zone_of(label)
        if canonical and canonical in ZONES and not item_is_custom(item):
            key, meta = canonical, ZONES[canonical]
        else:
            meta = {"order": order, "label": label, "fill": "#F7F8FA"}
        out.append({"key": key, "label": label, "order": int(order),
                    "fill": meta["fill"], "declared": True})
    return out


def item_is_custom(item) -> bool:
    if isinstance(item, str):
        return zone_of(item) is None
    if not isinstance(item, dict):
        return True
    if item.get("order") is not None:
        return True
    return zone_of(str(item.get("id") or item.get("key") or
                       item.get("label") or item.get("name") or "")) is None


def from_spec(spec: dict, ctx: dict) -> tuple[list, list, list, list, list, list]:
    text = ctx.get("source_text") or ""
    zones = _zones_from_spec(spec, ctx)
    zone_by_label = {z["label"].lower(): z["key"] for z in zones}
    zone_by_label.update({z["key"].lower(): z["key"] for z in zones})
    declarations = ctx.get("declarations") or {}
    ents, rels, notes, aliases, steps = [], [], [], [], []

    def add_entity(label, extra, default_type="component", prefix="E") -> dict:
        label = _clean_label(str(label or ""))
        if not label:
            return None
        quote = str(extra.get("source") or extra.get("quote") or label)
        span = _find_span(text, label) or _find_span(text, quote)
        status = "grounded" if span else "ungrounded"
        if status == "ungrounded":
            notes.append({"kind": "entity_ungrounded", "label": label,
                          "detail": "label does not occur in the source text"})
        decl = declarations.get(label, {})
        dzone = extra.get("zone") or extra.get("stage") or extra.get("compartment")
        if not dzone and isinstance(decl, dict):
            dzone = decl.get("zone") or decl.get("stage") or decl.get("compartment")
        zkey = zone_of(str(dzone)) if dzone else None
        if not zkey and label.lower() in zone_by_label:
            zkey = zone_by_label[label.lower()]
        etype = entity_type(label, str(extra.get("type") or extra.get("kind") or
                                       (decl.get("type") if isinstance(decl, dict) else "")))
        ent = {
            "id": str(extra.get("id") or "%s%02d" % (prefix, len(ents) + 1)),
            "label": label, "type": etype, "zone": zkey or "",
            "step": int(extra.get("step") or extra.get("number") or 0) or None,
            "aliases": [str(a) for a in
                        (extra.get("aliases") or extra.get("alias") or [])],
            "source": {"quote": quote, "char_span": list(span) if span else None},
            "status": status,
        }
        ents.append(ent)
        for a in ent["aliases"]:
            aliases.append({"entity": ent["id"], "alias": a,
                            "in_source": bool(_find_span(text, a))})
        return ent

    raw_ents = (spec.get("entities") or spec.get("nodes") or
                spec.get("components") or [])
    if isinstance(raw_ents, dict):
        raw_ents = [{"id": k, **(v if isinstance(v, dict) else {"label": v})}
                    for k, v in raw_ents.items()]
    for item in raw_ents:
        if isinstance(item, str):
            label, extra = item, {}
        elif isinstance(item, dict):
            label = str(item.get("label") or item.get("name") or item.get("id") or "")
            extra = item
        else:
            continue
        add_entity(label, extra)

    raw_steps = spec.get("steps") or spec.get("operations") or []
    if isinstance(raw_steps, dict):
        raw_steps = [{"number": k, **(v if isinstance(v, dict) else {"label": v})}
                     for k, v in raw_steps.items()]
    for i, item in enumerate(raw_steps, start=1):
        if isinstance(item, str):
            num = step_value(item) or i
            label, extra = strip_marker(item), {"step": num}
        elif isinstance(item, dict):
            label = str(item.get("label") or item.get("name") or
                        item.get("action") or item.get("text") or "")
            num = step_value(label) or item.get("number") or item.get("step") or i
            extra = {**item, "step": num, "label": strip_marker(label)}
            label = strip_marker(label)
        else:
            continue
        ent = add_entity(label, extra, default_type="step", prefix="S")
        if ent:
            ent["type"] = "step"
            steps.append({"number": int(extra["step"]), "label": ent["label"],
                          "entity": ent["id"], "zone": ent["zone"],
                          "source": ent["source"]})
            if not ent["zone"]:
                ent["zone"] = ""

    by_id = {e["id"]: e for e in ents}
    by_label = {e["label"].lower(): e for e in ents}
    for e in ents:
        for a in e["aliases"]:
            by_label.setdefault(a.lower(), e)

    # Numbered steps imply order only when the numbers are distinct. The
    # relation remains `inferred` unless an explicit evidence quote is given.
    ordered = sorted({s["number"]: s for s in steps}.values(),
                     key=lambda s: s["number"])
    for a, b in zip(ordered, ordered[1:]):
        if b["number"] == a["number"] + 1:
            rid = "R%02d" % (len(rels) + 1)
            rels.append({
                "id": rid, "subject": a["entity"], "object": b["entity"],
                "predicate": "step_next", **relation_attrs("step_next"),
                "condition": "", "feedback": False,
                "evidence_strength": "inferred",
                "evidence": {"quote": "", "char_span": None},
                "status": "inferred",
            })

    raw_rels = (spec.get("relations") or spec.get("edges") or
                spec.get("connections") or spec.get("flows") or [])
    if isinstance(raw_rels, dict):
        raw_rels = [dict(v, id=k) if isinstance(v, dict) else
                    {"id": k, "predicate": v} for k, v in raw_rels.items()]
    for i, r in enumerate(raw_rels, start=1):
        if not isinstance(r, dict):
            notes.append({"kind": "relation_malformed", "id": "R%02d" % i})
            continue
        subj = next((str(r[k]) for k in
                     ("subject", "source", "from", "head", "start") if r.get(k)), "")
        obj = next((str(r[k]) for k in
                    ("object", "target", "to", "tail", "end") if r.get(k)), "")
        s_ent = by_id.get(subj) or by_label.get(subj.lower())
        o_ent = by_id.get(obj) or by_label.get(obj.lower())
        if not s_ent or not o_ent:
            notes.append({"kind": "relation_dangling", "id": "R%02d" % i,
                          "subject": subj, "object": obj,
                          "detail": "endpoint not present in the entity list"})
            continue
        pred_raw = str(r.get("predicate") or r.get("type") or r.get("kind") or
                       r.get("relation") or "")
        if not pred_raw:
            pred_raw = "flows_to" if "flow" in str(r.get("role") or "").lower() \
                or "flow" in str(r.get("source_flow") or "") else "connects_to"
        canon = canonical_predicate(pred_raw)
        if canon is None:
            notes.append({"kind": "relation_type_unknown", "id": "R%02d" % i,
                          "predicate": pred_raw,
                          "detail": "predicate not in apparatus ontology"})
            continue
        attrs = relation_attrs(canon)
        quote = str(r.get("evidence") or r.get("quote") or "")
        span = _find_span(text, quote) if quote else None
        if quote and span is None:
            notes.append({"kind": "evidence_not_in_source", "id": "R%02d" % i,
                          "quote": quote,
                          "detail": "declared evidence quote absent from source"})
        duplicate = any(x["subject"] == s_ent["id"] and x["object"] == o_ent["id"]
                        and x["predicate"] == canon for x in rels)
        if duplicate:
            notes.append({"kind": "relation_duplicate", "id": "R%02d" % i,
                          "predicate": canon, "subject": subj, "object": obj})
            continue
        rels.append({
            "id": str(r.get("id") or "R%02d" % (len(rels) + 1)),
            "subject": s_ent["id"], "object": o_ent["id"], "predicate": canon,
            "direction": str(r.get("direction") or attrs["direction"]),
            "glyph": attrs["glyph"], "polarity": attrs["polarity"],
            "effect": attrs["effect"],
            "evidence_strength": _strength(r.get("evidence_strength"), text, quote),
            "condition": str(r.get("condition") or ""),
            "feedback": bool(r.get("feedback", attrs["direction"] == "backward")),
            "evidence": {"quote": quote, "char_span": list(span) if span else None},
            "status": "grounded" if (span or not quote) else "partial",
        })
    return ents, rels, notes, aliases, steps, zones


def auto_extract(ctx: dict, max_items: int = 36) -> tuple[list, list, list, list, list, list]:
    text = ctx.get("source_text") or ""
    notes, aliases, steps = [], [], []
    ents: dict[str, dict] = {}
    rels: list[dict] = []
    zones = _zones_from_spec({}, ctx)
    declarations = ctx.get("declarations") or {}
    alias_map = {str(k).lower(): str(v) for k, v in (ctx.get("aliases") or {}).items()}

    def add_ent(label: str, span, etype="component", zone="", step=None) -> dict:
        label = _clean_label(label)
        key = label.lower()
        if key not in ents:
            ents[key] = {
                "id": "E%02d" % (len(ents) + 1), "label": label,
                "type": entity_type(label, str((declarations.get(label) or {}).get("type")
                                               if isinstance(declarations.get(label), dict) else "")),
                "zone": zone_of(zone) or "", "step": step,
                "aliases": [alias_map[key]] if key in alias_map else [],
                "source": {"quote": label, "char_span": list(span) if span else None},
                "status": "grounded" if span else "ungrounded",
            }
            if key in alias_map:
                aliases.append({"entity": ents[key]["id"], "alias": alias_map[key],
                                "in_source": bool(_find_span(text, alias_map[key]))})
        elif step and ents[key]["step"] is None:
            ents[key]["step"] = step
        return ents[key]

    def merge_variants() -> None:
        """Fold "250 mL three-neck round-bottom flask" onto an existing "flask"."""
        by_head: dict[str, str] = {}
        for key, ent in ents.items():
            head = ent["label"].split()[-1].lower().strip(",;:()")
            cur = by_head.get(head)
            # The shortest label is the canonical name; longer ones are
            # descriptive variants ("250 mL three-neck round-bottom flask").
            if cur is None or len(ents[key]["label"].split()) < len(ents[cur]["label"].split()):
                by_head[head] = key
        for key in list(ents):
            ent = ents[key]
            head = ent["label"].split()[-1].lower().strip(",;:()")
            owner_key = by_head.get(head)
            if owner_key and owner_key != key and len(ents[owner_key]["label"].split()) < len(ent["label"].split()):
                owner = ents[owner_key]
                if ent["label"].lower() != owner["label"].lower():
                    aliases.append({"entity": owner["id"], "alias": ent["label"],
                                    "in_source": True})
                    owner["aliases"] = list(dict.fromkeys(owner.get("aliases", []) + [ent["label"]]))
                    # Relations already built must follow the merge, otherwise
                    # they point at an entity that no longer exists.
                    for rel in rels:
                        if rel["subject"] == ent["id"]:
                            rel["subject"] = owner["id"]
                        if rel["object"] == ent["id"]:
                            rel["object"] = owner["id"]
                    for st in steps:
                        if st.get("entity") == ent["id"]:
                            st["entity"] = owner["id"]
                    del ents[key]

    # 1) numbered steps: the strongest ordering evidence in prose.
    #    Steps may be one per line or packed into a single paragraph, so the
    #    marker is searched anywhere, not only at line starts.
    step_marks = list(STEP_MARK_RE.finditer(text))
    for i, sm in enumerate(step_marks):
        num = step_value(sm.group(0)) or (i + 1)
        start = sm.end()
        end = step_marks[i + 1].start() if i + 1 < len(step_marks) else len(text)
        body = text[start:end].strip(" :：,;，；\t")
        # Stop at the sentence end so the label is the step action only.
        body = re.split(r"(?<=[.!?。！？])\s", body)[0].strip()
        label = _clean_label(body)
        if len(label) < 2 or len(label) > 90:
            continue
        if any(s["number"] == num for s in steps):
            continue
        span = _find_span(text, label)
        ent = add_ent(label, span, "step", step=num)
        ent["type"] = "step"
        steps.append({"number": num, "label": label, "entity": ent["id"],
                      "zone": ent["zone"], "source": ent["source"]})
    ordered = sorted({s["number"]: s for s in steps}.values(),
                     key=lambda s: s["number"])
    for a, b in zip(ordered, ordered[1:]):
        if b["number"] == a["number"] + 1:
            attrs = relation_attrs("step_next")
            rels.append({
                "id": "R%02d" % (len(rels) + 1), "subject": a["entity"],
                "object": b["entity"], "predicate": "step_next", **attrs,
                "condition": "", "feedback": False, "evidence_strength": "inferred",
                "evidence": {"quote": "", "char_span": None}, "status": "inferred",
            })

    # 2) declared component lists ("装置由 A、B 和 C 组成" / "consists of ...")
    list_re = re.compile(
        r"(?:装置|系统|设备|apparatus|system|setup)\s*"
        r"(?:由|包括|包含|consists\s+of|comprises|includes)\s*"
        r"([^\n。；;]{4,220})", re.I)
    for m in list_re.finditer(text):
        chunk = m.group(1)
        parts = [p.strip() for p in re.split(r"[,，、;；]|(?:\s+and\s+)|(?:\s+与\s+)|(?:\s+和\s+)", chunk)
                 if p.strip()]
        for part in parts:
            label = re.sub(r"(?:组成|构成|等|以及|and the rest)$", "", part).strip()
            label = _clean_label(label)
            if len(label) < 2 or len(label) > 40:
                continue
            span = _find_span(text, label)
            if span:
                add_ent(label, span)

    # 3) typed connections and flows, matched inside one sentence so a label
    #    can never absorb the previous sentence.
    for sent in SENT_SPLIT_RE.split(text):
        if len(rels) >= max_items:
            break
        sent = sent.strip()
        if not sent or len(sent) > 400:
            continue
        for canon in RELATION_TYPES:
            pat = _phrase_re(canon)
            for m in pat.finditer(sent):
                if len(rels) >= max_items:
                    break
                left, right = sent[:m.start()].strip(" ,;:"), sent[m.end():].strip(" ,;:.")
                if not left or not right:
                    continue
                s_label, o_label = _head_phrase(left), _tail_phrase(right)
                if len(s_label) < 2 or len(o_label) < 2:
                    continue
                if s_label.lower() == o_label.lower():
                    notes.append({"kind": "self_relation", "predicate": canon,
                                  "label": s_label})
                    continue
                s_label, s_span = _ground_label(text, s_label)
                o_label, o_span = _ground_label(text, o_label)
                if not s_span or not o_span:
                    continue
                s_reason, o_reason = _reject_label(s_label), _reject_label(o_label)
                if s_reason or o_reason:
                    notes.append({"kind": "label_rejected",
                                  "label": s_label if s_reason else o_label,
                                  "predicate": canon,
                                  "detail": s_reason or o_reason})
                    # A component described only against a port ("was fitted to
                    # the central neck") is still a real component of the rig:
                    # keep it as an entity, drop the unusable endpoint.
                    keep_side = None
                    if s_reason and not o_reason:
                        keep_side = o_label
                    elif o_reason and not s_reason:
                        keep_side = s_label
                    if keep_side:
                        txt, sp = _ground_label(text, keep_side)
                        if sp:
                            ent_kept = add_ent(txt, sp)
                            # A port belongs to a vessel; if that vessel is in
                            # the same sentence, the component attaches to it.
                            if s_reason == "port_location" or o_reason == "port_location":
                                for key_e, other_e in list(ents.items()):
                                    if (other_e["id"] != ent_kept["id"]
                                            and other_e["type"] in ("vessel", "component", "separator")
                                            and _find_span(sent, other_e["label"])):
                                        attrs_k = relation_attrs(canon)
                                        k = (ent_kept["id"], other_e["id"], attrs_k["effect"])
                                        if not any((r["subject"], r["object"],
                                                    r.get("effect")) == k for r in rels):
                                            rels.append({
                                                "id": "R%02d" % (len(rels) + 1),
                                                "subject": ent_kept["id"],
                                                "object": other_e["id"],
                                                "predicate": canon, **attrs_k,
                                                "condition": "", "feedback": False,
                                                "evidence_strength": "inferred",
                                                "evidence": {"quote": sent,
                                                             "char_span": list(_find_span(text, sent) or (0, 0))},
                                                "status": "inferred",
                                            })
                                        break
                    continue
                s_ent = add_ent(s_label, s_span)
                o_ent = add_ent(o_label, o_span)
                attrs = relation_attrs(canon)
                key = (s_ent["id"], o_ent["id"], attrs["effect"])
                if any((r["subject"], r["object"], r.get("effect")) == key for r in rels):
                    continue
                qstart = max(0, m.start() - 24)
                qend = min(len(sent), m.end() + len(o_label) + 12)
                quote = sent[qstart:qend].strip()
                qspan = _find_span(text, quote)
                rels.append({
                    "id": "R%02d" % (len(rels) + 1), "subject": s_ent["id"],
                    "object": o_ent["id"], "predicate": canon, **attrs,
                    "condition": "", "feedback": attrs["direction"] == "backward",
                    "evidence_strength": "direct" if qspan else "inferred",
                    "evidence": {"quote": quote,
                                 "char_span": list(qspan) if qspan else None},
                    "status": "grounded" if qspan else "partial",
                })

    merge_variants()

    if not rels and not steps:
        notes.append({"kind": "no_structure_found",
                      "detail": "no numbered step or recognised apparatus verb; "
                                "supply an explicit components/connections spec"})
    return list(ents.values()), rels, notes, aliases, steps, zones


def extract(ctx: dict, work_dir: Path) -> dict:
    text = ctx.get("source_text") or ""
    spec = ctx.get("spec")
    has_spec = isinstance(spec, dict) and any(
        spec.get(k) for k in ("entities", "nodes", "components", "relations",
                              "edges", "connections", "flows", "steps", "stages"))
    if has_spec:
        ents, rels, notes, aliases, steps, zones = from_spec(spec, ctx)
        mode = "spec"
    else:
        ents, rels, notes, aliases, steps, zones = auto_extract(ctx)
        mode = "auto"

    kept = [e for e in ents if e["status"] == "grounded"]
    kept_ids = {e["id"] for e in kept}
    rels = [r for r in rels if r["subject"] in kept_ids and r["object"] in kept_ids]
    used = {r["subject"] for r in rels} | {r["object"] for r in rels}
    for e in kept:
        if e["id"] not in used:
            notes.append({"kind": "isolated_entity", "id": e["id"],
                          "label": e["label"],
                          "detail": "entity has no grounded relation"})
    steps = [s for s in steps if s["entity"] in kept_ids]

    ledger = {
        "schema": "apparatus-ledger/v1", "case_id": ctx.get("case_id"),
        "mode": mode, "zones": zones, "steps": steps,
        "entities": kept, "relations": rels, "aliases": aliases, "notes": notes,
        "counts": {
            "entities": len(kept), "relations": len(rels), "steps": len(steps),
            "zones": len(zones),
            "material_flows": sum(1 for r in rels if r["effect"] == "material_flow"),
            "connections": sum(1 for r in rels if r["effect"] == "connection"),
            "signals": sum(1 for r in rels if r["effect"] in ("signal", "energy")),
            "recycles": sum(1 for r in rels if r["effect"] == "recycling"),
            "isolated": sum(1 for e in kept if e["id"] not in used),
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
    led = extract(normalise(Path(a.input), Path(a.work)), Path(a.work))
    print('{"stage":"extract","mode":"%s","entities":%d,"relations":%d,"steps":%d}'
          % (led["mode"], led["counts"]["entities"],
             led["counts"]["relations"], led["counts"]["steps"]))
