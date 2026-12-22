---
name: session-start
description: Start-up checks. Load only when no start-up blocks were injected.
metadata:
  inject_at_start: true
  main_only: true
  inject_script: checklist.py{% if has_fai_feature("startup-blocks") %} --hooked{% endif +%}
---

# session-start

Do each step of the `Script result` below in order, with no script call. Without that result, run this once before the first reply:

```bash
python3 "{{SKILL_DIR}}/checklist.py"{% if has_fai_feature("startup-blocks") %} --hooked{% endif %} [--outstanding] [--everywhere] [--updates]
```

Add a flag only where it applies, rerunning the script:

- `--outstanding`: the opening message asks about outstanding work.
- `--everywhere`: it asks what is outstanding everywhere.
- `--updates`: the injected session-start context has a source-update note naming updates.

If there are no steps, reply as normal.

Call memory tools (`read_graph`, `search_all_projects`, `search_nodes`, etc.) directly{% if has_tool_role(ToolRole.CODE_RUN) and code_mode() %} - they are MCP tools,
  which the `{{ tool_name(ToolRole.CODE_RUN) }}` tool runs. Call them through it{% else %} -
ordinary tools in your catalog{% endif %}.
MUST run the start-up memory searches in one batched call{% if has_tool_role(ToolRole.CODE_RUN) and code_mode() %} (one `{{ tool_name(ToolRole.CODE_RUN) }}` script){% endif %}, not one call per search.
Do NOT run a tool-discovery step first (e.g. `list_mcp_resources`,
listing servers).{% if has(FrontendCapability.DEFERRED_TOOL_LOADING) and has_tool_role(ToolRole.TOOL_SEARCH) and (has_tool_role(ToolRole.SEND_MESSAGE) or has_tool_role(ToolRole.STOP_AGENT)) %}
  Only if your harness hides tool schemas behind an explicit `{{ tool_name(ToolRole.TOOL_SEARCH) }}`/deferred-tools step, pre-load once with `select:
{%- if has_tool_role(ToolRole.SEND_MESSAGE) %}{{ tool_name(ToolRole.SEND_MESSAGE) }}{% if has_tool_role(ToolRole.STOP_AGENT) %},{% endif %}{% endif %}
{%- if has_tool_role(ToolRole.STOP_AGENT) %}{{ tool_name(ToolRole.STOP_AGENT) }}{% endif %}`,
appending the tool names from the tool-usage startup block if present. Every deferred tool the session will reliably need goes in this one call. Otherwise just call the tools.{% endif +%}

MUST follow `rules/anti-yap.md` in every message this session.
