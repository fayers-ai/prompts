# Opening a PR

Read the TARGET repo's AGENTS.md (else CONTRIBUTING.md) and `.github/PULL_REQUEST_TEMPLATE.md`, never another repo's.

- MUST open every PR as a draft until review is clean, and make a ready PR a draft before pushing to it (`sync --apply` does, else `ready --undo`).
  MUST NOT request reviewers unasked.
- MUST NOT rewrite commits backing an approved PR. New work MUST get its own commit and PR.
- MUST get different-model review and fix notes until re-review has none, then MUST run `contribute ready --tool NAME N --tier TIER`
  without waiting for CI, marking it ready with squash auto-merge and `review:<tier>`. It refuses failed CI and `blocked*` labels but `blocked:dependencies`. MUST NOT use `--admin`.
  What each tier needs: <{{ ci_url() }}#blocked-prs>.
- MUST use `--tier agent` unless the repo's rules need a human. Copilot approving an owner PR sets `review:agent`.
  Any other `--tier agent` PR needs a human.
- Outside the tools (e.g. {{ ci_repo }}), MUST pass `--repo OWNER/NAME`, not `--tool`, and open drafts with `contribute open`.
{% if AGENT != "pi" %}
- `watch gh-pr` MUST add `--until comments`, and on ready PRs `--until blocked`.
{% endif %}

## Prompt sources (`**/prompts/**`)

Use `llm-prompts contribute`, never a manual branch. Each worktree branch is a PR:

- MUST work in a `git worktree` on your own branch from `origin/main`.
  `list` shows each worktree's state offline, flagging diffs over the PR line guideline.
- A change needing an unmerged same-repo change MUST go in that change's worktree and PR, not stacked.
  `sync` skips a branch holding another worktree's or local `main` commits.
- `sync --tool NAME --branch B` records the worktree locally: `sync` squashes it into local `main` and pulls, never pushing.
- `sync --tool NAME --why B "TEXT"` records B's PR Why, local only, and MUST precede `--ready`. `sync` skips a PR with an empty required section.
- `sync --tool NAME --ready B` lets `sync --apply` push B as `<login>/contribute/B` and open its PR (ready with `--reviewed B`) per the template,
  then refresh its What, and its title only if sync wrote it. `--local B` reverses it. `--forget B` drops it.
- `sync --rescan` records your open PRs' worktrees. `--only B` syncs B.
- `sync` is a dry run until `--apply`. It rebases onto `origin/main` unless approved, runs CI and pushes.
  It force-pushes only a PR unchanged remotely since last sync. After a merge, `--apply` removes the worktree and branch.
- `update --apply` rebases open PRs behind `main`, leaving auto-merge PRs to the rebase queue unless `--include-auto-merge` or `--pr` names them.
- MUST NOT edit local `main` by hand. `update` copies ready worktrees into it, then installs. On a conflict naming a worktree, MUST resolve its files, `git add`, rerun.

## Other

- `contribute` uses GH_TOKEN/GITHUB_TOKEN without gh.
- MUST keep each primary checkout on `main`, work in a worktree, never a fresh clone.
- Every PR SHOULD target `main`. Link cross-repo PRs only via `sync --depends-on` (`TOOL:BRANCH`/`owner/repo#N`).
  MUST NOT copy another PR's commits or add rebase notes.
- Shared CI logic MUST live in {{ ci_repo }}. Other repos MUST import it.
- Check push access: `gh repo view --json viewerPermission`. Without `WRITE`/`MAINTAIN`/`ADMIN`, push to a fork from `gh repo fork --remote`, else `git push -u origin <branch>`.
  Then `gh pr create --draft --fill` (`--head <user>:<branch>` for a fork).
- To change your own PR, MUST fold each change into its commit with `git commit --fixup=<sha>` and an autosquash rebase, push with `--force-with-lease`
  and edit the PR in place. MUST close only a dropped PR.

## Before opening

- MUST set the issue's status per `{{SKILL_DIR}}/issue-rules.md`: `In progress` at writer start.
- Changed prompts MUST stay within size budget. In llm-prompts, SHOULD link CI size-report.
- Before each push, MUST pass the repo check (`just` where present). A manual PR branch MUST hold one commit in `origin/main..HEAD`.
{% if AGENT == "pi" %}
  MUST push with a timeout, `--force-with-lease` only after a rewrite.
  MUST NOT wait on CI (no `--wait`, no blocking or background watch). One-shot `watch gh-pr` reads are fine.
{% else %}
  MUST push with a timeout, `--force-with-lease` only after a rewrite. After each PR create or update, MUST watch CI and fix failures.
{% endif %}

## PR content

- Follow the template (What/Why, optional Dependencies/Issues: `Refs #<n>`). MUST pipe the body to `contribute check-body -`
  and to `gh pr create/edit --body-file -`, never a saved file. Edit from `gh pr view <n> --json body -q .body`.
- `sync` writes the recorded Why. A body edit MUST NOT contain `<!--`. Sync marks What bullets `[](#sync)`.
- Title: first commit's subject plus `(+N more)`. A multi-commit PR MUST set `--title B "TEXT"`.
- Description: at most 3 short full-sentence WHAT/WHY bullets per section, no HOW, process notes or restated title/diff.
- MUST post an eagle-vision plan dir you used or the user names once as a PR comment:
  `uv run --script "{{SKILL_DIR}}/../eagle-vision/focus.py" comment <dir> | gh pr comment <pr> --body-file -`. MUST NOT put it in the description.
- A PR comment on a PR's state MUST first re-read it: `watch gh-pr <n> --until ci`.
