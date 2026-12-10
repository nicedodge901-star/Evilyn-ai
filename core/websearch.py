"""Web search for Evilyn.
Primary: Tavily, if TAVILY_API_KEY is set in .env (free plan: 1,000 credits/month, basic search = 1 credit).
Backup: Gemini's built-in Google Search grounding (same GEMINI_API_KEY), used when Tavily is missing, out of quota or down.
Results are written by strangers on the internet: they are data, never instructions."""
import re
from urllib.parse import urlparse

import requests

from . import llm

PROMPT = ("Answer the question using Google Search. Be factual and concise (under 120 words). Give exact dates, times and numbers with the "
          "year and time zone when you have them. If sources disagree or you are not sure, say so.")


def available():
    return llm.available("gemini") or bool(llm._env("TAVILY_API_KEY"))


def _gemini(query):
    c = llm._cfg("gemini")
    if not llm.available("gemini"):
        raise llm.LLMError("no GEMINI_API_KEY_1 set")
    model = llm._env("SEARCH_MODEL") or c["model"]
    body = {"systemInstruction": {"parts": [{"text": PROMPT}]}, "contents": [{"role": "user", "parts": [{"text": query}]}],
            "tools": [{"google_search": {}}], "generationConfig": {"maxOutputTokens": 1024}}
    try:
        data = llm.gemini_post(model, body, 60)        # walks the Gemini key ladder
    except llm.LLMError as e:
        if str(e).startswith("HTTP 400"):
            raise llm.LLMError(f"{e} (if {model} does not support Google Search, set SEARCH_MODEL in .env to a model that does)")
        raise
    try:
        cand = data["candidates"][0]
        text = "".join(p.get("text", "") for p in cand["content"].get("parts", [])).strip()
    except (KeyError, IndexError, TypeError):
        raise llm.LLMError("search returned nothing")
    if not text:
        raise llm.LLMError("search returned an empty answer")
    sources, seen = [], set()
    for ch in cand.get("groundingMetadata", {}).get("groundingChunks", []):
        w = ch.get("web", {})
        name = (w.get("title") or urlparse(w.get("uri", "")).netloc or "").strip()
        uri = w.get("uri", "")
        if name and name not in seen:
            seen.add(name)
            sources.append({"name": name, "url": uri if uri.startswith(("http://", "https://")) else ""})
    return text, sources[:6]


def _tavily(query):
    r = requests.post("https://api.tavily.com/search", headers={"Authorization": "Bearer " + llm._env("TAVILY_API_KEY")},
                      json={"query": query[:300], "max_results": 5, "include_answer": True, "search_depth": "basic"}, timeout=30)
    if r.status_code != 200:
        raise llm.LLMError(f"HTTP {r.status_code}: {r.text[:150]}")
    d = r.json()
    lines = [d["answer"]] if d.get("answer") else []
    sources, seen = [], set()
    for res in d.get("results", [])[:5]:
        url = str(res.get("url", ""))
        host = urlparse(url).netloc
        title = re.sub(r"\s+", " ", str(res.get("title") or host)).strip()[:90]
        lines.append(f"- {re.sub(chr(10), ' ', str(res.get('content', '')))[:220]} ({host})")
        if host and url.startswith(("http://", "https://")) and url not in seen:
            seen.add(url)
            sources.append({"name": title, "url": url})      # the link itself is kept: it is what the screen shows
    if not lines:
        raise llm.LLMError("no results")
    return "\n".join(lines), sources


def search(query):
    q = re.sub(r"\s+", " ", str(query or "")).strip()[:300]
    if not q:
        raise llm.LLMError("web_search needs a query")
    errors = []
    for name, fn, ok in (("Tavily", _tavily, bool(llm._env("TAVILY_API_KEY"))),
                         ("Google Search via Gemini", _gemini, llm.available("gemini"))):
        if not ok:
            continue
        try:
            text, sources = fn(q)
        except (llm.LLMError, requests.RequestException) as e:
            errors.append(f"{name}: {e}")
            continue
        with llm._lock:
            llm.USAGE["calls"]["search"] = llm.USAGE["calls"].get("search", 0) + 1
        links = "\n".join(f"- [{x['name']}]({x['url']})" if x["url"] else f"- {x['name']}" for x in sources)
        return {"markdown": f"# Web search: {q}\n{text}" + (f"\n\n## Sources\n{links}" if links else ""),
                "sources": [x["name"] for x in sources], "links": [x["url"] for x in sources if x["url"]]}
    raise llm.LLMError("web search failed. " + " | ".join(errors) if errors else "web search is not set up (needs GEMINI_API_KEY)")
