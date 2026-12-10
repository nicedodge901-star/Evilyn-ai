# E.V.I.L.Y.N

<p align="center">
  <img src="docs/banner.png" alt="E.V.I.L.Y.N: a local voice and text assistant on free-tier models" width="100%">
</p>

A local voice and text assistant that runs on **free-tier model APIs** and is built around one idea: spend as little quota as possible. A failover router moves every request to the next live model when one hits a limit, decisions and research are done with a small fixed number of calls, and code (not the model) counts votes and writes citations.

![Evilyn workstation UI (sample content)](docs/screenshot.png)
<sub>The workstation UI with sample data.</sub>

## What it does

- **Chat and voice.** Type, or talk (speech-to-text through Groq Whisper, text-to-speech through Groq, Gemini or the browser). It runs as a local web page at `http://localhost:8765`.
- **Failover router.** Gemini (a ladder of up to three keys), Groq, Cloudflare Workers AI, NVIDIA and Z-AI. A rate-limited, dead or unusable model is skipped at once and the next one takes the same task. A per-request call cap stops runaway spending.
- **Council.** Say *"council this: should I use X or Y?"*. The default `lite` mode costs two model calls: one call plays five opposing seats, **code counts the votes**, a tie goes to a tiebreaker, one call writes the verdict. A `standard` multi-agent mode exists for big decisions.
- **Research.** Say *"find me papers on ..."*. Papers come from OpenAlex and arXiv through their APIs, are checked in a second database (Crossref or a second source), read three at a time with rolling notes, and written up with `[n]` citations. **Code builds the reference list from the API records**, so a model cannot invent a source.
- **Uploads.** Drop a PDF, Word (.docx), PowerPoint (.pptx) or text file: the text is extracted on your machine and long files are read in sections. Drop an image and Gemini describes it.
- **Web search** with the source links kept on screen (Tavily, with Gemini search as a fallback).
- **Google services (optional):** YouTube, Calendar, Gmail (read and draft; sending always waits for your click), Drive, Tasks.
- **Workstation UI.** Markdown rendering, syntax-coloured code, resizable and floating panels, saved layout.
- **Coder and agent teams.** Generated code is saved to `workspace/` and **never executed**.

## Requirements

- Python **3.10 or newer**
- At least one free API key (Gemini, Groq, Cloudflare, NVIDIA or Z-AI). More keys means more failover.
- Developed and used on Windows. It is plain Python and should run elsewhere, but that is not verified.

## Quick start

Download or clone this repository, open a terminal in its folder, then:

```bash
pip install -r requirements.txt
cp .env.example .env        # Windows: copy .env.example .env   then add your keys
python evilyn.py            # opens http://localhost:8765
```

On Windows you can double-click `Evil.bat` instead: it finds Python, installs what is missing the first time, and starts Evilyn. `Evil-Check.bat` runs the offline test suite.

Run `python tests/test_llm.py` to see which model ids each of your keys can use. Edit `config.yaml` to choose which model runs which agent.

### Things to try

- "council this: should I learn Rust or Go first?"
- "find me papers on solar microgrid battery control"
- Drop a PDF and ask "summarize this", or drop a screenshot and ask what it shows.
- "What is the latest news on ...?" (web search with links)

### Research needs an OpenAlex key
OpenAlex has required a free API key since February 2026. Put `OPENALEX_API_KEY=` in `.env`. Without it, research still runs but only uses arXiv, and it tells you so.

### Google services (optional)
1. In Google Cloud Console, create an OAuth client of type **Desktop app** and download its JSON.
2. Save it as `secrets/google_client.json`.
3. Run `python google_login.py` and choose the services you want. The sign-in token stays in `secrets/` on your machine.

## Privacy and security

- The server listens on `127.0.0.1` only and rejects requests whose Host or Origin is not local.
- Keys live in `.env` and Google tokens in `secrets/`. Both are in `.gitignore`. **Never commit them.** Check `git status` before your first commit.
- **Your prompts, extracted document text, images and search queries are sent to the model providers you configure** (and to Tavily, OpenAlex, arXiv and Crossref for search and research). Do not use Evilyn for material you are not allowed to send to those services. Free tiers may use submitted data differently from paid ones; read each provider's terms.
- Actions with side effects (sending email, adding calendar events) wait for your approval click.
- Local run memory (`memory/`) has a best-effort filter that removes key-like strings. Delete the file to forget.
- Council output is decision support, not professional advice.

## Project layout

`MAP.md` is the floor plan, `INSTRUCTIONS.md` the working rules, `HANDOFF.md` the current state. In short:

- `core/` the router (`llm.py`), orchestrator, pipelines, research (`web.py`, `papers.py`), uploads (`docs.py`), voice, Google tools
- `rooms/` agent specs, one room per task kind (`council/lite/` and `research/lite/` are the default flows)
- `ui/evilyn-workstation.html` the single-file UI
- `config.yaml` which model chain runs what
- `tests/`

## Tests

```bash
python tests/test_failover.py   # offline, no keys: every provider and paper database is faked (113 checks)
python tests/test_ui.py         # real headless browser; needs: pip install playwright && playwright install chromium
python tests/council_test.py    # live: runs one council with your keys and prints every model call
python tests/research_test.py "your topic"
```

GitHub Actions runs the offline suite on Python 3.10 to 3.13.

## Status and limits

The offline and browser suites pass. Real-provider behaviour (rate limits, model names, image input, speech, Google tools) depends on your keys and has no automated coverage; use the live diagnostics above. A long document is sampled in up to ten sections rather than read in full. Scanned PDFs have no text layer and need OCR, which is not included. Council modes `duo` and `triad` are described in `rooms/council/lite/council.md` but not built.

This project is not affiliated with Google, Groq, Cloudflare, NVIDIA, Z-AI, OpenAlex, arXiv, Crossref or Tavily.

## License

MIT. See [LICENSE](LICENSE).
