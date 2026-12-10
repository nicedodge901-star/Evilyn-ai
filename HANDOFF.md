# HANDOFF

Project state for any contributor or AI model picking this up. Six parts, kept current by whoever stops last. Read `MAP.md` and `INSTRUCTIONS.md` first. The owner's latest instruction overrides this file. Never invent details: if something is unknown, say "unknown".

## 1. Goal
Evilyn is a local Python voice and text assistant (`python evilyn.py`, http://localhost:8765, developed on Windows). It runs on free-tier model APIs, so the design goal is to stay useful while spending as little quota as possible: a failover router across providers, a two-call council, a research flow where code owns every citation, document and image uploads, and a workstation UI. Hard constraints: free models and tools only; no API keys in any file, chat or commit; ask the owner before moving, renaming or deleting anything.

## 2. Current state
- Built and proven OFFLINE: `python tests/test_failover.py` (113 checks, every provider and paper database faked, needs no keys) and `python tests/test_ui.py` (67 checks in a headless Chromium against the real server; needs Playwright, otherwise it prints SKIPPED).
- NOT proven against live APIs by the test suites: real provider behaviour (rate limits, model names, Gemini image input, a pinned Gemini key), OpenAlex, Crossref, Tavily, Google tools, speech. Use `tests/council_test.py` and `tests/research_test.py` for live diagnostics that print every model call.
- Known facts: OpenAlex has required a free API key since 13 Feb 2026 (about 100 free credits without one, then HTTP 409); research falls back to arXiv only and says so. A council or research failure with no console output is undiagnosed: run the diagnostics above and read the printout.
- Python: supported target is 3.10 and newer. The code must not use syntax that only 3.12 accepts (for example a quote character reused inside an f-string expression, or `#` inside one). `tests/test_failover.py` scans every source file for this, and the GitHub workflow runs the suite on 3.10 to 3.13.
- Open items: council modes `duo` and `triad` are documented in `rooms/council/lite/council.md` but not built; scanned PDFs need OCR, which is not installed; `core/router.py` is legacy and unused; speech-to-text and Groq text-to-speech have no failover; the Google tools, voice and optional RVC conversion have no automated tests.

## 3. Files involved (paths from the project root)
- `core/llm.py` router (slots, cooldowns, `gemini:3` pin token, images on Gemini only), `core/agents.py` (agent loader, `run_prompt`), `core/orchestrator.py` (the assistant, trigger lanes, vision lane, documents), `core/pipelines.py` (council lite and standard, research lite and full, coder, brainstorm).
- `core/papers.py`, `core/web.py`, `core/websearch.py` (research data and web search), `core/docs.py` (uploads), `core/teams.py`, `core/memory.py`, `core/voice.py`, `core/stt.py`, `core/google_auth.py`, `core/google_tools.py`, `core/youtube.py`, `core/approvals.py`.
- `rooms/` agent specs (`rooms/council/lite/`, `rooms/research/lite/` are the default flows), `config.yaml` (which model chain runs what), `evilyn.py` (server, `/api/chat`, `/api/upload`), `ui/evilyn-workstation.html` (the only UI), `tests/`.
- Never commit: `.env`, `secrets/`, `voices/`, `memory/*.json`, `workspace/` run output (all in `.gitignore`).

## 4. What changed (summary of the lean-mode work)
- Council `lite`: one JSON call plays five seats, code counts the votes, a tie goes to the tiebreaker agent, one chair call writes the verdict; `standard` is the original multi-agent council.
- Research `lite`: code fetches and owns every title, year, DOI and link; papers are read three at a time with rolling notes while the model chain alternates; a code check plus one critic pass and at most one revision.
- Uploads: PDF (pypdf), Word and PowerPoint (standard library), long text; long files are read in sections. Images are described by Gemini once.
- UI: markdown rendering, syntax colours, resizable and floating panels, saved layout.
- Tavily results keep their source links on screen; speech stays link-free.

## 5. What failed and why
- A reused-quote f-string (valid only on Python 3.12+) shipped once and crashed older installs; the source check above now guards it.
- Not built on purpose: `duo` and `triad` council modes, Semantic Scholar, OCR, vision on providers other than Gemini (unverified).
- Limits to know: a long document is sampled, not fully read; image answers are only as good as Gemini's description.

## 6. Next step
1. Run `python tests/test_failover.py` after any change; it must print ALL GOOD.
2. Run the live diagnostics with your own keys and read the output before changing behaviour.
3. Decide on `duo` and `triad`, OCR, and removing `core/router.py`. When you stop, update this file.
