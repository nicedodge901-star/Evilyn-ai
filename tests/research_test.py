"""Research diagnostic (EVILYN-6). Changes nothing: runs ONE research request and prints the database failures (for
example OpenAlex refusing because OPENALEX_API_KEY is empty), every real model call, and the finished report.

Run from the project root (needs your .env keys; uses real quota and the OpenAlex / arXiv / Crossref web APIs):
    python tests/research_test.py "solar microgrid battery control"
"""
import sys
import threading
import time

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from core import llm, web
from core import pipelines as P

T0, STATS, _lock, _orig = time.time(), {"ok": 0, "fail": 0}, threading.Lock(), llm.chat_slot


def traced(slot, system, user, json_mode=False, max_tokens=8192, timeout=120, images=None):
    t = time.time()
    try:
        out = _orig(slot, system, user, json_mode, max_tokens, timeout, images)
        with _lock:
            STATS["ok"] += 1
            print(f"[{t - T0:6.1f}s] {slot.label:34} OK    {time.time() - t:5.1f}s  ({len(out)} chars)", flush=True)
        return out
    except Exception as e:
        with _lock:
            STATS["fail"] += 1
            print(f"[{t - T0:6.1f}s] {slot.label:34} FAIL  {time.time() - t:5.1f}s  {str(e)[:200]}", flush=True)
        raise


llm.chat_slot = traced
_search = web.search_papers


def traced_search(queries, since_year=None, arxiv_max=3):
    t = time.time()
    cands, fails = _search(queries, since_year=since_year, arxiv_max=arxiv_max)
    print(f"[{t - T0:6.1f}s] paper search: {len(cands)} candidates in {time.time() - t:.1f}s | queries: {queries} | since {since_year}")
    for f in fails:
        print("          DATABASE PROBLEM:", f)
    return cands, fails


web.search_papers = traced_search
TOPIC = " ".join(sys.argv[1:]) or "solar microgrid battery control"
print("Providers ready:", {k: v for k, v in llm.configured().items()})
print("Topic:", TOPIC, "\n", flush=True)
ctx = llm.Ctx()
try:
    out = P.research(TOPIC, ctx)
    print("\nSPOKEN:", out.get("digest"))
    print("--- report ---\n" + out.get("markdown", ""))
except Exception as e:
    print(f"\nRESEARCH FAILED: {type(e).__name__}: {str(e)[:400]}")
print(f"\nCalls charged to the cap: {ctx.used} of {ctx.limit}")
print(f"Model calls that worked: {STATS['ok']} | failed: {STATS['fail']} | total time: {time.time() - T0:.1f}s")
