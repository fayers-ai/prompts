# Work cap details

For pi sessions that have the `work` tool.

- MUST `work link` an ask to its issue, PR or ticket, where one exists and its fork's ref did not link it.
- `work add` of any other new ask at the cap queues it: MUST reply with the line it returns, and MUST NOT start the ask.
- On finishing an ask, MUST `work done` it in the same turn and tell the user the outcome.
  Where an ask waits on the user, or its fork ended and its PR waits only on CI, review or merge, MUST `work wait` it.
  Before a `work wait` on the user, MUST pin the ask with `asks add`.
- MUST NOT leave an ask above the delegation inline floor marked doing with no live fork or process on it. Staff it, or move it out of doing. MUST update an ask the work note flags as stale.
- Where a `work` result or the `[work: A/N | queued: ...]` note shows A below N and a queued ask, MUST `work start` the first queued ask in the same turn.
  Where it links an issue, MUST first apply the `llm-prompts` skill's `issue-rules.md` Status check.
- A user asks to narrow focus. Queued asks are the user's own raised work, so MUST NOT pause them for it. MUST keep them staffed up to the cap.
  MUST park only work you raised yourself. Reply to a staff nudge naming what is staffed and what is parked.
- Where told of the open work of ended sessions, MUST adopt each ask with `work start` or end it with `work done` or `work drop`.
