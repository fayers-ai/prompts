# Pi

`llm-prompts install pi` writes to `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`.

## What gets installed

- `AGENTS.md` with the lead's rules, and one file per rule under `rules/`.
- `AGENTS.delegate.md` and `AGENTS.reader.md`: the rules for delegates and for read-only delegates. `AGENTS.writer.md`: the writer-only rules, which a cold writer gets in its first message.
- One agent definition per role, built from the rules for that role. A change applies to new agents only.
- [cline-hooks](https://github.com/fayers-ai/hooks) as a pi extension, and the pi packages in `prompts/pi/settings.json`. Packages you add yourself are left alone.
- The memory servers in `mcp.json`, from `mcp-memory install pi`.
- The extensions in `src/llm_prompts/prompts/pi/extensions/`.
- The config files in `src/llm_prompts/prompts/pi/seed/`, copied only where absent, so they stay yours to edit.

The guard hooks (`CommitGuard`, `PrimaryCheckoutGuard`, `ShellRules`, `ReviewLimitGuard`, `ContributeGuard`) block risky commands. `ArtifactText` blocks a commit, PR or issue text with a banned word, a non-ASCII character or a semicolon. It also blocks a text file directly in `/tmp` with a common fixed name, such as `body.md` or `pr-description.md`, which another agent may overwrite. Any other name, and stdin, pass. When `CommitGuard`, `PrimaryCheckoutGuard` or `ArtifactText` raises an error, it blocks the shell call and names the `cline-hook plugins --disable <Name>` command. `FullReadGuard` blocks a read of a skill, rule or workflow file that skips lines or stops before the end, and a shell `cat`, `grep`, `rg`, `head`, `tail`, `sed`, `awk`, `less`, `more`, `nl`, `bat`, `tac` or `cut` of one, until the session has read it in full. It checks only those commands, by file argument or `<` redirect. A file over the read tool's cap may be read in chunks, each starting where the last one stopped. A file the agent writes counts as read. A file read in full stays read after later edits. A recursive search of a directory is not checked. `src/llm_prompts/guards/` holds them, and `commit_guard.py` holds `CommitGuard` and `PrimaryCheckoutGuard`. `PrimaryCheckoutGuard` blocks a branch-changing git call in a primary checkout every time, so a rerun stays blocked. It allows only a plain `git push` of the primary branch to the same remote branch, from a clean tree, whose commits all came in by a fast-forward merge or pull, as when work from a worktree lands with `git merge --ff-only`. To change the primary checkout on purpose, the user runs the command from their own terminal. `CommitGuard` also blocks a push of HEAD during a rebase, merge, cherry-pick, revert or bisect. It blocks a push of a commit with nothing beyond the default branch to another remote branch that has commits beyond it. It blocks a push to a remote on github.com, gitlab.com or bitbucket.org whose outgoing commits contain a listed name (see [reference.md](reference.md)), in their diff, merge diffs, messages or author and committer names and emails. A push with `--all`, `--branches`, `--mirror`, `--tags`, a `:` or a wildcard refspec scans every local branch or tag. A push with `--follow-tags` also scans every tag. The outgoing commits exclude those on the remote's tracking refs only where its push URLs, after `pushInsteadOf`, match its fetch URLs. Where git cannot list the outgoing commits, it blocks the push. It also blocks a gh call, on any host, where `gh` is a word and `create`, `edit`, `comment`, `review` or `api` is a word, and the shell line holds a listed name. Every `gh api` call counts. The scan covers the raw line, each shell-split and quote-split word, their backslash-decoded forms, a name after other letters in a word with one leading `-`, and every regular file that a suffix of a word names, such as a body file, template, attachment, release asset or `<` redirect. A file is read in chunks. A file that is not a regular file, such as a named pipe, is skipped. A regular file it cannot open or read blocks the call. A name list that cannot be read blocks with its path. Each list holds one name per line. Blank lines and `#` comments are skipped. A name matches case-blind as a whole word, as `rg -iwF` matches it. Without a list, nothing is checked. It blocks `git push` of a non-default branch, and `gh pr create`, until the diff against `origin/HEAD` has two receipts from the pr-review skill's `filter_findings.py`. It stores one when run with `--scope`, and one when it prints `[]`. `filter_findings.py` runs `llm-prompts review-receipt` to store them. `llm-prompts contribute` checks the same receipts in a pi session, and `llm-prompts contribute ready --wait` stores both on a clean review. To push without a review, the user pushes from their own terminal.

`CommitGuard` also blocks `git commit` and `git push` until the repo's test command passed on the current files. `$PI_CONTEXT_TEST_CMD` sets that command. Without it, the first gate in `shared/test-gates.json` (an overlay's gates before the core ones) whose files match (on an orphan branch, only files in the index count) and whose program is on PATH, or is an executable path from the repo root, picks it, for example `just`, `make test`, `npm test`, `uv run pytest`, `cargo test`, `go test ./...` or `./gradlew test`. A repo that matches no gate has no test check.

The seeded `pi-permission-system` config asks before `git push`, `gh pr` and `gh issue` writes, llm-prompts install, setup, update, uninstall and contribute, and edits to rule files. `git commit` never asks, so a commit message holding `push` or `-f` runs. Its `read-mcp` authorizer link allows an ask for an MCP tool whose `readOnlyHint` is true or, without one, whose name reads as read-only, except tools matching a glob in `llmPrompts.permissions.readMcpDeny`. A deny rule still denies. Install adds that rule and that link once to an existing config. `net-guard` is best effort and not a security boundary. `pane-reaper` never uses `--force` or `-D`.

## Extensions

Each extension file starts with a header that says what it does and lists its commands, its `llmPrompts` keys in pi's `settings.json`, and its env vars with their defaults.

`context-total` samples token rates every few seconds in the terminal UI, with the footer on or off. `checkpoint` uses them to add a `[pace]` note to a tool result in the main session. The note appears when the context nears its limit, which is the lower of `llmPrompts.checkpoint.ceilingTokens` and the window minus pi's compaction reserve, at the minutes in `llmPrompts.checkpoint.paceMinutes` (default `[15, 5]`). It also appears when the session's token rate changes by 50% or more, at most once per 10 minutes.

## Forks

- A reader can only read. A writer works in its own git worktree under `pi-context/worktrees`, and its commits land on the current branch. A taken worktree directory gives `<name>-2`. A team coordinates readers and writers, and can own one change from the request to a merged PR.
- A writer or team may call every tool main can except ask_user and asks, and only a team may fork. A reader may call read-only MCP tools, and never one with `write` in its name unless `forks.readMcp` names it.
- A fork's permission asks go to the top-level session, named by the fork's `PI_SUBAGENT_PARENT_SESSION`, while that session is running. Its auto-approve applies to them.
- A fork's task or message gets the text of each of main's result refs (`rc-` or `fold-`) it names, cut to a capped length.
- `agent` (`<role>[@<alias>[:<effort>]]`, such as `worker` or `reasoner@opus:xhigh`) starts a cold worker at that role's installed model and effort. It is a reader or writer by the role's installed tools, unless `role` is set.
- `turns` gives a fork a turn budget, after which it is told to stop and reply. A team started, or resumed with a task, without `turns` gets 60 turns.
- `branch` puts a writer or team on its own branch, which it pushes instead of landing on the current branch. A new branch starts from `base`. A branch already on origin, such as an open PR's, starts from its origin tip when `base` is left out.
- `model` starts a cold worker on that model, with a fresh session. Without it, the fork copies the session, unless the session is too large.
- `work` (a work ask key) links a fork to the ask it staffs. While a linked fork is live, the `work` tool counts that ask as staffed. A fork without `work` counts for the ask named after it, or the ask its task names. The `[work: ...]` note in fork results lists each doing ask with no live fork as stale, and names the live forks that staff no ask. `fork_resume` with a task takes `work` too, and without it staffs the one ask the new task names, else the fork's earlier ask. When a linked fork ends with a GitHub PR or issue URL in its reply's ref, the ask links to that PR or issue.
- `work wait` refuses an ask unless a pinned ask is open, and `work wait` with `on: pr` refuses one unless it links a PR and each linked PR read open or merged.
- A doing ask whose forks all ended moves to waiting on its PRs by itself once each linked PR reads merged, or open out of draft with no conflicts, CI failure, CI awaiting approval, block or comments since its first read.
- `work link` links an ask to a GitHub PR or issue in any repo, or to any other ticket or URL. The `work` tool reads the state of each linked PR and issue through `llm-prompts watch` once when it is linked, then at most every 5 minutes, shows it next to the ask, ends an ask waiting on its PRs once all of them merge, and flags an ask as stale when its PR merged, closed unmerged, failed CI, got a merge conflict, left the merge queue, got blocked or got new comments.
  It wakes the lead once each time a linked PR fails CI, has CI cancelled, waits on CI approval, gets a merge conflict, leaves the merge queue, gets a `blocked*` label, gets new comments, merges, closes unmerged or reopens, and each time a linked issue gets new comments or a PR whose body says it fixes the issue, closes or reopens. So linked asks replace a separate `llm-prompts watch gh-pr` for those events.
- A pi extension, such as one an overlay ships in `pi/extensions/`, adds a link source for another system by answering the `work:link-sources` event with the `LinkSource` that `pi-context/work/links.ts` defines:

  ```ts
  export default function (pi) {
  	pi.events.on("work:link-sources", ({ reply }) => reply({ kind: "review", change: true, match, read, state, events }));
  }
  ```

  `match(ref, kind)` returns the canonical ref, or undefined for a ref that is not its own. `read(refs, signal, since)` returns the fields of each ref, counting events after `since`, the UTC time the earliest previous read of those refs started. `state(fields)` gives the text shown next to the ask. `events(fields)` lists the events the fields show: `merged`, `closed`, `open`, `ci-failed`, `ci-cancelled`, `approval`, `blocked`, `comment <id>` and `pr <ref>`. Each one wakes the lead when a link newly shows it. `change: true` marks links that merge, as PRs do. A source an extension adds claims a ref before the GitHub ones.
- `fork_resume`, `fork_steer` and `fork_cancel` continue, message or stop a fork. `fork_resume` with a task and `role: "writer"` turns a finished reader into a writer on its own session, in a new worktree. A finished fork over 150000 tokens of context resumes cold on the same model with a summary of its own session. A writer whose context reaches 120000 tokens is told once to rewind its finished detours before it replies.
- `fork_list` lists the session's running and queued forks and its 5 latest finished ones, one line each: name, role, agent type, model, status, turns, elapsed time, context size, cache time left, work ask, last tool call and worktree with its branch.
- After a reload, a restart (such as `pi --session <file>`) or a crash of the same session, main and each team resume their lost forks by themselves, unless another pi process still runs them. A fork that 3 resumes in a row leave without a reply is reported lost instead. A message `fork_steer` sends before a fork starts waits in the session, so it reaches the fork after a reload.
- `max_live` under `[forks]` in `config.toml` caps how many writer and team forks run at once in a session, counting the forks of its teams. `max_readers` (default 10) caps the forks of roles that do not write, such as readers, in a pool of their own. The rest queue. A queued fork whose prompt cache expires soonest starts first, and cold forks start last.
  `priority` on `fork`, `fork_resume` and `fork_steer` is `urgent`, `normal` (the default) or `low`. A queued urgent fork starts before every normal or low one, and low forks start last. An urgent fork that finds no free slot takes one slot over its pool's limit, at most one in each pool.
  While the 1-minute load average per CPU core is over 1.5, normal and low writer and team forks stay queued. Urgent forks and forks that do not write ignore the load.
  A queued warm fork whose copy of the lead's cache expired starts on the lead's current context, or cold on a summary when that costs less. Its result line says how long it waited.
- A team needs a `max_live` of 2 or more. Teams hold at most `max_live` - 1 slots, and each team member counts toward the limit of its pool.
- `--orchestrate` lets the main session only plan and delegate.

## Repair fork usage

To preview a repair of old fork usage records:

```bash
node ~/.pi/agent/extensions/pi-context/usage-sessions.ts --agent-dir ~/.pi/agent
```

Add `--apply` to apply it. First exit or `/reload` every lead that runs an older `pi-context`.
