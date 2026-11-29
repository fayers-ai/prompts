# Telemetry

llm-prompts sends anonymous events to PostHog (EU). PostHog derives a coarse location from the sender's IP address.

## Turn it off

Set `DO_NOT_TRACK=1`, `LLM_PROMPTS_NO_TELEMETRY=1` or `CI`, or set `enabled = false` under `[telemetry]` in `config.toml`.

- Nothing is sent, written or printed while no agents are installed, or with `--root`.
- The first run with an agent installed sends nothing and prints a notice.
- `LLM_PROMPTS_TELEMETRY_DEBUG=1` prints each event and sends it before the command exits.

## Never sent

Paths, usernames, hostnames, repo names, PR numbers, branches, titles, review text, names of overlays not installed from a public github.com repo, prompt or config contents, and local commits not on `origin/main`.

## Events

- Each command sends one event: the command and its flag names (never their values), agent names, tool and public overlay versions, outcome, duration, platform, a random run id and a random install id. An early exit adds one code from a fixed list.
- A failure sends a second event with the exception types and the llm-prompts, cline-hooks and mcp-memory stack frames. Only llm-prompts and cline-hooks send a message, cut short and with local values removed.
- Session events cover session start, the startup update check, pi session usage, PRs opened and `llm-prompts pr` review loops. They hold counts, timings, fixed codes, tool versions and platform fields.
- Ctrl-C sends no failure event.

`src/llm_prompts/telemetry.py` and the pi extension `session-telemetry.ts` build the events. Set `LLM_PROMPTS_TELEMETRY_DEBUG=1` to print what is sent.

Each event waits in a `telemetry-spool` folder in the llm-prompts state folder until it is posted, so the next command posts it if a sender is killed. The spool keeps a capped number of recent events (see `SPOOL_MAX_*` in `src/llm_prompts/telemetry_core.py`), and opting out empties it.

## Local file

Each command run with agents installed and without `--root` writes `telemetry.json` next to `config.toml`. It holds your opt-out choice, its time, the install id and the overlays found public. mcp-memory reads it, so it follows the same opt-out and install id. The file is never sent.

[Public totals](https://eu.posthog.com/shared/qdUBSB6XFctcGy5jzZ4TCqeNN3UXcQ)
