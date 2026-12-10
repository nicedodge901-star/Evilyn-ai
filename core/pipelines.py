"""Deterministic pipelines. Code runs the flow (rounds, vote counting, caps); models only fill the agents."""
import datetime as dt
import json
import math
import pathlib
import re
from collections import Counter

from . import papers, web
from .agents import CFG, parallel, run_agent, run_prompt
from .llm import BudgetExceeded, LLMError, ROOT

# ----------------------------------------------------------------------------- quick answer / brainstorm


def quick_answer(question, ctx, memory=""):
    return run_agent("council", 17, {"question": question, "memory": memory}, ctx, as_json=False)


def _brainstorm_md(out):
    ideas = {i.get("id"): i for i in out.get("ideas", [])}
    lines = ["# Brainstorm", ""]
    for s in out.get("shortlist", []):
        i = ideas.get(s.get("id"), {})
        lines += [f"- {i.get('idea', s.get('id'))} ({i.get('tag', '')})",
                  f"  Why: {s.get('why_interesting', '')}",
                  f"  Unknown: {s.get('main_unknown', '')}  Cheap test: {s.get('cheap_test', '')}"]
    if not out.get("shortlist"):
        lines += [f"- {i.get('idea')} ({i.get('tag', '')})" for i in list(ideas.values())[:8]]
    return "\n".join(lines)


def brainstorm(topic, ctx, memory=""):
    brief = run_agent("council", 1, {"user_message": topic, "memory": memory}, ctx)
    if brief.get("halt_council"):
        return {"halt": True, "markdown": ""}
    return {"markdown": _brainstorm_md(run_agent("council", 13, {"brief": brief}, ctx))}


# ----------------------------------------------------------------------------- council

VOTERS = {"quick": [4, 5, 6], "standard": [4, 5, 6, 7, 8]}
NEED = {"quick": 2, "standard": 3}          # VOTING_PROTOCOL pass rule (deep not wired)
MAX_ROUNDS = {"quick": 1, "standard": 2}
LEVELS = {"YES", "YES_WITH_CONDITIONS", "NO"}
R0_NOTE = ("ROUND 0 (blind): follow your Output spec fully. In `vote`, vote on your own top pick. "
           "Use only the option ids given.")
R1_NOTE = ("ROUND 1: reply ONLY with JSON {\"vote\": {...vote format...}, \"response_to_others\": \"max 3 sentences\", "
           "\"changed_mind_because\": \"\"}. Vote on `option_under_vote`. Answer every major logic-audit flag first.")


def _run_voters(nums, payload, ctx, note):
    outs = parallel([lambda n=n: run_agent("council", n, payload, ctx, note=note) for n in nums])
    return [(n, None if isinstance(o, Exception) else o) for n, o in zip(nums, outs)]


def _norm_vote(n, out, rnd, option):
    v = dict((out or {}).get("vote") or {})
    for k in ("satisfactory", "feasible"):
        v[k] = str(v.get(k, "")).strip().upper().replace(" ", "_")
    if not out or v["satisfactory"] not in LEVELS or v["feasible"] not in LEVELS:
        return {"voter": f"{n:02d}", "round": rnd, "abstain": True}
    v.update(voter=f"{n:02d}", round=rnd, option_id=option, blocking=bool(v.get("blocking")))
    return v


def _tally(votes, mode):
    valid = [v for v in votes if not v.get("abstain")]
    t = {q: {"yes": 0, "conditions": 0, "no": 0} for q in ("satisfactory", "feasible")}
    for v in valid:
        for q in t:
            t[q]["yes" if v[q] == "YES" else "conditions" if v[q] == "YES_WITH_CONDITIONS" else "no"] += 1
    ok = all(t[q]["yes"] + t[q]["conditions"] >= NEED[mode] for q in t)
    blocks = [{"voter": v["voter"], "reason": v.get("blocking_reason", "")} for v in valid if v["blocking"]]
    conds = [c for v in valid for c in (v.get("conditions") or [])]
    return t, ok, blocks, conds, len(valid)


def _trim(o, n=1400):
    return json.dumps(o, ensure_ascii=False)[:n]


def council_full(question, ctx, mode="standard", memory=""):
    """The original multi-agent council (13+ calls). Kept for big decisions: mode `standard`."""
    mode = mode if mode in VOTERS else "standard"
    brief = run_agent("council", 1, {"user_message": question, "memory": memory}, ctx)
    if brief.get("halt_council"):
        return {"halt": True, "markdown": ""}
    route = brief.get("route")
    if route == "fast_lane":
        return {"outcome": "FAST_LANE", "markdown": quick_answer(question, ctx, memory)}
    if route == "brainstorm_only":
        return {"outcome": "BRAINSTORM", "markdown": _brainstorm_md(run_agent("council", 13, {"brief": brief}, ctx))}
    options = run_agent("council", 2, {"brief": brief}, ctx).get("options") or []
    if len(options) < 2:
        raise LLMError("options generator returned fewer than two options")
    ids = [o.get("id") for o in options]
    facts = run_agent("council", 3, {"brief": brief, "options": options}, ctx) if mode == "standard" else {}
    base = {"brief": brief, "options": options, "facts": facts}

    # Round 0: blind scoring, then pick the leading option by plurality of top picks (counted in code).
    r0 = _run_voters(VOTERS[mode], dict(base, round=0), ctx, R0_NOTE)
    picks = Counter(o.get("top_pick") for _, o in r0 if o and o.get("top_pick") in ids)
    if not picks:
        raise LLMError("no valid votes in round 0 (every voter failed)")
    ranked = [p for p, _ in picks.most_common()] + [i for i in ids if i not in picks]
    leading, runner = ranked[0], (ranked[1] if len(ranked) > 1 else None)

    digest = [{"voter": f"{n:02d}", "top_pick": o.get("top_pick"), "summary": _trim(o)} for n, o in r0 if o]
    audit = ""
    if mode == "standard":
        audit = run_agent("council", 14, {"brief": brief, "options": options, "arguments": digest},
                          ctx, as_json=False)[:2500]

    history, last_out = [], r0
    for rnd in range(1, MAX_ROUNDS[mode] + 1):
        opt = leading if rnd == 1 else runner
        if not opt:
            break
        outs = _run_voters(VOTERS[mode], dict(base, round=rnd, option_under_vote=opt, others=digest, logic_audit=audit),
                           ctx, R1_NOTE)
        votes = [_norm_vote(n, o, rnd, opt) for n, o in outs]
        tally, ok, blocks, conds, n_valid = _tally(votes, mode)
        history.append({"round": rnd, "option": opt, "votes": votes})
        last_out = outs
        if n_valid >= 3 and ok and not blocks:
            break

    final_opt = history[-1]["option"]
    if n_valid < 3:
        outcome = "NO_CONSENSUS"
    elif ok and not blocks:
        outcome = "PASS_WITH_CONDITIONS" if conds else "PASS"
    elif blocks:
        outcome = "BLOCKED"
    else:
        outcome = "NO_CONSENSUS"
    chair = {"outcome": outcome, "rounds_run": len(history), "leading_option": final_opt, "vote_history": history,
             "tally": tally, "conditions": conds, "blocking_objections": blocks, "runner_up": runner,
             "abstentions": [v["voter"] for h in history for v in h["votes"] if v.get("abstain")]}
    tb = None
    if outcome in ("NO_CONSENSUS", "BLOCKED"):
        tb = run_agent("council", 15, {"brief": brief, "options": options, "leading_option": final_opt,
                                       "vote_history": history, "logic_audit": audit}, ctx)
    md = run_agent("council", 10, {"chair": chair, "brief": brief, "options": options, "tiebreak": tb,
                                   "voters": [{"voter": f"{n:02d}", "output": _trim(o)} for n, o in r0 if o]},
                   ctx, as_json=False)
    return {"outcome": outcome, "markdown": md, "chair": chair}



# ----------------------------------------------------------------------------- council LITE (EVILYN-6)
# Two model calls instead of a dozen: ONE simulator call plays five seats, code counts the votes, ONE chair call
# writes the verdict. A tie goes to the tiebreaker (agent 15). Prompts live in rooms/council/lite/.

LITE_DIR = ROOT / "rooms" / "council" / "lite"
SEATS = ("Contrarian", "First_Principles", "Expansionist", "Executor", "Devils_Advocate")
CONF_W = {"high": 1.0, "med": 0.75, "low": 0.5}
CRISIS = re.compile(r"\b(kill\s+myself|suicid\w*|end\s+my\s+life|want\s+to\s+die|hurt\s+myself|self[- ]?harm|harm\s+myself|"
                    r"(?:hurt|kill|harm)\s+(?:him|her|them|someone|somebody|others|people))\b", re.I)


def _read(path):
    return pathlib.Path(path).read_text(encoding="utf-8")


def _oid(v, ids):
    """Option id from whatever the model wrote ('A', 'a', 'Option A', 'A.')."""
    m = re.search(r"\b([A-Za-z])\b", str(v or ""))
    got = m.group(1).upper() if m else ""
    return got if got in ids else ""


def _seat_label(name):
    return name.replace('_', ' ').replace('Devils', "Devil's")


def _seat_key(name):
    return re.sub(r"[^a-z]", "", str(name).lower())


def _lite_parse(out):
    """Validate the simulator's JSON. Returns (options, seats, blind_spots), or None for a crisis. Raises LLMError when unusable."""
    if not isinstance(out, dict):
        raise LLMError("council lite: the reply was not a JSON object")
    if out.get("crisis") is True:
        return None
    opts = []
    for o in out.get("options") or []:
        if isinstance(o, dict):
            i = re.sub(r"[^A-Za-z]", "", str(o.get("id", "")))[:1].upper()
            if i and i not in [x["id"] for x in opts]:
                opts.append({"id": i, "label": str(o.get("label") or i)[:80], "summary": str(o.get("summary") or "")[:300]})
    if len(opts) < 2:
        raise LLMError("council lite: fewer than two options")
    ids = [o["id"] for o in opts]
    by = {_seat_key(s.get("seat")): s for s in (out.get("seats") or []) if isinstance(s, dict)}
    seats = []
    for name in SEATS:
        s = by.get(_seat_key(name)) or {}
        pick = _oid(s.get("pick"), ids)
        if not pick:
            seats.append({"seat": name, "abstain": True})
            continue
        conf = str(s.get("confidence", "med")).strip().lower()
        seats.append({"seat": name, "pick": pick, "vote": _oid(s.get("vote"), ids) or pick,
                      "confidence": conf if conf in CONF_W else "med",
                      "case_for": str(s.get("case_for", ""))[:300], "attack_on": _oid(s.get("attack_on"), ids),
                      "attack": str(s.get("attack", ""))[:260], "own_weakness": str(s.get("own_weakness", ""))[:220],
                      "changed_because": str(s.get("changed_because", ""))[:160]})
    if sum(1 for s in seats if not s.get("abstain")) < 3:
        raise LLMError("council lite: fewer than three usable seats")
    blind = [str(b)[:240] for b in (out.get("collective_blind_spots") or []) if b][:3]
    return opts, seats, blind


def _lite_tally(seats, ids):
    """Votes and confidence-weighted score per option, and the option(s) on top. Pure code, never model arithmetic."""
    votes, weighted = {i: 0 for i in ids}, {i: 0.0 for i in ids}
    for s in seats:
        if not s.get("abstain"):
            votes[s["vote"]] += 1
            weighted[s["vote"]] += CONF_W[s["confidence"]]
    top = max(votes.values())
    return votes, weighted, [i for i in ids if votes[i] == top]


def _break_tie(question, options, tied, seats, weighted, ctx):
    """Agent 15 rules RIGHT or WRONG on the best-scoring tied option. Returns (winner, ruling or None, how)."""
    ids = [o["id"] for o in options]
    best = lambda group: max(group, key=lambda i: (weighted[i], -ids.index(i)))     # weighted score, then option order
    lead = best(tied)
    others = [i for i in tied if i != lead]
    ruling = None
    try:
        ruling = run_agent("council", 15, {
            "brief": {"decision": question}, "leading_option": lead,
            "options": [{"id": o["id"], "name": o["label"], "description": o["summary"]} for o in options],
            "vote_history": [{"round": 1, "votes": [{"voter": s["seat"], "option": s["vote"], "confidence": s["confidence"]}
                                                    for s in seats if not s.get("abstain")]}],
            "logic_audit": ""}, ctx)
    except BudgetExceeded:
        raise
    except LLMError:
        ruling = None
    verdict = str((ruling or {}).get("verdict", "")).strip().upper()
    if verdict == "RIGHT":
        return lead, ruling, "tiebreak"
    if verdict == "WRONG" and others:
        return best(others), ruling, "tiebreak"
    return lead, None, "unbroken"


def _aslist(v):
    return [v] if isinstance(v, str) else list(v) if isinstance(v, (list, tuple)) else []


def _bullets(items, fallback="none reported"):
    items = [str(i).strip() for i in _aslist(items) if str(i).strip()]
    return "\n".join(f"- {i}" for i in items) if items else f"- {fallback}"


def _lite_md(question, options, seats, blind, votes, weighted, tied, winner, how, ruling, chair, overruled, warns, chair_ok):
    label = {o["id"]: o for o in options}
    rec = overruled or winner
    md = [f"# Council verdict: {label[rec]['label']}",
          "_Lite council: five seats played by one model, votes counted by code._", "",
          "## Options on the table"] + [f"- **{o['id']}. {o['label']}**: {o['summary']}" for o in options]
    md += ["", "## Where the Council Agrees", _bullets(chair.get("agrees")),
           "", "## Where the Council Clashes", _bullets(chair.get("clashes")),
           "", "## Blind Spots Caught", _bullets(_aslist(chair.get("blind_spots")) + (blind if not chair_ok else []))]
    md += ["", "## Verdict & Vote Tally", f"**Recommendation: {rec}. {label[rec]['label']}.** {chair.get('verdict_reason', '')}", ""]
    md += ["| Option | Votes | Weighted score |", "|---|---|---|"]
    for o in options:
        mark = "  ◀ counted winner" if o["id"] == winner else ""
        md.append(f"| {o['id']}. {o['label']} | {votes[o['id']]} | {weighted[o['id']]:.2f}{mark} |")
    if how == "tiebreak":
        md += ["", f"The vote was tied ({', '.join(tied)}), so the tiebreak judge ruled **{ruling.get('verdict')}** on "
                   f"{ruling.get('leading_option', '?')}: {ruling.get('deciding_factor', '')} "
                   "_This is a tiebreak ruling, not a council consensus._"]
    elif how == "unbroken":
        md += ["", f"The vote was tied ({', '.join(tied)}) and the tiebreak judge could not be reached. "
                   f"The higher confidence-weighted option ({winner}) is shown, but treat this as a coin flip."]
    if overruled:
        md += ["", f"**Chair overruled the count ({winner}) to {overruled}:** {chair['overrule']['reason']}"]
    for w in warns:
        md += ["", f"_Note: {w}_"]
    plan = [str(x) for x in _aslist(chair.get("plan")) if str(x).strip()]
    if plan:
        md += ["", "### Winning plan"] + [f"{n}. {x}" for n, x in enumerate(plan, 1)]
    md += ["", "## First Action", chair.get("first_action") or "unknown (the chair could not be reached)", "", "## Seat by Seat"]
    for s in seats:
        if s.get("abstain"):
            md += ["", f"### {_seat_label(s['seat'])}: no usable answer"]
            continue
        md += ["", f"### {_seat_label(s['seat'])}: votes {s['vote']} ({s['confidence']} confidence)",
               f"- **For:** {s['case_for']}"]
        if s["attack"]:
            md.append(f"- **Against {s['attack_on'] or 'a rival'}:** {s['attack']}")
        md.append(f"- **Weakest point of its own pick:** {s['own_weakness']}")
        if s["vote"] != s["pick"]:
            md.append(f"- Changed from {s['pick']} because: {s['changed_because'] or 'no reason given'}")
    if chair.get("advice_note"):
        md += ["", f"> {chair['advice_note']}"]
    md += ["", "Your call. I can re-run this with other options, new facts or the full council (standard mode)."]
    return "\n".join(md)


def council_lite(question, ctx, memory=""):
    if CRISIS.search(question or ""):
        return {"halt": True, "markdown": ""}
    sim_spec = _read(LITE_DIR / "lite_prompt.txt")
    payload = {"framed_problem": str(question)[:5000], "memory": str(memory)[:1200]}
    meta, parsed, note = {}, None, ""
    for attempt in (0, 1):                  # the second try goes to a different model if the first one's JSON was unusable
        out = run_prompt("council.lite", sim_spec, payload, ctx, label="council.lite", note=note,
                         avoid=meta.get("slot") if attempt else None, meta=meta)
        try:
            parsed = _lite_parse(out)
            break
        except LLMError as e:
            if attempt:
                raise
            note = f"Your previous reply was rejected: {e}. Follow the output format exactly."
    if parsed is None:
        return {"halt": True, "markdown": ""}
    options, seats, blind = parsed
    ids = [o["id"] for o in options]
    votes, weighted, tied = _lite_tally(seats, ids)
    how, ruling, winner = "majority", None, tied[0]
    if len(tied) > 1:
        winner, ruling, how = _break_tie(question, options, tied, seats, weighted, ctx)
    warns = []
    first4 = Counter(s["pick"] for s in seats[:4] if not s.get("abstain"))
    if first4:
        top = first4.most_common()
        da = seats[4]
        if (not da.get("abstain") and (len(top) == 1 or top[0][1] > top[1][1]) and da["vote"] == top[0][0]):
            warns.append(f"the devil's advocate backed the option the other seats favoured ({top[0][0]}); "
                         "the prompt rule was not followed")
    chair_ok, chair = True, {}
    try:
        chair = run_prompt("council.lite_chair", _read(LITE_DIR / "chair_prompt.txt"), {
            "question": str(question)[:3000], "options": options, "seats": seats, "winner": winner, "tiebreak": ruling,
            "tally": {"votes": votes, "weighted": {k: round(v, 2) for k, v in weighted.items()}, "counted_by": "code"},
            "blind_spots": blind}, ctx, label="council.lite_chair")
    except BudgetExceeded:
        raise
    except LLMError as e:
        chair_ok = False
        backers = [s for s in seats if not s.get("abstain") and s["vote"] == winner]
        top_seat = max(backers, key=lambda s: CONF_W[s["confidence"]])
        chair = {"agrees": [f"{len(backers)} of {sum(1 for s in seats if not s.get('abstain'))} seats back {winner}"],
                 "clashes": [f"{_seat_label(s['seat'])} against {s['attack_on'] or 'a rival'}: {s['attack']}"
                             for s in seats if not s.get("abstain") and s["vote"] != winner and s["attack"]][:3],
                 "verdict_reason": top_seat["case_for"][:200], "plan": [],
                 "first_action": "", "advice_note": ""}
        warns.append(f"the chair call failed ({str(e)[:80]}), so the summary above is built from the seats' own words")
    ov = chair.get("overrule") if isinstance(chair.get("overrule"), dict) else None
    overruled = None
    if ov and _oid(ov.get("option"), ids) not in ("", winner) and len(str(ov.get("reason", "")).strip()) >= 20:
        overruled = _oid(ov["option"], ids)
        chair["overrule"] = {"option": overruled, "reason": str(ov["reason"]).strip()[:300]}
    rec = overruled or winner
    md = _lite_md(question, options, seats, blind, votes, weighted, tied, winner, how, ruling, chair, overruled, warns, chair_ok)
    lab = {o["id"]: o["label"] for o in options}[rec]
    reason = str(chair.get("verdict_reason", "")).strip() or "it had the strongest case."
    outcome = {"majority": "MAJORITY", "tiebreak": "TIEBREAK_RULING", "unbroken": "UNBROKEN_TIE"}[how]
    return {"outcome": outcome, "markdown": md, "digest": f"The council picked {lab}. {reason}",
            "chair": {"votes": votes, "weighted": weighted, "winner": winner, "recommended": rec, "how": how}}


def council(question, ctx, mode="lite", memory=""):
    """`lite` (default; `quick` is accepted as the same thing) = 2 calls. `standard` = the full multi-agent council."""
    if str(mode).lower() == "standard":
        return council_full(question, ctx, "standard", memory)
    return council_lite(question, ctx, memory)


# ----------------------------------------------------------------------------- research


def _rank(cands, n):
    mx = max([c["citation_count"] for c in cands] + [1])
    yr = dt.date.today().year

    def score(c):
        rel = sum(1 / (p + 1) for p in c.get("rank_hits", [0]))
        cites = math.log10(1 + c["citation_count"]) / math.log10(1 + mx)
        recent = 1.0 if (c["year"] or 0) >= yr - 3 else 0.4 if (c["year"] or 0) >= yr - 8 else 0.1
        return 0.5 * rel + 0.3 * cites + 0.2 * recent

    pool = [c for c in cands if c["status"] != "RETRACTED" and c["abstract"]]
    return sorted(pool, key=score, reverse=True)[:n]


def research_full(topic, ctx, n_papers=6):
    """The original 8-agent research flow. Kept, not wired to a tool: `research()` now runs the lean rolling-notes flow."""
    q = run_agent("research", 1, {"topic": topic, "constraints": {}}, ctx)
    if q.get("clarifying_question"):
        return {"markdown": "Clarifying question: " + str(q["clarifying_question"])}
    queries = [x.get("text", "") for x in q.get("queries", []) if x.get("text")][:3] or [topic]
    cands, fails = web.search_papers(queries)          # real APIs only; nothing comes from model memory
    top = _rank(cands, n_papers)
    if not top:
        return {"markdown": "No usable papers retrieved. Failures: " + ("; ".join(fails) or "no matches") + "."}
    summ = run_agent("research", 5, {"top_papers": top}, ctx)
    verification = [{"id": p["id"], "status": p["status"]} for p in top]
    crit, grade = parallel([
        lambda: run_agent("research", 6, {"papers": top, "summaries": summ}, ctx),
        lambda: run_agent("research", 7, {"papers": top, "summaries": summ, "verification": verification}, ctx)])
    for x in (crit, grade):
        if isinstance(x, Exception):
            raise x
    report = run_agent("research", 8, {"query": q, "top_papers": top, "summaries": summ, "critiques": crit,
                                       "grades": grade, "candidates_retrieved": len(cands)}, ctx, as_json=False)
    refs = [f"- {p['title']} ({p['year']}) [{p['status']}, {', '.join(p['source_db'])}] {p['doi'] or p['url']}"
            for p in top]
    note = ("\n\nRetrieval problems: " + "; ".join(fails)) if fails else ""
    return {"markdown": report + "\n\n## Source list (straight from the API records)\n" + "\n".join(refs) + note}



# ----------------------------------------------------------------------------- research LITE (EVILYN-6)
# Code fetches and owns every title, year, DOI and link. Models only plan, grade, take rolling notes and write.
# Papers are read 3 at a time through the model chain, which alternates (Gemini key 3 / Groq) between chunks; the notes
# carry every [n] forward, so a rate limit mid-run just hands the same notes to the next model.

RLITE = ROOT / "rooms" / "research" / "lite" / "agents"
PRESCREEN_K, CHUNK, MAX_REVISIONS = 24, 3, 1


def _mode(spec, letter):
    """The 'Mode A' / 'Mode B' part of a spec file (the screener file holds two jobs)."""
    for part in re.split(r"(?m)^## Mode ", spec):
        if part.startswith(letter):
            return "## Mode " + part
    return spec


def _stub_rest(notes, shortlist, upto, why):
    for n in range(upto, len(shortlist) + 1):
        notes += ("\n\n" if notes else "") + papers.stub_note(n, shortlist[n - 1], why)
    return notes


def research_lite(topic, ctx, n_papers=9):
    plan = run_prompt("research.plan", _read(RLITE / "01_planner.md"), {"topic": topic}, ctx, label="research.plan")
    if plan.get("clarifying_question"):
        q = str(plan["clarifying_question"])
        return {"markdown": "Clarifying question: " + q, "digest": q}
    since = plan.get("since_year") if isinstance(plan.get("since_year"), int) and 1900 < plan["since_year"] <= dt.date.today().year \
        else dt.date.today().year - 5
    queries = [str(q) for sq in (plan.get("subquestions") or []) if isinstance(sq, dict)
               for q in (sq.get("queries") or []) if q][:6] or [topic]
    cands, fails = web.search_papers(queries, since_year=since)       # real APIs only; nothing comes from model memory
    pool = papers.prescreen(cands, queries + [topic], PRESCREEN_K)
    if not pool:
        msg = "No usable papers retrieved. " + ("Problems: " + "; ".join(fails) + "." if fails else "No matches.")
        return {"markdown": msg, "digest": msg}

    # one batch relevance grade, only when there are more papers than the reader will take
    if len(pool) > n_papers:
        try:
            g = run_prompt("research.plan", _mode(_read(RLITE / "02_screener_reader.md"), "A"),
                           {"topic": topic, "papers": [{"i": i, "title": c["title"][:140], "abstract": c["abstract"][:200]}
                                                       for i, c in enumerate(pool)]}, ctx, label="research.grade")
            sc = {str(k): v for k, v in (g.get("scores") or {}).items() if isinstance(v, (int, float))}
            order = sorted(range(len(pool)), key=lambda i: (-sc.get(str(i), 0), i))
            keep = [i for i in order if sc.get(str(i), 3) >= 2]
            pool = [pool[i] for i in (keep if len(keep) >= 3 else order)]
        except BudgetExceeded:
            raise
        except LLMError:
            pass                                                       # the local pre-screen order is good enough
    shortlist = papers.verify_shortlist(pool[:n_papers])
    K = len(shortlist)

    # rolling notes: 3 papers per call, chain order alternates so Gemini and Groq take turns
    base = CFG.get("research.read") or ["gemini:3", "groq"]
    spec_b, notes, done = _mode(_read(RLITE / "02_screener_reader.md"), "B"), "", 0
    for ci, start in enumerate(range(0, K, CHUNK)):
        group = list(enumerate(shortlist[start:start + CHUNK], start + 1))
        seen = list(range(1, start + len(group) + 1))
        payload = {"PREVIOUS_NOTES": notes, "NEW_PAPERS": "\n\n".join(
            f"{papers.paper_tag(n, p)}\nAbstract: {p['abstract'][:700]}" for n, p in group)}
        chain, meta = (base if ci % 2 == 0 else list(reversed(base))), {}
        try:
            out = run_prompt(chain, spec_b, payload, ctx, as_json=False, label="research.read", meta=meta)
            lost = papers.missing_ids(out, seen)
            if lost:
                out = run_prompt(chain, spec_b, payload, ctx, as_json=False, label="research.read", avoid=meta.get("slot"),
                                 note=f"Your last answer dropped {', '.join(f'[{n}]' for n in lost)}. Keep EVERY [n].")
        except BudgetExceeded:
            raise
        except LLMError:
            break                                                     # every model is limited: finish with what we have
        for n in papers.missing_ids(out, seen):                        # still dropped: code writes the stub, never a model
            out += "\n\n" + papers.stub_note(n, shortlist[n - 1], "dropped by the model")
        notes, done = out, seen[-1]
    unread = done < K
    notes = _stub_rest(notes, shortlist, done + 1, "every model was rate-limited") if unread else notes

    # write, then check: code checks [n] and uncited claims, one critic pass, at most one revision
    draft, writer_err, crit_note = "", "", ""
    wspec = _read(RLITE / "03_writer.md")
    try:
        draft = papers.normalize_citations(run_prompt("research.write", wspec, {"TOPIC": topic, "ROLLING_NOTES": notes,
                                                                                "FIX_ISSUES": []}, ctx, as_json=False, label="research.write"))
        issues = papers.validate_citations(draft, K) + papers.uncited_paragraphs(draft)
        try:
            crit = run_prompt("research.critic", _read(RLITE / "04_critic.md"), {"DRAFT": draft, "ROLLING_NOTES": notes}, ctx,
                              label="research.critic")
            if crit.get("passed") is not True:
                issues += [str(i) for i in (crit.get("issues") or [])][:6]
        except BudgetExceeded:
            raise
        except LLMError:
            crit_note = "the critic model was unavailable, so only the code checks ran"
        if issues and MAX_REVISIONS:
            draft = papers.normalize_citations(run_prompt("research.write", wspec, {"TOPIC": topic, "ROLLING_NOTES": notes,
                                                                                    "FIX_ISSUES": issues}, ctx, as_json=False, label="research.write"))
    except BudgetExceeded:
        raise
    except LLMError as e:
        writer_err = str(e)[:100]
        if not draft:
            draft = "## Research notes\n" + notes + "\n\n_The writer model was unavailable, so these are the raw reading notes._"

    body, left = papers.finalize_report(draft, shortlist)
    left = [] if writer_err else left + papers.uncited_paragraphs(body.split("\n## References")[0])
    verified = sum(1 for p in shortlist if p["verified_2plus"])
    head = (f"# Research review: {topic[:120]}\n_Searched OpenAlex and arXiv for papers since {since}. {len(cands)} candidates, "
            f"{len(pool)} after screening, {K} read. {verified} of {K} are confirmed in two or more databases._\n\n")
    notes_out = []
    if fails:
        notes_out += fails
    if unread:
        notes_out.append("some papers were not summarized because every model was rate-limited; their raw abstracts were used")
    if crit_note:
        notes_out.append(crit_note)
    if left:
        notes_out += [f"unresolved after checking: {i}" for i in left]
    tail = ("\n## Verification notes\n" + "\n".join(f"- {n}" for n in notes_out) + "\n") if notes_out else ""
    digest = (f"Reviewed {K} real papers on {topic[:70]}, {verified} confirmed in two or more databases."
              + (" OpenAlex needs an API key, so only arXiv answered." if any("API key" in f for f in fails) else "")
              + " The cited review with links is on your screen.")
    return {"markdown": head + body + tail, "digest": digest}


def research(topic, ctx, n_papers=9, depth="lite"):
    """`lite` (default) = the rolling-notes flow, about 8 to 10 calls. `full` = the original 8-agent flow."""
    if str(depth).lower() == "full":
        return research_full(topic, ctx, min(n_papers, 8))
    return research_lite(topic, ctx, n_papers)


# ----------------------------------------------------------------------------- coder (never executes code)


def _safe_save(files, request):
    slug = re.sub(r"[^a-z0-9]+", "-", request.lower())[:30].strip("-") or "task"
    dest = ROOT / "workspace" / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{slug}"
    saved, skipped = [], []
    for f in files:
        p = str(f.get("path", "")).replace("\\", "/")
        parts = pathlib.PurePosixPath(p).parts
        if not p or p.startswith("/") or ".." in parts or any(":" in x for x in parts) or not isinstance(f.get("content"), str):
            skipped.append(p or "(empty path)")
            continue
        target = dest.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f["content"], encoding="utf-8")
        saved.append(p)
    return dest, saved, skipped


def code(request, ctx):
    brief = run_agent("coder", 1, {"request": request, "route": "standard"}, ctx)
    made = run_agent("coder", 2, {"task_brief": brief}, ctx)
    note = "NOT EXECUTED: this build has no sandbox, so nothing here has been run or tested."
    rev, sec = parallel([
        lambda: run_agent("coder", 3, {"task_brief": brief, "files": made.get("files", []), "runner_output": note}, ctx),
        lambda: run_agent("coder", 7, {"files": made.get("files", []), "manifest": made.get("manifest"), "plan": brief}, ctx)])
    for x in (rev, sec):
        if isinstance(x, Exception):
            raise x
    bad = [f for f in rev.get("findings", []) if f.get("severity") in ("blocker", "major")]
    if bad or sec.get("verdict") == "FIX_REQUIRED":
        made = run_agent("coder", 2, {"task_brief": brief, "existing_files": made.get("files", []),
                                      "feedback": {"review": rev.get("findings", []), "security": sec.get("findings", [])}}, ctx)
    files = list(made.get("files", [])) + ([made["manifest"]] if isinstance(made.get("manifest"), dict) and made["manifest"].get("content") else [])
    dest, saved, skipped = _safe_save(files, request)
    md = [f"# Code: {brief.get('goal', request)}", f"Language: {brief.get('language', '?')}",
          f"Saved to: {dest}", "Files: " + ", ".join(saved or ["none"])]
    if skipped:
        md.append("Skipped unsafe paths: " + ", ".join(skipped))
    md += [f"Reviewer verdict: {rev.get('verdict', '?')}  |  Security verdict: {sec.get('verdict', '?')}",
           f"Run command (not run): {made.get('run_command', '?')}", note]
    for f in (rev.get("findings", []) + sec.get("findings", []))[:6]:
        md.append(f"- [{f.get('severity')}] {f.get('issue', '')}")
    shown = [{"filename": str(f["path"]).replace("\\", "/"), "content": f["content"]}
             for f in files if str(f.get("path", "")).replace("\\", "/") in saved][:12]
    return {"markdown": "\n".join(md), "files": shown}
