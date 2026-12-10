"""Evilyn local server: python evilyn.py  ->  http://localhost:8765 (any browser; the mic goes through Groq Whisper)."""
import json
import os
import threading
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core import approvals, docs, google_auth, google_tools, llm, orchestrator, stt, voice, websearch

PORT = int(os.environ.get("EVILYN_PORT", "8765"))
CLASSIC = llm.ROOT / "ui" / "evilyn-system.html"
UI = llm.ROOT / "ui" / "evilyn-workstation.html"
if not UI.exists():
    UI = CLASSIC
OK_HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _tts_stream(self, text):
        """Raw 16-bit 24 kHz mono PCM, written as it is produced. HTTP/1.0 with no Content-Length: the connection closing is the end of the audio."""
        gen = voice.stream_pcm(text)
        try:
            try:
                first = next(gen)       # nothing is sent until real audio exists, so a failure is still a clean HTTP error the page can react to
            except StopIteration:
                return self._send(502, {"error": "empty TTS stream"})
            except llm.LLMError as e:
                return self._send(502, {"error": str(e)})
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("X-Sample-Rate", str(gen.rate))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(first)
            self.wfile.flush()
            for pcm in gen:
                self.wfile.write(pcm)
                self.wfile.flush()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass                        # she was interrupted: the browser stopped listening
        except llm.LLMError as e:
            print(f"[voice] stream ended early: {e}")
        finally:
            gen.close()
            self.close_connection = True

    def _ok(self):       # blocks other websites (DNS rebinding / cross-site posts) from driving your API keys
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in OK_HOSTS or (origin and origin.split("://")[-1] not in OK_HOSTS):
            self._send(403, {"error": "forbidden"})
            return False
        return True

    def do_GET(self):
        if not self._ok():
            return
        if self.path in ("/", "/index.html") or self.path.startswith("/?"):
            self._send(200, UI.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/classic":
            if CLASSIC.exists():
                self._send(200, CLASSIC.read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(404, {"error": "the classic page is not included in this version"})
        elif self.path == "/api/status":
            self._send(200, {"providers": {**llm.configured(), "tts": voice.available(), "stt": stt.available(), "search": websearch.available(), "google": google_auth.signed_in()},
                             "google_services": google_auth.services(),
                             "models": {**{n: llm._cfg(n)["model"] for n in llm.PROVIDERS}, "tts": voice.model_name(),
                                        "stt": llm._env("STT_MODEL") or "whisper-large-v3-turbo"},
                             "usage": llm.USAGE, "router": llm.router_status()})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._ok():
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            if self.path == "/api/stt":       # raw audio from the mic (webm/mp4/ogg), transcribed by Groq Whisper
                if n > 4_000_000:
                    return self._send(413, {"error": "audio too large"})
                try:
                    text = stt.transcribe(self.rfile.read(n), self.headers.get("Content-Type", "audio/webm"),
                                          self.headers.get("X-Lang", ""))
                    return self._send(200, {"text": text})
                except llm.LLMError as e:
                    return self._send(502, {"error": str(e)})
            if self.path == "/api/upload":       # a raw document (PDF, Word, PowerPoint, text); the text is extracted here, on this laptop
                if n > docs.MAX_BYTES:
                    return self._send(413, {"error": "file too big (25 MB max)"})
                data = self.rfile.read(n)
                try:
                    return self._send(200, docs.store(urllib.parse.unquote(self.headers.get("X-Filename", "upload")), data))
                except docs.DocError as e:
                    return self._send(422, {"error": str(e)})
            if n > (10_000_000 if self.path == "/api/chat" else 20000):
                return self._send(413, {"error": "message too large"})
            body = json.loads(self.rfile.read(n) or b"{}")
            if self.path == "/api/reset":
                orchestrator.SESSIONS.pop(str(body.get("session", "default")), None)
                return self._send(200, {"ok": True})
            if self.path == "/api/tts_stream":
                return self._tts_stream(str(body.get("text", "")))
            if self.path == "/api/tts":
                try:
                    return self._send(200, voice.speak_wav(str(body.get("text", ""))), "audio/wav")
                except llm.LLMError as e:
                    return self._send(502, {"error": str(e)})
            if self.path == "/api/approve":        # the ONLY way a proposed Google change ever runs: the person clicked a button
                if self.headers.get("X-Evilyn") != "1":
                    return self._send(403, {"error": "forbidden"})
                rec = approvals.take(body.get("id", ""))
                if not rec:
                    return self._send(404, {"error": "That request expired or was already handled."})
                if body.get("decision") != "approve":
                    return self._send(200, {"ok": True, "message": "Discarded. Nothing was changed."})
                try:
                    return self._send(200, {"ok": True, "message": google_tools.execute(rec)})
                except google_auth.GoogleError as e:
                    return self._send(502, {"error": str(e)})
            if self.path != "/api/chat":
                return self._send(404, {"error": "not found"})
            msg = str(body.get("message", "")).strip()[:20000]
            if not msg:
                return self._send(400, {"error": "empty message"})
            imgs = [{"mime": i["mime"], "data": i["data"]} for i in (body.get("images") or [])[:3]
                    if isinstance(i, dict) and i.get("mime") in ("image/png", "image/jpeg", "image/webp", "image/gif")
                    and isinstance(i.get("data"), str) and len(i["data"]) <= 3_000_000]
            doc_ids = [str(d)[:32] for d in (body.get("docs") or [])[:6] if isinstance(d, str)]
            self._send(200, orchestrator.handle(msg, str(body.get("session", "default"))[:64], imgs, doc_ids))
        except Exception:
            traceback.print_exc()
            self._send(500, {"error": "internal error (see the console)"})


if __name__ == "__main__":
    st = llm.configured()
    print("Google services connected:", ", ".join(google_auth.services()) or "none (run python google_login.py)")
    print(f"E.V.I.L.Y.N on http://localhost:{PORT}   keys: " + ", ".join(f"{k}={'ok' if v else 'MISSING'}" for k, v in st.items()))
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    threading.Timer(1.0, lambda: webbrowser.open(f"http://localhost:{PORT}")).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("bye")
