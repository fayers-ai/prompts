# Watch commands

- To wait for an external event (PR or command output), MUST run `fai-prompts watch <source> <target> --until <alias|field=value|changed:field|label=glob>`.
- Kinds and `--until` aliases: `cmd` ok, update. `gh-issue` closed, comments, update, labels. `gh-triage` update, issue.
  `gh-pr` merged, ci, ci=failure, ready, approval, stuck, update, comments, conflicts, blocked, merge_blocked, stalled, missing_checks, unqueued, dequeued, queue_failed, idle.
  `queue_failed`: a queued PR's merge-group checks failed and its queue entry is UNMERGEABLE or gone. `idle`: a queued or auto-merge PR has had no commit, check, review or queue move for a day.
  `autoMergeRequest` is null while a PR is queued: read `mergeQueueEntry.state`.
- The root session runs it {% if has(FrontendCapability.PROCESS_TOOL) %}with `process start`{%
  elif has(FrontendCapability.BACKGROUND_PROCESSES) %}with Bash `run_in_background`{% else %}in the foreground with
  `timeout`{% endif %}{% if has(FrontendCapability.BACKGROUND_PROCESSES) %} and ends the turn{% endif %}. Exit codes: 0 matched, 124 timeout, 1 error.
  A terminal state (merged, closed, gone) with no match also ends a watch with exit 1.
- A session MUST pass all the PRs it waits on to one `watch gh-pr` (any match ends it, `--all` waits for every one) instead of one process per PR.
- A `watch gh-pr` that covers the user's PRs{% if has_fai_feature("work-pr-events") %} not linked to a work ask{% endif %} MUST include `--until comments` and `--until update`, even where it waits on CI or merge.
  Without them, a review comment from the user raises no event.
{% if has_fai_feature("work-pr-events") %}
- A PR linked to a work ask needs no watch: the `work` tool wakes the session on its CI, blocker, comment and merge events.
{% endif %}
- GitHub's GraphQL budget (5000 points/hour per user) is shared by every agent.
  MUST wait with `fai-prompts watch gh-pr` (REST, ETag) at `--interval 300` or more, `fai-prompts watch gh-triage` at its default or more, one watch for all repos.
  SHOULD prefer `gh api` REST.
{% if setting("work.issue_sources") %}
- At session start the root session MUST run one watch, so it hears when an issue in those repos changes:
  `fai-prompts watch gh-issue --follow --until update{% for repo in setting("work.issue_sources") %} --repo {{ repo }}{% endfor %}`.
  The root session MUST also run one watch for new PRs by other authors in them:
  `fai-prompts watch gh-triage --follow --until update --others-only{% for repo in setting("work.issue_sources") %} {{ repo }}{% endfor %}`.
{% endif %}
