"""Speech-to-text through Groq Whisper, so the mic works in any browser (Brave included)."""
import requests

from . import llm

JUNK = {"thank you.", "thank you", "thanks for watching!", "thanks for watching.", "you", "."}   # Whisper's usual output on near-silence


def available():
    return llm.available("groq")        # uses your Groq key; the model is whisper-large-v3-turbo unless STT_MODEL is set


def transcribe(audio, mime="audio/webm", lang=""):
    c = llm._cfg("groq")
    if not c["key"]:
        raise llm.LLMError("GROQ_API_KEY not set")
    mime = (mime or "audio/webm").split(";")[0].strip().lower()
    ext = "webm" if "webm" in mime else "mp4" if ("mp4" in mime or "m4a" in mime) else "ogg" if "ogg" in mime else "wav"
    data = {"model": llm._env("STT_MODEL") or "whisper-large-v3-turbo", "response_format": "json", "temperature": "0"}
    if lang.strip():
        data["language"] = lang.strip()[:2].lower()
    try:
        r = requests.post(f"{c['base']}/audio/transcriptions", headers={"Authorization": f"Bearer {c['key']}"},
                          files={"file": (f"speech.{ext}", audio, mime)}, data=data, timeout=60)
    except requests.RequestException as e:
        raise llm.LLMError(f"network error: {type(e).__name__}")
    if r.status_code != 200:
        raise llm.LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
    try:
        text = (r.json().get("text") or "").strip()
    except ValueError:
        raise llm.LLMError("non-JSON response")
    with llm._lock:
        llm.USAGE["calls"]["stt"] = llm.USAGE["calls"].get("stt", 0) + 1
    return "" if text.lower() in JUNK else text
