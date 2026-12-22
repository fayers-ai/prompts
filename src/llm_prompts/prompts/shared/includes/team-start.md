{% if has(FrontendCapability.ROLE_BUNDLES) %}
- You have no memory or MCP tools - your spawn prompt carries the facts you need.
{% endif %}
{% if has(FrontendCapability.TASK_LIST) %}
- MUST set a task `in_progress` before {{ FIRST_STEP }}, and MUST confirm the owner field reads your own name.
{% if has_tool_role(ToolRole.TASK_GET) %}
- Claiming is not atomic: after claiming you MUST `{{ tool_name(ToolRole.TASK_GET) }}` again, and if the owner is someone else MUST NOT do the work - confirm with the winner and take another task.
{% endif %}
{% endif %}
{% if EXTRA_BULLET %}
{{ EXTRA_BULLET }}
{% endif %}
{% if has(FrontendCapability.TASK_LIST) %}
- After finishing a task, SHOULD claim the next unowned unblocked task instead of going idle.
{% if has(FrontendCapability.AGENT_MESSAGING) %}
- Where you claim the next task, first `SendMessage` the lead one short report for the task you finished, and leave that task out of your final reply.
{% endif %}
{% endif %}
