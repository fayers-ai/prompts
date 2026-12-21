# Reference

`fai-prompts --help` lists every command, and `fai-prompts <command> --help` lists its flags and defaults.

- `install` sets up a new agent. `update` applies changes to installed agents.
- `install` runs `setup` first. `--no-update` skips it.
- `eta build` writes `eta/table.json` next to `eta/actuals.jsonl` in `$XDG_STATE_HOME/llm-prompts`,
  else `~/.local/state/llm-prompts`. pi runs it after each finished fork. It holds, per key and per
  fallback, the median and 80th percentile of the minutes, turns and tokens left at turn and minute
  checkpoints, from the last 50 runs per key. Each row has the median task size, and each role has a
  size slope. Only the role level needs 5 runs. Smaller groups shrink toward their parent group. pi
  types a fork by the `type` of the work ask it staffs, else by `branch_types` under `[eta]`, a list
  of `prefix=type` entries matched against each segment of the fork's branch (`fix=fix` types
  `x/fix-foo` as fix), else by its agent or role. The default list maps the conventional commit
  prefixes. `fork_list`, the work list and `/status` show the ETA of a live fork.
- `eta report` prints, per week, the finished tasks with an estimate by how their minutes compare to
  it (`<0.5` to `>2` times the estimate), then the median tokens and minutes per task type. It reads
  `eta/actuals.jsonl`. Tasks without an estimate count only toward the medians.
- `eta backtest [--json]` replays `eta/actuals.jsonl` in start-time batches, training each batch
  only on rows that ended before its first start. It scores the old and new estimators and the
  recorded estimate at task start, and the old and new ones at each elapsed-minute checkpoint.
  Actuals rows may also hold `taskChars`, `turnLimit` and `owner`. A `task-chars.jsonl` file of
  `{run, taskChars}` lines next to the actuals fills a missing `taskChars`.
- `watch` exits 0 on a match, 124 on `--timeout` and 1 on an error.
- `watch --json` prints each match and timeout as one JSON object per line:
  `{"source", "condition", "fields"}`. `fields` holds every field the source read on that poll, and
  a timeout's `condition` is `timeout`.
- `watch gh-pr` keeps `ci` at `pending` while a commit status is pending, except contexts in
  `ignore_statuses` under `[watch]` in `config.toml`. A failed commit status reads as `pending`, not
  `fail`, while a check run that started after it, or has not started, is still running, and for 5
  minutes after a PR update at or after the status. A failed job reads as `pending`, not `fail`,
  while its workflow run has not completed, such as during a rerun of failed jobs, and `stuck` once
  that run is stuck.
- `watch gh-pr` reports `review_required` (a requested reviewer, a change request, or fewer
  approvals than the base branch rules require), `branch`, `base`, `draft`, `auto_merge` (`null` on
  a draft, `true` also on a PR in the merge queue), `ready` (not a draft, with `ci=pass`),
  `stalled`, `dequeued`, `blocked` and `merge_blocked`. It also reports `default_branch`, the repo's
  default branch.
  - `dequeued`: an open, non-draft PR with auto-merge off left the merge queue since the last poll. With `--since <UTC time>`, it means since that time on the first poll.
  - `queue_failed`: a queued PR's latest merge-group run has a failed workflow.
  - `idle`: an open, non-draft PR that is queued or has auto-merge on has had no commit, check, review or queue move for a day.
  - `blocked`: a `blocked*` label other than `blocked:dependencies`, or an unresolved review thread
    where the base branch rules require threads resolved, on a PR that is not a draft or in the
    merge queue.
  - `merge_blocked`: a `blocked*` label other than `blocked:dependencies`, on any PR, draft or
    queued too. A `blocked:conflicts` label that may be stale does not count. A `blocked:checks`
    label does not count once `ci=pass`. A merge conflict that GitHub reports counts. `ci` is
    `approval` while a check suite waits for a maintainer to approve its runs, and
    `contribute ready` then leaves the PR as it is. `ci` is `cancelled` when no check or workflow
    run is still queued or running and a cancelled job has no newer run, so the run needs
    `gh run rerun`. `--until ci` also stops on `ci=cancelled` and `ci=approval`. `merged` is `true`
    only for a merge into the default branch, so a stacked PR merged into another branch reports
    `state=CLOSED merged=false`. `merged_any` is `true` for a merge into any branch.
- `watch gh-pr --until ready` stops on `ready=true`, and `--until approval` stops on `ci=approval`.
  `--until blocked` stops on `blocked=true`. `--until stalled` stops on `stalled=true`: an open PR
  that is not a draft, has auto-merge off and is not in the merge queue, for example after the merge
  queue removed it, so rerun `contribute ready`.
- `watch gh-pr --until stuck` stops on `ci=stuck`: a check run started over an hour ago and has not
  finished, for example with no runner, so cancel and rerun it. `--until ci` also stops on it.
  `--until missing_checks` stops on `missing_checks=true`: a required check has no run or status an
  hour after CI last finished, or after the head commit with no CI at all. `--until unqueued` stops
  on `unqueued=true`: a clean PR with auto-merge on that CI passed over an hour ago and is still not
  merged or queued.
- `watch gh-triage --until issue` stops when an issue opens, reopens or closes. It reports
  `issue_changes` (`opened=7 closed=4`), `opened` and `closed`, each a comma separated list of issue
  numbers or `none`, for the last poll that changed the open set. The `issues` field lists every
  open issue number. Pull requests are not counted, so a PR push does not match. `--until update`
  matches only changes to the ready-PR list, not issue changes.
- `watch gh-pr` and `watch gh-issue` read a bare number in the repo of the only `--repo`. With several `--repo`, give `owner/repo#N`.
- `watch gh-pr --until comments` stops on a new issue or inline review comment from a person or
  Copilot, not another bot, whose body does not start with `[LLM]`. It also skips the repo owner's
  approval comment, read from `approvalComment` in the repo's `.github/review.json`.
- `watch gh-issue` watches issue targets, and with `--repo` and `--follow`, given filters or no
  targets, every open issue there that `--author`, `--assignee` and `--label` match, and those
  closed since the last poll, leaving out Renovate's Dependency Dashboard issues unless
  `--label dependency-dashboard` is given. It reports `state`, `closed`, `labels`, `assignees`,
  `comments`, `updated` and `prs`, the PRs whose body says they close it (such as `Fixes #N`). Its
  aliases are `closed`, `comments`, `update` and `labels`. `comments` skips bot comments other than
  Copilot's and those starting with `[LLM]`.
- `update`, `install`, `setup`, `contribute sync --apply` and the automatic update share one lock. A
  second run waits up to 120 seconds for the first to finish, then stops. Every other command except
  `update --check` also waits up to 120 seconds for a running update to finish, then stops, but does
  not hold the lock while it runs. `LLM_PROMPTS_UPDATE_LOCK_WAIT` sets that wait in seconds, and `0`
  stops at once. The hook that reinstalls an edited prompt file never waits.
  `contribute sync --apply --only BRANCH` holds that lock and the contribute record lock only while
  it edits local main and the record, not while it runs CI, pushes and opens the PR. That run and
  `contribute open` wait for the record lock as long as for this lock.
- `contribute sync --apply` rebases a branch onto `origin/main` before it pushes it only when the
  branch conflicts with `origin/main`, or when `keep_up_to_date = true` under `[contribute]` and the
  branch lags `origin/main`. A branch that only lags is pushed as it is, because the merge queue
  tests each PR on top of its base. Sync never rebases an approved PR. It does not push an approved
  PR that conflicts with its base, and names the conflicted paths instead. Sync warns when an open
  PR conflicts with another open PR that is up to date with its base. It then runs the repo's CI
  checks on a clean clone of the branch: `uv sync --locked` and `pnpm install --frozen-lockfile`
  where their lockfile exists, `just`, and `just bench-diff <base>` where the justfile has that
  recipe. On a failure it prints the failing command's output tail and does not push.
- `contribute sync --apply` opens each new PR as a draft, or ready for review once
  `--reviewed BRANCH` recorded its branch. It force-pushes a rewritten branch to its open PR while
  the remote branch is unchanged since the last sync, but leaves alone a branch that only a rebase
  onto `origin/main` changed. Before it pushes changes to a ready PR, it makes the PR a draft as
  `contribute ready --undo` does.
- `contribute ready N [N...]` readies each PR in turn and exits nonzero if any fails.
- With `design.adr_review` on, `contribute ready` forces `review:human` on a PR that changes a file under `docs/adr/`.
- `contribute ready --tier T` posts the `review-tier` success status, described as `T`, on the PR
  head before it sets the `review:T` label. A failed post fails the ready. The label stays as
  tracking output and as the human UI path.
- `contribute ready`, and `contribute sync --apply` for a `--reviewed` branch, post the
  `local-review` success status on the PR head when a clean pr-review covers that head commit. A
  rebase therefore needs a new review before ready. In a pi session, or a shell that pi started,
  `contribute ready` refuses a PR without one, unless `require_local_review = false` under
  `[reviews]`. Elsewhere, or with that setting off, it warns that a `review:agent` PR without one
  needs a human.
- `contribute ready --repo OWNER/NAME` readies a PR in a repo that is not a configured tool, such as the CI repo. `contribute update --repo OWNER/NAME` rebases that repo's PRs from a checkout of it.
- `contribute prune-unrecorded` lists local branches with no worktree record that are safe to
  delete: merged into main, landed by squash, or empty. It never lists a branch with unlanded work,
  a checked-out branch, a recorded branch or one with an open PR. `--delete` deletes them.
  `--drop BRANCH` also deletes that named branch even with unlanded work, and is repeatable. A
  dropped branch in a clean linked worktree is released first: its tip is saved as `backup/BRANCH`
  and the worktree is removed. A branch in the primary checkout, in a dirty or missing worktree, in
  one with ignored files, on an open PR or the base is refused.
- `contribute ready N --wait` first checks the size of the PR's prompts, reviews and fixes it,
  rebases it onto main, then readies the PR. It stops at the first failing step. A pending CI does
  not stop it, and the message names the `fai-prompts watch gh-pr --repo OWNER/NAME N --until ci`
  command.
- `contribute ready N [N...] --undo` takes each PR out of the merge queue, turns its auto-merge off and makes it a draft. It needs no `--tier`.
- `contribute sync --apply` adds `Closes #N` to the body of a PR it opens for a branch that
  `issue_branch_pattern` under `[contribute]` matches. The pattern is a regex with one group for the
  issue number. The default matches `issue-N`. An empty value turns it off.
- `contribute open --repo OWNER/NAME --why TEXT` pushes the current branch of a checkout of that
  repo and opens its draft PR from the repo's PR template. It needs a clean pr-review of the branch
  and a body that passes the template check. Each `--closes N` adds `Closes #N` under Issues.
- `contribute sync --apply` deletes unrecorded `<login>/` branches that no worktree has checked out,
  rebases or bisects and whose own commits are on `origin/main`, `backup/` branches on `origin/main`
  that have not moved for 7 days, and the `refs/remotes/pr/` refs that no remote fetches. Without
  `--apply` it counts them and names the first few. A `--branch` run skips this.
- `update` stops before it installs when a pull or copy fails. A conflict in a copy leaves `main` as it is and prints the worktree to resolve it in.
- `uninstall` also removes the cline-hooks hooks and the mcp-memory server it added. It keeps the memory service unless `install` created it and no other agent uses it.
- `rule-gate RULE CASES` checks a rule's wording. `CASES` is a JSON list of
  `{"id", "input", "expected"}`. `--agents N` (default 3) cheap-model agents each see only the rule
  text and one case, and answer `VERDICT: <result>` with an optional `UNCLEAR: <wording>` note. The
  command lists each case where agents differ from each other or from `expected` (compared without
  case or extra spaces) and every unclear note. It exits 0 only when there are none, else 1.
  `--harness pi|claude` picks the model command, with `auto` using pi when on PATH.

## What gets installed

| Kind | What it is | Where it goes |
|---|---|---|
| Rules | Always-read instructions | Kiro: one file each in `~/.kiro/steering/`. Claude Code: `~/.claude/rules/llm-prompts.md`. Others: one `AGENTS.md` |
| Skills | `SKILL.md` folders read before a kind of task | Symlinked, so edits show at once |
| Workflows | Step-by-step procedures | Pi only, as prompt templates |
| Agents | Subagent definitions | Claude Code and pi |
| Permissions | `allow`, `ask` and `deny` rules | Claude Code's `~/.claude/settings.json` |

- Permissions: `install` adds only the rules you do not have. A rule you remove is not added again. `uninstall` removes only the rules it added.
- Claude Code agents also install as `<role>-low`, `<role>-mid` and `<role>-deep`, for lookup, mechanical and judgment work.
- Pi also gets extensions and seeded config. See [pi.md](pi.md).

## Config

Files live in the `fai-prompts` folder of `$XDG_CONFIG_HOME`, `$XDG_DATA_HOME`, `$XDG_STATE_HOME`
and `$XDG_CACHE_HOME`, else of `~/.config`, `~/.local/share`, `~/.local/state` and `~/.cache`.
`<config>` is the first of these. With `$LLM_PROMPTS_HOME` set, they live in
`$LLM_PROMPTS_HOME/llm-prompts/{config,data,state,cache}`. With `--root DIR`, the default folders
sit under `DIR`.

`fai-prompts update` moves each tool's files from
`~/.local/share/llm-prompts/<tool>/{config,data,state,cache}` into its current folders. A file
already in the current folder stays, and so does its old copy. SQLite databases, and folders holding
one, stay. `mcp-memory utils migrate-db` moves the memory database from there, unless the current
memory database already exists. A failed move makes the update exit non-zero. Nothing moves with
`$LLM_PROMPTS_HOME` or `--root`.

`fai-prompts settings get TABLE.KEY` prints a setting's value, else its default.
`fai-prompts settings set TABLE.KEY=VALUE` writes one setting to the config file and keeps its other
content. After a `set`, run `fai-prompts update` to apply it.

`fai-prompts settings --check` also lists files that llm-prompts, cline-hooks and mcp-memory left at
their old paths, such as `~/.local/share/llm-prompts/<tool>/{config,data,state,cache}`. Nothing
reads them. The command deletes none of them.

`<config>/internal-names.txt`, `<config>/internal-sources.txt` and each overlay's
`internal-names.txt` list names that must not reach a public remote, one per line. A name in
`internal-sources.txt` shorter than 4 characters is skipped. `CommitGuard` blocks a push or a gh
call that sends one. See [pi.md](pi.md).

`<config>/config.toml` lists the tools `setup` installs:

```toml
[[tools]]
name = "llm-prompts"
source = "~/.llm-prompts/llm-prompts"
ref = "main"        # optional: follow a branch, tag or commit instead of releases
test = "just test"  # optional, local checkouts: run after update rebases local commits
extras = ["semantic"]  # optional: install the tool with these package extras
```

- `source` is a local path. `install.sh` clones each tool into `~/.llm-prompts/<name>` at its newest
  `vX.Y.Z` tag, and the starter config lists those clones. `setup` clones a listed clone that is
  missing. Both clone from `$LLM_PROMPTS_REPO_BASE/<repo>.git` when it is set, else from
  `https://github.com/fayers-ai`.
- `setup` and `update` move a git URL source from an older config to a clone in
  `~/.llm-prompts/<name>` and point `source` at the clone. A clone of a source with a `ref`, or an
  `@ref` in its URL, checks out that ref, and `ref` keeps it following that branch, tag or commit.
- When a git URL source cannot move to a clone, `setup` and `update` stop and say how to fix it.
- A local path is installed as a copy. `update` keeps its local commits on top of the newest release.
  When some conflict with it, `update` saves `main` on a `llm-prompts/conflict-<sha>` branch, keeps only the commits that apply cleanly on `main` and prints how to reapply the rest.
  `update` stashes uncommitted edits and untracked files while it syncs and restores them after.
When they would not apply on the synced main, main stays at its version with the edits in place, and
`update` holds that source. Edits that change while it syncs stay in the stash, and `update` prints
how to reapply them.
- `setup` and `update` stop while an installed copy has edits a reinstall would lose.
- When a source, a plugin or the tool env cannot update, `update` keeps it at its installed version and updates the rest. It then prints `Updated except:` with each cause and exits 3.
- When a reinstall leaves the tools unable to start or missing a script, `setup` and `update` put
  back the previous install. While they reinstall, the tool scripts, such as `cline-hook`, run that
  previous install. If an update is killed before it ends, run `llm-prompts-recover` to put it back.
- `test` runs after `update` changes a local main. A failure or a timeout only prints a warning with how to undo it.
- `fai-prompts settings --check` prints every key with its default and the telemetry install id.
- `fai-prompts settings --id` prints only the telemetry install id, for scripts. With no id yet, it prints nothing and exits 1.
- `fai-prompts settings` runs full screen in the terminal's own text and background colours and
  shows the settings as one list, with each `reviews.repos` repo, each `projects` path with its
  per-project settings, and each `[[tools]]` and `[[plugins]]` entry on its own lines. A per-project
  setting left empty shows the global value. Enter switches a true/false setting or edits a value. A
  list is written as a TOML array or as names split by commas or spaces. `a` adds a repo, a path or
  an entry. `d` resets a value or removes a repo, a path or an entry. shift+up and shift+down move
  an entry. ctrl+s reviews and saves.
- `fai-prompts settings` also shows and edits the settings of cline-hooks and mcp-memory, and saves
  each to that tool's own config file. A tool lists its settings through an `llm_prompts.settings`
  entry point named after it. That entry point returns `{"config_file": ..., "schema": ...}`, where
  `schema` is the JSON schema of its settings. A tool without one shows
  `<tool>: update it to show its settings`. It edits top-level booleans, numbers, strings and lists
  of those, with list items separated by commas or written as a TOML array. It shows a table or a
  field of several types as not editable here, and marks a file value its schema rejects as invalid.

### Automatic updates

At session start, llm-prompts runs `fai-prompts update` in the background when updates exist, and
logs to `auto-update.log` in the data dir. The log names each held checkout, and a blocked run adds
one line naming what blocked it and why, unless another update or update check is running. Only the
latest blocked line stays. It syncs local commits and edits the way `fai-prompts update` does. It
holds a local checkout a live session uses, but not one whose session works in a linked worktree of
it, and a plugin checkout with unpushed commits or edits, at its installed version, and the others
still update. The start-up note names each held source. A source whose update check failed stays at
its installed version, and the others still update. A held tool reinstalls at its installed commit.
A run that would fetch a held git dependency, or a held tool with no installed commit, keeps the
tool env at its installed version. Reload the session when it finishes. Turn it off with:

```toml
[update]
auto = false
```

### Update channel

Updates follow the newest release by default. Set `channel = "lts"` under `[update]` to follow the
rolling `lts` tag instead. Without that tag the checkout stays as it is. A source with its own `ref`
ignores the channel.

```toml
[update]
channel = "lts"
```

### Review limit

`gh pr create` is blocked once you have this many open PRs in a repo. PRs in the merge queue do not
count. `max_in_flight_total` (default 0, off) also blocks `gh pr create` and `contribute` once your
open PRs across every repo matching `total_repos` reach it. `total_repos` lists `host/owner/name`
patterns with `*`, and the host defaults to `github.com`. A key under `[reviews.repos]` is
`owner/repo`, or an owner alone for every repo of that owner. Keys match in any case. An exact repo
beats an owner key, which beats `max_in_flight`. A pi session is AFK from `/afk`, ctrl+shift+y or a
read of the afk skill until `/back` or ctrl+shift+y, and shows AFK in its footer. `/afk` and
ctrl+shift+y turn on the permission system's auto-approve for every scope, and `/back` and
ctrl+shift+y turn that grant off. Forks live at `/back` keep auto-approve for the asks they forward
until they finish, and forks started after `/back` get it only while one of those still runs. A read
of the afk skill does not turn it on. A session that is still AFK from `/afk` or ctrl+shift+y turns
it on again after `/reload`, restart, resume and a move to that branch with `/tree`. A move to a
branch that is not AFK turns it off. Auto-approve turned on with `/permission-system:auto-approve`
or the `/permission-system` config popup stays on after `/reload`, restart and resume, with the same
scopes. While any pi session is AFK, `limit_factor` under `[afk]` scales the review and fork limits
for every session and agent. It defaults to 1 (no change). A value above 1 raises them and a value
below 1 lowers them, rounded down to at least 1. The ask limit does not scale. See the work limit
below:

```toml
[reviews]
max_in_flight = 5
max_in_flight_total = 10
total_repos = ["github.com/owner/*"]

[reviews.repos]
"owner/repo" = 10
"owner" = 20

[afk]
limit_factor = 2
```

### Code quality checks

These settings decide where the code-quality checks of LLM-written code run: in repos created after
you turn this on, and in repos listed under `[quality.repos]`. The first run that sees
`enabled = true` saves the time in `quality-since` in the state dir. Delete that file to reset it.
`agent_gate` blocks `git push` while the branch's changes against the default branch have findings.
Both default to false. The checks run ruff from `PATH` on Python, the repo's `node_modules` eslint
on TypeScript and JavaScript, and pylint from the repo's `.venv` or `PATH` for duplicate Python
code. A check is skipped where its tool is missing. They also flag a new code file that takes a
non-root folder to 8 files or more, when the change grows that folder. The limits apply where the
repo's own ruff or eslint config sets none, and the checks flag changed code over them:

```toml
[quality]
enabled = true
agent_gate = false
max_file_lines = 400
max_function_size = 50
max_complexity = 10

[quality.repos]
"owner/repo" = true
```

A new file over `max_file_lines` is flagged. An existing file may grow up to 10% over
`max_file_lines`, and is flagged only when the change grows it past that. The file-length check
skips test files: files under a `test`, `tests` or `__tests__` folder, `test_*.py` and `*_test.py`,
and `*.test.*` or `*.spec.*` JavaScript and TypeScript files. A Python file grows when it gains
statements other than imports. Any other file grows when it gains lines. Every code-quality check
skips files that `.gitattributes` marks `linguist-generated`.

### Per-directory settings

A `[projects."<path>".<table>]` table overrides these settings for every file and folder under
`<path>`: `max_in_flight` under `[reviews]`, every `[quality]` setting, `max_in_flight` under
`[work]`, and `keep_up_to_date` under `[contribute]`. The path is absolute or starts with `~`. Where
keys nest, the longest one wins. A file in a linked git worktree uses the keys of the same place in
its primary checkout. The work cap and the review limit use the session's or command's folder. A
file check uses the file's own path, and `agent_gate` uses the repo's top level. `[projects]` ranks
above `[reviews.repos]` and `[quality.repos]`, which rank above the global value. Pi reads the work
cap and `max_file_lines` per folder after `fai-prompts update`:

```toml
[projects."~/git/repo".work]
max_in_flight = 5

[projects."~/git/repo/legacy".quality]
enabled = false
```

### No-yap mode

The `no-yap` skill makes the agent tell you only what you must decide, answer or do. Say "use
no-yap" or run the `no-yap` skill to turn it on for a session, and say "stop no-yap" to turn it off.
Pi keeps that choice after compaction. Other agents may lose it after compaction. Turn it on in
every session with:

```toml
[output]
no_yap = true
```

### ADR review

Turn on a rule that each large design decision needs an ADR in `docs/adr/`, reviewed by a human before work builds on it. The `adr` skill holds the format.

```toml
[design]
adr_review = true
```

### Work limit

In pi, each session works on at most this many of your asks at once and queues the rest (default 3,
or `max_work` under `[afk]` while that session is AFK, default 10). The `asks` tool refuses a new
pinned ask once `max_pending` under `[asks]` asks wait on you (default 10, or `max_pending_asks`
under `[afk]` while that session is AFK, default 5). Its message tells the lead to hold the ask or
decide it. Every turn lists each ask marked doing with no live fork or background process. Each work
reply and the work note also flag a doing ask whose forks all finished, and a waiting ask with a
fork that finished since it waited:

```toml
[work]
max_in_flight = 3
```

`pin_user_approval` (default true) tells the lead to pin an ask for each PR that waits on the user's approval. Set it to false to drop that text from the note:

```toml
[work]
pin_user_approval = false
```

`require_tier` under `[forks]` (default true) makes a pi lead name a tier for each writer or team
fork. A `fork` with that role and no `agent`, `model` or `from` is refused, as it would run at the
lead's own model. A writer `fork` on a judgment tier (a `reasoner` or `reviewer` agent, or an opus
model) is refused unless it passes a short `reason`. Set it to false to allow that:

```toml
[forks]
require_tier = false
```

`own_repos` is the one list of repos or projects where agents file issues, PRs, code reviews and
comments without asking, and where AFK decides reversible choices alone. It also names the repos
whose work a GitHub issue tracks. A fork or `work start` on an ask whose work is in one of them and
has no linked issue gets a note naming the `work link <key> <owner/repo#n> issue` fix. The ask's
repos are those of its linked PRs and issues, else the session folder's `origin` remote. Each entry
is a plain text pattern with `*` globs. It is matched against the repo's remote string as written,
in any remote form, including a local path. The default is an empty list, which allows none:

```toml
[work]
own_repos = ["github.com/my-org/*", "*git.example.com*/pkg/Team*", "/srv/git/*"]
```

With `own_repos_guard` on (it is off by default) and `own_repos` not empty, the shell guard blocks a
`gh issue` or `gh pr` write (create, comment, review, edit, close, reopen, merge, delete or lock),
and a `gh api` POST or PATCH, aimed at a repo that no `own_repos` pattern matches. A write with no
repo in it aims at the checkout it runs in, via its `origin` remote, and is blocked where that repo
cannot be resolved. A `gh api graphql` mutation passes only where each node ID resolves to an own
repo. A node ID may be a literal `-f` field, or a variable set by
`id=$(gh api repos/OWNER/REPO/issues/N --jq .node_id)`. Set `own_repos_guard = true` under `[work]`
to turn it on.

`comment_prefix` and `comment_prefix_repos` make agent-written GitHub comments start with a marker.
Both default to empty, which turns the check off. `comment_prefix_repos` takes the same patterns as
`own_repos`. This covers `gh issue comment`, `gh pr comment` and `gh pr review`. It also covers a
`gh api` POST or PATCH to a `comments`, `reviews` or `replies` endpoint, and a `gh api graphql`
comment or review mutation. In a matching repo, the `ArtifactText` guard adds the prefix to a body
that sits in the command. That is a `--body` or `-b` value, a `-f` or `-F` `body=` field, or a
heredoc. A body that already starts with the prefix stays as it is. The guard blocks, naming the
prefix, a body it cannot rewrite safely. That is a `--body-file` or `-F body=@file` file without the
prefix, stdin with no heredoc, or a value the shell expands. A GraphQL mutation resolves its repo
from its literal node IDs, else from the checkout's `origin`.

```toml
[work]
comment_prefix = "[bot] "
comment_prefix_repos = ["github.com/my-org/*"]
```

### Issue priority score

Issues in a repo that a `work.own_repos` pattern matches get a priority score. A repo whose org has no Priority issue fields is skipped.

The org needs a multi-select issue field `Priority flags` and a number field `Times seen`, next to
the single-select field `Priority`. `Priority flags` takes the options in
`llm_prompts/issues/score.py`, and `Priority` takes `Urgent`, `High`, `Medium` and `Low`. The
commands fail with the missing field or option named.

The ranking rules:

<!-- priority-rules:start -->
| Flag | Effect |
| --- | --- |
| Harm | Kind, base 100. It can destroy the user's work or data, or leak a secret. |
| Stops sessions | Kind, base 90. It stops a session or the user's work from continuing. |
| Breaks feature | Kind, base 70. A feature fails or gives wrong results. |
| User impacting | Kind, base 60. The user sees it, but the work goes on. |
| Costly | Kind, base 50. It wastes the user's money. |
| Slow | Kind, base 40. It makes a run take longer. |
| Slows development | Kind, base 40. It slows a PR down on its way to merge. |
| Technical debt | Kind, base 25. Use only when no other kind fits. The code works but is hard to change. |
| Every session | Score x1.5. It hits every session, not only some. |
| No workaround | Score x1.5. The user has no way around it. |
| Rarely used | Score x0.5. The broken path is opt-in, part of one user's setup (a mod or overlay), or a rare path of a common tool. A feature only pi has is not rare. |
| Unproven | Score x0.6. No one has shown the problem happens. |

Base is the top kind times the modifiers. Give Every session or Rarely used, not both.
Activity adds up to 5: 1 each for age (full at 30 days), comments (full at 5), reactions (full at 5), Times seen (full at 5), Low Effort.
Deadline adds up to 30 over 30 days.
Blocking an open issue adds 10, up to 30, plus 25% of the gap to the top base it blocks.
A parent and its sub-issues each add 25% of the gap to the other's base.
A parent's base is the larger of its own and its sub-issue score, the top one plus 25% of each other's, at most double the top. Effort does not scale a parent's score.
An issue blocked by an open one scores x0.7.
Effort scales the score: Low x1, Medium x0.9, High x0.6, no Effort x0.9.
Score is 100 x (1 - e^(-raw/100)). Bands: Urgent from 55.1, High from 39.3, Medium from 22.1, else Low.
Ties: lower Effort, then older, then lower number.
Bots get no score. The triage app does.

| Effort flag | Effect |
| --- | --- |
| Several areas | Adds 1. The body names 2+ repos to change and Open design is NO. |
| Design first | Adds 1. Open design is NO and the body has an Open questions section or a line starting "Open:". |
| Open design | Adds 3. The design is still open, so the size is unknown. |
| Agent only | Adds 0. No step needs the user: no open choice, no review only the user may give (review:human or review:other-human), no secret, no UI or login step, and no device or account the agent lacks. |

Est lines is the expected changed lines, all PRs. Up to 100 adds 0, up to 400 adds 1, over 400 adds 3.
It is required unless Open design is set.
Points pick the Effort: 0 is Low, 1 to 2 is Medium, 3 or more is High.
A parent sums the band floors of its open sub-issues with an Effort, plus 1 per extra one.
<!-- priority-rules:end -->

`fai-prompts issue create -R OWNER/NAME --title T --body-file FILE|- (--flag NAME... | --no-flags) (--effort-flag NAME... | --no-effort-flags) [--lines N]`
files an issue with its flags, `Priority` band and `Effort` band. It accepts only the fai repos and
refuses any other repo, so use plain `gh issue create` there. It prints the score, then the issue
URL on the last line. `fai-prompts issue score [-R OWNER/NAME] N` re-reads the issue and writes its
`Priority` and `Effort` bands. `--flag` or `--no-flags` replaces the stored flags, `--effort-flag`,
`--no-effort-flags` or `--lines` replaces the stored Effort inputs (`Effort flags`, `Est lines`),
and `--times-seen N` raises `Times seen`. `fai-prompts issue score --write [-R OWNER/NAME]... [N]`
scores every open issue a person filed in each repo, or only issue N, and prints them best first. It
writes `Priority score`, `Effort score`, `Priority` and `Effort`, and adds the `needs-flags` label
to an issue with no flags. `--dates` also writes `Start date` and `Target date` (open issues run in
rank order over `work.max_in_flight` parallel lanes, about 4 Medium issues a day per lane), and
`Days taken` for an issue closed in the last 14 days. With `N`, `--dates` plans the dates of every
repo from the stored scores, and without it only the fields of issue N are written.
`fai-prompts issue score --write --dates-only [-R OWNER/NAME]...` scores nothing: it plans and
writes only those dates from the stored scores, and takes no `N` or `--dates`. Both commands need no
`fai-prompts setup` and work with telemetry off.
`fai-prompts issue report -R OWNER/NAME --component C --flag KIND...` sends an anonymous
`issue_sighting` event for a tool repo and sends nothing with telemetry off. A shell guard blocks
raw `gh issue create` for the fai repos that `work.own_repos` matches.

### MCP tool list

In pi, the codemode MCP tool list shows each tool's required args, and its optional args where the
entry stays short. For each server in `full_schema_servers`, it shows every arg with its full nested
type and no caps. Each listed server makes the base context larger. The value is a list of server
names, and a string of names split by commas or spaces also works. The default is empty:

```toml
[mcp]
full_schema_servers = ["memory", "docs"]
```

### Managed tools

In pi, a write or edit under `src/llm_prompts/prompts/` that names an MCP server (`mcp__name__`) or
an npm package (`npm:name`) is blocked unless the setup ships that tool or `managed` lists it. A fix
for another tool belongs in your own config or an overlay. The value is a list of tool names, and
the default is empty:

```toml
[scope]
managed = ["posthog"]
```

### Long sessions

In pi, a main session that has run `compact_turns` turns or `compact_minutes` minutes since its
start or last compaction, or holds `compact_tokens` context tokens, gets a note on its next tool
result. The note tells it to compact at the next task boundary and push more work to forks. It comes
once per start or compaction:

```toml
[session]
compact_turns = 300
compact_minutes = 120
compact_tokens = 300000
```

A pi main session that holds `cache_compact_tokens` context tokens (0 turns this off) and sits idle
compacts itself just before its prompt cache expires, so resuming it costs less. With
`cache_compact_minutes` above 0, up to 30, cache refreshes keep the cache warm and the compaction
waits that long instead:

```toml
[session]
cache_compact_tokens = 150000
cache_compact_minutes = 0
```

### Maintenance mode

Maintenance mode makes the lead handle every PR watch, run retrospectives and look for improvements
to the agent setup. It may open issues for setup problems without asking. In pi and the Claude Code
`fai` mod, each failed tool call is listed, and the lead starts an agent to investigate each new
class of failure. A failure that no later call of its turn acted on is marked, and the lead must act
on it next. Acting means a successful retry, a memory write, a call that starts or steers an agent,
or a `work` add, link or start. A call that starts or steers an agent or a `work` add, link or start
that names a class marks it covered, so later failures of it need no action. A failure stays in each
note until then. It is off by default:

```toml
[maintenance]
enabled = true
```

To keep maintenance mode to one session, set `dir` to the folder that session works in. Only a
session whose working directory is that folder or inside it gets the rule, the failure notes and the
retrospective reminders:

```toml
[maintenance]
enabled = true
dir = "~/git/llm-prompts"
```

In pi, the opt-in watcher sends each lead user turn to a cheap model in the background. The turn
holds the user messages, the replies without thinking, and the tool calls and results, each text,
call and result cut to 2000 characters. One call runs at a time, and the turns that settle during it
go in one more call when it ends. The model flags issues no later step acted on, and setup problems.
Each finding with a confidence of 0.7 or more reaches the lead as a session message when the call
ends, which a reload keeps. A finding wakes an idle lead. The watcher needs `watcher_model` and
never falls back to the main model. `watcher_budget_usd` caps its spend per session, and 0 sets no
cap. The watcher skips a call whose most cost, at the model's token rates, would overrun the cap. A
model without rates is checked only after each call. Once the cap is reached, a note says so and the
watcher stops. Each call sends a `watcher` telemetry event with numbers only (see
[telemetry](telemetry.md)). Each call's tokens and cost count in the context-total footer and the
session totals. Delegates are not watched:

```toml
[maintenance]
enabled = true

[watcher]
maintenance = true
maintenance_model = "<provider>/<id>"
maintenance_budget_usd = 2
```

The memory watcher works the same way in any pi lead session, with or without maintenance mode. It
lists the lasting user preferences and facts a turn shows as memory candidates. It lists each new
piece of work the user asked for as new work. The memory candidates go in a session message that
waits for the next turn without waking the lead. The lead writes them itself, unless
`watcher.distill` is on and the distill watcher writes them. New work goes only to the distill
watcher, never to the lead. It also saves them in the pi session as a `memory-candidates` entry,
`{"findings": [{"kind": "memory_candidates", "quote": "..."}]}`, for other tools to read. With both
watchers on the same model, one call serves both and its cost splits evenly between their budgets.
Each budget stops only its own watcher. A config with the old
`maintenance.watcher_memories = "suggest"` and no `watcher.memory` turns the memory watcher on with
`watcher.maintenance_model` and `watcher.maintenance_budget_usd`:

```toml
[watcher]
memory = true
memory_model = "<provider>/<id>"
memory_budget_usd = 1
```

The maintenance and memory watchers also check each fork's turns from the lead session. Their
findings reach the lead, each line starting `fork <name>:`, and the fork sees none. The frustration,
distill, work, agreeability and yappiness watchers, each custom watcher, the failure notes and the
retrospective reminder check only the lead.

In pi, each watcher's findings also show as a notice in the UI when they arrive. `/watcher` shows each watcher's state, spend and recent findings, which a reload keeps.

To add a watcher, add a `[[watcher.custom]]` table, then a `[[watcher.custom.findings]]` table for
each finding it flags. A finding's `name` is a name you choose, and its `look_for` says what the
watcher looks for. A finding shows as its name with spaces, such as `forgot instruction`. A
`[watcher.custom.flags]` table that maps each finding name to its `look_for` text also works, but an
entry must not have both. `scope = "lead"` (the default) watches every pi lead session, and
`"maintenance"` only maintenance mode. `trigger = "turn"` (the default) sends the watcher each
finished turn, and `"user_message"` sends it each user message as the user sends it. A
`user_message` watcher runs in the background, and its findings reach the agent as a note in that
same run. `model` and `budget_usd` work like the built-in ones. `enabled = false` turns it off.
`session_entry` saves its findings in the pi session as an entry of that custom type, in the memory
watcher's shape. Watchers on the same model share one call per turn, unless a watcher sets
`isolate = true`, which gives it its own call. A shared call whose reply is not valid JSON is asked
again once for each watcher alone. `context` lists the names of context sources, which an extension
registers. Built in: `work-asks` (open asks of this repo's sessions), `forks` (live forks and the
asks they staff), and `memory-tasks` (open memory tasks). Also built in: `github-issues` (open
issues of the GitHub repos that `own_repos` under `[work]` lists with no glob) and
`tracked-projects` (the session folder's memory project, when a pattern of `own_repos` under
`[work]` matches it). A pattern may match its `origin` repo, its `origin` `host/path` or its own
name. The `fai` mod has no `work-asks` or `tracked-projects`. Before each call, the sources a
watcher names add a "Known work" block to the prompt. A source that fails or takes over 300 ms adds
nothing, and a name with no source shows in `/watcher`. `fai-prompts settings` reports a malformed
entry:

```toml
[[watcher.custom]]
name = "forgetting"
label = "Forgetting watcher"
model = "<provider>/<id>"
budget_usd = 1

[[watcher.custom.findings]]
name = "forgot_instruction"
look_for = "the agent did something the user or a rule told it not to, or asked for something it was already told."

[[watcher.custom]]
name = "tool-use"
label = "Tool-use watcher"
model = "<provider>/<id>"
scope = "maintenance"

[[watcher.custom.findings]]
name = "wasteful_tool_use"
look_for = "the agent repeated a call with the same result, read a whole large file for one fact, or ran many calls where one would do."
```

A tool watcher acts on another watcher's findings with MCP tools. `tools` lists the
`mcp__<server>__<tool>` tools it may call, `after` names the watcher whose findings it acts on,
which must not be a tool watcher, and `task` says what to do with them. When that watcher flags a
turn, pi runs the tool watcher as a `pi -p` child with only those tools and its MCP servers exposed
directly, in its own directory under `pi-context/tool-watcher`. The child turns off the user's other
MCP servers. The text of each context source in its `context` goes into the child's message.
`isolate` does not apply to a tool watcher, which always runs alone, and setting it fails the config
check. The other watcher's findings are held until its tool watchers end, then sent with their
findings in one session message, or alone when they find nothing or fail. Tool watchers run one at a
time. The child is stopped after 2 minutes, 10 turns, or once it spends the rest of its budget, and
on session shutdown. Its spend counts against its budget even when it fails, and a stopped child is
charged the most a message in flight can cost. When the child fails, a note says so, and other tool
watchers keep their findings. `watcher.extensions` lists extension paths the child loads. When it is
empty, the child loads every extension that registers a model provider.

The old `[memory]` keys `watcher`, `watcher_model`, `watcher_budget_usd`, `distill` and `distill_budget_usd` still work as deprecated aliases. The new key wins when both are set.

The built-in distill watcher is a tool watcher after the memory watcher. `watcher.distill = true`
turns it on, on `watcher.memory_model`, and `watcher.distill_budget_usd` caps its spend. For each
memory candidate it finds the project with `get_project_for_path`, searches memory, skips a fact
memory already holds, adds each new fact, and creates an entity where none fits. A fact the user
said gets provenance `user`, and any other fact `inferred`. For each `new work` item with no task of
the same goal, it creates a `task/` entity with the user's goal. The task has status `planned` and
an `implements` relation to its `feature/` entity, which is `part-of` the project. It lists each
fact and task it added as `memory added`:

```toml
[watcher]
distill = true
distill_budget_usd = 1

[watcher]
extensions = ["~/path/to/provider-extension"]

[[watcher.custom]]
name = "linker"
after = "memory"
tools = ["mcp__memory__search_nodes", "mcp__memory__create_relations"]
task = "Relate each memory candidate's entity to the feature it concerns."
model = "<provider>/<id>"

[[watcher.custom.findings]]
name = "linked"
look_for = "each relation you created."
```

The `fai` mods plugin runs no tool watchers.

An action watcher checks a tool call before it runs. `before` lists the pi tool names it checks,
such as `bash` or `write`. It sees the tool name and input, not the turn, and does not run after
turns. A call over 20000 characters fails the check. A finding over the confidence threshold, or a
check that fails, asks the user to allow the call once. In a headless session, or when the user says
no, pi blocks the call. The agent cannot allow it. With `dry_run = true` it only shows a notice.
`budget_usd` does not apply to an action watcher. An overlay can add watchers in a `watchers.toml`
file of `[[watcher.custom]]` tables at its prompt root. A `config.toml` entry with the same name
replaces it:

```toml
[[watcher.custom]]
name = "secrets"
before = ["bash", "write", "edit"]
model = "<provider>/<id>"

[watcher.custom.flags]
secret = "the call writes or prints a credential or private key."
```

The built-in frustration watcher runs in every pi lead session, in or out of maintenance mode.
`watcher.frustration = true` turns it on, on `watcher.frustration_model`, and
`watcher.frustration_budget_usd` caps its spend. It flags a user who is annoyed or repeats a
correction (`frustration`). Its note tells the lead to stop, re-read the user's latest ask, then
change course or track a fix:

```toml
[watcher]
frustration = true
frustration_model = "<provider>/<id>"
```

The built-in work watcher checks each lead turn against the work asks, open issues, live forks and
memory tasks. `watcher.work = true` turns it on, on `watcher.work_model`, and
`watcher.work_budget_usd` caps its spend. It flags work that has no ask (`new_ask`) and work that
overlaps an existing ask, open issue, live fork or open memory task (`overlap_ask`, `overlap_issue`,
`overlap_fork`, `overlap_task`). It also flags a turn that works on an open memory task with no
issue or ticket (`untracked_task`). It then reminds the agent to file one and link it. This holds
only for the session folder's project, when a pattern of `own_repos` under `[work]` matches its
`origin` repo, its `origin` `host/path` or its own name. It never files one. An empty `own_repos`
turns this flag off. A turn that already holds a `work` add or link, directly or in a `codemode`
script, is not sent to it. `watcher.work_dry_run` defaults to false. When true, the watcher runs in
dry run. It sees the same prompt and tools, and each action it finds is only logged, as
`would: work add: "..."`. The log is in `/watcher`, the saved watcher state and the watcher
telemetry event (outcome `would`). No note goes to the agent. When false, each finding goes to the
agent as a note. A `[[watcher.custom]]` entry takes `dry_run = true` for the same behaviour. The
`fai` mod runs the work watcher too, without work asks to compare against:

```toml
[watcher]
work = true
work_model = "<provider>/<id>"
```

The built-in agreeability watcher flags a run of plain approvals of the lead's proposals
(`agreeable_run`), so the lead can check that the user still weighs each proposal.
`watcher.agreeability = true` turns it on, on `watcher.agreeability_model`, and
`watcher.agreeability_budget_usd` caps its spend. It reads the last lead replies with the user's
answer to each, runs only after 3 user turns since the session start or its last finding, and stays
off while the session is AFK:

```toml
[watcher]
agreeability = true
agreeability_model = "<provider>/<id>"
```

The built-in yappiness watcher flags parts of the lead's reply that the user did not ask for and
does not need to decide, answer or do (`yappy_reply`), such as a long status recap or a narrated
process. It sends the lead a note and does not block the reply, unless
`watcher.yappiness_block = true` makes each turn wait for the watcher and hand a flagged reply back
to the lead to rewrite shorter in the same turn. `watcher.yappiness = true` turns it on, on
`watcher.yappiness_model`, and `watcher.yappiness_budget_usd` caps its spend. It reads each turn's
user message and the lead's replies, and works whether or not `output.no_yap` is on:

```toml
[watcher]
yappiness = true
yappiness_model = "<provider>/<id>"
```

With `claude.mods` on, install writes these watcher settings into the `fai` mods plugin as
`watchers.json`, with a Claude Code model in place of each pi model. `watcher.claude_model` (default
`haiku`) sets the memory watcher's model and the default for each `[[watcher.custom]]` entry, and an
entry's `claude_model` overrides it. The mod sends each main-session turn with a new user message to
the watchers whose `scope` is `"lead"` and `trigger` is `"turn"`, one call per model at a time.
Their findings go into the next prompt and the status line, and `/watcher` lists each watcher's
model, calls and recent findings. Claude Code reports no cost for these calls, so the mod does not
check `watcher_budget_usd` or `budget_usd`. The mod also checks each call of an action watcher's
`before` tools, matching the tool name in any case, so `bash` also matches `Bash`. It denies a
flagged call, or one it could not check, with no prompt to allow it. A dry-run watcher only shows a
toast:

```toml
[watcher]
claude_model = "haiku"

[[watcher.custom]]
name = "forgetting"
claude_model = "claude-sonnet-5"
```

An overlay adds context sources for a watcher's `context` list. Each
`<package>/prompts/watcher-sources/<name>.js` calls `registerSource(name, async (delta) => text)`
from `../watcher/index.js`. Install merges these files over the core ones, a later name winning,
into the pi extensions and the Claude Code mods plugin, and each loads them when a session starts.

### Claude Code plugin skills in pi

Pi loads the skills of every Claude Code plugin enabled in `~/.claude/settings.json` (default on). Turn it off when a pi extension adds those skills only in the repos where they apply:

```toml
[pi]
claude_plugin_skills = false
```

### Collapsed turns in pi

Pi folds the tool rows between two messages behind a one-line summary above them, as soon as the
next message appears. The summary shows the tool count, duration and context growth over the folded
calls (default off). User messages and replies stay shown. Running tool rows show only their call
line. Thinking text and text written before a tool call are hidden. Ctrl+O, or a click on the
summary line in fullscreen mode, expands them. Failed tool rows stay shown. Turn it on, then run
`fai-prompts update`:

```toml
[pi]
collapse_turns = true
```

### Shell directory in pi

A `cd` in pi's bash tool stays in effect for later calls while it stays inside the session
directory. Relative paths in the file tools and the `process` tool follow it. A `cd` outside the
session directory puts the shell back there, and the result says to use `change_dir`. `shell_dirs`
lists more directories where a `cd` stays in effect. Set it, then run `fai-prompts update`:

```toml
[tuning]
shell_dirs = ["~/git"]
```

### Claude Code mods

Installs the `fai` plugin into `~/.claude/skills/fai` as a Claude Code skills-directory plugin
(default on). Its mod adds the context use, the prompt cache, the tokens billed since Claude Code
started (a resumed session starts again from zero) with their pace per minute, the session cost and
the pending asks to the status line. It also adds an `asks` tool to pin and resolve them. It
compacts an idle session whose context is at least half full a minute before its prompt cache
expires. A session that nothing draws, such as `claude -p`, is not offered `AskUserQuestion` or
`asks`. Its `fork` tool runs a task in a background agent. A reader agent may not edit files, start
agents or call an MCP tool with "write" in its name. A writer agent works in its own git worktree
under `<repo>-worktrees/`. When its turn ends, its commits land on the main checkout by
fast-forward, unless they hold a fixup commit, the home directory path or a match of the plugin's
`private_names` option. A team agent is a writer that forks readers and writers of its own. Its
writers' commits land in its worktree, and each member's result goes to the team as a message. The
team's commits land and its result arrives once its members finish. Other forks may not fork.
`fork_resume` sends a running fork a new task. `fork_list` shows the caller's forks, each with its
role and state, and a writer's or team's worktree and branch. The first reply to each typed prompt
shows a one-line `>` quote of that prompt, and a reply line `> #uN` shows the quote of prompt N. It
also adds four commands:

- `/asks` lists the pending asks.
- `/answer <id> <text>` resolves an ask and sends the answer to the model as a user message.
- `/state` shows the git branch, its tracking state, the dirty file count and the pending asks.
- `/watcher` lists each [watcher](#maintenance-mode)'s model, calls and recent findings.

The mod needs Claude Code 2.1.287 or newer, and `update` skips it with a warning on an older version. Turn it off with:

```toml
[claude]
mods = false
```

`update` sets `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` in `~/.claude/settings.json` unless it is already set. Turn on Claude Code's experimental Code Mode the same way with:

```toml
[claude]
code_mode = true
```

Run `fai-prompts update` after editing the file by hand. `fai-prompts settings` runs it for you.

### Plugins

`[[plugins]]` installs skills and agents from a git repo with a `skills/**/SKILL.md` layout:

```toml
[[plugins]]
name = "mattpocock-skills"
source = "https://github.com/mattpocock/skills.git"
ref = "main"                      # optional
skills = ["tdd", "code-review"]   # optional, default all
```

`update` resets each plugin in `<config>/plugin-sources/<name>` to its upstream tip. A plugin's
`agents/` install for Claude Code and pi. Its `commands/`, `hooks/` and MCP or LSP servers are
ignored. A built-in or overlay skill or agent wins over a plugin one with the same name.

A plugin with `command` instead of `source` installs the skill that `<command> --skill` prints, with
`description` as its frontmatter when the output has none. `herdr`, `hc` and `herdr-app` are added
this way when they are on PATH. Each session start reruns `--skill` for a binary that changed since,
and installs a skill for a newly found one.

## Overlays

An overlay is a package that adds rules, skills and agents on top of the core set. [mcp-memory](https://github.com/fayers-ai/memory) is one. Register it under the `llm_prompts` entry point group:

```toml
[project.entry-points."llm_prompts"]
my-overlay = "my_package"
```

Prompts go in `<package>/prompts/`:

```
shared/rules/                 rules for all agents
shared/skills/                skills for all agents
shared/agents/                subagents for claude-code and pi
kiro/rules/                   kiro-only rules
claude-code/agents/           claude-code-only subagents
claude-code/permissions.json  rules for ~/.claude/settings.json
pi/settings.json              pi packages for ~/.pi/agent/settings.json
pi/extensions/                pi extensions
pi/seed/                      files copied into the pi agent dir only where absent
```

An overlay rule or workflow replaces the core one. Skill files add to the core skill. Agent
frontmatter merges, `tools` are appended, and a non-blank body replaces core's. `pi/seed` JSON is
deep merged over core, and other seed files replace it.

## Kiro

Kiro needs an agent config that points at the installed files:

```bash
fai-prompts install kiro --agent-config ~/.kiro/agents/my-agent.json
```

This adds the steering files and skills. When cline-hooks and mcp-memory are installed, it also adds
the hooks, the memory server and auto-approval for the memory tools. To start from scratch, create
the file with `{"name": "my-agent", "description": "My agent", "tools": ["*"]}` first.

## Development

Point `config.toml` at local checkouts, such as `source = "~/llm-prompts"`. `update` picks up prompt edits at once. See [CONTRIBUTING.md](../CONTRIBUTING.md).
