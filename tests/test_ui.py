"""Browser test for the Evilyn UI (EVILYN-6): markdown + syntax colours, XSS safety, resize handles, floating and
maximized panels, the movable player, document upload chips, phone layout. Runs the REAL server and a headless Chromium;
only /api/chat is faked (no model is called). Needs Playwright:  pip install playwright && playwright install chromium
Without Playwright this file prints SKIPPED and exits 0.   Run:  python tests/test_ui.py"""
import json, sys, threading, io, zipfile, re, time, os, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); os.chdir(ROOT)
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIPPED: Playwright is not installed (pip install playwright && playwright install chromium)"); sys.exit(0)
from http.server import ThreadingHTTPServer
import evilyn

srv = ThreadingHTTPServer(("127.0.0.1", evilyn.PORT), evilyn.H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = "http://127.0.0.1:%d/" % evilyn.PORT
fails, n = [], 0
def ok(c, m):
    global n
    n += 1
    if not c: fails.append(m); print("  FAIL:", m)

MD = """# Big Title

Some **bold**, *italic*, `inline`, and a [link](https://example.com/a_b?x=1&y=2). Bare https://example.org/page.

## Table
| Name | Score |
|:-----|------:|
| Ana | **9** |
| Ben | 7 |

- one
  - nested
- two

1. first
2. second

> quoted *text*

```python
def hello(name):
    return f"hi {name}"  # greet
```

<script>window.__pwned=1</script>
<img src=x onerror="window.__pwned=2">
[evil](javascript:window.__pwned=3)
"><svg onload="window.__pwned=4">
```"><img src=x onerror=window.__pwned=5>
code
```
"""
PY = "import os\nclass Foo:\n    def bar(self, x):\n        return len(x) + 42  # note\n"
captured = []

def chat_stub(route, request):
    body = request.post_data_json
    captured.append(body)
    msg = body["message"]
    if "play" in msg:
        route.fulfill(json={"reply": "Playing.", "detail": "", "files": [], "route": "tools", "tools": ["play"], "calls": 1, "seconds": 0.1, "log": [],
                            "play": {"id": "dQw4w9WgXcQ", "title": "Test video"}, "pending": []}); return
    route.fulfill(json={"reply": "Here is the report.", "detail": MD, "files": [{"filename": "demo.py", "content": PY}], "route": "tools",
                        "tools": ["research"], "calls": 3, "seconds": 1.2, "log": [], "play": None, "pending": []})

def docx_bytes():
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>Hello from Word</w:t></w:r></w:p></w:body></w:document>')
    return b.getvalue()

with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    ctx.add_init_script("window.__pwned = 0;")
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "ERR_" not in m.text and "Failed to load resource" not in m.text else None)
    pg.route("**/api/chat", chat_stub)
    pg.route(re.compile(r"https://(fonts\.(googleapis|gstatic)\.com|www\.youtube-nocookie\.com)/.*"), lambda r: r.fulfill(status=200, body="", content_type="text/css"))
    pg.goto(URL); pg.wait_for_selector("#textOutputEl")
    print("- page loads, no script errors"); ok(not errors, f"errors on load: {errors}")

    print("- send a message: markdown renders as real elements")
    pg.fill("#promptInput", "show me the report"); pg.click(".send-btn")
    pg.wait_for_selector("#textOutputEl h1")
    t = "#textOutputEl "
    ok(pg.inner_text(t + "h1") == "Big Title", "h1")
    ok(pg.locator(t + "table th").count() == 2 and pg.locator(t + "tbody tr").count() == 2, "table")
    ok(pg.get_attribute(t + "tbody tr td:nth-child(2)", "style") == "text-align:right", "table alignment")
    ok(pg.locator(t + "strong").first.inner_text() == "bold", "strong")
    ok(pg.locator(t + "ul ul li").count() == 1 and pg.locator(t + "ol li").count() == 2, "lists")
    ok(pg.locator(t + "blockquote").count() == 1, "quote")
    ok(pg.locator(t + "a[href='https://example.com/a_b?x=1&y=2']").count() == 1 and pg.locator(t + "a[href='https://example.org/page']").count() == 1, "links")
    ok(pg.get_attribute(t + "a >> nth=0", "rel") == "noopener noreferrer" and pg.get_attribute(t + "a >> nth=0", "target") == "_blank", "link rel")
    ok(pg.locator(t + ".cb .cb-lang").first.inner_text().lower() == "python", "code block label")
    ok(pg.locator(t + ".cb .tk-kw").count() > 0 and pg.locator(t + ".cb .tk-fn").count() > 0, "code block highlighted")
    ok(pg.locator(t + "hr").count() == 1, "separator is a rule, not a line of dashes")
    print("- nothing injected (script, img, svg, handlers, js: links)")
    ok(pg.evaluate("window.__pwned") == 0, "XSS payload executed: " + str(pg.evaluate("window.__pwned")))
    ok(pg.locator(t + "script, " + t + "img, " + t + "svg, " + t + "iframe").count() == 0, "dangerous element present")
    ok(pg.evaluate("[...document.querySelectorAll('#textOutputEl *')].every(e => ![...e.attributes].some(a => /^on/i.test(a.name)))"), "event handler attribute present")
    ok(pg.evaluate("[...document.querySelectorAll('#textOutputEl a')].every(a => /^https?:/.test(a.getAttribute('href')))"), "non-http link present")
    print("- code panel: highlighted, language label, text unchanged")
    ok(pg.inner_text("#codeLang") == "Python", "language chip")
    ok(pg.evaluate("document.getElementById('codeOutputEl').textContent") == PY, "code text unchanged by colouring")
    col = lambda sel: pg.evaluate("(s) => getComputedStyle(document.querySelector(s)).color", sel)
    ok(col("#codeOutputEl .tk-com") == "rgb(106, 153, 85)" and col("#codeOutputEl .tk-str, #codeOutputEl .tk-num") in ("rgb(181, 206, 168)", "rgb(206, 145, 120)"), "VS Code colours")
    ok(pg.evaluate("getComputedStyle(document.getElementById('codeOutputEl')).backgroundColor") == "rgb(30, 30, 30)", "dark background")
    print("- highlighter keeps every character (colours only) on this project's own files")
    files = [(str(f.relative_to(ROOT)), f.read_text(encoding="utf-8", errors="replace")) for ext in ("py", "yaml", "json", "html", "md") for f in ROOT.rglob("*." + ext)
             if f.stat().st_size < 150000 and "__pycache__" not in str(f) and ".env" not in f.name]
    bad = pg.evaluate("(fs) => fs.filter(([name, text]) => { const d = document.createElement('div'); d.innerHTML = EVMD.highlight(text, name); return d.textContent !== text; }).map(f => f[0])", files)
    ok(not bad and len(files) > 20, f"round trip broke on {bad[:3]} ({len(files)} files)")
    print("- copy buttons give feedback")
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin="http://127.0.0.1:%d" % evilyn.PORT)
    pg.click("#copyCodeBtn"); pg.wait_for_function("document.getElementById('copyCodeBtn').textContent.includes('Copied')", timeout=3000); ok(True, "")
    ok(pg.evaluate("navigator.clipboard.readText()") == PY, "clipboard holds the code")
    pg.click("#textOutputEl .cb-copy"); pg.wait_for_function("document.querySelector('#textOutputEl .cb-copy').textContent.includes('Copied')", timeout=3000); ok(True, "")
    ok('def hello(name):' in pg.evaluate("navigator.clipboard.readText()"), "block clipboard")

    print("- column handles resize, double-click resets, layout survives reload")
    W = lambda sel: pg.evaluate("(s) => document.querySelector(s).getBoundingClientRect().width", sel)
    def drag(sel, dx, dy, steps=6):
        b = pg.locator(sel).bounding_box(); x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        pg.mouse.move(x, y); pg.mouse.down(); pg.mouse.move(x + dx, y + dy, steps=steps); pg.mouse.up()
    l0, r0 = W("#leftCol"), W("#rightCol")
    drag("#hLeft", 90, 0); l1 = W("#leftCol"); ok(abs(l1 - l0 - 90) < 4, f"left col {l0}->{l1}")
    drag("#hRight", -110, 0); r1 = W("#rightCol"); ok(abs(r1 - r0 - 110) < 4, f"right col {r0}->{r1}")
    drag("#hLeft", -2000, 0); ok(W("#leftCol") >= 179, "left min clamp"); 
    drag("#hRight", 3000, 0); ok(W("#rightCol") >= 259 and W("#centerCol") >= 300, "right min clamp, center %s" % W("#centerCol"))
    pg.dblclick("#hLeft"); pg.dblclick("#hRight"); ok(abs(W("#leftCol") - 280) < 2 and abs(W("#rightCol") - 390) < 2, "double-click reset")
    drag("#hLeft", 60, 0)
    th = lambda: pg.evaluate("document.getElementById('winText').getBoundingClientRect().height")
    ch = lambda: pg.evaluate("document.getElementById('winCode').getBoundingClientRect().height")
    a0, b0 = th(), ch(); drag("#hSplit", 0, 80); ok(abs(th() - a0 - 80) < 4 and abs(ch() - b0 + 80) < 4, f"split {a0}->{th()}")
    pg.reload(); pg.wait_for_selector("#textOutputEl")
    ok(abs(W("#leftCol") - 340) < 3, "left width persisted: %s" % W("#leftCol")); ok(abs(th() - a0 - 80) < 5, "split persisted")

    print("- panels pop out by dragging the title bar, resize, dock, reset")
    rect = lambda sel: pg.evaluate("(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }", sel)
    r0 = rect("#winText"); drag("#winText .win-title", -320, 140)
    r1 = rect("#winText")
    ok(pg.evaluate("document.getElementById('winText').classList.contains('floating')") and abs(r1[0] - (r0[0] - 320)) < 6 and abs(r1[1] - (r0[1] + 140)) < 6 and abs(r1[2] - r0[2]) < 2, f"floated {r0}->{r1}")
    ok(pg.evaluate("getComputedStyle(document.getElementById('winText')).position") == "fixed", "floating is fixed")
    ok(rect("#winCode")[3] > r0[3] + 100, "the other panel takes the freed space")
    ok(not pg.is_visible("#hSplit"), "split handle hidden while one floats")
    drag("#winText .rz-se", 120, 90); r2 = rect("#winText"); ok(abs(r2[2] - r1[2] - 120) < 4 and abs(r2[3] - r1[3] - 90) < 4, f"resized {r1}->{r2}")
    drag("#winText .rz-w", -50, 0); r3 = rect("#winText"); ok(abs(r3[2] - r2[2] - 50) < 4 and abs(r3[0] - (r2[0] - 50)) < 4, f"resized from the left {r2}->{r3}")
    drag("#winText .rz-n", 0, 9999); ok(rect("#winText")[3] >= 159, "min height clamp")
    pg.reload(); pg.wait_for_selector("#textOutputEl")
    ok(pg.evaluate("document.getElementById('winText').classList.contains('floating')"), "float persisted after reload")
    pg.click("#winText .win-pop"); ok(not pg.evaluate("document.getElementById('winText').classList.contains('floating')") and abs(rect("#winText")[2] - rect("#winCode")[2]) < 2, "dock button")
    drag("#winText .win-title", 200, -100); drag("#winCode .win-title", -200, -60)
    ok(pg.evaluate("document.getElementById('workspace').classList.contains('no-right')") and W("#centerCol") > 700, "both floating: center %s" % W("#centerCol"))
    pg.click("#resetLayoutBtn")
    ok(not pg.evaluate("document.querySelector('.floating') !== null") and abs(W("#leftCol") - 280) < 2 and abs(W("#rightCol") - 390) < 2, "reset layout")
    ok(pg.evaluate("localStorage.getItem('evilyn.layout.v1')") is None, "saved layout cleared")

    print("- maximize / restore (button, double-click, Esc); composer stays usable over a maximized chat")
    pg.click("#winCode .win-max"); r = rect("#winCode")
    ok(abs(r[0] - 12) < 2 and abs(r[1] - 64) < 2 and abs(r[2] - (1440 - 24)) < 3, f"maximized {r}")
    pg.keyboard.press("Escape"); ok(rect("#winCode")[2] < 600, "Esc restores")
    pg.dblclick("#winText .win-title"); ok(rect("#winText")[2] > 1000, "double-click maximizes"); pg.dblclick("#winText .win-title"); ok(rect("#winText")[2] < 600, "double-click restores")
    pg.click("#dropZone .win-max")
    cb = pg.locator("#promptInput").bounding_box()
    top = pg.evaluate("(p) => { const e = document.elementFromPoint(p[0], p[1]); return e && (e.id || e.className); }", [cb["x"] + 20, cb["y"] + cb["height"] / 2])
    ok(top == "promptInput", f"composer reachable while chat maximized, got {top}")
    pg.keyboard.press("Escape")
    pg.click("#winCode .win-max"); pg.click("#winCode .win-max"); ok(rect("#winCode")[2] < 600, "button toggles back")

    print("- player: appears bottom-left, moves, resizes, remembers")
    pg.fill("#promptInput", "play something"); pg.click(".send-btn"); pg.wait_for_selector("#player.show")
    pr = rect("#player"); ok(pr[0] < 40 and pr[1] + pr[3] > 800, f"default corner {pr}")
    drag("#player .player-head .t", 500, -300); pr2 = rect("#player"); ok(abs(pr2[0] - pr[0] - 500) < 6 and abs(pr2[1] - pr[1] + 300) < 6, f"moved {pr}->{pr2}")
    ok(pg.evaluate("document.body.classList.contains('player-moved')") and pg.evaluate("getComputedStyle(document.getElementById('leftCol')).paddingBottom") == "0px", "history padding released")
    drag("#player .rz-player.se", 100, 0); pr3 = rect("#player"); ok(abs(pr3[2] - pr2[2] - 100) < 4 and pr3[3] > pr2[3], f"resized {pr2}->{pr3}")
    pg.click("#player .win-max"); ok(rect("#player")[2] > 1000 and pg.evaluate("document.getElementById('playerFrame').getBoundingClientRect().height") > 500, "player maximizes")
    pg.keyboard.press("Escape")
    pg.reload(); pg.wait_for_selector("#textOutputEl")
    pg.fill("#promptInput", "play something"); pg.click(".send-btn"); pg.wait_for_selector("#player.show"); pr4 = rect("#player")
    ok(abs(pr4[0] - pr3[0]) < 3 and abs(pr4[2] - pr3[2]) < 3, f"player layout persisted {pr3}->{pr4}")
    pg.click("#resetLayoutBtn"); ok(pg.evaluate("localStorage.getItem('evilyn.layout.v1')") is None, "reset forgets the player")

    print("- uploads: Word is extracted by the real server, chip shows, chat request carries the id")
    pg.set_input_files("#docInput", files=[{"name": "memo.docx", "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "buffer": docx_bytes()}])
    pg.wait_for_selector(".staged-chip")
    ok("memo.docx" in pg.inner_text(".staged-chip") and "k chars" in pg.inner_text(".staged-chip"), "chip: " + pg.inner_text(".staged-chip"))
    captured.clear(); pg.fill("#promptInput", "summarize"); pg.click(".send-btn"); pg.wait_for_function("document.querySelector('.staged-chip') === null")
    time.sleep(0.3)
    ok(captured and len(captured[-1]["docs"]) == 1 and re.fullmatch(r"[0-9a-f]{12}", captured[-1]["docs"][0]), f"docs in request: {captured[-1:]}")
    pg.set_input_files("#docInput", files=[{"name": "old.doc", "mimeType": "application/msword", "buffer": b"x"}])
    pg.wait_for_function("document.getElementById('statusEl').textContent.length > 0"); time.sleep(0.3)
    ok(pg.locator(".staged-chip").count() == 0, "an unsupported file must not be staged")
    long_txt = ("lorem ipsum dolor " * 1500).encode()
    pg.set_input_files("#docInput", files=[{"name": "long.txt", "mimeType": "text/plain", "buffer": long_txt}]); pg.wait_for_selector(".staged-chip")
    ok("long.txt" in pg.inner_text(".staged-chip"), "long text goes through the server, not pasted: " + pg.inner_text(".staged-chip"))
    pg.set_input_files("#docInput", files=[{"name": "tiny.txt", "mimeType": "text/plain", "buffer": b"hello"}]); time.sleep(0.4)
    ok(pg.locator(".staged-chip").count() == 2, "short text still pasted inline")
    ok(not errors, f"script errors during the session: {errors[:3]}")

    print("- phone width: handles hidden, panels stack, no errors")
    pg.set_viewport_size({"width": 390, "height": 800}); time.sleep(0.4)
    ok(not pg.is_visible("#hLeft") and not pg.is_visible("#resetLayoutBtn"), "desktop-only controls hidden")
    pg.click("[data-pane=right]"); ok(pg.is_visible("#winText"), "output pane visible"); ok(not errors, f"errors on mobile: {errors[:3]}")
    br.close()
srv.shutdown()
print(f"\n{'ALL GOOD' if not fails else 'FAILURES: ' + str(len(fails))}: {n} browser checks")
sys.exit(1 if fails else 0)
