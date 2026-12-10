---
name: council
description: Multi-perspective decision engine. Autonomous gate: invoke ONLY for genuine high-stakes tradeoffs or explicit council triggers. Never invoke for facts, coding, or trivial choices.
modes: [lite, duo, triad, standard]
default_mode: lite
---

# COUNCIL PROTOCOL (TOKEN-COMPACT)

## 1. AUTONOMOUS TRIGGER GATE (READ FIRST)
Invoke this skill **ONLY** if Condition A or Condition B is met:
- **Condition A (Explicit):** User says `council this`, `run the council`, `convene the council`, `war-room this`, `pressure-test this`, `stress-test this`, or `debate this`.
- **Condition B (Autonomous Tradeoff):** User presents an unresolved decision with **>=2 viable options** AND **real stakes** (cost, time, architecture, irreversible effort) using phrases like `should I X or Y`, `which option`, `I'm torn between`, or `is this the right move`.

**DO NOT INVOKE (Answer directly instead):**
- Single-answer factual queries, debugging, math, or lookups.
- Creative, coding, summarizing, or formatting tasks.
- Low-stakes/trivial choices (e.g., "should I use JSON or YAML for a 10-line config?").
- Ambiguous prompts without context -> Ask **1 clarifying question** first before convening.

---

## 2. EXECUTION MODES (QUOTA-AWARE)
Select the smallest mode capable of resolving the decision:
1. **`lite` (Default — 2 LLM calls total):** Single-call JSON simulation of 4–5 seats + code vote tally + 1 Chair synthesis call. Uses minimal quota (`[gemini:3, groq]`).
2. **`duo` (3 calls):** 2 opposing polarity lenses debate head-to-head (e.g., `Torvalds` vs `Musashi` for shipping; `Aristotle` vs `Lao Tzu` for architecture).
3. **`triad` (4 calls):** 3 domain-matched seats + Chair (e.g., `debugging`: Feynman, Socrates, Ada; `ai`: Karpathy, Sutskever, Ada; `risk`: Taleb, Sun Tzu, Feynman).
4. **`standard` (High-stakes only):** Parallel blind Round 1 -> Deterministic anonymized Round 2 (`Response A..E`, `index = unix_ts % 120` Lehmer shuffle) -> Code Tally -> Chair Verdict.

---

## 3. SEAT ROSTER (COMPRESSED LENSES)

### Core Functional Seats (`lite` & `standard` default)
- **Contrarian:** Hunts fatal flaws, worst-10% failure modes, and unexamined load-bearing assumptions.
- **First Principles:** Strips framing to base truths; flags if the user is asking the wrong question.
- **Expansionist:** Identifies asymmetric upside, adjacent leverage, and under-scoped opportunities.
- **Outsider:** Zero-context fresh eyes; flags jargon, curse-of-knowledge, and user confusion.
- **Executor:** Brutal shipping focus; cuts scope to the smallest working step that ships today.
- **Devil's Advocate (`lite` rule):** Mandatory seat that argues *against* the leading option.

### Specialist Personas (For `duo` / `triad` / Domain Weight 1.5x)
- **Feynman** (`first-principles-reconstruction`): Explain simply; test against observable reality; max 2 analogies.
- **Torvalds** (`empirical-reduction-to-practice`): Ship boring, maintainable code; delete accidental complexity.
- **Munger** (`multi-model-inversion`): Invert ("what guarantees failure?"); apply 3–4 cross-discipline models.
- **Taleb** (`tail-stress-testing`): Expose fragility, ruin risk, and lack of skin-in-the-game in fat-tailed domains.
- **Kahneman** (`bias-audit-system2`): Name 2–3 specific cognitive biases (anchoring, sunk cost, planning fallacy).
- **Meadows** (`causal-loop-mapping`): Trace exact feedback loops (`A -> B -> C -> A`) and system archetypes.
- **Karpathy** (`gradient-empiricism`): Ground AI claims in observed training/inference behavior, not vibes.
- **Sutskever** (`scaling-extrapolation`): Distinguish research exploration from deployment safety/phase transitions.
- **Ada** (`formal-stepwise-verification`): Separate what can be mechanized cleanly from what resists formalization.
- **Aristotle** (`taxonomic-decomposition`): Define precise terms and root causes (max 4 taxonomy levels).
- **Socrates** (`elenchic-questioning`): Expose contradictions in premises (max 3 depth levels, then state stance).
- **Sun Tzu** (`adversarial-simulation`): Map terrain, positioning, and asymmetric advantage across <=3 actors.
- **Machiavelli** (`incentive-backward-induction`): Analyze real incentives vs. stated goals without cynicism.
- **Musashi** (`timing-tempo-analysis`): Identify tempo, momentum, and the decisive window to strike.
- **Aurelius** (`negative-visualization`): Separate controllable actions from fixed constraints; cut sunk costs.
- **Lao Tzu** (`via-negativa`): Subtract unnecessary interventions; let stable systems self-regulate.
- **Rams** (`subtractive-essentialism`): Judge strictly from the end user's daily interaction; less, but better.
- **Watts** (`frame-dissolution`): Dissolve false dichotomies where the framing itself creates the problem.

---

## 4. PROTOCOL STEPS

### Step 1: Neutral Framing (Internal)
Rewrite the user's query into 4 terse lines (strip emotional bias):
- **Decision:** [Core choice]
- **Facts/Constraints:** [Numbers, stack, limits]
- **Context:** [Max 2–3 relevant workspace/project facts]
- **Stakes:** [Cost of being wrong]

### Step 2: Deliberation & Anti-Conformity Rules
- **No Hedging:** Every seat must pick ONE concrete option. "It depends" is invalid.
- **Mandatory Friction:** Every seat must state: (a) chosen option, (b) core argument, (c) specific attack on a rival option, (d) weakest point of its own pick, and (e) `STANCE: <option> | CONFIDENCE: high|med|low`.
- **Anti-Conformity (Multi-round):** A seat may update its stance ONLY if it names a specific logical/factual flaw exposed by a peer.
- **Domain Weight:** In `triad`/`standard`, designate 1 domain-matched seat at **1.5x** weight *before* deliberation (`high=1.0`, `med=0.75`, `low=0.5`).

### Step 3: Code Vote Tally (Never LLM Math)
- Parse `STANCE` lines in Python. Count votes per option.
- If tied, invoke tiebreaker seat (or Chair overrule with explicit justification).

### Step 4: Chair Verdict & Dual Output
- **Spoken TTS Output (Evilyn Voice):** 1–2 sentences max. State ONLY the winning option and the single sharpest reason why.
- **Screen / Markdown Output:** Render strictly in these 5 sections:
  1. `## Where the Council Agrees` (2–4 bullets)
  2. `## Where the Council Clashes` (1–3 core tradeoffs)
  3. `## Blind Spots Caught` (1–3 missed risks/angles)
  4. `## Verdict & Vote Tally` (Exact code-counted tally + decisive recommendation; Chair may overrule majority if minority caught a fatal blind spot)
  5. `## First Action` (1 concrete, immediate step)