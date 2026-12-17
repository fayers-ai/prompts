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
  1. Set `Priority`.
  2. Set `Effort`.
  3. Set the status `Backlog`.
  4. Link the parent as a sub-issue.

  Pass each node id as a literal `-f` field, not a shell variable.
- For an owner in the `issues.priority_score` setting, file with `fai-prompts issue create`, not `gh issue create`.
  Set the flags, and the Effort inputs (`--effort-flag` or `--no-effort-flags`, and `--lines`).
  Then skip `Set Priority` and `Set Effort`. The rules:

<!-- priority-rules:start -->
| Flag | Effect |
| --- | --- |
| Harm | Kind, base 100. It can destroy the user's work or data, or leak a secret. |
| Stops sessions | Kind, base 90. It stops a session or the user's work from continuing. |
| Breaks feature | Kind, base 70. A feature fails or gives wrong results. |
| Costly | Kind, base 50. It wastes the user's tokens, time or money. |
| Slows merge flow | Kind, base 30. It slows a PR down on its way to merge. |
| Every session | Score x1.5. It hits every session, not only some. |
| No workaround | Score x1.5. The user has no way around it. |
| Rarely used | Score x0.5. The broken path is opt-in, part of one user's setup (a mod or overlay), or a rare path of a common tool. A feature only pi has is not rare. |

The base is the top kind plus 10 per extra kind.
Each sighting after the first adds 0.1, up to x2.
Blocking an open issue adds 10, up to 30.
An external reporter adds 20. An open linked PR adds 20.
The score over 100, capped at 1, picks the band: Urgent from 0.8, High from 0.5, Medium from 0.25, else Low.

| Effort flag | Effect |
| --- | --- |
| Several areas | Adds 1. The change spans several parts of the code. |
| Design first | Adds 1. It needs a design decision before the code. |
| Open design | Adds 3. The design is still open, so the size is unknown. |
| Agent only | Adds 0. No step needs the user: no open choice, no review only the user may give (review:human or review:other-human), no secret, no UI or login step, and no device or account the agent lacks. |

Est lines is the expected changed lines over all PRs. Up to 100 adds 0, up to 400 adds 1, over 400 adds 3. Est lines is required unless Open design is set.
The points pick the Effort: 0 is Low, 1 to 2 is Medium, 3 or more is High. A parent issue takes the highest Effort of its open sub-issues.
<!-- priority-rules:end -->

- MUST report the issue URL and the Priority, Effort and status values set.
- Filing MUST NOT push, open a PR, or comment on other issues.
