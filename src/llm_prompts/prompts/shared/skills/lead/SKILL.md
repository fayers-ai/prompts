---
name: lead
description: Run a pipeline of delegates that each own one change from request to a merged PR or code review. Use when a lead session staffs changes.
---

# lead

`{{SKILL_DIR}}/watch.md` holds the watch commands for any session waiting on a PR, CI or command.

## Intake

- Where the repo tracks work in issues, MUST file each new problem as a short issue per the `llm-prompts` skill's `issue-rules.md` part before starting its owner.
- MUST get the user's approval for any item they did not request.
- MUST track each item as its own memory `task/` entity.
- MUST keep cross-change facts in one `knowledge/<name>` memory entity, linked to each `task/` with `depends-on`. An owner MUST write only its own `task/`.
- SHOULD order work by gain.

## Owners

- MUST start one owner delegate per change or group of related changes in one repo.{% if has_fai_tool("fork", param="target") %} Each is a `fork` `team` with `branch` and `base`,
  so its writers land on that branch and it pushes.
  Its `target` MUST be the change's repo checkout{% else %} Each can start its own delegates,
  with each writer in its own worktree or the repo's isolated workspace mechanism{% endif %}.
- A steer never moves a writer to another repo. Start a new writer with that `target`.
- MUST start each owner and its writer on {% if
  cross_author_delegates() %}the Mechanical tier{% if has_fai_tool("fork", param="agent") %} (`agent` `worker@sonnet` with `role` `team`){% endif %}{% else %}a {{ delegate_tier("mid") }} tier (`-mid`){% endif %},
  and only design or review on {% if delegate_tier("frontier") == "Judgment" %}the Judgment tier{% else %}{{ delegate_tier("frontier") }}{% endif %}.
- MUST skip an issue someone has started. For a GitHub issue, check it per the `llm-prompts` skill's `issue-rules.md` Status part.
- Each owner task MUST be self-contained: issues, branch, test command, that it may push and open the PR, and that it follows this Owners section.
- The lead MUST only start the owner and read its one-line result. MUST NOT run the change's review, tests, push or merge steps itself.
- While the user is away, the lead MUST answer an owner's reversible `ASK:` line itself per the `afk` skill's Decisions section.
- The owner MUST, in order:
  1. Start a writer whose commits land on the owner's branch.
  2. Start a cold reviewer on {% if cross_author_delegates() %}a model by a different author{% else %}a different model{% endif %} from the writer's and run the review loop per `pr-review`'s `review-loop.md`, until `CLEAN` or the stop rule.
  3. Run any pre-push scan the rules require in its own call, then the repo's full test suite, to a pass.
  4. Push its branch and open a draft PR (`gh pr create --draft`) or review, with any agent-review label the repo uses in the create call.
{% if has_fai_feature("work-pr-events") %}
  5. Once the PR is open, mark it ready for review through the repo's own ready command, else with the host's ready action.
     MUST NOT start a watch, even where another skill says to watch CI.
{% else %}
  5. Wait with one foreground watch on its PR until CI ends, per `watch.md`, with a timeout.
     On a pass, mark it ready for review through the repo's own ready command, else with the host's ready action.
     Re-arm that watch until it merges.
{% endif %}
     MUST enable auto-merge only where the repo or the user asks for it. The ready command MAY enable it.
     Before marking it ready, add any owner-review label the repo names.
     A PR left for the user's review or merge MUST be marked ready, never a draft, and MUST NOT carry an agent-review label.
     In a repo `fai-prompts contribute` manages, MUST label it per the `llm-prompts` skill's `contribute.md` before the ask.
  6. CI failures, review comments and conflicts -> MUST have the writer fix or rebase, back to step 2, until it merges.
     MUST NOT rebase by hand where the repo's automation rebases auto-merge PRs.
     After rebasing a ready auto-merge PR, MUST rerun its ready command: a merge-queue removal turns auto-merge off.
     On a review comment, the writer MUST reply to and resolve every unresolved review thread in its thread. A wrong one stays open.
{% if has_fai_feature("work-pr-events") %}
  7. Reply with one line: the PR number and its merge state.
     The lead resumes this owner on each CI failure, review comment or conflict, for step 6.
{% else %}
  7. Reply with one line: the PR and its merge state.
{% endif %}
     Where only a person can act, MUST reply blocked with that ask.

## Watching

{% if has_fai_feature("work-pr-events") %}
- MUST link each owner's PR to its work ask: start the owner with `work`, so the PR URL in its reply `ref` links it, else `work link`.
  The `work` tool wakes the lead on each event below except `merged`, which wakes it only when an ask newly went stale, or the merge ends an ask and a queued ask can start.
  MUST handle `merged` next turn. MUST NOT `watch gh-pr` linked PRs.
- At session start, MUST list open agent PRs in the user's repos. For each with no linked ask, `work add`, `work link`, then start an owner.
{% else %}
- MUST run one background watch over all the user's open PRs or reviews across the repos, per `watch.md`, in follow mode.
  For GitHub: `fai-prompts watch gh-pr --author @me --repo <each> --follow --json --interval 300 --until merged --until ci=fail --until ci=cancelled
  --until conflicts --until comments --until approval`.
- MUST restart the watch after a reload.
{% endif %}
- The lead MUST NOT start one watch per change, nor poll in the foreground.
- Per event, the lead MUST:
{% if has_fai_feature("work-pr-events") and has_fai_tool("fork_resume") %}
  - `failed CI`, `has new comments`, `is blocked`, `has a merge conflict`, `left the merge queue`,
    `failed its merge-queue checks` or `has made no progress` -> `fork_resume` the owner that replied for the PR's branch, with a task.
    MUST NOT act where it still runs. With none, start a new owner on the pushed branch.
    A flagged-PR note naming a `fork_resume`: MUST run it that turn. With none, start a new fork for the PR. MUST NOT wait.
{% endif %}
  - {% if has_fai_feature("work-pr-events") %}`had CI cancelled`{% else %}`ci=cancelled`{% endif %} -> `gh run rerun <id>` for each run from `gh run list --commit <head> --status cancelled`.
  - `merged` -> delete the branch. Tell only owners of dependent changes to rebase once per step 6.
  - {% if has_fai_feature("work-pr-events") %}`closed` or `waits on CI approval`{% else %}`state=CLOSED` or `ci=approval`{% endif %} -> ask the user.
- On each merge, MUST record it in memory and resolve its task.

## Staffing

- SHOULD keep the delegate count near the configured cap, refilling after each result, within the in-flight review limit.
