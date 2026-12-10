# MAP.md (Layer 1: the floor plan)

Read this first. It says where things live and what each place is for. Open only the room you need. Do not read the whole project.

## Folder structure

This is the layout of EVILYN-6 (EVILYN-5 plus the lean council, the research team, document and image uploads, and the new UI). The router reads this tree first, then opens only the room it needs. See Migration status at the bottom.

```
EVILYN/
├── MAP.md                    # Layer 1: this file. Read first.
├── INSTRUCTIONS.md           # master rules, model roles, how to resume
├── HANDOFF.md                # six-part handoff for any model (read in RESUME mode)
├── README.md, .gitignore
├── .env                      # keys. NEVER read, edit or share
├── secrets/                  # Google sign-in files. NEVER read or edit
├── Evil.bat, Evil-Check.bat   # NEW: double-click start, and the offline check (Windows)
├── config.yaml               # which model runs which agent
├── evilyn.py                 # starts the app
├── google_login.py           # one-time Google sign-in helper (uses core/google_auth.py)
├── requirements.txt
│
├── core/                     # the Python engine
│   ├── orchestrator.py       # routes requests, calls tools and agents
│   ├── llm.py                # model providers, retries, fallbacks
│   ├── agents.py             # loads agent specs from rooms/
│   ├── pipelines.py          # council (lite + standard), research (lite + full), code flows
│   ├── papers.py             # NEW: research bookkeeping done by code (pre-screen, 2-source check, [n] checks, References)
│   ├── docs.py               # NEW: document uploads: extract PDF/Word/PowerPoint text, chunk, read with rolling notes
│   ├── voice.py              # TTS, backup voice, RVC
│   ├── stt.py                # speech to text
│   ├── google_auth.py, google_tools.py, youtube.py
│   ├── websearch.py          # Tavily then Gemini search; keeps the source links
│   ├── web.py                # OpenAlex + arXiv + Crossref (allowlisted hosts only)
│   ├── memory.py, teams.py, router.py
│   └── approvals.py
│
├── rooms/                    # Layer 2: one room per kind of task
│   ├── coding/               # code agents, language profiles
│   │   └── README.md         # what this room is for, how to enter
│   ├── agents.json           # registry of the 23 team agents (read by core/teams.py)
│   ├── research/             # research agents and research-support agents
│   │   ├── README.md
│   │   └── lite/             # NEW: the lean research flow (research.MD entry file, agents/01-04, references/)
│   ├── council/              # decisions, brainstorming, voting protocol
│   │   ├── README.md
│   │   └── lite/             # NEW: the lean council (council.md, roster.json, lite_prompt.txt, chair_prompt.txt)
│   ├── entrepreneurship/     # technopreneurship agents
│   │   └── README.md
│   └── code-support/         # documentation, security, DevOps agents
│       └── README.md
│
├── workspace/                # Layer 3: where work gets made
│   └── <project-name>/       # one folder per project (coder runs are saved as <timestamp>-<slug>/)
│       ├── STATUS.md         # goal, state, files, what failed, next step (convention; not yet written by the code)
│       └── ...               # the project's own files
│
├── memory/                   # saved memory
├── voices/                   # Evil's RVC voice files. Do not touch
├── ui/                       # evilyn-workstation.html (the only UI: markdown, VS Code colours, resizable and floating panels)
└── tests/                    # test_failover.py (offline, no keys), test_ui.py (browser, needs Playwright, skips itself),
                              # council_test.py + research_test.py (live diagnostics that print every call), test_llm.py
```

Skip when reading: `venv-rvc/`, `__pycache__/`, `.env`, `secrets/`.

## Rules that never change

- Free models and tools only. Never paste or write API keys into any file or chat. Keys live only in .env and secrets/.
- Spoken replies are one or two short sentences. Full detail goes to the screen. Say "More details on your screen" only when there really is extra content.
- Ask the project owner before moving, renaming or deleting anything.
- The owner's latest instruction overrides this map.

## Model roles

> Status: implemented and tested offline (`python tests/test_failover.py`, 113 checks, every provider faked; `python tests/test_ui.py`, 67 checks in a real browser). NOT yet tested against live APIs.

- Orchestrator (the Evilyn voice): Cloudflare first, walking `CLOUDFLARE_MODELS` in order. When Cloudflare is out (its free 10,000 Neurons/day are one pool shared by all its models, so the whole provider is cooled), Groq takes over, walking `GROQ_MODELS`. Then the safety net: Z-AI, NVIDIA, then the Gemini key ladder.
- Agents (council, coder, research, teams): chains in `config.yaml`, usually Groq first. If a model is rate limited, dead or answers unusably, the next slot takes the SAME task with the SAME agent .md spec. After a chain's own providers, `failover.agent` is appended: Groq, NVIDIA, Z-AI, Cloudflare, Gemini. Cloudflare is late there on purpose so agents do not eat the orchestrator's daily pool.
- Pin token: a chain entry `gemini:3` means ONLY Gemini key 3 (plain `gemini` is the whole ladder). The lean modes use `["gemini:3", groq]` (see the keys `council.lite`, `research.*`, `docs.read` in `config.yaml`) so keys 1 and 2 stay free for the orchestrator. Undo it by editing that one line.
- Pictures (`vision` in `config.yaml`): only Gemini slots can take images; other providers are text-only here. Whether a Groq or Cloudflare vision model works for your keys is unknown and not used.
- Gemini key ladder: `GEMINI_API_KEY_1`, then `_2`, then `_3`. A key is skipped while it is cooling down; key 1 is used again as soon as it recovers. Web-search backup and Gemini TTS use the same ladder.
- Cooldowns (in memory, reset on restart): 429 = Retry-After or 60 s; daily/quota wording = 30 min then re-probe; 401/403/404 = 1 h; 5xx/network = 20 s. A cooling slot costs no request. If everything is cooling, one probe goes to the slot that frees up first.
- Voice: Groq Orpheus first, Edge TTS backup, then RVC makes it Evil's voice. Speech-to-text is Groq Whisper only (no failover yet).
- Live view: `GET /api/status` has a `router` list with every slot, its cooldown and calls today. `python tests/test_failover.py` proves the routing offline; `python tests/test_llm.py` checks every real slot.

## The rooms (Layer 2): go here for the task

| Task | Room | What is inside |
| --- | --- | --- |
| Write, fix or review code | rooms/coding | code agent specs, language profiles, coding rules |
| Papers, sources, summaries | rooms/research | research agent specs, research-support agents; `lite/` is the default flow (about 9 calls, code owns every citation) |
| Decisions and brainstorming | rooms/council | council and brainstorming agent specs, voting protocol; `lite/` is the default council (2 calls, votes counted by code), `standard` is the old multi-agent one |
| Business and entrepreneurship | rooms/entrepreneurship | technopreneurship agent specs |
| Code support (docs, security, DevOps) | rooms/code-support | code-support agent specs |
| Everyday chat | no room | answer directly, no tools |

Each room has its own short README: what it is for, what is inside, and how to enter it.

## Features added in EVILYN-6 (where each lives)

| Feature | Code | Spec or notes |
| --- | --- | --- |
| Lean council (`lite`, default) | `core/pipelines.py` `council_lite` | `rooms/council/lite/`. One simulator call plays 5 seats, code counts the votes, a tie goes to agent 15, one chair call. Modes: `lite`, `standard`. `duo` and `triad` from council.md are NOT built. |
| Council triggers | `core/orchestrator.py` | Explicit phrases (council this, run the council, war-room this, pressure-test this, stress-test this, debate this) run the council directly. Tradeoff wording (should I X or Y, which option, torn between) sends the turn to the tool-using path, where the council tool description holds the gate. |
| Research team (`lite`, default) | `core/pipelines.py` `research_lite`, `core/papers.py`, `core/web.py` | `rooms/research/lite/`. Plan, fetch, pre-screen, grade, 2-source check, rolling notes (3 papers per call, Gemini and Groq alternate), write, code check plus one critic, one revision. The old flow is `research_full` (not wired). |
| Uploads: documents | `core/docs.py`, `evilyn.py` `/api/upload` | PDF (pypdf), Word and PowerPoint (stdlib), long text. Text is extracted on the laptop; long files are read in sections with rolling notes. Scanned PDFs need OCR: not installed. |
| Uploads: images | `core/llm.py` (`images=`), `core/orchestrator.py` `_see` | Gemini looks once; plain questions are answered from that look, tool tasks get the description. |
| Tavily links | `core/websearch.py` | Source URLs are kept as links on screen; speech stays link-free. |
| UI | `ui/evilyn-workstation.html` | Markdown renderer and highlighter are the `EVMD` script block at the top. Layout saved in localStorage key `evilyn.layout.v1`. |

## Core machinery (not rooms)

- core/ : the Python that runs Evilyn (models, orchestrator, voice, Google tools). Touch only when a task is about the code itself.
- config.yaml : which model runs which agent.
- evilyn.py : starts the app. ui/ : the screen.
- voices/ : Evil's RVC voice files. Do not touch.
- memory/ : saved memory.

## The workspace (Layer 3): where work gets made

- workspace/ : one subfolder per project, shared by the user and Evilyn.
- Every project folder has a short STATUS.md (goal, current state, files, what failed, next step) so any model can resume it quickly.

## Never read or edit

- .env and secrets/ (keys and sign-in tokens)
- venv-rvc/ (a Python environment, thousands of files)
- test audio files, **pycache**

## Migration status (EVILYN-5 to EVILYN-6)

| Was (EVILYN-5 plus the loose zips) | Now (EVILYN-6) |
| --- | --- |
| council-skill.zip: council.md, roster.json, templates/lite_prompt.txt | rooms/council/lite/ (lite_prompt.txt rewritten to the BUILD_PLAN rules; chair_prompt.txt is new; roster.json kept for the unbuilt duo/triad modes) |
| council-skill.zip: `New Text Document.txt` (empty) | not carried over |
| research_skill.zip: research.MD, agents/, references/ | rooms/research/lite/ (01_planner.md gained `clarifying_question` and `since_year`) |
| research_skill.zip: scripts/fetch_verify.py | merged into core/web.py (year filter, arXiv pacing, parallel fetch, merge on title and DOI, Crossref check) |
| research_skill.zip: scripts/assemble_refs.py | merged into core/papers.py |
| `pipelines.council()` | `council()` dispatches: `lite` (also accepts old `quick`) or `standard` (= `council_full`, the old pipeline) |
| `pipelines.research()` | `research()` = lite flow; the old 8-agent flow is `research_full` (not wired to a tool) |
| text-only image note in the orchestrator | image lane through Gemini |
| UI: raw text output, grid-only layout | markdown, colours, handles, floating panels (see features table) |
| tests/council_test.py traced a function the router no longer used | traces `chat_slot`; research_test.py added |

Config added: `council.lite`, `council.lite_chair`, `research.plan|read|write|critic`, `docs.read`, `vision`. New dependency: `pypdf` (PDF only).

## Migration status (EVILYN-4 to EVILYN-5)

| Was (EVILYN-4) | Now (EVILYN-5) |
| --- | --- |
| CODER/ | rooms/coding/ |
| RESEARCH/ + team_specs/research-support-agents.md | rooms/research/ |
| COUNCIL/ + DECISION AND BRAINSTORMING/ | rooms/council/ (merged, newer won; old copies in _superseded-COUNCIL/) |
| team_specs/technopreneurship-agents.md | rooms/entrepreneurship/ |
| team_specs/code-support-agents.md | rooms/code-support/ |
| team_specs/agents.json | rooms/agents.json |
| team_specs/ORCHESTRATOR.md | INSTRUCTIONS.md (carried over in full, outdated Gemini wording flagged) |
| test_*.py, council_test.py, test wavs (root) | tests/ (path bootstrap fixed) |
| EVILYN/ (empty) | not carried over |
| venv-rvc/ | not carried over (rebuild if needed) |

Code paths updated and tested: core/agents.py (DIRS) and core/teams.py (SPEC, `_spec_path`). Nothing else in core/ changed.
