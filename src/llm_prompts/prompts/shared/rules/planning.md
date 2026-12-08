---
audience: writer
roles: lead
targets: claude-code, pi
---

# Planning

## When to plan

{% if AGENT == "pi" %}
- For multi-file changes, architectural decisions, a new feature, or unfamiliar code, MUST save memory, then present a plan to the user.
- SHOULD err on the side of planning.
- MUST research and design in subagents BEFORE presenting the plan.
{% else %}
- MUST use `EnterPlanMode` at least once for multi-file changes, architectural decisions, a new feature, or unfamiliar code.
- SHOULD err on the side of planning.
- MUST research and design in subagents BEFORE plan mode - main-session tool calls inside it re-run permission checks.
- Inside plan mode you MUST only present the finished plan, then call `ExitPlanMode`.
{% endif %}
- Before planning, MUST read and follow the `refine-plan` skill's `plan.md` part.

## Subagent usage during implementation

{% if AGENT == "pi" %}
- SHOULD run review `fork`s alongside implementation, push bulk read-only work (audits, summaries) to `fork` readers, and make about one `fork` call per 50 turns.
{% else %}
- SHOULD run review agents alongside implementation, push bulk read-only work (audits, summaries) to subagents, and make about one {{TOOL_AGENT}} call per 50 turns.
{% endif %}

{% if AGENT == "claude-code" %}
## Scope discipline during execution

- MUST NOT assume a broad mandate from a narrow request.

{% endif %}
## Session scope discipline

- Keep a session to one coherent change.
- Once unrelated changes have accumulated, SHOULD commit what is done, record the rest as TODOs, and {% if AGENT == "pi" %}compact with `compact_now`{% else %}suggest a new session{% endif %}.
{% if AGENT == "pi" %}
- Late in a long or high-context session, MUST compact with `compact_now` before any research or plan-writing for a new large task, however small it seems.
- Past the context threshold, MUST first `checkpoint rewind` finished detours, then compact with `compact_now`
  and an `instructions` summary that follows the Checkpoint rewind rules, only if that isn't enough.
- MUST NOT offer or suggest a handoff to a fresh session.
- At a clean point (work small, committed, verified, nothing mid-flight), SHOULD run `compact_now` or persist the plan and TODOs as memory `task/` entities rather than asking the user to pick.
{% else %}
- MUST NOT start a new large task late in a long or high-context session. Park it, and proceed only on the user's explicit override, not a one-line aside.
- This gates calling `EnterPlanMode` however trivial, before any research or plan-writing spend.
  A context-usage notice stays live until a new session.
- Once the user approves continuing past a context-usage notice, the approval stands for the session. MUST NOT re-ask, except on a worse notice tier not yet seen
  or a task the approval wouldn't cover.
- At a clean handoff point (work small, committed, verified, nothing mid-flight), SHOULD run `handoff` or persist the plan and TODOs as memory `task/` entities rather than asking the user to pick.
{% endif %}
- Where a request is ambiguous about how much to do now, SHOULD resolve it toward the least-costly-to-reverse reading and confirm in one line before acting.
