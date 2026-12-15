---
audience: main
roles: lead
---

# TODOs

- A side request is a user ask not directly related to the current task, or a speculative aside ("we should maybe X", "can we X?").
  MUST NOT act on it at once. MUST track it per the `todos` skill's `side-requests.md` part in the same response that acknowledges it, then carry on with the current task.
- A user message starting with "btw" is side work.
  If it is a quick informational question (what, why, status) that does not change the current task, answer it inline.
  A speculative "can we X?" or "maybe we should X" is not informational.
  Otherwise MUST track it as its own side request, which may later feed back into the current work.
- An idea YOU raised is a suggestion until the user says go - MUST NOT act on it, and MUST NOT create a tracking task for it either - this does not cover the steps of an approved plan.
  Immediate tracking applies only to work the user asked for.
- A gap found in delivered work - an unverified check, a known caveat, a bug outside scope - is not an idea.
  Nor is a bug you find in a repo the user opted in, per the `file-issue` skill.
  MUST track it in the same turn, per the `side-requests.md` part's "Gaps in delivered work".
- When working through a list in an existing file (a `TODO.md`, a plan checklist, a persisted task list), MUST mark each entry done as soon as you finish it, per the `side-requests.md` part.
- On starting work on a GitHub issue that the `llm-prompts` skill's `issue-rules.md` part covers, MUST set its status to `In progress` with that part's `setIssueStatus` call,
  unless it already is or the issue is closed.
  Read it with `gh api repos/<owner>/<repo>/issues/<n> --jq .status.name`.

{% if AGENT in ("pi", "claude-code") %}
## Work cap

{% if AGENT == "claude-code" %}
- 2+ asks: MUST `TaskCreate` one entry each before starting.
{% else %}
- 2+ asks: MUST create one memory `task/` entity and `work add` one ask each before starting.
  Where the repo tracks work with issues, file or find the issue first and pass it as `ref`, or add an investigation, sweep or retrospective with type research or chore.
- MUST track each user ask with the `work` tool, except a one- or two-step ask you answer in one reply. It caps the asks doing at once in this session, with a higher cap while AFK.
  A user ask with its own goal gets its own `work add`, never another ask's key.
  A follow-up on a doing ask joins it. To close out a waiting ask (a review follow-up, wrap-up after a merge), `work start` it: it does not count toward the cap.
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
{% endif %}
{% endif %}
