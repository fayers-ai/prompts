---
description: Shell-specific coding guidelines
kiro_inclusion: fileMatch
kiro_file_match_pattern: '**/*.sh, **/*.bash, **/*.zsh'
roles: lead, reasoner, worker, surveyor, reviewer
---

# Shell coding guidelines

- Before `find`/`grep`/`ls` to locate a file, MUST check whether the context (a skill, a prior tool result, a known path pattern)
  or config (e.g. a build tool's output/cache/source directory) names or implies its directory, and search there first.
  MUST NOT scan from `/` or another too-broad root when a narrower known start exists, nor widen the search until that place is checked and lacks the answer.
- MUST write the simplest command that does the job. MUST NOT pass a flag that only repeats a default.
- MUST NOT prepend command batches with `set -e`.
- MUST NOT pipe a command with side effects (upload, submit, publish, push) into `| head`, `| tail` or `| grep`.
  Redirect it to a `mktemp` path and read that file.
- MUST NOT filter a build or test runner's output with `| tail`, `| head` or `| grep`, nor redirect it to a log and filter that log in the same call.
  A hook runs such a call and adds a note naming the log. MUST then read the whole log where the filtered lines miss the cause.
  MUST run the runner bare and read its summary. If the output is too large, MAY redirect it
  to a `mktemp` path{% if AGENT == "pi" %} or under `$TMPDIR`{% endif %}, never a fixed `/tmp` path, in one call and read the file with the Read tool in the next.
- MUST extract or filter JSON in ad hoc shell commands with `jq` (e.g. `jq -r '.version' package.json`), not inline `python -c` or `node -e`. Project tools that take JSON input are exempt.
- MUST NOT pass `-f` to `rm` - use `rm -r`.
- MUST NOT kill processes by port (e.g. `kill $(lsof -ti:PORT)`) - MUST kill by specific PID.
- MUST NOT delete a Docker volume (e.g. `docker compose down -v`) to reset state or clean test data.
  MUST delete only the specific test records, or first confirm the volume is disposable (e.g. verified created fresh this session).
- MUST NOT run a fixed `sleep` or poll in a loop{% if AGENT == "pi" %}, except a short-backoff retry loop of an MCP call inside one codemode
  script{% else %}, except the one background delegate timer `delegation.md` requires{% endif %}.{% if AGENT == "claude-code" and
  env_set("CLAUDE_CODE_EXPERIMENTAL_CODE_MODE") %} MAY run a short-backoff retry loop of an MCP call inside one `REPL` script.{% endif +%}
{% if AGENT == "pi" %}
  Run a long command through `process` per the rule below, else in the foreground with an explicit `timeout`.
{% elif AGENT == "claude-code" %}
  Run a long command with Bash `run_in_background` where other work remains, else in the foreground with an explicit `timeout`.
{% else %}
  Run long commands in the foreground with an explicit `timeout`.
{% endif %}
- To wait for an external event (PR, CI or command output), a lead MUST run `fai-prompts watch` per the `lead` skill's `watch.md`, read before the first watch, not a `sleep` poll.
  Kinds and `--until` aliases: `cmd` ok, update. `gh-issue` closed, comments, update, labels. `gh-triage` update, issue.
  `gh-pr` merged, ci, ci=failure, ready, approval, stuck, update, comments, conflicts, blocked, merge_blocked, stalled, missing_checks, unqueued, dequeued.
  MUST NOT use `gh pr checks --watch` or loop `gh pr view`/`gh pr list`.
- A delegate MUST NOT wait on an external event (PR, CI, review, merge). It replies at once, handing the wait back to the lead, with the PR and what it waits on.
{% if AGENT == "pi" %}
- To run a long command (server, watcher, long build) in the background while you keep working, SHOULD use the `process` tool, not a blocking `bash`.
  A test or build run over a minute, except the full-suite gate, MUST go through `process` where other work remains.
- A `process` watcher MUST set `on: "context"` on each `notify.logMatches` entry whose match needs no action (a server's ready line, a progress line),
  and `notify.onSuccess: "context"` where its exit needs none.
  A result that needs action, such as ci=fail, a review comment or a step a skill names, MUST wake with `turn`. A watch whose exit can mean either MUST keep `onSuccess` at `turn`.
{% endif %}
