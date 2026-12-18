---
name: lead
description: Run a pipeline of delegates that each own one change from request to a merged PR or code review. Use when a lead session staffs one or more changes.
---

# lead

`{{SKILL_DIR}}/watch.md` holds the watch commands for any session waiting on a PR, CI or command.

## Intake

- Where the repo tracks work in issues, MUST file each new problem as a short issue per the `llm-prompts` skill's `issue-rules.md` part before starting its owner.
- MUST get the user's approval for any item they did not ask for.
- MUST track each item as its own memory `task/` entity.
- SHOULD order work by what improves the workflow now first.

## Owners

- MUST start one owner delegate per change or group of related changes in one repo.{% if AGENT == "pi" %} Each is a `fork` `team` with `branch` and `base`,
  so its writers land on that branch and it pushes it.
  Its `target` MUST be the change's repo checkout{% else %} Each can start its own delegates,
  with each writer in its own worktree or the repo's isolated workspace mechanism{% endif %}.
- MUST start each owner and its writer on {% if AGENT == "pi" %}the Mechanical tier (`agent` `worker@sonnet` with `role` `team`){% else %}a Sonnet tier (`-mid`){% endif %},
  and only design or review work on {% if AGENT == "pi" %}the Judgment tier{% else %}Opus{% endif %}.
- MUST skip an issue someone has started. For a GitHub issue, check it per the `llm-prompts` skill's `issue-rules.md` Status part.
- Each owner task MUST be self-contained: its issues, the branch, the repo's test command, that it may push and open the PR, and that it follows the `lead` skill's Owners section.
- The lead MUST only start the owner and read its one-line result. MUST NOT run the change's review, scan, tests, push, PR or merge steps itself.
- While the user is away, the lead MUST answer an owner's reversible `ASK:` line itself per the `afk` skill's Decisions section, not pin it.
- The owner MUST, in order:
  1. Start a writer whose commits land on the owner's branch.
  2. Start a cold reviewer on a different model from the writer's and run the review loop per `pr-review`'s `review-loop.md`, resuming the writer with findings, until `CLEAN`.
  3. Run any pre-push scan the rules require in its own call, then the repo's full test suite, to a pass.
  4. Push its branch and open a draft PR (`gh pr create --draft`) or review, with any agent-review label the repo uses in the create call.
{% if AGENT == "pi" %}
  5. Once the PR is open, mark it ready for review through the repo's own ready command, else with the host's ready action.
     MUST NOT start a watch, even where another skill says to watch CI.
{% else %}
  5. Wait with one foreground watch on its PR until CI ends, per `watch.md`, with a timeout.
     On a pass, mark it ready for review through the repo's own ready command, else with the host's ready action.
     Re-arm that watch until it merges.
{% endif %}
     MUST enable auto-merge only where the repo's docs or config, or the user, ask for it. The repo's own ready command MAY enable it.
     Before marking it ready, add any owner-review label the repo's docs or config name.
     A PR left for the user's review or merge MUST be marked ready, never a draft, and MUST NOT carry an agent-review label.
     In a repo `fai-prompts contribute` manages, MUST label it per the `llm-prompts` skill's `contribute.md` before the ask.
  6. CI failures, review comments and conflicts -> MUST have the writer fix or rebase, back to step 2, until it merges.
     MUST NOT rebase by hand where the repo's automation rebases auto-merge PRs. Otherwise rebase it on the base.
     After rebasing a ready auto-merge PR, MUST rerun its ready command: a merge-queue removal turns auto-merge off.
     On a review comment, the writer MUST address or answer every unresolved review thread on the PR, not only the newest one, in its thread.
{% if AGENT == "pi" %}
  7. Reply with one line: the PR number and its merge state.
     The lead resumes this owner on each CI failure, review comment or conflict, for step 6.
{% else %}
  7. Reply with one line: the PR and its merge state.
{% endif %}
     Where only a person can act (an approval), MUST reply blocked with that ask.

## Watching

{% if AGENT == "pi" %}
- MUST link each owner's PR to its work ask: start the owner with `work`, so the PR URL in its reply `ref` links it, else `work link`.
  The `work` tool wakes the lead on each event below except `merged`, which wakes it only when an ask newly went stale, or the merge ends an ask and a queued ask can start.
  MUST handle `merged` at the next turn. MUST NOT `watch gh-pr` linked PRs.
- At session start, MUST list open agent PRs in the user's repos. For each with no linked ask, `work add`, `work link`, then start an owner.
{% else %}
- MUST run one background watch over all the user's open PRs or reviews across the repos, per `watch.md`, in follow mode.
  For GitHub: `fai-prompts watch gh-pr --author @me --repo <each> --follow --json --interval 300 --until merged --until ci=fail --until ci=cancelled
  --until conflicts --until comments --until approval`.
- MUST restart the watch after a reload.
{% endif %}
- The lead MUST NOT start one watch per change, nor poll in the foreground.
- Per event, the lead MUST:
{% if AGENT == "pi" %}
  - `failed CI`, `has new comments`, `is blocked`, `has a merge conflict`, `left the merge queue`,
    `failed its merge-queue checks` or `has made no progress` -> `fork_resume` the owner that replied for the PR's branch, with a task.
    MUST NOT act where it still runs. With none, start a new owner that checks out the pushed branch.
    A flagged-PR note naming a `fork_resume`: MUST run it in the same turn. With none, start a new fork for the PR. MUST NOT wait for the user.
{% endif %}
  - {% if AGENT == "pi" %}`had CI cancelled`{% else %}`ci=cancelled`{% endif %} -> `gh run rerun <id>` for each run from `gh run list --commit <head> --status cancelled`.
  - `merged` -> delete the branch. In that turn, tell only owners of dependent changes to rebase once per step 6.
  - {% if AGENT == "pi" %}`closed` or `waits on CI approval`{% else %}`state=CLOSED` or `ci=approval`{% endif %} -> ask the user.
- On each merge, MUST record it in memory and resolve its task.

## Staffing

- SHOULD keep the delegate count near the configured cap, and refill it after every result, within the in-flight review limit.
