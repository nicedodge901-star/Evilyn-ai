"""Model providers and the failover router.

Everything that talks to a text model goes through here. The unit of routing is a SLOT:
  * gemini     -> one slot per key (GEMINI_API_KEY_1, _2, _3 ...): a ladder, lowest number first
  * groq       -> one slot per model in GROQ_MODELS (GROQ_MODEL first)
  * cloudflare -> one slot per model in CLOUDFLARE_MODELS (CLOUDFLARE_MODEL first)
  * nvidia, zai-> one slot each
A call walks the slots of its chain, then a global safety net (config.yaml `failover:`) so any model that is
still alive can take the work. A slot that hits a limit is put on a cooldown and skipped for free, so later
calls do not waste a round trip on a dead model.
A chain token may pin one Gemini key: `gemini:3` means ONLY key 3 (plain `gemini` is the whole ladder 1, 2, 3).
Images only ever go to Gemini slots (the other providers are text-only here).
"""
import datetime as dt
import os
import pathlib
import re
import threading
import time
from collections import namedtuple

import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _parse_value(raw):
    """Value of a .env line: honours quotes and drops trailing ' # comments'."""
    raw = raw.strip()
    if raw[:1] in ("'", '"'):
        end = raw.find(raw[0], 1)
        return raw[1:end] if end != -1 else raw[1:]
    return re.split(r"(?:^|\s)#", raw, maxsplit=1)[0].strip()


def _load_env():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), _parse_value(v))


_load_env()
_lock = threading.Lock()
USAGE = {"day": str(dt.date.today()), "calls": {}, "slots": {}}


class LLMError(Exception):
    """str(e) keeps the old 'HTTP 429: ...' shape; the extra fields let the router decide what to do."""

    def __init__(self, msg, status=None, retry_after=None, transient=False):
        super().__init__(msg)
        self.status = status
        self.retry_after = retry_after
        self.transient = transient


class BudgetExceeded(Exception):
    pass


class Ctx:
    """One user request: hard cap on model calls plus a trace of what ran."""

    def __init__(self):
        self.limit = int(os.environ.get("MAX_CALLS_PER_REQUEST", "40"))
        self.used = 0
        self.log = []

    def spend(self):
        with _lock:
            if self.used >= self.limit:
                raise BudgetExceeded(f"call budget of {self.limit} reached")
            self.used += 1


# ------------------------------------------------------------------ providers and settings
# OpenAI-compatible providers. Key names accept the old .env spellings too.
OPENAI_COMPAT = {
    "nvidia": dict(keys=("NVIDIA_API_KEY",), model="NVIDIA_MODEL", base="NVIDIA_BASE",
                   default_model="moonshotai/kimi-k3.1-pro", default_base="https://integrate.api.nvidia.com/v1"),
    "groq": dict(keys=("GROQ_API_KEY", "GROQ"), model="GROQ_MODEL", base="GROQ_BASE",
                 default_model="", default_base="https://api.groq.com/openai/v1"),
    "zai": dict(keys=("ZAI_API_KEY", "Z-AI", "Z_AI"), model="ZAI_MODEL", base="ZAI_BASE",
                default_model="", default_base="https://api.z.ai/api/paas/v4"),
    "cloudflare": dict(keys=("CLOUDFLARE_API_KEY", "CLOUDFLARE_API_TOKEN"), model="CLOUDFLARE_MODEL", base="CLOUDFLARE_BASE",
                       default_model="", default_base=""),      # real base is built from the account id (see _cf_base)
}
PROVIDERS = ("gemini",) + tuple(OPENAI_COMPAT)
POOLS = {"groq": "GROQ_MODELS", "cloudflare": "CLOUDFLARE_MODELS"}     # comma separated, strongest first
DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


def _env(*names):
    for n in names:
        v = os.environ.get(n, "").strip()
        if v:
            return v
    return ""


def _cf_base():
    acct, b = _env("CLOUDFLARE_ACCOUNT_ID"), _env("CLOUDFLARE_BASE").rstrip("/")
    if b and "/accounts/" in b:
        return b
    if not acct:
        return ""
    return f"{b or 'https://api.cloudflare.com/client/v4'}/accounts/{acct}/ai/v1"


def gemini_keys():
    """[(suffix, key)] for GEMINI_API_KEY_1, _2, _3 ... in ladder order. The old single GEMINI_API_KEY still works."""
    found = []
    for name, val in os.environ.items():
        m = re.fullmatch(r"GEMINI_API_KEY(?:_(\d+))?", name)
        if m and val.strip():
            found.append((int(m.group(1)) if m.group(1) else 0, m.group(1) or "main", val.strip()))
    out, seen = [], set()
    for _, suffix, key in sorted(found):
        if key not in seen:
            seen.add(key)
            out.append((suffix, key))
    return out


def _models(provider):
    """Model ids for a provider, in preference order."""
    if provider == "gemini":
        return [_env("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL]
    c = OPENAI_COMPAT[provider]
    pool = [m.strip() for m in _env(POOLS[provider]).split(",") if m.strip()] if provider in POOLS else []
    single = _env(c["model"]) or c["default_model"]
    if single and single not in pool:
        pool.insert(0, single)
    return pool


Slot = namedtuple("Slot", "provider model key base label")


def slots_for(provider):
    """Usable slots for one provider (has key, model and, for Cloudflare, an account id)."""
    if provider == "gemini":
        base, model = _env("GEMINI_BASE") or GEMINI_BASE, _models("gemini")[0]
        return [Slot("gemini", model, k, base, f"gemini#{sfx}") for sfx, k in gemini_keys()]
    if provider not in OPENAI_COMPAT:
        return []
    c = OPENAI_COMPAT[provider]
    key = _env(*c["keys"])
    base = _cf_base() if provider == "cloudflare" else (_env(c["base"]) or c["default_base"])
    if not key or not base:
        return []
    return [Slot(provider, m, key, base, f"{provider}/{m}") for m in _models(provider)]


def _cfg(name):
    """Single-provider view kept for older callers (voice, websearch, tests). Gemini returns the best live ladder key."""
    if name == "gemini":
        sl = slots_for("gemini")
        live = [s for s in sl if not is_cooling(s)]
        pick = (live or sl or [None])[0]
        return dict(key=pick.key if pick else "", model=_models("gemini")[0], base=_env("GEMINI_BASE") or GEMINI_BASE)
    if name in OPENAI_COMPAT:
        c = OPENAI_COMPAT[name]
        ms = _models(name)
        base = _cf_base() if name == "cloudflare" else (_env(c["base"]) or c["default_base"])
        return dict(key=_env(*c["keys"]), model=ms[0] if ms else "", base=base)
    raise LLMError(f"unknown provider {name}")


def available(name):
    """True when the provider has at least one usable slot, so it is worth spending a call on."""
    try:
        return bool(slots_for(name))
    except LLMError:
        return False


def configured():
    return {n: available(n) for n in PROVIDERS}


# ------------------------------------------------------------------ cooldowns
_COOL = {}              # slot label -> monotonic deadline; "<provider>*" cools the whole provider
SLOT_TIMEOUT = int(_env("EVILYN_SLOT_TIMEOUT") or "45")     # cap per attempt while another slot is still waiting


def _until(slot):
    return max(_COOL.get(slot.label, 0.0), _COOL.get(slot.provider + "*", 0.0))


def is_cooling(slot):
    return _until(slot) > time.monotonic()


def _cool(slot, secs, scope="slot", why=""):
    key = slot.provider + "*" if scope == "provider" else slot.label
    with _lock:
        _COOL[key] = time.monotonic() + secs
    print(f"[llm] cooling {key} for {int(secs)}s ({why[:90]})", flush=True)


def reset_cooldowns():
    with _lock:
        _COOL.clear()


_DAILY = ("per day", "perday", "daily", "tpd", "rpd", "neuron", "allocation", "billing")


def classify(provider, e):
    """(cooldown seconds, scope) for an error. 0 seconds = no cooldown, just move to the next slot."""
    msg, low, st = str(e), str(e).lower(), getattr(e, "status", None)
    if st in (401, 403) or "api key not valid" in low or "api_key_invalid" in low:
        return 3600, "slot"                                   # bad or blocked key: retry in an hour
    if st == 404:
        return 3600, "slot"                                   # unknown model id for this key
    if st == 429 or "resource_exhausted" in low or "rate limit" in low or "quota" in low:
        if any(w in low for w in _DAILY):
            # Cloudflare's free Neurons are one daily pool shared by every model, so the whole provider is dry.
            # Re-probe every 30 min in case the limit message was a burst limit instead.
            return 1800, ("provider" if provider == "cloudflare" else "slot")
        ra = getattr(e, "retry_after", None)
        return min(max(ra or 60, 5), 600), "slot"
    if (st and st >= 500) or "network error" in msg:
        return 20, "slot"
    return 0, "slot"


# ------------------------------------------------------------------ HTTP
def _retry_after(r):
    h = r.headers.get("retry-after")
    if h:
        try:
            return float(h)
        except ValueError:
            pass
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', r.text or "")      # Gemini puts it in the body
    return float(m.group(1)) if m else None


def _post(url, headers, body, timeout):
    try:
        r = requests.post(url, headers=headers, json=body, timeout=timeout)
    except requests.RequestException as e:
        raise LLMError(f"network error: {type(e).__name__}", transient=True)
    if r.status_code != 200:
        raise LLMError(f"HTTP {r.status_code}: {r.text[:200]}", status=r.status_code,
                       retry_after=_retry_after(r) if r.status_code == 429 else None, transient=r.status_code >= 500)
    try:
        return r.json()
    except ValueError:
        raise LLMError("non-JSON response", transient=True)


def gemini_text(data):
    try:
        parts = data["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        raise LLMError("empty Gemini response (blocked or no candidates)")
    return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()


def _count(slot):
    with _lock:
        today = str(dt.date.today())
        if USAGE["day"] != today:
            USAGE.update(day=today, calls={}, slots={})
        USAGE["calls"][slot.provider] = USAGE["calls"].get(slot.provider, 0) + 1
        USAGE["slots"][slot.label] = USAGE["slots"].get(slot.label, 0) + 1


def _gem_url(slot_base, model, method="generateContent"):
    return f"{slot_base}/models/{model}:{method}"


def chat_slot(slot, system, user, json_mode=False, max_tokens=8192, timeout=120, images=None):
    """One attempt on one slot. Raises LLMError. `images` = [{"mime": ..., "data": base64}] and works on Gemini only."""
    if images and slot.provider != "gemini":
        raise LLMError(f"{slot.label} cannot read images here (text-only)")
    if slot.provider == "gemini":
        gen = {"maxOutputTokens": max_tokens}
        if json_mode:
            gen["responseMimeType"] = "application/json"
        parts = [{"inlineData": {"mimeType": i["mime"], "data": i["data"]}} for i in (images or [])] + [{"text": user}]
        data = _post(_gem_url(slot.base, slot.model), {"x-goog-api-key": slot.key, "Content-Type": "application/json"},
                     {"systemInstruction": {"parts": [{"text": system}]},
                      "contents": [{"role": "user", "parts": parts}], "generationConfig": gen}, timeout)
        text = gemini_text(data)
    else:
        data = _post(f"{slot.base}/chat/completions", {"Authorization": f"Bearer {slot.key}"},
                     {"model": slot.model, "max_tokens": max_tokens,
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, timeout)
        text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
    _count(slot)
    if not text:
        raise LLMError("empty completion (reasoning may have used every token)", transient=True)
    return text


# ------------------------------------------------------------------ Gemini ladder for non-chat calls (search, TTS)
def gemini_post(model, body, timeout=60, method="generateContent"):
    """POST to Gemini walking the key ladder: key 1 until it is dry, then key 2, then key 3."""
    sl = slots_for("gemini")
    if not sl:
        raise LLMError("no GEMINI_API_KEY_1 (or GEMINI_API_KEY) set")
    live = [s for s in sl if not is_cooling(s)] or [min(sl, key=_until)]
    last = None
    for s in live:
        try:
            return _post(_gem_url(s.base, model or s.model, method), {"x-goog-api-key": s.key, "Content-Type": "application/json"},
                         body, timeout)
        except LLMError as e:
            last = e
            secs, scope = classify("gemini", e)
            if not secs:
                raise                                          # a 400 is the request's fault, not the key's
            _cool(s, secs, scope, str(e))
    raise last


def gemini_raw(body, timeout=120):
    return gemini_post(None, body, timeout)


def gemini_pick():
    """Current ladder key for streaming callers; report trouble with gemini_report so the ladder advances."""
    return _cfg("gemini")["key"]


def gemini_report(key, e):
    secs, scope = classify("gemini", e)
    for s in slots_for("gemini"):
        if s.key == key and secs:
            _cool(s, secs, scope, str(e))


# ------------------------------------------------------------------ the router
def _failover_cfg():
    try:
        import yaml
        return (yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}).get("failover") or {}
    except Exception:
        return {}


_FAILOVER = _failover_cfg()
# Safety net after a chain's own providers. Cloudflare sits late for agents on purpose: its small free daily pool is for the orchestrator.
DEFAULT_TAIL = {"orchestrator": ["cloudflare", "groq", "zai", "nvidia", "gemini"],
                "agent": ["groq", "nvidia", "zai", "cloudflare", "gemini"]}


def _tail(role):
    return [p for p in (_FAILOVER.get(role) or DEFAULT_TAIL.get(role, DEFAULT_TAIL["agent"])) if p in PROVIDERS]


def _slots_for_token(token):
    """'groq' -> every Groq slot; 'gemini:3' -> only Gemini key 3 (labels are gemini#1, gemini#2, gemini#3, gemini#main)."""
    prov, _, pin = str(token).partition(":")
    if prov not in PROVIDERS:
        return []
    if pin:
        return [s for s in slots_for(prov) if s.label == f"{prov}#{pin}"]
    return slots_for(prov)


def plan(chain, role="agent", tail=True):
    """Every slot a call may try, in order. A slot appears once, at its first mention (so `gemini:3` first keeps key 3 up front)."""
    order = list(dict.fromkeys([*chain, *(_tail(role) if tail else [])]))
    out, seen = [], set()
    for tok in order:
        for s in _slots_for_token(tok):
            if s.label not in seen:
                seen.add(s.label)
                out.append(s)
    return out


def chat_chain(chain, system, user, ctx=None, json_mode=False, label="call", role="agent", max_tokens=8192,
               timeout=120, deadline=None, avoid=None, tail=True, images=None):
    """Try slots until one answers. Returns (text, slot_label, fallback_used).
    A limit (429), bad key or dead model cools that slot and moves on at once, with no sleeping.
    `avoid` skips one slot (used when a model answered but its output was unusable, so a different model retries).
    `deadline` is the total seconds this call may spend across slots.
    `images` ([{"mime", "data"}]) restricts the walk to the Gemini key ladder: no other provider can see pictures here."""
    slots = plan(chain, role, tail)
    if images:
        slots = [s for s in slots if s.provider == "gemini"]
        if not slots:
            raise LLMError("reading images needs a Gemini key (GEMINI_API_KEY_1) in .env")
    if not slots:
        raise LLMError("no provider in [" + ", ".join(chain) + "] has a key and model set in .env")
    live = [s for s in slots if not is_cooling(s)]
    probing = not live
    if probing:                                                # everything is cooling: probe the one that frees up first
        live = [min(slots, key=_until)]
    if avoid and any(s.label != avoid for s in live):
        live = [s for s in live if s.label != avoid]
    t0, last = time.monotonic(), None
    for idx, s in enumerate(live):
        if not probing and is_cooling(s):                      # an earlier failure in THIS call may have cooled it (e.g. a provider-wide daily limit)
            continue
        left = len(live) - idx - 1
        for attempt in (0, 1):
            if deadline is not None and time.monotonic() - t0 >= deadline:
                raise LLMError(f"all providers failed (time budget of {deadline}s used; last: {last})")
            t = timeout if left == 0 else min(timeout, SLOT_TIMEOUT)
            if deadline is not None:
                t = max(3, min(t, deadline - (time.monotonic() - t0)))
            if ctx is not None:
                ctx.spend()
            try:
                text = chat_slot(s, system, user, json_mode, max_tokens, t, images)
            except LLMError as e:
                last = e
                secs, scope = classify(s.provider, e)
                if secs:
                    _cool(s, secs, scope, str(e))
                if e.transient and attempt == 0 and left == 0 and not secs:     # only worth waiting if nobody else can take over
                    time.sleep(0.7)
                    continue
                break
            fb = s.label != slots[0].label
            if ctx is not None:
                ctx.log.append(f"{label}:{s.label}" + (" (fallback)" if fb else ""))
            return text, s.label, fb
    raise LLMError(f"all providers failed ({last})")


def call_ex(chain, system, user, ctx, json_mode=False, label="call", role="agent", avoid=None):
    """Like call() but also says which slot answered."""
    return chat_chain(chain, system, user, ctx, json_mode, label, role, avoid=avoid)


def call(chain, system, user, ctx, json_mode=False, label="call", role="agent"):
    """Agent call with failover. Returns (text, fallback_used)."""
    text, _, fb = chat_chain(chain, system, user, ctx, json_mode, label, role)
    return text, fb


def chat_once(provider, system, user, json_mode=False, max_tokens=8192, timeout=120):
    """One provider only (its own slots in order, no safety net). Kept for tests and simple callers."""
    return chat_chain([provider], system, user, None, json_mode, max_tokens=max_tokens, timeout=timeout, tail=False)[0]


def router_status():
    """For /api/status: every slot, whether it is cooling and for how long."""
    now, out = time.monotonic(), []
    for p in PROVIDERS:
        for s in slots_for(p):
            left = max(0, int(_until(s) - now))
            out.append({"slot": s.label, "model": s.model, "cooling_s": left, "calls_today": USAGE["slots"].get(s.label, 0)})
    return out
