---
roles: lead
---

# MCP Usage

You can and SHOULD use multiple tools in a single call, in parallel.

{% if has(FrontendCapability.DEFERRED_TOOL_LOADING) %}
- Where the tool name is known, MUST NOT list or search tools. Where tools are deferred, MUST load only that tool's schema (select by exact name).
{% if has_tool_role(ToolRole.TOOL_SEARCH) %}
- Where several known tools are deferred, MUST load them in one `{{ tool_name(ToolRole.TOOL_SEARCH) }}` call: `select:<name>,<name>`.
{% endif %}
{% endif %}
- MUST NOT repeat a call whose arguments and result are already in context, unless the state may have changed since.

When in PLAN MODE, ALWAYS use read-only tools.
