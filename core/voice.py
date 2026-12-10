"""Evilyn's voice.
Default: Groq Orpheus (same GROQ_API_KEY as the Whisper ears). Optional: Gemini TTS (set TTS_PROVIDER=gemini).
Optional post-processing: RVC voice conversion using .pth and .index.

stream_pcm(text) -> iterator of raw 16-bit mono PCM; its .rate says the sample rate (read it after the first piece arrives).
speak_wav(text)  -> one finished WAV (the old single-file path, kept as the browser's fallback)."""
import base64
import concurrent.futures as cf
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from array import array

import requests

from . import llm

RATE = 24000
GROQ_VOICES = ("autumn", "diana", "hannah", "austin", "daniel", "troy")
GROQ_LIMIT = 190            # the API takes 200 characters; keep a little room
_COOL = {"until": 0.0, "why": ""}
_STREAM_OK = None           # Gemini only: None = untried, False = endpoint rejected streaming


# ---------------------------------------------------------------- settings
def provider():
    p = (llm._env("TTS_PROVIDER") or "").lower()
    if p in ("groq", "gemini"):
        return p
    if llm._cfg("groq")["key"]:
        return "groq"
    return "gemini" if (llm.available("gemini") and llm._env("TTS")) else "groq"


def available():
    if provider() == "groq":
        return bool(llm._cfg("groq")["key"])
    return bool(llm.available("gemini") and llm._env("TTS"))


def model_name():
    return (llm._env("GROQ_TTS_MODEL") or "canopylabs/orpheus-v1-english") if provider() == "groq" else llm._env("TTS")


def _clean(text):
    text = re.sub(r"https?://\S+", "link", str(text or ""))
    text = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]", "", text)          # emoji: engines read them out loud or choke
    if provider() == "groq":
        text = re.sub(r"\[[^\]]*\]", "", text)      # Orpheus treats [word] as an acting direction, so stray brackets must not reach it
    return re.sub(r"\s+", " ", re.sub(r"[*_#`>|]", "", text)).strip()


def _clip(text, limit):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end > limit * 0.5 else cut.rsplit(" ", 1)[0]


def _max_chars():
    try:
        return int(llm._env("TTS_MAX_CHARS"))
    except (TypeError, ValueError):
        return 800 if provider() == "groq" else 1500


def _count():
    with llm._lock:
        llm.USAGE["calls"]["tts"] = llm.USAGE["calls"].get("tts", 0) + 1


def _strip_wav(b):
    if b[:4] == b"RIFF":
        i = b.find(b"data")
        return b[i + 8:] if i > 0 else b[44:]
    return b


def _pcm_to_wav_bytes(pcm, rate):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


# ---------------------------------------------------------------- RVC hook
_rvc_down_until = 0.0   # while now < this, skip remote RVC and use the plain voice
_rvc_watching = False   # True while the background /health watcher is running
_rvc_lock = threading.Lock()


def _setting(name):
    return (os.environ.get(name) or llm._env(name) or "").strip()


def _rvc_url():
    return _setting("RVC_URL").rstrip("/")


def _rvc_enabled():
    if _setting("RVC_ENABLED").lower() in ("0", "false", "no", "off"):
        return False
    if _rvc_url():
        return True
    model_path = _setting("RVC_MODEL_PATH")
    return bool(model_path and os.path.isfile(model_path))


def _resample(pcm, src, dst):
    """Linear resample of 16-bit mono PCM. Only used so chunks in one stream share a rate."""
    if not pcm or src == dst:
        return pcm
    a = array("h")
    a.frombytes(pcm[:len(pcm) - (len(pcm) % 2)])
    if sys.byteorder == "big":
        a.byteswap()
    if len(a) < 2:
        return pcm
    n = max(2, int(len(a) * dst / src))
    step = (len(a) - 1) / (n - 1)
    out = array("h")
    for i in range(n):
        pos = i * step
        j = int(pos)
        k = j + 1 if j + 1 < len(a) else j
        out.append(int(a[j] + (a[k] - a[j]) * (pos - j)))
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def _rvc_health():
    """True if the Colab server answers /health."""
    try:
        r = requests.get(f"{_rvc_url()}/health", timeout=(3, 5),
                         headers={"User-Agent": "Mozilla/5.0", "ngrok-skip-browser-warning": "1"})
        return r.status_code == 200
    except Exception:
        return False


def _rvc_watch():
    """Background: poll /health every 15s while the server is down, then switch RVC back on."""
    global _rvc_down_until, _rvc_watching
    try:
        while True:
            time.sleep(15)
            if _rvc_health():
                _rvc_down_until = 0.0
                print("[voice] Colab RVC is back, using the converted voice again")
                return
            _rvc_down_until = time.time() + 60   # keep skipping RVC; if this thread ever dies, the skip expires by itself
    finally:
        _rvc_watching = False


def _rvc_mark_down(code, err):
    """Called on any remote RVC failure. 401 = password mismatch; anything else = server down."""
    global _rvc_down_until, _rvc_watching
    if code == 401:
        _rvc_down_until = time.time() + 300
        print("[voice] Colab answered 401: RVC_TOKEN does not match the server token. "
              "Fix it with setx, open a NEW cmd window, restart EVILYN. Using the plain voice meanwhile.")
        return
    _rvc_down_until = time.time() + 60
    with _rvc_lock:
        start = not _rvc_watching
        _rvc_watching = True
    if start:
        print(f"[voice] Colab RVC is down ({code or type(err).__name__}). Using the plain voice. "
              "Rerun the server cell in Colab; I will switch back by myself when it answers.")
        threading.Thread(target=_rvc_watch, daemon=True).start()


def _convert_remote(pcm, rate):
    """POST the clip to the Colab RVC server. Raises on any failure."""
    t0 = time.time()
    r = requests.post(
        f"{_rvc_url()}/convert",
        params={"pitch": _setting("RVC_PITCH") or "8",
                "index_rate": _setting("RVC_INDEX_RATE") or "0.65"},
        data=_pcm_to_wav_bytes(pcm, rate),
        headers={
            "Content-Type": "audio/wav",
            "X-Token": _setting("RVC_TOKEN"),
            "User-Agent": "Mozilla/5.0",
            "ngrok-skip-browser-warning": "1",
        },
        timeout=(5, float(_setting("RVC_TIMEOUT") or "20")),   # (connect, read): a dead tunnel fails after 5s
    )
    r.raise_for_status()
    out = _parse_wav(r.content)
    print(f"[voice] RVC ok in {time.time() - t0:.1f}s ({out[1]} Hz)")
    return out


def _convert_local(pcm, rate):
    """Old local path: run RVC_CMD. Raises on any failure."""
    model_path = _setting("RVC_MODEL_PATH")
    index_path = _setting("RVC_INDEX_PATH")
    rvc_cmd = _setting("RVC_CMD")
    if not rvc_cmd:
        return pcm, rate
    with tempfile.TemporaryDirectory() as tmpdir:
        in_wav = os.path.join(tmpdir, "in.wav")
        out_wav = os.path.join(tmpdir, "out.wav")
        with open(in_wav, "wb") as f:
            f.write(_pcm_to_wav_bytes(pcm, rate))
        cmd_str = rvc_cmd.format(
            in_wav=in_wav, out_wav=out_wav, model=model_path, index=index_path,
            pitch=_setting("RVC_PITCH") or "8",
            index_rate=_setting("RVC_INDEX_RATE") or "0.65",
        )
        subprocess.run(cmd_str, shell=True, check=True, timeout=45)
        if os.path.isfile(out_wav):
            with open(out_wav, "rb") as f:
                return _parse_wav(f.read())
    return pcm, rate


def _convert_pcm_with_rvc(pcm, rate):
    """Convert raw 16-bit mono PCM via the Colab server (RVC_URL) or a local runner.
    Any failure returns the original PCM so Evilyn never goes mute."""
    if not pcm or not _rvc_enabled():
        return pcm, rate
    try:
        if _rvc_url():
            if time.time() < _rvc_down_until:
                return pcm, rate  # server is down; the watcher clears this when it returns
            return _convert_remote(pcm, rate)
        return _convert_local(pcm, rate)
    except Exception as e:
        if _rvc_url():
            code = getattr(getattr(e, "response", None), "status_code", None)
            _rvc_mark_down(code, e)
        else:
            print(f"[voice] RVC conversion failed ({type(e).__name__}: {str(e)[:120]}); using base TTS audio")
        return pcm, rate


# ---------------------------------------------------------------- splitting
def _sentences(text):
    return [s.strip() for s in re.findall(r"[^.!?\n]+[.!?]*", text) if s.strip()] or [text]


def _split(text, limit, first_min=40):
    """Pieces no longer than `limit`. The first piece is about one sentence so audio starts quickly; the rest are packed full."""
    parts = []
    for s in _sentences(text):
        while len(s) > limit:                       # a very long sentence: break at a comma, else a space, else hard
            cut = max(s.rfind(", ", 0, limit), s.rfind("; ", 0, limit), s.rfind(" ", 0, limit))
            cut = cut + 1 if cut >= limit * 0.4 else limit
            parts.append(s[:cut].strip())
            s = s[cut:].strip()
        if s:
            parts.append(s)
    chunks, cur = [], ""
    for p in parts:
        if cur and len(cur) + 1 + len(p) > limit:
            chunks.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip()
        if not chunks and len(cur) >= first_min:
            chunks.append(cur)
            cur = ""
    if cur:
        chunks.append(cur)
    return chunks


# ---------------------------------------------------------------- Groq
def _parse_wav(data):
    """Groq answers with a WAV file. Returns (16-bit mono PCM, sample rate)."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise llm.LLMError("TTS did not return audio: " + data[:120].decode("utf-8", "replace"))
    pos, fmt, pcm = 12, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = pos + 8
        if cid == b"fmt ":
            fmt = struct.unpack("<HHIIHH", data[body:body + 16])        # tag, channels, rate, byterate, align, bits
        elif cid == b"data":
            end = body + size if size and body + size <= len(data) else len(data)      # a streamed WAV may carry a bogus size
            pcm = data[body:end]
            break
        pos = body + size + (size & 1)
    if not fmt or pcm is None:
        raise llm.LLMError("TTS returned a WAV I could not read")
    _tag, channels, rate, _br, _al, bits = fmt
    if bits != 16:
        raise llm.LLMError(f"unsupported audio ({bits}-bit)")
    pcm = pcm[:len(pcm) - (len(pcm) % (2 * channels))]
    if channels == 2:                                # unlikely, but a stereo file would play at half speed
        a = array("h")
        a.frombytes(pcm)
        if sys.byteorder == "big":
            a.byteswap()
        m = array("h", ((a[i] + a[i + 1]) // 2 for i in range(0, len(a) - 1, 2)))
        if sys.byteorder == "big":
            m.byteswap()
        pcm = m.tobytes()
    return pcm, rate


def _groq_unary(text):
    c = llm._cfg("groq")
    voice = (llm._env("GROQ_TTS_VOICE") or "hannah").lower()
    body = {"model": model_name(), "input": text, "voice": voice if voice in GROQ_VOICES else "hannah", "response_format": "wav"}
    last = None
    for attempt in (0, 1):
        try:
            r = requests.post(f"{c['base']}/audio/speech", headers={"Authorization": f"Bearer {c['key']}"}, json=body, timeout=(5, 30))
        except requests.RequestException as e:
            last = llm.LLMError(f"network error: {type(e).__name__}")
            time.sleep(0.5)
            continue
        if r.status_code == 200:
            return _parse_wav(r.content)
        last = llm.LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
        if attempt == 0 and r.status_code in (429, 500, 502, 503):
            try:
                wait = min(float(r.headers.get("retry-after", 1)), 4.0)
            except ValueError:
                wait = 1.0
            time.sleep(wait)
            continue
        break
    raise last


def _cool(err):
    s = str(err)
    daily = s.startswith("HTTP 429") and re.search(r"per day|\((?:RPD|TPD)\)", s, re.I)   # a daily cap will not clear in 30s
    secs = 600 if s.startswith(("HTTP 401", "HTTP 402", "HTTP 403", "HTTP 404")) or daily else 30 if s.startswith("HTTP 429") else 0
    if secs:
        _COOL.update(until=time.time() + secs, why=s[:100])


def _groq_piece(text):
    """One TTS chunk, then RVC. Runs in a worker thread so the next chunk converts while this one plays."""
    pcm, rate = _groq_unary(text)
    return _convert_pcm_with_rvc(pcm, rate)


def _groq_run(text, stream):
    if time.time() < _COOL["until"]:
        raise llm.LLMError(f"voice is cooling down: {_COOL['why']}")
    prefix = (llm._env("GROQ_TTS_DIRECTION") or "").strip()                  # optional, e.g. GROQ_TTS_DIRECTION=[warm]
    pre = prefix + " " if prefix else ""
    chunks = [pre + c for c in _split(text, GROQ_LIMIT - len(pre))]
    ex = cf.ThreadPoolExecutor(max_workers=2)         # next piece is being made while the current one plays, without hammering the rate limit
    got = False
    target = None                                     # sample rate of the first piece; every later piece is matched to it
    try:
        futs = [ex.submit(_groq_piece, c) for c in chunks]
        for f in futs:
            pcm, rate = f.result()
            if not pcm:
                continue
            if target is None:
                target = rate
                stream.rate = rate
            elif rate != target:
                pcm = _resample(pcm, rate, target)
            got = True
            yield pcm
    except llm.LLMError as e:
        if not got:
            _cool(e)
        raise
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    if not got:
        raise llm.LLMError("empty TTS response")
    _count()


# ---------------------------------------------------------------- Edge TTS (backup base voice)
# Used ONLY when Groq's TTS fails before any audio plays (429 etc.). The audio still goes through RVC,
# so she keeps Evil's voice. Needs:  pip install edge-tts miniaudio   (free, no key)
def _edge_ok():
    import importlib.util
    return bool(importlib.util.find_spec("edge_tts") and importlib.util.find_spec("miniaudio"))


def _edge_pcm(text):
    """One text piece -> (16-bit mono PCM, rate) from Microsoft Edge's free TTS."""
    import asyncio
    import edge_tts
    import miniaudio

    voice = _setting("EDGE_TTS_VOICE") or "en-US-AriaNeural"

    async def _go():
        mp3 = b""
        async for part in edge_tts.Communicate(text, voice).stream():
            if part.get("type") == "audio":
                mp3 += part["data"]
        return mp3

    mp3 = asyncio.run(_go())
    if not mp3:
        raise llm.LLMError("Edge TTS returned no audio")
    dec = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=RATE)
    return dec.samples.tobytes(), RATE


def _edge_piece(text):
    pcm, rate = _edge_pcm(text)
    return _convert_pcm_with_rvc(pcm, rate)


def _edge_run(text, stream):
    ex = cf.ThreadPoolExecutor(max_workers=2)
    got, target = False, None
    try:
        futs = [ex.submit(_edge_piece, c) for c in _split(text, 260)]
        for f in futs:
            pcm, rate = f.result()
            if not pcm:
                continue
            if target is None:
                target = rate
                stream.rate = rate
            elif rate != target:
                pcm = _resample(pcm, rate, target)
            got = True
            yield pcm
    except llm.LLMError:
        raise
    except Exception as e:
        raise llm.LLMError(f"Edge TTS failed: {type(e).__name__}: {str(e)[:120]}")
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    if not got:
        raise llm.LLMError("empty TTS response")
    _count()


def _groq_with_backup(text, stream):
    """Groq first. If it fails before any audio was produced, try Edge TTS (if installed)."""
    got = False
    try:
        for pcm in _groq_run(text, stream):
            got = True
            yield pcm
        return
    except llm.LLMError as e:
        if got or not _edge_ok():
            raise
        print(f"[voice] Groq TTS failed ({str(e)[:100]}); using Edge TTS base voice (RVC still applies)", flush=True)
    yield from _edge_run(text, stream)


# ---------------------------------------------------------------- Gemini (optional)
def _gem_setup():
    c, model = llm._cfg("gemini"), llm._env("TTS")
    if not c["key"] or not model:
        raise llm.LLMError("GEMINI_API_KEY_1 or TTS not set")
    return c, model


def _gem_body(text):
    return {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": llm._env("TTS_VOICE") or "Kore"}}}}}


def _gem_unary(text, c, model):
    for attempt in (0, 1):
        try:
            data = llm.gemini_post(model, _gem_body(text), 60)      # walks the Gemini key ladder
            break
        except llm.LLMError as e:
            if attempt == 0 and re.match(r"HTTP (429|500|503)|network error", str(e)):
                time.sleep(1.0)
                continue
            raise
    try:
        part = data["candidates"][0]["content"]["parts"][0]["inlineData"]
        pcm = _strip_wav(base64.b64decode(part["data"]))
    except (KeyError, IndexError, TypeError, ValueError):
        raise llm.LLMError("empty TTS response")
    m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
    return pcm, (int(m.group(1)) if m else RATE)


def _gem_sse(text, c, model):
    key = llm.gemini_pick()          # best live key on the ladder right now
    try:
        r = requests.post(f"{c['base']}/models/{model}:streamGenerateContent?alt=sse", headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                          json=_gem_body(text), stream=True, timeout=(10, 60))
    except requests.RequestException as e:
        raise llm.LLMError(f"network error: {type(e).__name__}")
    if r.status_code != 200:
        msg = r.text[:200]
        r.close()
        err = llm.LLMError(f"HTTP {r.status_code}: {msg}", status=r.status_code)
        llm.gemini_report(key, err)      # a dry key moves the ladder to the next one for the following call
        raise err
    carry, first, got = b"", True, False
    try:
        for line in r.iter_lines():
            if not line.startswith(b"data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == b"[DONE]":
                continue
            try:
                d = json.loads(payload)
            except ValueError:
                continue
            for p in (((d.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []):
                b64 = (p.get("inlineData") or {}).get("data")
                if not b64:
                    continue
                raw = base64.b64decode(b64)
                if first:
                    raw, first = _strip_wav(raw), False
                raw = carry + raw
                n = len(raw) - (len(raw) % 2)
                carry = raw[n:]
                if n:
                    got = True
                    yield raw[:n]
    except requests.RequestException as e:
        raise llm.LLMError(f"network error: {type(e).__name__}")
    finally:
        r.close()
    if not got:
        raise llm.LLMError("empty TTS stream")


def _gemini_run(text, stream):
    global _STREAM_OK
    c, model = _gem_setup()
    stream.rate = RATE
    if _STREAM_OK is not False:
        got = False
        try:
            for pcm in _gem_sse(text, c, model):
                got = True
                yield pcm
            _count()
            return
        except llm.LLMError as e:
            if got:
                raise
            if re.match(r"HTTP (400|404|405|501)", str(e)):
                _STREAM_OK = False
            print(f"[voice] Gemini streaming unavailable ({str(e)[:120]}); using sentence chunks")
    ex = cf.ThreadPoolExecutor(max_workers=2)
    try:
        for f in [ex.submit(_gem_unary, t, c, model) for t in _split(text, 260)]:
            pcm, _rate = f.result()
            n = len(pcm) - (len(pcm) % 2)
            if n:
                yield pcm[:n]
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    _count()


# ---------------------------------------------------------------- public API
class PCMStream:
    """Iterator of PCM byte strings. `rate` is valid once the first piece has been returned."""

    def __init__(self, text):
        self.rate = RATE
        text = _clip(_clean(text), _max_chars())
        if not text:
            raise llm.LLMError("nothing to say")
        self._it = _groq_with_backup(text, self) if provider() == "groq" else _gemini_run(text, self)

    def __iter__(self):
        return self

    def __next__(self):
        return next(self._it)

    def close(self):
        self._it.close()


def stream_pcm(text):
    print("[voice] text in:", repr(text), flush=True)
    return PCMStream(text)


def speak_wav(text):
    s = PCMStream(text)
    pcm = b"".join(s)
    if not pcm:
        raise llm.LLMError("empty TTS response")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(s.rate)
        w.writeframes(pcm)
    return buf.getvalue()
