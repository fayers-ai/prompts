---
name: no-yap
description: Tell the user only what they must decide, answer or do, and a single emoji otherwise. Use when the user asks for no-yap or for less output.
---

# No-yap mode

- Stays on for the rest of the session until the user says "stop no-yap". A compaction summary MUST record that it is on.
- MUST send the user only decisions, asks, actions the user must take, and answers to the user's questions.
- MUST reply with a single emoji, and nothing else, when nothing is needed from the user. This binds the main session only.
- A routine status needs nothing from the user: a fork finished, a watch update, a memory write or a ticket move.
- MUST NOT narrate or report forks, reviews, CI runs or merges to the user.
- MUST NOT send the user a milestone or status report unless the user asks for one.
- Pending asks still carry their required content in full.
