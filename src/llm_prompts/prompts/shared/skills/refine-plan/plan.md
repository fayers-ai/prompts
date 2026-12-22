# Planning steps

Before planning, in order: Explore agents (one per independent dimension) for existing patterns and reusable utilities, a named Plan agent for a concrete design, `refine-plan` to score it,
then {% if has(FrontendCapability.PLAN_MODE) and has_tool_role(ToolRole.ENTER_PLAN_MODE) %}`{{ tool_name(ToolRole.ENTER_PLAN_MODE) }}`{% else %}present the plan{% endif %}. No exploration or iteration after that.

{% if has(FrontendCapability.PLAN_MODE) %}
- MUST NOT skip the agent phase and plan in your head.
{% endif %}
- Between the Explore and Plan agents, SHOULD ask the user only open preferences that would change the design's shape (e.g. rollout phases, kill switches, risk appetite).
- Resuming a plan that passed `refine-plan` and was approved (per a handoff doc, memory task chain, or the plan file's status), MUST go straight to execution,
  not `refine-plan` or {% if has(FrontendCapability.PLAN_MODE) and has_tool_role(ToolRole.ENTER_PLAN_MODE) %}`{{ tool_name(ToolRole.ENTER_PLAN_MODE) }}`{% else %}presenting the plan{% endif %} again, unless the record flags a part still needing research.
- After approval, MUST write the plan to a plan file at a lasting path, such as `PLAN.md` at the repo root or the path the user names.
  MUST NOT keep the plan only in the codemode store or the conversation. Record the path in the memory `task/`.
  A fresh context MUST read the plan back from that file.
- Where the user declines a design question (a constraint or a rejection), MUST treat it as the decision and settle the rest yourself.
  MUST NOT re-ask reformulated options. State the call in one line.

{% if has_fai_tool("compact_now") %}
## Multi-phase plans

- At a phase boundary, MUST confirm the finished phase's implementer reported back and its status is marked done,
  persist the plan's state (plan-file status markers, memory `task/` entities), then run `compact_now` and continue.
- In an unattended run, MUST also persist memory before any multi-agent loop (e.g. repeated `refine-plan` passes).
{% else %}
## Multi-phase plans: one lead session per phase

- SHOULD spin up a fresh lead session per phase.
- A fresh lead MUST resume from the plan's persisted state (plan-file status markers, its memory `task/` entities), never from state held only in the outgoing lead's conversation.
- Before ending a lead session at a phase boundary, MUST confirm the finished phase's implementer reported back and its status is marked done, then stop.
- In an unattended run, MUST persist memory and write a fresh `HANDOFF.md` at each phase boundary and before any multi-agent loop (e.g. repeated `refine-plan` passes).
{% endif %}
