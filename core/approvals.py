"""Pending actions. Evilyn can only PROPOSE a change; it runs when the person clicks Approve in the UI.
Each proposal works once and expires after 15 minutes."""
import secrets
import threading
import time

TTL = 900
_LOCK = threading.Lock()
PENDING = {}


def add(kind, title, lines, params):
    with _LOCK:
        now = time.time()
        for k in [k for k, v in PENDING.items() if now - v["ts"] > TTL]:
            del PENDING[k]
        while len(PENDING) >= 20:
            del PENDING[min(PENDING, key=lambda k: PENDING[k]["ts"])]
        pid = secrets.token_urlsafe(12)
        PENDING[pid] = {"id": pid, "kind": kind, "title": title, "lines": [str(x)[:2000] for x in lines][:30], "params": params, "ts": now}
        return view(PENDING[pid])


def view(rec):
    return {"id": rec["id"], "title": rec["title"], "lines": rec["lines"]}


def take(pid):
    """Removes and returns a still-valid proposal (or None). Used for both Approve and Discard."""
    with _LOCK:
        rec = PENDING.pop(str(pid), None)
    return rec if rec and time.time() - rec["ts"] <= TTL else None
