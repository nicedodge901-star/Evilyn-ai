# Schemas, Routing & BUILD_PLAN (EVILYN-5) Integration

## 1. Relevant Findings from `BUILD_PLAN.md` (Item B: Research Team)
- **Suspected causes (HYPOTHESES from the BUILD_PLAN, not confirmed; run tests/research_test.py for evidence. One is confirmed: OpenAlex has needed an API key since Feb 2026):**
  1. Heavy parallel agent fan-out exhausts free-tier RPM/TPM limits or hits `MAX_CALLS_PER_REQUEST` (40-call budget), or strict JSON parsing fails mid-pipeline.
  2. Tavily answers had no links. The `_compress_for_tts` guess was WRONG: the confirmed cause was `core/websearch.py` `_tavily`, which kept only each result's host name and dropped the URL. Fixed in EVILYN-6: links are kept as Markdown in the screen `detail`, and only a short takeaway is spoken.
- **Architectural Mandates Implemented in This Skill:**
  1. **Code-Only Paper Fetch + 2-Source Confirmation:** `core/web.py` fetches real metadata (`id`, `title`, `year`, `doi`, `url`, `abstract`) from OpenAlex + arXiv and confirms via Crossref (`verified_2plus`).
  2. **Rolling-Notes Chunking (2–3 Papers/Call):** Replaces high-concurrency fan-out. Each chunk routes through `chat_chain` (rotating Groq models and Gemini keys, e.g., `gemini:3` + `groq`), carrying forward `rolling_notes` tagged with `[n]`, title, and URL so rate limits never drop progress or invent sources.
  3. **Deterministic Reference Attachment:** `core/papers.py` validates `[n]` markers and appends `## References` directly from API records.

## 2. Token Budget Comparison
| Stage | Legacy Multi-Agent | This Skill (`research.MD`) |
| :--- | :--- | :--- |
| Planning | 1–2 calls | 1 minified JSON call |
| Search & Verify | LLM tool-calling loops | 0 LLM calls (pure Python + 2-source API check) |
| Screening | Full abstract per paper | Local keyword/recency pre-screen + 1 batch score call |
| Reading | `N` parallel calls (429 risk) | `ceil(N / 3)` sequential rolling-notes calls via `chat_chain` |
| Writing & Audit | 3–5 revision passes | 1 draft call + 1 code/critic gate (max 1 fix pass) |
