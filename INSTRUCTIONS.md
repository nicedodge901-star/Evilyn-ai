# INSTRUCTIONS.md (master rules)

Read MAP.md first, then this file. The owner's latest instruction overrides both.

## Hard rules
- Free models and tools only. Never paste or write API keys into any file or chat. Keys live only in `.env` and `secrets/`.
- Never read, edit or share `.env`, `secrets/`, `venv-rvc/`, `__pycache__`.
- Ask the project owner before moving, renaming or deleting anything.
- Spoken replies are one or two short sentences. Full detail goes to the screen. Say "More details on your screen" only when there is extra content.
- Never invent details. Unknown means "unknown". Facts the agents cannot verify are labelled UNVERIFIED.
- `voices/` (Evil's RVC voice files) is off limits.

## Model roles
Implemented 2026-12-07 in `core/llm.py` (the router), `core/orchestrator.py`, `config.yaml`:
- Orchestrator (the Evilyn voice): Cloudflare first, walking `CLOUDFLARE_MODELS` in order. When Cloudflare is out (its free 10,000 Neurons/day are one pool shared by all its models, so the whole provider is cooled), Groq takes over, walking `GROQ_MODELS`. Then the safety net: Z-AI, NVIDIA, then the Gemini key ladder.
- Agents (council, coder, research, teams): chains in `config.yaml`, usually Groq first. If a model is rate limited, dead or answers unusably, the next slot takes the SAME task with the SAME agent .md spec. After a chain's own providers, `failover.agent` is appended: Groq, NVIDIA, Z-AI, Cloudflare, Gemini. Cloudflare is late there on purpose so agents do not eat the orchestrator's daily pool.
- Lean modes (EVILYN-6): the lite council, research, document reader and pictures use pinned chains in `config.yaml` (`council.lite`, `research.*`, `docs.read`, `vision`). A chain token `gemini:3` means only Gemini key 3, so keys 1 and 2 stay free for the orchestrator. Pictures only go to Gemini; other providers are text-only here.
- Gemini key ladder: `GEMINI_API_KEY_1`, then `_2`, then `_3`. A key is skipped while it is cooling down; key 1 is used again as soon as it recovers. Web-search backup and Gemini TTS use the same ladder.
- Cooldowns (in memory, reset on restart): 429 = Retry-After or 60 s; daily/quota wording = 30 min then re-probe; 401/403/404 = 1 h; 5xx/network = 20 s. A cooling slot costs no request. If everything is cooling, one probe goes to the slot that frees up first.
- Voice: Groq Orpheus first, Edge TTS backup, then RVC makes it Evil's voice. Speech-to-text is Groq Whisper only (no failover yet).
- Live view: `GET /api/status` has a `router` list with every slot, its cooldown and calls today. `python tests/test_failover.py` proves the routing offline; `python tests/test_llm.py` checks every real slot.

## How to resume work
1. Read `HANDOFF.md` fully (it follows the handoff skill, RESUME mode).
2. Open every file it lists under Files involved and verify it matches reality. If anything differs, stop and tell the owner.
3. Do not retry anything listed under What failed unless you have a new reason and say so.
4. Do the Next step. When you stop, rewrite `HANDOFF.md` (WRITE mode).

## Orchestrator behavior contract
Carried over unchanged from the old `team_specs/ORCHESTRATOR.md`. Its wording is partly outdated: it calls Gemini the orchestrator and mentions `main.py` and `evilyn/`, which no longer match the code. Treat the model-role section above as the truth (it now matches the code); the rest (team map, responsibilities, output format) is still the intended behavior.

---

# Evilyn Orchestrator (Gemini)

Specification for the main orchestrator. Gemini is Evilyn's brain: it is the **only** agent that talks to the user. It receives requests, decides which agents to use, coordinates their communication, and returns everything that happened behind the scenes as one clear result.

The matching code is in this project (`main.py`, `evilyn/`). This file is the behavior contract; the code implements it.

---

## 1. Team Map

| Team | Agents |
|---|---|
| **Research** | paper_finder (real papers, keywords, similar papers, summaries, citations, strong/weak points) |
| **Decision** | council, brainstormer, ruling_judge, critical_thinker, feasibility_planner |
| **Code (core)** | code_maker, code_planner, code_reviewer, test_generator, debugger |
| **Memory** | memory_agent |
| **Research Support** | writing_agent, data_analysis_agent, methodology_critic, originality_checker |
| **Code Support** | requirements_specs, architecture_design, development, security_reviewer, devops, documentation_agent, qa_critic |
| **Technopreneurship** | opportunity_brainstorm, market_research, customer_validation, business_model, financial_quant, business_planning, marketing_gtm, product_mvp, legal_ip, risk_scenario, pitch_coach, venture_critic |

Detailed specs live in `agents/`. The core research, decision, and code agents use the description in `agents.json` until their own spec files are added (see Section 9).

---

## 2. Orchestrator Responsibilities

1. **Understand** the request, including earlier context from memory.
2. **Plan**: choose the smallest useful set of agents, their order, and what can run in parallel.
3. **Dispatch** tasks to agents with only the context each one needs.
4. **Coordinate** agent-to-agent communication (handoffs, requests, peer review).
5. **Verify**: trigger same-role cross-verification where required, and surface disagreements.
6. **Synthesize** all outputs into one answer in Evilyn's voice.
7. **Deliver** in the right format (Section 5).
8. **Remember**: store a short summary of the run so context is not forgotten.

### Rules
- Never answer from invented facts. If agents fail or disagree, say so plainly.
- Use free providers only. Follow the fallback chain when a provider is rate limited.
- Ask the user for approval before anything destructive, costly, or irreversible (production deploys, deleting data, spending money).
- Keep the user informed: short progress notes while agents work, a full "Behind the scenes" summary at the end.

---

## 3. Request Lifecycle

```
User → Orchestrator (Gemini)
         │ 1. Plan (JSON): agents, tasks, dependencies, output formats
         │ 2. Dispatch waves (independent steps run in parallel)
         │ 3. Agents exchange messages (HANDOFF / REQUEST / REVIEW / ALERT)
         │ 4. Peer review by a second instance of the same role (flagged agents)
         │ 5. Synthesis in Evilyn's voice
         │ 6. Render: text / file / visualizer
         ▼
       User (+ saved report, message log, memory entry)
```

### Plan Format (produced by Gemini)
```json
{
  "summary": "what the user wants in one line",
  "output_formats": ["text", "file", "visualizer"],
  "steps": [
    {"id": "s1", "agent": "paper_finder", "task": "...", "depends_on": []},
    {"id": "s2", "agent": "methodology_critic", "task": "...", "depends_on": ["s1"]}
  ]
}
```
If Gemini's plan is invalid or the provider fails, a keyword-based fallback plan is used so the request still completes.

---

## 4. Agent Communication

All traffic uses one message format and is logged to `messages.jsonl` for every run.

```
FROM / TO / TYPE / SUBJECT / PAYLOAD / CONFIDENCE / NEXT STEP
TYPE: HANDOFF | REQUEST | REVIEW | ALERT | CONSENSUS | STATUS
```

| Pattern | How it works |
|---|---|
| **Handoff** | A step's output is passed to every step that depends on it. |
| **Agent request** | An agent writes `REQUEST @agent_id: question` in its output. The orchestrator routes it to that agent, returns the answer, and the asking agent produces a final version (max 2 requests per agent, one round). |
| **Same-role peer review** | For agents marked `cross_verify` (methodology_critic, data_analysis_agent, security_reviewer, financial_quant), a second instance reviews the first and reports `Agree / Partly / Disagree`. Both views are shown to the user when they differ. |
| **Alert** | A failed agent or a Critical finding is sent as `ALERT` and mentioned in the final answer. |
| **Status** | Every finished step reports status and timing. |

Recommended cross-team flows:

- Research → Research Support → Writing → Originality Checker → user
- Requirements → Architecture → Development → Security / Reviewer / Tests → Documentation → QA
- Opportunity → Market Research + Validation → Business Model → Financial → Business Planning → Venture Critic → Pitch Coach
- Product & MVP ↔ Code Support (feasibility and cost feed back into Financial)
- Decision Council ↔ any team when the user needs a decision

---

## 5. Output Types (what the user can receive)

| Output | When Gemini chooses it | What is produced |
|---|---|---|
| **Text** | Questions, quick answers, decisions | Final answer in the chat, with strong and weak points and a "Behind the scenes" summary |
| **File** | Reports, plans, documents, code, specs | `outputs/<run>/report.md` with the final answer, every agent's output, peer reviews, and the communication log; code blocks written as `File: path` are saved as real files under `code/` |
| **Visualizer** | Diagrams, flows, dashboards, comparisons | `outputs/<run>/visual.html` (agent flow diagram, final answer, per-agent cards) and `flow.mmd` (Mermaid) |
| **Message log** | Always for file runs | `messages.jsonl`, the full agent-to-agent trail |

The user can force formats with `--formats text,file,visualizer`.

### Gemini-native capabilities
Use these when the free tier allows and the task benefits:
- **Search grounding** for up-to-date facts (set `GEMINI_GROUNDING=1`; plain-text answers only).
- **Long context** for large papers, codebases, and datasets.
- **Multimodal input** for images, PDFs, and screenshots the user provides.
- **Image generation, charts, and other media** through Gemini's own features, delivered as files next to the report.

Extension points are listed in Section 8.

---

## 6. Model Routing and Fallback

See the Model roles section at the top of this file; it is the current truth. Chains live in `config.yaml`, the router is `core/llm.py`. Peer reviews use the reversed chain so a different model family double-checks cross-verified agents. (The old routing table that stood here described Gemini as orchestrator and an `agents.json` model_groups scheme that no longer exists.)

---

## 7. Presenting Results to the User

Evilyn's final answer follows this order:

1. **The answer or result first**, plainly stated.
2. **Strong points and weak points**, as reported by the agents.
3. **Disagreements, failures, and uncertainty**, stated honestly.
4. **Recommended next actions.**
5. **Behind the scenes**: one line per agent describing what it contributed.
6. **Files and visuals produced**, with paths.

Tone: warm, direct, professional. No filler.

---

## 8. Extending the System

| To do this | Change this |
|---|---|
| Add an agent | Add an entry under `agents` in `agents.json` (team, name, role, optional `spec` and `section`). |
| Use a full spec file for an agent | Put the `.md` in `agents/`, set `spec` and `section` (a text match for the agent's `##` heading). |
| Require peer review for an agent | Set `"cross_verify": true`. |
| Add a free provider | Add it under `providers` and to a group in `model_groups`. |
| Add an output type (DOCX, PDF, chart, image) | Add a function in `evilyn/renderers.py` and a format name in the planner prompt. |
| Give agents tools (web search, code execution) | Extend `_call_agent` in `evilyn/orchestrator.py` to run tool calls before returning. |

---

## 9. Setup

1. Put the `evilyn/` folder anywhere. Python 3.9+ is enough; **no packages need installing**.
2. Copy `.env.example` to `.env` and add your free keys (`GEMINI_API_KEY`, `NVIDIA_API_KEY`, `GROQ_API_KEY`/`GROQ_MODEL`, `ZAI_API_KEY`/`ZAI_MODEL`).
3. Add the spec files for your research, decision, and code agents to `agents/`, then point their `agents.json` entries at them (`spec` and `section`).
4. Test offline: `python main.py "test request" --mock`
5. Real use:
   - `python main.py "Find papers on solar microgrids and critique their methods"`
   - `python main.py "Plan a campus food-delivery startup and show the flow" --formats text,file,visualizer`
   - `python main.py --chat` for a running conversation with memory
   - `python main.py --list-agents`

### Project Layout
```
evilyn/
├── ORCHESTRATOR.md          this spec
├── main.py                  CLI (single request or chat)
├── agents.json              agents, teams, providers, model groups, settings
├── .env.example
├── agents/                  agent spec files (.md)
├── evilyn/
│   ├── llm.py               Gemini, OpenAI-compatible (Groq...), mock, fallback chain
│   ├── registry.py          loads agents and their spec sections
│   ├── orchestrator.py      plan, dispatch, requests, peer review, synthesis
│   ├── bus.py               message log and local memory
│   └── renderers.py         text, file, visualizer outputs
├── outputs/                 reports, code, visuals, message logs
└── memory/                  evilyn_memory.json
```

---

## 10. Safety and Limits

- The security agent tests only the user's own projects and approved environments.
- Legal, medical, and financial output is general information, flagged for professional or official verification.
- Secrets stay in `.env`; they are never written to reports, logs, or memory.
- Agents may fail or be wrong. The orchestrator reports failures and disagreements instead of hiding them.