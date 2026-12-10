"""Council diagnostic (EVILYN-6). Changes nothing: it runs ONE council and prints every real model call (which slot,
how long, how many characters) and every error, so a failure is visible instead of silent.

Run from the project root (needs your .env keys; uses real quota, a few calls):
    python tests/council_test.py              the lean council (lite, 2 calls)
    python tests/council_test.py standard     the full multi-agent council (about 15 calls)
If something fails, copy the whole printout when you ask for help.
"""
import sys
import threading
import time

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so 'core' imports work from tests/
from core import llm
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


llm.chat_slot = traced   # chat_chain looks this name up on every attempt, so every model call is traced

MODE = "standard" if "standard" in sys.argv[1:] else "lite"
QUESTION = "Should I learn Python or JavaScript first as a computer engineering student?"
print("Providers ready:", {k: v for k, v in llm.configured().items()})
print(f"Mode: {MODE} | call cap per request: {llm.Ctx().limit}\n", flush=True)
ctx = llm.Ctx()
try:
    out = P.council(QUESTION, ctx, MODE, "")
    print("\nOUTCOME:", out.get("outcome"), "| chair:", out.get("chair"))
    print("SPOKEN:", out.get("digest"))
    print("--- report preview ---\n" + (out.get("markdown") or "")[:900])
except Exception as e:
    print(f"\nCOUNCIL FAILED: {type(e).__name__}: {str(e)[:400]}")
print(f"\nCalls charged to the cap: {ctx.used} of {ctx.limit}")
print(f"Model calls that worked: {STATS['ok']} | failed: {STATS['fail']} | total time: {time.time() - T0:.1f}s")
