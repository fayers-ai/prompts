# llm-prompts

Installs one shared set of rules, skills, workflows and agents into several LLM coding assistants: Kiro, Claude Code, Codex, Antigravity, OpenCode and Pi.

## Features

- Each rule and skill is written once and installed into every assistant. A rule can change its text per assistant, or load only when a tool is on your PATH.
- Hooks are written once too. A [cline-hooks](https://github.com/fayers-ai/hooks) plugin handles one shared event format, and each assistant gets a small adapter to it. See [Frontends](https://github.com/fayers-ai/hooks/blob/main/docs/frontends.md).
- Guards stop common mistakes, like pushing private names to a public repo or using a tool before reading its skill.
- [mcp-memory](https://github.com/fayers-ai/memory) shows a memory when a tool call, file or message matches it. While idle, it cleans up stale and duplicate memories. See [Triggers](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#triggers) and [Dreaming](https://github.com/fayers-ai/memory/blob/main/docs/configuration.md#dreaming).
- In Pi, forks run tasks in the background. A fork starts with a copy of the session, and a writer fork gets its own git worktree. See [Forks](docs/pi.md#forks).
- A watcher is a cheap model that checks each turn for the things you list in `config.toml`, with no code. A built-in memory watcher finds facts worth saving. See [Watchers](docs/reference.md#maintenance-mode).

  ```toml
  [[watchers]]
  name = "forgetting"
  model = "<provider>/<id>"

  [watchers.flags]
  forgot_instruction = "the agent did something the user or a rule told it not to."
  ```

- In Pi, the agent folds a finished test run or long log into a short summary. See [Extensions](docs/pi.md#extensions).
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
