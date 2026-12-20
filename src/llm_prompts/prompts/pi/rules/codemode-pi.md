---
roles: all
---

# Codemode - pi-specific

{% include "shared/includes/codemode-common.md" %}
- Where a schema hint shows a result shape, MUST read `r.structuredContent`, not `JSON.parse(r.content[0].text)`.
  Where it is absent and the text is JSON, `JSON.parse` it and filter in the same script.
  Search the text by match only where parsing fails.
- Where a memory write is due, SHOULD put it in the next codemode script you run.
  MUST NOT add a memory write, checkpoint or file write after a one- or two-step task is answered, unless it found a lasting fact, decision or gotcha.
- Pi's own tools (`work`, `asks`, `fork`, `fork_resume`, `fork_steer`) are callable as `tools.<name>(args)`.
  MUST put two or more independent or chained calls to them in one script, such as a `work` wait, a `work` start and a `fork`.
- An MCP tool is `tools.mcp__<server>__<tool>(args)` or `tools.mcp__<server>.<tool>(args)`. A bare `tools.mcp__<server>` is a namespace, not a tool.
  MUST NOT alias a tool-name prefix such as `tools.mcp__memory__`. Write each full tool name, such as `tools.mcp__memory__search_nodes`.
- MUST NOT declare a codemode script variable named `tools`.
- `api` is a global: call `await api(name)`, never `tools.api`. It takes a server, a tool name or `{ query, namespace? }`.
- Where the tool name is known, MUST NOT search for it. MUST call `api("<server>.<name>")` in the same script as the tool's first call, once per tool per task.
  Look up every tool the script calls in that script,
  unless the MCP tool list already shows all its arguments or its full schema is already in context.
  A one-line signature with `object` or `object[]` arguments is not the schema.
  Each call MUST pass every argument that schema marks required.
- MUST filter a result in the script that fetches it. MUST NOT `store()` a result only to `load()` or `text()` it in a later call.
- Where `fai-prompts watch` has no source, MAY poll with `await tools.sleep({ ms })`.
  A team that waits on a member fork MUST end its turn instead.
