# llm-prompts

Installs one shared set of rules, skills, workflows and agents into several LLM coding assistants: Kiro, Claude Code, Codex, Antigravity, OpenCode and Pi.

## Features

- One source serves every assistant. Each rule and skill adapts to the assistant, the tools you have installed and your settings.
- Hooks are written once. [cline-hooks](https://github.com/fayers-ai/hooks) plugins only see a shared hook and tool format, and a small adapter per assistant converts its events to that format. So the same hook runs unchanged in Claude Code, Codex, Kiro, OpenCode, Pi and Antigravity. See [Frontends](https://github.com/fayers-ai/hooks/blob/main/docs/frontends.md).
- Guards block common mistakes before they happen. A push to a public repo gets scanned for private names. A tool call is blocked until the agent reads the skill for that tool. Parallel agents stay out of each other's checkouts.
- Memory shows up when it matters. [mcp-memory](https://github.com/fayers-ai/memory) can show a memory by blocking the first tool call that matches a pattern, or on the first read or edit of a matching file. It can also show one before an edit to lines from a given commit. Each message also gets the memories that strongly match it, with no search call. See [Triggers](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#triggers).
- Memory cleans itself up. While idle, a dream pass downvotes stale memories, merges duplicates and resolves tasks whose PR merged. It never deletes, trims, merges or downvotes what you said. See [Dreaming](https://github.com/fayers-ai/memory/blob/main/docs/configuration.md#dreaming).
- Forks run work in parallel. In Pi, a warm fork copies the session, so it starts with what the main agent knows. A writer fork works in its own git worktree. See [Forks](docs/pi.md#forks).
- Watchers need no code. A cheap model checks each turn in the background and flags the things you list in a `[[watchers]]` table in the config. A built-in memory watcher finds the facts worth saving. See [Watchers](docs/reference.md#maintenance-mode).
- Context stays small. In Pi, the agent folds a finished detour, such as a test run or a large log, into a short summary. See [Extensions](docs/pi.md#extensions).
- Overlays add your own rules, skills and agents on top of the core set. See [Overlays](docs/reference.md#overlays).
- More settings: [maintenance mode](docs/reference.md#maintenance-mode), [AFK mode](docs/reference.md#review-limit), [work limit](docs/reference.md#work-limit), [no-yap mode](docs/reference.md#no-yap-mode) and [per-directory settings](docs/reference.md#per-directory-settings).

## Install

```bash
curl -LsSf https://raw.githubusercontent.com/fayers-ai/prompts/main/install.sh | sh
```

This installs [uv](https://docs.astral.sh/uv/) if needed, clones each tool into `~/.llm-prompts/<name>`, then installs `llm-prompts` from its clone and a starter config. It reuses a clone that is already there, and warns when its origin is another repo. It skips a folder that is not a clone, except for `llm-prompts`, which stops the install. Set `LLM_PROMPTS_REPO_BASE` to clone from another owner URL than `https://github.com/fayers-ai`.
Run it again to repair an install that cannot start. It puts back the copy saved before the last update. Otherwise it reinstalls from the clone, then the configured tools.

## Quick start

```bash
llm-prompts install <agent>    # set up a new agent (`llm-prompts install --help` lists them)
llm-prompts update             # pull new versions and apply changes
llm-prompts uninstall <agent>  # remove installed files
llm-prompts settings --check   # print the config and list files left at old paths
llm-prompts settings set telemetry.enabled=false   # change one setting (`get` reads it)
llm-prompts --help             # all commands and flags
```

## Config

`~/.config/llm-prompts/config.toml` lists the tools and plugins to install. `llm-prompts settings` edits it. See [Config](docs/reference.md#config).

Telemetry is anonymous. Turn it off with `DO_NOT_TRACK=1` or `LLM_PROMPTS_NO_TELEMETRY=1`.

## Docs

- [Reference](docs/reference.md): commands, config, plugins, overlays, Kiro.
- [Pi](docs/pi.md): extensions and settings.
- [Telemetry](docs/telemetry.md): what is sent.
- [Benchmark](docs/benchmark.md): compare two llm-prompts refs.
- [Contributing](CONTRIBUTING.md)

## Related

- [mcp-memory](https://github.com/fayers-ai/memory): persistent memory MCP server.
- [cline-hooks](https://github.com/fayers-ai/hooks): lifecycle hooks for AI coding assistants.
