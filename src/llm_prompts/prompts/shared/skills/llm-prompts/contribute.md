# Opening a PR

Read the TARGET repo's AGENTS.md (else CONTRIBUTING.md) and `.github/PULL_REQUEST_TEMPLATE.md`.

- MUST open every PR as a draft until review is clean, and run `ready --undo` on a ready PR when work on it starts. MUST NOT request reviewers unasked.
- MUST NOT rewrite an approved PR's commits. New work gets its own commit and PR.
- MUST get review from {% if cross_author_delegates() %}a model by a different author{% else %}a different model{% endif %} from the writer's and fix notes until re-review has none, reply to and resolve each addressed thread
  {{ ("(start each reply with `" ~ setting("work.comment_prefix") | trim ~ "`)") if setting("work.comment_prefix") }}.
  Resolve only fixed threads. Leave a wrong thread open, reason in report. No user step.
  GitHub: `gh api graphql -f query='{repository(owner:"O",name:"R"){pullRequest(number:N){reviewThreads(first:100){
  nodes{id isResolved comments(first:1){nodes{databaseId}}}}}}}'`.
  Resolve: `gh api graphql -f query='mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{isResolved}}}' -f id=PRRT_...`,
  then MUST run `contribute ready --tool NAME N --tier TIER` without waiting for CI. It sets squash auto-merge and `review:<tier>`.
  It refuses failed CI, `blocked*` labels but `blocked:dependencies`, and required-resolved open threads. MUST NOT use `--admin`.
  Tiers: <{{ ci_url() }}#blocked-prs>.
- MUST use `--tier agent` by default, `--tier human` on the `edit.md` section 7 criteria, and MUST ready a `review:human` PR that way.
  Copilot approving an owner PR's `local-review`-passed head sets `review:agent` unless human tier.
  MUST NOT wait for Copilot on a draft or agent-tier PR.
- Outside the tools (e.g. {{ ci_repo }}), MUST pass `--repo OWNER/NAME`, not `--tool`, and open drafts with `contribute open --closes N` per closed issue.
{% if not has_fai_feature("work-pr-events") %}
- `watch gh-pr` MUST add `--until comments`, and on ready PRs `--until blocked`.
{% endif %}

## Prompt sources (`**/prompts/**`)

Use `fai-prompts contribute`, never a manual branch. Each worktree branch is a PR:

- MUST work in a `git worktree` on your own branch from `origin/main`, keep primary checkouts on `main`.
  `list` shows worktree states.
- A change B on an unmerged change A MUST start from A's tip and run `sync --depends-on B TOOL:A`. `sync` holds B local until A merges, then rebases and pushes.
- `sync --tool NAME --branch B` records the worktree: `sync` squashes it into local `main`, no push.
- `sync --tool NAME --why B "TEXT"` records B's PR Why and MUST precede `--ready`. `sync` skips an empty-section PR.
- `sync --tool NAME --ready B` lets `sync --apply` push B as `<login>/contribute/B` and open its PR (ready with `--reviewed B`) per the template,
  and refreshes its What and title. `--local B` reverses it. `--forget B` drops it.
- `sync --rescan` records open PR worktrees. `--only B` syncs B.
- `sync` is a dry run until `--apply`. It rebases onto `origin/main` unless approved, runs CI, pushes.
  It force-pushes only a PR unchanged remotely.
  `--apply` removes merged branches and worktrees. A delegate MUST NOT run it untasked.
- `update --apply` rebases open PRs behind `main`, not auto-merge PRs unless `--include-auto-merge`/`--pr`.
- MUST NOT edit local `main` by hand. `update` copies ready worktrees into it and installs.

## Other

- PRs SHOULD target `main`. Cross-repo PRs link via `--depends-on` (`TOOL:BRANCH`/`owner/repo#N`).
  A PR MUST NOT carry another open PR's commits.
- Shared CI logic MUST live in {{ ci_repo }}, imported by others.
- Without `WRITE`/`MAINTAIN`/`ADMIN` permission (`gh repo view --json viewerPermission`), push to a `gh repo fork --remote` fork, else `git push -u origin <branch>`.
  Then `gh pr create --draft --fill` (`--head <user>:<branch>` on a fork).
- MUST fold each PR change into its commit via `--fixup` and autosquash, push with `--force-with-lease`,
  edit the PR in place.

## Before opening

- MUST set the issue's status per `{{SKILL_DIR}}/issue-rules.md`: `In progress` at writer start.
- Changed prompts MUST fit the size budget.
- Before each push, MUST pass the repo check (`just` if present). A manual PR branch MUST hold one commit past `origin/main`.
{% if has_fai_feature("work-pr-events") %}
  MUST push with a timeout, `--force-with-lease` only after a rewrite.
  MUST NOT wait on CI (no `--wait` or ongoing watch). One-shot `watch gh-pr` is fine.
{% else %}
  MUST push with a timeout, `--force-with-lease` only after a rewrite. After each PR create or update, MUST watch and fix CI.
{% endif %}

## PR content

- Follow the template (What/Why, optional Dependencies/Issues `Refs #<n>`). MUST pipe the body to `contribute check-body -`
  and to `gh pr create/edit --body-file -`. Edit from `gh pr view <n> --json body -q .body`.
- `sync` writes the recorded Why and marks What bullets `[](#sync)`. A body edit MUST NOT contain `<!--`.
- Title: first commit's subject plus `(+N more)`. Multi-commit PRs MUST set `--title B "TEXT"`. No issue number.
- Description: at most 3 short full-sentence WHAT/WHY bullets per section, no HOW, process notes or restated title/diff.
- MUST post a used or user-named eagle-vision plan dir once as a PR comment:
  `uv run --script "{{SKILL_DIR}}/../eagle-vision/focus.py" comment <dir> | gh pr comment <pr> --body-file -`.
- Before commenting on a PR's state, MUST re-read it: `watch gh-pr <n> --until ci`.
