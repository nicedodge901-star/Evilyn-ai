---
name: autonomous-research
description: Compact, model-agnostic deep research and cited literature synthesis skill. Invoke ONLY when the user explicitly requests deep research, literature reviews, academic/scientific synthesis, multi-source fact verification, or cited research reports requiring external paper APIs (arXiv, OpenAlex, Crossref, Semantic Scholar) and structured verification. DO NOT trigger for casual Q&A, quick single-fact lookups, brainstorming, coding tasks, or general summaries.
---

# Autonomous Research Skill (`research.MD`)

Model-agnostic, token-minimal research pipeline combining:
- **6-Agent Pipeline & Deterministic Metadata** (`research_agent`): Planner -> Searchers -> Screener -> Reader -> Writer -> Critic.
- **Rolling-Notes Summarization & Quota Failover** (`BUILD_PLAN` Item B): Chunked reading (2–3 papers/pass) carrying forward `id`, `title`, `url`, and verified findings so any free/rate-limited model slot (`chat_chain`: Groq/Gemini) can resume without dropping sources.
- **Multi-Source Citation Verification & Deterministic Assembly** (`opendraft`): Cross-checking DOIs/titles across >=2 open endpoints (Crossref, OpenAlex, arXiv, Semantic Scholar) and rendering `[n]` / `{cite_id}` citations strictly in code.
- **Supervisor-Researcher Clarification & Compression** (`open_deep_research`): Optional single-turn scope check before fan-out and compressed research notes to protect context windows.

---

## 1. Strict Activation & Autonomy Gate (When to Trigger)
**CALL THIS SKILL ONLY IF ALL APPLY:**
1. The user requires multi-source evidence synthesis, a literature review, a research report, or verified academic/technical citations.
2. Answering from parametric memory or a single web search would fail accuracy, recency, or citation requirements.

**NEVER CALL THIS SKILL FOR:**
- Everyday chat, definitions, math, coding, debugging, or single-fact lookups (answer directly or use standard web search).
- Requests where the user already supplied all source documents to summarize (use direct document chunking instead).

---

## 2. Token & Quota Optimization Rules (Free-Tier Safe)
1. **Code Owns Bookkeeping:** Never spend LLM tokens generating, copying, or formatting `title`, `year`, `DOI`, `url`, or reference lists. Python (`core/web.py` and `core/papers.py` in EVILYN-6) injects metadata and append the bibliography deterministically.
2. **Cheap Pre-Screen Before LLM Grading:** Deduplicate by normalized title, score locally via keyword overlap + recency (`0.5 * kw + 0.2 * recency`), and cap LLM grading (`PRE_SCREEN_K = 24–36`) in batches of 20–25 titles + 200-char abstracts.
3. **Rolling-Notes Chunking (2–3 Papers/Call):** Instead of parallel fan-out that triggers 429 rate limits or blows `MAX_CALLS_PER_REQUEST`, process shortlisted papers sequentially in chunks of 2–3. Pass prior `rolling_notes` + new chunk; output updated notes preserving `[id] Title (Year) | URL` tags. If a model hits quota, the next `chat_chain` slot resumes seamlessly from `rolling_notes`.
4. **Compact JSON Schemas:** Strip whitespace (`separators=(",", ":")`) and omit fields already held in API records (`title`, `year`, `url`).
5. **Single-Pass Critic Gate:** Run deterministic regex citation validation (`cited_ids` subset of `1..N`, zero uncited claims) + at most 1 LLM critic revision pass (`MAX_REVISIONS = 1` on free tiers, `2` max).

---

## 3. Folder Structure (Model-Agnostic Skill Bundle)
```text
# EVILYN-6 note: the two scripts of the original skill now live in core/web.py (fetch: OpenAlex, arXiv, Crossref; no Semantic Scholar)
# and core/papers.py (pre-screen, 2-source check, [n] check, References). The flow itself is core/pipelines.py research_lite.
rooms/research/lite/
├── research.MD                  # Master entrypoint, trigger gate, token rules & workflow
├── agents/
│   ├── 01_planner.md            # Decomposes topic into 3-4 sub-questions + 2 keyword queries each
│   ├── 02_screener_reader.md    # Batch relevance scoring (1-5) + rolling-notes chunk extractor
│   ├── 03_writer.md             # Thematic Markdown synthesis using ONLY verified [n] markers
│   └── 04_critic.md             # Grounding & hallucination audit against rolling notes
└── references/
    └── schemas_and_routing.md   # Compact JSON contracts, model tier mapping, and BUILD_PLAN integration notes
```

---

## 4. Autonomous Execution Pipeline
1. **Scope Check (Optional, 0–1 turn):** If timeframe, depth, or target format is ambiguous and critical, ask 1 concise question; otherwise infer defaults (`since_year=2021`, `shortlist_k=8..12`, thematic Markdown review) and proceed autonomously.
2. **Plan (`agents/01_planner.md`):** 1 LLM call -> JSON `{"subquestions":[{"q":str,"queries":[str,str]}]}` (max 4 sub-questions).
3. **Fetch & 2-Source Verify (`core/web.py`):** Query OpenAlex + arXiv (with 3s pacer) in parallel; confirm shortlisted records against Crossref/Semantic Scholar when available; keep `id`, `title`, `year`, `doi`, `url`, `abstract`, `citations` as immutable hard data.
4. **Screen & Rolling-Notes Read (`agents/02_screener_reader.md`):**
   - Local pre-screen -> 1 batch LLM relevance grade (1–5) -> top `K` shortlist.
   - Loop chunks of 2–3 papers through `chat_chain` (rotating Groq/Gemini slots), updating `rolling_notes` with `[n]` IDs, problem, method, key result, limitation, and URL.
5. **Synthesize (`agents/03_writer.md`):** 1 strong-model call writes thematic Markdown (`## 1. Scope`, `## 2. Themes`, `## 3. Comparison Table`, `## 4. Gaps`) citing ONLY `[n]`. Never write a References section by hand.
6. **Verify & Assemble (`agents/04_critic.md` + `core/papers.py`):**
   - Code checks every `[n]` exists in `1..K` and flags uncited paragraphs.
   - 1 critic JSON check (`{"passed":bool,"issues":[str]}`); revise once if needed.
   - Code appends `## References` directly from verified API records (preserving all URLs/DOIs for UI display while TTS speaks only a 1–2 sentence summary).
