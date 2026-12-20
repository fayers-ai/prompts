---
name: file-issue
description: File an issue in a repo's tracker, with or without the user's approval first. Use before filing any issue, including a tracking issue or a gap in delivered work.
---

# Filing an issue

- An issue body MUST paraphrase the user's goal, never quote their chat.
- MUST NOT file outside the user's own repos (see `verify-before-acting`) unless the user says to for that item.
- Before filing, MUST search open and closed issues and PRs with several keywords for a duplicate or a parent. A duplicate gets no new issue.
- A tracking issue for your work in an opted-in repo of the user's MUST be filed without asking.
  A repo is opted in only where memory's `user-preferences/tracking-issue-opt-in` names it or its owner (`search_all_projects`).
  File it in the tracker the repo or memory names, else the host's.
- Otherwise MUST get approval of repo, title and body first. On edits, redraft and show again.
- Another tracker: use its CLI or MCP tool.
- To file on github.com: `gh issue create -R <owner/name> --title "<title>" --body-file -`.
  `fai-prompts issue create` takes `--type`:
  - `Bug`: the product fails its documented or designed behaviour.
  - `Feature`: new or changed behaviour, including a change to behaviour that works as designed.
  - `Task`: a change no user sees (refactor, CI, docs, chore).
  - `Epic`: any parent issue that tracks large work, flat or nested.

  Use `--type` if the owner has issue types (`gh api orgs/<owner>/issue-types`), else label `bug` or `enhancement` for a Bug or Feature if the repo has it.
- On GitHub, MUST follow the `llm-prompts` skill's `issue-rules.md` part before filing.
- For a fai repo, MUST use `fai-prompts issue create -R <repo> --title T --body-file F`. It refuses other repos and:
  - Refuses likely duplicates until you check them and pass `--checked-duplicates`.
  - Refuses without tagger flags. Run both taggers yourself on a cheap model with only its prompt, title and body.
    Pass `--flag` or `--no-flags`, `--effort-flag` or `--no-effort-flags`, and `--lines`.
    `--run-taggers` runs them in a subprocess, and your flags then need `--override-reason`.
  - Sets unset Status (`Backlog`, else `Todo`), links `--parent <n>`, prints URL. Scoring sets Priority, Effort.

  The tagger rules:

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
Bots get no score, but the triage app does.

| Effort flag | Effect |
| --- | --- |
| Several areas | Adds 1. The body names 2+ repos to change and Open design is NO. |
| Design first | Adds 1. Open design is NO and the body has an Open questions section or a line starting "Open:". |
| Open design | Adds 3. The design is still open, so the size is unknown. |
| Agent only | Adds 0. No step needs the user: no open choice, no review only the user may give (review:human or review:other-human), no secret, no UI or login step, and no device or account the agent lacks. |

Est lines is the expected changed lines over all PRs. Up to 100 adds 0, up to 400 adds 1, over 400 adds 3. Est lines is required unless Open design is set.
The points pick the Effort: 0 is Low, 1 to 2 is Medium, 3 or more is High. A parent issue takes the highest Effort of its open sub-issues.
<!-- priority-rules:end -->

- MUST report the issue URL and status.
- Filing MUST NOT push, open a PR or comment on other issues.
