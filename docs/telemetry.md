# Telemetry

llm-prompts sends anonymous events to PostHog (EU). PostHog derives a coarse location from the sender's IP address.

## Turn it off

Run `fai-prompts settings set telemetry.enabled=false`, or set `DO_NOT_TRACK=1`, `LLM_PROMPTS_NO_TELEMETRY=1` or `CI`.

- Nothing is sent, written or printed while no agents are installed, or with `--root`.
- The first run with an agent installed sends nothing and prints a notice.
- Dev runs send nothing and leave the opt-out choice as it is. These are `dev benchmark`, every `just` recipe and any run with `LLM_PROMPTS_DEV_RUN=1`. They also include any run whose code or working directory is in an llm-prompts checkout other than the fai-prompts source in `config.toml`, such as a fork worktree. Such a run also counts as a dev run when `config.toml` has no local fai-prompts source.
- `LLM_PROMPTS_TELEMETRY_DEBUG=1` prints each event and sends it before the command exits.

## Never sent

Paths, usernames, hostnames, repo names, PR numbers, branches, titles, review text, names of overlays not installed from a public github.com repo, prompt or config contents, and local commits not on `origin/main`.

## Events

- Each command sends one event. It holds the command and its flag names (never their values), agent names, tool and public overlay versions, outcome, duration, platform, a random run id and a random install id. It also holds the installed llm-prompts release as `llm_prompts_release`, which every event carries. It adds who started it: `manual`, `auto` for the automatic update, `hook` for a run started by an agent hook or extension, such as the startup check or the reinstall after an edit, or `setup` for `setup` and `install`. An early exit adds one code from a fixed list. A failed pi install step adds one code: the name of a public pi package fai-prompts installs, `cline-hooks` or `other`. A failed update step adds one kind: `conflict`, `timeout`, `auth`, `network`, `npm_exit`, `size_guard`, `dirty`, `crash` or `other`. `contribute` adds its subcommand: `list`, `sync`, `ready`, `update`, `check-body` or `other`. `update` adds the seconds of each stage it ran: `pull`, `setup`, `install` and `finish`.
- Each session event also holds a random per-session id as `$session_id`. It holds no user data.
- A failure sends a second event with the exception types and the llm-prompts, cline-hooks and mcp-memory stack frames. Only llm-prompts and cline-hooks send a message, cut short and with local values removed.
- Session events cover session start, the startup update check, pi and Claude Code session usage, PRs opened, session watcher calls and `fai-prompts contribute ready --wait` review loops. They hold counts, timings, fixed codes, tool versions and platform fields.
- `session_start` and `session_end` count main sessions only. A pi fork or delegate sends neither.
- A failed command sends only its exit status. Ctrl-C sends no failure event.
- A message from mcp-memory or any other tool sends `<message withheld>`.
- A `session_end` name that no public source ships counts as `other`. Agent names also pass as fixed codes: a pi fork's role and mode, such as `fork:reader:cold` or `fork_resume:writer`, never its name, `spawn_agent` for an agent call with no subagent type, and Claude Code's built-in subagent types.
- `pi_session` adds input, output and cache-write token totals, and the seconds waited per tool, per shell command program and on forks. A tool or program name not on a fixed list counts as `other`. No command line, argument or path is sent.
- `session_end` adds the same token totals and seconds waited per tool where cline-hooks records them, such as for Claude Code. Its `tool_wait_s` names only tools from a fixed list and sums the rest as `other`.
- `watcher` sends one event per watcher for each call. It holds the watcher, the model tier, an outcome code (`findings`, `clean`, `failed`, `budget` or `other`), the cost, the input and output token counts and the number of findings. The watcher is a built-in name such as `maintenance`, `memory`, `frustration`, `agreeability` or `work`. A watcher from `[[watcher.custom]]` is `custom`. A call shared by two watchers splits its cost and token counts evenly between their events. It never sends the turn, the findings or the model name.
- `task_finished` sends one event when a finished fork's ETA actuals row is recorded. It holds the task type, where the type came from (`work`, `branch` or `role`), the session role, the agent, the fork mode and the outcome, all as fixed codes. A value not on a fixed list counts as `other`. It holds the turn, token and minute counts in buckets and a bucket for how far the estimate was off. It never sends a branch, a task text or a key.
- `pi_session` is sent only if an llm-prompts command recorded the opt-out choice in the last 24 hours.
- Overlay versions come from an anonymous GitHub API call.
- Telemetry stays anonymous. PostHog links each event to a person keyed by the random install id. llm-prompts sets only these person properties: `llm_prompts_release`, `os`, `python`, `frontend` and `first_llm_prompts_release`. Any other property, such as a `known_as` name you set yourself in PostHog, is kept.

`src/llm_prompts/common/telemetry.py`, the pi extension `session-telemetry.ts` and the Claude Code `fai` mod's `session-stats.js` build the events.
The `fai` mod counts only the compactions it starts itself.

Each event waits in a `telemetry-spool` folder in the llm-prompts state folder until it is posted, so the next command posts it if a sender is killed. The spool keeps a capped number of recent events (see `SPOOL_MAX_*` in `src/llm_prompts/telemetry_core.py`), and opting out empties it.

## Local file

Each command run with agents installed and without `--root` writes `telemetry.json` to `~/.local/state/llm-prompts`. It holds your opt-out choice, its time, the install id and the overlays found public. mcp-memory reads it, so it follows the same opt-out and install id. The file is never sent. `fai-prompts settings --check` prints the install id, and `fai-prompts settings --id` prints only it. PostHog shows it as the person's distinct ID. That person also holds the coarse location PostHog derives.

[Public totals](https://eu.posthog.com/shared/qdUBSB6XFctcGy5jzZ4TCqeNN3UXcQ)
