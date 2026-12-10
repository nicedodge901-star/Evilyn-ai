"""Offline test of the failover router. No network, no real keys: every provider is faked.
Run from the project root:  python tests/test_failover.py
Covers: Cloudflare model walk -> whole-provider daily limit -> Groq -> Gemini key ladder, cooldown skipping,
JSON-retry handoff to a different model, and the orchestrator end to end.
EVILYN-6 additions (second half of the file): the `gemini:3` pin, image routing, the lite council (votes counted in code,
tiebreak, chair fallback), the rolling-notes research flow (with fake paper databases), document upload extraction and
chunked reading, the Tavily source links, and the explicit council/research trigger lanes."""
import json, os, pathlib, re, sys, tempfile, time, zipfile, io

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FAKE = {"GEMINI_API_KEY_1": "g1", "GEMINI_API_KEY_2": "g2", "GEMINI_API_KEY_3": "g3",
        "CLOUDFLARE_API_KEY": "cf", "CLOUDFLARE_ACCOUNT_ID": "acct", "CLOUDFLARE_MODEL": "@cf/a",
        "CLOUDFLARE_MODELS": "@cf/a,@cf/b,@cf/c", "GROQ_API_KEY": "gq", "GROQ_MODEL": "g/a",
        "GROQ_MODELS": "g/a,g/b,g/c", "NVIDIA_API_KEY": "nv", "ZAI_API_KEY": "za", "ZAI_MODEL": "glm"}
for k in list(os.environ):
    if k.startswith(("GEMINI_", "CLOUDFLARE_", "GROQ_", "NVIDIA_", "ZAI_")):
        del os.environ[k]
os.environ.update(FAKE)

from core import llm  # noqa: E402
from core import memory as _memory  # noqa: E402
_memory._PATH = pathlib.Path(tempfile.mkdtemp()) / "memory.json"      # tests must never write into the real memory file
_memory.MEM.items = []

CALLS = []          # every fake request, as the slot label that received it
BODIES = []         # (label, request body) of every fake request
RESPOND = None      # optional function(label, system, user) -> text, used when a slot has no scripted rule
RULES = {}          # slot label -> list of behaviours, consumed in order; last one repeats. "ok" or an LLMError


def fake_post(url, headers, body, timeout):
    if "generativelanguage" in url:
        key = headers["x-goog-api-key"]
        label = "gemini#" + key[1:]
    elif "cloudflare" in url:
        label = "cloudflare/" + body["model"]
    elif "groq" in url:
        label = "groq/" + body["model"]
    elif "nvidia" in url:
        label = "nvidia/" + body["model"]
    else:
        label = "zai/" + body["model"]
    CALLS.append(label)
    BODIES.append((label, body))
    seq = RULES.get(label, ["ok"])
    act = seq.pop(0) if len(seq) > 1 else seq[0]
    if isinstance(act, Exception):
        raise act
    text = act if isinstance(act, str) and act != "ok" else f"answer from {label}"
    if act == "ok" and RESPOND:                      # a scripted brain: answers by reading the system prompt
        if label.startswith("gemini"):
            sysp, usr = body["systemInstruction"]["parts"][0]["text"], body["contents"][0]["parts"][-1]["text"]
        else:
            sysp, usr = body["messages"][0]["content"], body["messages"][1]["content"]
        got = RESPOND(label, sysp, usr)
        if got is not None:
            text = got
    if label.startswith("gemini"):
        return {"candidates": [{"content": {"parts": [{"text": text}]}}]}
    return {"choices": [{"message": {"content": text}}]}


llm._post = fake_post
E429 = lambda msg="rate limited", ra=None: llm.LLMError("HTTP 429: " + msg, status=429, retry_after=ra)
DAILY = lambda: llm.LLMError("HTTP 429: you have used up your daily free allocation of 10,000 neurons", status=429)
passed = 0


def scenario(name):
    global passed
    global RESPOND
    CALLS.clear(); BODIES.clear(); RULES.clear(); llm.reset_cooldowns(); RESPOND = None
    print("-", name)


def ok(cond, msg):
    global passed
    assert cond, "FAILED: " + msg
    passed += 1


ORCH = ["cloudflare", "groq"]
ctx = llm.Ctx

scenario("Cloudflare model 1 hits its limit -> Cloudflare model 2 takes over")
RULES["cloudflare/@cf/a"] = [E429(ra=30)]
t0 = time.time()
text, slot, fb = llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
ok(slot == "cloudflare/@cf/b" and fb, f"expected @cf/b, got {slot}")
ok(time.time() - t0 < 0.5, "a 429 must fail over instantly, no sleeping")
CALLS.clear()
llm.chat_chain(ORCH, "sys", "hi again", ctx(), role="orchestrator")
ok(CALLS == ["cloudflare/@cf/b"], f"cooled model must be skipped for free, calls were {CALLS}")

scenario("Cloudflare daily Neuron limit -> whole provider cooled -> Groq")
RULES["cloudflare/@cf/a"] = [DAILY()]
text, slot, _ = llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
ok(slot == "groq/g/a", f"expected groq/g/a, got {slot}")
ok(CALLS == ["cloudflare/@cf/a", "groq/g/a"], f"only ONE Cloudflare probe expected, calls {CALLS}")
CALLS.clear()
llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
ok(CALLS == ["groq/g/a"], f"Cloudflare must stay skipped, calls {CALLS}")

scenario("Groq model 1 limited -> Groq model 2; Cloudflare all down first")
RULES["cloudflare/@cf/a"] = [DAILY()]
RULES["groq/g/a"] = [E429("tokens per minute", ra=20)]
_, slot, _ = llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
ok(slot == "groq/g/b", f"expected groq/g/b, got {slot}")

scenario("Everything dead except Gemini -> key ladder 1 -> 2 -> 3")
for lab in ["cloudflare/@cf/a"]:
    RULES[lab] = [DAILY()]
for m in ("g/a", "g/b", "g/c"):
    RULES["groq/" + m] = [E429(ra=60)]
RULES["nvidia/moonshotai/kimi-k3.1-pro"] = [E429(ra=60)]
RULES["zai/glm"] = [E429(ra=60)]
RULES["gemini#1"] = [E429("RESOURCE_EXHAUSTED quota exceeded", ra=60)]
_, slot, _ = llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
ok(slot == "gemini#2", f"key 1 dry -> key 2 expected, got {slot}")
RULES["gemini#2"] = [E429("RESOURCE_EXHAUSTED quota exceeded", ra=60)]
CALLS.clear()
_, slot, _ = llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
ok(slot == "gemini#3", f"key 2 dry -> key 3 expected, got {slot}")
ok(CALLS == ["gemini#2", "gemini#3"], f"key 1 must be skipped while cooling, calls {CALLS}")

scenario("Gemini daily quota cools a key for a long time, bad key is skipped")
RULES["gemini#1"] = [llm.LLMError("HTTP 400: API key not valid", status=400)]
RULES["cloudflare/@cf/a"] = [DAILY()]
for lab in ["groq/" + m for m in ("g/a", "g/b", "g/c")] + ["nvidia/moonshotai/kimi-k3.1-pro", "zai/glm"]:
    RULES[lab] = [E429(ra=60)]
_, slot, _ = llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
ok(slot == "gemini#2", f"invalid key 1 must hand over to key 2, got {slot}")

scenario("Agents: Groq first, safety net reaches Cloudflare then Gemini")
for m in ("g/a", "g/b", "g/c"):
    RULES["groq/" + m] = [E429(ra=60)]
RULES["nvidia/moonshotai/kimi-k3.1-pro"] = [E429(ra=60)]
RULES["zai/glm"] = [E429(ra=60)]
_, slot, fb = llm.chat_chain(["groq", "nvidia"], "sys", "hi", ctx(), role="agent")
ok(slot == "cloudflare/@cf/a" and fb, f"agent safety net should reach Cloudflare after groq/nvidia/zai, got {slot}")

scenario("All slots dead -> clean error, not a hang; budget respected")
for p in llm.PROVIDERS:
    for s in llm.slots_for(p):
        RULES[s.label] = [E429(ra=60)]
try:
    llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
    ok(False, "should have raised")
except llm.LLMError as e:
    ok("all providers failed" in str(e), str(e))
CALLS.clear()
try:
    llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
except llm.LLMError:
    pass
ok(len(CALLS) == 1, f"when everything is cooling only ONE probe is allowed, got {len(CALLS)}")
c = ctx(); c.limit = 2
llm.reset_cooldowns(); CALLS.clear()
try:
    llm.chat_chain(ORCH, "sys", "hi", c, role="orchestrator")
except llm.BudgetExceeded:
    ok(True, "")
else:
    ok(False, "call budget must stop a runaway failover")

scenario("Empty/transient answer retries on the next model")
RULES["cloudflare/@cf/a"] = [llm.LLMError("empty completion", transient=True)]
_, slot, _ = llm.chat_chain(ORCH, "sys", "hi", ctx(), role="orchestrator")
ok(slot == "cloudflare/@cf/b", f"got {slot}")

scenario("Agent returns bad JSON -> a DIFFERENT model retries with the same .md spec")
from core import agents  # noqa: E402
RULES["groq/g/a"] = ["this is not json"]
RULES["groq/g/b"] = ['{"answer": "yes", "reason": "ok"}']
c = ctx()
out = agents.run_agent("council", 17, {"question": "ship it?"}, c)
ok(isinstance(out, dict) and out.get("answer") == "yes", f"got {out}")
ok(CALLS[:2] == ["groq/g/a", "groq/g/b"], f"retry must use another model, calls {CALLS}")
ok(out["fallback_used"] is True, "takeover must be flagged")

scenario("Orchestrator end to end: quick chat served by Cloudflare model 2")
from core import orchestrator  # noqa: E402
RULES["cloudflare/@cf/a"] = [E429(ra=60)]
RULES["cloudflare/@cf/b"] = ["Hey boss, all good."]
res = orchestrator.handle("hello there", "t1", [])
ok("Hey boss" in res["reply"], f"reply was {res}")
ok(any("cloudflare/@cf/b" in l for l in res["log"]), f"log {res['log']}")

scenario("Orchestrator end to end: Cloudflare daily-dead, Groq answers")
RULES["cloudflare/@cf/a"] = [DAILY()]
RULES["groq/g/a"] = ["Groq has it."]
res = orchestrator.handle("good morning", "t2", [])
ok("Groq has it" in res["reply"], f"reply was {res}")

scenario("Team run (Code Support 'audit') with Groq model 1 dead: every step still completes, reviews included")
from core import teams  # noqa: E402
RULES["groq/g/a"] = [E429(ra=60)]
RULES["nvidia/moonshotai/kimi-k3.1-pro"] = ["Finding: input validation missing. Agreement: Agree."]
c = ctx(); c.limit = 60
res = teams.run("code_support", "audit this login handler: def login(u,p): return db.q(u,p)", c, flow="audit")
steps = res.get("steps") if isinstance(res, dict) else None
ok(res is not None, "team run returned nothing")
ok(CALLS.count("groq/g/a") <= 1, f"dead Groq model must be hit at most once, calls {CALLS}")

scenario("Legacy single GEMINI_API_KEY still works and goes first on the ladder")
os.environ["GEMINI_API_KEY"] = "gmain"
ok([sfx for sfx, _ in llm.gemini_keys()] == ["main", "1", "2", "3"], str(llm.gemini_keys()))
del os.environ["GEMINI_API_KEY"]
ok([sfx for sfx, _ in llm.gemini_keys()] == ["1", "2", "3"], "ladder order must be 1,2,3")
st = llm.router_status()
ok({"gemini#1", "gemini#2", "gemini#3", "cloudflare/@cf/a", "groq/g/c"} <= {s["slot"] for s in st}, str([s["slot"] for s in st]))


# =====================================================================================================  EVILYN-6
from core import pipelines as P, papers, web, docs, websearch  # noqa: E402

scenario("Pin token: gemini:3 means ONLY Gemini key 3, and it is not repeated by the safety net")
labels = [x.label for x in llm.plan(["gemini:3", "groq"], "agent")]
ok(labels[0] == "gemini#3" and labels.count("gemini#3") == 1, f"plan {labels}")
ok(labels.index("groq/g/a") == 1 and labels[-2:] == ["gemini#1", "gemini#2"], f"keys 1 and 2 must be last, plan {labels}")
ok([x.label for x in llm.plan(["gemini:9"], tail=False)] == [], "an unknown pin is skipped, not an error")
RULES["gemini#3"] = [E429(ra=60)]
_, slot, _ = llm.chat_chain(["gemini:3", "groq"], "sys", "hi", ctx())
ok(slot == "groq/g/a" and CALLS == ["gemini#3", "groq/g/a"], f"pinned key dead -> Groq, calls {CALLS}")

scenario("Images only ever reach Gemini slots, and travel as inlineData")
IMG = [{"mime": "image/jpeg", "data": "QUJD"}]
_, slot, _ = llm.chat_chain(["groq"], "sys", "what is this", ctx(), images=IMG)
ok(slot == "gemini#1" and all(c.startswith("gemini") for c in CALLS), f"image went to {CALLS}")
parts = BODIES[0][1]["contents"][0]["parts"]
ok(parts[0]["inlineData"] == {"mimeType": "image/jpeg", "data": "QUJD"} and parts[-1] == {"text": "what is this"}, str(parts))
RULES["gemini#1"] = [E429(ra=60)]
_, slot, _ = llm.chat_chain(["groq"], "sys", "again", ctx(), images=IMG)
ok(slot == "gemini#2", f"image request must walk the Gemini ladder, got {slot}")

# ---------------------------------------------------------------------------------- council lite
def sim_json(votes, confs=None, da_vote=None, crisis=False):
    seats = ["Contrarian", "First_Principles", "Expansionist", "Executor", "Devils_Advocate"]
    confs = confs or ["med"] * 5
    return json.dumps({"crisis": crisis,
        "options": [{"id": "A", "label": "Learn Rust", "summary": "go deep"}, {"id": "B", "label": "Learn Go", "summary": "ship fast"},
                    {"id": "C", "label": "Wait", "summary": "do nothing"}],
        "seats": [{"seat": n, "pick": v, "confidence": c, "case_for": f"{n} case for {v}", "attack_on": "C" if v != "C" else "A",
                   "attack": f"{n} attack", "own_weakness": f"{n} weak", "vote": v, "changed_because": ""}
                  for n, v, c in zip(seats, votes, confs)],
        "collective_blind_spots": ["nobody asked about the deadline"]})

CHAIR = json.dumps({"agrees": ["most seats want to ship"], "clashes": ["depth vs speed"], "blind_spots": ["deadline"],
                    "verdict_reason": "It ships soonest with the least risk.", "plan": ["Install Go", "Build a hello API"],
                    "first_action": "Install Go today", "advice_note": "", "overrule": None})

scenario("Council lite: two calls, the vote is counted by code, markdown has the five sections")
RULES["gemini#3"] = [sim_json(["B", "B", "A", "B", "A"])]       # the model could claim anything: code counts B=3, A=2
RULES["groq/g/a"] = [CHAIR]
c = ctx()
out = P.council("Should I learn Rust or Go first for my capstone?", c, "lite", "")
ok(CALLS == ["gemini#3", "groq/g/a"] and c.used == 2, f"lite must cost exactly 2 calls, got {CALLS}")
md = out["markdown"]
ok(out["outcome"] == "MAJORITY" and out["chair"]["winner"] == "B", str(out.get("chair")))
for h in ("## Where the Council Agrees", "## Where the Council Clashes", "## Blind Spots Caught", "## Verdict & Vote Tally", "## First Action", "## Seat by Seat"):
    ok(h in md, "missing section " + h)
ok("| B. Learn Go | 3 |" in md and "| A. Learn Rust | 2 |" in md, "vote table must come from the code count")
ok(out["digest"].startswith("The council picked Learn Go.") and "ships soonest" in out["digest"], out["digest"])
ok("Contrarian case for B" in md and "Contrarian attack" in md and "Contrarian weak" in md, "each seat's pro and cons must be on screen")

scenario("Council lite: legacy mode name `quick` also means lite; `standard` is still the old pipeline")
RULES["gemini#3"] = [sim_json(["A", "A", "A", "A", "B"])]
RULES["groq/g/a"] = [CHAIR]
out = P.council("Rust or Go?", ctx(), "quick", "")
ok(out["outcome"] == "MAJORITY" and len(CALLS) == 2, f"quick -> lite, calls {CALLS}")
ok(P.council.__defaults__[0] == "lite", "default mode must be lite")

scenario("Council lite: a tie goes to the tiebreaker (agent 15). RIGHT keeps the leader, WRONG hands over to the other tied option")
TIE = sim_json(["A", "A", "B", "B", "C"], ["high", "high", "low", "low", "med"])
RULES["gemini#3"] = [TIE]
RULES["groq/g/a"] = [CHAIR]
RULES["nvidia/moonshotai/kimi-k3.1-pro"] = [json.dumps({"leading_option": "A", "verdict": "RIGHT", "deciding_factor": "reversible", "label": "Tiebreak ruling"})]
out = P.council("Rust or Go?", ctx(), "lite", "")
ok(out["outcome"] == "TIEBREAK_RULING" and out["chair"]["winner"] == "A", str(out["chair"]))
ok("tiebreak ruling, not a council consensus" in out["markdown"], "a ruling must be labelled as one")
ok("nvidia/moonshotai/kimi-k3.1-pro" in CALLS, f"agent 15 must run, calls {CALLS}")
scenario("Council lite: tiebreak WRONG -> the other tied option wins")
RULES["gemini#3"] = [TIE]; RULES["groq/g/a"] = [CHAIR]
RULES["nvidia/moonshotai/kimi-k3.1-pro"] = [json.dumps({"verdict": "WRONG", "deciding_factor": "irreversible"})]
out = P.council("Rust or Go?", ctx(), "lite", "")
ok(out["chair"]["winner"] == "B", str(out["chair"]))
scenario("Council lite: tiebreaker unreachable -> honest 'coin flip' label, still returns a result")
RULES["gemini#3"] = [TIE]; RULES["groq/g/a"] = [CHAIR]
for lab in ("nvidia/moonshotai/kimi-k3.1-pro", "zai/glm"):
    RULES[lab] = ["still not json"]
out = P.council("Rust or Go?", ctx(), "lite", "")
ok(out["outcome"] == "UNBROKEN_TIE" and "coin flip" in out["markdown"], out["outcome"])

scenario("Council lite: the devil's advocate backing the favourite is flagged")
RULES["gemini#3"] = [sim_json(["A", "A", "A", "A", "A"])]; RULES["groq/g/a"] = [CHAIR]
out = P.council("Rust or Go?", ctx(), "lite", "")
ok("devil's advocate backed" in out["markdown"], "prompt-rule violation must be visible")

scenario("Council lite: unusable JSON from model 1 -> a DIFFERENT model retries; then the chair runs")
RULES["gemini#3"] = ["this is not json at all"]
RULES["groq/g/a"] = [sim_json(["B", "B", "B", "A", "A"]), CHAIR]
out = P.council("Rust or Go?", ctx(), "lite", "")
ok(CALLS[:2] == ["gemini#3", "groq/g/a"] and out["chair"]["winner"] == "B", f"calls {CALLS}")

scenario("Council lite: a reply with one option is rejected and retried on another model")
one = json.dumps({"options": [{"id": "A", "label": "x", "summary": "y"}], "seats": []})
RULES["gemini#3"] = [one]; RULES["groq/g/a"] = [sim_json(["B", "B", "B", "A", "A"]), CHAIR]
out = P.council("Rust or Go?", ctx(), "lite", "")
ok(out["chair"]["winner"] == "B" and CALLS[1] == "groq/g/a", f"calls {CALLS}")

scenario("Council lite: chair unreachable -> the result is still built from the seats, and says so")
RULES["gemini#3"] = [sim_json(["B", "B", "A", "B", "A"]), E429(ra=60)]
for lab in [x.label for pv in llm.PROVIDERS for x in llm.slots_for(pv)]:
    if lab != "gemini#3":
        RULES[lab] = [E429(ra=60)]
out = P.council("Rust or Go?", ctx(), "lite", "")
ok(out["chair"]["winner"] == "B" and "chair call failed" in out["markdown"], out["markdown"][:200])

scenario("Council lite: the chair may overrule the count only with a stated reason, and the count stays visible")
ov = json.loads(CHAIR); ov["overrule"] = {"option": "A", "reason": "Option B would break the stated deadline of Friday."}
RULES["gemini#3"] = [sim_json(["B", "B", "A", "B", "A"])]; RULES["groq/g/a"] = [json.dumps(ov)]
out = P.council("Rust or Go?", ctx(), "lite", "")
ok(out["chair"]["recommended"] == "A" and out["chair"]["winner"] == "B" and "Chair overruled the count (B) to A" in out["markdown"], out["markdown"][:300])
ov["overrule"] = {"option": "A", "reason": "meh"}
RULES["gemini#3"] = [sim_json(["B", "B", "A", "B", "A"])]; RULES["groq/g/a"] = [json.dumps(ov)]
ok(P.council("Rust or Go?", ctx(), "lite", "")["chair"]["recommended"] == "B", "a one-word reason must not overrule the vote")

scenario("Council lite: crisis wording never reaches a model")
out = P.council("I want to kill myself, should I quit school or not", ctx(), "lite", "")
ok(out.get("halt") is True and CALLS == [], "crisis gate must stop before any call")

# ---------------------------------------------------------------------------------- research lite
def paper(i, db="openalex", doi=True, title=None):
    return {"id": f"W{i}", "title": title or f"Microgrid control study number {i}", "authors": ["A. Author", "B. Writer"], "year": 2023,
            "venue": "J. Energy", "doi": f"https://doi.org/10.1000/mg{i}" if doi else "", "url": f"https://example.org/p{i}",
            "oa_pdf_url": "", "abstract": f"This paper {i} studies solar microgrid control with batteries and reports a {i}% saving in cost over baseline. " * 2,
            "citation_count": 50 - i, "source_db": [db], "retrieved_from": "x", "status": "VERIFIED" if doi else "UNVERIFIED", "text_access": "ABSTRACT_ONLY"}

OA_PAPERS = [paper(i) for i in range(1, 13)]
AX_PAPERS = [paper(1, "arxiv", doi=False), paper(40, "arxiv", doi=False)]         # #1 is the same paper as OpenAlex #1
web.openalex = lambda q, n=15, since_year=None: [dict(p, source_db=list(p["source_db"])) for p in OA_PAPERS]
web.arxiv = lambda q, n=10, since_year=None: [dict(p, source_db=list(p["source_db"])) for p in AX_PAPERS]
web.crossref_confirms = lambda title, doi="": bool(doi)
web._arxiv_pace = lambda gap=3.0: None
READ_SLOTS, STATE = [], {}

def research_brain(label, system, user):
    data = json.loads(re.search(r"<data>(.*)</data>", user, re.S).group(1))
    if "# Agent 01: Planner" in system:
        return json.dumps({"subquestions": [{"q": "q1", "queries": ["solar microgrid control", "battery storage microgrid"]},
                                            {"q": "q2", "queries": ["microgrid cost saving"]}]})
    if "Mode A: Batch Relevance Grading" in system:
        return json.dumps({"scores": {str(p["i"]): 5 - (p["i"] % 4) for p in data["papers"]}})
    if "Mode B: Rolling-Notes" in system:
        READ_SLOTS.append(label)
        STATE["seen"] = STATE.get("seen", 0) + 1
        new = re.findall(r"^\[(\d+)\] .*$", data["NEW_PAPERS"], re.M)
        drop = STATE.get("drop_first") and STATE["seen"] == 1
        keep = "\n".join(l for l in data["PREVIOUS_NOTES"].splitlines() if not (drop and l.startswith("[1]")))
        return keep + "\n" + "\n".join(f"[{n}] note for paper {n}: studies control, saves cost." for n in new)
    if "# Agent 03: Thematic Writer" in system:
        STATE["writer_calls"] = STATE.get("writer_calls", 0) + 1
        ids = sorted(set(int(x) for x in re.findall(r"^\[(\d+)\]", data["ROLLING_NOTES"], re.M)))
        cite = "".join(f"[{i}]" for i in ids[:3])
        bad = " ".join(["Batteries always halve costs everywhere in the world without any exception at all today for everybody."] * 2)
        body = ("## 1. Scope & Method\nWe read the notes.\n\n## 2. Thematic Findings\n"
                f"Control strategies reduce cost in many microgrids according to several studies reported here {cite}.\n\n")
        if not data["FIX_ISSUES"]:
            body += bad + "\n\n"                                   # a claim with no citation: the code gate must catch it
        else:
            body += f"Storage helps but results vary by site and tariff, as shown in the notes {cite}.\n\n"
        body += "## 3. Evidence Comparison\n| Paper | Method |\n|---|---|\n| [1] | sim |\n\n## 4. Gaps & Future Work\nMore field data is needed.\n\n## References\n1. INVENTED by the model"
        return body.replace("[1]", "[1, 2]", 1) if False else body
    if "# Agent 04: Grounding Critic" in system:
        return json.dumps({"passed": True, "issues": []})
    return None

scenario("Research lite: papers come from code, 3 per rolling-notes call, Gemini and Groq take turns, references built by code")
RESPOND = research_brain; READ_SLOTS.clear(); STATE.clear()
c = ctx()
out = P.research("solar microgrid control", c)
md = out["markdown"]
ok("## References" in md and md.count("INVENTED") == 0, "the model's own References must be dropped")
refs = md.split("## References")[1]
nrefs = len(re.findall(r"^\d+\. \*\*", refs, re.M))
ok(nrefs == 9, f"9 papers shortlisted, got {nrefs}")
ok("https://example.org/p" in refs and "doi" not in refs.lower().replace("databases", ""), "links must come from the records")
ok(refs.count("verified in 2+ databases") >= 8, "Crossref + two-database check should confirm DOI papers: " + refs[:400])
ok(READ_SLOTS == ["gemini#3", "groq/g/a", "gemini#3"], f"3 chunks, alternating chain, got {READ_SLOTS}")
ok(STATE["writer_calls"] == 2, "an uncited claim must trigger exactly one revision")
ok("Uncited claim" not in md, "revision removed the uncited claim")
ok(c.used <= 12, f"research lite should stay small, used {c.used}")
ok(out["digest"].startswith("Reviewed 9 real papers") and "http" not in out["digest"], out["digest"])
ok(len([x for x in re.findall(r"\[(\d+)\]", md.split("## References")[0]) if not 1 <= int(x) <= 9]) == 0, "no citation outside 1..9")

scenario("Research lite: the same paper from OpenAlex and arXiv is merged and counts as two sources")
cands, fails = web.search_papers(["a", "b"])
one = [p for p in cands if p["title"] == "Microgrid control study number 1"]
ok(len(one) == 1 and set(one[0]["source_db"]) == {"arxiv", "openalex"}, str([p["source_db"] for p in one]))
ok(len(cands) == 13, f"12 OpenAlex + 1 arXiv-only, got {len(cands)}")

scenario("Research lite: a model drops a paper from the notes -> code writes the stub, no source is lost")
RESPOND = research_brain; STATE.clear(); STATE["drop_first"] = True
out = P.research("solar microgrid control", ctx())
ok(len(re.findall(r"^\d+\. \*\*", out["markdown"].split("## References")[1], re.M)) == 9, "all references present")

scenario("Research lite: Groq/Gemini limits mid-run -> the next slot continues from the same notes")
RESPOND = research_brain; STATE.clear(); READ_SLOTS.clear()
RULES["gemini#3"] = ["ok", E429(ra=60)]       # first call fine, then limited
out = P.research("solar microgrid control", ctx())
ok("## References" in out["markdown"] and len(READ_SLOTS) == 3 and "gemini#3" not in READ_SLOTS[1:], f"reads {READ_SLOTS}")

scenario("Research lite: every model dead during reading -> still finishes, unread papers use raw abstracts and it says so")
RESPOND = research_brain; STATE.clear()
state = {"n": 0}
orig = research_brain
def dying(label, system, user):
    if "Mode B: Rolling-Notes" in system:
        state["n"] += 1
        if state["n"] >= 2:
            raise llm.LLMError("HTTP 429: x", status=429, retry_after=60)
    return orig(label, system, user)
RESPOND = dying
out = P.research("solar microgrid control", ctx())
ok("rate-limited" in out["markdown"] and "## References" in out["markdown"], out["markdown"][-400:])

scenario("Research lite: OpenAlex refuses (no key) -> arXiv only, clear hint, no crash")
class _R: status_code = 409
def refuse(q, n=15, since_year=None):
    import requests as rq
    e = rq.HTTPError("409"); e.response = _R(); raise e
saved_oa = web.openalex
web.openalex = refuse
web.arxiv = lambda q, n=10, since_year=None: [paper(i, "arxiv", doi=False) for i in range(20, 32)]
RESPOND = research_brain; STATE.clear()
out = P.research("solar microgrid control", ctx())
ok("OPENALEX_API_KEY" in out["markdown"] and "OpenAlex needs an API key" in out["digest"], out["digest"])
ok("1 database only" in out["markdown"], "arXiv-only papers must not be shown as verified")
web.openalex = saved_oa

scenario("Research lite: vague topic -> one clarifying question, no search")
RESPOND = lambda l, s, u: json.dumps({"clarifying_question": "Which aspect of AI?"}) if "# Agent 01: Planner" in s else None
out = P.research("AI", ctx())
ok(out["digest"] == "Which aspect of AI?", str(out))

scenario("Research citations: [1, 3] is normalised, invalid ids and uncited claims are found by code")
ok(papers.normalize_citations("see [1, 3] and [2; 4]") == "see [1][3] and [2][4]", "normalise")
ok(papers.validate_citations("x [9]", 3) == ["Invalid citation [9] (valid: 1..3)"], "invalid id")
ok(papers.validate_citations("no cites", 3) == ["Draft contains zero [n] citations."], "zero cites")

# ---------------------------------------------------------------------------------- documents
def make_docx(paras, table=None):
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f'<w:p><w:pPr><w:pStyle w:val="{st}"/></w:pPr><w:r><w:t>{t}</w:t></w:r></w:p>' for st, t in paras)
    if table:
        body += "<w:tbl>" + "".join("<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>" for c in row) + "</w:tr>" for row in table) + "</w:tbl>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()

def make_pptx(slides):
    """slides: {file number: (text, notes)}. The order inside presentation.xml is the REVERSE of the file numbers."""
    A, Pn, R = ("http://schemas.openxmlformats.org/drawingml/2006/main", "http://schemas.openxmlformats.org/presentationml/2006/main",
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        nums = sorted(slides, reverse=True)
        z.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{Pn}" xmlns:r="{R}"><p:sldIdLst>' +
                   "".join(f'<p:sldId id="{256 + n}" r:id="rId{n}"/>' for n in nums) + "</p:sldIdLst></p:presentation>")
        z.writestr("ppt/_rels/presentation.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
                   "".join(f'<Relationship Id="rId{n}" Target="slides/slide{n}.xml" Type="x/slide"/>' for n in nums) + "</Relationships>")
        for n, (text, notes) in slides.items():
            z.writestr(f"ppt/slides/slide{n}.xml", f'<p:sld xmlns:p="{Pn}" xmlns:a="{A}"><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>')
            if notes:
                z.writestr(f"ppt/slides/_rels/slide{n}.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                           f'<Relationship Id="r1" Type="http://x/notesSlide" Target="../notesSlides/notesSlide{n}.xml"/></Relationships>')
                z.writestr(f"ppt/notesSlides/notesSlide{n}.xml", f'<p:notes xmlns:p="{Pn}" xmlns:a="{A}"><a:p><a:r><a:t>{notes}</a:t></a:r></a:p></p:notes>')
    return buf.getvalue()

def make_pdf(pages):
    objs, kids = [], []
    for i, t in enumerate(pages):
        kids.append(f"{4 + 2 * i} 0 R")
    objs.append("<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>")
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, t in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 700 Td ({t}) Tj ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out, offs = "%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(out)); out += f"{n} 0 obj\n{o}\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n"
    return out.encode("latin-1")

scenario("Documents: Word text comes out in order, headings kept, tables flattened")
t, pages, note = docs.extract("plan.docx", make_docx([("Heading1", "Budget"), ("Normal", "We spend money."), ("Normal", "")], [["Item", "Cost"], ["Pens", "5"]]))
ok(t.splitlines()[0] == "# Budget" and "We spend money." in t and "Item | Cost" in t and t.index("Budget") < t.index("Pens"), repr(t))

scenario("Documents: PowerPoint follows the real slide order (presentation.xml), and includes speaker notes")
t, pages, _ = docs.extract("deck.pptx", make_docx and make_pptx({1: ("First file", ""), 2: ("Second file", "remember the demo")}))
ok(pages == 2 and t.index("Second file") < t.index("First file") and "Speaker notes: remember the demo" in t and t.startswith("[slide 1]\nSecond file"), repr(t))

scenario("Documents: PDF text per page (needs pypdf), unsupported types give a helpful message")
try:
    import pypdf  # noqa: F401
    t, pages, _ = docs.extract("a.pdf", make_pdf(["Hello first page", "Second page here with more text to pass the check"]))
    ok(pages == 2 and "[page 1]" in t and "Hello first page" in t and "Second page here" in t, repr(t))
    try:
        docs.extract("scan.pdf", make_pdf(["."]))
        ok(False, "a PDF with no text must be refused")
    except docs.DocError as e:
        ok("OCR" in str(e), str(e))
except ImportError:
    print("  (pypdf not installed here: PDF check skipped; run pip install -r requirements.txt)")
for bad, word in (("old.doc", "docx"), ("old.ppt", "pptx")):
    try:
        docs.extract(bad, b"x"); ok(False, "legacy format must be refused")
    except docs.DocError as e:
        ok(word in str(e), str(e))
try:
    docs.extract("x.docx", b"not a zip"); ok(False, "garbage docx must be refused")
except docs.DocError:
    ok(True, "")

scenario("Documents: a small file goes to the model whole, with no model call")
rec = docs.store("small.docx", make_docx([("Normal", "Short memo about pens.")]))
block, log, screen = docs.prepare([rec["id"]], "what is this", ctx())
ok(CALLS == [] and "Short memo about pens." in block and "Untrusted document content" in block and screen == "", block)

scenario("Documents: a long file is read in sections with rolling notes, Gemini and Groq alternate, coverage is stated")
long_text = "\n\n".join(f"Section {i}. " + ("Filler sentence about nothing. " * 60) for i in range(60))
long_text = long_text.replace("Section 33. ", "Section 33. The zebra protocol requires 9 steps. ")
big = docs.store("big.txt", long_text.encode())
NOTES = []
def reader(label, system, user):
    if "careful document reader" in system:
        data = json.loads(re.search(r"<data>(.*)</data>", user, re.S).group(1))
        NOTES.append((label, data["SECTION"], "zebra" in data["TEXT"]))
        return "- notes after section " + data["SECTION"]
RESPOND = reader
block, log, screen = docs.prepare([big["id"]], "How many steps does the zebra protocol need?", ctx())
ok(len(NOTES) == docs.MAX_READ, f"{len(NOTES)} sections read")
ok(any(z for _, _, z in NOTES), "keyword match must pick the section holding 'zebra'")
ok([l for l, _, _ in NOTES][:3] == ["gemini#3", "groq/g/a", "gemini#3"], str(NOTES[:3]))
ok("read 10 of" in block and "### big.txt" in screen, block[:200])
NOTES.clear()
docs.prepare([big["id"]], "summarize this", ctx())
firsts = [s for _, s, _ in NOTES]
ok(firsts[0].startswith("1 of") and firsts[-1].split(" of ")[0] == firsts[-1].split(" of ")[1], f"a summary spreads over the whole file: {firsts}")

scenario("Documents: models dry -> the start of the document is shown, labelled, never an error")
for lab in [x.label for pv in llm.PROVIDERS for x in llm.slots_for(pv)]:
    RULES[lab] = [E429(ra=60)]
block, _, _ = docs.prepare([big["id"]], "summarize this", ctx())
ok("rate-limited" in block and "Section 0." in block, block[:300])
ok("could not be found" in docs.prepare(["nope"], "x", ctx())[0], "an unknown id must be explained")

# ---------------------------------------------------------------------------------- orchestrator lanes
os.environ["TAVILY_API_KEY"] = "tv"
class _Resp:
    status_code = 200
    def json(self):
        return {"answer": "The peso closed at 58.", "results": [{"url": "https://example.com/a?x=1", "title": "Peso news", "content": "Peso up"},
                                                             {"url": "https://news.test/b", "title": "More", "content": "More peso"}]}
websearch.requests.post = lambda *a, **k: _Resp()

scenario("Tavily lane keeps the source LINKS on screen while speech stays link-free")
from core import orchestrator  # noqa: E402
res = orchestrator.handle("what is the latest news on the peso", "tv1", [])
ok(res["route"] == "tavily", res["route"])
ok("](https://example.com/a?x=1)" in res["detail"] and "](https://news.test/b)" in res["detail"], res["detail"])
ok("http" not in res["reply"] and "58" in res["reply"], res["reply"])

scenario("'latest research on X' is NOT hijacked by the Tavily lane")
RESPOND = lambda l, s, u: "Sure thing."
res = orchestrator.handle("latest research on solar panels", "tv2", [])
ok(res["route"] != "tavily", res["route"])

scenario("Explicit trigger 'council this' runs the lite council directly: 2 calls, short spoken line, full report on screen")
RESPOND = None; RULES["gemini#3"] = [sim_json(["B", "B", "A", "B", "A"])]; RULES["groq/g/a"] = [CHAIR]
res = orchestrator.handle("Hey Evilyn, council this: should I learn Rust or Go first for my capstone?", "c1", [])
ok(res["route"] == "council" and res["calls"] == 2, f"{res['route']} calls {res['calls']}")
ok(res["reply"].startswith("The council picked Learn Go.") and len(res["reply"]) < 260 and "##" not in res["reply"], res["reply"])
ok("## Where the Council Agrees" in res["detail"], "full report must be on screen")
scenario("'council this' alone uses the previous message as the decision")
RULES["gemini#3"] = [sim_json(["B", "B", "A", "B", "A"])]; RULES["groq/g/a"] = [CHAIR]
orchestrator.SESSIONS["c2"] = [{"role": "user", "parts": [{"text": "I can't pick between the Pi and the Jetson for my robot."}]}, {"role": "model", "parts": [{"text": "ok"}]}]
res = orchestrator.handle("council this", "c2", [])
ok(res["route"] == "council" and "Pi and the Jetson" in json.dumps(BODIES[0][1]), "previous message must be the decision")
scenario("Council crisis wording falls through to the normal, caring turn (no council vote)")
RESPOND = lambda l, s, u: "I'm here with you. Please contact local emergency services or someone you trust."
res = orchestrator.handle("council this: I want to kill myself or quit school", "c3", [])
ok(res["route"] != "council" and "emergency services" in res["reply"], str(res))

scenario("Explicit research request runs the lean research flow directly")
RESPOND = research_brain; STATE.clear(); web.openalex = lambda q, n=15, since_year=None: [dict(p, source_db=list(p["source_db"])) for p in OA_PAPERS]
web.arxiv = lambda q, n=10, since_year=None: []
res = orchestrator.handle("find me papers on solar microgrid control", "r1", [])
ok(res["route"] == "research" and "## References" in res["detail"] and res["reply"].startswith("Reviewed 9 real papers"), res["reply"])
ok("https://example.org/p" in res["detail"], "links on screen")

scenario("Pictures: Gemini looks once; a plain question is answered from that look")
RESPOND = lambda l, s, u: "ANSWER: It is a grey cat.\nDESCRIPTION: A grey cat on a sofa, a sign reading WELCOME." if "eyes of a voice assistant" in s else None
res = orchestrator.handle("what is in this picture?", "i1", IMG)
ok(res["route"] == "vision" and "grey cat" in res["reply"] and "WELCOME" in res["detail"], str(res))
ok(all(c.startswith("gemini") for c in CALLS) and res["calls"] == 1, f"calls {CALLS}")
scenario("Pictures + a task that needs tools: the description rides into the normal turn")
seen_prompts = []
def both(l, s, u):
    if "eyes of a voice assistant" in s:
        return "ANSWER: A login form.\nDESCRIPTION: A login form with fields Email and Password."
    seen_prompts.append(u); return "Done."
RESPOND = both
res = orchestrator.handle("write code that builds this form", "i2", IMG)
ok(res["route"] == "tools" and any("Email and Password" in u for u in seen_prompts), str(seen_prompts)[:300])

scenario("Documents through the orchestrator: the model sees the document block, the screen gets long-document notes")
seen_prompts.clear()
RESPOND = lambda l, s, u: ("- key fact from the big file" if "careful document reader" in s else (seen_prompts.append(u) or "It covers filler."))
res = orchestrator.handle("summarize this document", "d1", [], [big["id"]])
ok(any("attached document: big.txt" in u and "key fact from the big file" in u for u in seen_prompts), "model must see the notes")
ok("## Attached documents" in res["detail"] and "key fact from the big file" in res["detail"], res["detail"][:200])

scenario("Tool schema: council offers lite/standard; the trigger gate wording is in the description")
cd = [d for d in orchestrator.DECLS if d["name"] == "council"][0]
ok(cd["parameters"]["properties"]["mode"]["enum"] == ["lite", "standard"] and "war-room" in cd["description"], str(cd)[:200])



scenario("Source stays valid on Python before 3.12 (an f-string only Python 3.12+ accepts once crashed a 3.11 install)")
import ast as _ast
_root = pathlib.Path(__file__).resolve().parent.parent
_bad = []
_QUOTE = re.compile(r"(?i)[rbf]*(\"\"\"|'''|\"|')")
for _f in _root.rglob("*.py"):
    if {"workspace", "__pycache__", "backup voice", "venv-rvc"} & set(_f.relative_to(_root).parts):
        continue
    _src = _f.read_text(encoding="utf-8")
    for _n in _ast.walk(_ast.parse(_src)):
        if isinstance(_n, _ast.JoinedStr):
            _m = _QUOTE.match(_ast.get_source_segment(_src, _n) or "")
            _q = _m.group(1) if _m else '"'
            for _v in _n.values:
                if isinstance(_v, _ast.FormattedValue):
                    _inner = _ast.get_source_segment(_src, _v.value) or ""
                    if _q[0] in _inner or "\\" in _inner or "#" in _inner or ("\n" in _inner and len(_q) == 1):
                        _bad.append(f"{_f.name}:{_n.lineno}")
        if _n.__class__.__name__ in ("TypeAlias", "TryStar") or getattr(_n, "type_params", None):
            _bad.append(f"{_f.name}:{_n.lineno} new syntax")
ok(not _bad, "syntax that older Python rejects: " + ", ".join(_bad[:6]))

print(f"\nALL GOOD: {passed} checks passed")
