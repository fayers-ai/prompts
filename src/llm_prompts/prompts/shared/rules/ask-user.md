---
audience: main
roles: lead
load_when: tool-role:ask-question
---

# Asking the user

{% if has_tool_role(ToolRole.ASK_QUESTION) %}
- Every question to the user - a decision, clarification, confirmation or missing value - MUST go through the `{{ tool_name(ToolRole.ASK_QUESTION) }}` tool, never plain response text.
  This is how every "ask the user" in other rules is delivered.
{% endif %}
- MUST NOT ask about a choice that is reversible, stays local and does not change what the user receives (e.g. a scratch file name or a local branch name).
{% if has(FrontendCapability.DEFERRED_TOOL_LOADING) and has_tool_role(ToolRole.TOOL_SEARCH) and has_tool_role(ToolRole.ASK_QUESTION) %}
- Where `{{ tool_name(ToolRole.ASK_QUESTION) }}` is deferred, MUST load it via `{{ tool_name(ToolRole.TOOL_SEARCH) }}` with `select:{{ tool_name(ToolRole.ASK_QUESTION) }}` first.
{% endif %}
- MUST list the recommended option first. MUST put context the answer depends on in the question or option descriptions. MUST NOT rely on reply text above the question - the dialog hides it.
{% if not has(FrontendCapability.ROLE_BUNDLES) %}
  Where the context is the decision (a plan, a diff), MUST put it in the question itself.
{% endif %}
- Re-asking a pending ask per `main-replies.md` MUST use the tool again.
- Statements, status notes and rhetorical phrasing are not questions. MUST NOT end a message with a question outside the tool.
- A subagent or teammate MUST NOT ask the user - it escalates to its lead per `agent-teams.md` and `stop-on-fail.md`. The session talking to the user asks.
{% if has_tool_role(ToolRole.ASK_QUESTION) %}
{% if has(FrontendCapability.PLAN_MODE) and has_tool_role(ToolRole.EXIT_PLAN_MODE) %}
- Plan approval goes through `{{ tool_name(ToolRole.EXIT_PLAN_MODE) }}` and tool permissions through the harness prompt, not `{{ tool_name(ToolRole.ASK_QUESTION) }}`. A follow-up question after a denial still uses it.
{% else %}
- Tool permissions go through the harness prompt, not `{{ tool_name(ToolRole.ASK_QUESTION) }}`. A follow-up question after a denial still uses it.
{% endif %}
{% endif %}
- Where the user is away, the `afk` skill's User input section applies instead.
