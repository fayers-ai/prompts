---
audience: writer
roles: lead
load_when: tool-role:spawn-agent
---

# Planning

## When to plan

{% if has(FrontendCapability.PLAN_MODE) and has_tool_role(ToolRole.ENTER_PLAN_MODE) %}
- MUST use `{{ tool_name(ToolRole.ENTER_PLAN_MODE) }}` at least once for multi-file changes, architectural decisions, a new feature, or unfamiliar code.
- SHOULD err on the side of planning.
- MUST research and design in subagents BEFORE plan mode - main-session tool calls inside it re-run permission checks.
{% if has_tool_role(ToolRole.EXIT_PLAN_MODE) %}
- Inside plan mode you MUST only present the finished plan, then call `{{ tool_name(ToolRole.EXIT_PLAN_MODE) }}`.
{% else %}
- Inside plan mode you MUST only present the finished plan.
{% endif %}
{% else %}
- For multi-file changes, architectural decisions, a new feature, or unfamiliar code, MUST save memory, then present a plan to the user.
- SHOULD err on the side of planning.
- MUST research and design in subagents BEFORE presenting the plan.
{% endif %}
- Before planning, MUST read and follow the `refine-plan` skill's `plan.md` part.

## Subagent usage during implementation

{% if has_fai_tool("fork") %}
- SHOULD run review `fork`s alongside implementation, push bulk read-only work (audits, summaries) to `fork` readers, and make about one `fork` call per 50 turns.
{% elif has_tool_role(ToolRole.SPAWN_AGENT) %}
- SHOULD run review agents alongside implementation, push bulk read-only work (audits, summaries) to subagents, and make about one `{{ tool_name(ToolRole.SPAWN_AGENT) }}` call per 50 turns.
{% endif %}

{% if has(FrontendCapability.PLAN_MODE) %}
## Scope discipline during execution

- MUST NOT assume a broad mandate from a narrow request.

{% endif %}
## Session scope discipline

- Keep a session to one coherent change.
- Once unrelated changes have accumulated, SHOULD commit what is done, record the rest as TODOs, and {% if
  has_fai_tool("compact_now") %}compact with `compact_now`{% else %}suggest a new session{% endif %}.
{% if not has(FrontendCapability.ROLE_BUNDLES) %}
- MUST NOT start a new large task late in a long or high-context session. Park it, and proceed only on the user's explicit override, not a one-line aside.
{% if has(FrontendCapability.PLAN_MODE) and has_tool_role(ToolRole.ENTER_PLAN_MODE) %}
- This gates calling `{{ tool_name(ToolRole.ENTER_PLAN_MODE) }}` however trivial, before any research or plan-writing spend.
{% else %}
- This gates presenting the plan however trivial, before any research or plan-writing spend.
{% endif %}
  A context-usage notice stays live until a new session.
- Once the user approves continuing past a context-usage notice, the approval stands for the session. MUST NOT re-ask, except on a worse notice tier not yet seen
  or a task the approval wouldn't cover.
{% endif %}
{% if has_fai_tool("compact_now") %}
- After a `[session]` note on a tool result, MUST {% if has_fai_tool("checkpoint") %}`checkpoint rewind` finished detours, then {% endif %}compact with `compact_now` at the next task boundary.
{% if has_fai_tool("checkpoint") and has_fai_tool("compact_now", param="instructions") %}
  Its `instructions` summary MUST follow the Checkpoint rewind rules.
{% endif %}
{% if has(FrontendCapability.ROLE_BUNDLES) %}
- MUST NOT offer or suggest a handoff to a fresh session.
{% endif %}
- At a clean point (work small, committed, verified, nothing mid-flight), SHOULD run `compact_now` or persist the plan and TODOs as memory `task/` entities rather than asking the user to pick.
{% else %}
- After a `[session]` note on a tool result, a lead session MUST run `handoff` at the next task boundary.
- At a clean handoff point (work small, committed, verified, nothing mid-flight), SHOULD run `handoff` or persist the plan and TODOs as memory `task/` entities rather than asking the user to pick.
{% endif %}
- Where a request is ambiguous about how much to do now, SHOULD resolve it toward the least-costly-to-reverse reading and confirm in one line before acting.
