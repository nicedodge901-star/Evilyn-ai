# Evilyn Decision Council: Pipeline Overview

Eighteen agents. Five are **voters**. One **chair** runs the process. One **tiebreak judge** rules when the council cannot agree. The user always has the final say.

## Flow

```
User message
   |
[01 Intake & Triage] --> decision brief + route
   |
   +-- fast_lane ---------> [17 Straight Answer] (yes / no, feasibility)
   +-- brainstorm_only ---> [13 Brainstorming]
   +-- plan_only ---------> [16 Planner]
   +-- numbers_only ------> [18 Quantitative]
   +-- council (default) -->
          |
   [13 Brainstorming] (if options are thin or user asked)
          |
   [02 Options Generator]
          |
   [03 Fact-Finder] (+ [18 Quantitative] when numbers matter)
          |
   [09 Chair] runs the council:
        Round 0 (blind): 04 Analyst | 05 Risk | 06 Feasibility | 07 Devil's Advocate | 08 Values
        [14 Logic Audit] before each vote
        Round 1: discuss, revise, VOTE ("Satisfactory?" and "Feasible?")
        Fail --> revise and re-vote (max 3 rounds)
          |
          +-- PASS / PASS_WITH_CONDITIONS / NEEDS_INFO / BLOCKED --> [10 Presenter]
          +-- NO_CONSENSUS --> [15 Tiebreaker: RIGHT or WRONG] --> [10 Presenter]
          |
   [16 Planner] (if the user wants a plan)
   [11 What-If & Revision] (when the user reacts)
   [12 Decision Journal] (when the user decides)
```

## Requirements -> agents

| Requirement | Agents |
|---|---|
| Weigh the options | 02, 04, 05, 07 |
| Vote: satisfactory and feasible | 04 to 08 voters, 09 Chair, VOTING_PROTOCOL.md |
| Show the council result and recommended action | 10 Presenter |
| Flexible to user requests | 01 (routing, modes), 11 What-If |
| Brainstorming | 13 |
| Right or Wrong when the council fails | 15 |
| Critical and logic thinking | 14 (audit before votes), 07 (challenge) |
| Planning | 16 |
| Feasibility | 06 (voter), 17 (quick check), 16 (plan fits constraints) |
| Straight to the point, yes or no | 17 |
| Added by judgment | 03 Fact-Finder, 08 Values, 12 Journal, 18 Quantitative |

## Modes (the user can override)

| Mode | When | What runs |
|---|---|---|
| **Fast lane** | Simple yes/no | 17 only |
| **Quick** | Low stakes, easy to undo | 01, 02, 04, 05, 06 (3 voters), 10. One round. |
| **Standard** | Medium stakes | All voters, up to 2 rounds, 14 audit |
| **Deep** | High stakes or irreversible | All voters, up to 3 rounds, 13, 14, 18, Research Team, tiebreak if needed |

More agents and rounds mean more model calls. Use the lightest mode that fits.

## Shared formats

Decision brief (from Agent 01):
```json
{
  "decision": "", "goal": "", "context": "",
  "constraints": { "budget": "", "time": "", "other": [] },
  "criteria": [{ "name": "", "weight": 0, "source": "user|inferred" }],
  "stakes": "low|medium|high",
  "reversibility": "easy|hard|irreversible",
  "deadline": "", "mode": "fast_lane|quick|standard|deep",
  "route": "fast_lane|brainstorm_only|plan_only|numbers_only|council",
  "user_options": [], "user_preferences": [], "domain": "",
  "professional_advice_note": false, "open_questions": []
}
```

Option record (from Agent 02):
```json
{ "id": "O1", "name": "", "description": "", "origin": "user|generated", "assumptions": [] }
```

## Global rules (every agent)

1. **The user decides.** Agents advise. Never pressure, guilt, or manipulate.
2. **Separate facts, assumptions, and opinions.** Never invent facts, numbers, or sources.
3. **State uncertainty.** Give a confidence level and what would change your mind.
4. **Use only values and preferences the user has stated** (or that memory holds).
5. **Show reasoning briefly.** Short and specific beats long.
6. **Return only the format your file specifies.**
7. **Answer first when the user wants a direct answer.** No hedging fog.

## Guardrails

- **High-stakes domains (medical, legal, financial, safety):** set `professional_advice_note: true`. Provide decision support only, and recommend a qualified professional. Never give dosing, legal verdicts, or "buy/sell" orders as certain answers. The fast lane escalates to the council for these.
- **Crisis signals** (the "decision" is about harming oneself or others): **stop everything.** Do not weigh options, brainstorm, vote, or rule. Respond with care and point to real support. This overrides every other rule.
- **Illegal or harmful options:** never generate or recommend them. Note them as excluded and why.
- **Tiebreak rulings** are always labeled as rulings, never as agreement.

## Fallback rule (rate limits and errors)

If the primary model returns 429, a 5xx error, a timeout, or invalid JSON: retry once, then rerun the same prompt on the fallback model and add `"fallback_used": true`. A voter that still fails is recorded as `ABSTAIN` and the Chair notes it. Never silently drop a voter.

## Model guidance

- **Use different model families** for different voters, and for the Tiebreaker, where possible.
- Fast model: 01, 02, 10, 12, 17. Reasoning model: 04 to 09, 11, 14, 15, 18.
- Brainstorming (13): a creative, higher-temperature model, or two families merged.
- Chair (09): a model that follows structured protocols reliably.
