# Telemetry

llm-prompts sends anonymous events to PostHog (EU). PostHog derives a coarse location from the sender's IP address.

## Turn it off

Set `DO_NOT_TRACK=1`, `LLM_PROMPTS_NO_TELEMETRY=1` or `CI`, or set `enabled = false` under `[telemetry]` in `config.toml`.

- Nothing is sent, written or printed while no agents are installed, or with `--root`.
- The first run with an agent installed sends nothing and prints a notice.
- Dev runs send nothing and leave the opt-out choice as it is: `dev benchmark`, every `just` recipe, any run with `LLM_PROMPTS_DEV_RUN=1`, and any run whose code or working directory is in an llm-prompts checkout other than the llm-prompts source in `config.toml`, such as a fork worktree. Such a run also counts as a dev run when `config.toml` has no local llm-prompts source.
- `LLM_PROMPTS_TELEMETRY_DEBUG=1` prints each event and sends it before the command exits.

## Never sent

Paths, usernames, hostnames, repo names, PR numbers, branches, titles, review text, names of overlays not installed from a public github.com repo, prompt or config contents, and local commits not on `origin/main`.

## Events

- Each command sends one event: the command and its flag names (never their values), agent names, tool and public overlay versions, the installed llm-prompts release as `llm_prompts_release` (every event carries it), outcome, duration, platform, a random run id and a random install id. It adds who started it: `manual`, `auto` for the automatic update, `hook` for a run started by an agent hook or extension, such as the startup check or the reinstall after an edit, or `setup` for `setup` and `install`. An early exit adds one code from a fixed list. A failed pi install step adds one code: the name of a public pi package llm-prompts installs, `cline-hooks` or `other`. A failed update step adds one kind: `conflict`, `timeout`, `auth`, `network`, `npm_exit`, `size_guard`, `dirty`, `crash` or `other`. `contribute` adds its subcommand: `list`, `sync`, `ready`, `update`, `check-body` or `other`. `update` adds the seconds of each stage it ran: `pull`, `setup`, `install` and `finish`.
- A failure sends a second event with the exception types and the llm-prompts, cline-hooks and mcp-memory stack frames. Only llm-prompts and cline-hooks send a message, cut short and with local values removed.
- Session events cover session start, the startup update check, pi session usage, PRs opened, memory and maintenance watcher calls and `llm-prompts contribute ready --wait` review loops. They hold counts, timings, fixed codes, tool versions and platform fields.
- A failed command sends only its exit status. Ctrl-C sends no failure event.
- A message from mcp-memory or any other tool sends `<message withheld>`.
- A `session_end` name that no public source ships counts as `other`. Agent names also pass as fixed codes: a pi fork's role and mode, such as `fork:reader:cold` or `fork_resume:writer`, never its name, `spawn_agent` for an agent call with no subagent type, and Claude Code's built-in subagent types.
- `pi_session` adds input, output and cache-write token totals, and the seconds waited per tool, per shell command program and on forks. A tool or program name not on a fixed list counts as `other`. No command line, argument or path is sent.
- `session_end` adds the same token totals and seconds waited per tool where cline-hooks records them, such as for Claude Code. Its `tool_wait_s` names only tools from a fixed list and sums the rest as `other`.
- `maintenance_watcher` sends one event per watcher for each call: the watcher (`maintenance`, `memory` or `other`), the model tier, an outcome code (`findings`, `clean`, `failed`, `budget` or `other`), the cost, the input and output token counts and the number of findings. A call shared by both watchers splits its cost and token counts evenly between their events. It never sends the turn, the findings or the model name.
- `pi_session` is sent only if an llm-prompts command recorded the opt-out choice in the last 24 hours.
- Overlay versions come from an anonymous GitHub API call.
- Telemetry stays anonymous. PostHog links each event to a person keyed by the random install id. llm-prompts sets no person properties, so the person holds no name unless you name it yourself in PostHog, such as with a `known_as` property.

`src/llm_prompts/common/telemetry.py` and the pi extension `session-telemetry.ts` build the events.

Each event waits in a `telemetry-spool` folder in the llm-prompts state folder until it is posted, so the next command posts it if a sender is killed. The spool keeps a capped number of recent events (see `SPOOL_MAX_*` in `src/llm_prompts/telemetry_core.py`), and opting out empties it.

## Local file

Each command run with agents installed and without `--root` writes `telemetry.json` to `~/.local/state/llm-prompts`. It holds your opt-out choice, its time, the install id and the overlays found public. mcp-memory reads it, so it follows the same opt-out and install id. The file is never sent. `llm-prompts settings --check` prints the install id, which PostHog shows as the person's distinct ID. That person also holds the coarse location PostHog derives.

## Query the telemetry

Run HogQL with the `execute-sql` tool of the PostHog MCP. Read-only `SELECT` queries are enough.

- Start with `SELECT` or `WITH`. A statement such as `SHOW TABLES` fails with `HogQL parsing error: this query isn't valid HogQL`. List tables and columns from `system.information_schema` instead.
- Add a `timestamp` condition to every query on `events`.
- Read a property as `properties.name`. Never filter, sort or group on `properties` alone. That fails with `Can't filter, sort or calculate on the whole properties column`.
- `from` and `to` hold the tool versions. Read one with a path such as ``properties.to.`llm-prompts`.release``. Quote a name that has a dash.
- `stages` holds the seconds of each `update` stage, such as `properties.stages.pull`. Wrap it in `toFloat()` to compare it with a number, such as ``toFloat(properties.stages.pull) > 1``. A bare comparison fails with a common type error.
- Name each expression with `AS`. Group by the alias, never by a raw property you also select.
- `person_id` counts installs. `distinct_id` is the install id that `llm-prompts settings --check` prints.

Recent `command_run` events for one install:

```sql
SELECT timestamp, properties.command AS command, properties.trigger AS trigger, properties.outcome AS outcome, properties.exit_reason AS exit_reason, properties.duration_s AS duration_s
FROM events
WHERE event = 'command_run' AND timestamp > now() - INTERVAL 7 DAY AND distinct_id = '<install id>'
ORDER BY timestamp DESC
LIMIT 20
```

Failed updates by exit reason:

```sql
SELECT properties.exit_reason AS exit_reason, properties.error_kind AS error_kind, count() AS runs
FROM events
WHERE event = 'command_run' AND properties.command = 'update' AND properties.outcome != 'ok' AND timestamp > now() - INTERVAL 7 DAY
GROUP BY exit_reason, error_kind
ORDER BY runs DESC
LIMIT 20
```

Installs per llm-prompts release:

```sql
SELECT properties.to.`llm-prompts`.release AS release, uniq(person_id) AS installs
FROM events
WHERE event = 'command_run' AND timestamp > now() - INTERVAL 7 DAY
GROUP BY release
ORDER BY installs DESC
LIMIT 20
```

[Public totals](https://eu.posthog.com/shared/qdUBSB6XFctcGy5jzZ4TCqeNN3UXcQ)
