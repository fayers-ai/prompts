---
name: session-start
description: Start-up checks. Load only when no start-up blocks were injected.
metadata:
  inject_at_start: true
  main_only: true
  inject_script: checklist.py --agent {{AGENT}}
---

# session-start

Do each step of the `Script result` below in order, with no script call. Without that result, run this once before the first reply:

```bash
python3 "{{SKILL_DIR}}/checklist.py" --agent {{AGENT}} [--outstanding] [--everywhere] [--updates]
```

Add a flag only where it applies, rerunning the script:

- `--outstanding`: the opening message asks about outstanding work.
- `--everywhere`: it asks what is outstanding everywhere.
- `--updates`: the injected session-start context has a source-update note naming updates.

If there are no steps, reply as normal.

Call memory tools (`read_graph`, `search_all_projects`, `search_nodes`, etc.) directly{% if has(FrontendCapability.ROLE_BUNDLES) %} - they are MCP tools,
  which pi runs in codemode. Call them through it
  {% else %} -
ordinary tools in your catalog{% if AGENT == "claude-code" and env_set("CLAUDE_CODE_EXPERIMENTAL_CODE_MODE") %}, or `REPL` globals where Code Mode
routes MCP tools through the `REPL`{% endif %}{% endif %}.
MUST run the start-up memory searches in one batched call{% if has(FrontendCapability.ROLE_BUNDLES) %} (one codemode script){% endif %}, not one call per search.
Do NOT run a tool-discovery step first (e.g. `list_mcp_resources`,
listing servers).{% if not has(FrontendCapability.ROLE_BUNDLES) %}
  Only if your harness hides tool schemas behind an explicit `ToolSearch`/deferred-tools step (Claude Code), pre-load once with `select:SendMessage,TaskStop`,
appending the tool names from the tool-usage startup block if present. Every deferred tool the session will reliably need goes in this one call. Otherwise just call the tools.{% endif +%}

MUST follow `rules/anti-yap.md` in every message this session.
