---
roles: all
---

# Codemode - pi-specific

{% include "shared/includes/codemode-common.md" %}
- Where a schema hint shows a result shape, MUST read `r.structuredContent`, not `JSON.parse(r.content[0].text)`. Where it is absent, search the text by match.
- SHOULD put a memory write in the next codemode script you run.
- MUST NOT declare a codemode script variable named `tools`.
- `describeTool` and `searchTools` are globals: call `await describeTool(name)`, never `tools.describeTool`.
- Where the tool name is known, MUST NOT search for it. MUST call `describeTool("mcp__<server>__<name>")` in the same script as the tool's first call, once per tool per task,
  unless the MCP tool list already shows all its arguments or its full schema is already in context.
  A one-line signature with `object` or `object[]` arguments is not the schema.
  Each call MUST pass every argument that schema marks required.
- MUST filter a result in the script that fetches it. MUST NOT `store()` a result only to `load()` or `text()` it in a later call.
- Where `llm-prompts watch` has no source, MAY poll with `await tools.sleep({ ms })`.
