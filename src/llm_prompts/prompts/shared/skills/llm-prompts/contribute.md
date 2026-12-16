# Opening a PR

Read the TARGET repo's AGENTS.md (else CONTRIBUTING.md) and `.github/PULL_REQUEST_TEMPLATE.md`, never another repo's.

- MUST open every PR as a draft until review is clean. MUST run `ready --undo` on an existing ready PR when work on it starts.
  MUST NOT request reviewers unasked.
- MUST NOT rewrite an approved PR's commits. New work MUST get its own commit and PR.
- MUST get different-model review and fix notes until re-review has none, reply to and resolve each addressed thread in its thread
  {{ ("(start each reply with `" ~ setting("work.comment_prefix") | trim ~ "`)") if setting("work.comment_prefix") }},
  then MUST run `contribute ready --tool NAME N --tier TIER` without waiting for CI. It sets squash auto-merge and `review:<tier>`.
  It refuses failed CI, `blocked*` labels but `blocked:dependencies`, and open threads the repo requires resolved. MUST NOT use `--admin`.
  What each tier needs: <{{ ci_url() }}#blocked-prs>.
- MUST use `--tier agent` by default. MUST use `--tier human` on the `edit.md` section 7 criteria, and MUST ready a `review:human` PR that way, never leave it a draft.
  Copilot approving an owner PR's `local-review`-passed head sets `review:agent` unless a human tier is set.
  MUST NOT wait for Copilot on a draft or agent-tier PR.
- Outside the tools (e.g. {{ ci_repo }}), MUST pass `--repo OWNER/NAME`, not `--tool`, and open drafts with `contribute open` plus `--closes N` per closed issue.
{% if AGENT != "pi" %}
- `watch gh-pr` MUST add `--until comments`, and on ready PRs `--until blocked`.
{% endif %}

## Prompt sources (`**/prompts/**`)

Use `fai-prompts contribute`, never a manual branch. Each worktree branch is a PR:

- MUST work in a `git worktree` on your own branch from `origin/main`.
  `list` shows worktree states and oversized diffs offline.
- A change needing an unmerged change MUST wait for that PR to merge.
  `sync` skips a branch holding another worktree's or local `main` commits.
- `sync --tool NAME --branch B` records the worktree: `sync` squashes it into local `main` and pulls, no push.
- `sync --tool NAME --why B "TEXT"` records B's PR Why locally and MUST precede `--ready`. `sync` skips a PR with an empty section.
- `sync --tool NAME --ready B` lets `sync --apply` push B as `<login>/contribute/B` and open its PR (ready with `--reviewed B`) per the template,
  then refresh its What and title. `--local B` reverses it. `--forget B` drops it.
- `sync --rescan` records open PR worktrees. `--only B` syncs B.
- `sync` is a dry run until `--apply`. It rebases onto `origin/main` unless approved, runs CI, pushes.
  It force-pushes only a PR unchanged remotely since last sync.
  `--apply` removes merged branches and worktrees, in other repos too. A delegate MUST NOT run it unless tasked.
- `update --apply` rebases open PRs behind `main`, not auto-merge PRs unless `--include-auto-merge`/`--pr`.
- MUST NOT edit local `main` by hand. `update` copies ready worktrees into it and installs. On a conflict, MUST resolve, `git add`, rerun.

## Other

- MUST keep primary checkouts on `main` and land from worktrees.
- PRs SHOULD target `main`. Link cross-repo PRs only via `sync --depends-on` (`TOOL:BRANCH`/`owner/repo#N`).
  MUST NOT carry another open PR's commits or add rebase notes.
- Shared CI logic MUST live in {{ ci_repo }}. Others MUST import it.
- Without `WRITE`/`MAINTAIN`/`ADMIN` permission (`gh repo view --json viewerPermission`), push to a `gh repo fork --remote` fork, else `git push -u origin <branch>`.
  Then `gh pr create --draft --fill` (`--head <user>:<branch>` for a fork).
- MUST fold each PR change into its commit via `--fixup` and autosquash, push with `--force-with-lease`,
  edit the PR in place.

## Before opening

- MUST set the issue's status per `{{SKILL_DIR}}/issue-rules.md`: `In progress` at writer start.
- Changed prompts MUST stay within size budget. In llm-prompts, SHOULD link CI size-report.
- Before each push, MUST pass the repo check (`just` where present). A manual PR branch MUST hold one commit in `origin/main..HEAD`.
{% if AGENT == "pi" %}
  MUST push with a timeout, `--force-with-lease` only after a rewrite.
  MUST NOT wait on CI (no `--wait` or ongoing watch). One-shot `watch gh-pr` reads are fine.
{% else %}
  MUST push with a timeout, `--force-with-lease` only after a rewrite. After each PR create or update, MUST watch and fix CI.
{% endif %}

## PR content

- Follow the template (What/Why, optional Dependencies/Issues: `Refs #<n>`). MUST pipe the body to `contribute check-body -`
  and to `gh pr create/edit --body-file -`, never a saved file. Edit from `gh pr view <n> --json body -q .body`.
- `sync` writes the recorded Why. A body edit MUST NOT contain `<!--`. Sync marks What bullets `[](#sync)`.
- Title: first commit's subject plus `(+N more)`. A multi-commit PR MUST set `--title B "TEXT"`.
- Description: at most 3 short full-sentence WHAT/WHY bullets per section, no HOW, process notes or restated title/diff.
- MUST post an eagle-vision plan dir you used or the user names once as a PR comment:
  `uv run --script "{{SKILL_DIR}}/../eagle-vision/focus.py" comment <dir> | gh pr comment <pr> --body-file -`. MUST NOT put it in the description.
- A comment on a PR's state MUST first re-read it: `watch gh-pr <n> --until ci`.
