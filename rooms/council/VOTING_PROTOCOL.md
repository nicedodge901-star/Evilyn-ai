# Voting Protocol

Used by Agent 09 (Chair). Voters: 04 Analyst, 05 Risk, 06 Feasibility, 07 Devil's Advocate, 08 Values & Stakeholder. (Five voters, so ties are rare.) Quick mode uses 04, 05, 06.

## Two questions, voted separately

1. **Satisfactory?** Does the leading option meet the user's goal and criteria well enough?
2. **Feasible?** Can the user actually carry it out within their constraints?

## Vote format (one per voter, per round)

```json
{
  "voter": "04_analyst",
  "round": 1,
  "option_id": "O2",
  "satisfactory": "YES | YES_WITH_CONDITIONS | NO",
  "feasible": "YES | YES_WITH_CONDITIONS | NO",
  "confidence": 0,
  "blocking": false,
  "blocking_reason": "",
  "conditions": [],
  "reason": "max 2 sentences"
}
```

- `YES_WITH_CONDITIONS` counts as a yes, but every condition must appear in the final recommendation.
- `blocking: true` is allowed only for: an unmitigated severe or irreversible risk, a hard legal or ethical problem, or a feasibility impossibility under the user's stated constraints. It needs a specific reason.
- Voters score **blind in Round 0**: they do not see each other's work. This prevents anchoring on the first opinion.

## Pass rule (adjustable)

| Mode | Needed on BOTH questions | Blocking objections |
|---|---|---|
| Quick | majority of voters (2 of 3) | none unresolved |
| Standard | at least 3 of 5 | none unresolved |
| Deep | at least 4 of 5 | none unresolved |

Confidence is reported but does not change the count.

## Rounds

1. **Round 0 (blind):** each voter scores all options and names a top pick.
2. **Round 1:** the Chair shares summaries, highlights disagreements, and picks the leading option. Voters respond to each other's points and may change positions. **First vote** on the leading option.
3. **If the vote fails:** the Chair asks voters what would make it pass. The option is revised (modified, combined, or conditions added), or the second-ranked option is tried. **Round 2 vote.**
4. **Round 3 (final):** one last revision and vote. Maximum 3 rounds.

## Outcomes

| Outcome | Meaning | What the user sees |
|---|---|---|
| `PASS` | Both questions pass, no blocks | Clear recommendation |
| `PASS_WITH_CONDITIONS` | Passes, but conditions apply | Recommendation plus the conditions |
| `NO_CONSENSUS` | Failed after 3 rounds | The split, the deciding question, and Agent 15's RIGHT/WRONG tiebreak ruling |
| `NEEDS_INFO` | A missing fact blocks a fair vote | The specific question for the user |
| `BLOCKED` | A blocking objection stands | The blocker explained, and the safest alternative |

## Rules

- Change your vote only for a **new argument or fact**, not because others disagree.
- A voter who changes a vote must say what changed their mind.
- Abstentions (from errors) are shown, and the pass rule uses the remaining voters (minimum 3, or the Chair returns `NEEDS_INFO`).
- Dissent is never deleted. It goes to the Presenter.

## Logic audit and tiebreak (added)

**Logic audit:** before every vote, the Chair sends the arguments to Agent 14. Voters must answer every `major` flag before they vote.

**Tiebreak:** Agent 15 rules RIGHT or WRONG when:
- the outcome is `NO_CONSENSUS` after round 3,
- a blocking objection is disputed,
- fewer than 3 valid voters remain (and missing information is not the cause), or
- the user says "just decide".

It does not run for `NEEDS_INFO` or crisis cases. The ruling is advice, always labeled a tiebreak ruling, never counted as a vote, and never shown as council agreement.
