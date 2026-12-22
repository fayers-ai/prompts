---
name: file-issue
description: File an issue in a repo's tracker, with or without the user's approval first. Use before filing any issue, including a tracking issue or a gap in delivered work.
---

# Filing an issue

- An issue MUST be pickable with zero context:
  - The title MUST say the change alone (no `+3 more`).
  - The body MUST paraphrase the user's goal, never quote their chat.
  - MUST define or link project terms, and link named designs and docs.
  - MUST NOT describe anything only by a private build, node, branch or session name.
- MUST NOT file outside the user's own repos (`verify-before-acting`) unless the user says to for that item.
- MUST first search open and closed issues and PRs, by several keywords, for duplicates (don't refile) or a parent.
- MUST file a tracking issue for your work without asking, only in a user's repo that
  memory's `user-preferences/tracking-issue-opt-in` names, or whose owner it names (`search_all_projects`).
  Use the repo's or memory's tracker, else the host's.
- Else MUST get repo, title and body approved first. Show redrafts.
- Another tracker: use its CLI or MCP.
- On github.com: `gh issue create -R <owner/name> --title "<title>" --body-file -`.
  `fai-prompts issue create` takes `--type`:
  - `Bug`: the product fails documented or designed behaviour.
  - `Feature`: new or changed behaviour, even if the old works as designed.
  - `Task`: a change no user sees (refactor, CI, docs, chore).
  - `Epic`: a parent issue for large work, flat or nested.

  Use `--type` if the owner has issue types (`gh api orgs/<owner>/issue-types`), else label Bug `bug`, Feature `enhancement`, if present.
- On GitHub, MUST first follow the `llm-prompts` skill's `issue-rules.md`.
- Fai repos: MUST use `fai-prompts issue create -R <repo> --title T --body-file F`. It refuses other repos and:
  - Refuses likely duplicates until checked (`--checked-duplicates`).
  - Needs tagger flags. Run each tagger on a cheap model with only its prompt, title and body.
    Pass `--flag`/`--no-flags`, `--effort-flag`/`--no-effort-flags`, `--lines`.
    With `--run-taggers`, your flags need `--override-reason`.
  - Sets unset Status (`Backlog`, else `Todo`), links `--parent <n>`. Scoring sets Priority, Effort.

  Tagger rules:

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

Base is the top kind times the modifiers. Give Every session or Rarely used, not both.
Activity adds up to 5: 1 each for age (full at 30 days), comments (full at 5), reactions (full at 5), Times seen (full at 5), Low Effort.
Deadline adds up to 30 over 30 days.
Blocking an open issue adds 10, up to 30, plus 25% of the gap to the top base it blocks.
A parent and its sub-issues each add 25% of the gap to the other's base.
A parent's base is the larger of its own and its sub-issue score, the top one plus 25% of each other's, at most double the top. Effort does not scale a parent's score.
An issue blocked by an open one scores x0.7.
Effort scales the score: Low x1, Medium x0.9, High x0.6, no Effort x0.9.
Score is 100 x (1 - e^(-raw/100)). Bands: Urgent from 55.1, High from 39.3, Medium from 22.1, else Low.
Ties: lower Effort, then older, then lower number.
Bots get no score. The triage app does.

| Effort flag | Effect |
| --- | --- |
| Several areas | Adds 1. The body names 2+ repos to change and Open design is NO. |
| Design first | Adds 1. Open design is NO and the body has an Open questions section or a line starting "Open:". |
| Open design | Adds 3. The design is still open, so the size is unknown. |
| Agent only | Adds 0. No step needs the user: no open choice, no review only the user may give (review:human or review:other-human), no secret, no UI or login step, and no device or account the agent lacks. |

Est lines is the expected changed lines, all PRs. Up to 100 adds 0, up to 400 adds 1, over 400 adds 3.
It is required unless Open design is set.
Points pick the Effort: 0 is Low, 1 to 2 is Medium, 3 or more is High.
A parent sums the band floors of its open sub-issues with an Effort, plus 1 per extra one.
<!-- priority-rules:end -->

- MUST report the URL and status. Filing MUST NOT push, open a PR or comment on other issues.
