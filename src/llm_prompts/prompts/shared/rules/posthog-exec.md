---
targets: pi
load_when: tool:mcp__posthog__exec
---

# PostHog exec

The `posthog` MCP server has one tool, `exec(command, context)`. `command` is a CLI-style string. `context` is required: a few words on why you call it.

- `info <tool>` shows a tool's description and input schema. It takes no JSON input. E.g. `info execute-sql`.
- `call <tool> <json>` runs a tool. The JSON object after the tool name is its input. E.g. `call execute-sql {"query":"select 1"}`.
- `info` and `call` also take `--json`. `call` also takes `--confirm`. Put flags before the tool name.
- `tools`, `search <words>`, `schema <tool> [field_path]`, `help [command]` and `learn <topic>` list or explain.
- MUST run `info <tool>` once before the first `call` of that tool. MUST NOT guess a schema or pass JSON to `info`.
