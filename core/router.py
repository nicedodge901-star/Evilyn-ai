"""
Evilyn router: Groq orchestrates, Gemini does search / Google services / code.
If Gemini is out of quota, it is skipped for a cooldown period and fallbacks take over.

pip install openai google-genai pyyaml requests python-dotenv
"""
import json
import os
import re
import time
from .llm import ROOT 
import requests
import yaml
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

with open(ROOT / "config.yaml", "r", encoding="utf-8") as f:
    CFG = yaml.safe_load(f) or {}

NV = CFG.get("nvidia", {})
nvidia = OpenAI(api_key=os.getenv("NVIDIA_API_KEY"),
                base_url=NV.get("base_url", "https://integrate.api.nvidia.com/v1"))

# ---------- clients ----------
groq = OpenAI(api_key=os.getenv("GROQ_API_KEY"), base_url="https://api.groq.com/openai/v1")
nvidia = OpenAI(api_key=os.getenv("NVIDIA_API_KEY"), base_url=CFG["nvidia"]["base_url"])

try:
    from google import genai
    from google.genai import types as gtypes
    gemini = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
except Exception:  # Gemini is optional; the rest keeps working without it
    gemini = None
    gtypes = None

# ---------- quota cooldown ----------
_gemini_blocked_until = 0.0


def gemini_available() -> bool:
    return gemini is not None and time.time() >= _gemini_blocked_until


def _is_quota_error(err: Exception) -> bool:
    text = str(err).lower()
    return any(k in text for k in ("429", "quota", "resource_exhausted", "rate limit"))


def _block_gemini():
    global _gemini_blocked_until
    _gemini_blocked_until = time.time() + CFG["quota"]["cooldown_minutes"] * 60


# ---------- basic calls ----------
def chat(client: OpenAI, model: str, messages: list, stream: bool = False, **kw):
    return client.chat.completions.create(model=model, messages=messages, stream=stream, **kw)


def groq_text(prompt: str, system: str = "", model: str | None = None) -> str:
    model = model or CFG["orchestrator"]["model"]
    msgs = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": prompt}
    ]
    return chat(groq, model, msgs).choices[0].message.content


def gemini_text(prompt: str, model: str, search: bool = False) -> str:
    cfg = None
    if search:
        cfg = gtypes.GenerateContentConfig(tools=[gtypes.Tool(google_search=gtypes.GoogleSearch())])
    resp = gemini.models.generate_content(model=model, contents=prompt, config=cfg)
    return resp.text


# ---------- routing ----------
TRIVIAL = re.compile(r"^(hi|hello|hey|thanks|thank you|ok|okay|bye)\b", re.I)
GOOGLE_WORDS = ("gmail", "email", "inbox", "drive", "calendar", "youtube", "google doc", "my files")
SEARCH_WORDS = ("latest", "news", "today", "tonight", "current", "price", "score", "weather", "schedule")
CODE_WORDS = ("code", "function", "bug", "script", "python", "error", "debug", "refactor")


def quick_route(msg: str) -> str | None:
    """Free, instant rules. Returns a route or None when unsure."""
    m = msg.lower()
    if TRIVIAL.match(msg.strip()) and len(m) < 40:
        return "chat"
    if any(w in m for w in GOOGLE_WORDS):
        return "google_services"
    if any(w in m for w in CODE_WORDS):
        return "code"
    if any(w in m for w in SEARCH_WORDS):
        return "search"
    return None


ROUTER_PROMPT = (
    "Classify the user's message into exactly one route: "
    '"chat" (general knowledge, advice, small talk, no fresh or personal data needed), '
    '"search" (needs current web info), '
    '"google_services" (the user\'s Gmail, Drive, Calendar, YouTube), '
    '"code" (writing or fixing code). '
    'Reply with JSON only: {"route": "..."}'
)


def route(msg: str) -> str:
    r = quick_route(msg)
    if r:
        return r
    try:
        out = groq_text(msg, system=ROUTER_PROMPT, model=CFG["orchestrator"]["fast_chat_model"])
        data = json.loads(re.search(r"\{.*\}", out, re.S).group(0))
        if data.get("route") in ("chat", "search", "google_services", "code"):
            return data["route"]
    except Exception:
        pass
    return "chat"  # safest and fastest default


# ---------- workers ----------
def tavily_search(query: str, n: int = 5) -> str:
    r = requests.post(
        "https://api.tavily.com/search",
        headers={"Authorization": f"Bearer {os.getenv('TAVILY_API_KEY')}"},
        json={"query": query, "max_results": n},
        timeout=20,
    )
    r.raise_for_status()
    results = r.json().get("results", [])
    return "\n\n".join(f"{x['title']}\n{x['url']}\n{x['content']}" for x in results)


def do_search(msg: str) -> str:
    w = CFG["workers"]["search"]
    if gemini_available():
        try:
            return gemini_text(msg, w["primary"]["model"], search=True)
        except Exception as e:
            if _is_quota_error(e):
                _block_gemini()
            else:
                raise
    # Fallback: your code searches, Groq writes the answer. Works with zero Gemini quota.
    results = tavily_search(msg)
    return groq_text(
        f"Question: {msg}\n\nSearch results:\n{results}\n\n"
        "Answer briefly using only these results. Mention times in the user's local timezone.",
        system="You are Evilyn, a concise personal assistant.",
    )


def do_code(msg: str) -> str:
    w = CFG["workers"]["code"]
    if gemini_available():
        try:
            return gemini_text(msg, w["primary"]["model"])
        except Exception as e:
            if _is_quota_error(e):
                _block_gemini()
            else:
                raise
    fb = w["fallback"]
    return groq_text(msg, model=fb["model"])


def do_google_services(msg: str) -> str:
    if not gemini_available():
        return ("Gemini is out of quota right now, so I can't reach your Google services. "
                "I'll be back once it resets.")
    # TODO: plug in your existing Gmail/Drive/Calendar tool code here and pass
    # only the tools this message needs (not all of them).
    model = CFG["workers"]["google_services"]["primary"]["model"]
    try:
        return gemini_text(msg, model)
    except Exception as e:
        if _is_quota_error(e):
            _block_gemini()
            return "Gemini just hit its quota, so Google services are paused for a while."
        raise


# ---------- main entry ----------
def answer(msg: str) -> str:
    r = route(msg)
    if r == "search":
        return do_search(msg)
    if r == "code":
        return do_code(msg)
    if r == "google_services":
        return do_google_services(msg)
    return groq_text(msg, system="You are Evilyn, a concise personal assistant.",
                     model=CFG["orchestrator"]["fast_chat_model"])


# ---------- sentence streaming (for fast TTS) ----------
def stream_sentences(msg: str, system: str = "You are Evilyn, a concise personal assistant."):
    """Yield one sentence at a time from Groq so TTS can start on the first one."""
    stream = chat(groq, CFG["orchestrator"]["fast_chat_model"],
                  [{"role": "system", "content": system}, {"role": "user", "content": msg}],
                  stream=True)
    buf = ""
    for chunk in stream:
        buf += chunk.choices[0].delta.content or ""
        while True:
            m = re.search(r"[.!?]\s", buf)
            if not m:
                break
            yield buf[: m.end()].strip()
            buf = buf[m.end():]
    if buf.strip():
        yield buf.strip()


if __name__ == "__main__":
    for q in ("hey", "who won the f1 race today", "write a python function to reverse a list"):
        print(q, "->", route(q))
