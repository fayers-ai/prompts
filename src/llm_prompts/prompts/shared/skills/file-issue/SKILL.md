---
name: file-issue
description: File an issue in a repo's tracker, with or without the user's approval first. Use before filing any issue, including a tracking issue or a gap in delivered work.
---

# Filing an issue

- An issue body MUST paraphrase the user's goal. It MUST NOT quote the user's chat messages.
- MUST NOT file outside the user's own repos, as the `verify-before-acting` rule defines them, unless the user says to for that item.
- Before filing, MUST search the tracker for a duplicate or a parent.
  Search open and closed issues and open and merged PRs, with several keyword variants, not one phrase. A duplicate gets no new issue.
- A tracking issue for work you do in one of the user's own repos that is opted in MUST be filed without asking, then reported.
  A repo is opted in only where memory's `user-preferences/tracking-issue-opt-in` entity names it or its owner. Find that entity with `search_all_projects`, as it may live in any project.
  File it in the tracker the repo or memory names, else in the repo host's issues.
- Otherwise MUST show the user the target repo, title and body, and ask the user for approval.
  MUST NOT file the issue before the user approves. Edits requested -> redraft, show again.
- Another tracker: file through its CLI or MCP tool, with the same title and body.
- To file on github.com: `gh issue create -R <owner/name> --title "<title>" --body-file -`,
  adding `--type Bug` for a bug or `--type Feature` otherwise if the owner has issue types (`gh api orgs/<owner>/issue-types`),
  else `--label bug` or `--label enhancement` only if the repo has it (`gh label list -R <owner/name>`).
- On GitHub, MUST follow the `llm-prompts` skill's `issue-rules.md` part before filing (content, parent search).
- After filing on GitHub, MUST do these steps in order, with the commands in `issue-rules.md`:
  1. Set `Priority` per `## Priority`.
  2. Set `Effort`.
  3. Set the status `Backlog`.
  4. Link the parent as a sub-issue.

  Pass each node id as a literal `-f` field, not a shell variable.
- MUST report the issue URL and the Priority, Effort and status values set.
- Filing MUST NOT push, open a PR, or comment on other issues.

## Priority

- The `Priority` field's options rank from highest to lowest in their listed order, such as `Urgent`, `High`, `Medium` and `Low`.
  Map the four levels below onto those options by position.
- The contribution flow is the flow that gets a change merged: review, CI and merge.
- MUST set `Priority` to the first level whose test holds:
  1. It stops user sessions working, or stops a user-facing feature working.
  2. It makes user sessions cost more, slows the contribution flow, or uses too many resources, such as CI time.
  3. Another bugfix, or a user-facing new feature.
  4. An idea not yet agreed as work, or another change no user sees, such as a refactor.
- MUST raise it one level when the user reports it again or is frustrated by it.
- MUST NOT lower it because the fix is small.
- On a new report for an open issue, MUST check its `Priority` again.
