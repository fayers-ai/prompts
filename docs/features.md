# Features

Items marked "Off by default" need a setting in `config.toml`. Run `llm-prompts settings` to turn them on, or see [Config](reference.md#config).

## Every assistant

- Write a rule or skill once, and every supported assistant gets it. A rule can change its text per assistant, or load only when a tool is installed.
- `llm-prompts watch` waits on a PR's CI, reviews and comments, so the agent doesn't poll. See [Reference](reference.md).
- Overlays add your own rules, skills and agents on top of the core ones. See [Overlays](reference.md#overlays).
- Updates install themselves at session start. See [Automatic updates](reference.md#automatic-updates).
- `llm-prompts dev benchmark` runs the same tasks on two versions of the prompts and compares the results. See [Benchmark](benchmark.md).

## Hooks

- Hooks are code that runs on the assistant's events, such as before a tool call. A hook can block the call or add context to the session. [cline-hooks](https://github.com/fayers-ai/hooks) runs them. A hook written once reaches every supported assistant.
- Guards block risky or wrong tool calls before they run. Examples are `rm -f`, a commit that overlaps an unpushed one, and two sessions editing the same checkout. See [Plugins](https://github.com/fayers-ai/hooks/blob/main/docs/plugins.md).
- On Pi, guards also block a push that leaks private names to a public repo, or that skips review and tests.
- Notes add context to the session when it needs it, such as a `HANDOFF.md` left by the last session, or a warning as the context fills up.
- On Pi, code quality checks flag changed code that fails ruff, eslint or pylint, or runs too long. Off by default. See [Code quality checks](reference.md#code-quality-checks).

## Memory

- [mcp-memory](https://github.com/fayers-ai/memory) gives the agent a memory that lasts across sessions. It keeps memories in a graph, so each one links to related ones.
- A memory comes up when a tool call, file or message matches it. It can also block a command it knows is wrong. See [Triggers](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#triggers).
- Each memory records whether the user said it, the agent saw it or the agent guessed it. See [Provenance](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#provenance).
- Memories belong to a project, and groups share them across projects. See [Projects](https://github.com/fayers-ai/memory/blob/main/docs/tools.md#projects).
- A web page shows the memory graph. See [Visualiser](https://github.com/fayers-ai/memory/blob/main/docs/commands.md#visualiser).
- Dreaming cleans up stale or duplicate memories while idle. Off by default. See [Dreaming](https://github.com/fayers-ai/memory/blob/main/docs/configuration.md#dreaming).

## Pi

- Forks run tasks in the background. A fork starts from a copy of the session and reuses its prompt cache, so a side task or research costs less than a whole new agent. Writer forks get their own git worktree. See [Forks](pi.md#forks).
- The lead tracks each fork's PRs, and wakes when CI fails, a comment lands or a PR merges. See [Work limit](reference.md#work-limit).
- Finished test runs and long logs shrink to short summaries, so the context stays small. See [Extensions](pi.md#extensions).
- Each finished agent turn shows as one summary line, and each tool row as only its call, until you press Ctrl+O. Off by default. See [Collapsed turns in pi](reference.md#collapsed-turns-in-pi).
- `/ghost save <name>` saves a run's tool calls, and `ghost_run` replays them without the model.
- Watchers are cheap models that read each turn and flag what you describe in `config.toml`. The agent gets each finding by its name, like `forgot instruction`. See [Watchers](reference.md#maintenance-mode).

  ```toml
  [[watcher.custom]]
  name = "forgetting"
  model = "<provider>/<id>"

  # Each finding has a name. Its look_for text tells the model what to look for.
  [[watcher.custom.findings]]
  name = "forgot_instruction"
  look_for = "the agent did something the user or a rule told it not to."
  ```

- A built-in watcher picks out facts worth saving to memory. Off by default. See [Maintenance mode](reference.md#maintenance-mode).

## Claude Code

- The `fai` plugin adds a status line with context, cache and cost. It also adds a [fork](pi.md#forks) tool with reader and writer worktrees, and `/watcher` to show [watchers](reference.md#maintenance-mode). See [Claude Code mods](reference.md#claude-code-mods).

## Other settings

[Maintenance mode](reference.md#maintenance-mode), [AFK mode](reference.md#review-limit), [no-yap mode](reference.md#no-yap-mode) and [per-directory settings](reference.md#per-directory-settings). Maintenance and no-yap mode are off by default.
