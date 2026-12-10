# Evilyn Research Team: Pipeline Overview

Eight single-purpose agents. Each is stateless: it receives JSON, does one job, returns JSON.
The orchestrator passes data between them. The memory agent stores the topic and shortlisted papers.

## Flow

```
User topic
   |
[01 Query & Keyword] --> queries, keywords
   |
[02 Retriever] --> candidate papers (from real APIs only)
   |
[03 Source Verifier] --> VERIFIED / UNVERIFIED / RETRACTED
   |        ^
   |        |-- if fewer than 15 verified: loop back to 02 with broader terms (max 2 loops)
   v
[04 Related Papers Ranker] --> top N mutually related papers + clusters
   |
[05 Summarizer & Citation] --> summary, APA + BibTeX, DOI + open-access links
   |
   +--> [06 Critic] (strong / weak points)     } run in parallel
   +--> [07 Evidence Grader] (study type, level)}
   |
[08 Synthesizer & Gap Finder] --> final report, gaps, next searches (feeds back to 01)
```

## Your five requirements -> agents

| Requirement | Agent |
|---|---|
| Pull REAL papers for my topic | 02 Retriever + 03 Source Verifier |
| Get relevant keywords | 01 Query & Keyword |
| Best papers similar to each other | 04 Related Papers Ranker |
| Summarize, cite, give links | 05 Summarizer & Citation |
| Strong and weak points | 06 Critic (+ 07 Evidence Grader) |
| Added: synthesis, gaps, next steps | 08 Synthesizer & Gap Finder |

## Shared paper record (all agents use this shape)

```json
{
  "id": "internal id",
  "title": "",
  "authors": [],
  "year": 0,
  "venue": "",
  "doi": "",
  "url": "",
  "oa_pdf_url": "",
  "abstract": "",
  "citation_count": 0,
  "source_db": ["semantic_scholar", "openalex"],
  "retrieved_from": "exact API URL used",
  "status": "VERIFIED | UNVERIFIED | RETRACTED",
  "text_access": "FULL_TEXT | ABSTRACT_ONLY",
  "score": null
}
```

## Global rules (apply to every agent)

1. **Never invent a paper, author, DOI, URL, number, or quote.** Every fact must come from an API response or the paper text given to you.
2. **Say what you could not do.** Missing data is reported as `null` plus a reason, never guessed.
3. **Label confidence.** If you only saw an abstract, mark `ABSTRACT_ONLY` and limit your claims to it.
4. **Paraphrase.** Quote sparingly, in quotation marks, with the section it came from.
5. **Return only the JSON (or the template) your file specifies.** No extra chatter.

## Fallback rule (rate limits and errors)

If the primary model returns 429, a 5xx error, a timeout, or invalid JSON:
1. Retry once.
2. Re-run the same prompt and input on the fallback model.
3. Add `"fallback_used": true` to the output.
Never skip an agent because of an error.

## Default model guidance (adjust to your lineup)

- Fast/cheap model: agents 01, 02, 03, 05 (mostly extraction and tool calls).
- Reasoning model: agents 04, 06, 07, 08 (judgment and synthesis).
- Use a different model family for 06 than the one that wrote the summaries in 05.

## Tools the agents need

- `http_get(url)`: required by 02, 03, 04, 05.
- Data sources (verify current endpoints in each provider's docs):
  - Semantic Scholar Graph API (papers, citations, references, recommendations; free key recommended)
  - OpenAlex API (no key; includes retraction flag)
  - Crossref API (DOI metadata)
  - Unpaywall API (open-access PDF links by DOI)
  - arXiv API, Europe PMC, CORE (optional extras by field)
