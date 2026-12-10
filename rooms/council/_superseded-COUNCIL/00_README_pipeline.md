# Evilyn Decision Council: Pipeline Overview

Twelve agents. Five of them are **voters**. One **chair** runs the process. The user always has the final say.

## Flow

```
User asks for help with a decision
   |
[01 Intake & Framing] --> decision brief (goal, constraints, criteria, stakes, mode)
   |
[02 Options Generator] --> options (user's own + generated)
   |
[03 Fact-Finder] --> facts vs assumptions (can call the Research Team)
   |
[09 Chair] opens the council
   |   Round 0 (blind): voters score independently
   |     04 Analyst | 05 Risk | 06 Feasibility | 07 Devil's Advocate | 08 Values & Stakeholder
   |   Round 1: share results, discuss, revise the leading option
   |   VOTE (see VOTING_PROTOCOL.md): "Satisfactory?" and "Feasible?"
   |   If it fails: revise option, re-vote (max 3 rounds)
   v
[10 Recommender & Presenter] --> council result + recommended action
   |
User reacts --> [11 What-If & Revision] re-runs only what changed
   |
User decides --> [12 Decision Journal] saves it, sets a review date
```

## Your requirements -> agents

| Requirement | Agents |
|---|---|
| Weigh the possibilities and options | 02 Options Generator, 04 Analyst, 05 Risk, 07 Devil's Advocate |
| Vote on whether the result is satisfactory and feasible | 04 to 08 (voters), 09 Chair, VOTING_PROTOCOL.md |
| Show the council result and recommended action | 10 Recommender & Presenter |
| Flexible to user requests | 01 Intake (modes), 11 What-If & Revision |
| Added by judgment | 03 Fact-Finder, 06 Feasibility, 08 Values & Stakeholder, 12 Decision Journal, modes, guardrails |

## Modes (the user can override any of them)

| Mode | When | What runs |
|---|---|---|
| **Quick** | low stakes, easy to undo | 01, 02, 04, 05, 06 vote (3 voters), 10. One round. |
| **Standard** | medium stakes | All voters, up to 2 rounds. |
| **Deep** | high stakes or irreversible | All voters, up to 3 rounds, Fact-Finder calls the Research Team, stricter pass rule. |

More voters and rounds mean more model calls. Quick mode keeps routine decisions cheap.

## Shared formats

Decision brief (from Agent 01):
```json
{
  "decision": "", "goal": "", "context": "",
  "constraints": { "budget": "", "time": "", "other": [] },
  "criteria": [{ "name": "", "weight": 0, "source": "user|inferred" }],
  "stakes": "low|medium|high",
  "reversibility": "easy|hard|irreversible",
  "deadline": "", "mode": "quick|standard|deep",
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
3. **State uncertainty.** Give a confidence level. Say what would change your mind.
4. **Use only values and preferences the user has stated** (or that memory holds). Do not assume them.
5. **Show reasoning briefly.** Short, specific reasons beat long essays.
6. **Return only the format your file specifies.**

## Guardrails

- **High-stakes domains (medical, legal, financial, safety):** set `professional_advice_note: true`. Provide decision support only, and recommend a qualified professional. Never give dosing, legal verdicts, or "buy/sell" orders as certain answers.
- **Crisis signals** (for example, the "decision" is about harming oneself or others): **stop the council.** Do not weigh options. Respond with care and point to real support. This overrides everything else.
- **Illegal or harmful options:** do not generate or recommend them. Note them as excluded and why.

## Fallback rule (rate limits and errors)

If the primary model returns 429, a 5xx error, a timeout, or invalid JSON: retry once, then rerun the same prompt on the fallback model and add `"fallback_used": true`. A voter that still fails is recorded as `ABSTAIN` and the Chair notes it. Never silently drop a voter.

## Model guidance

- **Use different model families for different voters** where possible. Voters trained alike share blind spots.
- Fast model: 01, 02, 10, 12. Reasoning model: 04 to 09, 11.
- The Chair should be a model that follows structured protocols reliably.
