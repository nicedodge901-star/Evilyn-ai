# Room: council

**For:** decisions, brainstorming, weighing options, yes/no calls, planning, numbers.

**Inside:** 18 agents plus `00_README_pipeline.md` and `VOTING_PROTOCOL.md`.
- 01 intake, 02 options, 03 fact finder, 04-08 voters (analyst, risk, feasibility, devil's advocate, values), 09 chair, 10 recommender, 11 what-if, 12 decision journal.
- 13 brainstorming, 14 logic auditor, 15 tiebreaker, 16 planner, 17 straight answer (yes/no), 18 quantitative.

**This folder is a merge** of the old `COUNCIL/` and `DECISION AND BRAINSTORMING/`. Where both had a file (00, 01, 09, 10, 11, VOTING_PROTOCOL) the newer DECISION AND BRAINSTORMING version won. The old COUNCIL versions are kept in `_superseded-COUNCIL/` for reference only; nothing loads them.

**`lite/` (default council, EVILYN-6):** `council.md` (the protocol and trigger gate), `roster.json` (for the unbuilt `duo` and `triad` modes), `lite_prompt.txt` (the one-call five-seat simulator), `chair_prompt.txt`. Two model calls, votes counted in `core/pipelines.py`, a tie goes to agent 15. The numbered agents above are the `standard` council.

**Enter:** read `00_README_pipeline.md` and `VOTING_PROTOCOL.md`. Wired in `core/pipelines.py`, loaded by `core/agents.py` (pack `council`). Models: `config.yaml` keys `council.*` (voters alternate model families on purpose).
