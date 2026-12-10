"""Quick check of every provider: does the key work, and which model ids can it use?"""
import requests

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # project root, so 'core' imports work from tests/
from core import llm

# Every slot on its own: each Gemini key, each Groq model, each Cloudflare model, NVIDIA, Z-AI.
# A FAILED line here (404 = wrong model id, 401/403 = bad key) is a dead rung in the failover ladder.
print("slot-by-slot check (this is the real ladder):")
for prov in llm.PROVIDERS:
    sl = llm.slots_for(prov)
    if not sl:
        print(f"  {prov:11} SKIPPED (needs a key" + ("" if prov == "gemini" else " and a model") + " in .env)")
    for s in sl:
        try:
            print(f"  {s.label:48} OK:", llm.chat_slot(s, "Reply with one word.", "say hi", max_tokens=2048, timeout=40)[:50])
        except Exception as e:
            print(f"  {s.label:48} FAILED:", str(e)[:140])
print("\ncurrent cooldowns / usage:", llm.router_status())

# model ids each OpenAI-compatible key can actually use (copy one into GROQ_MODEL / ZAI_MODEL / NVIDIA_MODEL)
for prov in llm.OPENAI_COMPAT:
    c = llm._cfg(prov)
    if not c["key"]:
        continue
    try:
        r = requests.get(f"{c['base']}/models", headers={"Authorization": f"Bearer {c['key']}"}, timeout=30)
        ids = [m["id"] for m in r.json().get("data", [])] if r.ok else []
        print(f"{prov} /models -> HTTP {r.status_code}", ids[:40])
    except Exception as e:
        print(f"{prov} /models FAILED:", type(e).__name__)
