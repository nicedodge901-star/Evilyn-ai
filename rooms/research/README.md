# Room: research

**For:** finding papers, checking sources, summaries, citations, evidence grading, thesis and writing support.

**Inside:**
- Research Team pipeline (`00_README_pipeline.md`) and 8 agents: query/keyword, paper retriever, source verifier, related-papers ranker, summarizer/citation, critic, evidence grader, synthesizer/gap finder.
- `research-support-agents.md`: spec for the 4 Research Support team agents (writing, data analysis, methodology critic, originality checker), run by `core/teams.py`.

**`lite/` (default flow, EVILYN-6):** `research.MD` (entry file), `agents/01_planner.md`, `02_screener_reader.md`, `03_writer.md`, `04_critic.md`, `references/`. Models only plan, grade, take rolling notes and write; code in `core/web.py` and `core/papers.py` fetches papers and owns every title, year, DOI and link. The 8 agents above are the old flow (`research_full`, not wired).

**Enter:** read `00_README_pipeline.md`; for thesis help read `research-support-agents.md`. Registry of team agents: `rooms/agents.json`. Models: `config.yaml` keys `team.data_analysis_agent`, `team.methodology_critic`, default chain.
