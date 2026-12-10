# llm-prompts

Installs one shared set of rules, skills, workflows and agents into several LLM coding assistants: Kiro, Claude Code, Codex, Antigravity, OpenCode and Pi.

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

## Features

Items marked "Off by default" need a setting in `config.toml`. Run `llm-prompts settings` to turn them on, or see [Config](docs/reference.md#config).

### Every assistant

- Write a rule or skill once, and every supported assistant gets it. A rule can change its text per assistant, or load only when a tool is installed.
- `llm-prompts watch` waits on a PR's CI, reviews and comments, so the agent doesn't poll. See [Reference](docs/reference.md).
- Overlays add your own rules, skills and agents on top of the core ones. See [Overlays](docs/reference.md#overlays).
- Updates install themselves at session start. See [Automatic updates](docs/reference.md#automatic-updates).
- `llm-prompts dev benchmark` runs the same tasks on two versions of the prompts and compares the results. See [Benchmark](docs/benchmark.md).

### Hooks

- Hooks are code that runs on the assistant's events, such as before a tool call. A hook can block the call or add context to the session. Hooks are written once, and [cline-hooks](https://github.com/fayers-ai/hooks) runs them for every supported assistant.
- Guards block risky or wrong tool calls before they run. Examples are `rm -f`, a commit that overlaps an unpushed one, and two sessions editing the same checkout. See [Plugins](https://github.com/fayers-ai/hooks/blob/main/docs/plugins.md).
- On Pi, guards also block a push that leaks private names to a public repo, or that skips review and tests.
- Notes add context to the session when it needs it, such as a `HANDOFF.md` left by the last session, or a warning as the context fills up.
- On Pi, code quality checks flag changed code that fails ruff, eslint or pylint, or runs too long. Off by default. See [Code quality checks](docs/reference.md#code-quality-checks).

### Memory

- [mcp-memory](https://github.com/fayers-ai/memory) gives the agent a memory that lasts across sessions. It keeps memories in a graph, so each one links to related ones.
- A memory comes up when a tool call, file or message matches it. It can also block a command it knows is wrong. See [Triggers](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#triggers).
- Each memory records whether the user said it, the agent saw it or the agent guessed it. See [Provenance](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#provenance).
- Memories belong to a project, and groups share them across projects. See [Projects](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#projects).
- A web page shows the memory graph. See [Visualiser](https://github.com/fayers-ai/memory/blob/main/docs/commands.md#visualiser).
- Dreaming cleans up stale or duplicate memories while idle. Off by default. See [Dreaming](https://github.com/fayers-ai/memory/blob/main/docs/configuration.md#dreaming).

### Pi

- Forks run tasks in the background. A fork starts from a copy of the session and reuses its prompt cache, so starting one is cheap. Writer forks get their own git worktree. See [Forks](docs/pi.md#forks).
- The lead tracks each fork's PRs, and wakes when CI fails, a comment lands or a PR merges. See [Work limit](docs/reference.md#work-limit).
- Finished test runs and long logs shrink to short summaries, so the context stays small. See [Extensions](docs/pi.md#extensions).
- `/ghost save <name>` saves a run's tool calls, and `ghost_run` replays them without the model.
- Watchers are cheap models that read each turn and flag what you describe in `config.toml`. The agent gets each flag by its key name, like `forgot instruction`. See [Watchers](docs/reference.md#maintenance-mode).

  ```toml
  [[watchers]]
  name = "forgetting"
  model = "<provider>/<id>"

  # Each key names a flag. Its text tells the model what to look for.
  [watchers.flags]
  forgot_instruction = "the agent did something the user or a rule told it not to."
  ```

- A built-in watcher picks out facts worth saving to memory. Off by default. See [Maintenance mode](docs/reference.md#maintenance-mode).

### Claude Code

- The `fai` plugin adds a status line with context, cache and cost. It also adds a [fork](docs/pi.md#forks) tool with reader and writer worktrees, and `/watcher` to show [watchers](docs/reference.md#maintenance-mode). See [Claude Code mods](docs/reference.md#claude-code-mods).

### Other settings

[Maintenance mode](docs/reference.md#maintenance-mode), [AFK mode](docs/reference.md#review-limit), [no-yap mode](docs/reference.md#no-yap-mode) and [per-directory settings](docs/reference.md#per-directory-settings). Maintenance and no-yap mode are off by default.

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
