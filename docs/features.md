# Features

Items marked "Off by default" need a setting in `config.toml`. Run `fai-prompts settings` to turn them on, or see [Config](reference.md#config).

## Every assistant

- Write a rule or skill once, and every supported assistant gets it. A rule can change its text per assistant, or load only when a tool is installed.
- Overlays add your own rules, skills and agents on top of the core ones. See [Overlays](reference.md#overlays).
- Updates install themselves at session start. See [Automatic updates](reference.md#automatic-updates).
- `fai-prompts dev benchmark` runs the same tasks on two versions of the prompts and compares the results. See [Benchmark](benchmark.md).

## Hooks

- Hooks are code that runs on the assistant's events, such as before a tool call. A hook can block the call or add context to the session. [cline-hooks](https://github.com/fayers-ai/hooks) runs them. A hook written once reaches every supported assistant.
- On Pi and Claude Code, guards block risky or wrong tool calls before they run. Examples are `rm -f`, `docker compose down -v`, and two sessions editing the same checkout. See [Plugins](https://github.com/fayers-ai/hooks/blob/main/docs/plugins.md).
- On Pi and Claude Code, guards also block a push that leaks private names to a public repo, or that empties a remote branch.

## Memory

- [mcp-memory](https://github.com/fayers-ai/memory) gives the agent a memory that lasts across sessions. It keeps memories in a graph, so each one links to related ones.
- A memory comes up when a tool call, file or message matches it. It can also block a command it knows is wrong. See [Triggers](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#triggers).
- Each memory records whether the user said it, the agent saw it or the agent guessed it. See [Provenance](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#provenance).
- Memories belong to a project, and groups share them across projects. See [Projects](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#projects).
- A web page shows the memory graph. See [Visualiser](https://github.com/fayers-ai/memory/blob/main/docs/commands.md#visualiser).
- Dreaming cleans up stale or duplicate memories while idle. Off by default. See [Dreaming](https://github.com/fayers-ai/memory/blob/main/docs/configuration.md#dreaming).
