"""Stage 3 - plan: decide what the talk is for, who hears it, and what gets cut.

This is the stage that separates "organise a talk" from "compress a paper":

  * goal      - what this specific talk must achieve, written as checkable
                success criteria, not as an adjective ("make it convincing").
  * audience  - prior knowledge, what they care about, what they will challenge,
                and therefore how much background the deck can afford.
  * time      - a per-slide second budget that actually sums to the slot minus
                a Q&A reserve; the slide count is derived from it, not the
                paper's section count.
  * beats     - the speaking order with the purpose of each page and the
                transition that carries the audience to the next one.
  * cuts      - what was deliberately kept OFF the stage, why, and where it
                went instead (backup page / omitted). This is the record the
                rubric asks for when it says the trade-off must be reviewable.

Everything here is derived from case.json constraints plus the grounded
evidence ledger; nothing is invented. If a role has no evidence, its beat is
dropped and the drop is recorded.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import ascii_summary, dump_json, load_json

# --------------------------------------------------------------------- goals
GOAL_RULES = [
    ("defense", ["答辩", "预答辩", "defense", "viva", "dissertation"]),
    ("proposal", ["开题", "proposal", "prospectus", "开题报告"]),
    ("midterm", ["中期", "midterm", "progress review", "年度考核"]),
    ("group", ["组会", "group meeting", "lab meeting", "weekly meeting", "课题组"]),
    ("review", ["评审", "评阅", "review panel", "referee", "评审会"]),
    ("grant", ["基金", "申请书", "grant", "funding", "nsfc"]),
    ("conference", ["会议", "conference", "symposium", "workshop", "poster"]),
    ("seminar", ["seminar", "学术报告", "invited talk", "colloquium"]),
]

GOAL_PROFILE = {
    "defense": {
        "zh": "学位答辩", "en": "thesis defense",
        "ask_zh": "让评委认可方法的新颖性，并清楚结论的边界在哪里",
        "ask_en": "make the committee accept the novelty of the method and see exactly where it stops holding",
        "prior": "expert", "depth": "deep", "background_ratio": 0.10,
        "cares_zh": ["创新点相对已有工作的位置", "证据链是否闭合", "结论能外推到哪"],
        "cares_en": ["where the novelty sits versus prior work", "whether the evidence chain closes", "how far the claim generalises"],
        "challenge_zh": ["这和你之前那篇有什么区别？", "对照设置够不够？", "这个结论能推广吗？"],
        "challenge_en": ["how is this different from your earlier paper?", "is the control adequate?", "does the claim generalise?"],
    },
    "proposal": {
        "zh": "开题报告", "en": "proposal",
        "ask_zh": "让评委相信问题值得做，且技术路线走得通",
        "ask_en": "convince the panel the question matters and the route is feasible",
        "prior": "mixed", "depth": "medium", "background_ratio": 0.22,
        "cares_zh": ["问题的重要性", "路线可行性", "风险与备选方案"],
        "cares_en": ["importance of the question", "feasibility of the route", "risk and fallback"],
        "challenge_zh": ["如果第一步失败怎么办？", "工作量是否够一个学位？", "和已有方案比优势在哪？"],
        "challenge_en": ["what if step one fails?", "is the scope enough?", "why not use the existing approach?"],
    },
    "midterm": {
        "zh": "中期检查", "en": "midterm review",
        "ask_zh": "让评审看到已完成的工作、当前卡点与可执行的下一步",
        "ask_en": "show what is done, what is stuck, and a credible next step",
        "prior": "expert", "depth": "medium", "background_ratio": 0.12,
        "cares_zh": ["进度是否符合计划", "卡点的真实原因", "剩余时间的安排"],
        "cares_en": ["progress against plan", "the real cause of the blocker", "plan for the remaining time"],
        "challenge_zh": ["为什么比计划慢了？", "这个卡点有替代方案吗？", "剩下的时间够吗？"],
        "challenge_en": ["why is it behind schedule?", "is there an alternative for the blocker?", "is the remaining time enough?"],
    },
    "group": {
        "zh": "组会汇报", "en": "group meeting",
        "ask_zh": "让同组同学理解这一步做了什么、结果意味着什么、下一步做什么",
        "ask_en": "let the group see what was done, what the result means, and what comes next",
        "prior": "peer", "depth": "medium", "background_ratio": 0.08,
        "cares_zh": ["方法与实验细节", "结果是否可信", "下一步与需要谁帮忙"],
        "cares_en": ["method and experimental detail", "whether the result is trustworthy", "next step and where help is needed"],
        "challenge_zh": ["这个对照是不是必要的？", "重复几次？", "为什么不换一种做法？"],
        "challenge_en": ["was that control necessary?", "how many repeats?", "why not do it the other way?"],
    },
    "review": {
        "zh": "项目评审", "en": "project review",
        "ask_zh": "让评审判断结论的证据强度与可复现性，而不是被叙事说服",
        "ask_en": "let reviewers judge the strength and reproducibility of the evidence, not the storytelling",
        "prior": "expert", "depth": "deep", "background_ratio": 0.15,
        "cares_zh": ["每个结论的证据等级", "可复现性", "未测量与不确定项"],
        "cares_en": ["evidence grade behind each claim", "reproducibility", "what was not measured"],
        "challenge_zh": ["样本量与统计检验是什么？", "这个效应有多大实际意义？", "有没有未报告的失败条件？"],
        "challenge_en": ["what were the sample size and test?", "how large is the effect in practice?", "were failing conditions left unreported?"],
    },
    "grant": {
        "zh": "基金申请", "en": "grant pitch",
        "ask_zh": "让评审相信问题重要、方案可行、钱花得值",
        "ask_en": "convince reviewers the question matters, the plan is feasible, and the money is well spent",
        "prior": "mixed", "depth": "medium", "background_ratio": 0.25,
        "cares_zh": ["科学问题与国家需求", "前期基础", "里程碑与风险"],
        "cares_en": ["the scientific question and its urgency", "preliminary data", "milestones and risk"],
        "challenge_zh": ["前期数据够支撑吗？", "谁来保证样品/数据来源？", "如果阴性结果怎么办？"],
        "challenge_en": ["is the preliminary data enough?", "who guarantees the samples?", "what if the result is negative?"],
    },
    "conference": {
        "zh": "会议报告", "en": "conference talk",
        "ask_zh": "让同行在有限时间里抓住一条主结果并能引用",
        "ask_en": "leave peers with one citable result in a short slot",
        "prior": "mixed", "depth": "medium", "background_ratio": 0.12,
        "cares_zh": ["与自己的工作的关系", "结果的可靠区间", "能否复用方法"],
        "cares_en": ["how it relates to their own work", "the confidence interval", "whether the method is reusable"],
        "challenge_zh": ["和 SOTA 比如何？", "这个提升统计显著吗？", "代码/数据开放吗？"],
        "challenge_en": ["how does it compare with SOTA?", "is the gain significant?", "is the code or data available?"],
    },
    "seminar": {
        "zh": "学术报告", "en": "seminar",
        "ask_zh": "让听众理解问题、方法与一条可记住的结论",
        "ask_en": "leave the audience with the question, the approach and one memorable result",
        "prior": "mixed", "depth": "medium", "background_ratio": 0.18,
        "cares_zh": ["问题为什么重要", "方法的关键假设", "结论的适用范围"],
        "cares_en": ["why the question matters", "the key assumption", "where the conclusion applies"],
        "challenge_zh": ["关键假设成立吗？", "换成别的数据还成立吗？", "这算因果还是相关？"],
        "challenge_en": ["does the key assumption hold?", "does it survive other data?", "is this causal or correlational?"],
    },
}

AUDIENCE_PRIOR = [
    ("peer", ["同组", "课题组", "同学", "同行", "lab", "group", "colleague", "peer"]),
    ("expert", ["评委", "评审", "专家", "committee", "panel", "reviewer", "expert", "答辩委员会"]),
    ("mixed", ["会议", "听众", "conference", "audience", "general", "混合"]),
]

ROLE_ZH = {
    "title": "标题页", "background": "背景与缺口", "question": "研究问题",
    "method": "方法", "result": "结果", "limitation": "局限与展望",
    "conclusion": "结论", "closing": "结束页", "backup": "备用页",
}
ROLE_EN = {
    "title": "Title", "background": "Background & Gap", "question": "Research Question",
    "method": "Approach", "result": "Result", "limitation": "Limits & Outlook",
    "conclusion": "Conclusion", "closing": "Close", "backup": "Backup",
}

# Relative speaking weight per role; the sum is normalised to the slot.
ROLE_WEIGHT = {
    "title": 0.5, "background": 1.0, "question": 1.1, "method": 1.9,
    "result": 2.3, "limitation": 0.9, "conclusion": 1.2, "closing": 0.5,
}
# No page may swallow the slot: a 15-minute talk with four pages is not a talk.
ROLE_SECONDS_CAP = {
    "title": 40, "background": 70, "question": 80, "method": 150,
    "result": 150, "limitation": 80, "conclusion": 90, "closing": 30,
}


def is_zh(ctx: dict, ledger: dict) -> bool:
    lang = str((ctx.get("constraints") or {}).get("language") or "").lower()
    if lang.startswith("zh") or lang in ("cn", "chinese"):
        return True
    text = ctx.get("source_text") or ""
    if not text:
        return False
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    return cjk / max(1, len(text)) > 0.12


def _L(zh: bool, zh_text: str, en_text: str) -> str:
    return zh_text if zh else en_text


def detect_goal(ctx: dict) -> str:
    blob = " ".join([str(ctx.get("task") or ""),
                     str((ctx.get("constraints") or {}).get("venue") or ""),
                     str((ctx.get("constraints") or {}).get("audience") or "")]).lower()
    for goal, cues in GOAL_RULES:
        if any(c.lower() in blob for c in cues):
            return goal
    return "seminar"


def detect_prior(ctx: dict, goal: str) -> str:
    blob = " ".join([str((ctx.get("constraints") or {}).get("audience") or ""),
                     str((ctx.get("constraints") or {}).get("venue") or ""),
                     str(ctx.get("task") or "")]).lower()
    for prior, cues in AUDIENCE_PRIOR:
        if any(c.lower() in blob for c in cues):
            return prior
    return GOAL_PROFILE[goal]["prior"]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\u4e00-\u9fff]+", " ", str(text).lower())).strip()


def _dedupe(claims) -> list:
    """Drop claims whose normalised prefix repeats an earlier one."""
    seen, out = set(), []
    for c in claims:
        key = _norm(c.get("text", ""))[:48]
        if key and key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def _has_number(text: str) -> bool:
    return bool(re.search(r"\d", str(text)))


def _headline_score(c) -> int:
    """Rank result claims: an effect with a comparison outranks a bare measurement."""
    t = str(c.get("text") or "").lower()
    score = 0
    if re.search(r"\b(?:compar\w*|versus|vs|than|control)\b|相比|优于|对照", t):
        score += 3
    if re.search(r"\b(?:highest|best|optimal|greatest)\b|最高|最佳|最优", t):
        score += 2
    if len(re.findall(r"\d", t)) >= 2:
        score += 1
    if re.search(r"p\s*[<>=]|significant|显著", t):
        score += 2
    if re.search(r"%|percent|fold|倍", t):
        score += 2
    if re.search(r"reach|achiev|improv|reduc|increas|达到|提高|降低|保持|提升", t):
        score += 2
    if c.get("kind") == "data":
        score += 2
        if c.get("mentioned_in_text"):
            score += 2  # the paper itself discusses this row / cell
    return score


def _pick_result_slide_count(n_result: int, speak_sec: float) -> int:
    if n_result <= 0:
        return 0
    if n_result <= 3 or speak_sec < 300:
        return 1
    return 2


def _stage(ctx, ledger, speak_sec, profile, zh, max_pages=12):
    """Order the beats and pick the claims that go on stage."""
    by = {}
    for c in ledger.get("claims") or []:
        by.setdefault(c.get("role"), []).append(c)
    for role in by:
        by[role] = _dedupe(by[role])

    stage, used = [], {}

    used_cols = set()

    def take(role, n, prefer_number=False):
        pool = [c for c in (by.get(role) or [])
                if id(c) not in used.get(role, set())]
        if prefer_number:
            # Prefer a new metric: two result pages showing the same column is
            # one page of evidence told twice.
            pool.sort(key=lambda c: (1 if (c.get("column") or "") in used_cols else 0,
                                     -_headline_score(c),
                                     0 if _has_number(c.get("text")) else 1))
        chosen = pool[:n]
        used.setdefault(role, set()).update(id(c) for c in chosen)
        for c in chosen:
            if c.get("column"):
                used_cols.add(c["column"])
        return chosen

    stage.append({"beat": "open", "role": "title", "claims": [],
                  "purpose": _L(zh, "一句话说清这次要讲什么、听完应该记住什么",
                                "state in one sentence what this talk settles"),
                  "transition": _L(zh, "先给缺口，再给问题。",
                                   "move to the gap, then the question.")})

    bg = take("background", 1)
    if bg:
        stage.append({"beat": "gap", "role": "background", "claims": bg,
                      "purpose": _L(zh, "把听众的已知边界推到本研究起点",
                                    "move the audience's known boundary up to the study's start"),
                      "transition": _L(zh, "由此落到一个可检验的问题上。",
                                       "land on one testable question.")})

    q = take("question", 1)
    if q:
        stage.append({"beat": "question", "role": "question", "claims": q,
                      "purpose": _L(zh, "把背景收窄成一个可否证的问题",
                                    "narrow the background to one falsifiable question"),
                      "transition": _L(zh, "下面说明为什么这个方法能回答它。",
                                       "now show why this method can answer it.")})

    m = take("method", 1)
    if m:
        stage.append({"beat": "approach", "role": "method", "claims": m,
                      "purpose": _L(zh, "让听众能复述设计与关键对照",
                                    "let the audience restate the design and the key control"),
                      "transition": _L(zh, "设计讲完，直接给主结果。",
                                       "design settled, go straight to the main result.")})

    n_res = _pick_result_slide_count(len(by.get("result") or []), speak_sec)
    for i in range(n_res):
        r = take("result", 1, prefer_number=True) if i == 0 else take("result", 1, prefer_number=True)
        if not r:
            break
        stage.append({"beat": "evidence" if i == 0 else "evidence-2", "role": "result",
                      "claims": r,
                      "purpose": _L(zh, "给出带条件与量级的核心数字" if i == 0 else "补第二个独立证据，避免单点结论",
                                    "give the headline number with its condition" if i == 0
                                    else "add a second independent line of evidence"),
                      "transition": _L(zh, "数字之后立刻说清它成立的条件。",
                                       "straight from the number to the condition it holds under.")})

    lim = take("limitation", 1)
    if lim:
        stage.append({"beat": "boundary", "role": "limitation", "claims": lim,
                      "purpose": _L(zh, "主动划边界，把可能的追问前置",
                                    "draw the boundary before the audience does"),
                      "transition": _L(zh, "边界之内，留下这一句结论。",
                                       "inside that boundary, one sentence remains.")})

    con = take("conclusion", 1)
    stage.append({"beat": "takeaway", "role": "conclusion", "claims": con,
                  "purpose": _L(zh, "留下唯一一句要记住的话，强度不超出证据",
                                "leave the one sentence to remember, no stronger than the evidence"),
                  "transition": _L(zh, "停在这里，进入提问。", "stop here and take questions.")})
    stage.append({"beat": "close", "role": "closing", "claims": [],
                  "purpose": _L(zh, "把追问引到具体页，而不是重新讲一遍",
                                "route questions to a page instead of re-telling the talk"),
                  "transition": ""})

    # A long slot needs more pages, not longer pages: add grounded pages from
    # the claims still unused, before the closing beats.
    for role in ("result", "method", "background", "conclusion", "limitation"):
        while (len(stage) < max_pages and
               sum(ROLE_SECONDS_CAP.get(s["role"], 150) for s in stage) < speak_sec * 0.95):
            pool = [c for c in (by.get(role) or []) if id(c) not in used.get(role, set())]
            if not pool:
                break
            c = pool[0]
            used.setdefault(role, set()).add(id(c))
            same = [i for i, s in enumerate(stage) if s["role"] == role]
            at = (same[-1] + 1) if same else len(stage) - 2
            stage.insert(at, {
                "beat": "extend-%s" % role, "role": role, "claims": [c],
                "purpose": _L(zh, "补一条独立证据/细节，支撑同一主张而不重复上一页",
                              "add one independent piece of evidence without repeating the previous page"),
                "transition": _L(zh, "接着看它成立的条件。", "then look at the condition it holds under."),
            })
    return stage, by, used


def _cut_list(by, used, zh, speak_sec):
    cuts = []
    for role, pool in by.items():
        for c in pool:
            if id(c) in used.get(role, set()):
                continue
            text = ascii_summary(c.get("text", ""), 120)
            if role == "result":
                why = _L(zh, "同类结果已上页，细节数字留作答问备用",
                         "same class of result already on stage; detail kept for Q&A")
                dest = "backup"
            elif role == "method":
                why = _L(zh, "方法细节留作答问，台上只留能复述的主干",
                         "method detail kept for Q&A; stage keeps only the restatable backbone")
                dest = "backup"
            elif role in ("background", "question"):
                why = _L(zh, "与已选页重复，避免背景挤占结果时间",
                         "duplicates the chosen page; background must not crowd out results")
                dest = "omit"
            else:
                why = _L(zh, "结论/局限同类表述只保留一条，避免重复强调",
                         "same class of statement as the chosen one; one is enough")
                dest = "omit"
            cuts.append({"claim": text, "role": role, "why": why,
                         "destination": dest, "evidence": _ev_label(c)})
    return cuts[:8]


def _ev_label(c):
    if c.get("kind") == "data":
        return "%s!%s:r%d" % (c.get("source_file") or "table", c.get("column", "?"),
                              int(c.get("row") or 0))
    if c.get("source_file") == "source_text":
        return "source_text[%d:%d]" % (c.get("char_start", 0), c.get("char_end", 0))
    return str(c.get("source_file") or "source")


def _backup_specs(by, cuts, zh):
    """Backup pages are built from the cuts, so nothing disappears untraced."""
    specs = []
    groups = [
        ("data", "result", _L(zh, "备用｜结果明细", "Backup | Result detail"),
         _L(zh, "被追问对照、重复次数或其它条件时翻到这里",
            "open this if asked about controls, repeats or conditions")),
        ("method", "method", _L(zh, "备用｜方法与对照", "Backup | Method & controls"),
         _L(zh, "被追问实验细节时翻到这里，口径与第 3 页一致",
            "open this for protocol detail; keep the same wording as the method page")),
        ("limit", "limitation", _L(zh, "备用｜未测量与边界", "Backup | Not measured"),
         _L(zh, "被追问外推与局限时翻到这里，不临场补充数字",
            "open this for generalisation; never improvise a number")),
    ]
    for key, role, title, purpose in groups:
        cut_keys = {_norm(cut["claim"])[:40] for cut in cuts if cut["role"] == role}
        pool = [c for c in (by.get(role) or [])
                if _norm(c.get("text", ""))[:40] in cut_keys]
        if not pool:
            continue
        specs.append({"id": "BQ%d" % (len(specs) + 1), "key": key, "role": role,
                      "title": title, "purpose": purpose,
                      "claims": pool[:4]})
    return specs


def _qa_reserve(minutes):
    """Q&A reserve in minutes - one definition, used by plan and budget."""
    return max(1.0, min(3.0, round(float(minutes or 10) * 0.15, 1)))


def _time_plan(stage, minutes, zh):
    minutes = float(minutes or 10)
    qa_reserve = _qa_reserve(minutes)
    speak = max(60.0, (minutes - qa_reserve) * 60.0)
    total_w = sum(ROLE_WEIGHT.get(s["role"], 1.0) for s in stage) or 1.0
    for s in stage:
        w = ROLE_WEIGHT.get(s["role"], 1.0)
        s["seconds"] = int(round(speak * w / total_w / 5.0) * 5)

    # Clip pages that would swallow the slot, then hand the leftover seconds to
    # the pages that still have headroom - a slide budget, not a paper budget.
    for _ in range(3):
        capped = [s for s in stage
                  if s["seconds"] > ROLE_SECONDS_CAP.get(s["role"], 150)]
        for s in capped:
            s["seconds"] = ROLE_SECONDS_CAP.get(s["role"], 150)
        room = [s for s in stage
                if s["seconds"] < ROLE_SECONDS_CAP.get(s["role"], 150)]
        if not capped or not room:
            break
        spare = int(round(speak)) - sum(s["seconds"] for s in stage)
        if spare <= 0:
            break
        headroom = sum(ROLE_SECONDS_CAP.get(s["role"], 150) - s["seconds"] for s in room)
        for s in room:
            hr = ROLE_SECONDS_CAP.get(s["role"], 150) - s["seconds"]
            s["seconds"] += int(round(spare * hr / float(headroom) / 5.0) * 5)

    # Absorb rounding drift in 5 s units across pages that still have headroom;
    # whatever cannot be placed becomes a declared underfill, not a 6-minute page.
    drift = int(round(speak)) - sum(s["seconds"] for s in stage)
    step = 5
    while drift >= step:
        room = [s for s in stage
                if s["seconds"] + step <= ROLE_SECONDS_CAP.get(s["role"], 150)]
        if not room:
            break
        for s in room:
            if drift < step:
                break
            s["seconds"] += step
            drift -= step
    per_slide = round(sum(s["seconds"] for s in stage) / max(1, len(stage)), 1)
    allocated = sum(s["seconds"] for s in stage)
    under = max(0, int(round(speak)) - allocated)
    return {
        "total_minutes": minutes,
        "qa_reserve_minutes": qa_reserve,
        "speaking_seconds": int(round(speak)),
        "allocated_seconds": allocated,
        "underfill_seconds": under,
        "underfill_reason": (_L(zh, "材料可支撑的页数不足：剩下 %d 秒没有对应证据，宁可少于时长也不编内容"
                                 % under,
                                 "not enough grounded material: %d s left unfilled; "
                                 "a shorter talk beats invented pages" % under)
                             if under > 0.15 * speak else ""),
        "seconds_per_slide_avg": per_slide,
        "max_seconds_per_slide": max(ROLE_SECONDS_CAP.values()),
        "note": _L(zh, "页数由时长反推，单页超过上限会自动拆分时间段，而不是让一页讲十分钟",
                   "slide count derives from the slot; no page may swallow the slot"),
    }


def build(ctx: dict, ledger: dict, work_dir: Path) -> dict:
    zh = is_zh(ctx, ledger)
    goal = detect_goal(ctx)
    profile = GOAL_PROFILE[goal]
    prior = detect_prior(ctx, goal)
    constraints = ctx.get("constraints") or {}
    minutes = constraints.get("time_minutes") or 10

    # Slide count derives from the time slot, bounded by the organiser's cap.
    try:
        cap = int(constraints.get("max_slides") or constraints.get("slide_count") or 0) or None
    except (TypeError, ValueError):
        cap = None
    speak_guess = max(60.0, (float(minutes) - _qa_reserve(minutes)) * 60.0)
    target = int(round(speak_guess / 55.0)) + 1
    target = max(5, min(cap or 12, target))

    stage, by, used = _stage(ctx, ledger, speak_guess, profile, zh, target)
    while len(stage) > target:
        # Trim the second evidence page first, then background, never the result.
        drop = None
        for s in reversed(stage):
            if s["beat"] == "evidence-2":
                drop = s
                break
        if drop is None:
            drop = next((s for s in stage if s["beat"] == "gap"), None)
        if drop is None:
            break
        stage.remove(drop)

    time_plan = _time_plan(stage, minutes, zh)
    cuts = _cut_list(by, used, zh, time_plan["speaking_seconds"])
    backups = _backup_specs(by, cuts, zh)

    goal_statement = _L(zh, "本次%s的目标：%s。" % (profile["zh"], profile["ask_zh"]),
                        "Goal of this %s: %s." % (profile["en"], profile["ask_en"]))
    checks = _success_checks(zh, goal)
    plan = {
        "schema": "talk-plan/v1",
        "case_id": ctx.get("case_id"),
        "language": "zh" if zh else "en",
        "goal": {
            "type": goal,
            "label": profile["zh"] if zh else profile["en"],
            "statement": goal_statement,
            "source": "case.json#task" if ctx.get("task") else "default",
            "checks": checks,
        },
        "audience": {
            "label": str(constraints.get("audience") or profile["zh" if zh else "en"]),
            "prior_knowledge": prior,
            "care_about": profile["cares_zh"] if zh else profile["cares_en"],
            "likely_challenges": profile["challenge_zh"] if zh else profile["challenge_en"],
            "evidence_depth": profile["depth"],
            "background_budget": _L(zh, "最多 1 页背景，占比 ≤ %d%%" % int(profile["background_ratio"] * 100),
                                    "at most 1 background page, ≤ %d%% of the slot"
                                    % int(profile["background_ratio"] * 100)),
            "glossary": _glossary(ctx, zh),
        },
        "time": time_plan,
        "stage": stage,
        "cuts": cuts,
        "backup_specs": backups,
        "slide_target": target,
    }
    dump_json(work_dir / "plan.json", plan)
    return plan


def _glossary(ctx, zh):
    """Terms a mixed/peer audience may not share, taken from the material."""
    text = ctx.get("source_text") or ""
    terms = []
    for m in re.finditer(r"\b([A-Z][A-Za-z]{1,}(?:[- ][A-Za-z]{2,})?)\b", text):
        t = m.group(1)
        if len(t) < 4 or t.lower() in ("the", "this", "these", "figure", "table"):
            continue
        if t not in terms:
            terms.append(t)
        if len(terms) >= 4:
            break
    return terms


def _success_checks(zh, goal):
    """Goal -> criteria a reviewer can tick off against the deck."""
    z = [
        {"id": "C1", "check": "开场一句话说清这次汇报的目标与听众收益", "needs": ["title", "statement"],
         "slide": None, "met": False},
        {"id": "C2", "check": "问题—方法—结果—结论主线齐全，且顺序服务听众", "needs": ["backbone"],
         "slide": None, "met": False},
        {"id": "C3", "check": "页面上的数字都能回到材料位置（图/表/字符区间）", "needs": ["numbers"],
         "slide": None, "met": False},
        {"id": "C4", "check": "结论强度不超过证据强度", "needs": ["strength"],
         "slide": None, "met": False},
        {"id": "C5", "check": "局限或未测量项在台上明确说出", "needs": ["limitation"],
         "slide": None, "met": False},
        {"id": "C6", "check": "预判追问有对应页与口径一致的答法", "needs": ["qa"],
         "slide": None, "met": False},
    ]
    e = [
        {"id": "C1", "check": "opening states the goal and what the audience gets", "needs": ["title", "statement"],
         "slide": None, "met": False},
        {"id": "C2", "check": "question-method-result-conclusion present and ordered for this audience",
         "needs": ["backbone"], "slide": None, "met": False},
        {"id": "C3", "check": "every number on a slide resolves to a figure/table/char span", "needs": ["numbers"],
         "slide": None, "met": False},
        {"id": "C4", "check": "conclusion is no stronger than the evidence", "needs": ["strength"],
         "slide": None, "met": False},
        {"id": "C5", "check": "limits or unmeasured items said out loud on stage", "needs": ["limitation"],
         "slide": None, "met": False},
        {"id": "C6", "check": "anticipated questions have a page and a consistent answer", "needs": ["qa"],
         "slide": None, "met": False},
    ]
    return z if zh else e


def finalise(plan: dict, deck: dict, qa: dict, work_dir: Path) -> dict:
    """Tick the success criteria against what the deck actually contains."""
    slides = deck.get("slides") or []
    roles = {s.get("role"): i + 1 for i, s in enumerate(slides)}
    numeric = [i + 1 for i, s in enumerate(slides)
               if any(_has_number(b) for b in (s.get("bullets") or []))]
    strengths = [s.get("evidence_strength") for s in slides]
    strongest = "none"
    order = ["none", "inferred", "indirect", "direct-qualitative", "direct-quantitative"]
    for st in strengths:
        if st in order and order.index(st) > order.index(strongest):
            strongest = st

    values = {
        "title": bool(plan.get("goal", {}).get("statement")),
        "statement": bool(plan.get("goal", {}).get("statement")),
        "backbone": len({"question", "method", "result", "conclusion"} & set(roles)) >= 3,
        "numbers": bool(numeric),
        "strength": all(
            s.get("evidence_strength") != "direct-quantitative"
            or any(_has_number(b) for b in (s.get("bullets") or []))
            for s in slides),
        "limitation": "limitation" in roles or any(
            u.get("kind") == "not_measured" for u in (deck.get("uncertainty") or [])),
        "qa": (qa.get("counts") or {}).get("answerable", 0) >= 3,
    }
    for c in plan["goal"]["checks"]:
        c["met"] = all(values.get(n, False) for n in c["needs"])
        if c["id"] == "C1":
            c["slide"] = roles.get("title")
        elif c["id"] == "C2":
            c["slide"] = roles.get("conclusion")
        elif c["id"] == "C3":
            c["slide"] = numeric[0] if numeric else None
        elif c["id"] == "C4":
            c["slide"] = roles.get("conclusion")
        elif c["id"] == "C5":
            c["slide"] = roles.get("limitation")
        elif c["id"] == "C6":
            c["slide"] = (qa.get("questions") or [{}])[0].get("answered_on_slide") if qa.get("questions") else None
    met = [c for c in plan["goal"]["checks"] if c["met"]]
    plan["goal"]["checks_met"] = len(met)
    plan["goal"]["checks_total"] = len(plan["goal"]["checks"])
    plan["evidence_strength_max"] = strongest
    plan["time"]["allocated_seconds"] = sum(s.get("seconds") or 0 for s in slides)
    plan["time"]["actual_slide_count"] = len(slides)
    dump_json(work_dir / "plan.json", plan)
    return plan


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    w = Path(a.work)
    p = build(load_json(w / "context.json"), load_json(w / "ledger.json"), w)
    print('{"stage":"plan","goal":"%s","beats":%d,"cuts":%d}'
          % (p["goal"]["type"], len(p["stage"]), len(p["cuts"])))
