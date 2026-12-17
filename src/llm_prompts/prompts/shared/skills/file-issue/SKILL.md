---
name: file-issue
description: File an issue in a repo's tracker, with or without the user's approval first. Use before filing any issue, including a tracking issue or a gap in delivered work.
---

# Filing an issue

- An issue body MUST paraphrase the user's goal. It MUST NOT quote the user's chat messages.
- MUST NOT file outside the user's own repos, as the `verify-before-acting` rule defines them, unless the user says to for that item.
- Before filing, MUST search the tracker for a duplicate or a parent.
  Search open and closed issues and PRs, with several keywords. A duplicate gets no new issue.
- A tracking issue for work you do in one of the user's own repos that is opted in MUST be filed without asking, then reported.
  A repo is opted in only where memory's `user-preferences/tracking-issue-opt-in` entity names it or its owner. Find it with `search_all_projects`.
  File it in the tracker the repo or memory names, else the host's issues.
- Otherwise MUST show the user the target repo, title and body, and ask for approval.
  MUST NOT file before approval. Edits requested -> redraft, show again.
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

  Pass each node id as a literal `-f` field.
- For an owner in the `issues.priority_score` setting, file with `fai-prompts issue create`, not `gh issue create`.
  Set the flags and Effort inputs (`--effort-flag` or `--no-effort-flags`, `--lines`).
  MUST get them by running `priority-tagger.md` on Haiku, else your smallest model, and `effort-tagger.md` on Haiku, else your smallest model, with `{title}` and `{body}` filled.
  Then skip `Set Priority` and `Set Effort`. The rules:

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

The base is the top kind times the modifiers. Give Every session or Rarely used, not both.
The activity term adds up to 5: 1 each for age (full at 30 days), comments (full at 5), reactions (full at 5), Times seen (full at 5) and a Low Effort.
Deadline adds up to 30 over 30 days.
Blocking an open issue adds 10, up to 30. It also adds 25% of the gap to the highest base it blocks.
A parent and its sub-issues each add 25% of the gap to the other's base. A parent with no flags takes the highest score of its open sub-issues.
An issue blocked by an open issue scores x0.7.
Effort scales the score: Low x1, Medium x0.9, High x0.6, no Effort x0.9.
The score is 100 x (1 - e^(-raw/100)), from 0 to 100. It picks the band: Urgent from 55.1, High from 39.3, Medium from 22.1, else Low.
Ties go to the lower Effort, then the older issue, then the lower number.
Bot-opened issues get no score.

| Effort flag | Effect |
| --- | --- |
| Several areas | Adds 1. The change spans several parts of the code. |
| Design first | Adds 1. It needs a design decision before the code. |
| Open design | Adds 3. The design is still open, so the size is unknown. |
| Agent only | Adds 0. No step needs the user: no open choice, no review only the user may give (review:human or review:other-human), no secret, no UI or login step, and no device or account the agent lacks. |

Est lines is the expected changed lines over all PRs. Up to 100 adds 0, up to 400 adds 1, over 400 adds 3. Est lines is required unless Open design is set.
The points pick the Effort: 0 is Low, 1 to 2 is Medium, 3 or more is High. A parent issue takes the highest Effort of its open sub-issues.
<!-- priority-rules:end -->

- MUST report the issue URL and the Priority, Effort and status set.
- Filing MUST NOT push, open a PR, or comment on other issues.
