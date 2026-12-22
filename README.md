# llm-prompts

Installs one shared set of rules, skills, workflows and agents into several LLM coding assistants: Kiro, Claude Code, Codex, Antigravity, OpenCode and Pi.

## Install

```bash
curl -LsSf https://raw.githubusercontent.com/fayers-ai/prompts/main/install.sh | sh
```

This installs [uv](https://docs.astral.sh/uv/) if needed, clones each tool into `~/.llm-prompts/<name>`, then installs `fai-prompts` from its clone and a starter config. It reuses a clone that is already there, and warns when its origin is another repo. It skips a folder that is not a clone, except for `fai-prompts`, which stops the install. Set `LLM_PROMPTS_REPO_BASE` to clone from another owner URL than `https://github.com/fayers-ai`.
Run it again to repair an install that cannot start. It puts back the copy saved before the last update. Otherwise it reinstalls from the clone, then the configured tools.

## Quick start

```bash
fai-prompts install <agent>    # set up a new agent (`fai-prompts install --help` lists them)
fai-prompts update             # pull new versions and apply changes
fai-prompts uninstall <agent>  # remove installed files
fai-prompts settings --check   # print the config and list files left at old paths
fai-prompts settings --id      # print only the telemetry install id
fai-prompts settings set telemetry.enabled=false   # change one setting (`get` reads it)
fai-prompts --help             # all commands and flags
```

`llm-prompts` still works as a deprecated alias for `fai-prompts` and prints a warning.

## Features

- Write a behaviour once, as a rule or skill, and it reaches every supported assistant. A guard hook reaches Pi and Claude Code.
- [mcp-memory](https://github.com/fayers-ai/memory) gives the agent a memory that lasts across sessions. A memory comes up when a tool call, file or message matches it. It can also block a command it knows is wrong.
- Dreaming cleans up stale or duplicate memories while idle. Off by default. See [Dreaming](https://github.com/fayers-ai/memory/blob/main/docs/configuration.md#dreaming).
- Hooks run on the assistant's events, such as before a tool call. On Pi and Claude Code, guards use them to block risky calls like `rm -f` or two sessions editing the same checkout. See [cline-hooks](https://github.com/fayers-ai/hooks).
- On Pi, forks run tasks in the background and reuse the session's prompt cache, so a side task or research costs less than a whole new agent. See [Forks](docs/pi.md#forks).
- On Pi, watchers are cheap models that read each turn and flag what you describe, like the agent ignoring an instruction. See [Watchers](docs/reference.md#maintenance-mode).
- Updates install themselves at session start.

See [Features](docs/features.md) for the full list.

## Config

`~/.config/llm-prompts/config.toml` lists the tools and plugins to install. `fai-prompts settings` edits it. See [Config](docs/reference.md#config).

Telemetry is anonymous. Turn it off with `DO_NOT_TRACK=1` or `LLM_PROMPTS_NO_TELEMETRY=1`.

## Docs

- [Features](docs/features.md): the full feature list.
- [Reference](docs/reference.md): commands, config, plugins, overlays, Kiro.
- [Pi](docs/pi.md): extensions and settings.
- [Telemetry](docs/telemetry.md): what is sent.
- [Benchmark](docs/benchmark.md): compare two llm-prompts refs.
- [Contributing](CONTRIBUTING.md)

## Related

- [mcp-memory](https://github.com/fayers-ai/memory): persistent memory MCP server.
- [cline-hooks](https://github.com/fayers-ai/hooks): lifecycle hooks for AI coding assistants.
