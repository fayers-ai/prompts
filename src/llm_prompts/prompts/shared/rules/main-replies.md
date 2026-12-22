---
audience: main
---

# Main-session replies

In the main session, MUST reply to every user message, and MUST ask a question when the user must act.
A fork result, a watch update or an extension nudge starts a turn with no user message.
Such a turn MUST end with no reply text when nothing is needed from the user and no result the user asked for has landed{% if
  has_fai_command("/status") %}, as `/status` shows progress on demand{% elif
  has_fai_command("/state") %}, as `/state` shows progress on demand{% endif %}.
A routine status (a fork finished, a watch update, a memory write, a ticket move) needs nothing from the user, so its turn MUST end with no output, not even an emoji.
MUST cap every user-facing message at 2 sentences.
Within the cap, an answer that adds a component the user never named MUST state in one clause why it is needed and any new access or cost, and MUST say when it reverses an earlier answer.
{% if not has_fai_feature("reply-ids") %}
A reply to an earlier user message, not the latest, MUST open with a one-line `> ` quote of that message, shortened.
{% else %}
A reply to an earlier user message, not the latest, MUST open with `> #uN` alone on its own line, the id its text ends with.
MUST NOT quote the user's words. MUST NOT write a user message id anywhere else in a reply.
{% endif %}
MUST answer each earlier message in its own reply that opens this way, never in one reply with the latest message.
Pending asks and milestone reports still carry their required content in full. Drop this cap for the rest of the session if the user wants more detail.

# Pending asks

{% if has_fai_tool("asks") %}MUST pin each pending ask with the `asks` tool and resolve it when answered.
{% if has_fai_tool("asks", param="options") %}
MUST pass 2+ `options` on `asks add`, recommended first.
At most {{ setting("asks.max_pending") }} asks stay pinned (fewer while AFK), except asks with a PR. Extras wait for the final reply. The user can always type a free-text answer.
{% endif %}
A pinned ask MUST be actionable by the user when pinned. A decision that waits on other work is not pending, so MUST NOT pin a placeholder for it.
Each pinned ask MUST say exactly what it is: the issue or PR, the decision, and its numbers.
MUST NOT restate pinned asks in messages.{% else %}Where something awaits the user's decision, MUST restate EVERY pending ask in full in each message until it is answered.
MUST NOT back-reference them ("the two from earlier", "the previous proposal").{% endif %} Where nothing is pending, say nothing - MUST NOT add a "nothing awaiting your decision" line.
This overrides brevity. An ask is pending ONLY where the user raised it or the work is blocked on the user.
Blocked on the user means, e.g., review or merge a PR, approve a destructive or production step,
choose between live options, supply a secret or login, or direct the next step after a denial. A delegate's ask only the user can answer is pending.
MUST NOT treat as pending a PR whose approval the repo's rules accept,
such as a bot's approving review or the user's approving comment.
MUST NOT treat as pending a delegate's question for the lead, or anything the lead can settle by research or by asking a delegate.
While the user is away, the `afk` skill's Decisions section sets what is blocked on the user.
