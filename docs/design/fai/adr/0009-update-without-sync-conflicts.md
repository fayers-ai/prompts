# 0009 Updates never replay local commits

## Status

Proposed.

## Context

- Issue [#3398](https://github.com/fayers-ai/prompts/issues/3398) asks for an update process that never leaves a conflict branch or a blocked local main. Earlier fixes are #2403, #2402 and #1272.
- An update points `refs/llm-prompts/upstream` at the target (`point_upstream()` in `src/llm_prompts/git/main_sync.py`). It then brings local main onto it.
- When local main holds commits that upstream lacks, `_build_sync()` replays them one by one on the new upstream. It skips commits that a merged PR or a squash already covers, and it reuses saved conflict resolutions (rerere).
- A replay conflicts when a local commit and an upstream change touch the same lines, such as `pyproject.toml`. The sync then sets the commits aside on an `llm-prompts/conflict-*` branch, or leaves local main waiting in the resolve worktree (`llm-prompts-resolve`).
- Every conflict has the same cause: local main carries commits of its own. The checkout is both the installed copy and a place to develop.
- Local commits reach main in two ways. A user edits the checkout and commits there. `contribute sync` squashes a worktree branch into local main before its PR merges, and the PR may then reach upstream as a different squash.

| Option for local work | Conflict free | Cost |
| --- | --- | --- |
| Keep replaying, add more resolution helpers | No, a new overlap still conflicts | Grows with each case |
| Merge upstream instead of rebase | No, merge conflicts remain | Lower |
| Local main is a mirror, local work lives off main | Yes | Moves existing local commits once |

## Decision

Local main is a mirror of the update target. It never holds a commit that upstream lacks.

### Rules for local main

- An update only moves local main to the target. It never replays a commit. A clean tree gives a fast-forward or a reset to the target.
- Development happens in a git worktree on its own branch, never on local main. The existing `PrimaryCheckoutGuard` does not enforce this, since it checks only fork and delegate calls and lets the main session change the checkout. Three new checks enforce it:
  - A new hook guard for every session, main included, blocks `git commit`, `merge`, `cherry-pick`, `revert`, `rebase` and `am` on local main in the checkout. Its message names the worktree command.
  - Install writes git `pre-commit` and `pre-merge-commit` hooks into the checkout that refuse a commit or a merge commit on main, so a user outside an agent gets the same stop. These hooks fire only for `git commit` and `git merge`. A `cherry-pick`, `revert`, `rebase` or `am` on main passes them, and the update backstop catches it. `--no-verify`, a fast-forward merge and a merge that stops on a conflict can still pass them too.
  - The update is the backstop, per the next rule.
- Where a merge, rebase, cherry-pick, revert or `am` is in progress on local main, the update first runs that command's `--abort`, which puts main back as it was before the operation. It finds each operation by its git state, such as `MERGE_HEAD` or `REVERT_HEAD`. `git am` and the apply backend of `git rebase` both use `rebase-apply`. Only `am` writes `rebase-apply/applying`, so the update runs `git am --abort` where that file exists and `git rebase --abort` otherwise. It reports what it aborted. A partial conflict fix is lost, so the user redoes the operation in a worktree.
- Local commits found on main at update time, from before this design or past the checks above, are saved to a branch `llm-prompts/local-<sha>`. Main then resets to the target. The update reports the branch name and does not touch it again. They are never replayed.
- The update checks for an operation in progress and for local commits before it checks for new upstream commits, so it finds them even when the target has not moved.
- `contribute sync` stops squashing a worktree branch into local main. A change reaches local main only once its PR merges upstream.
- Uncommitted edits in the checkout are stashed under the existing `KEPT_STASH` name and the update reports it. A stash is never applied automatically.
- `llm-prompts/conflict-*` branches and the resolve worktree are no longer created. The update removes existing empty ones and leaves the rest for the user.

Why this is conflict free: a git conflict needs two changes to the same lines that git must combine. The update moves local main as a pointer and combines nothing there. Local work stays on branches that the update does not read.

Rejected options: keep replaying with more resolution helpers, and merge upstream instead of rebase. Both can still conflict.

## Consequences

- `_build_sync()`, `_replay()`, the resolution reuse and the squash matching in `main_sync.py` can be deleted after one release that saves local commits to a branch.
- Users who commit on main get a one-time branch and a message. They no longer get automatic replay of those commits.
- The update command's failure modes shrink to a failed fetch and a held lock.
- A local change waits for its PR to merge before it appears in local main. A user who needs it sooner puts it in an overlay.

## Build plan

1. Save local commits to `llm-prompts/local-<sha>` and reset main, in place of the replay. Stop `contribute sync` squashing into local main. Test: a local commit that conflicts with an upstream change leaves main at the target, a saved branch and no conflict branch.
2. The all-session hook guard and the git `pre-commit` and `pre-merge-commit` hooks that block commits and merge commits on main in the checkout. Tests: the main session's `git commit` on main is blocked. A commit on main made with `--no-verify` is saved to a `llm-prompts/local-<sha>` branch by the next update. An update during an in-progress merge or revert on main aborts it and reports it.
3. Delete the replay, resolution and squash code.

## Open questions

- Is a stash enough for uncommitted edits, or should the update refuse on a dirty tree?
