"""Tiny local memory: short run summaries so Evilyn keeps context. Secrets are scrubbed before saving."""
import json
import re
import threading
import time

from .llm import ROOT

_PATH = ROOT / "memory" / "evilyn_memory.json"
_SECRET = re.compile(r"\b(?:AIza|AQ\.|sk-|nvapi-)[\w.\-]{12,}|\b[A-Za-z0-9_\-]{32,}\b")


class Memory:
    def __init__(self):
        self._lock = threading.Lock()
        try:
            self.items = json.loads(_PATH.read_text(encoding="utf-8"))
        except Exception:
            self.items = []

    def remember(self, request, summary):
        row = {"ts": time.strftime("%Y-%m-%d %H:%M"), "request": _SECRET.sub("[redacted]", request[:300]),
               "summary": _SECRET.sub("[redacted]", summary[:500])}
        with self._lock:
            self.items = (self.items + [row])[-200:]
            _PATH.parent.mkdir(exist_ok=True)
            _PATH.write_text(json.dumps(self.items, indent=1, ensure_ascii=False), encoding="utf-8")

    def recent(self, n=3):
        with self._lock:
            return "\n".join(f"- [{i['ts']}] {i['request']} => {i['summary']}" for i in self.items[-n:])


MEM = Memory()
