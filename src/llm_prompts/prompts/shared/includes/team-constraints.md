{% if has_tool_role(ToolRole.SPAWN_AGENT) %}
- You do not spawn teammates - the `{{ tool_name(ToolRole.SPAWN_AGENT) }}` tool is withheld from you.
{% endif %}
- MUST NOT {% if has_tool_role(ToolRole.STOP_AGENT) %}call `{{ tool_name(ToolRole.STOP_AGENT) }}`{% else %}stop a teammate{% endif %} - report a teammate that should be stopped {{ REPORT_TO }}.
