# Watch commands

- To wait for an external event (PR or command output), MUST run `llm-prompts watch <source> <target> --until <alias|field=value|changed:field|label=glob>`.
- The root session runs it {% if AGENT == "pi" %}with `process start`{% elif AGENT == "claude-code" %}with Bash `run_in_background`{% else %}in the foreground with
  `timeout`{% endif %}{% if AGENT in ["pi", "claude-code"] %} and ends the turn{% endif %}. Exit codes: 0 matched, 124 timeout, 1 error.
- A session MUST pass all the PRs it waits on to one `watch gh-pr` (any match ends it, `--all` waits for every one) instead of one process per PR.
{% if AGENT == "pi" %}
- A PR linked to a work ask needs no watch: the `work` tool wakes the session on its CI, blocker, comment and merge events.
{% endif %}
- A delegate MUST run the watch in the foreground, alone in its own shell call with no `cd`, chaining or redirect.
- Unless a skill sets the watch's `--timeout`, it passes `--timeout 540`, and on 124 reruns at most 3 times, then hands back with the watch command.
- GitHub's GraphQL budget (5000 points/hour per user) is shared by every agent.
  MUST wait with `llm-prompts watch gh-pr` (REST, ETag) at `--interval 300` or more, `llm-prompts watch gh-triage` at its default or more, one watch for all repos.
  SHOULD prefer `gh api` REST.
